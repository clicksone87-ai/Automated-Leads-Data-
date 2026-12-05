"""Draft-only adapter for domain mailboxes with TLS IMAP and an app password."""

from __future__ import annotations

import imaplib
import json
import re
import ssl
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import getaddresses, make_msgid, parsedate_to_datetime
from typing import Any

from sqlalchemy import select

from leads.db import session_scope
from leads.models import Mailbox, Outreach
from leads.settings import Settings


def config(box: Mailbox, settings: Settings) -> dict[str, str]:
    path = settings.secrets_dir / f"imap-{box.slot}.json"
    values = json.loads(path.read_text(encoding="utf-8"))
    if values["email"].casefold() != (box.email or "").casefold():
        raise ValueError("Mailbox identity mismatch")
    for field in ("host", "password", "drafts", "sent"):
        if not isinstance(values.get(field), str) or not values[field]:
            raise ValueError("Incomplete private IMAP configuration")
    return values


def folder(value: str) -> str:
    if any(ord(c) < 32 for c in value):
        raise ValueError("Invalid IMAP folder")
    return '"' + value.replace(chr(92), chr(92) * 2).replace('"', chr(92) + '"') + '"'


@contextmanager
def connection(box: Mailbox, settings: Settings) -> Iterator[tuple[Any, dict[str, str]]]:
    values = config(box, settings)
    with imaplib.IMAP4_SSL(
        values["host"], 993, ssl_context=ssl.create_default_context(), timeout=20
    ) as client:
        client.login(values["email"], values["password"])
        yield client, values


def select_folder(client: Any, name: str) -> int:
    status, sizes = client.select(folder(name), readonly=True)
    if status != "OK":
        raise RuntimeError("Cannot read the configured mailbox folder")
    return int(sizes[0])


def has_room(box: Mailbox, settings: Settings) -> bool:
    with connection(box, settings) as (client, values):
        pending = select_folder(client, values["drafts"])
        if pending >= min(box.inventory_limit, box.operating_limit):
            return False
        select_folder(client, values["sent"])
        since = (datetime.now(UTC) - timedelta(days=1)).strftime("%d-%b-%Y")
        status, data = client.uid("SEARCH", None, "SINCE", since)
        if status != "OK":
            raise RuntimeError("Cannot verify the configured mailbox operating limit")
        return pending + len(data[0].split()) < box.operating_limit


def append(box: Mailbox, settings: Settings, msg: EmailMessage) -> dict[str, Any]:
    with connection(box, settings) as (client, values):
        msg["From"] = values["email"]
        key = make_msgid(domain=values["email"].split("@", 1)[1])
        msg["Message-ID"] = key
        status, _ = client.append(
            folder(values["drafts"]), r"(\Draft)", None, msg.as_bytes(policy=policy.SMTP)
        )
        if status != "OK":
            raise RuntimeError("IMAP server did not confirm the draft")
        return {"id": key, "message": {"threadId": key}}


def find(client: Any, header: str, key: str) -> list[bytes]:
    status, data = client.uid("SEARCH", None, "HEADER", header, folder(key))
    if status != "OK":
        raise RuntimeError("IMAP search failed")
    return data[0].split()


def message(client: Any, uid: bytes) -> EmailMessage:
    status, parts = client.uid("FETCH", uid, "(BODY.PEEK[]<0.65536>)")
    if status != "OK":
        raise RuntimeError("IMAP read failed")
    raw = next(part[1] for part in parts if isinstance(part, tuple))
    return BytesParser(policy=policy.EmailPolicy(message_factory=EmailMessage)).parsebytes(raw)


def addresses(msg: EmailMessage, field: str) -> set[str]:
    return {addr.casefold() for _, addr in getaddresses([str(msg.get(field, ""))])}


def timestamp(msg: EmailMessage) -> datetime:
    when = parsedate_to_datetime(str(msg["Date"]))
    if when is None or when.tzinfo is None:
        raise ValueError("Missing message date")
    return when.astimezone(UTC)


def synchronize(box: Mailbox, settings: Settings, mode: str) -> dict[str, int]:
    from leads.outreach.gmail_sync import is_opt_out, strip_quoted, suppress

    counts = {"sent": 0, "deleted": 0, "replied": 0, "failed": 0}
    with connection(box, settings) as (client, values), session_scope() as db:
        pending = db.scalars(
            select(Outreach)
            .where(
                Outreach.mailbox_id == box.slot,
                Outreach.gmail_thread_id.is_not(None),
                Outreach.opted_out.is_(False),
                (Outreach.sent_at.is_(None) & Outreach.gmail_draft_id.is_not(None))
                if mode == "sent_sync"
                else Outreach.sent_at.is_not(None) & Outreach.replied_at.is_(None),
            )
            .order_by(Outreach.id)
        ).yield_per(100)
        for row in pending:
            key = row.gmail_thread_id
            if not key or not re.fullmatch(r"<[^\s<>]+>", key):
                continue
            if mode == "sent_sync":
                select_folder(client, values["sent"])
                found = find(client, "Message-ID", key)
                if found:
                    sent = message(client, found[-1])
                    if values["email"].casefold() not in addresses(sent, "From"):
                        continue
                    if (row.recipient or "").casefold() not in addresses(sent, "To"):
                        continue
                    row.sent_at = timestamp(sent)
                    counts["sent"] += 1
                else:
                    select_folder(client, values["drafts"])
                    if not find(client, "Message-ID", key):
                        row.gmail_draft_id = None
                        counts["deleted"] += 1
            else:
                select_folder(client, values.get("inbox", "INBOX"))
                for uid in find(client, "In-Reply-To", key):
                    msg = message(client, uid)
                    if (row.recipient or "").casefold() not in addresses(msg, "From"):
                        continue
                    if str(msg.get("Auto-Submitted", "no")).lower() != "no":
                        continue
                    row.replied_at = timestamp(msg)
                    row.stage = "replied"
                    part = msg.get_body(preferencelist=("plain",))
                    if part and is_opt_out(strip_quoted(str(part.get_content()))) and row.recipient:
                        suppress(db, row.recipient, "opt_out")
                        row.opted_out = True
                    counts["replied"] += 1
                    break
    return counts

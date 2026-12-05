"""Read-only reconciliation of tracked drafts against the owning Gmail mailbox."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from leads.db import session_scope
from leads.models import Mailbox, Outreach
from leads.outreach.drafts import check_account
from leads.outreach.gmail_api import execute
from leads.outreach.gmail_sync import _thread, read_thread
from leads.workspace import mailbox_settings


def reconcile(slot: int, service: Any = None) -> dict[str, int]:
    from leads.google_auth import gmail_service

    with session_scope() as db:
        box = db.get_one(Mailbox, slot)
        settings = mailbox_settings(box)
        if box.provider != "gmail":
            raise ValueError("Expected a Gmail account")
        tracked = [
            (r.id, r.gmail_draft_id, r.gmail_thread_id, r.recipient)
            for r in db.scalars(
                select(Outreach).where(
                    Outreach.channel == "email",
                    Outreach.mailbox_id == slot,
                    Outreach.sent_at.is_(None),
                    Outreach.gmail_draft_id.is_not(None),
                )
            )
        ]
    api = service or gmail_service(settings)
    check_account(api, settings)
    page = None
    found = {}
    while True:
        response = execute(
            api.users()
            .drafts()
            .list(
                userId="me",
                maxResults=500,
                pageToken=page,
                fields="nextPageToken,drafts(id,message(id,threadId))",
            )
        )
        for draft in response.get("drafts", []):
            found[draft["id"]] = draft.get("message", {})
        page = response.get("nextPageToken")
        if not page:
            break
    counts = {"pending": 0, "sent": 0, "deleted": 0, "unresolved": 0}
    now = datetime.now(UTC)
    for row_id, draft_id, thread_id, recipient in tracked:
        present = draft_id in found
        if not present and not thread_id:
            counts["unresolved"] += 1
            continue
        state = None if present else read_thread(_thread(api, "me", str(thread_id)), recipient)
        with session_scope() as db:
            row = db.get(Outreach, row_id, with_for_update=True)
            if not row or row.sent_at or row.gmail_draft_id != draft_id:
                continue
            row.verified_at = now
            if present:
                row.gmail_message_id = found[draft_id].get("id") or row.gmail_message_id
                row.gmail_thread_id = found[draft_id].get("threadId") or row.gmail_thread_id
                counts["pending"] += 1
            elif state and state.sent_at:
                row.sent_at = state.sent_at
                counts["sent"] += 1
            else:
                row.gmail_draft_id = None
                row.stage = "deleted_draft"
                counts["deleted"] += 1
    with session_scope() as db:
        box = db.get_one(Mailbox, slot)
        box.last_sync, box.error = now, None
    return counts

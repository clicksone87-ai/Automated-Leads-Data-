"""Persistent workspace settings, bounded work selection and independent job switches."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import exists, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from leads.models import GeneratedEmail, Lead, Mailbox, Outreach, Run, Suppression, WorkspaceState
from leads.settings import Settings, get_settings

ZONE = ZoneInfo("Asia/Karachi")
OPERATIONS = ("collection", "refresh", "websites", "ai", "drafts", "sent_sync", "reply_sync")
DEFAULTS: dict[str, Any] = {
    "morning_batches": False,
    "finish_current_first": False,
    "paused": False,
    "collection_days": 45,
    "email_goal": 0,
    "phone_goal": 0,
    "disabled_countries": [],
    "enabled": [],
    "free_providers": [],
}


def read(db: Session, key: str) -> dict[str, Any]:
    row = db.get(WorkspaceState, key)
    return row.value if row else {}


def save(db: Session, key: str, value: dict[str, Any]) -> None:
    stmt = insert(WorkspaceState).values(key=key, value=value)
    db.execute(
        stmt.on_conflict_do_update(index_elements=["key"], set_={"value": stmt.excluded.value})
    )


def controls(db: Session) -> dict[str, Any]:
    return {**DEFAULTS, **read(db, "controls")}


def clock_start() -> datetime:
    return datetime.now(ZONE).replace(hour=0, minute=0, second=0, microsecond=0)


def mailbox_settings(box: Mailbox, base: Settings | None = None) -> Settings:
    base = base or get_settings()
    if (
        not (base.secrets_dir / f"mailbox-{box.slot}.json").is_file()
        and box.slot == 1
        and (box.email or "").lower() == (base.gmail_account or "").lower()
    ):
        return base
    return base.model_copy(
        update={
            "gmail_account": box.email or "",
            "google_refresh_token": None,
            "google_token_file": base.secrets_dir / f"mailbox-{box.slot}.json",
        }
    )


def metrics(db: Session, slot: int) -> dict[str, int]:
    start = clock_start()
    rows = db.execute(
        select(
            func.count().filter(Outreach.gmail_draft_id.is_not(None), Outreach.sent_at.is_(None)),
            func.count().filter(Outreach.drafted_at >= start),
            func.count().filter(Outreach.sent_at >= start),
            func.count(Outreach.sent_at),
            func.count().filter(Outreach.stage == "reserving"),
        ).where(Outreach.mailbox_id == slot)
    ).one()
    return dict(
        zip(("pending", "drafted_today", "sent_today", "sent", "reserved"), rows, strict=True)
    )


def capacity(box: Mailbox, counts: dict[str, int]) -> int:
    return max(
        0,
        min(
            box.draft_limit - counts["drafted_today"],
            box.inventory_limit - counts["pending"],
            box.operating_limit - counts["sent_today"],
        )
        - counts.get("reserved", 0),
    )


def authorized(box: Mailbox, base: Settings | None = None) -> bool:
    settings = mailbox_settings(box, base)
    if box.provider == "imap":
        from leads.outreach.imap_mailbox import config

        try:
            config(box, settings)
        except (OSError, KeyError, ValueError):
            return False
        return True
    return box.provider == "gmail" and settings.google_signed_in


def available_mailbox(db: Session, base: Settings | None = None) -> Mailbox | None:
    return next(
        (
            box
            for box in db.scalars(select(Mailbox).where(Mailbox.enabled).order_by(Mailbox.slot))
            if box.email and authorized(box, base) and capacity(box, metrics(db, box.slot))
        ),
        None,
    )


def next_lead(
    db: Session, job: str, prefs: dict[str, Any], *, skip: set[str] | None = None
) -> str | None:
    from leads.contact import EMAIL_SQL
    from leads.outreach.gmail_drafts import candidates_query

    cursor = read(db, "rotation-" + job)
    generated = exists().where(GeneratedEmail.lead_id == Lead.lead_id)
    query = (
        candidates_query(1, include_unknown_age=True)
        .order_by(None)
        .where(
            text(EMAIL_SQL),
            Lead.email_permission.is_not(None),
            Lead.country_iso2.is_not(None),
            Lead.country_iso2.not_in(prefs["disabled_countries"]),
            ~exists().where(Suppression.email_or_phone == Lead.phone_e164),
            (Lead.website.is_(None) | Lead.website_status.is_not(None)),
        )
        .with_only_columns(Lead.lead_id, Lead.country_iso2)
    )
    settings = get_settings()
    if job != "daily-email":
        query = query.where(generated if job == "drafts" else ~generated)
    if skip:
        query = query.where(Lead.lead_id.not_in(skip))
    if job in ("drafts", "daily-email") and not settings.outreach_postal_address.strip():
        query = query.where(Lead.country_iso2.not_in(settings.postal_disclosure_countries))
    # Start at the country after the previous selection and wrap once.
    for where in (
        Lead.country_iso2 > cursor.get("country", ""),
        Lead.country_iso2 <= cursor.get("country", ""),
    ):
        row = db.execute(query.where(where).order_by(Lead.country_iso2, Lead.lead_id)).first()
        if row:
            save(db, "rotation-" + job, {"country": row.country_iso2})
            return str(row.lead_id)
    return None


def next_phone(db: Session, *, skip: set[str] | None = None) -> str | None:
    """Resume an unfinished phone lead; rotate countries after a preparation or exclusion."""
    from leads.contact import PHONE_SQL

    prefs = controls(db)
    prepared = db.scalar(
        select(func.count())
        .select_from(Outreach)
        .where(
            Outreach.channel == "whatsapp",
            Outreach.prepared_body.is_not(None),
            Outreach.drafted_at >= clock_start(),
        )
    )
    if (prepared or 0) >= prefs["phone_goal"]:
        return None
    db.execute(select(func.pg_advisory_xact_lock(748360)))
    cursor = read(db, "rotation-phone")
    query = select(Lead.lead_id, Lead.country_iso2).where(
        Lead.status == "active",
        Lead.sanctions_hit.is_(False),
        Lead.whatsapp_permission.is_not(None),
        text(PHONE_SQL),
        Lead.country_iso2.not_in(prefs["disabled_countries"]),
        ~exists().where(Outreach.lead_id == Lead.lead_id),
        ~exists().where(
            Suppression.email_or_phone.in_(
                (
                    Lead.phone_e164,
                    Lead.whatsapp_number,
                    func.lower(Lead.email),
                    func.split_part(func.lower(Lead.email), "@", 2),
                )
            )
        ),
    )
    if skip:
        query = query.where(Lead.lead_id.not_in(skip))
    if cursor.get("lead") and db.scalar(query.where(Lead.lead_id == cursor["lead"])):
        return str(cursor["lead"])
    country = cursor.get("country", "")
    row = db.execute(
        query.order_by((Lead.country_iso2 <= country), Lead.country_iso2, Lead.lead_id).limit(1)
    ).first()
    if row:
        save(db, "rotation-phone", {"country": row.country_iso2, "lead": row.lead_id})
        return str(row.lead_id)
    return None


def last_success(db: Session, name: str) -> datetime | None:
    names = [name, "monthly-collect"] if name == "collection" else [name]
    return db.scalar(
        select(func.max(Run.finished_at)).where(Run.flow.in_(names), Run.status == "success")
    )


def next_due(db: Session, name: str, prefs: dict[str, Any]) -> datetime:
    last = last_success(db, name)
    delta = (
        timedelta(days=prefs["collection_days"])
        if name in ("collection", "refresh")
        else timedelta(minutes=30 if name.endswith("sync") else 5)
    )
    return last + delta if last else datetime.now(UTC)

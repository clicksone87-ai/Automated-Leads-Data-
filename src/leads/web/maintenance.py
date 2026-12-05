"""Catch up dated expirations and enabled read-only mailbox checks across restarts."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from leads.db import session_scope
from leads.models import Mailbox
from leads.web.workflow import purge_expired
from leads.workspace import controls, read, save


def maintain() -> None:
    with session_scope() as db:
        if db.scalar(select(func.pg_try_advisory_xact_lock(748378))):
            purge_expired(db)
    with session_scope() as db:
        from leads.settings import get_settings
        from leads.workspace import authorized

        settings = get_settings()
        if not read(db, "primary_mailbox_initialized") and settings.gmail_account:
            primary = db.get(Mailbox, 1, with_for_update=True)
            if primary and (
                not primary.email or primary.email.casefold() == settings.gmail_account.casefold()
            ):
                primary.email = settings.gmail_account.strip().lower()
                if authorized(primary, settings):
                    primary.draft_limit = primary.draft_limit or settings.batch.drafts_per_day
                    primary.operating_limit = (
                        primary.operating_limit
                        or settings.outreach.gmail_daily_send_limit
                        or primary.draft_limit
                    )
                    primary.inventory_limit = primary.inventory_limit or primary.operating_limit
                    primary.enabled = True
                    save(db, "primary_mailbox_initialized", {"slot": 1})
    with session_scope() as db:
        prefs = controls(db)
        if prefs["paused"] or "sent_sync" not in prefs["enabled"]:
            return
        if not db.scalar(select(func.pg_try_advisory_xact_lock(748379))):
            return
        last = read(db, "inventory_checked").get("time")
        now = datetime.now(UTC)
        if last and datetime.fromisoformat(last) > now - timedelta(minutes=5):
            return
        from leads.outreach.inventory import reconcile

        for box in db.scalars(select(Mailbox).where(Mailbox.enabled, Mailbox.provider == "gmail")):
            if box.last_sync and box.last_sync > now - timedelta(minutes=5):
                continue
            try:
                reconcile(box.slot)
            except Exception as exc:
                box.error = type(exc).__name__
        save(db, "inventory_checked", {"time": now.isoformat()})

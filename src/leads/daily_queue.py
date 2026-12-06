"""Prepare the Karachi day's two manual-send queues from eligible existing leads."""

from datetime import UTC, datetime

from sqlalchemy import func, select

from leads.db import session_scope
from leads.models import Lead, Outreach
from leads.outreach import ai, campaign, drafts, whatsapp
from leads.settings import get_settings
from leads.workspace import available_mailbox, clock_start, controls, next_lead, next_phone


def prepare_day() -> dict[str, int]:
    with session_scope() as lock:
        if not lock.scalar(select(func.pg_try_advisory_xact_lock(748371))):
            return {"already_running": 1}
        return {channel: prepare_channel(channel) for channel in ("email", "whatsapp")}


def prepare_channel(channel: str) -> int:
    start = clock_start()
    settings = get_settings()
    skipped: set[str] = set()
    added = 0
    while clock_start() == start:
        with session_scope() as db:
            prefs = controls(db)
            if prefs["paused"] or not prefs["morning_batches"] or not prefs["free_providers"]:
                break
            if channel == "whatsapp":
                if not prefs["phone_goal"]:
                    break
                key = next_phone(db, skip=skipped)
                if not key:
                    break
                lead = db.get_one(Lead, key, with_for_update=True)
                state = whatsapp.state(db, lead, settings)
                if state.blockers or db.scalar(
                    select(Outreach.id).where(Outreach.lead_id == key).limit(1)
                ):
                    skipped.add(key)
                    continue
                try:
                    message = ai.write_email(
                        drafts.facts_for(lead),
                        settings,
                        providers=prefs["free_providers"],
                        channel="whatsapp",
                    )
                    campaign.validate("", message.body)
                except ai.AiError as exc:
                    if "safe email" not in str(exc):
                        break
                    skipped.add(key)
                    continue
                db.add(
                    Outreach(
                        lead_id=key,
                        channel=channel,
                        stage="prepared",
                        recipient=state.number,
                        prepared_body=message.body,
                        drafted_at=datetime.now(UTC),
                    )
                )
                added += 1
                continue
            if "drafts" not in prefs["enabled"] or "ai" not in prefs["enabled"]:
                break
            made = db.scalar(
                select(func.count())
                .select_from(Outreach)
                .where(Outreach.channel == channel, Outreach.drafted_at >= start)
            )
            if (made or 0) >= prefs["email_goal"] or not available_mailbox(db, settings):
                break
            key = next_lead(db, "daily-email", prefs, skip=skipped)
        if not key:
            break
        try:
            message = drafts.generate(key, settings=settings)
            drafts.save_to_gmail(key, message.subject, message.body, settings=settings)
        except ai.AiError as exc:
            if "safe email" not in str(exc):
                break
            skipped.add(key)
        except drafts.DraftError as exc:
            if any(word in str(exc).lower() for word in ("mailbox", "gmail", "capacity", "limit")):
                break
            skipped.add(key)
        else:
            added += 1
    return added

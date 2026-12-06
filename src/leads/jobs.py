"""One Prefect tick checks persisted due dates and runs only explicitly enabled work."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from typing import Any

from prefect import flow
from sqlalchemy import func, select

from leads.db import finish_run, session_scope, start_run
from leads.models import GeneratedEmail, Lead, Mailbox, Outreach, Run
from leads.workspace import (
    OPERATIONS,
    clock_start,
    controls,
    mailbox_settings,
    next_due,
    next_lead,
    save,
)


def perform(name: str, prefs: dict[str, Any]) -> dict[str, Any]:
    if name == "collection":
        from leads.flows.monthly_collect import monthly_collect

        if prefs.get("finish_current_first"):
            from sqlalchemy import exists, text

            from leads.contact import ACTIVE_SQL
            from leads.web.workflow import remaining

            with session_scope() as db:
                backlog = exists().select_from(Lead).where(text(ACTIVE_SQL), remaining())
                if db.scalar(select(backlog)):
                    return {"existing_leads_remaining": 1}
        return monthly_collect()
    if name == "refresh":
        from leads.pipeline.refresh import run_refresh

        return run_refresh()
    if name == "websites":
        from leads.enrich.check import check_pending

        return check_pending(limit=20, recheck=True)
    if name.endswith("sync"):
        from leads.outreach.gmail_sync import sync

        result: dict[str, Any] = {}
        with session_scope() as db:
            boxes = list(db.scalars(select(Mailbox).where(Mailbox.enabled)))
        for box in boxes:
            with session_scope() as db:
                current = db.get(Mailbox, box.slot)
                assert current
                try:
                    if box.provider == "imap":
                        from leads.outreach.imap_mailbox import synchronize

                        counts = synchronize(box, mailbox_settings(box), name)
                    elif name == "sent_sync":
                        from leads.outreach.inventory import reconcile

                        counts = reconcile(box.slot)
                    else:
                        counts = sync(settings=mailbox_settings(box), slot=box.slot, mode=name)
                    if counts.get("failed"):
                        raise RuntimeError("One or more threads failed synchronization")
                    current.last_sync, current.error = datetime.now(UTC), None
                    result[str(box.slot)] = counts
                except Exception as exc:
                    current.error = type(exc).__name__
                    result[str(box.slot)] = {"error": type(exc).__name__}
        if any("error" in counts for counts in result.values()):
            raise RuntimeError("One or more mailboxes failed synchronization")
        return result

    from leads.outreach import drafts

    with session_scope() as db:
        start = clock_start()
        if name == "ai":
            processed = db.scalar(
                select(func.count())
                .select_from(GeneratedEmail)
                .where(GeneratedEmail.created_at >= start)
            )
        else:
            processed = db.scalar(
                select(func.count())
                .select_from(Outreach)
                .where(Outreach.channel == "email", Outreach.drafted_at >= start)
            )
        if (processed or 0) >= prefs["email_goal"]:
            return {"daily_goal_reached": 1}
        key = next_lead(db, name, prefs)
        if not key:
            return {"eligible": 0}
        saved = drafts.saved_email(db, db.get_one(Lead, key))
    if name == "ai":
        drafts.generate(key)
        return {"generated": 1}
    if saved is None:
        return {"review_required": 1}
    drafts.save_to_gmail(key, saved.subject, saved.body)
    return {"drafted": 1}


def within_session() -> bool:
    """A dated operator session expires even if the host slept through its stop task."""
    cutoff = os.environ.get("WORKER_STOP_AT")
    if not cutoff:
        return True
    end = datetime.fromisoformat(cutoff)
    return end.tzinfo is not None and datetime.now(UTC) < end


@flow(name="workspace-tick", log_prints=True)
def workspace_tick() -> dict[str, Any]:
    if not within_session():
        return {"expired": True}
    now = datetime.now(UTC)
    with session_scope() as db:
        save(db, "heartbeat", {"at": now.isoformat()})
        prefs = controls(db)
    results: dict[str, Any] = {}
    for idx, name in enumerate(OPERATIONS):
        with session_scope() as lock:
            prefs = controls(lock)
            if prefs.get("morning_batches") and name in ("ai", "drafts"):
                continue
            if not within_session() or prefs["paused"] or name not in prefs["enabled"]:
                continue
            if not lock.scalar(select(func.pg_try_advisory_xact_lock(748330 + idx))):
                continue
            previous = lock.scalar(select(func.max(Run.started_at)).where(Run.flow == name))
            if previous and previous + timedelta(minutes=5) > now:
                continue
            if next_due(lock, name, prefs) > datetime.now(UTC):
                continue
            # A stopped worker releases its database lock. Recover its abandoned run
            # before starting the replacement, keeping the last successful due date.
            from sqlalchemy import update

            lock.execute(
                update(Run)
                .where(Run.flow == name, Run.status == "running")
                .values(status="interrupted", finished_at=datetime.now(UTC))
            )
            run_id = start_run(name)
            try:
                results[name] = perform(name, prefs)
            except Exception as exc:
                results[name] = {"error": type(exc).__name__}
                finish_run(run_id, "failed", results[name])
            else:
                deferred = name == "collection" and results[name].get("existing_leads_remaining")
                finish_run(run_id, "deferred" if deferred else "success", results[name])
    return results


@flow(name="daily-preparation", log_prints=True)
def daily_preparation() -> dict[str, int]:
    from leads.daily_queue import prepare_day

    return prepare_day() if within_session() else {"expired": 1}


@flow(name="workspace-statistics", log_prints=True)
def workspace_statistics() -> dict[str, Any]:
    if not within_session():
        return {"expired": True}
    from leads.web.queries import refresh_overview

    with session_scope() as db:
        if controls(db)["paused"] or not db.scalar(select(func.pg_try_advisory_xact_lock(748349))):
            return {"skipped": True}
        report = refresh_overview(db)
        return {"refreshed": report["refreshed_at"], "records": report["quality"]["records"]}

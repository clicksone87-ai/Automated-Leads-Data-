"""Shared workflow predicates, transactional totals and time-limited recycling."""

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import and_, delete, exists, func, or_, select, text
from sqlalchemy.orm import Session

from leads.contact import ACTIVE_SQL, PHONE_SQL
from leads.models import GeneratedEmail, Lead, LeadSource, Mailbox, Outreach, Suppression

RETENTION = timedelta(hours=72)


def pending_email() -> Any:
    return and_(
        Outreach.channel == "email",
        Outreach.gmail_draft_id.is_not(None),
        Outreach.verified_at.is_not(None),
        Outreach.sent_at.is_(None),
        exists()
        .where(Mailbox.slot == Outreach.mailbox_id, Mailbox.provider == "gmail")
        .correlate(Outreach),
    )


def prepared_phone() -> Any:
    return and_(
        Outreach.channel == "whatsapp",
        Outreach.prepared_body.is_not(None),
        Outreach.sent_at.is_(None),
        Outreach.stage != "unreachable",
    )


def processed() -> Any:
    return or_(
        pending_email(),
        prepared_phone(),
        Outreach.sent_at.is_not(None),
        and_(
            Outreach.channel == "email",
            Outreach.gmail_draft_id.is_not(None),
            exists()
            .where(Mailbox.slot == Outreach.mailbox_id, Mailbox.provider == "imap")
            .correlate(Outreach),
        ),
    )


def remaining() -> Any:
    return ~exists().where(Outreach.lead_id == Lead.lead_id, processed())


def phone_eligible() -> list[Any]:
    from leads.models import WorkspaceState

    disabled = select(
        func.jsonb_array_elements_text(WorkspaceState.value["disabled_countries"])
    ).where(WorkspaceState.key == "controls")
    return [
        Lead.country_iso2.is_not(None),
        Lead.country_iso2.not_in(disabled),
        text(PHONE_SQL),
        Lead.whatsapp_permission.is_not(None),
        ~exists().where(Outreach.lead_id == Lead.lead_id, Outreach.stage == "unreachable"),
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
    ]


def summary(db: Session) -> dict[str, Any]:
    from leads.workspace import clock_start, controls

    base = dict(
        db.execute(
            text("SELECT original,remaining,no_site,broken,outdated,working FROM directory_counts")
        )
        .mappings()
        .one()
    )
    # Only identities with successful outreach participate in the subtraction.
    done = select(Outreach.lead_id).where(processed()).distinct().subquery()
    labels: dict[str, Any] = {
        "remaining": text("true"),
        "no_site": or_(
            Lead.website.is_(None),
            Lead.website_status.in_(("verified_none", "none", "redirect_social")),
        ),
        "broken": and_(Lead.website_status == "broken", Lead.assessment_source.is_not(None)),
        "outdated": Lead.website_status == "outdated",
        "working": Lead.website_status == "working",
    }
    deductions = (
        db.execute(
            select(*(func.count().filter(c).label(k) for k, c in labels.items()))
            .select_from(done)
            .join(Lead, Lead.lead_id == done.c.lead_id)
            .where(text(ACTIVE_SQL))
        )
        .mappings()
        .one()
    )
    for k, n in deductions.items():
        base[k] -= n
    visible = Lead.deleted_at.is_(None) & Lead.status.not_in(("archived", "purged"))

    def unique(condition: Any) -> Any:
        return func.count(func.distinct(Outreach.lead_id)).filter(condition)

    fields = {
        "drafts": pending_email(),
        "sent": and_(Outreach.channel == "email", Outreach.sent_at.is_not(None)),
        "prepared": prepared_phone(),
        "to_contact": and_(prepared_phone(), Outreach.whatsapp_opened_at.is_(None)),
        "touched": and_(prepared_phone(), Outreach.whatsapp_opened_at.is_not(None)),
        "contacted": and_(Outreach.channel == "whatsapp", Outreach.sent_at.is_not(None)),
    }
    base.update(
        db.execute(
            select(*(unique(c).label(k) for k, c in fields.items()))
            .select_from(Outreach)
            .join(Lead)
            .where(visible)
        )
        .mappings()
        .one()
    )
    # The first successful event defines the business's processing day, even after a later send.
    first = (
        select(
            Outreach.lead_id,
            func.min(func.coalesce(Outreach.drafted_at, Outreach.sent_at)).label("at"),
        )
        .where(processed())
        .group_by(Outreach.lead_id)
        .subquery()
    )
    today = clock_start()
    base["processed"], base["today"], base["month"] = db.execute(
        select(
            func.count(),
            func.count().filter(first.c.at >= today),
            func.count().filter(first.c.at >= today.replace(day=1)),
        ).select_from(first)
    ).one()
    base["bin"] = db.scalar(
        select(func.count())
        .select_from(Lead)
        .where(Lead.deleted_at > datetime.now(UTC) - RETENTION)
    )
    base["phone"] = db.scalar(
        select(func.count())
        .select_from(Lead)
        .where(text(ACTIVE_SQL), remaining(), *phone_eligible())
    )
    prefs = controls(db)
    base["email_goal"], base["phone_goal"] = prefs["email_goal"], prefs["phone_goal"]
    base["email_permission_on_file"], base["phone_permission_on_file"] = db.execute(
        select(
            exists().where(Lead.email_permission.is_not(None)),
            exists().where(Lead.whatsapp_permission.is_not(None)),
        )
    ).one()
    base["monthly_goal"] = 24 * (prefs["email_goal"] + prefs["phone_goal"])
    base["monthly_remaining"] = max(0, base["monthly_goal"] - base["month"])
    return base


def recycle(db: Session, key: str) -> None:
    db.execute(select(func.pg_advisory_xact_lock(748369)))
    lead = db.get(Lead, key, with_for_update=True)
    if not lead or lead.status == "purged":
        raise HTTPException(404, "Business was removed")
    if lead.status != "archived":
        lead.previous_status, lead.status, lead.deleted_at = (
            lead.status,
            "archived",
            datetime.now(UTC),
        )


def purge_one(db: Session, lead: Lead) -> None:
    from leads.web.workspace_api import exclude

    exclude(db, [lead.lead_id])
    db.execute(delete(LeadSource).where(LeadSource.lead_id == lead.lead_id))
    db.execute(delete(GeneratedEmail).where(GeneratedEmail.lead_id == lead.lead_id))
    # Keep only the stable exclusion identity and any associated communication history.
    for col in Lead.__table__.columns:
        if col.nullable:
            setattr(lead, col.key, None)
    lead.name, lead.status, lead.sources, lead.socials = "Deleted business", "purged", [], {}
    lead.age_unknown, lead.sanctions_hit = True, False


def restore_or_purge(db: Session, key: str, restore: bool) -> None:
    lead = db.get(Lead, key, with_for_update=True)
    if not lead or not lead.deleted_at or lead.status != "archived":
        raise HTTPException(404, "No dated recycle entry")
    if restore:
        if lead.deleted_at + RETENTION <= datetime.now(UTC):
            raise HTTPException(410, "The 72-hour restoration period has expired")
        lead.status, lead.previous_status, lead.deleted_at = (
            lead.previous_status or "active",
            None,
            None,
        )
    else:
        purge_one(db, lead)


def purge_expired(db: Session) -> int:
    rows = list(
        db.scalars(
            select(Lead)
            .where(Lead.status == "archived", Lead.deleted_at <= datetime.now(UTC) - RETENTION)
            .order_by(Lead.deleted_at)
            .limit(100)
            .with_for_update(skip_locked=True)
        )
    )
    for lead in rows:
        purge_one(db, lead)
    return len(rows)

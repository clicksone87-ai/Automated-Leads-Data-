"""Local workspace controls protected by the dashboard's host and mutation middleware."""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from urllib.parse import urlencode, urlparse

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from leads import workspace as ws
from leads.contact import usable_email, usable_phone
from leads.db import lock_leads, session_scope
from leads.models import Lead, Mailbox, Outreach
from leads.outreach import ai, campaign, drafts, whatsapp
from leads.settings import get_settings, load_countries
from leads.web import queries

router = APIRouter(prefix="/api")


def session() -> Iterator[Session]:
    with session_scope() as db:
        yield db


DB = Annotated[Session, Depends(session)]


def business(db: Session, key: str) -> Lead:
    lead = db.get(Lead, key)
    if lead is None:
        raise HTTPException(404, "Business not found")
    return lead


class Preferences(BaseModel):
    morning_batches: bool = False
    finish_current_first: bool = False
    paused: bool = False
    enabled: list[str] = Field(default_factory=list)
    collection_days: int = Field(default=45, ge=1, le=365)
    email_goal: int = Field(default=0, ge=0, le=10000)
    phone_goal: int = Field(default=0, ge=0, le=10000)
    disabled_countries: list[str] = Field(default_factory=list)
    free_providers: list[Literal["groq", "gemini", "openrouter"]] = Field(default_factory=list)


@router.get("/workspace")
def workspace(db: DB) -> dict[str, Any]:
    prefs = ws.controls(db)
    last = queries.last_runs(db)
    return {
        "preferences": prefs,
        "heartbeat": ws.read(db, "heartbeat"),
        "operations": [
            {
                "name": name,
                "enabled": name in prefs["enabled"],
                "last": last.get(name),
                "last_success": ws.last_success(db, name),
                "due": ws.next_due(db, name, prefs) if name in prefs["enabled"] else None,
            }
            for name in ws.OPERATIONS
        ],
        "profile": campaign.profile(),
        "countries": sorted(load_countries()),
    }


@router.post("/preferences")
def preferences(value: Preferences, db: DB) -> dict[str, Any]:
    if set(value.enabled) - set(ws.OPERATIONS) or set(value.disabled_countries) - load_countries():
        raise HTTPException(422, "Unknown operation or country")
    db.execute(select(func.pg_advisory_xact_lock(748365)))
    prefs = {**ws.controls(db), **value.model_dump(exclude_unset=True)}
    ws.save(db, "controls", prefs)
    return prefs


class Profile(BaseModel):
    company: str = Field(min_length=1, max_length=80, pattern=r"^[\w &.-]+$")
    website: str
    behance: str
    fiverr: str
    price: int = Field(ge=1, le=100000)
    services: dict[str, list[str]]


@router.post("/profile")
def update_profile(profile: Profile) -> dict[str, bool]:
    if set(profile.services) != set(campaign.profile()["services"]):
        raise HTTPException(422, "Keep all fourteen service categories.")
    for url in (profile.website, profile.behance, profile.fiverr):
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname or re.search(r"[\s<>]", url):
            raise HTTPException(422, "Use valid HTTPS portfolio links.")
    if any(
        not values or any(not v.strip() or len(v) > 200 for v in values)
        for values in profile.services.values()
    ):
        raise HTTPException(422, "Enter brief descriptions for every service.")
    directory = get_settings().data_dir
    directory.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=directory, delete=False
    ) as out:
        json.dump(profile.model_dump(), out)
    os.replace(out.name, directory / "campaign.json")
    return {"saved": True}


class Evidence(BaseModel):
    channel: Literal["email", "whatsapp"]
    note: str = Field(min_length=8, max_length=500)
    reviewed: Literal[True]


@router.post("/leads/{key}/permission")
def permission(key: str, evidence: Evidence, db: DB) -> dict[str, bool]:
    lead = business(db, key)
    if evidence.channel == "email" and not usable_email(lead.email):
        raise HTTPException(409, "A usable email address is required.")
    if not evidence.note.strip() or len(evidence.note.strip()) < 8:
        raise HTTPException(422, "Describe the source of permission.")
    if evidence.channel == "whatsapp" and not usable_phone(lead.whatsapp_number or lead.phone_e164):
        raise HTTPException(409, "Confirm a valid WhatsApp number.")
    setattr(lead, evidence.channel + "_permission", evidence.note.strip())
    return {"saved": True}


class Review(BaseModel):
    status: Literal["verified_none", "working", "broken", "outdated", "unknown"]
    source: str = Field(min_length=4, max_length=500)
    reason: str = Field(min_length=8, max_length=400)


@router.post("/leads/{key}/assessment")
def review(key: str, body: Review, db: DB) -> dict[str, bool]:
    lead = business(db, key)
    lead.website_status = body.status if body.status != "unknown" else None
    lead.assessment_source, lead.website_reason = body.source, body.reason
    lead.website_checked_at = datetime.now(UTC)
    return {"saved": True}


@router.post("/leads/{key}/archive")
def archive(key: str, db: DB) -> dict[str, bool]:
    lock_leads(db)
    from leads.web.workflow import recycle

    recycle(db, key)
    return {"archived": True}


@router.get("/accounts")
def accounts(db: DB) -> list[dict[str, Any]]:
    result = []
    for box in db.scalars(select(Mailbox).order_by(Mailbox.slot)):
        counts = ws.metrics(db, box.slot)
        result.append(
            {
                **{
                    k: getattr(box, k)
                    for k in (
                        "slot",
                        "email",
                        "label",
                        "provider",
                        "enabled",
                        "draft_limit",
                        "inventory_limit",
                        "operating_limit",
                        "last_sync",
                        "error",
                    )
                },
                **counts,
                "authorized": bool(box.email and ws.authorized(box)),
                "capacity": ws.capacity(box, counts),
            }
        )
    return result


class Account(BaseModel):
    email: str = Field(max_length=254)
    label: str = Field(max_length=80)
    enabled: bool
    provider: Literal["gmail", "imap"] = "gmail"
    draft_limit: int = Field(ge=0, le=10000)
    inventory_limit: int = Field(ge=0, le=100000)
    operating_limit: int = Field(ge=0, le=10000)


@router.post("/accounts/{slot}")
def account(slot: int, value: Account, db: DB) -> dict[str, bool]:
    box = db.get(Mailbox, slot, with_for_update=True)
    if not box:
        raise HTTPException(404, "Mailbox slot not found")
    email = usable_email(value.email)
    if not email or (box.email and box.email != email):
        raise HTTPException(
            422, "Enter a valid address. A connected slot belongs to its original address."
        )
    if db.scalar(select(Mailbox.slot).where(Mailbox.email == email, Mailbox.slot != slot)):
        raise HTTPException(409, "That address already belongs to another slot.")
    if (
        box.email
        and box.provider != value.provider
        and db.scalar(select(Outreach.id).where(Outreach.mailbox_id == slot).limit(1))
    ):
        raise HTTPException(409, "This mailbox owns existing communication history.")
    for name, val in value.model_dump().items():
        setattr(box, name, email if name == "email" else val)
    if box.enabled and not ws.authorized(box):
        raise HTTPException(409, "Authorize a supported account before enabling it.")
    return {"saved": True}


class PhoneAction(BaseModel):
    action: Literal["generate", "save", "open", "contacted", "replied", "unreachable"]
    body: str = Field(default="", max_length=8000)


@router.post("/leads/{key}/phone")
def phone(key: str, payload: PhoneAction, db: DB) -> dict[str, Any]:
    lead = db.get(Lead, key, with_for_update=True)
    if not lead:
        raise HTTPException(404, "Business not found")
    state = whatsapp.state(db, lead, get_settings())
    row = db.scalar(select(Outreach).where(Outreach.lead_id == key, Outreach.channel == "whatsapp"))
    now = datetime.now(UTC)
    if payload.action == "replied" and row and row.sent_at:
        row.replied_at = row.replied_at or now
        return {"replied": True}
    if state.blockers:
        raise HTTPException(409, " ".join(state.blockers))
    if payload.action == "generate":
        providers = ws.controls(db)["free_providers"]
        if not providers:
            raise HTTPException(409, "Confirm a free-tier provider in Settings.")
        try:
            email = ai.write_email(
                drafts.facts_for(lead), get_settings(), providers=providers, channel="whatsapp"
            )
        except ai.AiError as exc:
            raise HTTPException(409, str(exc)) from exc
        body = email.body
    else:
        body = payload.body or (row.prepared_body or "" if row else "")
    if payload.action != "unreachable":
        try:
            campaign.validate("", body or "")
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    if not row:
        if payload.action not in ("generate", "save", "unreachable"):
            raise HTTPException(409, "Prepare this message first.")
        row = Outreach(lead_id=key, channel="whatsapp", stage="prepared", recipient=state.number)
        db.add(row)
    if payload.action == "unreachable":
        row.stage = "unreachable"
    else:
        row.prepared_body = body
        row.drafted_at = row.drafted_at or now
    if payload.action == "contacted":
        row.sent_at = row.sent_at or now
    if payload.action == "open":
        row.whatsapp_opened_at = row.whatsapp_opened_at or now
        return {
            "url": "https://wa.me/"
            + str(state.number).lstrip("+")
            + "?"
            + urlencode({"text": body})
        }
    return {"body": body, "stage": row.stage}


@router.get("/activity/{view}")
def activity(
    view: str,
    db: DB,
    before: int = 0,
    after: int = 0,
    q: str = "",
    country: str = "",
    paged: bool = False,
) -> Any:
    from leads.web.queries import _like
    from leads.web.workflow import pending_email, prepared_phone

    conditions = {
        "drafts": (pending_email(),),
        "sent": (Outreach.channel == "email", Outreach.sent_at.is_not(None)),
        "prepared": (prepared_phone(),),
        "to-contact": (prepared_phone(), Outreach.whatsapp_opened_at.is_(None)),
        "touched": (prepared_phone(), Outreach.whatsapp_opened_at.is_not(None)),
        "contacted": (Outreach.channel == "whatsapp", Outreach.sent_at.is_not(None)),
        "replies": (Outreach.replied_at.is_not(None),),
    }
    if view not in conditions:
        raise HTTPException(404, "Unknown view")
    latest = (
        select(func.max(Outreach.id))
        .where(*conditions[view])
        .group_by(Outreach.lead_id)
        .correlate(None)
    )
    stmt = (
        select(
            Outreach.id,
            Lead.lead_id,
            Lead.name,
            Lead.country_iso2,
            Lead.website,
            Lead.category,
            Lead.website_status,
            Outreach.channel,
            Outreach.recipient,
            Mailbox.email.label("mailbox"),
            Outreach.gmail_message_id,
            Outreach.drafted_at,
            Outreach.whatsapp_opened_at,
            Outreach.sent_at,
            Outreach.replied_at,
        )
        .select_from(Outreach)
        .join(Lead, Lead.lead_id == Outreach.lead_id)
        .outerjoin(Mailbox, Mailbox.slot == Outreach.mailbox_id)
        .where(Lead.status.not_in(("archived", "purged")), Outreach.id.in_(latest))
    )
    if q.strip():
        term = _like(q.strip()[:100])
        stmt = stmt.where(Lead.name.ilike(term) | Outreach.recipient.ilike(term))
    if country:
        stmt = stmt.where(Lead.country_iso2 == country.upper())
    if before:
        stmt = stmt.where(Outreach.id < before)
    if after:
        stmt = stmt.where(Outreach.id > after)
    rows = [
        dict(r)
        for r in db.execute(
            stmt.order_by(Outreach.id.asc() if after else Outreach.id.desc()).limit(51)
        ).mappings()
    ]
    more = len(rows) > 50
    rows = rows[:50]
    if after:
        rows.reverse()
    for r in rows:
        r["service"] = campaign.recommend(r["category"], r["website_status"], r["website"])
    if not paged:
        return rows
    return {
        "rows": rows,
        "next": rows[-1]["id"] if rows and (more or after) else None,
        "previous": rows[0]["id"] if rows and (before or (after and more)) else None,
    }


@router.get("/progress")
def progress(db: DB) -> dict[str, Any]:
    today = ws.clock_start()
    month = today.replace(day=1)
    rows = db.execute(
        select(
            func.count().filter(
                Outreach.channel == "email",
                Outreach.gmail_draft_id.is_not(None),
                Outreach.drafted_at >= today,
            ),
            func.count().filter(Outreach.channel == "email", Outreach.sent_at >= today),
            func.count().filter(
                Outreach.channel == "whatsapp",
                Outreach.prepared_body.is_not(None),
                Outreach.drafted_at >= today,
            ),
            func.count().filter(Outreach.channel == "whatsapp", Outreach.sent_at >= today),
            func.count().filter(Outreach.replied_at >= today),
            func.count(func.distinct(Outreach.lead_id)).filter(Outreach.drafted_at >= month),
        )
    ).one()
    data = dict(
        zip(
            ("drafts", "sent", "prepared", "contacted", "replies", "month_processed"),
            rows,
            strict=True,
        )
    )
    from leads.models import GeneratedEmail

    def processed(start: datetime) -> int:
        actions = (
            select(GeneratedEmail.lead_id)
            .where(GeneratedEmail.created_at >= start)
            .union(
                select(Outreach.lead_id).where(
                    (Outreach.drafted_at >= start)
                    | (Outreach.sent_at >= start)
                    | (Outreach.replied_at >= start)
                )
            )
        )
        return db.scalar(select(func.count()).select_from(actions.subquery())) or 0

    data["processed"] = processed(today)
    data["month_processed"] = processed(month)
    return data


@router.get("/country-work")
def country_work(db: DB) -> dict[str, Any]:
    from sqlalchemy import exists, or_, text

    from leads.contact import EMAIL_SQL, PHONE_SQL
    from leads.models import Suppression

    p = ws.controls(db)
    eligible = (
        select(Lead.country_iso2, func.count())
        .where(
            Lead.status == "active",
            Lead.sanctions_hit.is_(False),
            or_(Lead.email_permission.is_not(None), Lead.whatsapp_permission.is_not(None)),
            or_(
                Lead.email_permission.is_not(None) & text(EMAIL_SQL),
                Lead.whatsapp_permission.is_not(None) & text(PHONE_SQL),
            ),
            Lead.country_iso2.is_not(None),
            Lead.country_iso2.not_in(p["disabled_countries"]),
            ~exists().where(Outreach.lead_id == Lead.lead_id),
            ~exists().where(
                Suppression.email_or_phone.in_(
                    (
                        func.lower(Lead.email),
                        Lead.phone_e164,
                        Lead.whatsapp_number,
                        func.split_part(func.lower(Lead.email), "@", 2),
                    )
                )
            ),
        )
        .group_by(Lead.country_iso2)
    )
    remaining = dict(db.execute(eligible).all())
    outreach = db.execute(
        select(
            Lead.country_iso2,
            func.count().filter(Outreach.gmail_draft_id.is_not(None), Outreach.sent_at.is_(None)),
            func.count(func.distinct(Outreach.lead_id)).filter(Outreach.sent_at.is_not(None)),
        )
        .join(Outreach, Outreach.lead_id == Lead.lead_id)
        .group_by(Lead.country_iso2)
    )
    return {
        "remaining": remaining,
        "outreach": {k: {"drafts": d, "contacted": c} for k, d, c in outreach if k},
    }


def exclude(db: Session, keys: list[str]) -> None:
    from sqlalchemy.dialects.postgresql import insert

    from leads.models import ImportExclusion, LeadSource

    records = [{"source": "lead_id", "record_key": key} for key in keys]
    records.extend(
        {"source": source, "record_key": rid}
        for source, rid in db.execute(
            select(LeadSource.source, LeadSource.source_record_id).where(
                LeadSource.lead_id.in_(keys)
            )
        )
    )
    if records:
        db.execute(insert(ImportExclusion).on_conflict_do_nothing(), records)


def cleanup_keys(db: Session, lock: bool = False) -> list[str]:
    from sqlalchemy import exists, text

    from leads.contact import CONTACT_SQL
    from leads.models import GeneratedEmail, Suppression

    stmt = (
        select(Lead.lead_id)
        .where(
            Lead.status == "active",
            text(f"({CONTACT_SQL}) IS NOT TRUE"),
            ~exists().where(Outreach.lead_id == Lead.lead_id),
            ~exists().where(GeneratedEmail.lead_id == Lead.lead_id),
            ~exists().where(
                Suppression.email_or_phone.in_((func.lower(Lead.email), Lead.phone_e164))
            ),
            Lead.email_permission.is_(None),
            Lead.whatsapp_permission.is_(None),
        )
        .order_by(Lead.lead_id)
        .limit(200)
    )
    return list(db.scalars(stmt.with_for_update() if lock else stmt))


def cleanup_preview(keys: list[str]) -> dict[str, Any]:
    import hashlib

    return {"count": len(keys), "review": hashlib.sha256(json.dumps(keys).encode()).hexdigest()}


@router.get("/cleanup")
def preview(db: DB) -> dict[str, Any]:
    return cleanup_preview(cleanup_keys(db))


class ConfirmBatch(BaseModel):
    review: str
    count: int = Field(ge=1, le=200)
    confirmed: Literal[True]


@router.post("/cleanup")
def cleanup(value: ConfirmBatch, db: DB) -> dict[str, int]:
    from sqlalchemy import delete

    lock_leads(db)
    keys = cleanup_keys(db, lock=True)
    if cleanup_preview(keys) != {"count": value.count, "review": value.review}:
        raise HTTPException(409, "The candidates changed. Review the count again.")
    exclude(db, keys)
    db.execute(delete(Lead).where(Lead.lead_id.in_(keys)))
    return {"removed": len(keys)}


@router.post("/daily-phone")
def daily_phone(db: DB) -> dict[str, Any]:
    key = ws.next_phone(db)
    return {"lead_id": key}


@router.post("/statistics")
def update_statistics(background: BackgroundTasks) -> dict[str, bool]:
    def refresh() -> None:
        with session_scope() as db:
            if db.scalar(select(func.pg_try_advisory_xact_lock(748349))):
                queries.refresh_overview(db)

    background.add_task(refresh)
    return {"queued": True}


@router.get("/workflow-summary")
def workflow_summary(db: DB) -> dict[str, Any]:
    from sqlalchemy import text

    from leads.web.workflow import summary

    db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    return summary(db)


@router.post("/leads/{key}/restore")
def restore_business(key: str, db: DB) -> dict[str, bool]:
    from leads.web.workflow import restore_or_purge

    lock_leads(db)
    restore_or_purge(db, key, True)
    return {"restored": True}


class PurgeConfirmation(BaseModel):
    confirmed: Literal[True]


@router.post("/leads/{key}/purge")
def purge_business(key: str, value: PurgeConfirmation, db: DB) -> dict[str, bool]:
    from leads.web.workflow import restore_or_purge

    lock_leads(db)
    restore_or_purge(db, key, False)
    return {"purged": True}

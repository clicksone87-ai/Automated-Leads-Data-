"""FastAPI app for the local dashboard. Serve it on 127.0.0.1 only: it has no login."""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated, Any

import phonenumbers
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.middleware.trustedhost import TrustedHostMiddleware

from leads.db import session_scope
from leads.export import ATTRIBUTION_LINES, EXPORT_COLUMNS
from leads.models import Lead, Outreach, Suppression
from leads.outreach import ai, drafts, whatsapp
from leads.outreach.ai import AiError
from leads.outreach.phrases import LANGUAGES, lead_language
from leads.settings import Settings, get_settings, load_categories
from leads.web import queries
from leads.web.queries import LeadFilter

STATIC = Path(__file__).parent / "static"
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_CSP = "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; form-action 'self'"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    from leads.web.maintenance import maintain

    async def loop() -> None:
        while True:
            try:
                await asyncio.to_thread(maintain)
            except Exception as exc:
                logging.getLogger(__name__).warning(
                    "Workspace maintenance failed (%s)", type(exc).__name__
                )
            await asyncio.sleep(30)

    task = asyncio.create_task(loop())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(
    lifespan=lifespan, title="Lead dashboard", docs_url=None, redoc_url=None, openapi_url=None
)
# Other sites must not be able to read the leads by pointing their own name at 127.0.0.1.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])


@app.middleware("http")
async def _headers(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    # A page on another site can post here without reading the reply; browsers cannot add
    # this header cross-site without permission.
    if request.method not in ("GET", "HEAD") and request.headers.get("x-requested-with") != "leads":
        return Response("Forbidden", status_code=403)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = _CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


def _session() -> Iterator[Session]:
    with session_scope() as session:
        yield session


DB = Annotated[Session, Depends(_session)]


def _filter(
    q: Annotated[str, Query(max_length=100)] = "",
    country: Annotated[str, Query(max_length=2)] = "",
    category: Annotated[str, Query(max_length=50)] = "",
    city: Annotated[str, Query(max_length=100)] = "",
    source: Annotated[str, Query(max_length=50)] = "",
    year: Annotated[int | None, Query(ge=1900, le=2100)] = None,
    age: Annotated[str, Query(max_length=10)] = "",
    email: Annotated[str, Query(max_length=3)] = "",
    phone: Annotated[str, Query(max_length=3)] = "",
    queue: Annotated[str, Query(max_length=24)] = "",
    service: Annotated[str, Query(max_length=64)] = "",
    website: Annotated[str, Query(max_length=20)] = "",
) -> LeadFilter:
    return LeadFilter(
        q, country, category, city, source, year, age, email, phone, queue, service, website
    )


Filter = Annotated[LeadFilter, Depends(_filter)]


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/overview")
def overview(db: DB) -> dict[str, Any]:
    return {**queries.overview(db), "troubles": []}


@app.get("/api/options")
def options(db: DB) -> dict[str, Any]:
    stats = queries.overview(db)
    from leads.outreach.campaign import profile

    return {
        "services": list(profile()["services"]),
        "categories": load_categories().groups,
        "countries": [r["key"] for r in stats.get("countries", []) if r["key"]],
        "years": [r["key"] for r in reversed(stats.get("years", []))],
        "sources": [r["key"] for r in stats.get("sources", [])],
    }


@app.get("/api/leads")
def leads(
    db: DB,
    f: Filter,
    cursor: Annotated[str, Query(max_length=4096)] = "",
    reverse: bool = False,
    sort: str = "id",
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
) -> dict[str, Any]:
    try:
        return queries.list_leads(db, f, sort, page, cursor, reverse)
    except ValueError as exc:
        raise HTTPException(422, "Invalid page cursor") from exc


def csv_cell(value: Any) -> str:
    """Text for one cell; a leading formula character is neutralised for spreadsheets."""
    if value is None:
        return ""
    cell = ";".join(map(str, value)) if isinstance(value, list) else str(value)
    if cell.startswith(("=", "+", "-", "@", "\t", "\r")) and not re.fullmatch(r"\+\d+", cell):
        return "'" + cell
    return cell


@app.get("/api/leads.csv")
def leads_csv(f: Filter, sort: str = "newest") -> StreamingResponse:
    def lines() -> Iterator[str]:
        buffer = io.StringIO()
        writer = csv.writer(buffer)

        def flush() -> str:
            out = buffer.getvalue()
            buffer.seek(0)
            buffer.truncate()
            return out

        buffer.write("﻿")  # lets Excel read accented names
        writer.writerow(EXPORT_COLUMNS)
        with session_scope() as session:
            for row in queries.stream_leads(session, f, sort, EXPORT_COLUMNS):
                writer.writerow([csv_cell(row[c]) for c in EXPORT_COLUMNS])
                if buffer.tell() > 65_536:
                    yield flush()
        writer.writerow([])
        for line in ATTRIBUTION_LINES:
            writer.writerow([line])
        yield flush()

    return StreamingResponse(
        lines(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="leads.csv"'},
    )


@app.get("/api/leads/{lead_id}")
def lead(lead_id: str, db: DB) -> dict[str, Any]:
    data = queries.lead_detail(db, lead_id)
    if data is None:
        raise HTTPException(404, "Lead not found")
    data["suppressed"] = queries.is_suppressed(
        db,
        data["email"],
        data["phone_e164"],
        data["whatsapp_number"],
        (data["email"] or "").rpartition("@")[2],
    )
    return data


def setup_state(settings: Settings) -> dict[str, bool]:
    sender = settings.sender
    return {
        "gmail": settings.google_signed_in and bool(settings.gmail_account),
        "ai": any(key for _, key in ai.services(settings)),
        "sender": not drafts.warnings(settings) and sender.company not in ("", "Your Company"),
        "sheet": bool(settings.google_sheet_id),
    }


@app.get("/api/leads/{lead_id}/email")
def email_panel(lead_id: str, db: DB) -> dict[str, Any]:
    lead_row = db.get(Lead, lead_id)
    if lead_row is None:
        raise HTTPException(404, "Lead not found")
    settings = get_settings()
    state = setup_state(settings)
    language = lead_language(lead_row.name, lead_row.country_iso2)
    from leads.workspace import available_mailbox

    saved = drafts.saved_email(db, lead_row)
    return {
        "to": lead_row.email,
        "language": LANGUAGES[language].name if language in LANGUAGES else None,
        "email": {"subject": saved.subject, "body": saved.body} if saved else None,
        "blockers": drafts.blockers(db, lead_row, settings),
        "warnings": drafts.warnings(settings),
        "ai": state["ai"],
        "gmail": available_mailbox(db) is not None,
        "drafted": bool(
            db.scalar(
                select(Outreach.id)
                .where(
                    Outreach.lead_id == lead_id,
                    Outreach.channel == "email",
                    Outreach.gmail_draft_id.is_not(None),
                    Outreach.sent_at.is_(None),
                )
                .limit(1)
            )
        ),
    }


@app.post("/api/leads/{lead_id}/email")
def write(lead_id: str, again: bool = False) -> dict[str, str]:
    try:
        email = drafts.generate(lead_id, again=again)
    except (drafts.DraftError, AiError) as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"subject": email.subject, "body": email.body}


class DraftText(BaseModel):
    subject: str = Field(max_length=300)
    body: str = Field(max_length=10_000)


@app.post("/api/leads/{lead_id}/draft", status_code=201)
def save_draft(lead_id: str, text: DraftText) -> dict[str, str]:
    try:
        draft_id = drafts.save_to_gmail(lead_id, text.subject, text.body)
    except (drafts.DraftError, RuntimeError) as exc:
        raise HTTPException(409, str(exc)) from exc
    queries.clear_cache()
    return {"draft_id": draft_id}


def _lead_or_404(db: Session, lead_id: str) -> Lead:
    lead_row = db.get(Lead, lead_id)
    if lead_row is None:
        raise HTTPException(404, "Lead not found")
    return lead_row


@app.get("/api/leads/{lead_id}/whatsapp")
def whatsapp_panel(lead_id: str, db: DB) -> dict[str, Any]:
    recorded = db.scalar(
        select(Outreach).where(Outreach.lead_id == lead_id, Outreach.channel == "whatsapp")
    )
    current = whatsapp.state(db, _lead_or_404(db, lead_id), get_settings())
    return {
        "contacted": bool(recorded and recorded.sent_at),
        "replied_whatsapp": bool(recorded and recorded.replied_at),
        "number": current.number,
        "text": current.text,
        "language": LANGUAGES[current.language].name if current.language in LANGUAGES else None,
        "replied": current.replied,
        "public": current.public,
        "opened_at": current.opened_at,
        "blockers": current.blockers,
        "warnings": current.warnings,
    }


@app.post("/api/leads/{lead_id}/whatsapp", status_code=201)
def whatsapp_opened(lead_id: str, db: DB) -> dict[str, Any]:
    try:
        opened = whatsapp.record_opened(db, _lead_or_404(db, lead_id), get_settings())
    except whatsapp.WhatsAppError as exc:
        raise HTTPException(409, str(exc)) from exc
    queries.clear_cache()
    return {"opened_at": opened}


@app.get("/api/outreach")
def outreach(
    db: DB, before: int = 0, limit: Annotated[int, Query(ge=1, le=100)] = 50
) -> list[dict[str, Any]]:
    return queries.list_outreach(db, limit, before)


@app.get("/api/suppression")
def suppression(db: DB) -> list[dict[str, Any]]:
    return queries.list_suppression(db)


class OptOut(BaseModel):
    contact: str


def normalise_contact(value: str) -> str | None:
    """Lower-cased email or E.164 phone, the two forms the suppression list stores."""
    value = value.strip()
    if _EMAIL.fullmatch(value):
        return value.lower()
    try:
        number = phonenumbers.parse(value, None)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(number):
        return None
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


@app.post("/api/suppression", status_code=201)
def add_suppression(body: OptOut, db: DB) -> dict[str, str]:
    contact = normalise_contact(body.contact)
    if contact is None:
        raise HTTPException(422, "Enter an email, or a phone number starting with + and country")
    if db.get(Suppression, contact) is None:
        db.add(Suppression(email_or_phone=contact, reason="manual"))
        db.commit()  # the page reloads the list as soon as this call answers
        queries.clear_cache()
    return {"contact": contact}


@app.get("/api/setup")
def setup(db: DB) -> dict[str, Any]:
    from leads import workspace

    settings = get_settings()
    stats = queries.overview(db)
    last = queries.last_runs(db)
    prefs = workspace.controls(db)
    return {
        "state": setup_state(settings),
        "warnings": drafts.warnings(settings),
        "schedule": [
            {"name": name, "enabled": name in prefs["enabled"], "last": last.get(name)}
            for name in workspace.OPERATIONS
        ],
        "timezone": settings.timezone,
        "auto_drafts": "drafts" in prefs["enabled"] and not prefs["paused"],
        "countries": settings.collect.countries,
        "since": settings.since,
        "drafts_per_day": prefs["email_goal"],
        "followup_after_days": None,
        "include_unknown_age": settings.include_unknown_age,
        "checked": stats.get("totals", {}).get("checked"),
        "total": stats.get("totals", {}).get("total"),
        "last_checked": stats.get("refreshed_at"),
        "sources": [
            {"name": name, "enabled": settings.source_enabled(name)} for name in settings.sources
        ],
    }


from leads.web.mailbox_auth import router as mailbox_router  # noqa: E402
from leads.web.workspace_api import router as workspace_router  # noqa: E402

app.include_router(workspace_router)
app.include_router(mailbox_router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

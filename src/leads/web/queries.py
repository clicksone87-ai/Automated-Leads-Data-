"""Read queries behind the dashboard."""

from __future__ import annotations

import base64
import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Select, and_, exists, func, or_, select, text
from sqlalchemy.orm import Session

from leads.contact import ACTIVE_SQL, EMAIL_SQL, PHONE_SQL, usable_email, usable_phone
from leads.models import Lead, LeadSource, LeadStatus, Outreach, Run, Suppression, WorkspaceState

SEARCH_DOCUMENT = " || chr(31) || ".join(
    f"coalesce({name}, '')" for name in ("name", "email", "domain", "phone_e164", "postcode")
)
PAGE_SIZE = 50
LIST_COLUMNS = (
    "lead_id", "name", "category", "category_group", "country_iso2", "city", "phone_e164",
    "email", "website", "domain", "website_status", "website_reason", "website_checked_at",
    "created_date", "age_source", "age_unknown", "sources", "assessment_source", "deleted_at",
)  # fmt: skip
SORTS: dict[str, tuple[Any, ...]] = {
    "id": (Lead.lead_id,),
    "newest": (Lead.age_unknown, Lead.created_date.desc().nulls_last(), Lead.lead_id),
    "oldest": (Lead.age_unknown, Lead.created_date.asc().nulls_last(), Lead.lead_id),
    "name": (Lead.name, Lead.lead_id),
    "city": (Lead.city.asc().nulls_last(), Lead.lead_id),
}


@dataclass(frozen=True, slots=True)
class LeadFilter:
    q: str = ""
    country: str = ""
    category: str = ""
    city: str = ""
    source: str = ""
    year: int | None = None
    age: str = ""  # known | unknown
    email: str = ""  # yes | no
    phone: str = ""  # yes | no
    queue: str = ""
    service: str = ""
    website: str = ""  # listed | not_listed | unchecked | a WebsiteStatus value


def _like(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _present(column: Any, choice: str) -> list[ColumnElement[bool]]:
    if choice == "yes":
        return [column.is_not(None)]
    return [column.is_(None)] if choice == "no" else []


def conditions(f: LeadFilter) -> list[ColumnElement[bool]]:
    """WHERE clauses for a filter. Closed and sanctioned businesses never show."""
    where: list[ColumnElement[bool]] = [
        text(ACTIVE_SQL),  # type: ignore[list-item]
    ]
    if term := f.q.strip():
        pattern = _like(term)
        from sqlalchemy import String, literal_column

        match = literal_column(SEARCH_DOCUMENT, String()).ilike(pattern, escape="\\")
        if len(term) >= 5 and f.queue != "deleted":
            # Resolve selective text matches through the trigram index before the ordered page.
            matched = (
                select(Lead.lead_id)
                .where(text(ACTIVE_SQL), match)
                .cte("search_matches")
                .prefix_with("MATERIALIZED")
            )
            where.append(Lead.lead_id.in_(select(matched.c.lead_id)))
        else:
            where.append(match)
    if f.country:
        where.append(Lead.country_iso2 == f.country.upper())
    if f.category:
        where.append(Lead.category_group == f.category)
    if f.city.strip():
        where.append(Lead.city.ilike(_like(f.city.strip()), escape="\\"))
    if f.source:
        where.append(Lead.sources.contains([f.source]))
    if f.year:
        where.append(Lead.age_unknown.is_(False))
        where.append(Lead.created_date.between(date(f.year, 1, 1), date(f.year, 12, 31)))
    if f.age in ("known", "unknown"):
        where.append(Lead.age_unknown.is_(f.age == "unknown"))
    for expression, choice in ((EMAIL_SQL, f.email), (PHONE_SQL, f.phone)):
        if choice in ("yes", "no"):
            where.append(text(f"({expression}) IS {'TRUE' if choice == 'yes' else 'NOT TRUE'}"))  # type: ignore[arg-type]
    from leads.web.workflow import phone_eligible, remaining

    if f.queue != "deleted":
        where.append(remaining())
    if f.queue == "phone":
        where.extend(phone_eligible())
    if f.queue == "eligible":
        where.extend(
            [
                or_(
                    Lead.email_permission.is_not(None) & text(EMAIL_SQL),
                    Lead.whatsapp_permission.is_not(None) & text(PHONE_SQL),
                ),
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
            ]
        )
    if f.queue == "new":
        where.append(~exists().where(Outreach.lead_id == Lead.lead_id))
    if f.queue == "deleted":
        from datetime import UTC, datetime, timedelta

        where[0] = Lead.status == "archived"
        where.append(Lead.deleted_at > datetime.now(UTC) - timedelta(hours=72))
    if f.service:
        from leads.outreach.campaign import service_expression

        where.append(service_expression() == f.service)
    if f.website == "no_site":
        where.append(
            or_(
                Lead.website.is_(None),
                Lead.website_status.in_(("verified_none", "none", "redirect_social")),
            )
        )
    elif f.website == "broken":
        where.append(and_(Lead.website_status == "broken", Lead.assessment_source.is_not(None)))
    elif f.website == "listed":
        where.append(Lead.website.is_not(None))
    elif f.website == "not_listed":
        where.append(Lead.website.is_(None))
    elif f.website == "unchecked":
        where.append(Lead.website_checked_at.is_(None))
    elif f.website == "unsure":
        where.append(Lead.website_status.is_(None))
        where.append(Lead.website_checked_at.is_not(None))
    elif f.website:
        where.append(Lead.website_status == f.website)
    return where


def _rows(f: LeadFilter, sort: str, names: tuple[str, ...]) -> Select[Any]:
    return (
        select(*(getattr(Lead, n) for n in names))
        .where(and_(*conditions(f)))
        .order_by(*SORTS.get(sort, SORTS["newest"]))
    )


def list_leads(
    session: Session, f: LeadFilter, sort: str, page: int, cursor: str = "", reverse: bool = False
) -> dict[str, Any]:
    """Seek after the last displayed sort values, including the stable business id."""
    choices: dict[str, list[tuple[Any, bool]]] = {
        "newest": [(Lead.age_unknown, False), (Lead.created_date, True)],
        "oldest": [(Lead.age_unknown, False), (Lead.created_date, False)],
        "name": [(Lead.name, False)],
        "city": [(Lead.city, False)],
    }
    keys = [*choices.get(sort, []), (Lead.lead_id, False)]
    stmt = _rows(f, sort, LIST_COLUMNS).order_by(None)
    if cursor:
        try:
            values = json.loads(base64.urlsafe_b64decode(cursor))
            if not isinstance(values, list) or len(values) != len(keys):
                raise ValueError
            prefix: list[Any] = []
            clauses = []
            for (col, desc), value in zip(keys, values, strict=True):
                if value is not None and col.key == "created_date":
                    value = date.fromisoformat(value)
                if col.key == "age_unknown" and type(value) is not bool:
                    raise ValueError
                if (
                    col.key not in ("created_date", "age_unknown")
                    and value is not None
                    and not isinstance(value, str)
                ):
                    raise ValueError
                if value is None:
                    if reverse:
                        clauses.append(and_(*prefix, col.is_not(None)))
                else:
                    from sqlalchemy import literal

                    rhs = literal(value)
                    cmp = col < rhs if desc != reverse else col > rhs
                    clauses.append(
                        and_(
                            *prefix, cmp if reverse or not col.nullable else or_(cmp, col.is_(None))
                        )
                    )
                prefix.append(col.is_not_distinct_from(value))
            stmt = stmt.where(or_(*clauses))
        except (TypeError, ValueError, UnicodeError) as exc:
            raise ValueError("Invalid page cursor") from exc
    elif page > 1:
        # Older API clients can still request numbered pages.
        stmt = stmt.offset((page - 1) * PAGE_SIZE)
    for col, descending in keys:
        order = col.desc() if descending != reverse else col.asc()
        stmt = stmt.order_by(order.nulls_first() if reverse else order.nulls_last())
    rows = [dict(r) for r in session.execute(stmt.limit(PAGE_SIZE + 1)).mappings()]
    more = len(rows) > PAGE_SIZE
    rows = rows[:PAGE_SIZE]
    if reverse:
        rows.reverse()
    keys_on_page = [r["lead_id"] for r in rows]
    from leads.models import Mailbox

    history = session.execute(
        select(
            Outreach.lead_id,
            Outreach.channel,
            Outreach.gmail_draft_id,
            Outreach.prepared_body,
            Outreach.sent_at,
            Outreach.replied_at,
            Mailbox.email.label("mailbox"),
        )
        .outerjoin(Mailbox, Mailbox.slot == Outreach.mailbox_id)
        .where(Outreach.lead_id.in_(keys_on_page))
        .order_by(Outreach.id)
    )
    by_id = {r["lead_id"]: r for r in rows}
    for event in history:
        r = by_id[event.lead_id]
        if event.mailbox:
            r["mailbox"] = event.mailbox
        if event.sent_at:
            r["contact_status"] = "Contacted"
        if event.replied_at:
            r["contact_status"] = "Replied"
        if event.gmail_draft_id and not event.sent_at:
            r["draft_status"] = "Gmail draft"
        if event.prepared_body and not event.sent_at:
            r["draft_status"] = "WhatsApp prepared"

    def token(row: dict[str, Any]) -> str:
        payload = json.dumps([row[c.key] for c, _ in keys], default=str).encode()
        return base64.urlsafe_b64encode(payload).decode()

    return {
        "page": page,
        "page_size": PAGE_SIZE,
        "total": len(rows) if not more and page == 1 and not cursor else None,
        "next": token(rows[-1]) if rows and (more or reverse) else None,
        "previous": token(rows[0]) if rows and page > 1 else None,
        "leads": [_lead_row(r) for r in rows],
    }


def stream_leads(
    session: Session, f: LeadFilter, sort: str, names: tuple[str, ...]
) -> Iterator[dict[str, Any]]:
    for row in session.execute(_rows(f, sort, names)).yield_per(2000).mappings():
        yield _lead_row(dict(row))


def _lead_row(row: dict[str, Any]) -> dict[str, Any]:
    # An unknown age stores the day we first saw the business, which is not its opening date.
    from leads.outreach.campaign import recommend

    if "email" in row:
        row["email"] = usable_email(row["email"])
    if "phone_e164" in row and not usable_phone(row["phone_e164"]):
        row["phone_e164"] = None
    if row.get("website_status") in ("broken", "outdated") and not row.get("assessment_source"):
        row["website_status"] = "unverified"
    row["service"] = recommend(row.get("category"), row.get("website_status"), row.get("website"))
    if row.get("age_unknown"):
        row["created_date"] = None
    return row


def lead_detail(session: Session, lead_id: str) -> dict[str, Any] | None:
    columns = (
        *LIST_COLUMNS, "whatsapp_number", "whatsapp_evidence", "socials",
        "address", "region", "postcode", "first_seen", "last_seen", "phone_type", "status",
        "sanctions_hit", "lawful_basis_note", "email_permission", "whatsapp_permission",
    )  # fmt: skip
    record = (
        session.execute(
            select(*(getattr(Lead, c) for c in columns)).where(
                Lead.lead_id == lead_id, Lead.status != "purged"
            )
        )
        .mappings()
        .first()
    )
    if not record:
        return None
    data = _lead_row(dict(record))
    data["source_records"] = [
        dict(r)
        for r in session.execute(
            select(LeadSource.source, LeadSource.source_record_id, LeadSource.fetched_at)
            .where(LeadSource.lead_id == lead_id)
            .order_by(LeadSource.source)
        ).mappings()
    ]
    data["outreach"] = [
        dict(r)
        for r in session.execute(
            select(
                Outreach.stage, Outreach.channel, Outreach.drafted_at, Outreach.sent_at,
                Outreach.replied_at, Outreach.bounced, Outreach.opted_out, Outreach.whatsapp_opened_at,
            ).where(Outreach.lead_id == lead_id)
        ).mappings()
    ]  # fmt: skip
    return data


def is_suppressed(session: Session, *values: str | None) -> bool:
    keys = [v.lower() for v in values if v]
    return bool(
        keys and session.scalar(select(exists().where(Suppression.email_or_phone.in_(keys))))
    )


def list_outreach(session: Session, limit: int = 50, before: int = 0) -> list[dict[str, Any]]:
    stmt = (
        select(
            Outreach.id, Outreach.lead_id, Lead.name, Lead.email,
            Outreach.recipient, Outreach.channel, Outreach.stage,
            Outreach.drafted_at, Outreach.sent_at, Outreach.replied_at, Outreach.bounced,
            Outreach.opted_out, Outreach.followup_due_at,
        )
        .join(Lead, Lead.lead_id == Outreach.lead_id)
        .where(Outreach.id < before if before else Outreach.id > 0)
        .order_by(Outreach.id.desc())
        .limit(limit)
    )  # fmt: skip
    return [dict(r) for r in session.execute(stmt).mappings()]


def list_suppression(session: Session, limit: int = 500) -> list[dict[str, Any]]:
    stmt = (
        select(Suppression.email_or_phone, Suppression.reason, Suppression.added_at)
        .order_by(Suppression.added_at.desc())
        .limit(limit)
    )
    return [dict(r) for r in session.execute(stmt).mappings()]


_VISIBLE = ACTIVE_SQL


def overview(session: Session) -> dict[str, Any]:
    snapshot = session.get(WorkspaceState, "overview")
    if snapshot:
        extra = session.get(WorkspaceState, "opportunities")
        return {**(extra.value if extra else {}), **snapshot.value}
    return {"pending": True}


def refresh_overview(session: Session) -> dict[str, Any]:
    """Only the background statistics job scans the lead and source tables."""
    from fastapi.encoders import jsonable_encoder

    def rows(sql: str) -> list[dict[str, Any]]:
        return [dict(r) for r in session.execute(text(sql)).mappings()]

    # Aggregate small groups in one parallel scan, then roll them up in memory.
    groups = rows(f"""
        SELECT country_iso2, category_group,
            CASE WHEN NOT age_unknown THEN extract(year FROM created_date)::int END AS year,
            CASE WHEN website_checked_at IS NOT NULL
                 THEN coalesce(website_status,'unsure') END AS site,
            count(*) AS total, count(*) FILTER (WHERE usable_mail) AS email,
            count(*) FILTER (WHERE usable_tel) AS phone,
            count(*) FILTER (WHERE usable_mail AND usable_tel) AS both,
            count(*) FILTER (WHERE website IS NULL) AS no_website,
            count(*) FILTER (WHERE NOT age_unknown AND usable_mail AND website IS NULL) AS best
        FROM (SELECT *, {EMAIL_SQL} AS usable_mail, {PHONE_SQL} AS usable_tel
              FROM leads WHERE {_VISIBLE}) a GROUP BY 1,2,3,4""")
    from collections import Counter, defaultdict

    totals: Counter[str] = Counter()
    countries: dict[Any, Counter[str]] = defaultdict(Counter)
    categories: dict[Any, Counter[str]] = defaultdict(Counter)
    years: Counter[int] = Counter()
    websites: Counter[str] = Counter()
    for group in groups:
        measures = {k: group[k] for k in ("total", "email", "phone", "both", "no_website", "best")}
        measures["checked"] = group["total"] if group["site"] else 0
        measures["dated"] = group["total"] if group["year"] else 0
        measures["dated_email"] = group["email"] if group["year"] else 0
        totals.update(measures)
        countries[group["country_iso2"]].update(measures)
        categories[group["category_group"]].update(measures)
        if group["year"]:
            years[group["year"]] += group["total"]
        if group["site"]:
            websites[group["site"]] += group["total"]

    def ranked(values: dict[Any, Counter[str]]) -> list[dict[str, Any]]:
        return sorted(({"key": k, **v} for k, v in values.items()), key=lambda r: -r["total"])

    result = {
        "totals": {
            k: totals[k]
            for k in (
                "total",
                "email",
                "phone",
                "both",
                "no_website",
                "best",
                "checked",
                "dated",
                "dated_email",
            )
        },
        "countries": ranked(countries),
        "categories": ranked(categories),
        "years": [{"key": y, "total": n} for y, n in sorted(years.items())],
        "websites": [{"key": k, "total": n} for k, n in websites.most_common()],
        "cities": rows(
            f"SELECT city AS key,count(*) AS total FROM leads WHERE {_VISIBLE} "
            "AND city IS NOT NULL GROUP BY 1 ORDER BY 2 DESC LIMIT 10"
        ),
        "outreach": rows(
            "SELECT count(drafted_at) AS drafted, count(sent_at) AS sent, "
            "count(replied_at) AS replied, count(*) FILTER (WHERE bounced) AS bounced "
            "FROM outreach WHERE channel = 'email'"
        )[0],
        "opted_out": rows("SELECT count(*) AS n FROM suppression")[0]["n"],
        "sources": rows(
            "SELECT source AS key, count(*) AS records, max(fetched_at) AS last_fetched "
            "FROM lead_sources GROUP BY 1 ORDER BY 2 DESC"
        ),
        "runs": [
            dict(r)
            for r in session.execute(
                select(Run.flow, Run.status, Run.started_at, Run.finished_at, Run.counts)
                .where(Run.flow.not_in(("gmail-sync", "backup-check")))
                .order_by(Run.started_at.desc())
                .limit(10)
            ).mappings()
        ],
    }
    result["quality"] = rows(f"""
        SELECT count(*) AS records,
            count(*) FILTER (WHERE em AND ph) AS both,
            count(*) FILTER (WHERE em AND NOT ph) AS email_only,
            count(*) FILTER (WHERE ph AND NOT em) AS phone_only,
            count(*) FILTER (WHERE NOT ph AND NOT em) AS neither,
            count(*) FILTER (WHERE (email IS NOT NULL AND NOT em) OR
                (phone_e164 IS NOT NULL AND NOT ph)) AS invalid,
            count(*) FILTER (WHERE status='archived') AS archived
        FROM (SELECT email,phone_e164,status,({EMAIL_SQL}) IS TRUE AS em,
                ({PHONE_SQL}) IS TRUE AS ph FROM leads) a
    """)[0]
    result.update(opportunity_counts(session))
    result["refreshed_at"] = datetime.now(UTC).isoformat()
    session.merge(WorkspaceState(key="overview", value=jsonable_encoder(result)))
    return result


def opportunity_counts(session: Session) -> dict[str, Any]:
    from collections import Counter

    from leads.outreach.campaign import recommend

    groups = session.execute(
        text(f"""
        SELECT category, website_status, website IS NOT NULL AS listed, count(*) AS n
        FROM leads WHERE {ACTIVE_SQL} GROUP BY 1,2,3
    """)
    )
    counts: Counter[str] = Counter()
    for category, status, listed, n in groups:
        counts[recommend(category, status, "listed" if listed else None)] += n
    # Shared contact details alone are not enough to identify a duplicate business.
    duplicates = session.scalar(
        text("""
        SELECT coalesce(sum(records-1),0)::bigint FROM (
          SELECT count(*) records FROM leads WHERE email IS NOT NULL
          GROUP BY country_iso2,lower(name),lower(email) HAVING count(*)>1
        ) AS candidates""")
    )
    return {
        "services": [{"key": key, "total": n} for key, n in counts.most_common()],
        "possible_duplicate_records": duplicates,
    }


def last_runs(session: Session) -> dict[str, dict[str, Any]]:
    """Newest run of every flow."""
    stmt = (
        select(Run.flow, Run.status, Run.started_at, Run.finished_at, Run.counts)
        .distinct(Run.flow)
        .order_by(Run.flow, Run.started_at.desc())
    )
    return {r["flow"]: dict(r) for r in session.execute(stmt).mappings()}


def troubles(session: Session) -> list[str]:
    """What needs the user's attention, in plain words."""
    names = {
        "gmail-sync": "Gmail sync",
        "daily-drafts": "The daily check",
        "monthly-collect": "The monthly collect",
        "backup-check": "The backup check",
    }
    found = [
        f"{names[flow]} failed on its last run."
        for flow, run in last_runs(session).items()
        if flow in names and run["status"] == "failed"
    ]
    waiting = session.scalar(
        select(exists().where(Lead.website_checked_at.is_(None), Lead.status == LeadStatus.ACTIVE))
    )
    last = session.scalar(select(func.max(Lead.website_checked_at)))
    if waiting and last and datetime.now(UTC) - last > timedelta(hours=2):
        found.append("Website checks have stopped.")
    return found


def clear_cache() -> None:
    """The workspace snapshot is updated by the statistics job."""

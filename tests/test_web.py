from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

import leads.db as db
from leads.models import Base, Lead, Suppression
from leads.settings import Settings
from leads.web import queries
from leads.web.app import app, csv_cell, normalise_contact

URL = os.environ.get("TEST_DATABASE_URL")


def test_page_and_headers() -> None:
    response = TestClient(app).get("/")
    assert response.status_code == 200
    assert "default-src 'self'" in response.headers["content-security-policy"]


def test_other_hosts_are_refused() -> None:
    assert TestClient(app).get("/", headers={"Host": "evil.example"}).status_code == 400


def test_cross_site_post_is_refused() -> None:
    response = TestClient(app).post("/api/suppression", json={"contact": "a@example.com"})
    assert response.status_code == 403


def test_csv_cells_cannot_be_formulas() -> None:
    assert csv_cell("=1+1") == "'=1+1"
    assert csv_cell("+447700900123") == "+447700900123"
    assert csv_cell(["a", "b"]) == "a;b"
    assert csv_cell(None) == ""


def test_normalise_contact() -> None:
    assert normalise_contact(" Info@Example.COM ") == "info@example.com"
    assert normalise_contact("+44 20 7946 0018") == "+442079460018"
    assert normalise_contact("02079460018") is None
    assert normalise_contact("hello") is None


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    if not URL:
        pytest.skip("TEST_DATABASE_URL not set")
    assert URL.rsplit("/", 1)[-1].endswith("_test"), "refusing to wipe a non-test database"
    settings = Settings(database_url=URL)
    monkeypatch.setattr(db, "get_settings", lambda: settings)
    db.get_engine.cache_clear()
    db.get_sessionmaker.cache_clear()
    queries.clear_cache()
    with db.get_engine().begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        Base.metadata.drop_all(conn)
        Base.metadata.create_all(conn)
    with db.session_scope() as s:
        s.add_all(
            [
                Lead(lead_id="a", name="100% Cafe", country_iso2="GB", city="Leeds",
                     email="cafe@fixture.example", created_date=date(2020, 5, 1),
                     category_group="food_drink", sources=["overture"]),
                Lead(lead_id="b", name="Bob Shop", phone_e164="+35312345678", country_iso2="IE", website="https://bob.ie",
                     domain="bob.ie", created_date=date(2026, 1, 1), age_unknown=True,
                     sources=["foursquare"]),
                Lead(lead_id="c", name="Closed", country_iso2="GB", status="closed"),
                Lead(lead_id="d", name="Sanctioned", country_iso2="GB", sanctions_hit=True),
            ]
        )  # fmt: skip
    with db.session_scope() as s:
        queries.refresh_overview(s)
    yield TestClient(app)
    db.get_engine().dispose()
    db.get_engine.cache_clear()
    db.get_sessionmaker.cache_clear()
    queries.clear_cache()


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("", {"a", "b"}),
        ("q=100%25", {"a"}),
        ("q=_ob", set()),
        ("country=ie", {"b"}),
        ("year=2020", {"a"}),
        ("year=2026", set()),
        ("age=unknown", {"b"}),
        ("email=yes", {"a"}),
        ("website=not_listed", {"a"}),
        ("source=foursquare", {"b"}),
    ],
)
def test_lead_filters(client: TestClient, query: str, expected: set[str]) -> None:
    data = client.get(f"/api/leads?{query}").json()
    assert {r["lead_id"] for r in data["leads"]} == expected
    assert data["total"] == len(expected)


def test_first_seen_is_not_shown_as_opening_date(client: TestClient) -> None:
    assert client.get("/api/leads/b").json()["created_date"] is None
    assert "2026-01-01" not in client.get("/api/leads.csv?age=unknown").text


def test_known_dates_sort_before_first_seen_ones(client: TestClient) -> None:
    leads = client.get("/api/leads?sort=newest").json()["leads"]
    assert [r["lead_id"] for r in leads] == ["a", "b"]


def test_email_needs_a_checked_website(client: TestClient) -> None:
    assert any("permission" in b for b in client.get("/api/leads/a/email").json()["blockers"])
    response = client.post("/api/leads/a/email", headers={"X-Requested-With": "leads"})
    assert response.status_code == 409
    assert client.get("/api/leads/zzz/email").status_code == 404


def test_overview_and_setup(client: TestClient) -> None:
    totals = client.get("/api/overview").json()["totals"]
    assert (totals["total"], totals["dated"], totals["best"]) == (2, 1, 1)
    assert client.get("/api/setup").json()["checked"] == 0
    assert client.get("/api/options").json()["years"] == [2020]


def test_opt_out_is_stored_once(client: TestClient) -> None:
    for _ in range(2):
        response = client.post(
            "/api/suppression",
            json={"contact": "Cafe@fixture.example"},
            headers={"X-Requested-With": "leads"},
        )
        assert response.status_code == 201
    with db.session_scope() as s:
        assert s.query(Suppression).count() == 1
    assert client.get("/api/leads/a").json()["suppressed"] is True


def _whatsapp_leads() -> None:
    from datetime import UTC, datetime

    from leads.models import Outreach

    with db.session_scope() as s:
        s.add_all(
            [
                Lead(lead_id="w1", name="Replied Cafe", country_iso2="GB",
                     email="w1@example.com", phone_e164="+447700900123", phone_type="mobile"),
                Lead(lead_id="w2", name="Shows WhatsApp", country_iso2="GB",
                     whatsapp_number="+447700900456"),
                Lead(lead_id="w3", name="Landline Only", country_iso2="GB",
                     email="w3@example.com", phone_e164="+442079460018", phone_type="landline"),
            ]
        )  # fmt: skip
        s.flush()
        now = datetime.now(UTC)
        s.add_all(
            [
                Outreach(lead_id="w1", stage="replied", recipient="w1@example.com",
                         drafted_at=now, sent_at=now, replied_at=now),
                Outreach(lead_id="w3", stage="replied", recipient="w3@example.com",
                         drafted_at=now, sent_at=now, replied_at=now),
            ]
        )  # fmt: skip


def test_whatsapp_for_any_phone_number(client: TestClient) -> None:
    _whatsapp_leads()
    no_phone = client.get("/api/leads/a/whatsapp").json()
    assert "There is no phone or WhatsApp number for this business." in no_phone["blockers"]

    replied = client.get("/api/leads/w1/whatsapp").json()
    assert any("permission" in reason for reason in replied["blockers"])
    assert not replied["text"]
    for lead_id in ("w2", "w3"):
        panel = client.get(f"/api/leads/{lead_id}/whatsapp").json()
        assert panel["blockers"] and not panel["text"]


def test_whatsapp_open_requires_a_prepared_message(client: TestClient) -> None:
    _whatsapp_leads()
    headers = {"X-Requested-With": "leads"}
    with db.session_scope() as s:
        s.get_one(
            Lead, "w2"
        ).whatsapp_permission = "Confirmed WhatsApp permission for an agreed proposal."
    assert client.post("/api/leads/w2/whatsapp", headers=headers).status_code == 409
    from leads.outreach.campaign import footer, price_line, profile

    p = profile()
    body = "Hi team,\n\n" + price_line(p) + "\n\n" + footer(p)
    for action in ("save", "open", "contacted", "replied"):
        result = client.post(
            "/api/leads/w2/phone", headers=headers, json={"action": action, "body": body}
        )
        assert result.status_code == 200, result.text
        if action == "open":
            assert result.json()["url"].startswith("https://wa.me/")
            assert not client.get("/api/activity/contacted").json()
            assert not client.get("/api/activity/to-contact").json()
            assert client.get("/api/activity/touched").json()[0]["whatsapp_opened_at"]
    assert len(client.get("/api/activity/contacted").json()) == 1
    assert not client.get("/api/activity/touched").json()


def test_whatsapp_respects_opt_out(client: TestClient) -> None:
    _whatsapp_leads()
    with db.session_scope() as s:
        s.add(Suppression(email_or_phone="+447700900456", reason="manual"))
    assert "This contact has opted out." in client.get("/api/leads/w2/whatsapp").json()["blockers"]


def test_bidirectional_cursor_keeps_ties_and_nulls(client: TestClient) -> None:
    with db.session_scope() as s:
        s.add_all(
            Lead(
                lead_id=f"page-{n:03}",
                name="Shared name",
                country_iso2="GB",
                email=f"page{n}@fixture.example",
                city="Leeds" if n % 2 else None,
                created_date=date(2020, 1, 1) if n % 3 else None,
                age_unknown=bool(n % 3),
            )
            for n in range(107)
        )
    for sort in ("id", "name", "city", "oldest", "newest"):
        first = client.get("/api/leads", params={"sort": sort}).json()
        second = client.get(
            "/api/leads", params={"sort": sort, "page": 2, "cursor": first["next"]}
        ).json()
        back = client.get(
            "/api/leads",
            params={"sort": sort, "page": 1, "cursor": second["previous"], "reverse": True},
        ).json()
        assert first["leads"] == back["leads"]
        assert {r["lead_id"] for r in first["leads"]}.isdisjoint(
            r["lead_id"] for r in second["leads"]
        )
    assert client.get("/api/leads?cursor=garbage").status_code == 422


def test_uncontactable_archive_and_confirmed_cleanup(client: TestClient) -> None:
    from leads.models import ImportExclusion, LeadSource

    headers = {"X-Requested-With": "leads"}
    with db.session_scope() as s:
        s.add(Lead(lead_id="empty", name="Empty", email="test@example.com"))
        s.flush()
        s.add(LeadSource(lead_id="empty", source="fixture", source_record_id="original"))
    assert "empty" not in {r["lead_id"] for r in client.get("/api/leads").json()["leads"]}
    preview = client.get("/api/cleanup").json()
    assert preview["count"] > 0
    assert (
        client.post(
            "/api/cleanup", headers=headers, json={**preview, "count": 999, "confirmed": True}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/cleanup", headers=headers, json={**preview, "confirmed": True}
        ).status_code
        == 200
    )
    with db.session_scope() as s:
        assert s.get(ImportExclusion, ("fixture", "original"))
        assert s.get(Lead, "a") and s.get(Lead, "empty") is None
    assert client.post("/api/leads/a/archive", headers=headers).status_code == 200
    assert {r["lead_id"] for r in client.get("/api/leads?queue=deleted").json()["leads"]} == {"a"}


def test_country_rotation_and_due_dates(client: TestClient) -> None:
    import uuid
    from datetime import UTC, datetime, timedelta

    from leads.models import Run
    from leads.workspace import controls, next_due, next_lead

    with db.session_scope() as s:
        for country in ("FR", "IE", "GB"):
            s.add(
                Lead(
                    lead_id="eligible-" + country,
                    name=country,
                    country_iso2=country,
                    email=f"shop@{country.lower()}.example",
                    email_permission="Approved for local campaign",
                    website_status="working",
                )
            )
        now = datetime.now(UTC)
        s.add(Run(run_id=uuid.uuid4(), flow="collection", finished_at=now, status="success"))
        s.add(
            Run(
                run_id=uuid.uuid4(),
                flow="collection",
                finished_at=now + timedelta(days=1),
                status="failed",
            )
        )
        s.flush()
        prefs = controls(s)
        assert next_due(s, "collection", prefs) == now + timedelta(days=45)
        assert [next_lead(s, "ai", prefs) for _ in range(3)] == [
            "eligible-FR",
            "eligible-GB",
            "eligible-IE",
        ]
    with db.session_scope() as s:
        assert next_lead(s, "ai", {**prefs, "disabled_countries": ["FR"]}) == "eligible-GB"


def test_confirmed_work_recycling_and_expiration(client: TestClient) -> None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    from leads.models import ImportExclusion, Mailbox, Outreach
    from leads.web.workflow import purge_expired

    headers = {"X-Requested-With": "leads"}
    now = datetime.now(UTC)
    with db.session_scope() as session:
        session.add(Mailbox(slot=1, provider="gmail", email="owner@fixture.example"))
        session.flush()
        session.add(
            Outreach(
                lead_id="a",
                channel="email",
                stage="first",
                mailbox_id=1,
                recipient="cafe@fixture.example",
                drafted_at=now,
                gmail_draft_id="fixture",
            )
        )
    def ids() -> set[str]:
        return {r["lead_id"] for r in client.get("/api/leads").json()["leads"]}

    assert "a" in ids()
    assert not client.get("/api/activity/drafts?paged=true").json()["rows"]
    with db.session_scope() as session:
        row = session.scalars(select(Outreach)).one()
        row.verified_at = now
    assert "a" not in ids()
    assert len(client.get("/api/activity/drafts?paged=true").json()["rows"]) == 1
    with db.session_scope() as session:
        session.scalars(select(Outreach)).one().sent_at = now
    assert "a" not in ids()
    assert not client.get("/api/activity/drafts").json()
    assert len(client.get("/api/activity/sent").json()) == 1
    assert client.post("/api/leads/a/archive", headers=headers).is_success
    assert not client.get("/api/activity/sent").json()
    assert client.post("/api/leads/a/restore", headers=headers).is_success
    assert "a" not in ids()
    assert len(client.get("/api/activity/sent").json()) == 1
    assert client.post("/api/leads/a/archive", headers=headers).is_success
    with db.session_scope() as session:
        session.get_one(Lead, "a").deleted_at = now - timedelta(hours=72, seconds=1)
        session.get_one(Lead, "c").status = "archived"
    assert client.post("/api/leads/a/restore", headers=headers).status_code == 410
    with db.session_scope() as session:
        assert purge_expired(session) == 1
        assert session.get_one(Lead, "a").email is None
        assert session.get_one(Lead, "c").status == "archived"
        assert session.scalars(select(Outreach)).one().sent_at == now
        assert session.get(ImportExclusion, ("lead_id", "a"))


def test_outreach_history_beyond_two_hundred(client: TestClient) -> None:
    from datetime import UTC, datetime

    from leads.models import Outreach

    with db.session_scope() as session:
        for i in range(212):
            key = f"test-{i}"
            session.add(Lead(lead_id=key, name=f"Fixture {i}", country_iso2="US"))
            session.add(
                Outreach(lead_id=key, channel="email", stage="first", sent_at=datetime.now(UTC))
            )
    path = "/api/activity/sent?paged=true&country=US&q=fixture"
    page = client.get(path).json()
    seen = {r["id"] for r in page["rows"]}
    while page["next"]:
        page = client.get(path + "&before=" + str(page["next"])).json()
        current = {r["id"] for r in page["rows"]}
        assert not current & seen
        seen.update(current)
    assert len(seen) == 212


def test_counts_track_business_identity_and_directory_changes(client: TestClient) -> None:
    from datetime import UTC, datetime
    from pathlib import Path
    from runpy import run_path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    from leads.models import Mailbox, Outreach
    from leads.web.workflow import recycle, restore_or_purge, summary

    migration = run_path(str(Path(__file__).parents[1] / "migrations/versions/0010_remaining.py"))
    with db.session_scope() as s:
        with Operations.context(MigrationContext.configure(s.connection())):
            migration["install_counts"]()
        baseline = summary(s)
        now = datetime.now(UTC)
        s.add(Mailbox(slot=1, provider="gmail"))
        s.flush()
        o = Outreach(lead_id="a", channel="email", stage="reserving", mailbox_id=1)
        s.add(o)
        s.flush()
        assert summary(s)["remaining"] == baseline["remaining"]
        o.stage, o.gmail_draft_id, o.verified_at, o.drafted_at = "first", "id", now, now
        s.flush()
        for sent in (False, True):
            if sent:
                o.sent_at = now
                s.flush()
            totals = summary(s)
            assert totals["remaining"] == baseline["remaining"] - 1
            assert totals["processed"] == 1 and totals["today"] == 1
            assert totals["drafts"] == int(not sent) and totals["sent"] == int(sent)
        recycle(s, "a")
        s.flush()
        assert summary(s)["bin"] == 1
        restore_or_purge(s, "a", True)
        s.flush()
        assert summary(s)["remaining"] == baseline["remaining"] - 1
        s.add(Lead(lead_id="recent", name="Fresh business", email="info@fixture.example"))
        s.flush()
        assert summary(s)["original"] == baseline["original"] + 1
        assert summary(s)["remaining"] == baseline["remaining"]
        s.rollback()

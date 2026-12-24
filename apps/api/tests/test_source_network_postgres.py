"""Several sources at once: switching them on, one job from two sources, and the
storage stop. No network."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from conftest import SHIPPED_APPROVALS
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker
from test_search_api_postgres import ADMIN_TOKEN, make_client

from screed_api.applications.service import _job_facts
from screed_api.catalogue import capacity
from screed_api.catalogue.links import shown_listings
from screed_api.config import Settings
from screed_api.ingestion import approvals
from screed_api.ingestion.connectors import build_default_registry
from screed_api.ingestion.contracts import JobCandidate
from screed_api.ingestion.persistence import PreparedCandidate, SourceContext, write_batch
from screed_api.ingestion.readiness import may_enable
from screed_api.ingestion.runs import finish_run, start_run
from screed_api.models import Job, JobSource, Source
from screed_api.notifications.cards import load_cards
from screed_api.worker.runner import Worker

pytestmark = pytest.mark.postgres
NOW = datetime(2026, 12, 24, 12, tzinfo=UTC)
HEADERS = {"Authorization": f"Bearer {ADMIN_TOKEN}"}


def settings(**values: Any) -> Settings:
    return Settings(_env_file=None, **{"environment": "production", **values})


@pytest.fixture
def shipped(monkeypatch: pytest.MonkeyPatch, no_source_approvals: None) -> None:
    monkeypatch.setattr(approvals, "APPROVED_SOURCES", SHIPPED_APPROVALS)


def start_worker(factory: sessionmaker[Session], config: Settings) -> Worker:
    worker = Worker(factory, config, build_default_registry(config), now=lambda: NOW)
    worker.start()
    return worker


def sources(factory: sessionmaker[Session]) -> dict[str, Source]:
    """Live sources; the synthetic ones are always registered switched on."""
    with factory() as session:
        live = select(Source).where(Source.source_kind == "live")
        return {s.source_key: s for s in session.scalars(live)}


# --- switching sources on ------------------------------------------------------------------


def test_production_switches_on_permitted_sources_once(
    shipped: None, pg_session_factory: sessionmaker[Session]
) -> None:
    start_worker(pg_session_factory, settings())
    found = sources(pg_session_factory)
    on = {key for key, source in found.items() if source.is_enabled}
    registry = build_default_registry(settings())
    ready = {
        k
        for k in registry.keys()
        if k in SHIPPED_APPROVALS and registry.descriptor(k).credentials_configured
    }
    assert on == ready and {"jobicy", "himalayas", "remoteok"} <= on
    assert not found["weworkremotely"].is_enabled  # built and tested, but not permitted

    # An operator's decision, with or without a reason, outlives every later start.
    with pg_session_factory() as session, session.begin():
        session.execute(
            update(Source)
            .where(Source.source_key == "remoteok")
            .values(is_enabled=False, enabled_changed_at=NOW)
        )
    start_worker(pg_session_factory, settings())
    assert not sources(pg_session_factory)["remoteok"].is_enabled


def test_a_restored_database_keeps_its_sources_off(
    shipped: None, pg_session_factory: sessionmaker[Session]
) -> None:
    start_worker(pg_session_factory, settings(ingestion_auto_enable_sources=False))
    with pg_session_factory() as session, session.begin():
        session.execute(update(Source).values(disabled_reason="Restored from a backup"))
    start_worker(pg_session_factory, settings())
    assert not any(s.is_enabled for s in sources(pg_session_factory).values())


@pytest.mark.parametrize("environment", ["local", "test", "staging", "preview"])
def test_nothing_is_switched_on_outside_production(shipped: None, environment: str) -> None:
    config = settings(environment=environment)
    registry = build_default_registry(config)
    assert not any(may_enable(registry.descriptor(key), config) for key in registry.keys())


# --- one job, several sources --------------------------------------------------------------


def add_source(session: Session, key: str, **policy: Any) -> SourceContext:
    source = Source(source_key=key, display_name=key.title(), source_kind="live", policy=policy)
    session.add(source)
    session.flush()
    return SourceContext(source.id, urls_identify_jobs=True, store_raw_payload=False)


def write(session: Session, source: SourceContext, at: datetime, **values: Any) -> None:
    run = start_run(
        session, session.get(Source, source.source_id), at, "test", min_start_interval_seconds=0
    )
    candidate = JobCandidate(
        **{"external_id": "1", "title": "Data Engineer", "company_name": "Example Corp", **values}
    )
    write_batch(
        session,
        source=source,
        run_id=run,
        observed_at=at,
        prepared=[PreparedCandidate(candidate, None)],
    )
    finish_run(session, source_id=source.source_id, run_id=run, status="succeeded", now=at)


def two_boards(session: Session) -> tuple[SourceContext, SourceContext, UUID]:
    """One job listed by two boards that each demand their own link and credit."""
    first = add_source(
        session, "first", attribution_required=True, attribution_text="First board",
        attribution_url="https://first.example",
    )  # fmt: skip
    second = add_source(
        session, "second", attribution_required=True, attribution_text="Second board",
        attribution_url="https://second.example",
    )  # fmt: skip
    write(session, first, NOW, original_url="https://first.example/1", description="First text")
    write(session, second, NOW, original_url="https://second.example/1", description="Second text")
    job_id = session.scalar(select(JobSource.job_id).where(JobSource.source_id == first.source_id))
    other = session.scalar(select(JobSource.job_id).where(JobSource.source_id == second.source_id))
    session.execute(update(JobSource).where(JobSource.job_id == other).values(job_id=job_id))
    session.execute(update(Job).where(Job.id == other).values(duplicate_of_job_id=job_id))
    return first, second, job_id


def shown(session: Session, job_id: UUID) -> tuple[str | None, str | None, str]:
    session.expire_all()
    listing = shown_listings(session, [job_id])[job_id]
    card = load_cards(session, [job_id])[job_id]
    assert (card.apply_url, card.source_credit) == (listing.apply_url, listing.credit)
    job = session.get(Job, job_id)
    if listing.apply_url:  # an application records the link the candidate was shown
        assert _job_facts(session, job)["application_url"] == listing.apply_url
    return listing.apply_url, listing.credit, job.description


def test_text_credit_and_apply_link_always_come_from_one_source(
    pg_session_factory: sessionmaker[Session],
) -> None:
    client = make_client(pg_session_factory)
    with pg_session_factory() as session, session.begin():
        _, second, job_id = two_boards(session)
        # The second board's own page is seen first, but the job shows the first board's text.
        session.execute(
            update(JobSource)
            .where(JobSource.source_id == second.source_id)
            .values(first_seen_at=NOW - timedelta(days=1))
        )
        assert shown(session, job_id) == ("https://first.example/1", "First board", "First text")

    body = client.get(f"/v1/jobs/{job_id}").json()
    assert body["apply_url"] == "https://first.example/1"
    assert body["source_credit"]["name"] == "First board"
    # Both boards stay on the page, each with its own untouched link and credit.
    assert {(x["original_url"], x["attribution"]) for x in body["listings"]} == {
        ("https://first.example/1", "First board"),
        ("https://second.example/1", "Second board"),
    }


def test_the_remaining_source_takes_over_when_the_first_drops_the_job(
    pg_session_factory: sessionmaker[Session],
) -> None:
    with pg_session_factory() as session, session.begin():
        first, second, job_id = two_boards(session)
        session.execute(
            update(JobSource)
            .where(JobSource.source_id == first.source_id)
            .values(missing_since=NOW)
        )
        # At once: never the second board's link under the first board's credit.
        assert shown(session, job_id)[:2] == ("https://second.example/1", "Second board")

        # At its next import, unchanged, the second board's text replaces the first's.
        later = NOW + timedelta(hours=1)
        write(
            session, second, later,
            original_url="https://second.example/1", description="Second text",
        )  # fmt: skip
        assert shown(session, job_id) == ("https://second.example/1", "Second board", "Second text")
        assert session.get(Job, job_id).primary_source_id == second.source_id

        # The first board listing it again does not take it back and forth.
        write(session, first, later, original_url="https://first.example/1", description="Changed")
        assert shown(session, job_id)[1:] == ("Second board", "Second text")


# --- storage -------------------------------------------------------------------------------


def test_imports_stop_before_the_storage_limit(
    shipped: None, pg_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = start_worker(pg_session_factory, settings())
    monkeypatch.setattr(httpx.Client, "send", lambda *a, **k: pytest.fail("a request was sent"))
    monkeypatch.setattr(capacity, "database_bytes", lambda session: 900 * capacity.MIB)
    [run] = worker.run_due(only="ingest:remoteok").ran
    assert run["status"] == "failed" and "storage_limit" in run["error"]
    assert "900 MB" in run["error"]


# --- the operator's catalogue --------------------------------------------------------------


def test_catalogue_joins_research_with_what_was_imported(
    shipped: None, pg_session_factory: sessionmaker[Session]
) -> None:
    client = make_client(pg_session_factory)
    url = "/v1/admin/sources/catalogue"
    assert client.get(url).status_code == 401
    start_worker(pg_session_factory, settings())
    with pg_session_factory() as session, session.begin():
        source = session.scalar(select(Source).where(Source.source_key == "remoteok"))
        write(
            session,
            SourceContext(source.id, True, False),
            NOW,
            original_url="https://remoteok.com/1",
        )

    items = {row["key"]: row for row in client.get(url, headers=HEADERS).json()["items"]}
    [remoteok] = items["remoteok"]["sources"]
    assert remoteok["is_enabled"] and remoteok["last_success_at"]
    assert {"fetched", "inserted", "updated", "rejected", "expired"} <= remoteok.keys()
    # A test database proves nothing about production, so this is "enabled", not "verified".
    assert items["remoteok"]["stage"] == 7
    assert items["moledao"]["sources"] == [] and not items["moledao"]["approved"]

    only = client.get(url, params={"permission": "prohibited"}, headers=HEADERS).json()
    assert only["total"] == len(only["items"]) > 5
    assert {row["permission"] for row in only["items"]} == {"prohibited"}
    assert client.get(url, params={"stage": 9}, headers=HEADERS).status_code == 422


def test_a_vacancy_posted_again_is_mentioned_and_never_merged(
    pg_session_factory: sessionmaker[Session],
) -> None:
    client = make_client(pg_session_factory)
    names = {
        "again": {"title": "Data Engineer (m/f/d)"},
        "elsewhere": {"title": "Data Engineer", "country_code": "KE"},
        "other_title": {"title": "Senior Data Engineer"},
        "other_company": {"company_name": "Another Corp"},
    }
    with pg_session_factory() as session, session.begin():
        board = add_source(session, "first")
        write(session, board, NOW - timedelta(days=40), external_id="old",
              original_url="https://first.example/old")  # fmt: skip
        old = session.scalar(select(Job.id))
        ended = NOW - timedelta(days=5)
        session.execute(
            update(Job).values(status="closed", closed_reason="delisted", closed_at=ended)
        )
        for name, values in names.items():
            write(session, board, NOW, external_id=name,
                  original_url=f"https://first.example/{name}", **values)  # fmt: skip
        ids = dict(session.execute(select(JobSource.external_job_id, JobSource.job_id)).all())

    def earlier(name: str) -> str | None:
        return client.get(f"/v1/jobs/{ids[name]}").json()["earlier_posting_closed_at"]

    assert len(set(ids.values())) == 5  # five vacancies stay five
    assert datetime.fromisoformat(earlier("again")) == ended
    assert [earlier(n) for n in ("old", "elsewhere", "other_title", "other_company")] == [None] * 4
    with pg_session_factory() as session, session.begin():
        assert session.get(Job, old).status == "closed"
        # Too long ago to mean anything; and a merged duplicate was never a posting of its own.
        session.execute(
            update(Job).where(Job.id == old).values(closed_at=NOW - timedelta(days=200))
        )
    assert earlier("again") is None
    with pg_session_factory() as session, session.begin():
        session.execute(
            update(Job).where(Job.id == old).values(closed_at=ended, closed_reason="duplicate")
        )
    assert earlier("again") is None

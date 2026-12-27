"""Several sources at once: switching them on and off, one failing, one job from two
sources, and the storage stop. No network."""

from __future__ import annotations

import copy
import dataclasses
import json
import logging
import random
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from conftest import SHIPPED_APPROVALS, SHIPPED_OPEN_PERMISSIONS
from feed_board_answers import teaching
from sqlalchemy import String, cast, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker
from support import FakeClock
from test_search_api_postgres import ADMIN_TOKEN, make_client
from test_source_expansion_unit import (
    PLATSBANKEN_AD,
    REMOTEOK_JOB,
    himalayas_page,
    jobsly_job,
)

from screed_api.applications.service import _job_facts
from screed_api.catalogue import capacity
from screed_api.catalogue.links import shown_listings
from screed_api.config import Settings
from screed_api.ingestion import approvals, cli, readiness
from screed_api.ingestion.connectors import build_default_registry
from screed_api.ingestion.connectors.feed_boards import BOARDS, feed_board_connectors
from screed_api.ingestion.connectors.national_boards import national_board_connectors
from screed_api.ingestion.connectors.remote_boards import remote_board_connectors
from screed_api.ingestion.contracts import AuthorizationStatus, JobCandidate
from screed_api.ingestion.persistence import PreparedCandidate, SourceContext, write_batch
from screed_api.ingestion.pipeline import IngestionPipeline
from screed_api.ingestion.registry import ConnectorRegistry, SourceNotRunnable, sync_source
from screed_api.ingestion.resilience import Clock
from screed_api.ingestion.runs import finish_run, start_run
from screed_api.models import Job, JobSource, ScheduledTask, Source, SourceRun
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
    for key, question in SHIPPED_OPEN_PERMISSIONS.items():
        monkeypatch.setitem(approvals.OPEN_PERMISSIONS, key, question)


def start_worker(factory: sessionmaker[Session], config: Settings) -> Worker:
    worker = Worker(factory, config, build_default_registry(config), now=lambda: NOW)
    worker.start()
    return worker


def sources(factory: sessionmaker[Session]) -> dict[str, Source]:
    """Live sources; the synthetic ones are always registered switched on."""
    with factory() as session:
        live = select(Source).where(Source.source_kind == "live")
        return {s.source_key: s for s in session.scalars(live)}


# --- switching sources on, and one source failing -----------------------------------------

NEW_SOURCES = ("himalayas", "jobsly", "platsbanken", "remoteok")
NEW = set(NEW_SOURCES)


class Providers:
    """All four providers behind one fake network; ``broken`` hosts answer 500."""

    def __init__(self) -> None:
        self.broken: set[str] = set()
        self.asked: set[str] = set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        self.asked.add(host)
        if host in self.broken:
            return httpx.Response(500)
        if host == "jobs.ly":
            return httpx.Response(200, text=f"<jobs>{jobsly_job(1)}{jobsly_job(2)}</jobs>")
        if host == "himalayas.app":
            return httpx.Response(200, json=himalayas_page())
        if host == "remoteok.com":
            # The notice, a good job, and records no parser should trip over.
            broken = {**REMOTEOK_JOB, "id": "2", "url": "https://evil.example/2"}
            return httpx.Response(
                200, json=[{"legal": "terms"}, REMOTEOK_JOB, broken, "text", {"id": 3}]
            )
        return httpx.Response(200, json={"hits": [PLATSBANKEN_AD]})


class Network:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory
        self.providers = Providers()
        self.now = NOW
        config = settings()
        transport = httpx.MockTransport(self.providers)
        registry = ConnectorRegistry()
        for descriptor, make in remote_board_connectors(
            config, transport=transport
        ) + national_board_connectors(config, transport=transport):
            registry.register(descriptor, make)
        clock = FakeClock()
        self.worker = Worker(
            factory,
            config,
            registry,
            now=lambda: self.now,
            pipeline_factory=lambda: IngestionPipeline(
                factory,
                config,
                clock=Clock(clock.monotonic, clock.sleep),
                rng=random.Random(1),
                now=lambda: self.now,
            ),
        )
        self.worker.start()

    def switch(self, key: str, enabled: bool, *, acknowledged: bool | None = None) -> int:
        body: dict[str, Any] = {"enabled": enabled} | ({} if enabled else {"reason": "test"})
        if acknowledged is None:
            acknowledged = key in SHIPPED_OPEN_PERMISSIONS
        if acknowledged:
            body["acknowledge_open_permission"] = True
        return (
            make_client(self.factory)
            .post(f"/v1/admin/sources/{key}/status", headers=HEADERS, json=body)
            .status_code
        )

    def run(self) -> dict[str, str]:
        """Each source's status; one with an open permission is only scheduled while on."""
        self.worker.start()  # as every scheduled run of the worker does
        ran = self.worker.run_due().ran
        return dict.fromkeys(SHIPPED_OPEN_PERMISSIONS.keys() & NEW, "skipped") | {
            r["task_key"].removeprefix("ingest:"): r["status"]
            for r in ran
            if r["task_key"].startswith("ingest:")
        }

    def runs(self) -> dict[str, tuple[int, int, int, int]]:
        """Fetched, inserted, unchanged and rejected of each source's latest run."""
        with self.factory() as session:
            rows = session.execute(
                select(Source.source_key, SourceRun)
                .join(SourceRun, SourceRun.source_id == Source.id)
                .order_by(SourceRun.started_at)
            )
            return {
                key: (r.fetched_count, r.inserted_count, r.unchanged_count, r.rejected_count)
                for key, r in rows
            }


@pytest.fixture
def withheld(shipped: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Three built sources as they were until 2026-12-25: one the owner withheld, one held
    back because of its data, one without approval."""
    monkeypatch.setattr(approvals, "APPROVED_SOURCES", SHIPPED_APPROVALS - set(WITHHELD))
    monkeypatch.setitem(approvals.WITHHELD_SOURCES, "remoteok", "Nothing was given in writing.")
    [board] = [b for b in BOARDS if b.key == "pythonorg"]
    held = dataclasses.replace(board, held_back="Held back: some jobs led to missing pages")
    monkeypatch.setitem(readiness.PROVIDERS, "pythonorg", readiness._feed_board(held))


@pytest.fixture
def network(shipped: None, pg_session_factory: sessionmaker[Session]) -> Network:
    return Network(pg_session_factory)


def test_a_release_starts_no_source_by_itself(network: Network) -> None:
    """Approved in code and in production, yet nothing runs until an operator says so."""
    assert network.run() == dict.fromkeys(NEW_SOURCES, "skipped")
    network.worker.start()  # nor does a later start change that
    assert network.providers.asked == set()
    assert not any(s.is_enabled for s in sources(network.factory).values())


def test_a_source_that_is_off_stays_off_on_every_path(
    shipped: None,
    pg_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Schedule, retry after a failure, "run now", the command line and the tasks that
    reprocess stored jobs: none of them sends a request for a source that is off."""
    sent: list[str] = []

    def refuse(self: httpx.HTTPTransport, request: httpx.Request, **_: Any) -> httpx.Response:
        sent.append(str(request.url))
        raise AssertionError("a request was sent")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    config = Settings(
        _env_file=None,
        environment="production",
        adzuna_countries=["za"],
        adzuna_app_id="id",
        adzuna_app_key="key",
        web3career_api_token="token",
        usajobs_api_key="key",
        usajobs_email="ops@screed.example",
        ingestion_greenhouse_boards=[{"token": "acme", "company": "Acme"}],
    )
    registry = build_default_registry(config)
    live = [k for k in registry.keys() if registry.descriptor(k).kind.value == "live"]
    now = [NOW]
    worker = Worker(pg_session_factory, config, registry, now=lambda: now[0])
    worker.start()

    def ingests() -> dict[str, str]:
        ran = worker.run_due().ran
        return {r["task_key"]: r["status"] for r in ran if r["task_key"].startswith("ingest:")}

    scheduled = ingests()
    assert scheduled and set(scheduled.values()) == {"skipped"}

    # A job the source brought earlier, and a task that failed before the switch went off.
    with pg_session_factory() as session, session.begin():
        jobicy = session.scalars(select(Source).where(Source.source_key == "jobicy")).one()
        context = SourceContext(jobicy.id, urls_identify_jobs=True, store_raw_payload=False)
        write(session, context, NOW - timedelta(days=9), original_url="https://jobicy.com/jobs/1")
        session.execute(
            update(ScheduledTask)
            .where(ScheduledTask.task_type == "ingest")
            .values(consecutive_failures=2, next_run_at=NOW)
        )
        session.execute(update(ScheduledTask).values(next_run_at=NOW))
    assert ingests() == scheduled  # the retry, together with lifecycle and reclassify

    client = make_client(pg_session_factory, now=NOW)
    for key in live:
        url = f"/v1/admin/tasks/ingest:{key}/run-now"
        assert client.post(url, headers=HEADERS).status_code in (404, 409)
    now[0] += timedelta(minutes=1)
    assert ingests() == {}  # refused, so nothing was brought forward

    monkeypatch.setattr(cli, "get_settings", lambda: config)
    monkeypatch.setattr(cli, "require_safe_production", lambda *a, **k: None)
    monkeypatch.setattr(cli, "configure_logging", lambda *a: None)
    monkeypatch.setattr(cli, "build_default_registry", lambda: registry)
    monkeypatch.setattr(cli, "get_session_factory", lambda: pg_session_factory)
    for key in live:
        assert cli.main(["run", key]) == 2
        error = json.loads(capsys.readouterr().err.splitlines()[-1])["error"]
        assert error in ("source_disabled", "source_not_approved")

    assert sent == []
    with pg_session_factory() as session:
        assert not any(
            session.scalars(select(Source.is_enabled).where(Source.source_kind == "live"))
        )
        runs = select(func.count()).select_from(SourceRun).where(SourceRun.trigger != "test")
        assert session.scalar(runs) == 0


def test_each_source_has_its_own_switch(network: Network) -> None:
    assert network.switch("jobsly", True) == 200
    assert network.run() == dict.fromkeys(NEW_SOURCES, "skipped") | {"jobsly": "succeeded"}
    assert network.providers.asked == {"jobs.ly"}
    assert network.switch("jobsly", False) == 200
    network.worker.start()
    network.now += timedelta(hours=7)
    assert network.run() == dict.fromkeys(NEW_SOURCES, "skipped")


@pytest.mark.parametrize("key", ["pythonorg", "remoteok", "weworkremotely"])
def test_an_unapproved_source_is_refused_by_the_switch_and_never_asked(
    withheld: None,
    pg_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    key: str,
) -> None:
    """Built, and even with terms that permit it, a source without approval stays off."""

    def refuse(*args: Any) -> httpx.Response:
        raise AssertionError("a request was sent")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    worker = start_worker(pg_session_factory, settings())
    client = make_client(pg_session_factory, now=NOW)
    url = f"/v1/admin/sources/{key}/status"
    assert client.post(url, headers=HEADERS, json={"enabled": True}).status_code == 409
    body = {"enabled": True, "acknowledge_open_permission": True}
    assert client.post(url, headers=HEADERS, json=body).status_code == 409
    items = client.get("/v1/admin/sources/readiness", headers=HEADERS).json()["items"]
    [row] = [r for r in items if r["source_key"] == key]
    assert (row["authorization_status"], row["is_enabled"], row["runnable"]) == (
        "pending_review", False, False,
    )  # fmt: skip
    assert row["readiness_state"] == "awaiting_approval"
    worker.run_due()
    if key == "pythonorg":
        assert "missing pages" in repr(row["blockers"])
        # Not even a row that is already switched on, e.g. in a restored database, runs.
        with pg_session_factory() as session, session.begin():
            session.execute(update(Source).where(Source.source_key == key).values(is_enabled=True))
        worker.start()
        with pg_session_factory() as session, session.begin():
            session.execute(update(ScheduledTask).values(next_run_at=NOW))
        assert f"ingest:{key}" not in {r["task_key"] for r in worker.run_due().ran}
        [(_, make)] = [p for p in feed_board_connectors(settings()) if p[0].source_key == key]
        with pytest.raises(SourceNotRunnable):
            IngestionPipeline(pg_session_factory, settings()).run(make(), trigger="test")
    with pg_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(SourceRun)) == 0


SEVEN = {
    "himalayas": "himalayas.app",
    "jobsly": "jobs.ly",
    "nycjobs": "data.cityofnewyork.us",
    "platsbanken": "jobsearch.api.jobtechdev.se",
    "realworkfromanywhere": "www.realworkfromanywhere.com",
    "remotefirstjobs": "remotefirstjobs.com",
    "teachingvacancies": "teaching-vacancies.service.gov.uk",
}


def test_the_seven_approved_sources_are_switched_one_by_one(
    shipped: None, pg_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Switching one on asks its provider and no other, and switches nothing else."""
    asked: set[str] = set()

    def down(self: Any, request: httpx.Request) -> httpx.Response:
        asked.add(request.url.host)
        return httpx.Response(404, request=request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", down)
    config = settings()
    now = [NOW]
    worker = Worker(pg_session_factory, config, build_default_registry(config), now=lambda: now[0])
    worker.start()
    worker.run_due()
    assert asked == set()
    client = make_client(pg_session_factory, now=NOW)
    for key, host in SEVEN.items():
        url = f"/v1/admin/sources/{key}/status"
        assert client.post(url, headers=HEADERS, json={"enabled": True}).status_code == 200
        on = {k for k, s in sources(pg_session_factory).items() if s.is_enabled}
        assert on == {key}
        now[0] += timedelta(hours=25)
        worker.run_due()
        assert asked == {host}, key
        off = {"enabled": False, "reason": "test"}
        assert client.post(url, headers=HEADERS, json=off).status_code == 200
        asked.clear()
        now[0] += timedelta(hours=25)
        worker.run_due()
        assert asked == set(), key


def test_an_unfinished_feed_is_partial_and_closes_nothing(
    shipped: None, pg_session_factory: sessionmaker[Session]
) -> None:
    """Teaching Vacancies stops saying whether pages follow: the run is not a success."""
    reply = teaching("Teach.")
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=reply))
    config = settings()
    [(descriptor, make)] = [
        pair
        for pair in feed_board_connectors(config, transport=transport)
        if pair[0].source_key == "teachingvacancies"
    ]
    clock = FakeClock()
    now = [NOW]
    pipeline = IngestionPipeline(
        pg_session_factory,
        config,
        clock=Clock(clock.monotonic, clock.sleep),
        rng=random.Random(1),
        now=lambda: now[0],
    )
    with pg_session_factory() as session, session.begin():
        sync_source(session, dataclasses.replace(
            descriptor, authorization_status=AuthorizationStatus.APPROVED
        ))  # fmt: skip
        session.execute(update(Source).values(is_enabled=True))

    def state() -> tuple[int, int, int]:
        with pg_session_factory() as session:
            count = select(func.count()).select_from(JobSource)
            return (
                session.scalar(count),
                session.scalar(count.where(JobSource.missing_since.is_not(None))),
                session.scalar(select(func.count()).select_from(Job).where(Job.status != "open")),
            )

    reply["links"] = {"next": None}
    assert pipeline.run(make(), trigger="test").status == "succeeded"
    assert state() == (1, 0, 0)
    second = copy.deepcopy(reply["data"][0])
    second["url"] += "-2"
    second["title"] = "Head of Music"
    reply["data"] = [second]
    del reply["links"]["next"]
    now[0] += timedelta(hours=13)
    report = pipeline.run(make(), trigger="test")
    assert (report.status, report.error_code, report.inserted) == ("partial", "incomplete_feed", 1)
    assert state() == (2, 0, 0)  # the new job is kept, and the one that is absent stays open


def test_an_open_permission_is_run_only_by_a_stated_decision_and_stays_visible(
    network: Network, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A source with a recorded open question can run, but nothing calls it approved."""
    monkeypatch.setattr(approvals, "APPROVED_SOURCES", SHIPPED_APPROVALS - {"jobsly"})
    monkeypatch.setitem(approvals.OPEN_PERMISSIONS, "jobsly", "May the jobs be shown?")
    network = Network(network.factory)
    assert network.switch("jobsly", True, acknowledged=False) == 409
    assert not sources(network.factory)["jobsly"].is_enabled
    client = make_client(network.factory, now=NOW)

    def row() -> dict[str, Any]:
        items = client.get("/v1/admin/sources/readiness", headers=HEADERS).json()["items"]
        return next(r for r in items if r["source_key"] == "jobsly")

    assert row()["readiness_state"] == "permission_open"
    assert network.switch("jobsly", True, acknowledged=True) == 200
    network.worker.start()
    assert network.run()["jobsly"] == "succeeded"
    assert row()["readiness_state"] == "enabled_permission_open"
    assert row()["authorization_status"] == "pending_review"
    assert "permission_open" in {b["code"] for b in row()["blockers"]}
    ingestion = client.get("/v1/admin/health", headers=HEADERS).json()["ingestion"]
    assert ingestion["enabled_with_open_permission"] == ["jobsly"]
    assert ingestion["enabled_without_approval"] == ingestion["unapproved_runs_24h"] == []
    public = client.get("/v1/sources").json()
    assert "jobsly" in {s["source_key"] for s in public}


WITHHELD = ("pythonorg", "remoteok", "weworkremotely")


@pytest.mark.parametrize("key", WITHHELD)
def test_a_withheld_source_cannot_be_started_by_anything(
    withheld: None,
    pg_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    key: str,
) -> None:
    """Admin switch, acknowledgement, a row that is on already, schedule, retry, "run now",
    command line and the pipeline itself."""

    def no_request(*args: Any, **kwargs: Any) -> httpx.Response:
        raise AssertionError("a request was sent")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_request)
    config = settings()
    registry = build_default_registry(config)
    worker = start_worker(pg_session_factory, config)
    client = make_client(pg_session_factory, now=NOW)
    url = f"/v1/admin/sources/{key}/status"
    logging.getLogger("screed.admin").addHandler(caplog.handler)
    try:
        for extra in ({}, {"acknowledge_open_permission": True}):
            answer = client.post(url, headers=HEADERS, json={"enabled": True} | extra)
            assert answer.status_code == 409
            detail = answer.json()["detail"]
            assert "approval is a reviewed code change" in detail
            assert approvals.WITHHELD_SOURCES.get(key, "") in detail
    finally:
        logging.getLogger("screed.admin").removeHandler(caplog.handler)
    refused = [r for r in caplog.records if r.getMessage() == "source enable refused"]
    seen = {(r.source_key, r.reason, r.acknowledged) for r in refused}  # type: ignore[attr-defined]
    assert seen == {(key, "source_not_approved", False), (key, "source_not_approved", True)}

    items = client.get("/v1/admin/sources/readiness", headers=HEADERS).json()["items"]
    [row] = [r for r in items if r["source_key"] == key]
    assert (row["readiness_state"], row["is_enabled"]) == ("awaiting_approval", False)
    if key == "remoteok":
        assert "approval_withheld" in {b["code"] for b in row["blockers"]}

    # Switched on past the API, with a schedule left over from another version.
    with pg_session_factory() as session, session.begin():
        session.execute(update(Source).where(Source.source_key == key).values(is_enabled=True))
    worker.start()
    task = f"ingest:{key}"
    assert task not in {r["task_key"] for r in worker.run_due().ran}
    with pg_session_factory() as session, session.begin():
        values = {"task_type": "ingest", "interval_seconds": 7200, "params": {"source_key": key}}
        values |= {"enabled": True, "next_run_at": NOW, "consecutive_failures": 2}
        statement = insert(ScheduledTask).values(task_key=task, **values)
        session.execute(statement.on_conflict_do_update(index_elements=["task_key"], set_=values))
    assert client.post(f"/v1/admin/tasks/{task}/run-now", headers=HEADERS).status_code == 409
    [ran] = worker.run_due(only=task).ran
    assert ran["status"] == "skipped"

    monkeypatch.setattr(cli, "get_settings", lambda: config)
    monkeypatch.setattr(cli, "require_safe_production", lambda *a, **k: None)
    monkeypatch.setattr(cli, "configure_logging", lambda *a: None)
    monkeypatch.setattr(cli, "build_default_registry", lambda: registry)
    monkeypatch.setattr(cli, "get_session_factory", lambda: pg_session_factory)
    capsys.readouterr()
    assert cli.main(["run", key]) == 2
    assert json.loads(capsys.readouterr().err)["error"] == "source_not_approved"
    with pytest.raises(SourceNotRunnable):
        IngestionPipeline(pg_session_factory, config).run(registry.create(key), trigger="test")

    health = client.get("/v1/admin/health", headers=HEADERS).json()
    assert health["ingestion"]["enabled_without_approval"] == [key]
    assert "source_enabled_without_approval" in health["reasons"]
    assert key not in {s["source_key"] for s in client.get("/v1/sources").json()}
    with pg_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(SourceRun)) == 0


def test_one_source_failing_never_stops_the_others(network: Network) -> None:
    for key in NEW_SOURCES:
        assert network.switch(key, True) == 200
    network.providers.broken = {"himalayas.app"}
    assert network.run() == dict.fromkeys(NEW_SOURCES, "succeeded") | {"himalayas": "failed"}
    with network.factory() as session:
        assert session.scalar(select(func.count()).select_from(Job)) == 4
    # It recovers by itself at its next run, and nothing is imported twice.
    network.providers.broken = set()
    network.now += timedelta(hours=7)
    assert network.run() == dict.fromkeys(NEW_SOURCES, "succeeded")
    with network.factory() as session:
        assert session.scalar(select(func.count()).select_from(Job)) == 5
        assert session.scalar(select(func.count()).select_from(JobSource)) == 5


def test_a_second_import_changes_nothing_and_bad_records_are_refused(
    network: Network,
) -> None:
    for key in ("jobsly", "platsbanken", "remoteok"):
        network.switch(key, True)
    network.run()
    assert network.runs() == {
        "jobsly": (2, 2, 0, 0), "platsbanken": (1, 1, 0, 0), "remoteok": (4, 1, 0, 3),
    }  # fmt: skip
    network.now += timedelta(hours=7)
    network.run()
    assert network.runs() == {
        "jobsly": (2, 0, 2, 0), "platsbanken": (1, 0, 1, 0), "remoteok": (4, 0, 1, 3),
    }  # fmt: skip


def test_contact_details_reach_no_table_answer_or_log(
    network: Network,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for field, value in {
        "description": {"text": "Utvecklare. Ring Anna 070-987 65 43, anna.zqleak@example.se"},
        "employer": {"name": "Exempel AB", "email": "boss.zqleak@example.se"},
        "application_details": {"email": "apply.zqleak@example.se"},
    }.items():
        monkeypatch.setitem(PLATSBANKEN_AD, field, value)
    monkeypatch.setitem(REMOTEOK_JOB, "description", "Python. Mail rob.zqleak@example.com")
    for key in (*NEW_SOURCES, "remoteok"):
        network.switch(key, True)
    with caplog.at_level("DEBUG"):
        network.run()
        with network.factory() as session, session.begin():
            session.execute(update(Job).values(published_at=NOW))  # all are offered
        client = make_client(network.factory, now=NOW)
        listed = client.get("/v1/jobs", params={"limit": 50}).json()["items"]
        seen = [client.get(f"/v1/jobs/{job['id']}").text for job in listed]
    assert len(seen) == 5
    with network.factory() as session:
        tables = session.scalars(
            text("SELECT quote_ident(tablename) FROM pg_tables WHERE schemaname = current_schema()")
        ).all()
        for table in tables:
            # Includes derived columns, such as the search index.
            rows = session.scalars(text(f"SELECT t::text FROM {table} t")).all()
            assert not [r for r in rows if re.search(r"zqleak|987\W?65\W?43", r)], table
        kept = select(func.count()).where(cast(JobSource.raw_payload, String) != "null")
        assert session.scalar(kept) == 0
    assert "zqleak" not in "".join(seen) + caplog.text
    assert client.get("/v1/jobs", params={"q": "zqleak"}).json()["items"] == []


def test_a_database_error_does_not_print_stored_text(network: Network) -> None:
    with network.factory() as session, pytest.raises(DBAPIError) as raised:
        session.execute(text("SELECT CAST(:value AS integer)"), {"value": "private words"})
    assert "parameters hidden" in str(raised.value)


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
    card = load_cards(session, [job_id], NOW)[job_id]
    assert (card.apply_url, card.source_credit) == (listing.apply_url, listing.credit)
    job = session.get(Job, job_id)
    if listing.apply_url:  # an application records the link the candidate was shown
        assert _job_facts(session, job)["application_url"] == listing.apply_url
    return listing.apply_url, listing.credit, job.description


def test_text_credit_and_apply_link_always_come_from_one_source(
    pg_session_factory: sessionmaker[Session],
) -> None:
    client = make_client(pg_session_factory, now=NOW)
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
    [run] = worker.run_due(only="ingest:himalayas").ran
    assert run["status"] == "failed" and "storage_limit" in run["error"]
    assert "900 MB" in run["error"]

"""Jobicy allows one import start an hour. SCREED keeps 61 minutes between starts,
whatever starts them (D-093). PostgreSQL throughout, a fake transport, no network."""

from __future__ import annotations

import json
import random
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from conftest import SHIPPED_APPROVALS
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker
from support import FakeClock
from test_accounts_postgres import ADMIN_TOKEN
from test_discovery_postgres import make_client
from test_job_operations_postgres import listing, page
from test_lifecycle_worker_postgres import MutableClock

from screed_api.config import EmployerBoard, Settings
from screed_api.ingestion import approvals
from screed_api.ingestion import cli as ingest_cli
from screed_api.ingestion.connectors import build_default_registry
from screed_api.ingestion.connectors.fixture import (
    FixtureConnector,
    fixture_descriptor,
    load_dataset,
)
from screed_api.ingestion.connectors.jobicy import jobicy_connectors
from screed_api.ingestion.pipeline import IngestionPipeline, RunReport
from screed_api.ingestion.registry import ConnectorRegistry
from screed_api.ingestion.resilience import Clock
from screed_api.ingestion.runs import SourceBusy, SourceTooSoon
from screed_api.models import Job, JobSource, ScheduledTask, Source, SourceRun, TaskRun
from screed_api.worker import tasks as worker_tasks
from screed_api.worker.batch import run_batch
from screed_api.worker.runner import Worker
from screed_api.worker.tasks import plan_schedules

pytestmark = pytest.mark.postgres

T0 = datetime(2026, 12, 23, 12, 4, tzinfo=UTC)
GAP = timedelta(minutes=61)
TWO_HOURS = timedelta(hours=2)
TASK = "ingest:jobicy"
OTHER = "fixture_board_a"
ADMIN = {"Authorization": f"Bearer {ADMIN_TOKEN}"}


class World:
    """A worker, a CLI and an operator sharing one database, clock and provider."""

    def __init__(self, factory: sessionmaker[Session], start: datetime = T0) -> None:
        self.factory = factory
        self.clock = MutableClock(start)
        self.monotonic = FakeClock()
        self.settings = Settings(_env_file=None, environment="test")
        self.request_times: list[datetime] = []
        self.answer: Callable[[], httpx.Response] = self.ok
        self.registry = ConnectorRegistry()
        transport = httpx.MockTransport(self._handle)
        for descriptor, make in jobicy_connectors(self.settings, transport=transport):
            self.registry.register(descriptor, make)
        self.registry.register(
            fixture_descriptor(OTHER, "board a (synthetic)"),
            lambda: FixtureConnector(
                fixture_descriptor(OTHER, "board a (synthetic)"), list(load_dataset(OTHER))
            ),
        )

    def _handle(self, _request: httpx.Request) -> httpx.Response:
        self.request_times.append(self.clock())
        return self.answer()

    @staticmethod
    def ok() -> httpx.Response:
        return httpx.Response(200, json=page(listing(1, "USA"), listing(2, "Anywhere")))

    @staticmethod
    def down() -> httpx.Response:
        return httpx.Response(503)

    def pipeline(self) -> IngestionPipeline:
        clock = Clock(self.monotonic.monotonic, self.monotonic.sleep)
        return IngestionPipeline(
            self.factory, self.settings, clock=clock, rng=random.Random(3), now=self.clock
        )

    def run(self, key: str = "jobicy", trigger: str = "test") -> RunReport:
        return self.pipeline().run(self.registry.create(key), trigger=trigger)

    def worker(self, worker_id: str = "w", **overrides: Any) -> Worker:
        return Worker(
            self.factory,
            self.settings.model_copy(update=overrides),
            self.registry,
            worker_id=worker_id,
            now=self.clock,
            pipeline_factory=self.pipeline,
            rng=random.Random(5),
        )

    def boot(self, **overrides: Any) -> Worker:
        """A started worker with Jobicy enabled and only its import due."""
        worker = self.worker(**overrides)
        worker.start()
        with self.factory() as session, session.begin():
            session.execute(
                update(Source).where(Source.source_key == "jobicy").values(is_enabled=True)
            )
            session.execute(
                update(ScheduledTask)
                .where(ScheduledTask.task_key != TASK)
                .values(next_run_at=self.clock() + timedelta(days=30))
            )
        return worker

    def make_due(self, key: str, at: datetime | None = None) -> None:
        with self.factory() as session, session.begin():
            session.execute(
                update(ScheduledTask)
                .where(ScheduledTask.task_key == key)
                .values(next_run_at=at or self.clock())
            )

    def task(self, key: str = TASK) -> ScheduledTask:
        with self.factory() as session:
            return session.scalar(select(ScheduledTask).where(ScheduledTask.task_key == key))

    def source(self) -> Source:
        with self.factory() as session:
            return session.scalar(select(Source).where(Source.source_key == "jobicy"))

    def runs(self, key: str = "jobicy") -> list[SourceRun]:
        with self.factory() as session:
            return list(
                session.scalars(
                    select(SourceRun)
                    .join(Source, Source.id == SourceRun.source_id)
                    .where(Source.source_key == key)
                    .order_by(SourceRun.started_at, SourceRun.id)
                )
            )

    def gaps(self) -> list[timedelta]:
        starts = [run.started_at for run in self.runs()]
        return [later - earlier for earlier, later in zip(starts, starts[1:], strict=False)]


@pytest.fixture(autouse=True)
def shipped_approvals(monkeypatch: pytest.MonkeyPatch, no_source_approvals: None) -> None:
    monkeypatch.setattr(approvals, "APPROVED_SOURCES", SHIPPED_APPROVALS)


@pytest.fixture
def world(pg_session_factory: sessionmaker[Session]) -> World:
    return World(pg_session_factory)


@pytest.fixture
def cli(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Callable[..., tuple[int, dict[str, Any]]]:
    """``screed-ingest run`` in this process, against the test database."""
    monkeypatch.setattr(ingest_cli, "build_default_registry", lambda: world.registry)
    monkeypatch.setattr(ingest_cli, "get_session_factory", lambda: world.factory)
    monkeypatch.setattr(ingest_cli, "dispose_engine", lambda: None)
    monkeypatch.setattr(ingest_cli, "IngestionPipeline", lambda *_: world.pipeline())

    def run(key: str = "jobicy") -> tuple[int, dict[str, Any]]:
        capsys.readouterr()
        code = ingest_cli.main(["run", key])
        out = capsys.readouterr()
        text = out.err if code in (2, 3, 4) else out.out
        return code, json.loads(text[text.index("{") :])

    return run


# --- the check itself -----------------------------------------------------------------------


@pytest.mark.parametrize("trigger", ["schedule", "cli", "manual"])
def test_any_start_before_61_minutes_is_refused(world: World, trigger: str) -> None:
    world.boot()
    world.run()
    for early in (timedelta(0), timedelta(minutes=60), GAP - timedelta(microseconds=1)):
        world.clock.value = T0 + early
        with pytest.raises(SourceTooSoon) as refused:
            world.run(trigger=trigger)
        assert refused.value.earliest_start_at == T0 + GAP
    assert len(world.request_times) == 1  # a refused start sends Jobicy nothing
    world.clock.value = T0 + GAP
    assert world.run(trigger=trigger).status == "succeeded"
    assert world.gaps() == [GAP]


def test_a_refused_start_changes_nothing_stored(world: World) -> None:
    world.boot()
    world.run()

    def snapshot() -> dict[str, Any]:
        with world.factory() as session:
            return {
                model.__tablename__: [
                    tuple(row)
                    for row in session.execute(select(model.__table__).order_by(model.id))
                ]
                for model in (Job, JobSource, SourceRun, Source)
            }

    before = snapshot()
    assert len(before["jobs"]) == len(before["job_sources"]) == 2
    world.clock.advance(minutes=30)
    with pytest.raises(SourceTooSoon):
        world.run()
    assert snapshot() == before


def test_the_next_import_keeps_every_job_already_stored(world: World) -> None:
    world.boot()
    world.run()
    with world.factory() as session:
        before = set(session.execute(select(JobSource.external_job_id, JobSource.job_id)))
    world.clock.advance(minutes=61)
    world.answer = lambda: httpx.Response(200, json=page(listing(3, "USA")))
    report = world.run()
    assert (report.inserted, report.updated, report.missing_marked) == (1, 0, 0)
    with world.factory() as session:
        after = set(session.execute(select(JobSource.external_job_id, JobSource.job_id)))
        assert session.scalar(select(func.count()).where(Job.status != "open")) == 0
    assert before < after and len(after) == 3


# --- concurrent starts ------------------------------------------------------------------------


def test_of_many_simultaneous_starts_only_one_reaches_jobicy(world: World) -> None:
    world.boot()
    barrier = threading.Barrier(6)
    outcomes: list[str] = []

    def start() -> None:
        connector, pipeline = world.registry.create("jobicy"), world.pipeline()
        barrier.wait(30)
        try:
            outcomes.append(pipeline.run(connector).status)
        except (SourceTooSoon, SourceBusy) as error:
            outcomes.append(type(error).__name__)

    threads = [threading.Thread(target=start) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert sorted(outcomes) == ["SourceTooSoon"] * 5 + ["succeeded"]
    assert len(world.runs()) == len(world.request_times) == 1


def test_a_start_during_and_right_after_another_is_refused(world: World) -> None:
    world.boot()
    fetching, release = threading.Event(), threading.Event()

    def slow() -> httpx.Response:
        fetching.set()
        assert release.wait(30)
        return world.ok()

    world.answer = slow
    first = threading.Thread(target=world.run)
    first.start()
    assert fetching.wait(30)
    with pytest.raises(SourceTooSoon):
        world.run()
    release.set()
    first.join(30)
    world.clock.advance(seconds=1)
    with pytest.raises(SourceTooSoon):
        world.run()
    assert [run.status for run in world.runs()] == ["succeeded"]


def test_time_spent_waiting_for_the_lock_counts(world: World) -> None:
    """The start time is read after the row lock is taken: a start that waited is
    recorded, and judged, at the moment it really begins."""
    world.boot()
    world.run()
    world.clock.advance(minutes=60)  # too early now, allowed once the lock is free
    reports: list[RunReport] = []
    with world.factory() as holder, holder.begin():
        holder.execute(select(Source).where(Source.source_key == "jobicy").with_for_update())
        waiting = threading.Thread(target=lambda: reports.append(world.run()))
        waiting.start()
        waiting.join(0.5)
        assert waiting.is_alive()
        world.clock.advance(minutes=2)
    waiting.join(30)
    assert [report.status for report in reports] == ["succeeded"]
    assert world.gaps() == [timedelta(minutes=62)]


def test_two_workers_at_once_import_once(world: World) -> None:
    world.boot()
    workers = [world.worker("a"), world.worker("b")]
    threads = [threading.Thread(target=worker.run_due) for worker in workers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert len(world.runs()) == 1


# --- the schedule -------------------------------------------------------------------------


def test_the_two_hour_schedule_is_unchanged(world: World) -> None:
    worker = world.boot()
    for _ in range(4):
        assert [ran["status"] for ran in worker.run_due().ran] == ["succeeded"]
        world.clock.value = world.task().next_run_at
    assert world.task().interval_seconds == 7200
    assert all(TWO_HOURS <= gap <= TWO_HOURS + timedelta(minutes=1) for gap in world.gaps())


def test_a_partial_import_keeps_the_two_hour_schedule(world: World) -> None:
    worker = world.boot()
    answers = [httpx.Response(200, json=page(listing(1, "USA"), cursor="next"))]
    world.answer = lambda: answers.pop() if answers else world.down()
    worker.run_due()
    assert [run.status for run in world.runs()] == ["partial"]
    assert world.task().next_run_at >= T0 + TWO_HOURS


def test_an_existing_schedule_row_learns_the_limit(world: World) -> None:
    """Production already has the row; the next worker start updates it in place."""
    world.boot()
    with world.factory() as session, session.begin():
        session.execute(
            update(ScheduledTask)
            .where(ScheduledTask.task_key == TASK)
            .values(params={"source_key": "jobicy"}, next_run_at=T0 + timedelta(minutes=9))
        )
    world.worker("w2").start()
    task = world.task()
    assert task.params == {"source_key": "jobicy", "min_retry_seconds": 3660}
    assert task.next_run_at == T0 + timedelta(minutes=9)


# --- failures and retries --------------------------------------------------------------------


def test_repeated_failures_never_retry_within_61_minutes(world: World) -> None:
    worker = world.boot()
    world.answer = world.down
    for _ in range(9):
        assert [ran["status"] for ran in worker.run_due().ran] == ["failed"]
        world.clock.value = world.task().next_run_at
    assert len(world.gaps()) == 8 and min(world.gaps()) >= GAP
    assert max(world.gaps()) <= timedelta(hours=1, minutes=10)  # still sooner than the schedule
    assert world.task().consecutive_failures == 9
    assert world.source().health_status == "failing"


def test_failures_on_the_half_hourly_worker(world: World) -> None:
    worker = world.boot()
    world.answer = world.down
    for _ in range(12):
        worker.run_due()
        world.clock.advance(minutes=30)
    assert world.gaps() == [timedelta(minutes=90)] * 3


def test_a_failure_is_not_retried_in_the_same_batch(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = world.boot()
    world.answer = world.down
    world.make_due(TASK, T0 - timedelta(minutes=1))
    world.make_due("maintenance:matching")

    def slow(_ctx: Any, _params: Any) -> dict[str, Any]:
        world.clock.advance(seconds=300)
        return {}

    monkeypatch.setitem(worker_tasks.HANDLERS, "matching", slow)
    result = run_batch(worker, max_seconds=780, require_restricted=False)
    assert [ran["task_key"] for ran in result.ran] == [TASK, "maintenance:matching"]
    assert len(world.runs()) == 1


def test_an_unexpected_error_mid_import_waits_too(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = world.boot()

    def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr("screed_api.ingestion.pipeline.write_batch", broken)
    assert [ran["status"] for ran in worker.run_due().ran] == ["failed"]
    assert [run.error_code for run in world.runs()] == ["internal_error"]
    assert world.task().next_run_at >= T0 + GAP


def test_a_long_retry_after_never_brings_the_next_import_forward(world: World) -> None:
    """Requests inside one import still wait at most 30 seconds each, whatever
    Jobicy asks for (docs/SOURCES.md); the next import keeps the full interval."""
    worker = world.boot()
    world.answer = lambda: httpx.Response(429, headers={"Retry-After": "3600"})
    worker.run_due()
    assert len(world.request_times) == 4
    assert max(world.monotonic.sleeps) <= 30
    assert world.task().next_run_at >= T0 + GAP


# --- crashes --------------------------------------------------------------------------------


def crash_during_import(world: World, trigger: str) -> None:
    """The state a killed process leaves: a running run and nothing finished."""
    with world.factory() as session, session.begin():
        source = session.scalar(select(Source).where(Source.source_key == "jobicy"))
        source.last_run_started_at = world.clock()
        session.add(
            SourceRun(
                source_id=source.id,
                status="running",
                started_at=world.clock(),
                heartbeat_at=world.clock(),
                trigger=trigger,
            )
        )


def test_a_real_start_leaves_the_mark_a_crash_relies_on(world: World) -> None:
    """The start is committed before the first request, so a kill cannot lose it."""
    world.boot()
    seen: list[tuple[datetime | None, str]] = []

    def look() -> httpx.Response:
        seen.append((world.source().last_run_started_at, world.runs()[0].status))
        return world.ok()

    world.answer = look
    world.run()
    assert seen == [(T0, "running")]


def test_a_crashed_manual_import_still_holds_the_interval(world: World) -> None:
    worker = world.boot()
    crash_during_import(world, "cli")
    world.clock.advance(minutes=31)  # past the 30-minute stale-run limit
    [ran] = worker.run_due().ran
    assert ran["status"] == "skipped" and ran["error"].startswith("too_soon")
    assert [(run.status, run.error_code) for run in world.runs()] == [("failed", "abandoned")]
    assert world.task().next_run_at == T0 + GAP
    world.clock.value = T0 + GAP
    assert [ran["status"] for ran in worker.run_due().ran] == ["succeeded"]
    assert world.gaps() == [GAP]


def test_a_killed_worker_is_replaced_only_after_the_interval(world: World) -> None:
    """Even with a lease far shorter than the interval."""
    world.boot()
    with world.factory() as session, session.begin():
        session.execute(
            update(ScheduledTask)
            .where(ScheduledTask.task_key == TASK)
            .values(lease_owner="dead", lease_expires_at=T0 + timedelta(minutes=1))
        )
        session.add(
            TaskRun(
                task_key=TASK, task_type="ingest", worker_id="dead", attempt=1,
                status="running", started_at=T0,
            )
        )  # fmt: skip
    crash_during_import(world, "schedule")
    successor = world.worker("next", worker_lease_seconds=60)
    world.clock.advance(minutes=2)
    assert [ran["status"] for ran in successor.run_due().ran] == ["skipped"]
    world.clock.value = world.task().next_run_at
    assert [ran["status"] for ran in successor.run_due().ran] == ["succeeded"]
    assert world.gaps() == [GAP]


# --- the CLI --------------------------------------------------------------------------------


def test_cli_twice_is_refused_with_the_permitted_time(world: World, cli: Any) -> None:
    world.boot()
    assert cli()[0] == 0
    world.clock.advance(minutes=1)
    code, body = cli()
    assert code == 4 and body["error"] == "too_soon"
    assert datetime.fromisoformat(body["earliest_start_at"]) == T0 + GAP
    world.clock.value = T0 + GAP
    assert cli()[0] == 0
    assert world.gaps() == [GAP]


def test_cli_after_a_failed_import_is_refused(world: World, cli: Any) -> None:
    worker = world.boot()
    world.answer = world.down
    worker.run_due()
    world.answer = world.ok
    world.clock.advance(minutes=5)
    assert cli()[0] == 4
    assert len(world.runs()) == 1


def test_a_due_scheduled_import_waits_for_a_manual_one(world: World, cli: Any) -> None:
    """It is still due, so it runs at the first permitted time, not hours later."""
    worker = world.boot()
    assert cli()[0] == 0
    world.clock.advance(minutes=4)
    [ran] = worker.run_due().ran
    assert ran["status"] == "skipped" and ran["error"].startswith("too_soon")
    assert world.task().next_run_at == T0 + GAP
    assert worker.run_due().ran == []  # no spinning
    world.clock.value = T0 + GAP
    worker.run_due()
    assert [run.trigger for run in world.runs()] == ["cli", "schedule"]
    assert world.gaps() == [GAP]


def test_waiting_does_not_hide_a_failure_streak(world: World) -> None:
    worker = world.boot()
    world.answer = world.down
    worker.run_due()
    world.make_due(TASK)  # brought forward by hand in the database
    assert [ran["status"] for ran in worker.run_due().ran] == ["skipped"]
    assert world.task().consecutive_failures == 1


# --- the operator's "run now" -------------------------------------------------------------


@pytest.fixture
def live(pg_session_factory: sessionmaker[Session]) -> tuple[World, Worker, TestClient]:
    """The API uses the real clock, so this world starts at the real time."""
    world = World(pg_session_factory, datetime.now(UTC).replace(microsecond=0))
    return world, world.boot(), make_client(pg_session_factory)


def run_now(client: TestClient, key: str = TASK) -> dict[str, Any]:
    response = client.post(f"/v1/admin/tasks/{key}/run-now", headers=ADMIN)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("outcome", ["succeeded", "failed"])
def test_run_now_reports_and_keeps_the_permitted_time(live: Any, outcome: str) -> None:
    world, worker, client = live
    started = world.clock()
    world.answer = world.ok if outcome == "succeeded" else world.down
    assert [ran["status"] for ran in worker.run_due().ran] == [outcome]
    for _ in range(2):  # asking again changes nothing
        body = run_now(client)
        assert datetime.fromisoformat(body["earliest_start_at"]) == started + GAP
        assert body["next_run_at"] == body["earliest_start_at"]
    world.clock.advance(minutes=60)
    assert worker.run_due().ran == []
    world.answer = world.ok
    world.clock.value = started + GAP
    assert [ran["status"] for ran in worker.run_due().ran] == ["succeeded"]
    assert world.gaps() == [GAP]


def test_run_now_starts_at_once_when_the_interval_has_passed(live: Any) -> None:
    world, worker, client = live
    worker.run_due()
    with world.factory() as session, session.begin():
        session.execute(
            update(Source)
            .where(Source.source_key == "jobicy")
            .values(last_run_started_at=datetime.now(UTC) - GAP)
        )
    body = run_now(client)
    assert body["earliest_start_at"] is None
    assert datetime.fromisoformat(body["next_run_at"]) <= datetime.now(UTC)


# --- other sources ------------------------------------------------------------------------


def test_only_jobicy_has_a_start_interval() -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        ingestion_greenhouse_boards=[EmployerBoard(token="examplecorp", company="Example Corp")],
        ingestion_lever_sites=[EmployerBoard(token="acme", company="Acme")],
        adzuna_countries=["za"],
        adzuna_app_id="id",
        adzuna_app_key="key",
    )
    registry = build_default_registry(settings)
    limits = {k: registry.descriptor(k).min_start_interval_seconds for k in registry.keys()}
    assert limits.pop("jobicy") == 3660
    assert len(limits) >= 5 and set(limits.values()) == {0}
    for spec in plan_schedules(registry, settings):
        assert ("min_retry_seconds" in spec.params) == (spec.task_key == TASK)


def test_other_sources_start_and_retry_as_before(
    live: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    world, worker, client = live
    worker.run_due()  # a Jobicy import must not hold anything else back
    key = f"ingest:{OTHER}"
    assert world.run(OTHER).status == "succeeded"
    assert world.run(OTHER).status == "succeeded"
    body = run_now(client, key)
    assert body["earliest_start_at"] is None
    assert datetime.fromisoformat(body["next_run_at"]) <= datetime.now(UTC)

    def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(FixtureConnector, "fetch_page", broken)
    world.make_due(key)
    assert [ran["status"] for ran in worker.run_due().ran] == ["failed"]
    wait = world.task(key).next_run_at - world.clock()
    assert timedelta(seconds=60) <= wait <= timedelta(seconds=66)
    assert len(world.runs(OTHER)) == 3


def test_cli_runs_another_source_twice_in_a_row(world: World, cli: Any) -> None:
    world.boot()
    assert [cli(OTHER)[0], cli(OTHER)[0]] == [0, 0]

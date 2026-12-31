"""Imports run side by side: limits, isolation, exact merging. PostgreSQL throughout."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import create_engine, event, func, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from screed_api.config import Settings
from screed_api.ingestion.connectors.fixture import FixtureConnector, fixture_descriptor
from screed_api.ingestion.contracts import ConnectorError
from screed_api.ingestion.http import HttpJsonClient
from screed_api.ingestion.normalization import normalize_company_name
from screed_api.ingestion.pipeline import IngestionPipeline
from screed_api.ingestion.registry import ConnectorRegistry
from screed_api.ingestion.resilience import Clock
from screed_api.models import (
    Company,
    Job,
    JobSource,
    Notification,
    ScheduledTask,
    Source,
    SourceRun,
    TaskRun,
)
from screed_api.worker import tasks as worker_tasks
from screed_api.worker.batch import run_batch
from screed_api.worker.runner import Worker
from screed_api.worker.scheduler import bring_forward_switched_on

pytestmark = pytest.mark.postgres

T0 = datetime(2026, 12, 25, 14, 0, tzinfo=UTC)


def record(source: str, n: int, *, url: str | None = None, company: str = "Acme") -> dict[str, Any]:
    return {
        "id": f"{source}-{n}",
        "title": f"Engineer {n}",
        "company": {"name": company},
        "url": url or f"https://{source}.example.test/jobs/{n}",
        "description": f"Synthetic job {n} of {source}.",
        "published_at": "2026-12-20T09:00:00Z",
    }


class World:
    """Sources that record when they are read, and one worker over all of them."""

    def __init__(self, factory: sessionmaker[Session], **settings: Any) -> None:
        engine = create_engine(factory.kw["bind"].url, pool_size=8, max_overflow=0)
        self.engine = engine
        self.factory = sessionmaker(engine, autoflush=False, expire_on_commit=False)
        self.settings = Settings(_env_file=None, environment="test", **settings)
        self.registry = ConnectorRegistry()
        self.lock = threading.Lock()
        self.reading: list[str] = []
        self.order: list[str] = []
        self.together: list[set[str]] = []

    def add(
        self,
        key: str,
        records: list[dict[str, Any]],
        *,
        seconds: float = 0.0,
        provider: str | None = None,
        page_size: int = 50,
        on_fetch: Callable[[str | None], None] | None = None,
    ) -> None:
        descriptor = replace(fixture_descriptor(key, key), provider_family=provider or key)

        def fetch(cursor: str | None) -> None:
            with self.lock:
                self.reading.append(key)
                self.order.append(key)
                self.together.append(set(self.reading))
            try:
                time.sleep(seconds)
                if on_fetch is not None:
                    on_fetch(cursor)
            finally:
                with self.lock:
                    self.reading.remove(key)

        self.registry.register(
            descriptor,
            lambda: FixtureConnector(descriptor, records, page_size=page_size, on_fetch=fetch),
        )

    def worker(self, worker_id: str = "w") -> Worker:
        return Worker(self.factory, self.settings, self.registry, worker_id=worker_id)

    def batch(self, worker_id: str = "w", max_seconds: float = 120) -> Any:
        return run_batch(self.worker(worker_id), max_seconds=max_seconds, require_restricted=False)

    def scalar(self, statement: Any) -> Any:
        with self.factory() as session:
            return session.scalar(statement)


@pytest.fixture
def world(pg_session_factory: sessionmaker[Session]) -> Any:
    made: list[World] = []

    def make(**settings: Any) -> World:
        made.append(World(pg_session_factory, **settings))
        return made[-1]

    yield make
    for each in made:
        each.engine.dispose()


def imports(result: Any) -> dict[str, str]:
    return {
        r["task_key"].removeprefix("ingest:"): r["status"]
        for r in result.ran
        if r["task_key"].startswith("ingest:")
    }


def test_sources_are_read_side_by_side_up_to_the_limit(world: Any) -> None:
    w = world(worker_import_concurrency=3)
    for n in range(7):
        w.add(f"s{n}", [record(f"s{n}", 1)], seconds=0.4)
    result = w.batch()
    assert imports(result) == {f"s{n}": "succeeded" for n in range(7)}
    assert max(len(group) for group in w.together) == 3
    assert sorted(w.order) == [f"s{n}" for n in range(7)]  # each read once
    assert w.scalar(select(func.count()).select_from(Job)) == 7
    # What depends on the imports runs after all of them, and again after the housekeeping
    # that changes jobs; nobody is notified.
    keys = [r["task_key"] for r in result.ran]
    assert keys.index("maintenance:matching") >= 7 and keys.count("maintenance:matching") == 2
    assert w.scalar(select(func.count()).select_from(Notification)) == 0


def test_one_provider_is_never_read_twice_at_the_same_time(world: Any) -> None:
    w = world(worker_import_concurrency=4)
    for n in range(3):
        w.add(f"gh{n}", [record(f"gh{n}", 1)], seconds=0.3, provider="greenhouse")
    w.add("other", [record("other", 1)], seconds=0.3)
    assert set(imports(w.batch()).values()) == {"succeeded"}
    assert len(w.order) == 4
    assert all(len([k for k in group if k.startswith("gh")]) <= 1 for group in w.together)
    assert any(len(group) == 2 for group in w.together)  # the other did not wait


def test_nigerian_sources_go_first(world: Any) -> None:
    w = world(worker_import_concurrency=1)
    for key in ("aaa", "bbb", "nelex", "jobzilla"):
        w.add(key, [record(key, 1)])
    w.batch()
    assert w.order == ["jobzilla", "nelex", "aaa", "bbb"]


def test_a_failing_and_a_crashing_source_leave_the_others_alone(world: Any) -> None:
    w = world(ingestion_retry_base_delay_seconds=0, ingestion_retry_max_delay_seconds=0)

    def down(_cursor: str | None) -> None:
        raise ConnectorError("http_503", "unavailable", retryable=True)

    def bug(_cursor: str | None) -> None:
        raise RuntimeError("boom")

    w.add("down", [record("down", 1)], on_fetch=down)
    w.add("bug", [record("bug", 1)], on_fetch=bug)
    for key in ("ok1", "ok2", "ok3"):
        w.add(key, [record(key, 1)])
    result = w.batch()
    assert imports(result) == {
        "down": "failed",
        "bug": "failed",
        "ok1": "succeeded",
        "ok2": "succeeded",
        "ok3": "succeeded",
    }
    assert w.order.count("down") == w.settings.ingestion_retry_max_attempts
    with w.factory() as session:
        tasks = {t.task_key: t for t in session.scalars(select(ScheduledTask))}
    assert all(t.lease_owner is None for t in tasks.values())
    retry = tasks["ingest:down"]
    assert retry.consecutive_failures == 1 and retry.next_run_at > datetime.now(UTC)
    assert "maintenance:matching" in {r["task_key"] for r in result.ran}


def test_a_slow_source_stops_at_its_time_limit_and_keeps_what_it_stored(world: Any) -> None:
    w = world(ingestion_max_seconds_per_run=10)
    w.add("slow", [record("slow", n) for n in range(6)], page_size=1)
    now = [0.0]

    def tick(seconds: float) -> None:
        now[0] += seconds

    worker = w.worker()
    worker.start()
    slow = w.registry.create("slow")
    slow.on_fetch = lambda _cursor: tick(4)
    clock = Clock(lambda: now[0], tick)
    report = IngestionPipeline(w.factory, w.settings, clock=clock).run(slow, trigger="test")
    assert (report.status, report.error_code, report.pages) == ("partial", "time_limit_reached", 3)
    assert w.scalar(select(func.count()).select_from(Job)) == 3
    # An unfinished run says nothing about the listings it did not reach.
    gone = select(func.count()).select_from(JobSource).where(JobSource.missing_since.is_not(None))
    assert w.scalar(gone) == 0


def test_a_response_that_never_ends_is_given_up() -> None:
    def drip() -> Any:
        while True:
            time.sleep(0.02)
            yield b" "

    transport = httpx.MockTransport(lambda _request: httpx.Response(200, content=drip()))
    client = HttpJsonClient(transport=transport, max_download_seconds=0.2)
    with pytest.raises(ConnectorError) as caught:
        client.get_json("https://slow.example.test/feed")
    assert caught.value.code == "timeout" and caught.value.retryable


def test_one_advert_from_many_sources_at_once_stays_one_job(world: Any) -> None:
    w = world(worker_import_concurrency=5)
    urls = [f"https://employer.example.test/jobs/{n}" for n in range(40)]
    gate = threading.Barrier(5)
    # The company is known already; adding it would make the sources wait for each other.
    with w.factory() as session, session.begin():
        session.add(Company(name="Acme", normalized_name=normalize_company_name("Acme")))
    for n in range(5):
        # Every source brings the same adverts at the same moment, in another order.
        rows = [record(f"s{n}", i, url=url) for i, url in enumerate(urls)]
        rows = rows[n * 7 :] + rows[: n * 7]
        w.add(f"s{n}", rows[::-1] if n % 2 else rows, on_fetch=lambda _c: gate.wait(20) and None)
    first = w.batch()
    assert set(imports(first).values()) == {"succeeded"}
    assert w.scalar(select(func.count()).select_from(Job)) == 40
    assert w.scalar(select(func.count()).select_from(Company)) == 1
    with w.factory() as session:
        listings = session.execute(
            select(Source.source_key, func.count(), func.count(JobSource.job_id.distinct()))
            .join(JobSource, JobSource.source_id == Source.id)
            .group_by(Source.source_key)
        ).all()
        assert sorted(tuple(row) for row in listings) == [(f"s{n}", 40, 40) for n in range(5)]
        assert set(session.scalars(select(JobSource.original_url))) == set(urls)
        assert session.scalar(select(func.sum(SourceRun.inserted_count))) == 40
    # Again, now that all of them update the same forty jobs: no deadlock, no copy.
    with w.factory() as session, session.begin():
        session.execute(update(ScheduledTask).values(next_run_at=T0 - timedelta(days=1)))
    again = w.batch("w-again")
    assert set(imports(again).values()) == {"succeeded"}
    assert w.scalar(select(func.count()).select_from(Job)) == 40


def test_a_page_is_written_in_the_same_few_statements_whatever_its_jobs_state(world: Any) -> None:
    w = world(worker_import_concurrency=1)
    rows = [record("mixed", n) for n in range(30)]
    for n, row in enumerate(rows):  # jobs that fill different fields
        row |= {"salary": {"min": "1000", "currency": "NGN"}} if n % 2 else {}
        row |= {"location": {"text": "Lagos", "city": "Lagos"}} if n % 3 else {}
        row |= {"closes_at": "2027-03-01T00:00:00Z"} if n % 5 else {}
    w.add("mixed", rows)
    inserts: list[bool] = []

    @event.listens_for(w.engine, "before_cursor_execute")
    def count(_c: Any, _cur: Any, statement: str, _p: Any, _ctx: Any, _many: bool) -> None:
        if statement.startswith(("INSERT INTO jobs ", "INSERT INTO job_sources ")):
            inserts.append(True)

    w.batch()
    assert w.scalar(select(func.count()).select_from(Job)) == 30
    assert len(inserts) == 2


def test_two_workers_never_import_one_source_twice(world: Any) -> None:
    w = world(worker_import_concurrency=4)
    for n in range(8):
        w.add(f"s{n}", [record(f"s{n}", 1)], seconds=0.2)
    w.worker("setup").start()
    results: list[Any] = []
    threads = [
        threading.Thread(target=lambda n=n: results.append(w.batch(f"w{n}"))) for n in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert len(results) == 2
    assert sorted(w.order) == [f"s{n}" for n in range(8)]
    per_task = select(func.max(text("n"))).select_from(
        select(func.count().label("n"))
        .select_from(TaskRun)
        .where(TaskRun.task_type == "ingest")
        .group_by(TaskRun.task_key)
        .subquery()
    )
    assert w.scalar(per_task) == 1


def test_simultaneous_starts_retry_only_the_source_that_failed(world: Any) -> None:
    """Vercel, GitHub and a person start the worker in the same second."""
    w = world(worker_import_concurrency=4)
    down = threading.Event()
    down.set()

    def flaky(_cursor: str | None) -> None:
        if down.is_set():
            raise ConnectorError("the provider is down")

    for n in range(6):
        w.add(f"s{n}", [record(f"s{n}", 1)], seconds=0.1, on_fetch=flaky if n == 3 else None)
    w.worker("setup").start()

    def starts(names: list[str]) -> dict[str, list[str]]:
        results: list[Any] = []
        threads = [
            threading.Thread(target=lambda name=name: results.append(w.batch(name)))
            for name in names
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        assert len(results) == len(names)
        ran: dict[str, list[str]] = {}
        for result in results:
            for item in result.ran:
                if item["task_key"].startswith("ingest:"):
                    ran.setdefault(item["task_key"], []).append(item["status"])
        return ran

    assert starts(["vercel", "github", "person"]) == {
        f"ingest:s{n}": ["failed" if n == 3 else "succeeded"] for n in range(6)
    }
    failed = select(ScheduledTask).where(ScheduledTask.task_key == "ingest:s3")
    with w.factory() as session:
        task = session.scalar(failed)
        succeeded = session.scalar(
            select(func.min(ScheduledTask.next_run_at)).where(
                ScheduledTask.task_key.like("ingest:%"), ScheduledTask.task_key != "ingest:s3"
            )
        )
        assert task.consecutive_failures == 1 and task.next_run_at < succeeded
    # Two hours later, at the next start, it is tried again.
    down.clear()
    with w.factory() as session, session.begin():
        session.execute(
            update(ScheduledTask)
            .where(ScheduledTask.task_key.like("ingest:%"))
            .values(next_run_at=ScheduledTask.next_run_at - timedelta(hours=2))
        )
    assert starts(["vercel", "github"])["ingest:s3"] == ["succeeded"]
    assert w.scalar(select(func.count()).select_from(Job)) == 6


def test_a_run_with_nothing_due_costs_the_database_almost_nothing(world: Any) -> None:
    w = world(worker_import_concurrency=4)
    for n in range(20):
        w.add(f"s{n}", [record(f"s{n}", 1)])
    w.batch("first")
    statements: list[str] = []
    event.listen(w.engine, "before_cursor_execute", lambda *a: statements.append(a[2]))
    result = w.batch("idle")
    assert result.ran == [] and result.exit_code == 0
    # The schedule of each source is confirmed; beyond that a few statements in all.
    assert len(statements) <= 3 * 20 + 40, len(statements)


def test_a_database_outage_stops_every_import_thread_and_is_reported(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy.exc import OperationalError

    w = world(worker_import_concurrency=3)
    for n in range(6):
        w.add(f"s{n}", [record(f"s{n}", 1)])
    worker = w.worker()
    worker.start()
    before = threading.active_count()

    def lost(_task: Any) -> dict[str, Any]:
        raise OperationalError("select 1", {}, Exception("connection lost"))

    monkeypatch.setattr(worker, "_execute", lost)
    with pytest.raises(OperationalError):
        worker.run_imports([])
    assert threading.active_count() == before


def test_a_stop_lets_running_imports_finish_and_starts_no_more(world: Any) -> None:
    w = world(worker_import_concurrency=2)
    worker = w.worker()
    for n in range(6):
        w.add(f"s{n}", [record(f"s{n}", 1)], seconds=0.3, on_fetch=lambda _c: worker.stop())
    result = run_batch(worker, max_seconds=120, require_restricted=False)
    assert result.outcome == "stopped"
    assert set(imports(result).values()) == {"succeeded"} and 1 <= len(result.ran) <= 2
    held = (
        select(func.count())
        .select_from(ScheduledTask)
        .where(ScheduledTask.lease_owner.is_not(None))
    )
    assert w.scalar(held) == 0


def test_switching_a_source_on_makes_its_import_due(world: Any) -> None:
    w = world()
    for key in ("on", "off"):
        w.add(key, [record(key, 1)])
    w.worker().start()

    def switch(key: str, enabled: bool, at: datetime) -> None:
        with w.factory() as session, session.begin():
            session.execute(
                update(Source)
                .where(Source.source_key == key)
                .values(is_enabled=enabled, enabled_changed_at=at)
            )

    later = T0 + timedelta(hours=9)
    with w.factory() as session, session.begin():
        session.execute(update(ScheduledTask).values(last_started_at=T0, next_run_at=later))
    now = T0 + timedelta(minutes=10)

    def bring_forward() -> list[str]:
        with w.factory() as session, session.begin():
            return bring_forward_switched_on(session, now)

    switch("on", True, T0 - timedelta(hours=1))  # was on already when the task last ran
    switch("off", False, T0 + timedelta(minutes=5))
    assert bring_forward() == []
    switch("on", True, T0 + timedelta(minutes=5))
    assert bring_forward() == ["ingest:on"]
    assert bring_forward() == []  # due now, nothing left to move
    due = select(ScheduledTask.task_key).where(ScheduledTask.next_run_at <= now)
    assert w.scalar(due) == "ingest:on"


def test_first_imports_name_real_sources() -> None:
    from conftest import SHIPPED_APPROVALS

    approved = {f"ingest:{key}" for key in SHIPPED_APPROVALS}
    assert set(worker_tasks.IMPORT_FIRST) <= approved

"""PostgreSQL integration tests: listing lifecycle, enrichment backfill and the worker."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session, sessionmaker
from support import FakeClock

from screed_api.catalogue.lifecycle import refresh_lifecycle
from screed_api.catalogue.reclassify import reclassify_batch
from screed_api.config import Settings
from screed_api.ingestion.connectors import build_default_registry, fixture
from screed_api.ingestion.connectors.fixture import (
    FixtureConnector,
    fixture_descriptor,
    load_dataset,
)
from screed_api.ingestion.contracts import (
    AuthorizationStatus,
    ConnectorDescriptor,
    ConnectorError,
    FetchContext,
    RawListing,
    SourceKind,
    SourcePage,
)
from screed_api.ingestion.pipeline import IngestionPipeline, RunReport
from screed_api.ingestion.resilience import Clock
from screed_api.intelligence import CLASSIFIER_VERSION
from screed_api.models import (
    Company,
    Job,
    JobSource,
    ScheduledTask,
    Source,
    SourceRun,
    TaskRun,
    WorkerHeartbeat,
)
from screed_api.worker import tasks as worker_tasks
from screed_api.worker.runner import Worker
from screed_api.worker.scheduler import claim_next, complete, sync_schedules
from screed_api.worker.tasks import plan_schedules

pytestmark = pytest.mark.postgres


@pytest.fixture(autouse=True)
def bundled_dates(monkeypatch: pytest.MonkeyPatch) -> None:
    """The registry moves the fixture dates to the real clock; these tests have their own."""
    monkeypatch.setattr(fixture, "recent_dataset", lambda name, _now: fixture.load_dataset(name))


T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)
STALE = timedelta(hours=72)
CLOSE = timedelta(days=21)
BOARD_A = "fixture_board_a"


def settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **{"environment": "test", **overrides})


def run_board(
    factory: sessionmaker[Session],
    records: Any = None,
    *,
    at: datetime = T0,
    key: str = BOARD_A,
    connector: Any = None,
) -> RunReport:
    clock = FakeClock()
    pipeline = IngestionPipeline(
        factory,
        settings(),
        clock=Clock(clock.monotonic, clock.sleep),
        rng=random.Random(7),
        now=lambda: at,
    )
    if connector is None:
        dataset = load_dataset(key) if records is None else records
        connector = FixtureConnector(fixture_descriptor(key, f"{key} (synthetic)"), list(dataset))
    return pipeline.run(connector, trigger="test")


def without(record_id: str) -> list[dict[str, Any]]:
    return [r for r in load_dataset(BOARD_A) if r.get("id") != record_id]


def job_by_title(session: Session, title: str) -> Job:
    return session.scalars(select(Job).where(Job.title == title)).one()


def lifecycle(factory: sessionmaker[Session], now: datetime) -> dict[str, int]:
    with factory() as session, session.begin():
        return refresh_lifecycle(session, now=now, stale_after=STALE, close_after=CLOSE).as_dict()


# --- missing-listing detection --------------------------------------------------


def test_full_snapshot_marks_absent_listings_missing_and_relisting_clears(
    pg_session_factory: sessionmaker[Session],
) -> None:
    run_board(pg_session_factory)
    t1 = T0 + timedelta(hours=1)
    report = run_board(pg_session_factory, without("A-1008"), at=t1)
    assert report.status == "succeeded" and report.missing_marked == 1
    with pg_session_factory() as session:
        missing = session.scalars(
            select(JobSource.external_job_id).where(JobSource.missing_since.is_not(None))
        ).all()
        assert missing == ["A-1008"]
        assert (
            session.scalar(
                select(SourceRun.missing_count).order_by(SourceRun.started_at.desc()).limit(1)
            )
            == 1
        )

    # A second absence does not move the timestamp (the first sighting counts).
    run_board(pg_session_factory, without("A-1008"), at=t1 + timedelta(hours=1))
    with pg_session_factory() as session:
        assert (
            session.scalar(
                select(JobSource.missing_since).where(JobSource.external_job_id == "A-1008")
            )
            == t1
        )

    run_board(pg_session_factory, at=t1 + timedelta(hours=2))
    with pg_session_factory() as session:
        assert session.scalar(select(func.count()).where(JobSource.missing_since.is_not(None))) == 0


class FailingSecondPage(FixtureConnector):
    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        if cursor is not None:
            raise ConnectorError("bad_request", "page 2 rejected", retryable=False)
        return super().fetch_page(cursor, context)


class LoopingCursor(FixtureConnector):
    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        page = super().fetch_page(None, context)
        return SourcePage(listings=page.listings, next_cursor="same")


def test_partial_run_never_marks_listings_missing(pg_session_factory) -> None:
    run_board(pg_session_factory)
    descriptor = fixture_descriptor(BOARD_A, "board a (synthetic)")
    report = run_board(
        pg_session_factory,
        connector=FailingSecondPage(descriptor, without("A-1008")),
        at=T0 + timedelta(hours=1),
    )
    assert report.status == "partial" and report.missing_marked == 0
    with pg_session_factory() as session:
        assert session.scalar(select(func.count()).where(JobSource.missing_since.is_not(None))) == 0


class Unusable(FixtureConnector):
    """Answers, but with records that no longer have the expected fields."""

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        return SourcePage(
            listings=[RawListing(payload={"changed": True}, external_id="X-1")], next_cursor=None
        )


@pytest.mark.parametrize("broken", ["empty", "unusable"])
def test_a_broken_answer_does_not_take_a_whole_source_away(
    pg_session_factory, monkeypatch, broken: str
) -> None:
    from screed_api.ingestion import pipeline
    from screed_api.ingestion.attention import PASSING_ERRORS

    first = run_board(pg_session_factory)
    descriptor = fixture_descriptor(BOARD_A, "board a (synthetic)")

    def answer(hours: int) -> Any:
        connector = (
            FixtureConnector(descriptor, [])
            if broken == "empty"
            else Unusable(descriptor, list(load_dataset(BOARD_A)))
        )
        return run_board(pg_session_factory, connector=connector, at=T0 + timedelta(hours=hours))

    monkeypatch.setattr(pipeline, "EMPTY_SNAPSHOT_FLOOR", first.accepted)
    report = answer(1)
    assert (report.status, report.error_code) == ("partial", "empty_snapshot")
    assert report.missing_marked == 0
    with pg_session_factory() as session:
        assert session.scalar(select(func.count()).where(JobSource.missing_since.is_not(None))) == 0
        assert session.scalar(select(Source.health_status)) == "degraded"
    assert "empty_snapshot" not in PASSING_ERRORS  # so the operator is told

    # The next good import is an ordinary one.
    assert run_board(pg_session_factory, at=T0 + timedelta(hours=2)).status == "succeeded"

    # A small board can really be empty.
    monkeypatch.setattr(pipeline, "EMPTY_SNAPSHOT_FLOOR", first.accepted + 1)
    report = answer(3)
    assert report.status == "succeeded" and report.missing_marked == first.accepted


def test_repeated_cursor_ends_run_as_partial(pg_session_factory) -> None:
    descriptor = fixture_descriptor(BOARD_A, "board a (synthetic)")
    report = run_board(
        pg_session_factory, connector=LoopingCursor(descriptor, list(load_dataset(BOARD_A)))
    )
    assert (report.status, report.error_code, report.pages) == ("partial", "cursor_loop", 2)
    assert report.missing_marked == 0


# --- lifecycle --------------------------------------------------------------------


def test_lifecycle_stale_then_delisted_then_reopened(pg_session_factory) -> None:
    run_board(pg_session_factory)
    t1 = T0 + timedelta(hours=1)
    run_board(pg_session_factory, without("A-1008"), at=t1)

    assert lifecycle(pg_session_factory, t1 + timedelta(minutes=5)) == {
        "expired": 0,
        "stale": 1,
        "delisted": 0,
        "unverified": 0,
        "reopened": 0,
    }
    # Idempotent: nothing changes on a second pass at the same time.
    assert set(lifecycle(pg_session_factory, t1 + timedelta(minutes=5)).values()) == {0}

    # Others keep being re-verified; Marketing Lead stays missing past close_after.
    t2 = t1 + CLOSE + timedelta(hours=1)
    run_board(pg_session_factory, without("A-1008"), at=t2)
    result = lifecycle(pg_session_factory, t2)
    assert (result["delisted"], result["unverified"]) == (1, 0)
    with pg_session_factory() as session:
        job = job_by_title(session, "Marketing Lead")
        assert (job.status, job.closed_reason, job.closed_at) == ("closed", "delisted", t2)
        assert session.scalar(select(func.count()).where(Job.status == "open")) == 8

    # The listing comes back: ingestion reopens it and clears the closure.
    t3 = t2 + timedelta(hours=1)
    run_board(pg_session_factory, at=t3)
    with pg_session_factory() as session:
        job = job_by_title(session, "Marketing Lead")
        assert (job.status, job.closed_reason, job.closed_at) == ("open", None, None)
        assert job.status_changed_at == t3


def test_job_with_another_active_listing_stays_open(pg_session_factory) -> None:
    run_board(pg_session_factory)
    run_board(pg_session_factory, key="fixture_board_b")
    t1 = T0 + timedelta(hours=1)
    run_board(pg_session_factory, without("A-1001"), at=t1)
    run_board(pg_session_factory, key="fixture_board_b", at=t1)
    lifecycle(pg_session_factory, t1 + timedelta(minutes=1))
    with pg_session_factory() as session:
        # Board B still lists it, so the job stays open and now shows B's text.
        assert job_by_title(session, "Senior Backend Engineer (Remote)").status == "open"


def test_unverified_jobs_go_stale_then_close(pg_session_factory) -> None:
    run_board(pg_session_factory)
    result = lifecycle(pg_session_factory, T0 + STALE + timedelta(hours=1))
    assert result["stale"] == 9
    result = lifecycle(pg_session_factory, T0 + CLOSE + timedelta(hours=1))
    assert result["unverified"] == 9
    with pg_session_factory() as session:
        reasons = set(session.scalars(select(Job.closed_reason)).all())
        assert reasons == {"unverified"}


def test_a_partial_feed_never_closes_a_job_for_its_absence(pg_session_factory) -> None:
    run_board(pg_session_factory)
    with pg_session_factory() as session, session.begin():
        source = session.scalar(select(Source))
        source.policy = {**source.policy, "close_when_unseen": False}
    result = lifecycle(pg_session_factory, T0 + CLOSE + timedelta(hours=1))
    # Out of the search, but not declared closed; only a stated closing date does that.
    assert (result["unverified"], result["delisted"], result["stale"]) == (0, 0, 9)
    result = lifecycle(pg_session_factory, datetime(2027, 2, 1, tzinfo=UTC))
    assert (result["expired"], result["unverified"]) == (1, 0)
    run_board(pg_session_factory, at=datetime(2027, 2, 2, tzinfo=UTC))
    with pg_session_factory() as session:
        assert job_by_title(session, "Marketing Lead").status == "open"


def test_closing_date_expires_jobs(pg_session_factory) -> None:
    run_board(pg_session_factory)
    after_close = datetime(2027, 2, 1, tzinfo=UTC)
    assert lifecycle(pg_session_factory, after_close)["expired"] == 1
    with pg_session_factory() as session:
        job = job_by_title(session, "Data Analyst")
        assert (job.status, job.closed_reason) == ("closed", "expired")
    # Re-ingesting after the closing date keeps it closed as expired.
    run_board(pg_session_factory, at=after_close + timedelta(hours=1))
    with pg_session_factory() as session:
        assert job_by_title(session, "Data Analyst").status == "closed"
        assert job_by_title(session, "Marketing Lead").status == "open"


def test_stale_job_with_recent_verification_is_reopened(pg_session_factory) -> None:
    run_board(pg_session_factory)
    with pg_session_factory() as session, session.begin():
        session.execute(
            update(Job).where(Job.title == "Marketing Lead").values(status="possibly_stale")
        )
    assert lifecycle(pg_session_factory, T0 + timedelta(hours=1))["reopened"] == 1


def test_lifecycle_rejects_inconsistent_thresholds(pg_session_factory) -> None:
    with pg_session_factory() as session, pytest.raises(ValueError):
        refresh_lifecycle(session, now=T0, stale_after=CLOSE, close_after=STALE)


# --- enrichment backfill and company data ------------------------------------------


def test_reclassify_backfills_old_and_missing_versions_without_touching_source_values(
    pg_session_factory,
) -> None:
    run_board(pg_session_factory)
    with pg_session_factory() as session, session.begin():
        session.execute(
            update(Job)
            .where(Job.title.in_(("Senior Backend Engineer", "Product Designer")))
            .values(classifier_version=None, job_function=None, quality_score=None)
        )
        session.execute(
            update(Job).where(Job.title == "Marketing Lead").values(classifier_version="rules-0")
        )
    with pg_session_factory() as session, session.begin():
        assert reclassify_batch(session, limit=2) == 2
    with pg_session_factory() as session, session.begin():
        assert reclassify_batch(session, limit=10) == 1
        assert reclassify_batch(session, limit=10) == 0
    with pg_session_factory() as session:
        backend = job_by_title(session, "Senior Backend Engineer")
        assert backend.classifier_version == CLASSIFIER_VERSION
        assert backend.job_function == "engineering" and backend.quality_score is not None
        assert backend.seniority == "senior"  # explicit source value kept
        assert backend.field_provenance["seniority"]["origin"] == "source"
        assert "python" in backend.skills


def test_company_website_is_filled_but_never_overwritten(pg_session_factory) -> None:
    records = list(load_dataset(BOARD_A))
    first = [dict(r) for r in records]
    for r in first:
        r["company"] = {k: v for k, v in r["company"].items() if k != "website"}
    run_board(pg_session_factory, first)
    with pg_session_factory() as session:
        assert session.scalar(select(func.count()).where(Company.website_url.is_not(None))) == 0
    run_board(pg_session_factory, records, at=T0 + timedelta(hours=1))
    changed = [dict(r) for r in records]
    changed[0] = {
        **changed[0],
        "company": {**changed[0]["company"], "website": "https://other.example/"},
    }
    run_board(pg_session_factory, changed, at=T0 + timedelta(hours=2))
    with pg_session_factory() as session:
        sites = session.scalars(
            select(Company.website_url).where(Company.website_url.is_not(None))
        ).all()
        assert sites == ["https://www.fixture-analytics.example/"]


# --- scheduler and worker --------------------------------------------------------


class MutableClock:
    def __init__(self, start: datetime) -> None:
        self.value = start

    def __call__(self) -> datetime:
        return self.value

    def advance(self, **kwargs: float) -> None:
        self.value += timedelta(**kwargs)


def make_worker(factory, clock: MutableClock, worker_id: str = "w-test", **overrides) -> Worker:  # noqa: ANN001
    s = settings(**overrides)
    fake = FakeClock()
    return Worker(
        factory,
        s,
        build_default_registry(),
        worker_id=worker_id,
        now=clock,
        pipeline_factory=lambda: IngestionPipeline(
            factory, s, clock=Clock(fake.monotonic, fake.sleep), rng=random.Random(3), now=clock
        ),
        rng=random.Random(5),
    )


def schedules(factory) -> dict[str, ScheduledTask]:  # noqa: ANN001
    with factory() as session:
        return {t.task_key: t for t in session.scalars(select(ScheduledTask))}


def test_worker_runs_every_due_task_once_then_sleeps(pg_session_factory) -> None:
    clock = MutableClock(T0)
    worker = make_worker(pg_session_factory, clock)
    assert worker.start() == {"desired": 9, "disabled": 0, "registered_sources": 45}
    tick = worker.run_due()
    assert sorted(r["task_key"] for r in tick.ran) == [
        "ingest:fixture_board_a",
        "ingest:fixture_board_b",
        "maintenance:duplicates",
        "maintenance:lifecycle",
        "maintenance:matching",
        "maintenance:prune",
        "maintenance:reclassify",
        "maintenance:recover_runs",
        # Delivery tasks are only scheduled when a bot token is configured.
        "notifications:maintenance",
    ]
    assert {r["status"] for r in tick.ran} == {"succeeded"}
    assert worker.run_due().count == 0  # nothing is due any more
    # The worker sleeps until the next due task (hourly here), never longer.
    assert 3600 <= worker.seconds_until_next() <= 3600 + 60

    with pg_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Job)) == 12
        beat = session.get(WorkerHeartbeat, "w-test")
        assert (beat.tasks_succeeded, beat.tasks_failed, beat.current_task) == (9, 0, None)
        assert session.scalar(select(func.count()).where(TaskRun.status == "succeeded")) == 9

    clock.advance(minutes=62)
    again = {r["task_key"] for r in worker.run_due().ran}
    assert again == {
        "ingest:fixture_board_a",
        "ingest:fixture_board_b",
        "maintenance:lifecycle",
        "maintenance:matching",
        "maintenance:recover_runs",  # hourly; reclassify (6h) and prune (24h) are not due
        "notifications:maintenance",
    }
    worker.shutdown()
    with pg_session_factory() as session:
        assert session.get(WorkerHeartbeat, "w-test").stopped_at == clock.value


def test_seconds_until_next_is_capped(pg_session_factory) -> None:
    clock = MutableClock(T0)
    worker = make_worker(pg_session_factory, clock, worker_max_sleep_seconds=120)
    assert worker.seconds_until_next() == 120  # no schedules at all
    worker.start()
    assert worker.seconds_until_next() == 1.0  # overdue now → minimum


def test_failed_task_backs_off_and_recovers(pg_session_factory, monkeypatch) -> None:
    clock = MutableClock(T0)
    worker = make_worker(pg_session_factory, clock, worker_retry_base_seconds=60)
    worker.start()
    calls = {"n": 0}

    def flaky(ctx, params):  # noqa: ANN001, ANN202
        calls["n"] += 1
        if calls["n"] <= 2:
            raise RuntimeError("database hiccup")
        return {"ok": True}

    monkeypatch.setitem(worker_tasks.HANDLERS, "lifecycle", flaky)
    worker.run_due()
    task = schedules(pg_session_factory)["maintenance:lifecycle"]
    assert (task.last_status, task.consecutive_failures) == ("failed", 1)
    assert "RuntimeError: database hiccup" in task.last_error
    assert timedelta(seconds=60) <= task.next_run_at - T0 <= timedelta(seconds=66)
    assert task.lease_owner is None

    clock.advance(seconds=70)
    assert [r["task_key"] for r in worker.run_due().ran] == ["maintenance:lifecycle"]
    task = schedules(pg_session_factory)["maintenance:lifecycle"]
    assert task.consecutive_failures == 2
    assert timedelta(seconds=120) <= task.next_run_at - clock.value <= timedelta(seconds=132)

    clock.advance(seconds=140)
    outcome = worker.run_due().ran
    assert [(r["status"], r["attempt"]) for r in outcome] == [("succeeded", 3)]
    task = schedules(pg_session_factory)["maintenance:lifecycle"]
    assert (task.consecutive_failures, task.last_error) == (0, None)
    with pg_session_factory() as session:
        statuses = session.scalars(
            select(TaskRun.status)
            .where(TaskRun.task_key == "maintenance:lifecycle")
            .order_by(TaskRun.started_at)
        ).all()
        assert statuses == ["failed", "failed", "succeeded"]


def test_expired_lease_is_reclaimed_and_orphan_run_closed(pg_session_factory) -> None:
    lease = timedelta(minutes=10)
    with pg_session_factory() as session, session.begin():
        sync_schedules(session, plan_schedules(build_default_registry(), settings())[-1:], T0)
    with pg_session_factory() as session, session.begin():
        crashed = claim_next(session, worker_id="w-crashed", now=T0, lease=lease)
        assert crashed is not None  # ...and the worker dies without completing it
    with pg_session_factory() as session, session.begin():
        assert (
            claim_next(session, worker_id="w-2", now=T0 + timedelta(minutes=5), lease=lease) is None
        )
    later = T0 + lease + timedelta(seconds=1)
    with pg_session_factory() as session, session.begin():
        reclaimed = claim_next(session, worker_id="w-2", now=later, lease=lease)
        assert reclaimed is not None and reclaimed.task_key == crashed.task_key
        complete(
            session, reclaimed, worker_id="w-2", status="succeeded", now=later, started_at=later
        )
    with pg_session_factory() as session:
        runs = session.execute(
            select(TaskRun.worker_id, TaskRun.status, TaskRun.error).order_by(TaskRun.started_at)
        ).all()
        assert runs == [
            ("w-crashed", "failed", "lease expired before completion"),
            ("w-2", "succeeded", None),
        ]


def test_concurrent_workers_never_claim_the_same_task(pg_session_factory) -> None:
    lease = timedelta(minutes=10)
    with pg_session_factory() as session, session.begin():
        sync_schedules(session, plan_schedules(build_default_registry(), settings()), T0)
    first = pg_session_factory()
    second = pg_session_factory()
    try:
        first.begin()
        second.begin()
        a = claim_next(first, worker_id="w-a", now=T0, lease=lease)
        b = claim_next(second, worker_id="w-b", now=T0, lease=lease)  # must not block
        assert a is not None and b is not None and a.task_key != b.task_key
        first.commit()
        second.commit()
    finally:
        first.close()
        second.close()
    with pg_session_factory() as session:
        owners = dict(
            session.execute(
                select(ScheduledTask.task_key, ScheduledTask.lease_owner).where(
                    ScheduledTask.lease_owner.is_not(None)
                )
            ).all()
        )
        assert sorted(owners.values()) == ["w-a", "w-b"]


def test_disabled_source_is_skipped_not_failed(pg_session_factory) -> None:
    clock = MutableClock(T0)
    worker = make_worker(pg_session_factory, clock)
    worker.start()
    worker.run_due()
    with pg_session_factory() as session, session.begin():
        session.execute(update(Source).where(Source.source_key == BOARD_A).values(is_enabled=False))
    clock.advance(minutes=62)
    outcome = {r["task_key"]: r for r in worker.run_due().ran}
    assert outcome["ingest:fixture_board_a"]["status"] == "skipped"
    assert "source_disabled" in outcome["ingest:fixture_board_a"]["error"]
    assert outcome["ingest:fixture_board_b"]["status"] == "succeeded"
    task = schedules(pg_session_factory)["ingest:fixture_board_a"]
    assert task.consecutive_failures == 0  # a skip is not a failure


def test_schedules_follow_source_authorization_and_environment(pg_session_factory) -> None:
    registry = build_default_registry()
    live = ConnectorDescriptor(
        source_key="live_pending",
        display_name="Pending live source",
        kind=SourceKind.LIVE,
        authorization_status=AuthorizationStatus.PENDING_REVIEW,
        policy=registry.descriptor(BOARD_A).policy,
    )
    registry.register(live, lambda: None)  # type: ignore[arg-type,return-value]
    keys = {spec.task_key for spec in plan_schedules(registry, settings())}
    assert "ingest:live_pending" not in keys
    assert {"ingest:fixture_board_a", "ingest:fixture_board_b"} <= keys

    production = settings(environment="production")
    prod_keys = {spec.task_key for spec in plan_schedules(registry, production)}
    assert not any(key.startswith("ingest:") for key in prod_keys)
    no_fixtures = settings(worker_schedule_fixture_sources=False)
    assert not any(s.task_key.startswith("ingest:") for s in plan_schedules(registry, no_fixtures))

    # Schedules that are no longer desired are disabled, never deleted.
    with pg_session_factory() as session, session.begin():
        sync_schedules(session, plan_schedules(registry, settings()), T0)
    with pg_session_factory() as session, session.begin():
        result = sync_schedules(session, plan_schedules(registry, production), T0)
    assert result == {"desired": 7, "disabled": 2}
    tasks = schedules(pg_session_factory)
    assert len(tasks) == 9 and not tasks["ingest:fixture_board_a"].enabled


def test_recover_runs_and_prune_tasks(pg_session_factory) -> None:
    run_board(pg_session_factory)
    clock = MutableClock(T0 + timedelta(days=40))
    with pg_session_factory() as session, session.begin():
        source_id = session.scalar(select(Source.id).where(Source.source_key == BOARD_A))
        session.add(
            SourceRun(
                source_id=source_id,
                status="running",
                trigger="test",
                started_at=clock.value - timedelta(hours=3),
                heartbeat_at=clock.value - timedelta(hours=3),
            )
        )
        session.add(
            TaskRun(
                task_key="old",
                task_type="prune",
                worker_id="w",
                status="succeeded",
                started_at=T0 - timedelta(days=60),
            )
        )
    worker = make_worker(pg_session_factory, clock)
    worker.start()
    outcome = {r["task_key"]: r for r in worker.run_due().ran}
    assert outcome["maintenance:recover_runs"]["status"] == "succeeded"
    with pg_session_factory() as session:
        assert session.scalar(select(func.count()).where(SourceRun.error_code == "abandoned")) == 1
        assert session.scalar(select(func.count()).where(TaskRun.task_key == "old")) == 0
        # The run at T0 is older than the 30-day retention: its rejections are
        # pruned; the worker's own fresh run keeps its four.
        old_rejections = text(
            "SELECT count(*) FROM source_run_rejections r JOIN source_runs s"
            " ON s.id = r.source_run_id WHERE s.started_at < :cutoff"
        )
        assert session.scalar(old_rejections, {"cutoff": clock.value - timedelta(days=30)}) == 0
        assert session.scalar(text("SELECT count(*) FROM source_run_rejections")) == 4
        # ...but the catalogue itself is never pruned.
        assert session.scalar(select(func.count()).select_from(Job)) >= 9

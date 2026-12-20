"""PostgreSQL integration tests for the ingestion pipeline (Issue #3 acceptance)."""

from __future__ import annotations

import copy
import random
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import event, func, select, update
from sqlalchemy.orm import Session, sessionmaker
from support import FakeClock

from screed_api.config import Settings
from screed_api.ingestion import persistence
from screed_api.ingestion.connectors.fixture import (
    FIXTURE_POLICY,
    FixtureConnector,
    fixture_descriptor,
    load_dataset,
)
from screed_api.ingestion.contracts import (
    AuthorizationStatus,
    ConnectorDescriptor,
    ConnectorError,
    SourceKind,
    SourcePolicy,
)
from screed_api.ingestion.pipeline import IngestionPipeline
from screed_api.ingestion.registry import SourceNotRunnable
from screed_api.ingestion.resilience import Clock, RetryPolicy
from screed_api.ingestion.runs import SourceBusy
from screed_api.models import Company, Job, JobSource, Source, SourceRun, SourceRunRejection

pytestmark = pytest.mark.postgres

BOARD_A = fixture_descriptor("fixture_board_a", "Fixture Board A (synthetic)")
BOARD_B = fixture_descriptor("fixture_board_b", "Fixture Board B (synthetic)")


class Harness:
    def __init__(self, factory: sessionmaker[Session], **settings: Any) -> None:
        self.factory = factory
        self.clock = FakeClock()
        self.time = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
        self.settings = Settings(_env_file=None, environment="test", **settings)

    def tick(self, delta: timedelta = timedelta(minutes=1)) -> None:
        self.time += delta

    def pipeline(self, retry: RetryPolicy | None = None) -> IngestionPipeline:
        return IngestionPipeline(
            self.factory,
            self.settings,
            clock=Clock(self.clock.monotonic, self.clock.sleep),
            rng=random.Random(42),
            now=lambda: self.time,
            retry_policy=retry or RetryPolicy(max_attempts=3, base_delay_seconds=1),
        )

    def count(self, model: Any) -> int:
        with self.factory() as session:
            return session.scalar(select(func.count()).select_from(model))

    def run(self, connector: FixtureConnector, retry: RetryPolicy | None = None):
        return self.pipeline(retry).run(connector, trigger="test")


def board(descriptor: ConnectorDescriptor = BOARD_A, records=None, **kwargs) -> FixtureConnector:
    dataset = load_dataset(descriptor.source_key) if records is None else records
    return FixtureConnector(descriptor, copy.deepcopy(list(dataset)), **kwargs)


@pytest.fixture()
def harness(pg_session_factory: sessionmaker[Session]) -> Harness:
    return Harness(pg_session_factory)


def get_run(harness: Harness, run_id) -> SourceRun:
    with harness.factory() as session:
        return session.get(SourceRun, run_id)


def get_source(harness: Harness, key: str) -> Source:
    with harness.factory() as session:
        return session.scalar(select(Source).where(Source.source_key == key))


# --- ingestion, provenance and idempotency --------------------------------


def test_first_run_ingests_valid_records_and_records_rejections(harness: Harness) -> None:
    report = harness.run(board())

    assert report.status == "succeeded"
    assert (report.pages, report.fetched, report.inserted) == (3, 14, 9)
    assert (report.duplicates, report.rejected) == (1, 4)
    assert report.rejection_reasons == {
        "missing_title": 1,
        "invalid_url": 1,
        "invalid_salary": 1,
        "published_in_future": 1,
    }
    assert harness.count(Job) == 9
    assert harness.count(JobSource) == 9
    assert harness.count(Company) == 4

    run = get_run(harness, report.run_id)
    assert run.status == "succeeded" and run.finished_at is not None
    assert (run.fetched_count, run.accepted_count, run.rejected_count) == (14, 9, 4)
    assert (run.inserted_count, run.duplicate_count, run.pages_fetched) == (9, 1, 3)
    assert run.last_cursor is None

    with harness.factory() as session:
        codes = sorted(session.scalars(select(SourceRunRejection.reason_code)))
        assert codes == ["invalid_salary", "invalid_url", "missing_title", "published_in_future"]
        source = session.scalar(select(Source).where(Source.source_key == "fixture_board_a"))
        assert source.source_kind == "fixture" and source.authorization_status == "fixture"
        assert source.health_status == "healthy" and source.last_success_at == harness.time
        assert source.policy["provider"] == FIXTURE_POLICY.provider


def test_listing_provenance_is_preserved(harness: Harness) -> None:
    report = harness.run(board())
    with harness.factory() as session:
        listing, job = session.execute(
            select(JobSource, Job)
            .join(Job, Job.id == JobSource.job_id)
            .where(JobSource.external_job_id == "A-1001")
        ).one()
        assert listing.original_url.endswith("?utm_source=board_a")
        assert listing.canonical_url == "https://careers.fixture-analytics.example/jobs/1001"
        assert listing.source_published_at == datetime(2026, 11, 1, 9, tzinfo=UTC)
        assert listing.first_seen_at == listing.last_seen_at == harness.time
        assert listing.last_source_run_id == report.run_id
        assert listing.url_is_job_specific is True
        assert listing.source_metadata == {"department": "Engineering", "synthetic": True}
        assert listing.raw_payload["id"] == "A-1001"  # fixture policy permits raw storage
        assert len(listing.source_fingerprint) == 64

        assert job.title == "Senior Backend Engineer"
        assert job.status == "open" and job.last_verified_at == harness.time
        assert job.country_code == "GB" and job.work_mode == "remote"
        assert (job.salary_min, job.salary_max, job.salary_currency) == (70000, 90000, "GBP")
        assert job.primary_source_id == listing.source_id

        unknown = session.scalar(select(Job).where(Job.title == "Marketing Lead"))
        assert unknown.work_mode is None and unknown.salary_min is None  # not invented
        undated = session.scalar(select(Job).where(Job.title == "DevOps Engineer"))
        assert undated.published_at is None

        no_id = session.scalar(
            select(JobSource).where(JobSource.canonical_url.like("%technical-writer"))
        )
        assert no_id.external_job_id is None


def test_repeat_ingestion_creates_no_duplicates(harness: Harness) -> None:
    harness.run(board())
    first_seen = {}
    with harness.factory() as session:
        for listing in session.scalars(select(JobSource)):
            first_seen[listing.id] = listing.first_seen_at

    harness.tick(timedelta(hours=1))
    second = harness.run(board())

    assert second.status == "succeeded"
    assert (second.inserted, second.updated, second.unchanged) == (0, 0, 9)
    assert harness.count(Job) == 9
    assert harness.count(JobSource) == 9
    assert harness.count(Company) == 4
    assert harness.count(SourceRun) == 2
    with harness.factory() as session:
        for listing in session.scalars(select(JobSource)):
            assert listing.first_seen_at == first_seen[listing.id]
            assert listing.last_seen_at == harness.time
            assert listing.last_source_run_id == second.run_id
        assert set(session.scalars(select(Job.last_verified_at))) == {harness.time}


def test_one_canonical_job_keeps_listings_from_multiple_sources(harness: Harness) -> None:
    harness.run(board(BOARD_A))
    harness.tick()
    report = harness.run(board(BOARD_B))

    assert (report.merged, report.inserted) == (2, 3)
    assert harness.count(Job) == 12
    assert harness.count(JobSource) == 14
    with harness.factory() as session:

        def listings_for(external_id: str) -> list[str]:
            job_id = session.scalar(
                select(JobSource.job_id).where(JobSource.external_job_id == external_id)
            )
            return sorted(
                session.scalars(select(JobSource.external_job_id).where(JobSource.job_id == job_id))
            )

        # Same job-specific URL and same company identity (case differs): merged.
        assert listings_for("A-1001") == ["A-1001", "B-77"]
        assert listings_for("A-1003") == ["A-1003", "B-78"]
        # Same URL, different company identity: never merged.
        assert listings_for("A-1007") == ["A-1007"]
        # Same title and company, different URL: never merged on title alone.
        assert listings_for("A-1002") == ["A-1002"]

        merged = session.scalar(
            select(Job).join(JobSource).where(JobSource.external_job_id == "B-77")
        )
        # The primary source owns content; the secondary listing does not overwrite it.
        assert merged.title == "Senior Backend Engineer"
        assert merged.last_seen_at == harness.time

    harness.tick()
    again = harness.run(board(BOARD_B))
    assert (again.inserted, again.merged, again.unchanged) == (0, 0, 5)
    assert harness.count(JobSource) == 14


def test_material_change_updates_primary_job_but_secondary_cannot_overwrite(
    harness: Harness,
) -> None:
    harness.run(board(BOARD_A))
    harness.run(board(BOARD_B))

    changed_a = copy.deepcopy(list(load_dataset("fixture_board_a")))
    changed_a[1]["title"] = "Senior Data Analyst"
    harness.tick()
    report = harness.run(board(BOARD_A, changed_a))
    assert (report.updated, report.unchanged) == (1, 8)

    changed_b = copy.deepcopy(list(load_dataset("fixture_board_b")))
    changed_b[0]["title"] = "Totally Different Title"
    harness.tick()
    report_b = harness.run(board(BOARD_B, changed_b))
    assert report_b.updated == 1

    with harness.factory() as session:
        titles = set(session.scalars(select(Job.title)))
        assert "Senior Data Analyst" in titles and "Data Analyst" in titles  # B-80 untouched
        assert "Totally Different Title" not in titles
        assert "Senior Backend Engineer" in titles


def test_listing_without_id_adopts_id_when_source_starts_supplying_it(harness: Harness) -> None:
    descriptor = fixture_descriptor("fx_adopt", "Adopt (synthetic)")
    record = {"id": None, "title": "Role", "url": "https://adopt.example/jobs/1"}
    harness.run(board(descriptor, [record]))
    harness.tick()
    report = harness.run(board(descriptor, [{**record, "id": "ID-1"}]))
    assert report.inserted == 0
    with harness.factory() as session:
        assert list(session.scalars(select(JobSource.external_job_id))) == ["ID-1"]


def test_conflicting_identity_in_same_source_is_rejected_not_merged(harness: Harness) -> None:
    descriptor = fixture_descriptor("fx_conflict", "Conflict (synthetic)")
    harness.run(board(descriptor, [{"id": "1", "title": "One", "url": "https://c.example/j"}]))
    harness.tick()
    report = harness.run(
        board(descriptor, [{"id": "2", "title": "Two", "url": "https://c.example/j?utm_x=y"}])
    )
    assert report.rejection_reasons == {"canonical_url_conflict": 1}
    assert harness.count(Job) == 1
    with harness.factory() as session:
        stored = session.scalar(select(SourceRunRejection))
        assert (stored.external_job_id, stored.reason_code) == ("2", "canonical_url_conflict")


def test_closed_job_reopens_when_listed_again(harness: Harness) -> None:
    harness.run(board())
    with harness.factory() as session, session.begin():
        session.execute(update(Job).values(status="closed", closed_at=harness.time))
    harness.tick()
    harness.run(board())
    with harness.factory() as session:
        assert set(session.scalars(select(Job.status))) == {"open"}
        assert set(session.scalars(select(Job.closed_at))) == {None}


# --- failure handling and run lifecycle ---------------------------------


def test_transient_failures_are_retried_and_observable(harness: Harness) -> None:
    connector = board(
        failures={
            1: [
                ConnectorError("timeout", "t", retryable=True),
                ConnectorError("rate_limited", "r", retryable=True, retry_after_seconds=5),
            ]
        }
    )
    report = harness.run(connector)
    assert report.status == "succeeded" and report.retries == 2
    assert report.inserted == 9
    assert get_run(harness, report.run_id).retry_count == 2
    assert 5 in harness.clock.sleeps  # Retry-After honoured
    assert connector.fetch_calls == [None, "offset:5", "offset:5", "offset:5", "offset:10"]


def test_permanent_failure_after_first_page_keeps_committed_work(harness: Harness) -> None:
    connector = board(failures={1: [ConnectorError("unauthorized", "401", retryable=False)]})
    report = harness.run(connector)

    assert report.status == "partial"
    assert report.error_code == "unauthorized"
    assert harness.count(Job) == 4  # first page (5 records, 1 duplicate) committed
    run = get_run(harness, report.run_id)
    assert run.status == "partial" and run.finished_at is not None
    assert run.last_cursor == "offset:5"  # checkpoint of the last committed page
    source = get_source(harness, "fixture_board_a")
    assert source.health_status == "degraded"
    assert source.consecutive_failures == 1
    assert source.last_failure_at == harness.time
    assert source.sync_state == {}

    harness.tick()
    recovered = harness.run(board())
    assert recovered.status == "succeeded"
    assert get_source(harness, "fixture_board_a").consecutive_failures == 0


def test_failure_before_any_page_marks_run_failed(harness: Harness) -> None:
    errors = [ConnectorError("upstream_unavailable", "503", retryable=True)] * 3
    report = harness.run(board(failures={0: list(errors)}))
    assert report.status == "failed" and report.error_code == "upstream_unavailable"
    assert harness.count(Job) == 0
    run = get_run(harness, report.run_id)
    assert run.status == "failed" and run.retry_count == 2
    with harness.factory() as session:
        assert session.scalar(select(func.count()).where(SourceRun.status == "running")) == 0


def test_repeated_failures_mark_source_failing(harness: Harness) -> None:
    for _ in range(3):
        harness.tick()
        harness.run(board(failures={0: [ConnectorError("not_found", "404", retryable=False)]}))
    source = get_source(harness, "fixture_board_a")
    assert source.health_status == "failing" and source.consecutive_failures == 3


def test_internal_error_mid_run_finishes_run_and_reraises(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = {"n": 0}
    original = persistence.write_batch

    def flaky_write(*args: Any, **kwargs: Any):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("database went away")
        return original(*args, **kwargs)

    monkeypatch.setattr("screed_api.ingestion.pipeline.write_batch", flaky_write)
    with pytest.raises(RuntimeError):
        harness.run(board())
    with harness.factory() as session:
        run = session.scalar(select(SourceRun))
        assert run.status == "partial" and run.error_code == "internal_error"
        assert run.finished_at is not None
    assert harness.count(Job) == 4  # page 2's transaction rolled back as a unit


def test_stale_running_run_is_reclaimed(harness: Harness) -> None:
    harness.run(board())
    source = get_source(harness, "fixture_board_a")
    with harness.factory() as session, session.begin():
        session.add(
            SourceRun(
                source_id=source.id,
                status="running",
                started_at=harness.time - timedelta(hours=3),
                heartbeat_at=harness.time - timedelta(hours=2),
            )
        )
    report = harness.run(board())
    assert report.status == "succeeded" and report.recovered_stale_runs == 1
    with harness.factory() as session:
        statuses = sorted(
            (run.status, run.error_code or "") for run in session.scalars(select(SourceRun))
        )
        assert statuses == [("failed", "abandoned"), ("succeeded", ""), ("succeeded", "")]


def test_concurrent_run_for_same_source_is_refused(harness: Harness) -> None:
    harness.run(board())
    source = get_source(harness, "fixture_board_a")
    with harness.factory() as session, session.begin():
        session.add(SourceRun(source_id=source.id, status="running", heartbeat_at=harness.time))
    with pytest.raises(SourceBusy):
        harness.run(board())
    with harness.factory() as session:
        assert session.scalar(select(func.count()).where(SourceRun.status == "running")) == 1


def test_page_limit_stops_run_as_partial(pg_session_factory: sessionmaker[Session]) -> None:
    harness = Harness(pg_session_factory, ingestion_max_pages_per_run=2)
    report = harness.run(board())
    assert report.status == "partial" and report.error_code == "page_limit_reached"
    assert report.pages == 2
    assert get_run(harness, report.run_id).last_cursor == "offset:10"


def test_oversized_page_is_refused(pg_session_factory: sessionmaker[Session]) -> None:
    harness = Harness(pg_session_factory, ingestion_max_items_per_page=3)
    connector = board()
    connector.page_size = 5  # misbehaving connector ignoring the page limit
    connector.fetch_page = _ignore_limit(connector)
    report = harness.run(connector)
    assert report.status == "failed" and report.error_code == "page_too_large"


def _ignore_limit(connector: FixtureConnector):
    from screed_api.ingestion.contracts import RawListing, SourcePage

    def fetch(cursor, context):
        return SourcePage([RawListing(r, r.get("id")) for r in connector.records[:5]], None)

    return fetch


def test_rejection_storage_is_bounded(pg_session_factory: sessionmaker[Session]) -> None:
    harness = Harness(pg_session_factory, ingestion_max_rejections_recorded=2)
    report = harness.run(board())
    assert report.rejected == 4
    assert get_run(harness, report.run_id).rejected_count == 4
    assert harness.count(SourceRunRejection) == 2


def test_sync_state_advances_only_after_full_success(harness: Harness) -> None:
    class Watermarked(FixtureConnector):
        def next_sync_state(self, previous, completed_at):
            return {**previous, "watermark": completed_at.isoformat()}

    descriptor = fixture_descriptor("fx_watermark", "Watermark (synthetic)")
    records = load_dataset("fixture_board_a")
    failing = Watermarked(
        descriptor, records, failures={1: [ConnectorError("x", "x", retryable=False)]}
    )
    harness.run(failing)
    assert get_source(harness, "fx_watermark").sync_state == {}
    harness.tick()
    harness.run(Watermarked(descriptor, records))
    assert get_source(harness, "fx_watermark").sync_state == {"watermark": harness.time.isoformat()}


# --- rate limits, transactions and batching ------------------------------


def test_rate_limit_is_enforced_and_recorded(harness: Harness) -> None:
    descriptor = ConnectorDescriptor(
        source_key="fx_slow",
        display_name="Slow (synthetic)",
        kind=SourceKind.FIXTURE,
        authorization_status=AuthorizationStatus.FIXTURE,
        policy=FIXTURE_POLICY,
        rate_limit_per_minute=60,
        urls_identify_jobs=True,
    )
    report = harness.run(board(descriptor, load_dataset("fixture_board_a")))
    assert report.pages == 3
    assert harness.clock.sleeps == [pytest.approx(1.0), pytest.approx(1.0)]
    assert get_run(harness, report.run_id).rate_limit_wait_ms == 2000

    # An operator-tightened limit in the database takes precedence.
    with harness.factory() as session, session.begin():
        session.execute(
            update(Source).where(Source.source_key == "fx_slow").values(rate_limit_per_minute=6)
        )
    harness.clock.sleeps.clear()
    harness.tick()
    harness.run(board(descriptor, load_dataset("fixture_board_a")))
    assert harness.clock.sleeps == [pytest.approx(10.0), pytest.approx(10.0)]


def test_no_database_connection_is_held_while_fetching(harness: Harness, pg_engine) -> None:
    observed: list[int] = []
    connector = board(on_fetch=lambda cursor: observed.append(pg_engine.pool.checkedout()))
    report = harness.run(connector)
    assert report.status == "succeeded"
    assert observed == [0, 0, 0]


def test_writes_are_batched_per_page(harness: Harness, pg_engine) -> None:
    def statements_for(page_size: int) -> int:
        records = [
            {
                "id": f"{page_size}-{i}",
                "title": f"Role {i}",
                "company": {"name": f"Batch Co {i % 3} (synthetic)"},
                "url": f"https://batch.example/{page_size}/{i}",
            }
            for i in range(page_size)
        ]
        descriptor = fixture_descriptor(f"fx_batch_{page_size}", "Batch (synthetic)")
        counter = {"n": 0, "on": False}

        def count(*_: Any) -> None:
            if counter["on"]:
                counter["n"] += 1

        def on_fetch(_: Any) -> None:
            counter["on"] = True

        event.listen(pg_engine, "before_cursor_execute", count)
        try:
            harness.run(board(descriptor, records, page_size=page_size, on_fetch=on_fetch))
        finally:
            event.remove(pg_engine, "before_cursor_execute", count)
        return counter["n"]

    assert statements_for(5) == statements_for(50)


# --- authorization gate ----------------------------------------------------


def _live(status: AuthorizationStatus) -> ConnectorDescriptor:
    return ConnectorDescriptor(
        source_key="live_candidate",
        display_name="Live candidate",
        kind=SourceKind.LIVE,
        authorization_status=status,
        policy=SourcePolicy(provider="Candidate", access_method="API"),
        base_url="https://api.candidate.example",
    )


def test_unapproved_live_source_is_registered_but_never_run(harness: Harness) -> None:
    connector = board(_live(AuthorizationStatus.PENDING_REVIEW), [])
    with pytest.raises(SourceNotRunnable) as caught:
        harness.run(connector)
    assert caught.value.code == "source_not_approved"
    assert connector.fetch_calls == []
    source = get_source(harness, "live_candidate")
    assert source.source_kind == "live" and source.authorization_status == "pending_review"
    assert source.is_enabled is False
    assert harness.count(SourceRun) == 0


def test_approved_live_source_still_requires_operator_enable(harness: Harness) -> None:
    connector = board(_live(AuthorizationStatus.APPROVED), [])
    with pytest.raises(SourceNotRunnable) as caught:
        harness.run(connector)
    assert caught.value.code == "source_disabled"
    with harness.factory() as session, session.begin():
        session.execute(update(Source).values(is_enabled=True))
    report = harness.run(board(_live(AuthorizationStatus.APPROVED), []))
    assert report.status == "succeeded"


def test_fixture_sources_refused_in_production(pg_session_factory) -> None:
    harness = Harness(pg_session_factory)
    harness.settings = Settings(_env_file=None, environment="production")
    with pytest.raises(SourceNotRunnable) as caught:
        harness.run(board())
    assert caught.value.code == "fixture_not_allowed"
    assert harness.count(Job) == 0


def test_operator_disable_is_preserved_on_reregistration(harness: Harness) -> None:
    harness.run(board())
    with harness.factory() as session, session.begin():
        session.execute(update(Source).values(is_enabled=False))
    with pytest.raises(SourceNotRunnable) as caught:
        harness.run(board())
    assert caught.value.code == "source_disabled"


def test_generic_urls_never_drive_cross_source_merges(harness: Harness) -> None:
    """A source whose URLs may be generic careers pages cannot attract or cause merges."""
    generic = ConnectorDescriptor(
        source_key="fx_generic",
        display_name="Generic URLs (synthetic)",
        kind=SourceKind.FIXTURE,
        authorization_status=AuthorizationStatus.FIXTURE,
        policy=FIXTURE_POLICY,
        rate_limit_per_minute=600,
        urls_identify_jobs=False,
    )
    specific = fixture_descriptor("fx_specific", "Specific URLs (synthetic)")
    record = {
        "id": "G-1",
        "title": "Any Role",
        "company": {"name": "Shared Co (synthetic)"},
        "url": "https://shared.example/careers",
    }
    harness.run(board(generic, [record]))
    harness.tick()
    report = harness.run(board(specific, [{**record, "id": "S-1"}]))
    assert (report.inserted, report.merged) == (1, 0)

    harness.tick()
    report = harness.run(
        board(generic, [{**record, "id": "G-2", "url": "https://shared.example/careers?x=1"}])
    )
    harness.tick()
    late = harness.run(
        board(specific, [{**record, "id": "S-2", "url": "https://shared.example/careers?x=1"}])
    )
    assert late.merged == 0
    assert harness.count(Job) == 4

"""PostgreSQL tests for the job discovery engine: cross-provider duplicate review,
market coverage segments, request budgets and safe reprocessing.

All data comes from the sanitized fixture boards (no provider is contacted).
``fixture_board_a`` A-1002 and ``fixture_board_b`` B-80 are the same "Data
Analyst, Lagos" vacancy of the same company under different URLs: exactly the
case URL-based merging cannot catch.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import delete, event, func, select, update
from sqlalchemy.orm import Session, sessionmaker
from support import FakeClock
from test_notifications_postgres import NotifyEnv, env  # noqa: F401 - fixture
from test_search_api_postgres import ADMIN_TOKEN, NOW, ingest, make_client

from screed_api.catalogue import duplicates as dup
from screed_api.config import Settings
from screed_api.ingestion.connectors.fixture import (
    FixtureConnector,
    fixture_descriptor,
    load_dataset,
)
from screed_api.ingestion.contracts import ConnectorError
from screed_api.ingestion.pipeline import IngestionPipeline
from screed_api.ingestion.resilience import Clock
from screed_api.models import (
    Job,
    JobDuplicateCandidate,
    JobSource,
    Notification,
    SavedJob,
    ScheduledTask,
    Source,
    User,
    UserNotificationSettings,
)

pytestmark = pytest.mark.postgres
HEADERS = {"Authorization": f"Bearer {ADMIN_TOKEN}"}


def _job_id(session: Session, external_id: str) -> Any:
    return session.scalar(select(JobSource.job_id).where(JobSource.external_job_id == external_id))


@pytest.fixture()
def catalogue(pg_session_factory: sessionmaker[Session]) -> sessionmaker[Session]:
    ingest(pg_session_factory, "fixture_board_a")
    ingest(pg_session_factory, "fixture_board_b")
    return pg_session_factory


def detect(factory: sessionmaker[Session]) -> dup.DetectionResult:
    with factory() as session, session.begin():
        return dup.detect(session, now=NOW, changed_since=None)


def test_detection_queues_the_fuzzy_duplicate_and_nothing_distinct(catalogue) -> None:  # noqa: ANN001
    result = detect(catalogue)
    assert result.candidates_recorded == 1
    with catalogue() as session:
        (candidate,) = session.scalars(select(JobDuplicateCandidate)).all()
        pair = {candidate.job_a_id, candidate.job_b_id}
        assert pair == {_job_id(session, "A-1002"), _job_id(session, "B-80")}
        assert candidate.status == "pending" and candidate.confidence >= dup.MIN_CONFIDENCE
        assert "same_country" in candidate.evidence["signals"]
        assert "same_city" in candidate.evidence["signals"]
        assert candidate.evidence["title_key"] == "data analyst"
        assert candidate.detector_version == dup.DETECTOR_VERSION
        # Nothing was merged by detection: both jobs are still open.
        assert {session.get(Job, i).status for i in pair} == {"open"}
    # Re-running is idempotent.
    assert detect(catalogue).candidates_recorded == 0


def make_identical(factory: sessionmaker[Session]) -> tuple[Any, Any]:
    """Give the fixture pair the same full text and date, as real copies have."""
    text = " ".join(f"word{i}" for i in range(80))
    with factory() as session, session.begin():
        pair = _job_id(session, "A-1002"), _job_id(session, "B-80")
        session.execute(
            update(Job).where(Job.id.in_(pair)).values(description=text, published_at=NOW)
        )
    return pair


def test_a_near_certain_copy_is_merged_without_an_operator(catalogue) -> None:  # noqa: ANN001
    pair = make_identical(catalogue)
    assert dup.sweep(catalogue, now=NOW, changed_since=None)["merged"] == 1
    with catalogue() as session:
        (candidate,) = session.scalars(select(JobDuplicateCandidate)).all()
        assert (candidate.status, candidate.decided_by) == ("merged", dup.AUTO_ACTOR)
        jobs = {session.get(Job, i).status for i in pair}
        assert jobs == {"open", "closed"}
        sources = session.scalars(
            select(JobSource.source_id).where(JobSource.job_id == candidate.canonical_job_id)
        ).all()
        assert len(set(sources)) == 2  # both providers stay credited
    # Ingesting the copy again finds the merged job instead of creating another.
    before = _count(catalogue, Job)
    ingest(catalogue, "fixture_board_b")
    assert _count(catalogue, Job) == before
    assert dup.sweep(catalogue, now=NOW, changed_since=None)["merged"] == 0


def test_a_copy_nobody_uses_is_merged_with_few_statements(catalogue) -> None:  # noqa: ANN001
    """The worker is far from the database: each statement is a round trip."""
    make_identical(catalogue)
    sent: list[str] = []
    engine = catalogue.kw["bind"]
    listener = lambda *args: sent.append(args[2])  # noqa: E731
    event.listen(engine, "before_cursor_execute", listener)
    try:
        assert dup.sweep(catalogue, now=NOW, changed_since=None)["merged"] == 1
    finally:
        event.remove(engine, "before_cursor_execute", listener)
    for table in ("saved_jobs", "applications", "prep_plans", "career_documents"):
        assert not [q for q in sent if q.startswith(f"UPDATE {table}")]
    # Pairs that need no decision any more are cleaned up once, not after every merge.
    assert len([q for q in sent if "superseded" in q or "SET status=" in q and "decided_by" in q
                and "IN (SELECT" in q]) <= 1  # fmt: skip


def test_a_source_with_two_such_postings_is_left_to_an_operator(catalogue) -> None:  # noqa: ANN001
    first, _ = make_identical(catalogue)
    with catalogue() as session, session.begin():
        original = session.get(Job, first)
        other = session.scalar(
            select(Job)
            .join(JobSource, JobSource.job_id == Job.id)
            .where(JobSource.source_id == original.primary_source_id, Job.id != first)
            .order_by(Job.id)
            .limit(1)
        )
        for field in ("company_id", "title", "country_code", "city", "work_mode"):
            setattr(other, field, getattr(original, field))
    result = dup.sweep(catalogue, now=NOW, changed_since=None)
    assert result["merged"] == 0 and result["candidates_recorded"] >= 1


def test_sweep_reaches_every_company(catalogue, monkeypatch) -> None:  # noqa: ANN001
    everyone = detect(catalogue).companies
    assert everyone > 1
    whole = dup.detect
    monkeypatch.setattr(dup, "detect", lambda *a, **k: whole(*a, **k, company_limit=1))
    assert dup.sweep(catalogue, now=NOW, changed_since=None)["companies"] == everyone


def test_admin_merge_moves_listings_and_is_idempotent_on_reingest(catalogue) -> None:  # noqa: ANN001
    detect(catalogue)
    client = make_client(catalogue)
    listing = client.get("/v1/admin/duplicates", headers=HEADERS).json()
    assert listing["pending_total"] == 1
    item = listing["items"][0]
    assert item["job_a"]["sources"] and item["job_b"]["sources"]
    assert item["job_a"]["company_name"] == item["job_b"]["company_name"]
    with catalogue() as session:
        canonical = _job_id(session, "A-1002")
        duplicate = _job_id(session, "B-80")
        user = User(status="active", created_at=NOW, updated_at=NOW, status_changed_at=NOW)
        session.add(user)
        session.flush()
        session.add(SavedJob(user_id=user.id, job_id=duplicate, saved_at=NOW))
        session.commit()

    bad = client.post(
        f"/v1/admin/duplicates/{item['id']}/decision",
        headers=HEADERS,
        json={"decision": "merge", "operator": "ops", "canonical_job_id": str(NOW.timestamp())},
    )
    assert bad.status_code == 422
    response = client.post(
        f"/v1/admin/duplicates/{item['id']}/decision",
        headers=HEADERS,
        json={
            "decision": "merge",
            "operator": "ops  person",
            "canonical_job_id": str(canonical),
            "note": "same req ID",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "merged"
    assert response.json()["decided_by"] == "admin:ops person"

    with catalogue() as session:
        dup_job = session.get(Job, duplicate)
        assert dup_job.status == "closed" and dup_job.closed_reason == "duplicate"
        assert dup_job.duplicate_of_job_id == canonical
        sources = session.scalars(select(JobSource.job_id).where(JobSource.job_id == canonical))
        assert len(list(sources)) == 2  # attribution kept: both providers' listings
        assert session.scalar(select(SavedJob.job_id)) == canonical

    # A second decision on the same pair is refused (audit stays as decided).
    again = client.post(
        f"/v1/admin/duplicates/{item['id']}/decision",
        headers=HEADERS,
        json={"decision": "distinct", "operator": "ops"},
    )
    assert again.status_code == 409

    # Re-ingesting both providers creates no new job: listings map to the canonical.
    jobs_before = _count(catalogue, Job)
    ingest(catalogue, "fixture_board_a", at=NOW + timedelta(hours=1))
    ingest(catalogue, "fixture_board_b", at=NOW + timedelta(hours=1))
    assert _count(catalogue, Job) == jobs_before
    with catalogue() as session:
        assert session.get(Job, duplicate).status == "closed"
    assert detect(catalogue).candidates_recorded == 0

    # Search shows the vacancy once.
    page = client.get("/v1/jobs", params={"q": "Data Analyst", "include_stale": True}).json()
    assert [j["id"] for j in page["items"]].count(str(duplicate)) == 0


def test_distinct_decision_and_superseding(catalogue) -> None:  # noqa: ANN001
    detect(catalogue)
    client = make_client(catalogue)
    item = client.get("/v1/admin/duplicates", headers=HEADERS).json()["items"][0]
    response = client.post(
        f"/v1/admin/duplicates/{item['id']}/decision",
        headers=HEADERS,
        json={"decision": "distinct", "operator": "ops"},
    )
    assert response.status_code == 200 and response.json()["status"] == "distinct"
    with catalogue() as session:
        assert session.scalar(select(func.count()).where(Job.status == "closed")) == 0
    # A distinct pair is never re-queued.
    assert detect(catalogue).candidates_recorded == 0
    decided = client.get("/v1/admin/duplicates", params={"status": "distinct"}, headers=HEADERS)
    assert decided.json()["items"][0]["decided_by"] == "admin:ops"

    # A pending pair whose job closed meanwhile is superseded, not left dangling.
    with catalogue() as session, session.begin():
        session.execute(delete(JobDuplicateCandidate))
    detect(catalogue)
    with catalogue() as session, session.begin():
        session.execute(
            update(Job)
            .where(Job.id == _job_id(session, "B-80"))
            .values(status="closed", closed_reason="delisted")
        )
        assert dup.supersede_stale(session, NOW) == 1


def test_merge_refuses_jobs_sharing_a_source_and_closed_jobs(catalogue) -> None:  # noqa: ANN001
    with catalogue() as session:
        a, b = _job_id(session, "A-1002"), _job_id(session, "A-1003")
        with pytest.raises(dup.ReviewError, match="share a source"):
            dup.merge_jobs(session, canonical_id=a, duplicate_id=b, now=NOW)
        session.rollback()
        session.execute(update(Job).where(Job.id == b).values(status="closed"))
        c = _job_id(session, "B-80")
        session.execute(update(Job).where(Job.id == c).values(status="closed"))
        with pytest.raises(dup.ReviewError, match="still be open"):
            dup.merge_jobs(session, canonical_id=a, duplicate_id=c, now=NOW)


def test_duplicate_review_requires_admin(catalogue) -> None:  # noqa: ANN001
    client = make_client(catalogue)
    assert client.get("/v1/admin/duplicates").status_code == 401
    assert client.post(f"/v1/admin/duplicates/{NOW.timestamp()}/decision", json={}).status_code in (
        401,
        422,
    )
    hidden = make_client(catalogue, admin_api_token=None)
    assert hidden.get("/v1/admin/duplicates", headers=HEADERS).status_code == 404


def _count(factory: sessionmaker[Session], model: Any) -> int:
    with factory() as session:
        return session.scalar(select(func.count()).select_from(model))


# --- alerts are not repeated after a merge ------------------------------------------------


def test_merge_never_sends_a_second_alert_for_the_same_vacancy(env: NotifyEnv) -> None:  # noqa: F811
    env.subscriber()
    env.generate()
    alerted = env.notifications()[0]
    canonical = alerted.job_id
    with env.factory() as session, session.begin():
        # Model the state after a merge: the user was alerted about the vacancy
        # under the (now merged, closed) duplicate; the canonical job is matched
        # but has no alert of its own yet.
        duplicate = session.scalar(
            select(Job.id)
            .where(
                Job.id.not_in(select(Notification.job_id)),  # no alert of its own
                Job.status == "open",
            )
            .order_by(Job.id)
            .limit(1)
        )
        session.execute(
            update(Job)
            .where(Job.id == duplicate)
            .values(status="closed", closed_reason="duplicate", duplicate_of_job_id=canonical)
        )
        session.execute(
            update(Notification).where(Notification.id == alerted.id).values(job_id=duplicate)
        )
        # Force the generator to reconsider every match.
        session.execute(update(UserNotificationSettings).values(generated_through=None))
    env.generate()
    assert env.notifications(job_id=canonical) == []


# --- market coverage -----------------------------------------------------------------------


def test_coverage_reports_markets_only_for_live_data(catalogue) -> None:  # noqa: ANN001
    client = make_client(catalogue)
    report = client.get("/v1/admin/coverage", headers=HEADERS).json()
    assert report["measurable"] is False and report["markets"] is None  # fixtures only

    with catalogue() as session, session.begin():
        session.execute(  # test database only
            update(Source).values(source_kind="live", authorization_status="approved")
        )
        session.execute(update(Job).values(is_synthetic=False))
    markets = client.get("/v1/admin/coverage", headers=HEADERS).json()["markets"]
    assert markets["nigeria"]["count"] == 2  # A-1002 and B-80 (unmerged)
    assert markets["africa"]["count"] >= markets["nigeria"]["count"]
    assert markets["global_remote"]["count"] >= 1  # A-1004: remote, no country
    assert 0 <= markets["salary_disclosed"]["share"] <= 1
    assert markets["gaps"] == []


# --- provider request budgets --------------------------------------------------------------


def test_request_budget_stops_a_run_as_partial(pg_session_factory) -> None:  # noqa: ANN001
    clock = FakeClock()
    settings = Settings(
        _env_file=None,
        environment="test",
        ingestion_max_requests_per_run=3,
        ingestion_retry_base_delay_seconds=0.01,
    )
    pipeline = IngestionPipeline(
        pg_session_factory,
        settings,
        clock=Clock(clock.monotonic, clock.sleep),
        rng=random.Random(1),
        now=lambda: NOW,
    )
    descriptor = fixture_descriptor("fixture_board_a", "fixture_board_a (synthetic)")

    class Flaky(FixtureConnector):
        calls = 0

        def fetch_page(self, cursor, context):  # noqa: ANN001, ANN201
            Flaky.calls += 1
            if Flaky.calls > 1:
                raise ConnectorError("timeout", "provider timed out", retryable=True)
            return super().fetch_page(cursor, context)

    connector = Flaky(descriptor, list(load_dataset("fixture_board_a")), page_size=2)
    report = pipeline.run(connector, trigger="test")
    assert report.status == "partial"
    assert report.error_code == "request_budget_exhausted"
    assert report.requests == 3 and Flaky.calls == 3
    assert report.pages == 1


# --- safe reprocessing ----------------------------------------------------------------------


def test_run_now_only_brings_forward_safe_tasks(catalogue) -> None:  # noqa: ANN001
    client = make_client(catalogue)
    later = datetime.now(UTC) + timedelta(days=1)
    with catalogue() as session, session.begin():
        for key, task_type in (
            ("maintenance:duplicates", "detect_duplicates"),
            ("maintenance:prune", "prune"),
            ("ingest:fixture_board_a", "ingest"),
        ):
            session.add(
                ScheduledTask(
                    task_key=key,
                    task_type=task_type,
                    params={},
                    interval_seconds=3600,
                    next_run_at=later,
                )
            )
        session.execute(
            update(Source).where(Source.source_key == "fixture_board_a").values(is_enabled=False)
        )
    ok = client.post("/v1/admin/tasks/maintenance:duplicates/run-now", headers=HEADERS)
    assert ok.status_code == 200, ok.text
    with catalogue() as session:
        task = session.scalar(
            select(ScheduledTask).where(ScheduledTask.task_key == "maintenance:duplicates")
        )
        assert task.next_run_at < later
    assert (
        client.post("/v1/admin/tasks/maintenance:prune/run-now", headers=HEADERS).status_code == 403
    )
    disabled = client.post("/v1/admin/tasks/ingest:fixture_board_a/run-now", headers=HEADERS)
    assert disabled.status_code == 409
    assert client.post("/v1/admin/tasks/maintenance:duplicates/run-now").status_code == 401

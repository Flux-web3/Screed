"""PostgreSQL tests for production job operations: Jobicy ingestion with faults,
remote eligibility in search and matching, windowed-feed lifecycle, retention of
closed jobs and the storage forecast. Provider responses are synthetic."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import func, insert, select, update
from sqlalchemy.orm import Session, sessionmaker
from test_accounts_postgres import ADMIN_TOKEN, Env
from test_lifecycle_worker_postgres import MutableClock, make_worker
from test_live_sources_postgres import Harness, Responses, build, ready
from test_matching_postgres import create_profile, recalc, recommendations

from screed_api.catalogue import capacity, retention
from screed_api.catalogue.lifecycle import refresh_lifecycle
from screed_api.ingestion.connectors import jobicy
from screed_api.models import Job, JobMatch, JobSource, SavedJob
from screed_api.models.job import JobDuplicateCandidate

pytestmark = pytest.mark.postgres

NOW = datetime(2026, 12, 19, 12, tzinfo=UTC)
STALE, CLOSE = timedelta(hours=72), timedelta(days=21)
KEEP = timedelta(days=30)
PERIODS = retention.Periods(dated=KEEP, undated=timedelta(days=7))


def listing(n: int, geo: str | None, **overrides: Any) -> dict[str, Any]:
    return {
        "id": 170000 + n,
        "url": f"https://jobicy.com/jobs/{170000 + n}-backend-engineer-{n}",
        "jobTitle": f"Backend Engineer {n}",
        "companyName": f"Example Company {n}",
        "jobIndustry": ["Software Engineering"],
        "jobType": ["Full-Time"],
        "jobGeo": geo,
        "jobLevel": "Senior",
        "jobDescription": f"<p>Build Python and PostgreSQL services, team {n}.</p>",
        "pubDate": "2026-12-18T10:00:00+00:00",
        "expiryDate": "2027-01-18T23:59:59+00:00",
        **overrides,
    }


def page(*jobs: dict[str, Any], cursor: str | None = None) -> dict[str, Any]:
    return {"success": True, "jobs": list(jobs), "hasMore": bool(cursor), "nextCursor": cursor}


GEOS = {1: "USA", 2: "EMEA", 3: "Anywhere", 4: None, 5: "Canada,  UK", 6: "Nigeria"}


def ingest_jobicy(harness: Harness, *responses: Any) -> Any:
    connector = build(jobicy, "jobicy_connectors", harness, Responses(*responses))
    if harness.source("jobicy") is None:
        ready(harness, connector)
    return harness.run(connector)


@pytest.fixture()
def harness(pg_session_factory: sessionmaker[Session]) -> Harness:
    return Harness(pg_session_factory)


@pytest.fixture()
def feed(harness: Harness) -> Harness:
    report = ingest_jobicy(harness, page(*[listing(n, g) for n, g in GEOS.items()]))
    assert (report.status, report.inserted) == ("succeeded", 6)
    return harness


def numbers(titles: list[str]) -> set[int]:
    return {int(t.rsplit(" ", 1)[1]) for t in titles}


# --- ingestion: retries and idempotency ----------------------------------------------------


def test_feed_errors_are_retried_and_repeat_runs_change_nothing(harness: Harness) -> None:
    first, second = [listing(1, "USA"), listing(2, "EMEA")], [listing(3, "Anywhere")]
    report = ingest_jobicy(
        harness,
        httpx.Response(500),
        page(*first, cursor="c1"),
        httpx.Response(429, headers={"Retry-After": "2"}),
        page(*second),
    )
    assert (report.status, report.pages, report.inserted) == ("succeeded", 2, 3)
    harness.time += timedelta(hours=2)
    again = ingest_jobicy(harness, page(*first, cursor="c1"), page(*second))
    assert (again.inserted, again.updated, again.missing_marked) == (0, 0, 0)
    with harness.factory() as session:
        assert session.scalar(select(func.count()).select_from(Job)) == 3
        assert session.scalar(select(func.count()).select_from(JobSource)) == 3


def test_an_interrupted_run_keeps_its_pages_and_the_next_one_completes(harness: Harness) -> None:
    first, second = [listing(1, "USA")], [listing(2, "EMEA")]
    broken = ingest_jobicy(harness, page(*first, cursor="c1"), *[httpx.Response(503)] * 3)
    assert broken.status != "succeeded" and broken.missing_marked == 0
    harness.time += timedelta(hours=2)
    assert ingest_jobicy(harness, page(*first, cursor="c1"), page(*second)).inserted == 1
    with harness.factory() as session:
        assert session.scalar(select(func.count()).select_from(Job)) == 2


# --- remote eligibility ----------------------------------------------------------------------


def test_eligibility_is_stored_updated_and_shown(feed: Harness) -> None:
    client = Env(feed.factory).client
    items = client.get("/v1/jobs", params={"limit": 50}).json()["items"]
    shown = {int(i["title"].rsplit(" ", 1)[1]): i["remote_eligibility"] for i in items}
    assert {n: e["scope"] for n, e in shown.items()} == {
        1: "countries", 2: "regions", 3: "worldwide", 4: "unspecified", 5: "countries",
        6: "countries",
    }  # fmt: skip
    assert shown[5]["countries"] == ["CA", "GB"]
    assert shown[5]["summary"] == "Only for candidates in Canada, UK"
    # The source corrects a listing: the stored eligibility follows.
    feed.time += timedelta(hours=2)
    assert ingest_jobicy(feed, page(listing(1, "Anywhere"))).updated == 1
    with feed.factory() as session:
        job = session.scalar(select(Job).where(Job.title == "Backend Engineer 1"))
        assert (job.remote_scope, job.eligible_countries, job.country_code) == (
            "worldwide", [], None,
        )  # fmt: skip


def test_country_filter_includes_remote_jobs_open_to_that_country(feed: Harness) -> None:
    client = Env(feed.factory).client

    def found(country: str) -> set[int]:
        body = client.get("/v1/jobs", params={"country": country, "limit": 50}).json()
        return numbers([i["title"] for i in body["items"]])

    assert found("NG") == {2, 3, 6}  # EMEA, worldwide, Nigeria
    assert found("GB") == {2, 3, 5}
    assert found("US") == {1, 3}
    assert found("JP") == {3}


def test_ineligible_jobs_are_not_recommended(feed: Harness) -> None:
    env = Env(feed.factory)
    env.clock.value = NOW
    headers = env.user("ada@example.com")
    criteria = {"titles": ["Backend Engineer"], "work_modes": ["remote"], "countries": ["NG"]}
    recalc(env, headers, create_profile(env, headers, criteria)["id"])
    scores = {
        int(i["job"]["title"].rsplit(" ", 1)[1]): i["score"]
        for i in recommendations(env, headers)["items"]
    }
    assert not {1, 5} & set(scores)  # USA; Canada and UK
    assert {2, 3, 6} <= set(scores)
    if 4 in scores:  # nothing stated: never above a job known to be open to the user
        assert scores[4] <= min(scores[n] for n in (2, 3, 6))


# --- lifecycle of a feed that only shows seven days --------------------------------------------


def age(factory: Any, at: datetime) -> dict[str, int]:
    with factory() as session, session.begin():
        return refresh_lifecycle(session, now=at, stale_after=STALE, close_after=CLOSE).as_dict()


def statuses(factory: Any) -> dict[int, tuple[str, str | None]]:
    with factory() as session:
        rows = session.execute(select(Job.title, Job.status, Job.closed_reason))
        return {int(r.title.rsplit(" ", 1)[1]): (r.status, r.closed_reason) for r in rows}


def test_jobs_that_left_the_feed_window_stay_open_until_their_stated_end(
    harness: Harness,
) -> None:
    ingest_jobicy(harness, page(listing(1, "USA"), listing(2, "USA", expiryDate=None)))
    age(harness.factory, NOW + timedelta(days=10))
    assert statuses(harness.factory) == {
        1: ("open", None),
        2: ("possibly_stale", None),  # no closing date: ages as before
    }
    age(harness.factory, NOW + timedelta(days=25))
    assert statuses(harness.factory)[1] == ("open", None)
    assert statuses(harness.factory)[2] == ("closed", "unverified")
    age(harness.factory, datetime(2027, 1, 19, 1, tzinfo=UTC))
    assert statuses(harness.factory)[1] == ("closed", "expired")


def test_a_far_closing_date_is_not_trusted_for_ever(harness: Harness) -> None:
    ingest_jobicy(harness, page(listing(1, "USA", expiryDate="2027-12-01T00:00:00+00:00")))
    age(harness.factory, NOW + timedelta(days=34))
    assert statuses(harness.factory)[1] == ("open", None)
    age(harness.factory, NOW + timedelta(days=36))
    assert statuses(harness.factory)[1] == ("closed", "unverified")


def test_wrongly_stale_jobs_reopen(feed: Harness) -> None:
    with feed.factory() as session, session.begin():
        session.execute(update(Job).values(status="possibly_stale"))
    assert age(feed.factory, NOW + timedelta(days=5))["reopened"] == 6


# --- retention ---------------------------------------------------------------------------------


def close_all(factory: Any, at: datetime) -> None:
    with factory() as session, session.begin():
        session.execute(
            update(Job).values(
                status="closed", closed_reason="expired", closed_at=at, last_seen_at=at
            )
        )


def job_ids(factory: Any) -> dict[int, UUID]:
    with factory() as session:
        return {int(t.rsplit(" ", 1)[1]): i for i, t in session.execute(select(Job.id, Job.title))}


def remove(factory: Any, at: datetime) -> int:
    with factory() as session, session.begin():
        return retention.remove_batch(session, now=at, keep=PERIODS)


def test_every_reference_to_a_job_is_classified() -> None:
    names = {f"{c.table.name}.{c.name}" for c in retention.protecting_columns()}
    assert names == {
        "applications.job_id",
        "career_documents.job_id",
        "hidden_jobs.job_id",
        "job_recruitment_evidence.job_id",
        "job_reports.job_id",
        "not_interested_jobs.job_id",
        "notifications.job_id",
        "prep_plans.job_id",
        "saved_jobs.job_id",
        "viewed_jobs.job_id",
    }


def test_only_untouched_jobs_published_long_ago_are_removed(feed: Harness) -> None:
    ids = job_ids(feed.factory)
    env = Env(feed.factory)
    env.clock.value = NOW
    headers = env.user("ada@example.com")
    user = env.user_id("ada@example.com")
    assert env.client.put(f"/v1/me/saved-jobs/{ids[1]}", headers=headers).status_code < 300
    assert env.client.delete(f"/v1/me/saved-jobs/{ids[1]}", headers=headers).status_code < 300
    applied = env.client.post("/v1/me/applications", headers=headers, json={"job_id": str(ids[2])})
    assert applied.status_code == 201, applied.text
    with feed.factory() as session, session.begin():
        from screed_api.models import Notification
        from screed_api.models.personal import JobReport

        session.add(
            Notification(
                user_id=user,
                job_id=ids[3],
                channel="telegram",
                template_version="t",
                created_at=NOW,
                updated_at=NOW,
                kind="new_match",
                episode_key="first",
                score=80,
                status="sent",
                sent_at=NOW,
                scheduled_at=NOW,
                expires_at=NOW + timedelta(days=3),
                eligibility={},
            )  # fmt: skip
        )
        session.add(JobReport(user_id=user, job_id=ids[4], reason="expired", created_at=NOW))
    with feed.factory() as session, session.begin():
        published = session.scalar(select(func.min(Job.published_at)))
        session.execute(update(Job).where(Job.id == ids[5]).values(published_at=NOW))
        session.execute(update(Job).where(Job.id != ids[5]).values(published_at=published))
    close_all(feed.factory, NOW)
    assert remove(feed.factory, published + KEEP) == 0  # exactly thirty days
    later = NOW + KEEP
    with feed.factory() as session:
        assert retention.count_removable(session, now=later, keep=PERIODS) == 1
    assert remove(feed.factory, later) == 1
    # Kept: once saved (even though unsaved), applied, notified, reported, too recent.
    assert set(job_ids(feed.factory)) == {1, 2, 3, 4, 5}
    with feed.factory() as session:
        assert session.scalar(select(func.count()).select_from(JobSource)) == 5
        assert session.scalar(select(func.count()).select_from(SavedJob)) == 1
        assert session.scalar(select(func.count()).select_from(Notification)) == 1
    assert len(env.client.get("/v1/me/applications", headers=headers).json()["items"]) == 1


def test_decided_duplicates_and_canonical_jobs_are_kept_and_matches_go_along(
    feed: Harness,
) -> None:
    ids = job_ids(feed.factory)
    env = Env(feed.factory)
    env.clock.value = NOW
    headers = env.user("ada@example.com")
    recalc(env, headers, create_profile(env, headers, {"titles": ["Backend Engineer"]})["id"])
    close_all(feed.factory, NOW)
    low, high = sorted((ids[1], ids[2]))
    with feed.factory() as session, session.begin():
        assert session.scalar(select(func.count()).select_from(JobMatch)) > 0
        session.execute(
            insert(JobDuplicateCandidate).values(
                job_a_id=low,
                job_b_id=high,
                confidence=90,
                evidence={},
                detector_version="t",
                status="distinct",
                decided_at=NOW,
                detected_at=NOW,
            )
        )
        # Job 4 is a duplicate of job 3 and was saved, so both stay.
        session.execute(update(Job).where(Job.id == ids[4]).values(duplicate_of_job_id=ids[3]))
        session.add(SavedJob(user_id=env.user_id("ada@example.com"), job_id=ids[4], saved_at=NOW))
    assert remove(feed.factory, NOW + timedelta(days=31)) == 2
    assert set(job_ids(feed.factory)) == {1, 2, 3, 4}
    with feed.factory() as session:
        left = set(session.scalars(select(JobMatch.job_id)))
        assert left <= {ids[n] for n in (1, 2, 3, 4)}


def test_a_save_in_progress_wins_over_removal(feed: Harness) -> None:
    ids = job_ids(feed.factory)
    env = Env(feed.factory)
    env.user("ada@example.com")
    user = env.user_id("ada@example.com")
    close_all(feed.factory, NOW)
    later = NOW + timedelta(days=31)
    with feed.factory() as saving:
        saving.add(SavedJob(user_id=user, job_id=ids[1], saved_at=NOW))
        saving.flush()  # not committed: holds a lock on the job
        assert remove(feed.factory, later) == 5  # skipped, not waited for
        saving.commit()
    assert remove(feed.factory, later) == 0
    assert set(job_ids(feed.factory)) == {1}


def test_worker_only_counts_until_retention_is_enabled(feed: Harness) -> None:
    close_all(feed.factory, NOW)
    clock = MutableClock(NOW + timedelta(days=31))

    def prune(**overrides: Any) -> dict[str, Any]:
        worker = make_worker(
            feed.factory, clock, worker_schedule_fixture_sources=False, **overrides
        )
        worker.start()
        ran = {r["task_key"]: r for r in worker.run_due().ran}
        from screed_api.models import TaskRun

        assert ran["maintenance:prune"]["status"] == "succeeded"
        with feed.factory() as session:
            run = session.scalars(
                select(TaskRun)
                .where(TaskRun.task_key == "maintenance:prune")
                .order_by(TaskRun.started_at.desc())
            ).first()
            return run.details["job_retention"]

    assert prune() == {"enabled": False, "eligible": 6, "removed": 0}
    assert len(job_ids(feed.factory)) == 6
    clock.advance(days=2)
    result = prune(job_retention_enabled=True)
    assert result == {"enabled": True, "eligible": 6, "removed": 6}
    assert job_ids(feed.factory) == {}


# --- storage forecast ----------------------------------------------------------------------------


def forecast(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "database_bytes": 60_000_000, "catalogue_bytes": 40_000_000, "jobs": 2000,
        "jobs_per_day": 200.0, "open_days": 30.0, "retention_enabled": False,
        "retention_days": 30, "limit_bytes": 1024 * 1024 * 1024,
    }  # fmt: skip
    return capacity.project(**{**values, **overrides})


def test_forecast_arithmetic() -> None:
    result = forecast()
    assert result["bytes_per_job"] == 20_000
    # (1,073,741,824 - 60,000,000) / (200 x 20,000) = 253 days
    assert result["days_until_limit_without_retention"] == 253
    assert result["steady_state_jobs_with_retention"] == 6_000
    assert result["steady_state_bytes_with_retention"] == (
        20_000_000 + 6_000 * 20_000 + 200 * 180 * 300
    )
    assert result["fits_with_retention"] and not capacity.is_low(result)


def test_forecast_warns_only_when_action_is_needed_and_never_guesses() -> None:
    assert forecast(jobs=199)["available"] is False
    assert not capacity.is_low(forecast(jobs=199))
    nearly_full = forecast(database_bytes=1_040_000_000)
    assert capacity.is_low(nearly_full)
    flood = forecast(jobs_per_day=2000.0, retention_enabled=True)
    assert not flood["fits_with_retention"] and capacity.is_low(flood)
    # Jobs without a date leave sooner, so more of them fit.
    mixed = forecast(jobs_per_day=1000, undated_per_day=400)
    assert mixed["steady_state_jobs_with_retention"] == 600 * 30 + 400 * 7
    assert forecast(database_bytes=2 * 1024**3)["days_until_limit_without_retention"] == 0


def test_admin_health_reports_the_forecast(feed: Harness) -> None:
    body = (
        Env(feed.factory)
        .client.get("/v1/admin/health", headers={"Authorization": f"Bearer {ADMIN_TOKEN}"})
        .json()
    )
    assert '"forecast"' in str(body).replace("'", '"')

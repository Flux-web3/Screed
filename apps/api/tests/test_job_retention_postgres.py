"""Retention by original publication date (D-142): what goes, what stays, and that nothing
removed comes back as new. Provider responses are synthetic."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, func, insert, select, update
from sqlalchemy.orm import Session, sessionmaker
from support import FakeClock
from test_accounts_postgres import ADMIN_TOKEN, Env
from test_job_operations_postgres import KEEP, NOW, PERIODS, job_ids, listing, page, remove
from test_live_sources_postgres import Harness, Responses, build, ready

from screed_api.catalogue import freshness, retention
from screed_api.config import Settings
from screed_api.ingestion import persistence
from screed_api.ingestion.connectors import jobicy
from screed_api.ingestion.contracts import JobCandidate
from screed_api.ingestion.persistence import PreparedCandidate, SourceContext, write_batch
from screed_api.ingestion.pipeline import IngestionPipeline
from screed_api.models import (
    Job,
    JobDuplicateCandidate,
    JobSource,
    RemovedListing,
    Source,
    SourceRun,
)
from screed_api.models.owner import ApplyClick
from screed_api.models.personal import JobReport, ViewedJob

pytestmark = pytest.mark.postgres

DAY = timedelta(days=1)
TEXT = "We are hiring an engineer to run payment systems across West Africa. " * 5


@pytest.fixture()
def harness(pg_session_factory: sessionmaker[Session]) -> Harness:
    return Harness(pg_session_factory)


def run(harness: Harness, at: datetime, *jobs: dict[str, Any], enabled: bool = False) -> Any:
    connector = build(jobicy, "jobicy_connectors", harness, Responses(page(*jobs)))
    if harness.source("jobicy") is None:
        ready(harness, connector)
    settings = Settings(_env_file=None, environment="test", job_retention_enabled=enabled)
    pipeline = IngestionPipeline(harness.factory, settings, clock=FakeClock(), now=lambda: at)
    report = pipeline.run(connector)
    assert report.status == "succeeded", report
    return report


def dated(n: int, published: datetime | None, **more: Any) -> dict[str, Any]:
    return listing(
        n, "Nigeria", pubDate=published.isoformat() if published else None, expiryDate=None, **more
    )


def past(harness: Harness, at: datetime) -> set[int]:
    with harness.factory() as session:
        titles = session.scalars(select(Job.title).where(retention.past_retention(at, PERIODS)))
        return {int(title.rsplit(" ", 1)[1]) for title in titles}


def set_date(harness: Harness, n: int, **values: Any) -> None:
    with harness.factory() as session, session.begin():
        session.execute(update(Job).where(Job.title == f"Backend Engineer {n}").values(**values))


# --- two boards without a provider, for identities that Jobicy does not have ---------------------


class Boards:
    def __init__(self, factory: Any) -> None:
        self.factory = factory
        self.ids: dict[str, UUID] = {}

    def write(self, key: str, at: datetime, *jobs: JobCandidate, **context: Any) -> Any:
        with self.factory() as session, session.begin():
            if key not in self.ids:
                self.ids[key] = uuid4()
                session.add(Source(id=self.ids[key], source_key=key, display_name=key, policy={}))
                session.flush()
            run_id = context.pop("run_id", None) or uuid4()
            if session.get(SourceRun, run_id) is None:
                session.add(
                    SourceRun(id=run_id, source_id=self.ids[key], status="succeeded", started_at=at)
                )
                session.flush()
            return write_batch(
                session,
                source=SourceContext(
                    source_id=self.ids[key],
                    urls_identify_jobs=context.pop("job_urls", True),
                    store_raw_payload=False,
                    **context,
                ),
                run_id=run_id,
                observed_at=at,
                prepared=[PreparedCandidate(job) for job in jobs],
            )

    def jobs(self) -> list[Job]:
        with self.factory() as session:
            return list(session.scalars(select(Job).order_by(Job.first_seen_at, Job.id)))


@pytest.fixture()
def boards(pg_session_factory: sessionmaker[Session]) -> Boards:
    return Boards(pg_session_factory)


def advert(n: int, published: datetime | None, **more: Any) -> JobCandidate:
    values = {
        "external_id": str(n), "original_url": f"https://jobs.example/{n}",
        "title": f"Payments Engineer {n}", "company_name": "Kora Example",
        "description": TEXT, "location_text": "Lagos", "country_code": "NG",
        "published_at": published,
    }  # fmt: skip
    return JobCandidate(**{**values, **more})


# --- boundaries and dates ------------------------------------------------------------------------


def test_age_counts_from_publication_and_the_boundary_is_exact(harness: Harness) -> None:
    run(harness, NOW, dated(1, NOW - KEEP), dated(2, NOW - KEEP + timedelta(seconds=1)))
    assert past(harness, NOW) == set()  # exactly thirty days is still kept
    assert past(harness, NOW + timedelta(seconds=1)) == {1}
    assert past(harness, NOW + timedelta(seconds=2)) == {1, 2}


def test_a_newer_date_or_import_never_makes_a_job_younger(harness: Harness) -> None:
    run(harness, NOW, dated(1, NOW))
    for day in (10, 20, 29):
        run(harness, NOW + day * DAY, dated(1, NOW + day * DAY))
    assert past(harness, NOW + 31 * DAY) == {1}


def test_an_earlier_posting_counts(harness: Harness) -> None:
    run(harness, NOW, dated(1, NOW))
    set_date(harness, 1, original_published_at=NOW - 20 * DAY)
    assert past(harness, NOW + 11 * DAY) == {1}


def test_missing_and_invalid_dates_count_from_the_first_sighting(harness: Harness) -> None:
    run(harness, NOW, *[dated(n, NOW) for n in (1, 2, 3, 4)])
    set_date(harness, 1, published_at=None)
    set_date(harness, 2, published_at=NOW + 20 * DAY)
    set_date(harness, 3, published_at=NOW - 4000 * DAY)
    with harness.factory() as session:
        kinds = dict(session.execute(select(Job.title, retention.date_kind())).all())
    assert [kinds[f"Backend Engineer {n}"] for n in (1, 2, 3, 4)] == [
        "undated", "in_future", "too_old", "dated",
    ]  # fmt: skip
    # Without a date: exactly seven days are kept. With an impossible one: thirty.
    assert past(harness, NOW + 7 * DAY) == set()
    assert remove(harness.factory, NOW + 7 * DAY) == 0
    assert past(harness, NOW + 7 * DAY + timedelta(seconds=1)) == {1}
    assert past(harness, NOW + KEEP) == {1}
    assert past(harness, NOW + KEEP + timedelta(seconds=1)) == {1, 2, 3, 4}
    # Seen again every day, it does not get younger. A date it is given later counts.
    run(harness, NOW + 6 * DAY, dated(1, None))
    assert past(harness, NOW + 8 * DAY) == {1}
    run(harness, NOW + 6 * DAY + timedelta(hours=9), dated(1, NOW + 5 * DAY))
    assert past(harness, NOW + 8 * DAY) == set()


# --- user records --------------------------------------------------------------------------------


def test_hidden_viewed_and_old_marks_keep_the_job_and_its_text(harness: Harness) -> None:
    run(harness, NOW, *[dated(n, NOW) for n in range(1, 7)])
    ids = job_ids(harness.factory)
    env = Env(harness.factory)
    env.clock.value = NOW
    headers = env.user("ada@example.com")
    assert env.client.put(f"/v1/me/hidden-jobs/{ids[1]}", headers=headers).status_code < 300
    assert env.client.put(f"/v1/me/viewed-jobs/{ids[2]}", headers=headers).status_code < 300
    from screed_api.models.personal import NotInterestedJob

    with harness.factory() as session, session.begin():
        session.add(
            NotInterestedJob(
                user_id=env.user_id("ada@example.com"), job_id=ids[3], title="t", title_key="t",
                source_ids=[], not_interested_at=NOW,
            )
        )  # fmt: skip
        session.add(
            ApplyClick(
                clicked_at=NOW, visitor_day_key="x", job_id=ids[4], job_title="t",
                source_key="jobicy", source_name="Jobicy",
            )
        )  # fmt: skip
        before = {
            row.id: (row.description, row.status, row.published_at)
            for row in session.scalars(select(Job))
        }
    assert remove(harness.factory, NOW + 400 * DAY) == 3
    assert set(job_ids(harness.factory)) == {1, 2, 3}
    with harness.factory() as session:
        for row in session.scalars(select(Job)):
            assert (row.description, row.status, row.published_at) == before[row.id]
        # The anonymous count outlives the job; it never named a user.
        assert session.scalar(select(func.count()).select_from(ApplyClick)) == 1
    hidden = env.client.get("/v1/me/hidden-jobs", headers=headers).json()["items"]
    assert len(hidden) == 1
    # Their source may go on listing them: they are updated as before, not refused.
    report = run(harness, NOW + 400 * DAY, dated(1, NOW), dated(2, NOW), enabled=True)
    assert (report.inserted, report.unchanged, report.past_retention) == (0, 2, 0)


@pytest.mark.parametrize("published", [NOW, None], ids=["dated", "undated"])
def test_saved_applied_hidden_viewed_and_reported_jobs_stay(
    harness: Harness, published: datetime | None
) -> None:
    run(harness, NOW, *[dated(n, published) for n in range(1, 8)])
    ids = job_ids(harness.factory)
    env = Env(harness.factory)
    env.clock.value = NOW
    headers = env.user("ada@example.com")

    def call(method: str, path: str, **more: Any) -> None:
        answer = env.client.request(method, f"/v1/me/{path}", headers=headers, **more)
        assert answer.status_code < 300, (path, answer.text)

    call("PUT", f"saved-jobs/{ids[1]}")
    call("PUT", f"saved-jobs/{ids[2]}")
    call("DELETE", f"saved-jobs/{ids[2]}")
    call("POST", "applications", json={"job_id": str(ids[3])})
    call("PUT", f"hidden-jobs/{ids[4]}")
    call("PUT", f"viewed-jobs/{ids[5]}")
    with harness.factory() as session, session.begin():
        user = env.user_id("ada@example.com")
        session.add(JobReport(user_id=user, job_id=ids[6], reason="expired", created_at=NOW))
    before = {path: env.client.get(f"/v1/me/{path}", headers=headers).json()["items"]
              for path in ("saved-jobs", "applications", "hidden-jobs")}  # fmt: skip
    later = NOW + (31 * DAY if published else 8 * DAY)
    assert remove(harness.factory, later) == 1  # only the one nobody touched
    assert remove(harness.factory, NOW + 400 * DAY) == 0
    assert set(job_ids(harness.factory)) == {1, 2, 3, 4, 5, 6}
    for path, items in before.items():
        assert env.client.get(f"/v1/me/{path}", headers=headers).json()["items"] == items != []
    with harness.factory() as session:
        assert session.scalar(select(func.count()).select_from(ViewedJob)) == 1
        assert session.scalar(select(func.count()).select_from(JobReport)) == 1


def test_what_the_detector_merged_goes_and_what_a_person_decided_stays(boards: Boards) -> None:
    boards.write("one", NOW, *[advert(n, NOW) for n in (1, 2, 3, 4)])
    ids = [job.id for job in sorted(boards.jobs(), key=lambda job: job.title)]
    with boards.factory() as session, session.begin():
        for pair, by in ((ids[:2], "system:test"), (ids[2:], "admin")):
            low, high = sorted(pair)
            session.execute(
                insert(JobDuplicateCandidate).values(
                    job_a_id=low, job_b_id=high, confidence=99, evidence={}, detector_version="t",
                    status="merged", decided_by=by, decided_at=NOW, detected_at=NOW,
                )
            )  # fmt: skip
        session.execute(
            update(Job)
            .where(Job.id == ids[1])
            .values(status="closed", closed_reason="duplicate", duplicate_of_job_id=ids[0])
        )
    later = NOW + 31 * DAY
    # The copy first, then the job it was merged into.
    assert [remove(boards.factory, later) for _ in range(3)] == [1, 1, 0]
    assert {job.id for job in boards.jobs()} == set(ids[2:])


# --- re-import -----------------------------------------------------------------------------------


@pytest.mark.parametrize("enabled", [True, False])
def test_a_removed_job_its_source_still_lists_does_not_come_back(
    harness: Harness, enabled: bool
) -> None:
    run(harness, NOW, dated(1, NOW), dated(2, None), dated(3, NOW))
    later = NOW + 31 * DAY
    assert remove(harness.factory, later) == 3
    # The same, with a new date, rewritten; and also after retention was switched off again.
    for hours, jobs in (
        (0, (dated(1, NOW), dated(2, None), dated(3, NOW))),
        (9, (dated(1, later), dated(2, later), dated(3, later, jobDescription="<p>New</p>"))),
    ):
        report = run(harness, later + timedelta(hours=hours), *jobs, enabled=enabled)
        assert (report.inserted, report.past_retention, report.rejected) == (0, 3, 0)
    assert job_ids(harness.factory) == {}
    # A job that is really new is stored.
    report = run(harness, later + DAY, dated(1, later), dated(9, later), enabled=enabled)
    assert (report.inserted, report.past_retention) == (1, 1)


def test_an_old_listing_is_not_stored_while_retention_is_on(harness: Harness) -> None:
    jobs = (dated(1, NOW - 31 * DAY), dated(2, NOW), dated(3, None), dated(4, NOW - 4000 * DAY))
    report = run(harness, NOW, *jobs, enabled=True)
    assert (report.inserted, report.past_retention) == (3, 1)
    assert set(job_ids(harness.factory)) == {2, 3, 4}  # an invalid date is no reason to refuse
    report = run(harness, NOW + DAY, *jobs)
    assert (report.inserted, report.past_retention) == (1, 0)


def test_a_removed_advert_is_recognised_by_number_address_and_text(boards: Boards) -> None:
    boards.write("one", NOW, advert(1, NOW))
    later = NOW + 31 * DAY
    assert remove(boards.factory, later) == 1
    other = "https://jobs.example/moved"
    # Its number under a new address, and its address at another board.
    for key, job in (
        ("one", advert(1, later, original_url=other)),
        ("two", advert(1, later, external_id="b-1")),
    ):
        batch = boards.write(key, later, job)
        assert (batch.inserted, batch.past_retention) == (0, 1), key
    # Posted again under a new number and address: stored, with its first date, so it is
    # neither new nor offered. A changed text is another vacancy.
    again = advert(2, later, title="Payments Engineer 1")
    different = advert(3, later, title="Payments Engineer 1", description=TEXT + "Night shifts.")
    batch = boards.write("one", later, again, different)
    assert batch.inserted == 2
    dates = {job.canonical_url[-1]: job.original_published_at for job in boards.jobs()}
    assert dates == {"2": NOW, "3": None}
    assert remove(boards.factory, later) == 1


def test_an_undated_job_does_not_come_back_with_a_date(boards: Boards) -> None:
    boards.write("one", NOW, advert(1, None))
    later = NOW + 8 * DAY
    assert remove(boards.factory, later) == 1
    for date in (None, later, NOW - DAY):  # the same listing, still undated or dated now
        assert boards.write("one", later, advert(1, date)).past_retention == 1
    # Posted again under another number and address. With a date it counts from the day the
    # first one was seen, not as posted today; without one it is not offered at all.
    batch = boards.write(
        "one", later, advert(2, later, title="Payments Engineer 1"),
        advert(3, None, title="Payments Engineer 1"),
    )  # fmt: skip
    assert batch.inserted == 2
    two, three = sorted(boards.jobs(), key=lambda job: job.canonical_url)
    assert (two.published_at, two.original_published_at, two.listed_at) == (later, NOW, NOW)
    assert (three.published_at, three.original_published_at) == (None, None)
    with boards.factory() as session:

        def shown(at: datetime, *more: Any) -> set[UUID]:
            return set(session.scalars(select(Job.id).where(freshness.is_fresh(at), *more)))

        assert shown(later) == {two.id}
        assert shown(later, freshness.posted_within(later, 7)) == set()
        assert shown(NOW + KEEP + timedelta(seconds=1)) == set()
    assert remove(boards.factory, NOW + KEEP + timedelta(seconds=1)) == 2


def test_a_repost_after_an_impossible_date_counts_from_the_first_sighting(boards: Boards) -> None:
    boards.write("one", NOW, advert(1, NOW))
    with boards.factory() as session, session.begin():
        session.execute(update(Job).values(published_at=NOW - 4000 * DAY))
    later = NOW + 31 * DAY
    assert remove(boards.factory, later) == 1
    boards.write("one", later, advert(2, later, title="Payments Engineer 1"))
    (again,) = boards.jobs()
    assert again.original_published_at == NOW


def test_an_address_that_stands_for_many_jobs_blocks_nothing(boards: Boards) -> None:
    careers = {"original_url": "https://kora.example/careers"}
    boards.write("one", NOW, advert(1, NOW, **careers), job_urls=False)
    later = NOW + 31 * DAY
    assert remove(boards.factory, later) == 1
    batch = boards.write("two", later, advert(2, later, **careers), job_urls=False)
    assert batch.inserted == 1
    batch = boards.write("one", later, advert(3, later, **careers), job_urls=False)
    assert batch.inserted == 1


def test_a_removed_listing_is_remembered_while_it_is_listed(boards: Boards) -> None:
    boards.write("one", NOW, advert(1, None), advert(2, None))
    at = NOW + 31 * DAY
    assert remove(boards.factory, at) == 2
    for _ in range(10):  # listed for most of a year
        at += 30 * DAY
        assert boards.write("one", at, advert(1, None)).past_retention == 1
        with boards.factory() as session, session.begin():
            retention.forget(session, now=at)
    with boards.factory() as session:
        assert session.scalar(select(func.count()).select_from(RemovedListing)) == 1
    with boards.factory() as session, session.begin():
        assert retention.forget(session, now=at + retention.REMEMBERED_FOR) == 0
        assert retention.forget(session, now=at + retention.REMEMBERED_FOR + DAY) == 1


def test_a_job_removed_while_its_page_is_imported(
    boards: Boards, monkeypatch: pytest.MonkeyPatch
) -> None:
    boards.write("one", NOW, advert(1, NOW))
    boards.write("one", NOW + 20 * DAY, advert(2, NOW + 20 * DAY))
    later = NOW + 31 * DAY
    look_up = persistence._load_existing

    def then_remove(*args: Any) -> Any:
        found = look_up(*args)
        assert remove(boards.factory, later) == 1
        return found

    monkeypatch.setattr(persistence, "_load_existing", then_remove)
    boards.write("one", later, advert(1, later, title="Lead Engineer"), advert(2, NOW + 20 * DAY))
    monkeypatch.undo()
    assert [job.title for job in boards.jobs()] == ["Payments Engineer 2"]
    assert boards.write("one", later + DAY, advert(1, later)).past_retention == 1


# --- fewer writes --------------------------------------------------------------------------------


def test_an_unchanged_listing_only_notes_the_sighting(boards: Boards) -> None:
    jobs = [advert(n, NOW) for n in range(1, 41)]
    boards.write("one", NOW, *jobs)
    statements: list[tuple[str, Any]] = []
    engine = boards.factory.kw["bind"]

    def note(conn: Any, cursor: Any, sql: str, params: Any, *rest: Any) -> None:
        if sql.lstrip().upper().startswith("UPDATE JOB_SOURCES"):
            statements.append((sql, params))

    event.listen(engine, "before_cursor_execute", note)
    try:
        at = NOW + DAY
        batch = boards.write("one", at, *jobs)
        assert batch.unchanged == 40
        assert len(statements) == 1 and "source_metadata" not in statements[0][0]
        # One with a new link and one with a new text are written in full.
        statements.clear()
        jobs[0] = advert(1, NOW, original_url="https://jobs.example/1?utm_source=new")
        jobs[1] = advert(2, NOW, description=TEXT + "More.")
        batch = boards.write("one", at + DAY, *jobs)
        assert (batch.unchanged, batch.updated) == (39, 1)
        assert sum("source_metadata" in sql for sql, _ in statements) == 1
    finally:
        event.remove(engine, "before_cursor_execute", note)
    with boards.factory() as session:
        seen = set(session.scalars(select(JobSource.last_seen_at)))
        assert seen == {at + DAY} == set(session.scalars(select(Job.last_seen_at)))
        urls = set(session.scalars(select(JobSource.original_url)))
        assert "https://jobs.example/1?utm_source=new" in urls


def test_a_repeat_within_one_run_is_written_and_counted_once(boards: Boards) -> None:
    boards.write("one", NOW, advert(1, NOW))
    run_id = uuid4()
    first = boards.write("one", NOW + DAY, advert(1, NOW), run_id=run_id)
    again = boards.write("one", NOW + 2 * DAY, advert(1, NOW), advert(2, NOW), run_id=run_id)
    assert (first.unchanged, first.duplicates) == (1, 0)
    assert (again.unchanged, again.duplicates, again.inserted) == (0, 1, 1)
    changed = boards.write(
        "one", NOW + 2 * DAY, advert(1, NOW, title="Lead Engineer"), run_id=run_id
    )
    assert changed.updated == 1


# --- the run and the dry run ---------------------------------------------------------------------


def test_batches_are_bounded(harness: Harness) -> None:
    run(harness, NOW, *[dated(n, NOW) for n in range(1, 6)])
    later = NOW + 31 * DAY
    removed = []
    for _ in range(4):
        with harness.factory() as session, session.begin():
            removed.append(retention.remove_batch(session, now=later, keep=PERIODS, limit=2))
    assert removed == [2, 2, 1, 0]


def test_the_dry_run_says_what_the_run_then_does(harness: Harness) -> None:
    assert Settings(_env_file=None, environment="test").job_retention_enabled is False
    run(harness, NOW, *[dated(n, NOW) for n in (1, 2, 3, 4, 5)])
    set_date(harness, 2, published_at=None)
    set_date(harness, 3, published_at=NOW + 20 * DAY)
    set_date(harness, 4, published_at=NOW + timedelta(hours=20))
    env = Env(harness.factory)
    env.clock.value = NOW
    headers = env.user("ada@example.com")
    saved = job_ids(harness.factory)[5]
    assert env.client.put(f"/v1/me/hidden-jobs/{saved}", headers=headers).status_code < 300
    later = env.clock.value = NOW + 30 * DAY + timedelta(hours=8)
    path = "/v1/admin/job-retention"
    assert env.client.get(path).status_code in (401, 403)
    assert env.client.get(path, headers=headers).status_code in (401, 403)
    body = env.client.get(path, headers={"Authorization": f"Bearer {ADMIN_TOKEN}"}).json()
    assert body["enabled"] is False
    (source,) = body["sources"]
    assert source["source_key"] == "jobicy"
    assert {k: v for k, v in body["totals"].items() if v} == {
        "jobs": 5, "undated": 1, "invalid_date": 1, "15_to_30_days": 1, "31_to_60_days": 4,
        "past_retention": 4, "to_remove": 3, "past_retention_but_kept": 1, "undated_to_remove": 1,
    }  # fmt: skip
    assert (body["retention_days"], body["undated_retention_days"]) == (30, 7)
    env.clock.value = NOW + 10 * DAY
    for query, expected in (("", 1), ("?undated_days=14", 0), ("?days=9", 4)):
        admin = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
        assert env.client.get(path + query, headers=admin).json()["totals"]["to_remove"] == expected
    env.clock.value = later
    assert body["referred_to_by"]["hidden_jobs"] == {"jobs": 1, "past_retention": 1}
    assert body["referred_to_by"]["saved_jobs"] == {"jobs": 0, "past_retention": 0}
    assert len(job_ids(harness.factory)) == 5  # it changed nothing
    assert remove(harness.factory, later) == 3
    assert set(job_ids(harness.factory)) == {4, 5}

"""The 30-day rule (D-165): what is offered, what brings a job back, and what survives."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from test_accounts_postgres import ADMIN_TOKEN
from test_hidden_jobs_postgres import by_external, change, clone, hide, is_hidden, search
from test_matching_postgres import create_profile, recalc, recommendations
from test_notifications_postgres import BROAD, NotifyEnv
from test_notifications_postgres import env as notify_env
from test_saved_searches_postgres import backdate, linked_user
from test_search_api_postgres import ingest

from screed_api.catalogue import duplicates as dup
from screed_api.catalogue import evidence, freshness
from screed_api.catalogue.lifecycle import freshness_snapshot
from screed_api.ingestion.connectors.fixture import load_dataset, recent_dataset
from screed_api.matching.service import candidate_query, recalculate
from screed_api.models import (
    Job,
    JobMatch,
    JobRecruitmentEvidence,
    JobSource,
    PreferenceProfile,
    Source,
)
from screed_api.preferences import Criteria

env = pytest.fixture(name="env")(notify_env.__wrapped__)

Headers = dict[str, str]
ADMIN = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
DAY = timedelta(days=1)
LIMIT = 30 * DAY
MOMENT = timedelta(microseconds=1)
NOW = datetime(2026, 12, 26, 12, tzinfo=UTC)
WORDS = "We look for somebody who keeps our systems running, day and night. " * 5


# --- the rule itself -------------------------------------------------------------------------


def dated(published: datetime | None, **values: Any) -> SimpleNamespace:
    fields = {"original_published_at": None, "recruited_at": None, "open_confirmed_at": None}
    return SimpleNamespace(status="open", published_at=published, **{**fields, **values})


@pytest.mark.parametrize(
    ("job", "expected"),
    [
        (dated(NOW), "active"),
        (dated(NOW - LIMIT + MOMENT), "active"),
        (dated(NOW - LIMIT), "active"),  # exactly 30 days is not "more than 30 days"
        (dated(NOW - LIMIT - MOMENT), "aged_out"),
        # The same moment written in other time zones.
        (dated((NOW - LIMIT).astimezone(timezone(timedelta(hours=14)))), "active"),
        (dated((NOW - LIMIT - MOMENT).astimezone(timezone(timedelta(hours=-12)))), "aged_out"),
        # Only a day is known: its start counts, so noon thirty days later is too late.
        (dated(datetime(2026, 11, 26, tzinfo=UTC)), "aged_out"),
        (dated(datetime(2026, 11, 27, tzinfo=UTC)), "active"),
        (dated(None), "undated"),
        # An earlier advert of the same vacancy counts, a later one does not.
        (dated(NOW, original_published_at=NOW - 31 * DAY), "aged_out"),
        (dated(NOW - 31 * DAY, original_published_at=NOW), "aged_out"),
        (dated(None, original_published_at=NOW), "undated"),
        (dated(NOW - 90 * DAY, recruited_at=NOW - LIMIT), "active"),
        (dated(NOW - 90 * DAY, recruited_at=NOW - LIMIT - MOMENT), "aged_out"),
        (dated(NOW - 90 * DAY, open_confirmed_at=NOW - LIMIT), "active"),
        (dated(NOW - 90 * DAY, open_confirmed_at=NOW - LIMIT - MOMENT), "aged_out"),
        (dated(None, open_confirmed_at=NOW), "active"),
    ],
)
def test_the_boundary(job: SimpleNamespace, expected: str) -> None:
    assert freshness.availability(job, NOW) == expected
    job.status = "possibly_stale"
    assert freshness.availability(job, NOW) == expected
    job.status = "closed"
    assert freshness.availability(job, NOW) == "closed"


DATES = (None, NOW, NOW - LIMIT, NOW - LIMIT - MOMENT)


@pytest.mark.postgres
def test_the_three_forms_of_the_rule_agree(env: NotifyEnv) -> None:
    """In Python, in a query, and written in SQL, for every combination of the four dates."""
    fields = ("published_at", "original_published_at", "recruited_at", "open_confirmed_at")
    template = by_external(env, "A-1003")
    with env.factory() as session:
        row = session.get(Job, UUID(template))
        columns = {c.key: getattr(row, c.key) for c in Job.__table__.columns if c.computed is None}
        rows = []
        for n in range(len(DATES) ** 4):
            dates = [DATES[n // len(DATES) ** i % len(DATES)] for i in range(4)]
            rows.append(
                columns
                | {"id": uuid4(), "canonical_url": f"https://rule.example/{n}"}
                | dict(zip(fields, dates, strict=True))
            )
        session.execute(delete(JobMatch))
        session.execute(Job.__table__.insert(), rows)
        jobs = session.scalars(
            select(Job).where(Job.canonical_url.like("https://rule.example/%"))
        ).all()
        assert len(jobs) == 256
        expected = {j.id for j in jobs if freshness.availability(j, NOW) == "active"}
        assert 0 < len(expected) < 256
        mine = Job.canonical_url.like("https://rule.example/%")
        assert set(session.scalars(select(Job.id).where(mine, freshness.is_fresh(NOW)))) == expected
        written = text(
            f"SELECT j.id FROM jobs j WHERE j.canonical_url LIKE 'https://rule.example/%'"
            f" AND {freshness.is_fresh_sql('j')}"
        ).bindparams(oldest_offered=freshness.oldest(NOW))
        assert set(session.scalars(written)) == expected
        session.rollback()


# --- posted within ----------------------------------------------------------------------------


@pytest.mark.postgres
def test_date_posted_filter_uses_the_publication_date(env: NotifyEnv) -> None:
    now = env.clock()
    jobs = search(env)
    ages = {jobs[0]: 0, jobs[1]: 6.9, jobs[2]: 7.1, jobs[3]: 13.9, jobs[4]: 14.1, jobs[5]: 29.9}
    ages |= {jobs[6]: 30.1, jobs[7]: 300}
    for job_id, age in ages.items():
        # Every other date says "just now", as after a refresh of the source.
        change(env, job_id, published_at=now - age * DAY, listed_at=now, updated_at=now,
               last_seen_at=now, first_seen_at=now, last_verified_at=now)  # fmt: skip
    for job_id in jobs[8:]:
        change(env, job_id, published_at=None, first_seen_at=now, listed_at=now)

    def within(days: int | None) -> set[str]:
        return set(search(env, **({} if days is None else {"posted_within_days": days})))

    for days in (7, 14, 30):
        assert within(days) == {i for i, age in ages.items() if age <= days}, days
    assert within(None) == within(30)
    for bad in (0, 31, "x"):
        assert env.client.get("/v1/jobs", params={"posted_within_days": bad}).status_code == 422

    ada = env.user("ada@example.com")
    profile = create_profile(env, ada, BROAD)
    recalc(env, ada, profile["id"])
    every = {m["job"]["id"] for m in recommendations(env, ada, limit=50)["items"]}
    assert every and every <= within(None)
    for days in (7, 14, 30):
        found = recommendations(env, ada, limit=50, posted_within_days=days)["items"]
        assert {m["job"]["id"] for m in found} == every & within(days)


@pytest.mark.postgres
def test_matches_and_saved_jobs_sort_by_date_posted(env: NotifyEnv) -> None:
    now = env.clock()
    jobs = search(env)
    for n, job_id in enumerate(jobs):  # an order unlike any other: 0, 7, 2, 9, 4, …
        change(env, job_id, published_at=now - (n * 7 % 12) * DAY)
        change(env, job_id, listed_at=now - (n * 7 % 12) * DAY)
    newest_first = search(env)
    assert newest_first != jobs
    ada = env.user("ada@example.com")
    recalc(env, ada, create_profile(env, ada, BROAD)["id"])
    for job_id in jobs:
        env.clock.advance(seconds=1)
        env.client.put(f"/v1/me/saved-jobs/{job_id}", headers=ada)

    def pages(url: str, **params: Any) -> list[str]:
        found: list[str] = []
        while True:
            answer = env.client.get(url, headers=ada, params={"limit": 2, **params})
            assert answer.status_code == 200, answer.text
            found += [item["job"]["id"] for item in answer.json()["items"]]
            if not answer.json()["next_cursor"]:
                return found
            params["cursor"] = answer.json()["next_cursor"]

    saved, matches = "/v1/me/saved-jobs", "/v1/me/recommendations"
    assert pages(saved) == jobs[::-1]
    assert pages(saved, sort="posted") == newest_first
    assert pages(saved, sort="posted", posted_within_days=7) == search(env, posted_within_days=7)
    mine = pages(matches, sort="posted")
    assert len(mine) > 2 and mine == [i for i in newest_first if i in mine]
    assert set(mine) == set(pages(matches))
    # A place in one order is no place in another.
    cursor = env.client.get(saved, headers=ada, params={"limit": 1}).json()["next_cursor"]
    wrong = {"sort": "posted", "cursor": cursor}
    assert env.client.get(saved, headers=ada, params=wrong).status_code == 422
    # Saved jobs past the limit stay in the list.
    change(env, jobs[0], published_at=now - 90 * DAY)
    assert jobs[0] in pages(saved)
    # The filters look at every saved job, whichever page it is on.
    assert pages(saved, offered=False) == [jobs[0]]
    assert pages(saved, offered=True) == [i for i in pages(saved) if i != jobs[0]]
    change(env, jobs[1], title="Head of 100% Goats", location_text="Jos", skills=["Milking"])
    for words in ("100% goat", " GOATS ", "jos", "milk"):
        assert pages(saved, q=words) == [jobs[1]], words
    assert pages(saved, q="1000 goats") == pages(saved, q="100_") == []
    assert pages(saved, q="goats", offered=False) == []


@pytest.mark.postgres
def test_undated_adverts_come_after_every_dated_one_by_date_posted(env: NotifyEnv) -> None:
    """Kept by evidence and found a moment ago, and still below an advert of 29 days."""
    now = env.clock()
    jobs = search(env)
    undated = jobs[1::3]
    for n, job_id in enumerate(jobs):
        date = None if job_id in undated else now - (n * 7 % 29) * DAY
        found = now - n * timedelta(minutes=1)
        change(env, job_id, published_at=date, listed_at=date or found, first_seen_at=found)
    for job_id in undated:
        assert new_round(env, job_id).status_code == 201
    ada = env.user("ada@example.com")
    recalc(env, ada, create_profile(env, ada, BROAD)["id"])
    for job_id in jobs:
        env.client.put(f"/v1/me/saved-jobs/{job_id}", headers=ada)
    dated = [i for i in jobs if i not in undated]
    dated.sort(key=lambda i: jobs.index(i) * 7 % 29)
    expected = dated + undated  # the undated: last found first

    def pages(url: str, limit: int, **params: Any) -> list[str]:
        found: list[str] = []
        while True:
            answer = env.client.get(url, headers=ada, params={"limit": limit, **params})
            assert answer.status_code == 200, answer.text
            found += [item.get("job", item)["id"] for item in answer.json()["items"]]
            if not answer.json()["next_cursor"]:
                return found
            params["cursor"] = answer.json()["next_cursor"]

    # Pages that end before, at and after the last dated job.
    for limit in (1, 2, 3, len(dated) - 1, len(dated), len(dated) + 1, 50):
        assert pages("/v1/jobs", limit) == expected, limit
        assert pages("/v1/me/saved-jobs", limit, sort="posted") == expected, limit
        mine = pages("/v1/me/recommendations", limit, sort="posted")
        assert mine == [i for i in expected if i in mine], limit
        assert set(mine) & set(undated) and set(mine) & set(dated)
        assert set(mine) == set(pages("/v1/me/recommendations", limit))
    assert set(pages("/v1/jobs", 50, posted_within_days=30)) == set(dated)
    # The statement by itself has the same order as the two reads, on every page.
    from screed_api.api.search import SearchParams, build_search, next_cursor, search_rows

    with env.factory() as session:
        cursor, seen = None, 0
        while True:
            params = SearchParams(include_synthetic=True, limit=2, cursor=cursor)
            statement, sort, offset = build_search(params, now)
            rows = session.execute(statement).all()
            assert [r.id for r in rows] == [r.id for r in search_rows(session, params, now)[0]]
            seen += len(rows[:2])
            if not (cursor := next_cursor(rows, params, sort, offset)):
                break
    assert seen == len(jobs)
    # A search by words finds the undated ones too.
    words = pages("/v1/jobs", 50, q="engineer", sort="relevance")
    assert set(words) & set(undated)


@pytest.mark.postgres
def test_browsing_by_date_posted_can_read_each_group_in_order_from_an_index(env: NotifyEnv) -> None:
    from sqlalchemy import text

    from screed_api.api.search import SearchParams, build_search

    with env.factory() as session, session.begin():
        session.execute(text("SET LOCAL enable_seqscan = off"))
        session.execute(text("SET LOCAL enable_bitmapscan = off"))
        # For a handful of rows sorting can be cheaper. What counts is that it is not needed.
        session.execute(text("SET LOCAL enable_sort = off"))
        for dated in (True, False):
            statement, _, _ = build_search(SearchParams(), env.clock(), dated=dated)
            sql = statement.compile(
                dialect=session.get_bind().dialect, compile_kwargs={"literal_binds": True}
            )
            plan = "\n".join(session.scalars(text("EXPLAIN " + str(sql).replace(":", "\\:"))))
            assert "ix_jobs_status_listed_at" in plan and "Sort" not in plan, plan


# --- every active surface ---------------------------------------------------------------------


@pytest.fixture
def aged(env: NotifyEnv) -> tuple[Headers, str]:
    """Ada, linked with alerts on, matched with one job that is about to pass the limit."""
    ada = env.subscriber()
    best = recommendations(env, ada)["items"][0]["job"]["id"]
    change(env, best, title="Zebra Engineer", published_at=env.clock() - LIMIT)
    profile = env.client.get("/v1/me/preferences", headers=ada).json()[0]["id"]
    recalc(env, ada, profile)
    return ada, best


@pytest.mark.postgres
@pytest.mark.parametrize("why", ["aged_out", "undated"])
def test_the_job_leaves_every_active_surface_by_itself(
    env: NotifyEnv, aged: tuple[Headers, str], why: str
) -> None:
    ada, job_id = aged
    company = env.client.get(f"/v1/jobs/{job_id}").json()["company"]["id"]
    env.client.post(
        "/v1/me/saved-searches", headers=ada, json={"name": "Z", "query": {"q": "zebra"}}
    )
    backdate(env)

    def surfaces() -> dict[str, Any]:
        env.telegram.sent.clear()
        env.message("/jobs zebra")
        env.message("/recommendations")
        env.message("/today")
        return {
            "search": job_id in search(env),
            "signed_in": job_id in search(env, ada),
            "keyword": job_id in search(env, q="zebra"),
            "stale_too": job_id in search(env, include_stale=True),
            "company_filter": job_id in search(env, company_id=company),
            "matches": job_id
            in [m["job"]["id"] for m in recommendations(env, ada, limit=50)["items"]],
            "bot": any("Zebra Engineer" in t for t in env.telegram.texts()),
        }

    def open_jobs() -> int:
        return env.client.get(f"/v1/companies/{company}").json()["open_jobs"]

    assert all(surfaces().values())
    before = open_jobs()
    # Nothing runs, nothing is written: time passes.
    if why == "aged_out":
        env.clock.advance(seconds=1)
    else:
        change(env, job_id, published_at=None)
    assert surfaces() == dict.fromkeys(surfaces(), False)
    assert open_jobs() == before - 1
    env.generate()
    assert job_id not in {str(n.job_id) for n in env.notifications()}

    detail = env.client.get(f"/v1/jobs/{job_id}")
    assert (detail.status_code, detail.json()["availability"]) == (200, why)
    match = env.client.get(f"/v1/me/matches/{job_id}", headers=ada)
    if match.status_code == 200:
        assert match.json()["stored"]["is_current"] is False
    with env.factory() as session:
        assert session.get(Job, UUID(job_id)).status == "open"  # as its source says
        assert freshness_snapshot(session, env.clock())["open_but_not_offered"] == 1
    # The next calculation drops the match and does not bring it back.
    profile = env.client.get("/v1/me/preferences", headers=ada).json()[0]["id"]
    env.clock.advance(minutes=1)
    recalc(env, ada, profile)
    with env.factory() as session:
        assert not session.scalar(select(JobMatch.id).where(JobMatch.job_id == UUID(job_id)))


@pytest.mark.postgres
def test_an_alert_queued_in_time_is_not_sent_afterwards(
    env: NotifyEnv, aged: tuple[Headers, str]
) -> None:
    _, job_id = aged
    env.generate()
    assert job_id in {str(n.job_id) for n in env.notifications(status="pending")}
    env.clock.advance(seconds=1)
    env.deliver()
    (mine,) = [n for n in env.notifications() if str(n.job_id) == job_id]
    assert (mine.status, mine.status_reason) == ("cancelled", "job_aged_out")
    assert not any("Zebra" in t for t in env.telegram.texts())


@pytest.mark.postgres
def test_the_card_in_the_bot_offers_no_application(
    env: NotifyEnv, aged: tuple[Headers, str]
) -> None:
    ada, job_id = aged

    def card() -> dict[str, Any]:
        env.telegram.sent.clear()
        env.telegram.edits.clear()
        env.callback(f"job:{job_id}")
        return [*env.telegram.sent, *env.telegram.edits][-1]

    def buttons(message: dict[str, Any]) -> str:
        return str(message["reply_markup"])

    assert "'Apply'" in buttons(card()) and "No longer active" not in card()["text"]
    env.client.put(f"/v1/me/saved-jobs/{job_id}", headers=ada)
    env.clock.advance(seconds=1)
    late = card()
    assert "No longer active" in late["text"] and "'Apply'" not in buttons(late)
    env.message("/saved")
    (line,) = [x for x in env.telegram.texts()[-1].split("\n") if "Zebra" in x]
    assert "No longer active" in line


# --- what belongs to the user -----------------------------------------------------------------


@pytest.mark.postgres
def test_saved_jobs_applications_and_their_history_survive(
    env: NotifyEnv, aged: tuple[Headers, str]
) -> None:
    ada, job_id = aged
    env.client.put(f"/v1/me/saved-jobs/{job_id}", headers=ada)
    env.client.put(f"/v1/me/viewed-jobs/{job_id}", headers=ada)
    made = env.client.post(
        "/v1/me/applications", headers=ada, json={"job_id": job_id, "notes": "Call Tunde"}
    )
    assert made.status_code == 201, made.text
    mine = made.json()["id"]
    follow = env.client.patch(
        f"/v1/me/applications/{mine}", headers=ada, json={"follow_up_on": "2026-12-20"}
    )
    urls = (
        "/v1/me/saved-jobs",
        "/v1/me/viewed-jobs",
        "/v1/me/applications",
        f"/v1/me/applications/{mine}",
        f"/v1/me/applications/{mine}/events",
        "/v1/me/export",
    )
    before = {u: env.client.get(u, headers=ada) for u in urls}
    env.clock.advance(seconds=1)
    after = {u: env.client.get(u, headers=ada) for u in urls}
    assert {u: r.status_code for u, r in after.items()} == {
        u: r.status_code for u, r in before.items()
    }
    (saved,) = after["/v1/me/saved-jobs"].json()["items"]
    assert (saved["job"]["id"], saved["job"]["availability"]) == (job_id, "aged_out")
    listed = after[f"/v1/me/applications/{mine}"].json()
    assert "Call Tunde" in str(listed) and listed["job_state"]["state"] == "aged_out"
    assert before[f"/v1/me/applications/{mine}"].json()["job_state"]["state"] == "active"
    if follow.status_code == 200:
        assert listed["follow_up_on"] == "2026-12-20"
    # The application can still be worked on.
    moved = env.client.patch(
        f"/v1/me/applications/{mine}", headers=ada, json={"notes": "Second call"}
    )
    assert moved.status_code == 200, moved.text


@pytest.mark.postgres
def test_viewed_and_hidden_do_not_depend_on_the_age(
    env: NotifyEnv, aged: tuple[Headers, str]
) -> None:
    ada, job_id = aged
    env.client.put(f"/v1/me/viewed-jobs/{job_id}", headers=ada)
    hide(env, ada, job_id)
    env.clock.advance(seconds=1)
    assert is_hidden(env, ada, job_id)
    viewed = env.client.get("/v1/me/viewed-jobs", headers=ada).json()["items"]
    assert [v["job_id"] for v in viewed] == [job_id]
    env.client.delete(f"/v1/me/hidden-jobs/{job_id}", headers=ada)
    assert not is_hidden(env, ada, job_id)
    assert job_id not in search(env, ada)  # showing it again does not make it younger


# --- imports ----------------------------------------------------------------------------------


@pytest.mark.postgres
def test_a_refresh_cannot_reset_the_publication_date(env: NotifyEnv) -> None:
    job_id = by_external(env, "A-1003")
    with env.factory() as session:
        first = session.get(Job, UUID(job_id)).published_at
    for days in (5, 10, 20):
        env.clock.advance(days=days)
        records = [
            {**r, "published_at": (env.clock() - timedelta(hours=1)).isoformat(),
             "description": f"Edited {days} days later. {WORDS}"}
            if r["id"] == "A-1003" else r
            for r in load_dataset("fixture_board_a")
        ]  # fmt: skip
        ingest(env.factory, "fixture_board_a", records, at=env.clock())
    with env.factory() as session:
        job = session.get(Job, UUID(job_id))
        assert job.published_at == job.listed_at == first
        assert job.last_seen_at == env.clock() and "20 days later" in job.description
        # What the source says now is kept with the listing.
        stated = session.scalar(
            select(JobSource.source_published_at).where(JobSource.job_id == job.id)
        )
        assert stated is not None
    assert job_id not in search(env)
    # An earlier date is believed.
    records = [
        {**r, "published_at": (first - 3 * DAY).isoformat()} if r["id"] == "A-1003" else r
        for r in load_dataset("fixture_board_a")
    ]
    ingest(env.factory, "fixture_board_a", records, at=env.clock())
    with env.factory() as session:
        assert session.get(Job, UUID(job_id)).published_at == first - 3 * DAY


@pytest.mark.postgres
@pytest.mark.parametrize("stated", [None, "in an hour"])
def test_missing_and_slightly_future_dates(env: NotifyEnv, stated: str | None) -> None:
    now = env.clock()
    date = None if stated is None else (now + timedelta(hours=1)).isoformat()
    record = {
        **load_dataset("fixture_board_a")[2], "id": "N-1", "title": "Night Baker",
        "url": "https://new.example/1", "published_at": date,
    }  # fmt: skip
    ingest(env.factory, "fixture_new", [record], at=now)
    with env.factory() as session, session.begin():
        session.execute(update(Job).values(is_synthetic=False))
        job = session.scalar(select(Job).where(Job.title == "Night Baker"))
        assert job.published_at == (None if stated is None else now)
        job_id = str(job.id)
    assert (job_id in search(env)) == (stated is not None)


def test_himalayas_and_mycareersfuture_dates() -> None:
    """One states when the advert was last changed, the other gives both dates."""
    from feed_board_answers import singapore

    from screed_api.ingestion.contracts import JobCandidate
    from screed_api.ingestion.persistence import publication_date

    assert "originalPostingDate" in str(singapore("Text"))
    candidate = JobCandidate.model_construct(published_at=NOW - DAY, published_at_unverified=True)
    assert publication_date(candidate, NOW) is None
    candidate = JobCandidate.model_construct(published_at=NOW - DAY, published_at_unverified=False)
    assert publication_date(candidate, NOW) == NOW - DAY


def himalayas_job(env: NotifyEnv, **values: Any) -> str:
    """A job as the release before this rule stored it: the update date as its publication."""
    job_id = clone(env, by_external(env, "A-1003"), title=f"Shepherd {uuid4()}", **values)
    listed_by(env, job_id, "himalayas", env.clock() - DAY)
    return job_id


def listed_by(env: NotifyEnv, job_id: str, key: str, stated: datetime | None) -> None:
    with env.factory() as session, session.begin():
        source = session.scalar(select(Source).where(Source.source_key == key))
        if source is None:
            source = Source(source_key=key, display_name=key, policy={})
            session.add(source)
            session.flush()
        url = f"https://{key}.example/{job_id}"
        session.add(
            JobSource(
                job_id=UUID(job_id), source_id=source.id, external_job_id=job_id,
                original_url=url, canonical_url=url, source_published_at=stated,
                first_seen_at=env.clock(), last_seen_at=env.clock(),
            )
        )  # fmt: skip


@pytest.mark.postgres
def test_an_update_date_stored_before_the_rule_does_not_keep_a_job(env: NotifyEnv) -> None:
    now = env.clock()
    alone = himalayas_job(env, published_at=now - DAY)
    undated_too = himalayas_job(env, published_at=now - DAY)
    listed_by(env, undated_too, "board-without-dates", None)
    dated = himalayas_job(env, published_at=now - DAY)
    listed_by(env, dated, "board-with-dates", now - 12 * DAY)
    first_seen_elsewhere = himalayas_job(env, published_at=now - 40 * DAY)
    listed_by(env, first_seen_elsewhere, "board-with-dates", now - DAY)
    confirmed = himalayas_job(env, published_at=now - DAY, open_confirmed_at=now - DAY)
    closed = himalayas_job(env, published_at=now - DAY, status="closed", closed_at=now)
    others = {
        job_id: date
        for job_id, date in read_dates(env).items()
        if job_id not in {alone, undated_too, dated, confirmed}
    }

    with env.factory() as session, session.begin():
        assert freshness.discard_unverified_dates(session, now) == 4
        assert freshness.discard_unverified_dates(session, now) == 0
        for job_id in (alone, undated_too):
            job = session.get(Job, UUID(job_id))
            assert job.published_at is None
            assert job.listed_at == job.first_seen_at
        assert session.get(Job, UUID(dated)).published_at == now - 12 * DAY
        # What the source stated is not lost.
        assert (
            session.scalar(
                select(JobSource.source_published_at)
                .join(Source, Source.id == JobSource.source_id)
                .where(JobSource.job_id == UUID(alone), Source.source_key == "himalayas")
            )
            == now - DAY
        )
    after = read_dates(env)
    assert {job_id: after[job_id] for job_id in others} == others
    assert {closed, first_seen_elsewhere} <= set(others)
    found = set(search(env))
    assert {dated, confirmed} <= found
    assert not found & {alone, undated_too, first_seen_elsewhere, closed}
    assert env.client.get(f"/v1/jobs/{alone}").json()["availability"] == "undated"


def read_dates(env: NotifyEnv) -> dict[str, Any]:
    with env.factory() as session:
        rows = session.execute(select(Job.id, Job.published_at, Job.listed_at)).all()
    return {str(row.id): (row.published_at, row.listed_at) for row in rows}


@pytest.mark.postgres
def test_an_import_with_update_dates_gives_no_publication_date(env: NotifyEnv) -> None:
    """New, unchanged, edited and taken-over jobs of such a source, and one listed elsewhere."""
    from screed_api.config import Settings
    from screed_api.ingestion.connectors.fixture import FixtureConnector, fixture_descriptor
    from screed_api.ingestion.pipeline import IngestionPipeline

    class UpdateDates(FixtureConnector):
        def normalize(self, listing: Any) -> Any:
            return super().normalize(listing).model_copy(update={"published_at_unverified": True})

    def run(records: list[dict[str, Any]]) -> None:
        IngestionPipeline(
            env.factory, Settings(_env_file=None, environment="test"), now=env.clock
        ).run(UpdateDates(fixture_descriptor("himalayas", "Update dates"), records), trigger="test")

    def stored() -> datetime | None:
        with env.factory() as session:
            return session.scalar(select(Job.published_at).where(Job.title == "Lamp Lighter"))

    record = {
        **load_dataset("fixture_board_a")[2], "id": "H-1", "title": "Lamp Lighter",
        "url": "https://h.example/1", "published_at": (env.clock() - DAY).isoformat(),
    }  # fmt: skip
    run([record])
    assert stored() is None
    with env.factory() as session, session.begin():  # As an earlier release left it.
        session.execute(
            update(Job).where(Job.title == "Lamp Lighter").values(published_at=env.clock() - DAY)
        )
    env.clock.advance(hours=1)
    run([record])  # Nothing about the advert changed.
    assert stored() is None
    with env.factory() as session:
        job_id = str(session.scalar(select(Job.id).where(Job.title == "Lamp Lighter")))
    known = env.clock() - 12 * DAY
    listed_by(env, job_id, "board-with-dates", known)
    for hours in (1, 2):
        env.clock.advance(hours=hours)
        run([{**record, "description": f"Edited after {hours}. {WORDS}",
              "published_at": env.clock().isoformat()}])  # fmt: skip
        assert stored() == known  # Another board's date stands, and does not flicker.


def test_the_connectors_and_the_rule_name_the_same_sources() -> None:
    from pathlib import Path

    from screed_api.ingestion import connectors

    text_ = "".join(p.read_text() for p in Path(connectors.__file__).parent.glob("*.py"))
    assert text_.count("published_at_unverified=True") == len(freshness.UNVERIFIED_DATE_SOURCES)


@pytest.mark.postgres
def test_an_advert_posted_again_unchanged_keeps_its_age(env: NotifyEnv) -> None:
    now = env.clock()
    old = by_external(env, "A-1003")
    change(env, old, description=WORDS, published_at=now - 40 * DAY, status="closed",
           closed_at=now)  # fmt: skip
    new = {"source_of": old, "published_at": now - DAY, "status": "open", "closed_at": None}
    same = clone(env, old, **new, description=WORDS.replace(". ", ".\n\n"))
    edited = clone(env, old, **new, description=WORDS + " Now also at weekends.")
    elsewhere = clone(env, old, **new, city="Mombasa")
    short = clone(env, old, **new, description="Baker wanted.")
    with env.factory() as session, session.begin():
        assert freshness.inherit_original_dates(session, now) == 1
        assert freshness.inherit_original_dates(session, now) == 0
        job = session.get(Job, UUID(same))
        assert (job.published_at, job.original_published_at) == (now - DAY, now - 40 * DAY)
        assert job.listed_at == now - 40 * DAY
    found = set(search(env))
    assert same not in found and {edited, elsewhere, short} <= found
    detail = env.client.get(f"/v1/jobs/{same}").json()
    assert datetime.fromisoformat(detail["published_at"]) == now - 40 * DAY


@pytest.mark.postgres
def test_an_import_dates_what_was_posted_again(env: NotifyEnv) -> None:
    record = {**load_dataset("fixture_board_a")[2], "description": WORDS}
    base = {"title": "Lighthouse Keeper"}
    ingest(env.factory, "fixture_new", [{**record, **base, "id": "N-1", "url": "https://n.example/1"}],
           at=env.clock())  # fmt: skip
    env.clock.advance(days=20)
    again = {**record, **base, "id": "N-2", "url": "https://n.example/2",
             "published_at": env.clock().isoformat()}  # fmt: skip
    ingest(env.factory, "fixture_new", [again], at=env.clock())
    with env.factory() as session:
        dates = session.execute(
            select(Job.published_at, Job.original_published_at)
            .where(Job.title == "Lighthouse Keeper")
            .order_by(Job.published_at)
        ).all()
    assert len(dates) == 2
    assert dates[0].original_published_at is None
    assert dates[1].original_published_at == dates[0].published_at


@pytest.mark.postgres
def test_merging_copies_keeps_the_earliest_date_and_the_evidence(env: NotifyEnv) -> None:
    now = env.clock()
    a, b = by_external(env, "A-1002"), by_external(env, "B-80")
    words = " ".join(f"word{i}" for i in range(80))
    change(env, a, description=words, published_at=now - 2 * DAY)
    change(env, b, description=words, published_at=now - 4 * DAY)
    for job_id in (a, b):
        assert record(env, job_id).status_code == 201
    assert dup.sweep(env.factory, now=now, changed_since=None)["merged"] == 1
    with env.factory() as session:
        (job,) = session.scalars(
            select(Job).where(Job.id.in_([UUID(a), UUID(b)]), Job.status != "closed")
        )
        assert job.published_at == job.listed_at == now - 4 * DAY
        assert job.open_confirmed_at == now - timedelta(hours=1)
        kept = session.scalars(select(JobRecruitmentEvidence.job_id)).all()
        assert kept == [job.id, job.id]


# --- evidence ----------------------------------------------------------------------------------


def record(env: NotifyEnv, job_id: str, **values: Any) -> Any:
    body: dict[str, Any] = {
        "kind": "applications_open",
        "basis": "employer_careers_page",
        "source": "Sample Health careers page",
        "reference": "https://sample-health.example/careers",
        "statement": "The page lists the vacancy and takes applications.",
        "verified_at": (env.clock() - timedelta(hours=1)).isoformat(),
        "operator": "ada",
        **values,
    }
    body = {k: v.isoformat() if isinstance(v, datetime) else v for k, v in body.items()}
    return env.client.post(
        f"/v1/admin/jobs/{job_id}/recruitment-evidence",
        headers=ADMIN,
        json={k: v for k, v in body.items() if v is not None},
    )


def new_round(env: NotifyEnv, job_id: str, **values: Any) -> Any:
    fields = {"kind": "new_round", "basis": "employer_announcement", "round_label": "2027 intake",
              "round_started_at": env.clock() - 2 * DAY}  # fmt: skip
    return record(env, job_id, **{**fields, **values})


@pytest.fixture
def old(env: NotifyEnv) -> str:
    job_id = by_external(env, "A-1003")
    change(env, job_id, published_at=env.clock() - 60 * DAY, listed_at=env.clock() - 60 * DAY)
    assert job_id not in search(env)
    return job_id


@pytest.mark.postgres
def test_a_confirmed_opening_brings_the_job_back_but_not_as_new(env: NotifyEnv, old: str) -> None:
    published = env.clock() - 60 * DAY
    answer = record(env, old)
    assert answer.status_code == 201, answer.text
    entry = answer.json()
    assert entry["recorded_by"] == "admin:ada" and entry["reference"].startswith("https://")
    assert datetime.fromisoformat(entry["original_published_at"]) == published
    assert old in search(env)
    assert search(env)[-1] == old  # ordered by its real date
    assert old not in search(env, posted_within_days=30)
    detail = env.client.get(f"/v1/jobs/{old}").json()
    assert datetime.fromisoformat(detail["published_at"]) == published
    assert (detail["availability"], detail["recruiting_since"]) == ("active", None)
    assert detail["open_confirmed_at"]
    with env.factory() as session:
        assert session.get(Job, UUID(old)).reopened_at is None
    # It holds for 30 days from the check, not for ever.
    env.clock.advance(days=30, hours=-1)
    assert old in search(env)
    env.clock.advance(seconds=1)
    assert old not in search(env)


@pytest.mark.postgres
def test_a_new_round_is_offered_again_but_is_not_newly_published(env: NotifyEnv, old: str) -> None:
    """Published 60 days ago, recruiting again since 2 days: two facts, kept apart (D-174)."""
    published, started = env.clock() - 60 * DAY, env.clock() - 2 * DAY
    recent = by_external(env, "A-1002")
    change(env, recent, published_at=env.clock() - 5 * DAY, listed_at=env.clock() - 5 * DAY)
    with env.factory() as session:
        before = session.get(Job, UUID(old))
        found, stored = before.first_seen_at, before.original_published_at
    answer = new_round(env, old)
    assert answer.status_code == 201, answer.text
    assert answer.json()["round_label"] == "2027 intake"
    # Offered, and in no "Date posted" range.
    assert old in search(env)
    for days in freshness.POSTED_WITHIN_DAYS:
        assert old not in search(env, posted_within_days=days), days
    listed = search(env)
    assert listed.index(recent) < listed.index(old) and listed[-1] == old
    detail = env.client.get(f"/v1/jobs/{old}").json()
    assert detail["availability"] == "active"
    assert datetime.fromisoformat(detail["published_at"]) == published
    assert datetime.fromisoformat(detail["recruiting_since"]) == started

    def dates() -> tuple[Any, ...]:
        with env.factory() as session:
            job = session.get(Job, UUID(old))
            return (job.published_at, job.original_published_at, job.listed_at,
                    job.recruited_at, job.first_seen_at)  # fmt: skip

    assert dates() == (published, stored, published, started, found)
    with env.factory() as session:
        assert session.get(Job, UUID(old)).reopened_at == env.clock()
    # An import and the upkeep later change none of it.
    ingest(env.factory, "fixture_board_a", at=env.clock())
    with env.factory() as session, session.begin():
        freshness.discard_unverified_dates(session, env.clock())
        freshness.inherit_original_dates(session, env.clock())
    assert dates() == (published, stored, published, started, found)
    env.clock.advance(days=28, seconds=1)
    assert old not in search(env)


@pytest.mark.postgres
def test_matches_and_saved_jobs_treat_a_new_round_as_an_old_advert(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    profile = create_profile(env, ada, BROAD)["id"]
    recalc(env, ada, profile)
    old, recent = (i["job"]["id"] for i in recommendations(env, ada)["items"][:2])
    date = env.clock() - 60 * DAY
    change(env, old, published_at=date, listed_at=date)
    assert new_round(env, old).status_code == 201
    recalc(env, ada, profile)

    def ids(url: str, **params: Any) -> list[str]:
        answer = env.client.get(url, headers=ada, params={"limit": 50, **params})
        assert answer.status_code == 200, answer.text
        return [item["job"]["id"] for item in answer.json()["items"]]

    saved, matches = "/v1/me/saved-jobs", "/v1/me/recommendations"
    for job_id in (recent, old):  # saved last, posted first
        env.clock.advance(seconds=1)
        env.client.put(f"/v1/me/saved-jobs/{job_id}", headers=ada)
    assert ids(saved) == [old, recent] and ids(saved, sort="posted") == [recent, old]
    assert ids(matches, sort="posted")[-1] == old
    for url in (saved, matches):
        assert old not in ids(url, posted_within_days=30)
    items = env.client.get(matches, headers=ada, params={"limit": 50}).json()["items"]
    (match,) = [item for item in items if item["job"]["id"] == old]
    assert "Published 60 days ago" in str(match)


@pytest.mark.postgres
@pytest.mark.parametrize("kind", ["applications_open", "new_round"])
def test_evidence_gives_an_undated_advert_no_publication_date(env: NotifyEnv, kind: str) -> None:
    ada = env.subscriber()
    old = recommendations(env, ada)["items"][0]["job"]["id"]  # one that would bring an alert
    found = env.clock() - DAY
    change(env, old, published_at=None, first_seen_at=found, listed_at=found)
    send = new_round if kind == "new_round" else record
    assert send(env, old).status_code == 201
    assert old in search(env) and old not in search(env, posted_within_days=30)
    detail = env.client.get(f"/v1/jobs/{old}").json()
    assert detail["published_at"] is None
    with env.factory() as session:
        job = session.get(Job, UUID(old))
        assert (job.published_at, job.original_published_at) == (None, None)
        assert job.listed_at == job.first_seen_at == found
    profile = env.client.get("/v1/me/preferences", headers=ada).json()[0]["id"]
    recalc(env, ada, profile)
    env.generate()
    assert env.notifications()  # others do
    assert [n for n in env.notifications() if str(n.job_id) == old] == []


@pytest.mark.postgres
@pytest.mark.parametrize(
    ("published", "started", "alerts"),
    [(60, 2, True), (60, 8, False), (60, None, False), (2, None, True), (8, None, False)],
)
def test_a_match_alert_needs_a_recent_advert_or_a_recent_verified_round(
    env: NotifyEnv, published: int, started: int | None, alerts: bool
) -> None:
    """The age of the advert is that of its original date. Only the round itself, stated as
    such, brings an alert about an older one."""
    ada = env.subscriber()
    env.settings = env.settings.model_copy(update={"notify_max_job_age_days": 7})
    job_id = recommendations(env, ada)["items"][0]["job"]["id"]
    date = env.clock() - published * DAY
    # Found, updated and seen again just now: none of it is a new round.
    change(env, job_id, published_at=date, listed_at=date, first_seen_at=env.clock())
    if started is not None:
        answer = new_round(env, job_id, round_started_at=env.clock() - started * DAY)
        assert answer.status_code == 201, answer.text
    profile = env.client.get("/v1/me/preferences", headers=ada).json()[0]["id"]
    recalc(env, ada, profile)
    env.generate()
    assert bool([n for n in env.notifications() if str(n.job_id) == job_id]) is alerts
    if alerts:
        env.deliver()
        sent = "\n".join(env.telegram.texts(1001))
        assert f"Published {date:%d %b %Y}" in sent
        if started is not None:
            since = env.clock() - started * DAY
            assert f"Recruiting again since {since:%d %b %Y}" in sent


@pytest.mark.postgres
def test_weak_evidence_is_refused(env: NotifyEnv, old: str) -> None:
    now = env.clock()
    with env.factory() as session:
        advert = session.scalar(select(JobSource.original_url).where(JobSource.job_id == UUID(old)))
    weak = [
        # The source still lists it, was crawled, or shows a newer "updated" date.
        {"basis": "source_listing"}, {"basis": "crawl"}, {"kind": "source_refresh"},
        {"reference": advert}, {"reference": f"{advert}?utm_source=x"},
        # Nothing to check, or checked too long ago or not yet.
        {"reference": "somebody said so"}, {"reference": "http://sample-health.example/careers"},
        {"statement": "open"}, {"source": ""}, {"operator": ""},
        {"verified_at": now - LIMIT - DAY}, {"verified_at": now + DAY},
        {"verified_at": "2026-12-01T10:00:00"},  # no time zone
        # A label or a start belongs to a round.
        {"round_label": "2027"}, {"round_started_at": now},
    ]  # fmt: skip
    for values in weak:
        assert record(env, old, **values).status_code == 422, values
    rounds = [
        {"round_label": None}, {"round_started_at": None},
        {"round_started_at": now}, {"round_started_at": now - LIMIT - DAY},
    ]  # fmt: skip
    for values in rounds:
        assert new_round(env, old, **values).status_code == 422, values
    # A "round" no later than the publication is an unchanged repost.
    recent = by_external(env, "A-1006")
    change(env, recent, published_at=now - DAY)
    assert new_round(env, recent).status_code == 422
    assert old not in search(env)
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(JobRecruitmentEvidence)) == 0
    url = f"/v1/admin/jobs/{old}/recruitment-evidence"
    assert env.client.get(url).status_code == env.client.post(url, json={}).status_code == 401
    assert record(env, str(uuid4())).status_code == 404


@pytest.mark.postgres
def test_a_written_statement_needs_no_link(env: NotifyEnv, old: str) -> None:
    said = {"basis": "employer_statement", "reference": "Letter of 1 December, file 12"}
    assert record(env, old, **said).status_code == 201
    assert old in search(env)


@pytest.mark.postgres
def test_withdrawing_evidence_takes_its_effect_back_and_keeps_the_record(
    env: NotifyEnv, old: str
) -> None:
    first = record(env, old).json()["id"]
    second = new_round(env, old).json()["id"]
    body = {"operator": "ada", "reason": "It was another vacancy"}

    def withdraw(evidence_id: str) -> int:
        url = f"/v1/admin/recruitment-evidence/{evidence_id}/withdraw"
        return env.client.post(url, headers=ADMIN, json=body).status_code

    assert withdraw(second) == 200
    assert old in search(env) and old not in search(env, posted_within_days=30)
    assert withdraw(first) == 200
    assert old not in search(env)
    assert withdraw(first) == 409 and withdraw(str(uuid4())) == 404
    shown = env.client.get(f"/v1/admin/jobs/{old}/recruitment-evidence", headers=ADMIN).json()
    assert shown["availability"] == "aged_out" and shown["recruited_at"] is None
    assert [i["withdrawn_reason"] for i in shown["items"]] == ["It was another vacancy"] * 2


@pytest.mark.postgres
def test_a_job_with_evidence_cannot_be_deleted(env: NotifyEnv, old: str) -> None:
    record(env, old)
    with env.factory() as session, pytest.raises(IntegrityError):
        session.execute(delete(Job).where(Job.id == UUID(old)))


@pytest.mark.postgres
def test_a_new_round_can_alert_again(env: NotifyEnv) -> None:
    ada = linked_user(env)
    job_id = by_external(env, "A-1003")
    created = env.client.post(
        "/v1/me/saved-searches", headers=ada, json={"name": "D", "query": {"q": "designer"}}
    )
    assert created.status_code == 201
    change(env, job_id, published_at=env.clock() - 60 * DAY, listed_at=env.clock() - 60 * DAY)
    backdate(env)
    env.generate()
    about = lambda: [n for n in env.notifications() if str(n.job_id) == job_id]  # noqa: E731
    assert about() == []
    env.clock.advance(minutes=30)
    assert new_round(env, job_id).status_code == 201
    env.generate()
    assert len(about()) == 1


@pytest.mark.postgres
def test_evidence_is_refused_on_a_merged_job(env: NotifyEnv, old: str) -> None:
    change(env, old, status="closed", closed_reason="duplicate", closed_at=env.clock())
    with env.factory() as session, pytest.raises(evidence.EvidenceRefused):
        evidence.record(
            session, UUID(old), kind="applications_open", basis="employer_statement",
            source="x", reference="x", statement="x", verified_at=env.clock(),
            recorded_by="x", now=env.clock(),
        )  # fmt: skip


def test_the_real_clock_decides_without_a_test_clock(pg_session_factory: Any) -> None:
    """No cache or worker is involved: the request's own time is used."""
    from test_search_api_postgres import make_client

    now = datetime.now(UTC)  # The bundled dates are fixed and grow older than 30 days.
    ingest(pg_session_factory, "fixture_board_a", recent_dataset("fixture_board_a", now), at=now)
    client: TestClient = make_client(pg_session_factory)
    assert client.get("/v1/jobs").json()["items"]
    client.app.state.clock = lambda: datetime(2031, 1, 1, tzinfo=UTC)  # type: ignore[attr-defined]
    assert client.get("/v1/jobs").json()["items"] == []


test_the_real_clock_decides_without_a_test_clock = pytest.mark.postgres(
    test_the_real_clock_decides_without_a_test_clock
)


# --- matching looks at the newest jobs, and at those an employer's word keeps -------------------


CAP = 5


def evaluated(
    env: NotifyEnv, *, cap: int = CAP, changed_since: datetime | None = None
) -> list[str]:
    settings = env.settings.model_copy(update={"match_max_candidates": cap})
    criteria = Criteria(titles=["Engineer"])
    query = candidate_query(settings, criteria, env.clock(), changed_since=changed_since)
    with env.factory() as session:
        return [str(row.id) for row in session.execute(query)]


@pytest.fixture
def crowd(env: NotifyEnv) -> list[str]:
    """Every job on offer, newest first: published 3, 3.1, 3.2, … days ago."""
    jobs = search(env)
    assert len(jobs) > CAP + 3
    for n, job_id in enumerate(jobs):
        date = env.clock() - (3 + n / 10) * DAY
        change(env, job_id, published_at=date, listed_at=date, first_seen_at=date)
    assert evaluated(env) == jobs[:CAP]
    return jobs


@pytest.mark.postgres
@pytest.mark.parametrize("kind", ["applications_open", "new_round"])
@pytest.mark.parametrize("age", [60, None])
def test_a_job_kept_by_evidence_is_evaluated_beside_the_newest(
    env: NotifyEnv, crowd: list[str], age: int | None, kind: str
) -> None:
    job_id, newest = crowd[0], crowd[1 : CAP + 1]
    date = None if age is None else env.clock() - age * DAY
    found = env.clock() - 20 * DAY
    change(env, job_id, published_at=date, first_seen_at=found, listed_at=date or found)
    send = new_round if kind == "new_round" else record
    assert send(env, job_id).status_code == 201
    # Beside the limit, so it takes no place from another. Once, whatever was recorded.
    assert evaluated(env) == [*newest, job_id]
    assert record(env, job_id).status_code == new_round(env, job_id).status_code == 201
    assert evaluated(env) == evaluated(env) == [*newest, job_id]
    # Without the limit in the way: every job once, in the same order.
    assert evaluated(env, cap=100) == [*crowd[1:], job_id]
    # An incremental run has the same two groups.
    since = env.clock() - timedelta(minutes=1)
    assert job_id in evaluated(env, changed_since=since)


@pytest.mark.postgres
def test_a_recent_job_with_evidence_is_evaluated_once(env: NotifyEnv, crowd: list[str]) -> None:
    assert record(env, crowd[1]).status_code == 201
    assert evaluated(env) == crowd[: CAP + 1]  # the next ordinary one moves up


@pytest.mark.postgres
def test_jobs_without_a_standing_record_stay_under_the_limit(
    env: NotifyEnv, crowd: list[str]
) -> None:
    now = env.clock()
    last, undated, claimed, opened = crowd[-1], crowd[-2], crowd[-3], crowd[-4]
    found = now - 20 * DAY
    change(env, last, published_at=now - 29 * DAY, listed_at=now - 29 * DAY)
    change(env, undated, published_at=None, listed_at=found, first_seen_at=found)
    # Dates on the job that no record explains: on offer by the 30-day rule, no exception.
    for job_id, field in ((claimed, "recruited_at"), (opened, "open_confirmed_at")):
        change(env, job_id, published_at=now - 60 * DAY, listed_at=now - 60 * DAY,
               **{field: now - DAY})  # fmt: skip
    # Seen, updated and opened again by an import.
    change(env, last, last_seen_at=now, updated_at=now, content_changed_at=now, reopened_at=now)
    assert {last, claimed, opened} <= set(search(env))
    assert evaluated(env) == crowd[:CAP]
    # An undated advert SCREED has just found is among the newest, by discovery.
    change(env, undated, listed_at=now, first_seen_at=now, recruited_at=now - DAY)
    assert evaluated(env) == [undated, *crowd[: CAP - 1]]


@pytest.mark.postgres
def test_withdrawn_and_expired_evidence_gives_no_exception(
    env: NotifyEnv, crowd: list[str]
) -> None:
    job_id = crowd[-1]
    sent = new_round(env, job_id)
    assert evaluated(env) == [*crowd[:CAP], job_id]
    withdrawn = env.client.post(
        f"/v1/admin/recruitment-evidence/{sent.json()['id']}/withdraw",
        headers=ADMIN,
        json={"operator": "ada", "reason": "It was another vacancy"},
    )
    assert withdrawn.status_code == 200
    assert evaluated(env) == crowd[:CAP]
    # The round started 2 days ago: 28 more days and not a moment longer.
    assert new_round(env, job_id).status_code == 201
    env.clock.advance(days=28)
    for n, other in enumerate(crowd):  # the job itself is young enough by its own date
        date = env.clock() - (3 + n / 10) * DAY
        change(env, other, published_at=date, listed_at=date)
    assert evaluated(env) == [*crowd[:CAP], job_id]
    env.clock.advance(microseconds=1)
    assert evaluated(env) == crowd[:CAP]


@pytest.mark.postgres
@pytest.mark.parametrize("age", [60, None])
def test_daily_full_runs_keep_the_match_of_a_job_that_recruits_again(
    env: NotifyEnv, age: int | None
) -> None:
    ada = env.user("ada@example.com")
    profile = UUID(create_profile(env, ada, BROAD)["id"])
    recalc(env, ada, str(profile))
    job_id = recommendations(env, ada)["items"][0]["job"]["id"]
    others = [i for i in search(env) if i != job_id]
    settings = env.settings.model_copy(update={"match_max_candidates": 3})

    def run() -> dict[str, Any]:
        for n, other in enumerate(others):  # imports go on: there are always newer jobs
            date = env.clock() - n * timedelta(hours=1)
            change(env, other, published_at=date, listed_at=date)
        with env.factory() as session, session.begin():
            result = recalculate(
                session, settings, session.get(PreferenceProfile, profile), env.clock()
            )
        assert result.mode == "full" and result.evaluated <= 4
        with env.factory() as session:
            rows = session.scalars(select(JobMatch).where(JobMatch.preference_id == profile))
            return {str(m.job_id): m.first_matched_at for m in rows}

    env.clock.advance(days=1, seconds=1)
    date = None if age is None else env.clock() - age * DAY
    found = env.clock() - 20 * DAY
    change(env, job_id, published_at=date, first_seen_at=found, listed_at=date or found)
    assert new_round(env, job_id).status_code == 201
    first = run()[job_id]
    for _ in range(5):
        env.clock.advance(days=1, seconds=1)
        matches = run()
        assert matches[job_id] == first and len(matches) <= 4  # the same match, not a new one
    # The round ends its 30 days after its start: the match goes then, not before.
    env.clock.advance(days=22)
    assert job_id in run()
    env.clock.advance(days=1, seconds=1)
    assert job_id not in run()


# --- equal hits, equal salaries and dates in the future ------------------------------------------


def adverts(env: NotifyEnv, records: dict[str, dict[str, Any]], *, at: datetime) -> dict[str, str]:
    """Imports adverts that read alike, each from an employer of its own. Returns their ids."""
    template = load_dataset("fixture_board_a")[2]
    rows = [
        {
            **template, "id": name, "title": "Zookeeper", "url": f"https://zoo.example/{name}",
            "company": {"name": f"Zoo {name}"}, "published_at": None, **values,
        }
        for name, values in records.items()
    ]  # fmt: skip
    ingest(env.factory, f"fixture_zoo_{at:%d%H%M}", rows, at=at)
    with env.factory() as session, session.begin():
        session.execute(update(Job).values(is_synthetic=False))
        found = session.execute(
            select(JobSource.external_job_id, JobSource.job_id).where(
                JobSource.external_job_id.in_(records)
            )
        )
        return {name: str(job_id) for name, job_id in found}


def assert_order(env: NotifyEnv, expected: list[str], **params: Any) -> None:
    """The same order on pages of any size, each job once (``search`` checks that), twice over."""
    for limit in (1, 2, 3, 4, len(expected), 50, 3):
        assert search(env, limit=limit, **params) == expected, limit


SAME_DAY = 6


def equal_adverts(env: NotifyEnv, salaries: list[Any]) -> tuple[list[str], dict[str, str]]:
    """Dated and undated adverts in the order wanted between equals: by date posted, then the
    undated by discovery, then by id. All undated ones were found after the dated were published."""
    now = env.clock()
    ages = [3] * SAME_DAY + [9, 5]
    pay = (salaries[n % len(salaries)] for n in range(100))
    dated = adverts(
        env,
        {
            f"D{n}": {"published_at": (now - age * DAY).isoformat(), "salary": next(pay)}
            for n, age in enumerate(ages)
        },
        at=now - 2 * DAY,
    )
    first = adverts(env, {"U0": {"salary": next(pay)}}, at=now - DAY)
    last = adverts(env, {f"U{n}": {"salary": next(pay)} for n in range(1, SAME_DAY)}, at=now)
    for job_id in (first | last).values():
        assert record(env, job_id).status_code == 201
    same_day = sorted((dated[f"D{n}"] for n in range(SAME_DAY)), reverse=True)
    expected = [*same_day, dated["D7"], dated["D6"], *sorted(last.values(), reverse=True)]
    return [*expected, first["U0"]], dated | first | last


@pytest.mark.postgres
def test_equally_good_hits_are_ordered_by_date_and_then_the_undated(env: NotifyEnv) -> None:
    expected, _ = equal_adverts(env, [None])
    assert_order(env, expected, q="zookeeper", sort="relevance")
    # A better hit comes first, whatever its date: the title has both words, not only the skill.
    with env.factory() as session, session.begin():
        session.execute(update(Job).values(skills=["python"]))
    better = adverts(env, {"B": {"title": "Python Zookeeper"}}, at=env.clock())["B"]
    assert record(env, better).status_code == 201
    assert_order(env, [better, *expected], q="python zookeeper", sort="relevance")


@pytest.mark.postgres
def test_equal_salaries_are_ordered_by_date_and_then_the_undated(env: NotifyEnv) -> None:
    def pay(low: int | None, high: int | None, period: str = "year", currency: str = "NGN") -> Any:
        return {"min": low, "max": high, "period": period, "currency": currency}

    # The same yearly amount: as the end of a range, as the only amount, and by the month.
    equal = [pay(100, 600_000), pay(600_000, None), pay(None, 50_000, "month")]
    expected, _ = equal_adverts(env, equal)
    now = env.clock()
    today = {"published_at": now.isoformat()}
    others = adverts(
        env,
        {
            "more": {**today, "published_at": (now - 20 * DAY).isoformat(), "salary": pay(1, 700_000)},
            "less": {**today, "salary": pay(1, 500_000)},
            "unstated": {**today, "salary": None},
            "no-amount": {**today, "salary": pay(None, None)},
            "other-currency": {**today, "salary": pay(1, 600_000, currency="USD")},
        },
        at=now + timedelta(minutes=1),
    )  # fmt: skip
    # The amount comes first. A job without one, or in another currency, is left out.
    wanted = [others["more"], *expected, others["less"]]
    assert_order(env, wanted, sort="salary", currency="NGN")


@pytest.mark.postgres
def test_a_publication_date_in_the_future_gives_no_advantage(env: NotifyEnv) -> None:
    now = env.clock()
    first = adverts(
        env,
        {
            "ahead": {"published_at": (now + timedelta(hours=20)).isoformat()},
            "now": {"published_at": now.isoformat()},
            "before": {"published_at": (now - timedelta(hours=1)).isoformat()},
            "missing": {},
            "far-ahead": {"published_at": (now + 2 * DAY).isoformat()},
            "unreadable": {"published_at": "next week"},
        },
        at=now,
    )
    # A date that cannot be true or read is refused, and the rest of the import is not.
    assert set(first) == {"ahead", "now", "before", "missing"}
    later = adverts(
        env,
        {"later": {"published_at": (now + timedelta(hours=1)).isoformat()}},
        at=now + timedelta(hours=2),
    )["later"]

    def shown(name: str) -> Any:
        return env.client.get(f"/v1/jobs/{first[name]}").json()["published_at"]

    # Never later than the moment it was seen. What the source stated is kept as it was.
    assert shown("ahead") == shown("now") and shown("missing") is None
    with env.factory() as session:
        listing = select(JobSource).where(JobSource.job_id == UUID(first["ahead"]))
        assert session.scalars(listing).one().source_published_at == now + timedelta(hours=20)

    env.clock.advance(hours=2)
    level = sorted((first["ahead"], first["now"]), reverse=True)
    expected = [later, *level, first["before"]]
    assert_order(env, expected, q="zookeeper", sort="recent")
    assert_order(env, expected, q="zookeeper", sort="relevance")
    # An advert without a date is not offered at all without evidence.
    assert record(env, first["missing"]).status_code == 201
    assert_order(env, [*expected, first["missing"]], q="zookeeper", sort="recent")

    # It leaves "last 24 hours" with the advert published when it was seen, not 20 hours later.
    env.clock.advance(hours=22, minutes=30)
    assert_order(env, [later], q="zookeeper", sort="recent", posted_within_days=1)
    # And it is as fresh for a match, days later.
    env.clock.advance(days=12)
    ada = env.user("ada@example.com")
    recalc(env, ada, create_profile(env, ada, {"titles": ["Zookeeper"]})["id"])
    scores = {i["job"]["id"]: i["score"] for i in recommendations(env, ada, limit=50)["items"]}
    assert scores[first["ahead"]] == scores[first["now"]]

    def freshness_of(name: str) -> dict[str, Any]:
        match = env.client.get(f"/v1/me/matches/{first[name]}", headers=ada).json()
        (found,) = [d for d in match["evaluation"]["breakdown"] if d["dimension"] == "freshness"]
        return found

    assert freshness_of("ahead") == freshness_of("now")
    assert "Published 13 days ago" in str(freshness_of("ahead"))


@pytest.mark.postgres
def test_evidence_dated_in_the_future_gives_no_exception(env: NotifyEnv, crowd: list[str]) -> None:
    """The admin API refuses it. A record written some other way must not count either."""
    job_id = crowd[-1]
    ahead = env.clock() + timedelta(hours=1)
    assert record(env, job_id, verified_at=ahead).status_code == 422
    sent = record(env, job_id)
    with env.factory() as session, session.begin():
        entry = session.get(JobRecruitmentEvidence, UUID(sent.json()["id"]))
        assert evaluated(env) == [*crowd[:CAP], job_id]
        entry.verified_at = ahead
    assert evaluated(env) == crowd[:CAP]
    env.clock.advance(hours=1)
    assert evaluated(env) == [*crowd[:CAP], job_id]

"""Hidden jobs: who no longer sees what, everywhere a job is listed."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session
from test_accounts_postgres import CRITERIA, PASSWORD
from test_matching_postgres import create_profile, recalc, recommendations
from test_notifications_postgres import BROAD, NotifyEnv, change_job, devops_subscriber, rescore
from test_notifications_postgres import env as notify_env
from test_saved_searches_postgres import backdate, linked_user
from test_search_api_postgres import ingest

from screed_api.catalogue import duplicates as dup
from screed_api.catalogue import hidden, marks
from screed_api.catalogue.hidden import HIDDEN_JOBS
from screed_api.models import (
    HiddenJob,
    Job,
    JobDuplicateCandidate,
    JobMatch,
    JobSource,
    Notification,
    SavedJob,
)

pytestmark = pytest.mark.postgres

env = pytest.fixture(name="env")(notify_env.__wrapped__)

Headers = dict[str, str]


def by_external(env: NotifyEnv, external_id: str) -> str:
    with env.factory() as session:
        return str(
            session.scalar(select(JobSource.job_id).where(JobSource.external_job_id == external_id))
        )


def search(env: NotifyEnv, headers: Headers | None = None, **params: Any) -> list[str]:
    """Every result of a search, read page by page."""
    found: list[str] = []
    params.setdefault("limit", 3)
    while True:
        response = env.client.get("/v1/jobs", headers=headers or {}, params=params)
        assert response.status_code == 200, response.text
        page = response.json()
        assert len(page["items"]) == params["limit"] or page["next_cursor"] is None
        found += [job["id"] for job in page["items"]]
        if not page["next_cursor"]:
            assert len(found) == len(set(found))
            return found
        params["cursor"] = page["next_cursor"]


def hide(env: NotifyEnv, headers: Headers, job_id: str) -> None:
    response = env.client.put(f"/v1/me/hidden-jobs/{job_id}", headers=headers)
    assert (response.status_code, response.json()) == (200, {"hidden": True}), response.text


def show(env: NotifyEnv, headers: Headers, job_id: str) -> None:
    assert env.client.delete(f"/v1/me/hidden-jobs/{job_id}", headers=headers).status_code == 204


def is_hidden(env: NotifyEnv, headers: Headers, job_id: str) -> bool:
    return env.client.get(f"/v1/me/hidden-jobs/{job_id}", headers=headers).json()["hidden"]


def listed(env: NotifyEnv, headers: Headers, **params: Any) -> dict[str, Any]:
    response = env.client.get("/v1/me/hidden-jobs", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def change(env: NotifyEnv, job_id: str, **values: Any) -> None:
    with env.factory() as session, session.begin():
        session.execute(update(Job).where(Job.id == UUID(job_id)).values(**values))


def clone(env: NotifyEnv, job_id: str, *, source_of: str | None = None, **values: Any) -> str:
    """The same vacancy again under a new id, listed by the source of ``source_of``."""
    new = uuid4()
    with env.factory() as session, session.begin():
        row = session.get(Job, UUID(job_id))
        columns = {c.key: getattr(row, c.key) for c in Job.__table__.columns if c.computed is None}
        columns |= {"id": new, "canonical_key": f"copy-{new}", **values}
        columns = {k: v for k, v in columns.items() if k in Job.__table__.columns}
        session.execute(Job.__table__.insert().values(**columns))
        if source_of:
            listing = session.scalar(select(JobSource).where(JobSource.job_id == UUID(source_of)))
            fields = {
                c.key: getattr(listing, c.key)
                for c in JobSource.__table__.columns
                if c.computed is None
            }
            fields |= {"id": uuid4(), "job_id": new, "external_job_id": f"copy-{new}"}
            fields["canonical_url"] = f"https://copy.example/{new}"
            session.execute(JobSource.__table__.insert().values(**fields))
    return str(new)


# --- one user, one press --------------------------------------------------------------------


def test_a_hidden_job_leaves_the_search_of_that_user_only(env: NotifyEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    everything = search(env)
    target = everything[1]
    assert search(env, ada) == everything
    hide(env, ada, target)
    hide(env, ada, target)  # idempotent
    for sort in ("recent", "salary", "relevance"):
        extra = {"relevance": {"q": "engineer"}, "salary": {"currency": "EUR"}}.get(sort, {})
        public = search(env, sort=sort, **extra)
        assert search(env, ada, sort=sort, **extra) == [i for i in public if i != target]
        assert search(env, bob, sort=sort, **extra) == public
    assert target in search(env)
    assert is_hidden(env, ada, target) and not is_hidden(env, bob, target)
    # Another session of the same user, as on another device.
    token = env.login("ada@example.com").json()["access_token"]
    assert target not in search(env, {"Authorization": f"Bearer {token}"})
    # The job's own page stays open.
    assert env.client.get(f"/v1/jobs/{target}").status_code == 200

    show(env, bob, target)  # no effect on Ada
    assert is_hidden(env, ada, target)
    show(env, ada, target)
    show(env, ada, target)
    assert search(env, ada) == everything


@pytest.mark.parametrize("sort", ["recent", "salary"])
def test_the_next_job_takes_the_place_and_no_page_skips_or_repeats(
    env: NotifyEnv, sort: str
) -> None:
    ada = env.user("ada@example.com")
    extra = {"currency": "EUR"} if sort == "salary" else {}
    with env.factory() as session, session.begin():
        session.execute(
            update(Job).values(salary_currency="EUR", salary_annual_min=1, salary_annual_max=2)
        )
    everything = search(env, sort=sort, **extra)
    assert len(everything) >= 8

    def page(cursor: str | None = None) -> dict[str, Any]:
        params = {"sort": sort, "limit": 3} | extra | ({"cursor": cursor} if cursor else {})
        return env.client.get("/v1/jobs", headers=ada, params=params).json()

    hide(env, ada, everything[0])
    first = page()
    assert [j["id"] for j in first["items"]] == everything[1:4]
    second = page(first["next_cursor"])
    assert [j["id"] for j in second["items"]] == everything[4:7]
    hide(env, ada, everything[5])
    again = page(first["next_cursor"])
    assert [j["id"] for j in again["items"]] == [everything[4], *everything[6:8]]


def test_a_visitor_or_an_ended_session_reads_the_public_list(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    target = search(env)[0]
    for method in ("GET", "PUT", "DELETE"):
        path = f"/v1/me/hidden-jobs/{target}"
        assert env.client.request(method, path).status_code == 401
    assert env.client.delete("/v1/me/hidden-jobs").status_code == 401
    hide(env, ada, target)
    assert target in search(env, {"Authorization": "Bearer not-a-session"})
    env.client.post("/v1/auth/logout", headers=ada)
    assert target in search(env, ada)


def test_unknown_jobs_cannot_be_hidden(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    assert env.client.put(f"/v1/me/hidden-jobs/{uuid4()}", headers=ada).status_code == 404
    assert env.client.put("/v1/me/hidden-jobs/not-a-uuid", headers=ada).status_code == 422
    assert listed(env, ada)["items"] == []


# --- matches, counts, bot, alerts --------------------------------------------------------------


def test_matches_and_counts_leave_out_hidden_jobs_also_after_recalculation(env: NotifyEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    profiles = {}
    for name, headers in (("ada", ada), ("bob", bob)):
        profiles[name] = create_profile(env, headers, BROAD)["id"]
        recalc(env, headers, profiles[name])
    before = [m["job"]["id"] for m in recommendations(env, ada)["items"]]
    assert len(before) > 3
    company = env.client.get(f"/v1/jobs/{before[0]}").json()["company"]["id"]
    public = env.client.get(f"/v1/companies/{company}").json()["open_jobs"]
    assert recalc(env, ada, profiles["ada"])["shown"] == len(before)
    hide(env, ada, before[0])
    result = recalc(env, ada, profiles["ada"])
    assert (result["shown"], result["stored"]) == (len(before) - 1, len(before))
    for sort in ("score", "recent"):
        shown = {m["job"]["id"] for m in recommendations(env, ada, sort=sort)["items"]}
        assert shown == set(before[1:])
    page = recommendations(env, ada, limit=2)
    assert [m["job"]["id"] for m in page["items"]] == before[1:3]
    rest = recommendations(env, ada, limit=2, cursor=page["next_cursor"])
    assert [m["job"]["id"] for m in rest["items"]] == before[3:5]
    assert before[0] in {m["job"]["id"] for m in recommendations(env, bob)["items"]}

    def open_jobs(headers: Headers) -> int:
        one = env.client.get(f"/v1/companies/{company}", headers=headers).json()["open_jobs"]
        many = env.client.get("/v1/companies", headers=headers, params={"limit": 50}).json()
        assert one == next(c["open_jobs"] for c in many["items"] if c["id"] == company)
        return one

    assert open_jobs(ada) == public - 1
    assert open_jobs(bob) == open_jobs({}) == public


def test_the_bot_leaves_out_hidden_jobs(env: NotifyEnv) -> None:
    ada = env.subscriber()
    env.message("/jobs data analyst")
    assert "Data Analyst" in env.telegram.texts()[-1]
    best = recommendations(env, ada)["items"][0]["job"]
    with env.factory() as session, session.begin():
        # The bot shows five, the latest first: without this the ids decide which.
        session.execute(
            update(JobMatch)
            .where(JobMatch.job_id == UUID(best["id"]))
            .values(first_matched_at=JobMatch.first_matched_at + timedelta(minutes=1))
        )
    for command in ("/recommendations", "/top"):
        env.message(command)
        assert best["title"] in env.telegram.texts()[-1]
    hide(env, ada, best["id"])
    hide(env, ada, by_external(env, "A-1002"))
    env.message("/jobs data analyst")
    assert "No open jobs match" in env.telegram.texts()[-1]
    for command in ("/recommendations", "/top"):
        env.message(command)
        assert best["title"] not in env.telegram.texts()[-1]


def test_alerts_leave_out_jobs_hidden_before_or_after_they_were_queued(env: NotifyEnv) -> None:
    ada = env.subscriber()
    env.subscriber("bob@example.com", tg=1002)
    ids = [m["job"]["id"] for m in recommendations(env, ada, min_score=60)["items"]]
    hide(env, ada, ids[0])
    env.generate()
    ada_id, bob_id = env.user_id("ada@example.com"), env.user_id("bob@example.com")
    queued = {str(n.job_id) for n in env.notifications(user_id=ada_id)}
    assert queued and ids[0] not in queued
    assert ids[0] in {str(n.job_id) for n in env.notifications(user_id=bob_id)}
    late = next(iter(queued))
    hide(env, ada, late)
    env.deliver()
    with env.factory() as session:
        states = dict(
            session.execute(
                select(Notification.user_id, Notification.status).where(
                    Notification.job_id == UUID(late)
                )
            ).all()
        )
        assert states == {ada_id: "cancelled", bob_id: "sent"}
        assert (
            session.scalar(
                select(Notification.status_reason).where(
                    Notification.job_id == UUID(late), Notification.user_id == ada_id
                )
            )
            == "job_hidden"
        )


def test_update_alerts_leave_out_hidden_jobs(env: NotifyEnv) -> None:
    ada, first = devops_subscriber(env)
    env.clock.advance(hours=1)
    change_job(env, first.job_id, closes_at=env.clock() + timedelta(days=30))
    rescore(env, ada)
    hide(env, ada, str(first.job_id))
    assert env.generate().created == 0
    show(env, ada, str(first.job_id))
    assert env.generate().by_kind == {"job_updated": 1}


def test_saved_search_alerts_leave_out_hidden_jobs(env: NotifyEnv) -> None:
    ada = linked_user(env)
    created = env.client.post(
        "/v1/me/saved-searches", headers=ada, json={"name": "D", "query": {"q": "data analyst"}}
    )
    assert created.status_code == 201
    backdate(env)
    hide(env, ada, by_external(env, "A-1002"))
    env.generate()
    assert env.notifications() == []


def test_saved_and_applied_jobs_stay_in_those_lists(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    target = search(env)[0]
    env.client.put(f"/v1/me/saved-jobs/{target}", headers=ada)
    made = env.client.post("/v1/me/applications", headers=ada, json={"job_id": target})
    assert made.status_code == 201, made.text
    hide(env, ada, target)
    saved = env.client.get("/v1/me/saved-jobs", headers=ada).json()["items"]
    assert [s["job"]["id"] for s in saved] == [target]
    applications = env.client.get("/v1/me/applications", headers=ada).json()["items"]
    assert [a["job_id"] for a in applications] == [target]
    assert target not in search(env, ada)


# --- copies and imports ------------------------------------------------------------------------


def test_a_copy_on_another_board_is_hidden_and_comes_back_with_it(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    a, b = by_external(env, "A-1002"), by_external(env, "B-80")
    assert a != b and {a, b} <= set(search(env))
    hide(env, ada, a)
    assert not {a, b} & set(search(env, ada))
    assert listed(env, ada)["total"] == 1
    assert is_hidden(env, ada, b)
    show(env, ada, b)  # from the copy's page
    assert {a, b} <= set(search(env, ada))


def test_merging_copies_keeps_the_job_hidden(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    pair = (by_external(env, "A-1002"), by_external(env, "B-80"))
    words = " ".join(f"word{i}" for i in range(80))
    for job_id in pair:
        change(env, job_id, description=words, published_at=env.clock())
        # Only the merge links them now: the titles no longer agree with what was hidden.
        hide(env, ada, job_id)
    assert dup.sweep(env.factory, now=env.clock(), changed_since=None)["merged"] == 1
    with env.factory() as session, session.begin():
        canonical = str(session.scalar(select(JobDuplicateCandidate.canonical_job_id)))
        merged = next(i for i in pair if i != canonical)
        session.execute(delete(HiddenJob).where(HiddenJob.job_id == UUID(canonical)))
        session.execute(update(Job).where(Job.id == UUID(canonical)).values(title="Renamed"))
    assert is_hidden(env, ada, merged) and is_hidden(env, ada, canonical)
    assert canonical in search(env) and canonical not in search(env, ada)


def test_an_operators_distinct_decision_is_respected(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    a, b = by_external(env, "A-1002"), by_external(env, "B-80")
    with env.factory() as session, session.begin():
        dup.detect(session, now=env.clock(), changed_since=None)
        session.execute(update(JobDuplicateCandidate).values(status="distinct"))
    hide(env, ada, a)
    assert b in search(env, ada) and a not in search(env, ada)


@pytest.mark.parametrize(
    ("values", "copy"),
    [
        ({}, True),
        ({"title": "DATA ANALYST (m/f/d) - Remote"}, True),
        ({"city": None, "country_code": None, "work_mode": None}, True),
        ({"title": "Senior Data Analyst"}, False),
        ({"city": "Elsewhere"}, False),
        ({"country_code": "NG"}, False),
        ({"employment_type": "internship"}, False),
        ({"company_id": None}, False),
    ],
)
def test_what_counts_as_a_copy(env: NotifyEnv, values: dict[str, Any], copy: bool) -> None:
    ada = env.user("ada@example.com")
    original = by_external(env, "A-1002")
    change(env, original, title="Data Analyst", city="Berlin", country_code="DE")
    change(env, original, employment_type="full_time", work_mode="on_site")
    other = clone(env, original, source_of=by_external(env, "B-80"), **values)
    hide(env, ada, original)
    assert is_hidden(env, ada, other) is copy


def test_two_vacancies_of_one_source_stay_apart(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    original = by_external(env, "A-1002")
    earlier = env.clock() - timedelta(days=1)
    sibling = clone(env, original, source_of=original, first_seen_at=earlier)
    hide(env, ada, original)
    assert not is_hidden(env, ada, sibling)
    # Not even once the hidden one closes: the other was there all along.
    change(env, original, status="closed", closed_at=env.clock())
    assert not is_hidden(env, ada, sibling)


def test_titles_without_latin_letters_are_compared_in_full(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    original = by_external(env, "A-1002")
    change(env, original, title="数据分析师")
    source = by_external(env, "B-80")
    same = clone(env, original, source_of=source)
    different = clone(env, original, source_of=source, title="软件工程师")
    hide(env, ada, original)
    assert is_hidden(env, ada, same) and not is_hidden(env, ada, different)


def test_a_job_stays_hidden_when_imported_again(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    target = by_external(env, "A-1002")
    hide(env, ada, target)
    env.clock.advance(hours=6)
    ingest(env.factory, "fixture_board_a", at=env.clock())
    assert target in search(env) and target not in search(env, ada)

    # Closed and posted again by the same source under a new id.
    change(env, target, status="closed", closed_at=env.clock())
    again = clone(
        env, target, source_of=target, status="open", closed_at=None, first_seen_at=env.clock()
    )
    assert again in search(env) and again not in search(env, ada)

    # The catalogue drops the job; hiding it did not keep it there.
    with env.factory() as session, session.begin():
        session.execute(delete(Job).where(Job.id == UUID(target)))
    assert again not in search(env, ada)
    (item,) = listed(env, ada)["items"]
    assert (item["job_id"], item["available"]) == (target, False)
    assert "Data Analyst" in item["title"]
    show(env, ada, target)
    assert again in search(env, ada)


# --- the list, export and deletion ---------------------------------------------------------------


def test_the_hidden_list_pages_and_shows_all_again(env: NotifyEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    everything = search(env)
    chosen = [i for i in everything if i != by_external(env, "B-80")][:5]
    for job_id in chosen:
        env.clock.advance(seconds=1)
        hide(env, ada, job_id)
    hide(env, bob, chosen[0])
    found: list[str] = []
    params: dict[str, Any] = {"limit": 2}
    while True:
        page = listed(env, ada, **params)
        assert page["total"] == 5
        found += [item["job_id"] for item in page["items"]]
        if not page["next_cursor"]:
            break
        params["cursor"] = page["next_cursor"]
    assert found == chosen[::-1]
    bad = env.client.get("/v1/me/hidden-jobs", headers=ada, params={"cursor": "garbage"})
    assert bad.status_code == 422
    assert env.client.delete("/v1/me/hidden-jobs", headers=ada).status_code == 204
    assert listed(env, ada) == {"items": [], "next_cursor": None, "limit": 20, "total": 0}
    assert search(env, ada) == everything
    assert listed(env, bob)["total"] == 1


def test_a_job_leaves_the_page_after_three_days_and_does_not_come_back(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    everything = search(env)
    first, second = everything[0], everything[2]
    hide(env, ada, first)
    env.clock.advance(days=1)
    hide(env, ada, second)
    env.clock.advance(days=2, seconds=-1)
    assert listed(env, ada)["total"] == 2
    env.clock.advance(seconds=1)  # three days for the first one
    ada = {"Authorization": f"Bearer {env.login('ada@example.com').json()['access_token']}"}
    page = listed(env, ada)
    assert ([i["job_id"] for i in page["items"]], page["total"]) == ([second], 1)
    with env.factory() as session, session.begin():
        assert hidden.delete_cleared(session, env.clock()) == 0  # both are still offered
    left = [i for i in everything if i not in (first, second)]
    assert search(env, ada) == left

    # "Show all again" is about what the page lists.
    assert env.client.delete("/v1/me/hidden-jobs", headers=ada).status_code == 204
    assert search(env, ada) == [i for i in everything if i != first]
    # The page of the job can still show it again.
    assert is_hidden(env, ada, first)
    show(env, ada, first)
    assert search(env, ada) == everything


@pytest.mark.parametrize("ended", ["closed", "aged_out", "dropped"])
def test_the_record_is_deleted_once_the_job_is_not_offered(env: NotifyEnv, ended: str) -> None:
    ada = env.user("ada@example.com")
    target = by_external(env, "A-1003")
    hide(env, ada, target)
    env.client.put(f"/v1/me/saved-jobs/{by_external(env, 'A-1006')}", headers=ada)
    match ended:
        case "closed":
            change(env, target, status="closed", closed_at=env.clock())
        case "aged_out":
            change(env, target, published_at=env.clock() - timedelta(days=31))
        case "dropped":
            with env.factory() as session, session.begin():
                session.execute(delete(Job).where(Job.id == UUID(target)))

    def cleared() -> int:
        with env.factory() as session, session.begin():
            return hidden.delete_cleared(session, env.clock())

    env.clock.advance(days=2, hours=23)
    assert cleared() == 0  # still on the page
    env.clock.advance(hours=1)
    assert cleared() == 1
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(HiddenJob)) == 0
        assert session.scalar(select(func.count()).select_from(SavedJob)) == 1


def test_the_record_stays_while_a_copy_is_offered(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    a, b = by_external(env, "A-1002"), by_external(env, "B-80")
    hide(env, ada, a)
    change(env, a, status="closed", closed_at=env.clock())
    env.clock.advance(days=4)
    with env.factory() as session, session.begin():
        assert hidden.delete_cleared(session, env.clock()) == 0
    change(env, b, status="closed", closed_at=env.clock())
    with env.factory() as session, session.begin():
        assert hidden.delete_cleared(session, env.clock()) == 1


def test_export_and_account_deletion_cover_hidden_jobs(env: NotifyEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    target = by_external(env, "A-1002")
    hide(env, ada, target)
    hide(env, bob, target)
    (row,) = env.client.get("/v1/me/export", headers=ada).json()["hidden_jobs"]
    assert row["job_id"] == target and row["title"] and row["hidden_at"]
    assert "title_key" not in row and "source_ids" not in row
    gone = env.client.request("DELETE", "/v1/me", headers=ada, json={"password": PASSWORD})
    assert gone.status_code == 204
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(HiddenJob)) == 1


def test_hiding_does_not_touch_the_catalogue_or_the_matches(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    recalc(env, ada, create_profile(env, ada, CRITERIA)["id"])

    def state(session: Session) -> tuple[Any, ...]:
        jobs = session.execute(select(Job.id, Job.status, Job.updated_at).order_by(Job.id)).all()
        return jobs, session.scalar(select(func.count()).select_from(JobMatch))

    with env.factory() as session:
        before = state(session)
    hide(env, ada, by_external(env, "A-1002"))
    with env.factory() as session:
        assert state(session) == before


def test_the_title_key_is_the_one_duplicate_review_uses(env: NotifyEnv) -> None:
    titles = [
        "Data Analyst (m/f/d) - Remote",
        "Développeur Façade – Zürich",
        "C++ / C# Engineer, Level 2",
        "Onsite  X-Ray   Technician (W/M/D)",
        "Customer Success Manager: Hybrid",
        "Ọjà Sales & Marketing Officer",
    ]
    with env.factory() as session:
        for title in titles:
            key = session.scalar(text(f"SELECT {marks.title_key_sql(':t')}"), {"t": title})
            assert key == dup.title_key(title), title


def fill_catalogue(session: Session, like: str) -> None:
    """Two thousand more jobs, counted: for a dozen, reading them all is the better plan, and
    whether PostgreSQL knows how few there are depends on when it last looked."""
    session.execute(
        text(
            "INSERT INTO jobs (company_id, title, canonical_url) SELECT company_id, "
            "'Filler ' || n, 'https://filler.example/' || n "
            "FROM jobs, generate_series(1, 2000) n WHERE id = :like"
        ),
        {"like": like},
    )
    session.execute(text("ANALYZE jobs"))


def test_copies_are_looked_up_through_the_index(env: NotifyEnv) -> None:
    """Otherwise PostgreSQL works out the title of every job there is, on every list."""
    ada = env.user("ada@example.com")
    target = search(env)[0]
    hide(env, ada, target)
    with env.factory() as session:
        fill_catalogue(session, target)
        user_id = session.scalar(select(HiddenJob.user_id))
        plan = session.scalars(text("EXPLAIN " + HIDDEN_JOBS).bindparams(user_ids=[user_id])).all()
    assert "Index Scan using ix_jobs_company_title_key on jobs" in "\n".join(plan)

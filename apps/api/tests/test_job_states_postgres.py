"""Viewed, Hidden and Not interested: three marks that never touch each other.

* Viewed: stays in every list, keeps its score, still alerts.
* Not interested: stays in the search and the matches with its score, but is no longer
  recommended: not as a new match, not on Home, not by the bot, and in no alert.
* Hidden: leaves the lists and gets no alerts; its own page and the pages of the other
  marks still have it.
"""

from __future__ import annotations

from datetime import timedelta
from itertools import product
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, func, select, text, update
from test_accounts_postgres import PASSWORD
from test_hidden_jobs_postgres import by_external, change, clone, fill_catalogue, search
from test_match_visits_postgres import arrive as arrive_unlisted
from test_match_visits_postgres import look, new
from test_matching_postgres import recalc, recommendations
from test_notifications_postgres import NotifyEnv, change_job, devops_subscriber, rescore
from test_notifications_postgres import env as notify_env
from test_saved_searches_postgres import backdate, linked_user
from test_search_api_postgres import ingest

from screed_api.catalogue import duplicates as dup
from screed_api.catalogue.not_interested import SILENCED_JOBS
from screed_api.models import (
    Job,
    JobDuplicateCandidate,
    NotInterestedJob,
)

pytestmark = pytest.mark.postgres

env = pytest.fixture(name="env")(notify_env.__wrapped__)

Headers = dict[str, str]

VIEWED, HIDDEN, UNWANTED = STATES = ("viewed", "hidden", "not_interested")
#: Every combination, from none of the three to all of them.
COMBINATIONS = [
    frozenset(s for s, on in zip(STATES, flags, strict=True) if on)
    for flags in product((False, True), repeat=3)
]


def name(states: frozenset[str]) -> str:
    return "+".join(s for s in STATES if s in states) or "none"


def path(state: str) -> str:
    return f"/v1/me/{state.replace('_', '-')}-jobs"


def put(env: NotifyEnv, headers: Headers, state: str, job_id: str) -> None:
    response = env.client.put(f"{path(state)}/{job_id}", headers=headers)
    assert response.status_code == (204 if state == VIEWED else 200), response.text
    if state != VIEWED:
        assert response.json() == {state: True}


def clear(env: NotifyEnv, headers: Headers, state: str, job_id: str) -> None:
    assert env.client.delete(f"{path(state)}/{job_id}", headers=headers).status_code == 204


def page(env: NotifyEnv, headers: Headers, state: str, **params: Any) -> dict[str, Any]:
    response = env.client.get(path(state), headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def states_of(env: NotifyEnv, headers: Headers, job_id: str) -> frozenset[str]:
    """The states of a job, read from the three pages, which must agree on the others."""
    found, told = set(), []
    for state in STATES:
        for item in page(env, headers, state, limit=100)["items"]:
            if item["job_id"] == job_id:
                found.add(state)
                told.append({s for s in STATES if item[s]})
    assert all(t == found for t in told), (found, told)
    return frozenset(found)


def labels(env: NotifyEnv, headers: Headers | None = None) -> dict[str, tuple[Any, Any]]:
    """Job id → its two labels in the search."""
    items = env.client.get("/v1/jobs", headers=headers or {}, params={"limit": 50}).json()["items"]
    return {job["id"]: (job["viewed"], job["not_interested"]) for job in items}


def arrive(env: NotifyEnv, like: str, **values: Any) -> str:
    """A job like another one, imported now from the same board: only listed jobs alert.
    The title fits the profile, or its score would be too low for an alert."""
    values = {"title": f"Engineer, Data Analyst {uuid4()}", **values}
    return arrive_unlisted(env, like, source_of=like, **values)


def queued(env: NotifyEnv, **where: Any) -> set[str]:
    return {str(n.job_id) for n in env.notifications(**where)}


# --- the eight combinations ------------------------------------------------------------------


@pytest.fixture
def eight(env: NotifyEnv) -> tuple[Headers, dict[str, frozenset[str]], dict[str, Any]]:
    """Ada with alerts on, eight new matches, one in each combination of the states."""
    ada = env.subscriber()
    profile = env.client.get("/v1/me/preferences", headers=ada).json()[0]["id"]
    best = recommendations(env, ada)["items"][0]["job"]["id"]
    look(env, ada, profile)
    env.clock.advance(hours=5)
    jobs = {arrive(env, best): states for states in COMBINATIONS}
    recalc(env, ada, profile)
    before = {
        "search": search(env, ada),
        "keyword": search(env, ada, q="data analyst"),
        "matches": [(m["job"]["id"], m["score"]) for m in recommendations(env, ada)["items"]],
        "new": [
            (m["job"]["id"], m["score"])
            for m in new(env, ada, preference_id=profile, limit=20)["items"]
        ],
        "profile": profile,
        "company": env.client.get(f"/v1/jobs/{best}").json()["company"]["id"],
    }
    assert set(jobs) == {job_id for job_id, _ in before["new"]}
    assert set(jobs) <= set(before["search"]) & set(before["keyword"])
    for job_id, states in jobs.items():
        for state in states:
            put(env, ada, state, job_id)
    return ada, jobs, before


def test_lists_scores_order_and_pages(
    env: NotifyEnv, eight: tuple[Headers, dict[str, frozenset[str]], dict[str, Any]]
) -> None:
    ada, jobs, before = eight
    gone = {job_id for job_id, states in jobs.items() if HIDDEN in states}
    assert len(gone) == 4
    # Same order, full pages (``search`` checks them), nothing skipped or repeated.
    assert search(env, ada) == [i for i in before["search"] if i not in gone]
    assert search(env, ada, q="data analyst") == [i for i in before["keyword"] if i not in gone]
    assert search(env) == before["search"]

    matches = [m for m in before["matches"] if m[0] not in gone]
    found: list[tuple[str, int]] = []
    params: dict[str, Any] = {"limit": 3}
    while True:
        part = recommendations(env, ada, **params)
        found += [(m["job"]["id"], m["score"]) for m in part["items"]]
        if not part["next_cursor"]:
            break
        assert len(part["items"]) == 3
        params["cursor"] = part["next_cursor"]
    assert found == matches
    fresh = new(env, ada, preference_id=before["profile"], limit=20)
    assert [(m["job"]["id"], m["score"]) for m in fresh["items"]] == [
        m for m in before["new"] if not jobs[m[0]] & {HIDDEN, UNWANTED}
    ]
    assert fresh["total"] == 2
    # Those not shown above the list are in the list.
    below = recommendations(env, ada, limit=50, without_new=2)["items"]
    assert [m["job"]["id"] for m in below] == [
        i for i, _ in matches if i not in {m["job"]["id"] for m in fresh["items"]}
    ]
    home = recommendations(env, ada, limit=50, wanted=True)["items"]
    unwanted = {job_id for job_id, states in jobs.items() if UNWANTED in states}
    assert [(m["job"]["id"], m["score"]) for m in home] == [
        m for m in matches if m[0] not in unwanted
    ]
    # Calculating again changes no score either.
    recalc(env, ada, before["profile"])
    assert [(m["job"]["id"], m["score"]) for m in recommendations(env, ada)["items"]] == matches

    # Each list says which labels the job has; a hidden one is on no list.
    want = {
        job_id: (VIEWED in states, UNWANTED in states)
        for job_id, states in jobs.items()
        if job_id not in gone
    }
    assert {i: marks for i, marks in labels(env, ada).items() if i in jobs} == want
    for listed in (recommendations(env, ada, limit=50), fresh):
        marks = {m["job"]["id"]: (m["job"]["viewed"], m["job"]["not_interested"])
                 for m in listed["items"]}  # fmt: skip
        assert marks.items() >= {i: want[i] for i in want if i in marks}.items()
        assert set(want) - set(marks) <= (unwanted if listed is fresh else set())
    assert set(labels(env).values()) == {(None, None)}

    # The number of open jobs leaves out only hidden ones.
    company = f"/v1/companies/{before['company']}"
    everyone = env.client.get(company).json()["open_jobs"]
    assert env.client.get(company, headers=ada).json()["open_jobs"] == everyone - 4


def test_the_three_pages_and_the_single_states(
    env: NotifyEnv, eight: tuple[Headers, dict[str, frozenset[str]], dict[str, Any]]
) -> None:
    ada, jobs, _ = eight
    for state in STATES:
        listed = page(env, ada, state)
        assert listed["total"] == 4
        assert {i["job_id"] for i in listed["items"]} == {
            job_id for job_id, states in jobs.items() if state in states
        }
    for job_id, states in jobs.items():
        assert states_of(env, ada, job_id) == states
        for state in (HIDDEN, UNWANTED):
            answer = env.client.get(f"{path(state)}/{job_id}", headers=ada).json()
            assert answer == {state: state in states}


def test_alerts(
    env: NotifyEnv, eight: tuple[Headers, dict[str, frozenset[str]], dict[str, Any]]
) -> None:
    ada, jobs, _ = eight
    env.generate()
    assert queued(env) & set(jobs) == {
        job_id for job_id, states in jobs.items() if not states & {HIDDEN, UNWANTED}
    }
    assert {jobs[i] for i in queued(env) & set(jobs)} == {frozenset(), frozenset({VIEWED})}


@pytest.mark.parametrize("states", COMBINATIONS, ids=name)
def test_bot_saved_search_and_queued_alerts(env: NotifyEnv, states: frozenset[str]) -> None:
    ada = env.subscriber()
    bob = linked_user(env, "bob@example.com", 1002)
    profile = env.client.get("/v1/me/preferences", headers=ada).json()[0]["id"]
    best = recommendations(env, ada)["items"][0]["job"]["id"]
    env.clock.advance(minutes=5)
    job_id = arrive(env, best, title="Zebra Engineer")
    recalc(env, ada, profile)
    created = env.client.post(
        "/v1/me/saved-searches", headers=bob, json={"name": "Z", "query": {"q": "zebra engineer"}}
    )
    assert created.status_code == 201
    backdate(env)
    # Queued for Ada before she marks it; Bob marks it before anything is queued.
    with env.factory() as session, session.begin():
        env_ada = env.user_id("ada@example.com")
        session.execute(text("UPDATE user_notification_settings SET enabled = (user_id = :u)"),
                        {"u": env_ada})  # fmt: skip
    env.generate()
    assert job_id in queued(env, user_id=env_ada)
    for headers in (ada, bob):
        for state in states:
            put(env, headers, state, job_id)

    env.telegram.sent.clear()
    for command in ("/recommendations", "/jobs zebra engineer"):
        env.message(command)
        lines = [x for x in env.telegram.texts()[-1].split("\n") if "Zebra Engineer" in x]
        if HIDDEN in states or (UNWANTED in states and command == "/recommendations"):
            assert lines == []
        else:
            (line,) = lines
            assert ("· Viewed" in line) == (VIEWED in states)
            assert ("· Not interested" in line) == (UNWANTED in states)

    with env.factory() as session, session.begin():
        session.execute(text("UPDATE user_notification_settings SET enabled = true"))
    env.generate()
    silent = bool(states & {HIDDEN, UNWANTED})
    bob_id = env.user_id("bob@example.com")
    assert (job_id in queued(env, user_id=bob_id, kind="saved_search")) == (not silent)
    env.deliver()
    (mine,) = [n for n in env.notifications(user_id=env_ada) if str(n.job_id) == job_id]
    if silent:
        assert mine.status == "cancelled"
        assert mine.status_reason == ("job_hidden" if HIDDEN in states else "job_not_interested")
    else:
        assert mine.status == "sent"


@pytest.mark.parametrize("states", COMBINATIONS, ids=name)
def test_setting_and_clearing_one_state_leaves_the_other_two(
    env: NotifyEnv, states: frozenset[str]
) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    everything = search(env)
    target, other = everything[0], everything[2]
    for state in STATES:
        put(env, ada, state, other)
    for state in states:
        put(env, ada, state, target)
    for state in STATES:
        now = states
        steps = [(put, now | {state}), (clear, now - {state})]
        # First the change, then its undo, whichever way round this combination has it.
        for act, expected in steps[::-1] if state in states else steps:
            for _ in range(2):  # doing it twice is doing it once
                act(env, ada, state, target)
                assert states_of(env, ada, target) == expected
        assert states_of(env, ada, target) == states
        assert (target in search(env, ada)) == (HIDDEN not in states)
    assert states_of(env, ada, other) == frozenset(STATES)
    assert states_of(env, bob, target) == frozenset()
    assert search(env, bob) == everything


@pytest.mark.parametrize("state", STATES)
def test_clearing_a_whole_page_leaves_the_other_two(env: NotifyEnv, state: str) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    chosen = search(env)[:3]
    for headers in (ada, bob):
        for each in STATES:
            for job_id in chosen:
                put(env, headers, each, job_id)
    assert env.client.delete(path(state), headers=ada).status_code == 204
    left = frozenset(STATES) - {state}
    assert [states_of(env, ada, i) for i in chosen] == [left] * 3
    assert [states_of(env, bob, i) for i in chosen] == [frozenset(STATES)] * 3


# --- alerts after a change of mind -------------------------------------------------------------


def test_clearing_makes_later_changes_alert_again(env: NotifyEnv) -> None:
    ada, first = devops_subscriber(env)
    job_id = str(first.job_id)
    env.clock.advance(hours=1)
    change_job(env, first.job_id, closes_at=env.clock() + timedelta(days=30))
    rescore(env, ada)
    put(env, ada, UNWANTED, job_id)
    assert env.generate().created == 0
    clear(env, ada, UNWANTED, job_id)
    assert env.generate().by_kind == {"job_updated": 1}


def test_clearing_sends_no_backlog(env: NotifyEnv) -> None:
    """What arrived while the marks were there and is no longer new stays unsent."""
    ada = env.subscriber()
    created = env.client.post(
        "/v1/me/saved-searches", headers=ada, json={"name": "D", "query": {"q": "data analyst"}}
    )
    assert created.status_code == 201
    profile = env.client.get("/v1/me/preferences", headers=ada).json()[0]["id"]
    best = recommendations(env, ada)["items"][0]["job"]["id"]
    env.generate()
    env.clock.advance(minutes=5)
    old = [arrive(env, best) for _ in range(4)]
    recalc(env, ada, profile)
    for job_id in old:
        put(env, ada, UNWANTED, job_id)
    env.generate()
    env.clock.advance(hours=30)
    assert env.client.delete(path(UNWANTED), headers=ada).status_code == 204
    fresh = arrive(env, best)
    recalc(env, ada, profile)
    env.generate()
    assert queued(env) & {*old, fresh} == {fresh}


# --- copies and imports ------------------------------------------------------------------------


def test_a_copy_on_another_board_has_the_label_and_no_alert(env: NotifyEnv) -> None:
    ada = linked_user(env)
    a, b = by_external(env, "A-1002"), by_external(env, "B-80")
    created = env.client.post(
        "/v1/me/saved-searches", headers=ada, json={"name": "D", "query": {"q": "data analyst"}}
    )
    assert created.status_code == 201
    backdate(env)
    put(env, ada, UNWANTED, a)
    everyone = search(env)
    assert search(env, ada) == everyone
    marked = labels(env, ada)
    assert (marked[a], marked[b]) == ((False, True), (False, True))
    assert sum(unwanted for _, unwanted in marked.values()) == 2
    assert page(env, ada, UNWANTED)["total"] == 1
    env.generate()
    assert queued(env) == set()
    # Taking it back from the copy's page takes it off both.
    clear(env, ada, UNWANTED, b)
    assert not any(unwanted for _, unwanted in labels(env, ada).values())
    assert page(env, ada, UNWANTED)["total"] == 0


def test_an_operators_distinct_decision_is_respected(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    a, b = by_external(env, "A-1002"), by_external(env, "B-80")
    with env.factory() as session, session.begin():
        dup.detect(session, now=env.clock(), changed_since=None)
        session.execute(update(JobDuplicateCandidate).values(status="distinct"))
    put(env, ada, UNWANTED, a)
    assert (labels(env, ada)[a][1], labels(env, ada)[b][1]) == (True, False)


def test_merging_copies_keeps_every_state(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    pair = (by_external(env, "A-1002"), by_external(env, "B-80"))
    words = " ".join(f"word{i}" for i in range(80))
    for job_id in pair:
        change(env, job_id, description=words, published_at=env.clock())
        for state in (VIEWED, UNWANTED):
            put(env, ada, state, job_id)
    assert dup.sweep(env.factory, now=env.clock(), changed_since=None)["merged"] == 1
    with env.factory() as session, session.begin():
        canonical = str(session.scalar(select(JobDuplicateCandidate.canonical_job_id)))
        # Only the merge links them now, not the title.
        session.execute(delete(NotInterestedJob).where(NotInterestedJob.job_id == UUID(canonical)))
        session.execute(update(Job).where(Job.id == UUID(canonical)).values(title="Renamed"))
    assert labels(env, ada)[canonical] == (True, True)
    clear(env, ada, UNWANTED, canonical)
    assert labels(env, ada)[canonical] == (True, False)
    assert page(env, ada, UNWANTED)["total"] == 0


def test_the_state_survives_imports_and_a_new_posting(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    target = by_external(env, "A-1002")
    put(env, ada, UNWANTED, target)
    env.clock.advance(hours=6)
    ingest(env.factory, "fixture_board_a", at=env.clock())
    assert labels(env, ada)[target] == (False, True)
    # Closed and posted again by the same source under a new id.
    change(env, target, status="closed", closed_at=env.clock())
    again = clone(
        env, target, source_of=target, status="open", closed_at=None, first_seen_at=env.clock()
    )
    assert labels(env, ada)[again] == (False, True)
    # The catalogue drops the job; the mark did not keep it there.
    with env.factory() as session, session.begin():
        session.execute(delete(Job).where(Job.id == UUID(target)))
    assert labels(env, ada)[again] == (False, True)
    (item,) = page(env, ada, UNWANTED)["items"]
    assert (item["job_id"], item["available"]) == (target, False)
    assert "Data Analyst" in item["title"]


# --- the account ------------------------------------------------------------------------------


def test_states_belong_to_one_user_and_survive_signing_in_again(env: NotifyEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    target = search(env)[0]
    for state in (VIEWED, UNWANTED):
        put(env, ada, state, target)
        clear(env, bob, state, target)  # no effect on Ada
    token = env.login("ada@example.com").json()["access_token"]
    assert labels(env, {"Authorization": f"Bearer {token}"})[target] == (True, True)
    assert labels(env, bob)[target] == (False, False)
    assert labels(env)[target] == (None, None)
    public = env.client.get(f"/v1/jobs/{target}", headers=ada).json()
    assert (public["viewed"], public["not_interested"]) == (None, None)
    for method in ("GET", "PUT", "DELETE"):
        assert env.client.request(method, f"{path(UNWANTED)}/{target}").status_code == 401
    assert env.client.get(path(UNWANTED)).status_code == 401
    missing = "00000000-0000-4000-8000-000000000000"
    assert env.client.put(f"{path(UNWANTED)}/{missing}", headers=ada).status_code == 404


def test_saved_jobs_and_applications_are_not_touched(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    target = search(env)[0]
    env.client.put(f"/v1/me/saved-jobs/{target}", headers=ada)
    made = env.client.post("/v1/me/applications", headers=ada, json={"job_id": target})
    assert made.status_code == 201, made.text
    before = env.client.get("/v1/me/applications", headers=ada).json()
    for act in (put, clear):
        for state in STATES:
            act(env, ada, state, target)
            (saved,) = env.client.get("/v1/me/saved-jobs", headers=ada).json()["items"]
            assert saved["job"]["id"] == target
            assert env.client.get("/v1/me/applications", headers=ada).json() == before
        assert saved["job"]["not_interested"] is (act is put)


def test_the_page_is_newest_first_in_full_pages(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    chosen = [i for i in search(env) if i != by_external(env, "B-80")][:5]
    for job_id in [*chosen, chosen[0]]:  # the first one twice: it keeps the first time
        env.clock.advance(seconds=1)
        put(env, ada, UNWANTED, job_id)
    found: list[str] = []
    params: dict[str, Any] = {"limit": 2}
    while True:
        part = page(env, ada, UNWANTED, **params)
        assert part["total"] == 5
        found += [item["job_id"] for item in part["items"]]
        if not part["next_cursor"]:
            break
        assert len(part["items"]) == 2
        params["cursor"] = part["next_cursor"]
    assert found == chosen[::-1]
    # A cursor of another list is refused.
    put(env, ada, HIDDEN, chosen[0])
    put(env, ada, HIDDEN, chosen[1])
    foreign = page(env, ada, HIDDEN, limit=1)["next_cursor"]
    for cursor in (foreign, "garbage"):
        bad = env.client.get(path(UNWANTED), headers=ada, params={"cursor": cursor})
        assert bad.status_code == 422


def test_export_and_account_deletion_cover_the_state(env: NotifyEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    target = by_external(env, "A-1002")
    put(env, ada, UNWANTED, target)
    put(env, bob, UNWANTED, target)
    export = env.client.get("/v1/me/export", headers=ada).json()
    (row,) = export["not_interested_jobs"]
    assert export["hidden_jobs"] == export["viewed_jobs"] == []
    assert row["job_id"] == target and row["title"] and row["not_interested_at"]
    assert "title_key" not in row and "source_ids" not in row
    gone = env.client.request("DELETE", "/v1/me", headers=ada, json={"password": PASSWORD})
    assert gone.status_code == 204
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(NotInterestedJob)) == 1


# --- speed --------------------------------------------------------------------------------------


def test_alerts_look_copies_up_through_the_index(env: NotifyEnv) -> None:
    """Otherwise PostgreSQL works out the title of every job there is, for each mark."""
    ada = env.user("ada@example.com")
    target = search(env)[0]
    for state in (HIDDEN, UNWANTED):
        put(env, ada, state, target)
    with env.factory() as session:
        fill_catalogue(session, target)
        user_id = session.scalar(select(NotInterestedJob.user_id))
        plan = "\n".join(
            session.scalars(text("EXPLAIN " + SILENCED_JOBS).bindparams(user_ids=[user_id]))
        )
    assert plan.count("ix_jobs_company_title_key on jobs") == 2
    assert "Seq Scan on jobs" not in plan

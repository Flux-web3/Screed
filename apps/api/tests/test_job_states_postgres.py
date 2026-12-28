"""Viewed and Hidden: two marks that never touch each other.

* Viewed: stays in every list, keeps its score, still alerts.
* Hidden: leaves the lists and gets no alerts; its own page and the page
  "Viewed jobs" still have it. This is undone with "Show again".
"""

from __future__ import annotations

from datetime import timedelta
from itertools import product
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text
from test_accounts_postgres import PASSWORD
from test_hidden_jobs_postgres import search
from test_match_visits_postgres import arrive as arrive_unlisted
from test_match_visits_postgres import look, new
from test_matching_postgres import recalc, recommendations
from test_notifications_postgres import NotifyEnv, change_job, devops_subscriber, rescore
from test_notifications_postgres import env as notify_env
from test_saved_searches_postgres import backdate, linked_user

pytestmark = pytest.mark.postgres

env = pytest.fixture(name="env")(notify_env.__wrapped__)

Headers = dict[str, str]

VIEWED, HIDDEN = STATES = ("viewed", "hidden")
#: Every combination, from neither to both.
COMBINATIONS = [
    frozenset(s for s, on in zip(STATES, flags, strict=True) if on)
    for flags in product((False, True), repeat=2)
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
    """The states of a job, read from both pages, which must agree on the other."""
    found, told = set(), []
    for state in STATES:
        for item in page(env, headers, state, limit=100)["items"]:
            if item["job_id"] == job_id:
                found.add(state)
                told.append({s for s in STATES if item[s]})
    assert all(t == found for t in told), (found, told)
    return frozenset(found)


def labels(env: NotifyEnv, headers: Headers | None = None) -> dict[str, Any]:
    """Job id → its label in the search."""
    items = env.client.get("/v1/jobs", headers=headers or {}, params={"limit": 50}).json()["items"]
    assert all("not_interested" not in job for job in items)
    return {job["id"]: job["viewed"] for job in items}


def arrive(env: NotifyEnv, like: str, **values: Any) -> str:
    """A job like another one, imported now from the same board: only listed jobs alert.
    The title fits the profile, or its score would be too low for an alert."""
    values = {"title": f"Engineer, Data Analyst {uuid4()}", **values}
    return arrive_unlisted(env, like, source_of=like, **values)


def queued(env: NotifyEnv, **where: Any) -> set[str]:
    return {str(n.job_id) for n in env.notifications(**where)}


# --- the four combinations ------------------------------------------------------------------


@pytest.fixture
def four(env: NotifyEnv) -> tuple[Headers, dict[str, frozenset[str]], dict[str, Any]]:
    """Ada with alerts on, four new matches, one in each combination of the states."""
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
    env: NotifyEnv, four: tuple[Headers, dict[str, frozenset[str]], dict[str, Any]]
) -> None:
    ada, jobs, before = four
    gone = {job_id for job_id, states in jobs.items() if HIDDEN in states}
    assert len(gone) == 2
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
        m for m in before["new"] if m[0] not in gone
    ]
    assert fresh["total"] == 2
    # Calculating again changes no score either.
    recalc(env, ada, before["profile"])
    assert [(m["job"]["id"], m["score"]) for m in recommendations(env, ada)["items"]] == matches

    # Each list says whether the job was viewed; a hidden one is on no list.
    want = {job_id: VIEWED in states for job_id, states in jobs.items() if job_id not in gone}
    assert {i: marks for i, marks in labels(env, ada).items() if i in jobs} == want
    for listed in (recommendations(env, ada, limit=50), fresh):
        marks = {m["job"]["id"]: m["job"]["viewed"] for m in listed["items"]}
        assert {i: m for i, m in marks.items() if i in jobs} == want
    assert set(labels(env).values()) == {None}

    # The number of open jobs leaves out only hidden ones.
    company = f"/v1/companies/{before['company']}"
    everyone = env.client.get(company).json()["open_jobs"]
    assert env.client.get(company, headers=ada).json()["open_jobs"] == everyone - 2


def test_both_pages_and_the_single_state(
    env: NotifyEnv, four: tuple[Headers, dict[str, frozenset[str]], dict[str, Any]]
) -> None:
    ada, jobs, _ = four
    for state in STATES:
        listed = page(env, ada, state)
        assert listed["total"] == 2
        assert {i["job_id"] for i in listed["items"]} == {
            job_id for job_id, states in jobs.items() if state in states
        }
    for job_id, states in jobs.items():
        assert states_of(env, ada, job_id) == states
        answer = env.client.get(f"{path(HIDDEN)}/{job_id}", headers=ada).json()
        assert answer == {HIDDEN: HIDDEN in states}


def test_alerts(
    env: NotifyEnv, four: tuple[Headers, dict[str, frozenset[str]], dict[str, Any]]
) -> None:
    ada, jobs, _ = four
    env.generate()
    assert queued(env) & set(jobs) == {
        job_id for job_id, states in jobs.items() if HIDDEN not in states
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
        if HIDDEN in states:
            assert lines == []
        else:
            (line,) = lines
            assert ("· Viewed" in line) == (VIEWED in states)
            assert "interested" not in line

    with env.factory() as session, session.begin():
        session.execute(text("UPDATE user_notification_settings SET enabled = true"))
    env.generate()
    silent = HIDDEN in states
    bob_id = env.user_id("bob@example.com")
    assert (job_id in queued(env, user_id=bob_id, kind="saved_search")) == (not silent)
    env.deliver()
    (mine,) = [n for n in env.notifications(user_id=env_ada) if str(n.job_id) == job_id]
    if silent:
        assert mine.status == "cancelled"
        assert mine.status_reason == "job_hidden"
    else:
        assert mine.status == "sent"


@pytest.mark.parametrize("states", COMBINATIONS, ids=name)
def test_setting_and_clearing_one_state_leaves_the_other(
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
def test_clearing_a_whole_page_leaves_the_other(env: NotifyEnv, state: str) -> None:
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
    put(env, ada, HIDDEN, job_id)
    assert env.generate().created == 0
    clear(env, ada, HIDDEN, job_id)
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
        put(env, ada, HIDDEN, job_id)
    env.generate()
    env.clock.advance(hours=30)
    assert env.client.delete(path(HIDDEN), headers=ada).status_code == 204
    fresh = arrive(env, best)
    recalc(env, ada, profile)
    env.generate()
    assert queued(env) & {*old, fresh} == {fresh}


# --- the account ------------------------------------------------------------------------------


def test_states_belong_to_one_user_and_survive_signing_in_again(env: NotifyEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    target = search(env)[0]
    put(env, ada, VIEWED, target)
    clear(env, bob, VIEWED, target)  # no effect on Ada
    token = env.login("ada@example.com").json()["access_token"]
    assert labels(env, {"Authorization": f"Bearer {token}"})[target] is True
    assert labels(env, bob)[target] is False
    assert labels(env)[target] is None
    public = env.client.get(f"/v1/jobs/{target}", headers=ada).json()
    assert public["viewed"] is None
    for method in ("GET", "PUT", "DELETE"):
        assert env.client.request(method, f"{path(HIDDEN)}/{target}").status_code == 401
    assert env.client.get(path(HIDDEN)).status_code == 401
    missing = "00000000-0000-4000-8000-000000000000"
    assert env.client.put(f"{path(HIDDEN)}/{missing}", headers=ada).status_code == 404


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
        assert saved["job"]["viewed"] is (act is put)


def test_nothing_of_not_interested_is_left_but_its_table(env: NotifyEnv) -> None:
    """D-165: no route, no field. Rows of the old table hide nothing and stop no alert."""
    ada = env.subscriber()
    listed = search(env, ada)
    target = listed[0]
    for method in ("GET", "PUT", "DELETE"):
        for url in ("/v1/me/not-interested-jobs", f"/v1/me/not-interested-jobs/{target}"):
            assert env.client.request(method, url, headers=ada).status_code == 404
    spec = env.client.app.openapi()  # type: ignore[attr-defined]
    assert "interested" not in str(spec).lower()

    every_match = [m["job"]["id"] for m in recommendations(env, ada, limit=50)["items"]]
    with env.factory() as session, session.begin():
        session.execute(
            text(
                """
                INSERT INTO not_interested_jobs (
                    user_id, job_id, title, title_key, source_ids, not_interested_at
                )
                SELECT :user_id, id, title, title, '[]', now() FROM jobs
                """
            ),
            {"user_id": env.user_id("ada@example.com")},
        )
    assert search(env, ada) == listed
    assert [m["job"]["id"] for m in recommendations(env, ada, limit=50)["items"]] == every_match
    assert page(env, ada, HIDDEN)["total"] == 0
    env.generate()
    assert queued(env)
    # Deleting the account still deletes them.
    gone = env.client.request("DELETE", "/v1/me", headers=ada, json={"password": PASSWORD})
    assert gone.status_code == 204
    with env.factory() as session:
        assert session.scalar(text("SELECT count(*) FROM not_interested_jobs")) == 0

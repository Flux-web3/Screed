"""Viewed jobs: an opened job stays in every list, marked, and is on the "Viewed" page."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, update
from test_accounts_postgres import PASSWORD
from test_hidden_jobs_postgres import by_external, hide, listed, search, show
from test_matching_postgres import create_profile, recalc, recommendations
from test_notifications_postgres import BROAD, NotifyEnv
from test_notifications_postgres import env as notify_env

from screed_api.models import Job, JobMatch, ViewedJob

pytestmark = pytest.mark.postgres

env = pytest.fixture(name="env")(notify_env.__wrapped__)

Headers = dict[str, str]


def view(env: NotifyEnv, headers: Headers, job_id: str) -> None:
    response = env.client.put(f"/v1/me/viewed-jobs/{job_id}", headers=headers)
    assert response.status_code == 204, response.text


def unview(env: NotifyEnv, headers: Headers, job_id: str) -> None:
    assert env.client.delete(f"/v1/me/viewed-jobs/{job_id}", headers=headers).status_code == 204


def viewed(env: NotifyEnv, headers: Headers, **params: Any) -> dict[str, Any]:
    response = env.client.get("/v1/me/viewed-jobs", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def labels(env: NotifyEnv, headers: Headers | None = None, **params: Any) -> dict[str, Any]:
    """Job id → ``viewed`` for one page of the search."""
    response = env.client.get("/v1/jobs", headers=headers or {}, params={"limit": 50, **params})
    assert response.status_code == 200, response.text
    return {item["id"]: item["viewed"] for item in response.json()["items"]}


def test_an_opened_job_stays_in_the_search_marked_for_that_user_only(env: NotifyEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    everything = search(env)
    target = everything[1]
    # Reading a job is not opening it: pages are loaded ahead of time.
    assert env.client.get(f"/v1/jobs/{target}", headers=ada).status_code == 200
    assert set(labels(env, ada).values()) == {False}
    view(env, ada, target)
    view(env, ada, target)
    assert search(env, ada) == search(env, bob) == search(env) == everything
    assert labels(env, ada) == {i: i == target for i in everything}
    assert set(labels(env, bob).values()) == {False}
    # Nothing personal in what a visitor gets, in the list or on the page.
    assert set(labels(env).values()) == {None}
    assert env.client.get(f"/v1/jobs/{target}", headers=ada).json()["viewed"] is None
    (item,) = viewed(env, ada)["items"]
    assert item["job_id"] == target and item["title"] and item["available"]
    assert viewed(env, bob)["total"] == listed(env, ada)["total"] == 0

    unview(env, bob, target)  # no effect on Ada
    assert viewed(env, ada)["total"] == 1
    unview(env, ada, target)
    unview(env, ada, target)
    assert viewed(env, ada)["total"] == 0
    assert set(labels(env, ada).values()) == {False}
    assert search(env, ada) == everything


def test_pages_and_filters_are_the_same_after_opening(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")

    def pages(**filters: Any) -> list[list[str]]:
        found, cursor = [], None
        while True:
            params = {"limit": 2, **filters, **({"cursor": cursor} if cursor else {})}
            page = env.client.get("/v1/jobs", headers=ada, params=params).json()
            found.append([item["id"] for item in page["items"]])
            cursor = page["next_cursor"]
            if not cursor:
                return found

    before, remote = pages(), pages(work_mode="remote")
    for job_id in (before[0][0], before[1][1]):
        view(env, ada, job_id)
    assert pages() == before and pages(work_mode="remote") == remote


def test_the_mark_is_there_after_signing_in_again(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    target = search(env)[0]
    view(env, ada, target)
    assert env.client.post("/v1/auth/logout", headers=ada).status_code == 204
    assert env.client.get("/v1/me/viewed-jobs", headers=ada).status_code == 401
    again = env.client.post(
        "/v1/auth/login", json={"email": "ada@example.com", "password": PASSWORD}
    )
    assert again.status_code == 200, again.text
    ada = {"Authorization": f"Bearer {again.json()['access_token']}"}
    assert labels(env, ada)[target] is True
    assert viewed(env, ada)["total"] == 1


def test_only_a_signed_in_user_can_record_an_existing_job(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    assert env.client.put(f"/v1/me/viewed-jobs/{uuid4()}", headers=ada).status_code == 404
    target = search(env)[0]
    assert env.client.put(f"/v1/me/viewed-jobs/{target}").status_code == 401
    assert env.client.get("/v1/me/viewed-jobs").status_code == 401
    assert viewed(env, ada)["items"] == []


def test_matches_scores_and_counts_do_not_change(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    profile = create_profile(env, ada, BROAD)["id"]
    shown = recalc(env, ada, profile)["shown"]

    def scores() -> list[tuple[str, int]]:
        return [(m["job"]["id"], m["score"]) for m in recommendations(env, ada)["items"]]

    before = scores()
    target = before[0][0]
    company = env.client.get(f"/v1/jobs/{target}").json()["company"]["id"]
    path = f"/v1/companies/{company}"
    public = env.client.get(path).json()["open_jobs"]
    places = env.client.get("/v1/me/recommendations/places", headers=ada).json()
    view(env, ada, target)
    assert scores() == before
    assert recalc(env, ada, profile)["shown"] == shown == len(before)
    assert scores() == before
    assert env.client.get("/v1/me/recommendations/places", headers=ada).json() == places
    assert env.client.get(path, headers=ada).json()["open_jobs"] == public
    marks = {m["job"]["id"]: m["job"]["viewed"] for m in recommendations(env, ada)["items"]}
    assert marks == {job_id: job_id == target for job_id, _ in before}
    one = env.client.get(f"/v1/me/matches/{target}", headers=ada).json()
    assert one["job"]["viewed"] is True


def test_opening_a_job_in_the_bot_counts_and_its_lists_mark_it(env: NotifyEnv) -> None:
    ada = env.subscriber()
    best = recommendations(env, ada)["items"][0]["job"]
    with env.factory() as session, session.begin():
        # The bot shows five, the latest first: without this the ids decide which.
        session.execute(
            update(JobMatch)
            .where(JobMatch.job_id == UUID(best["id"]))
            .values(first_matched_at=JobMatch.first_matched_at + timedelta(minutes=1))
        )
    env.message("/recommendations")
    assert best["title"] in env.telegram.texts()[-1]
    assert "Viewed" not in env.telegram.texts()[-1]
    env.callback(f"job:{best['id']}")
    assert best["title"] in env.telegram.texts()[-1]
    assert [i["job_id"] for i in viewed(env, ada)["items"]] == [best["id"]]
    for command in ("/recommendations", "/top"):
        env.message(command)
        (line,) = [x for x in env.telegram.texts()[-1].split("\n") if best["title"] in x]
        assert line.endswith("· Viewed")
        assert env.telegram.texts()[-1].count("Viewed") == 1
    assert labels(env, ada)[best["id"]] is True


def test_alerts_do_not_depend_on_what_was_opened(env: NotifyEnv) -> None:
    ada = env.subscriber()
    target = recommendations(env, ada, min_score=60)["items"][0]["job"]["id"]
    view(env, ada, target)
    env.generate()
    assert target in {str(n.job_id) for n in env.notifications()}


def test_saved_and_applied_jobs_stay_in_those_lists(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    target = search(env)[0]
    env.client.put(f"/v1/me/saved-jobs/{target}", headers=ada)
    made = env.client.post("/v1/me/applications", headers=ada, json={"job_id": target})
    assert made.status_code == 201, made.text
    view(env, ada, target)
    saved = env.client.get("/v1/me/saved-jobs", headers=ada).json()["items"]
    assert [(s["job"]["id"], s["job"]["viewed"]) for s in saved] == [(target, True)]
    applications = env.client.get("/v1/me/applications", headers=ada).json()["items"]
    assert [a["job_id"] for a in applications] == [target]


def test_only_the_job_opened_or_the_one_it_was_merged_into_is_marked(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    a, b = by_external(env, "A-1002"), by_external(env, "B-80")
    view(env, ada, a)
    # A copy on another board is an advert the user has not opened.
    assert (labels(env, ada)[a], labels(env, ada)[b]) == (True, False)
    with env.factory() as session, session.begin():
        session.execute(
            update(Job)
            .where(Job.id == UUID(a))
            .values(duplicate_of_job_id=UUID(b), status="closed", closed_reason="duplicate")
        )
    now = labels(env, ada)
    assert a not in now and now[b] is True
    unview(env, ada, b)
    assert labels(env, ada)[b] is False
    assert viewed(env, ada)["total"] == 0


def test_viewed_and_hidden_do_not_touch_each_other(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    target = search(env)[0]
    view(env, ada, target)
    assert target in search(env, ada) and listed(env, ada)["total"] == 0
    hide(env, ada, target)
    assert target not in search(env, ada)
    assert viewed(env, ada)["total"] == listed(env, ada)["total"] == 1
    # Unviewing does not bring a hidden job back, and showing it again does not unview it.
    unview(env, ada, target)
    assert listed(env, ada)["total"] == 1 and target not in search(env, ada)
    view(env, ada, target)
    show(env, ada, target)
    assert labels(env, ada)[target] is True and viewed(env, ada)["total"] == 1


def test_the_list_has_the_last_opened_first_pages_and_empties(env: NotifyEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    everything = search(env)
    chosen = [i for i in everything if i != by_external(env, "B-80")][:5]
    for job_id in [*chosen, chosen[0]]:  # the first one twice
        env.clock.advance(seconds=1)
        view(env, ada, job_id)
    view(env, bob, chosen[0])
    found: list[str] = []
    params: dict[str, Any] = {"limit": 2}
    while True:
        page = viewed(env, ada, **params)
        assert page["total"] == 5
        found += [item["job_id"] for item in page["items"]]
        if not page["next_cursor"]:
            break
        params["cursor"] = page["next_cursor"]
    assert found == [chosen[0], *chosen[:0:-1]]
    bad = env.client.get("/v1/me/viewed-jobs", headers=ada, params={"cursor": "garbage"})
    assert bad.status_code == 422
    assert env.client.delete("/v1/me/viewed-jobs", headers=ada).status_code == 204
    assert viewed(env, ada)["total"] == 0
    assert search(env, ada) == everything
    assert viewed(env, bob)["total"] == 1


def test_export_and_account_deletion_cover_viewed_jobs(env: NotifyEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    target = by_external(env, "A-1002")
    view(env, ada, target)
    view(env, bob, target)
    (row,) = env.client.get("/v1/me/export", headers=ada).json()["viewed_jobs"]
    assert row["job_id"] == target and row["title"] and row["viewed_at"]
    assert "title_key" not in row and "source_ids" not in row
    gone = env.client.request("DELETE", "/v1/me", headers=ada, json={"password": PASSWORD})
    assert gone.status_code == 204
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(ViewedJob)) == 1

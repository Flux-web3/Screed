"""Viewed jobs: an opened job leaves the lists of that user and is on the "Viewed" page."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text, update
from test_accounts_postgres import PASSWORD
from test_hidden_jobs_postgres import by_external, hide, listed, search, show
from test_matching_postgres import create_profile, recalc, recommendations
from test_notifications_postgres import BROAD, NotifyEnv
from test_notifications_postgres import env as notify_env

from screed_api.catalogue.viewed import _VIEWED_JOBS
from screed_api.models import JobMatch, ViewedJob

pytestmark = pytest.mark.postgres

env = pytest.fixture(name="env")(notify_env.__wrapped__)

Headers = dict[str, str]


def view(env: NotifyEnv, headers: Headers, job_id: str) -> None:
    response = env.client.put(f"/v1/me/viewed-jobs/{job_id}", headers=headers)
    assert response.status_code == 204, response.text


def put_back(env: NotifyEnv, headers: Headers, job_id: str) -> None:
    assert env.client.delete(f"/v1/me/viewed-jobs/{job_id}", headers=headers).status_code == 204


def viewed(env: NotifyEnv, headers: Headers, **params: Any) -> dict[str, Any]:
    response = env.client.get("/v1/me/viewed-jobs", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_an_opened_job_leaves_the_search_of_that_user_only(env: NotifyEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    everything = search(env)
    target = everything[1]
    # Reading a job is not opening it: pages are loaded ahead of time.
    assert env.client.get(f"/v1/jobs/{target}", headers=ada).status_code == 200
    assert search(env, ada) == everything
    view(env, ada, target)
    view(env, ada, target)
    assert search(env, ada) == [i for i in everything if i != target]
    assert search(env, bob) == search(env) == everything
    (item,) = viewed(env, ada)["items"]
    assert item["job_id"] == target and item["title"] and item["available"]
    assert viewed(env, bob)["total"] == 0
    # The page itself, and the page of hidden jobs, know nothing of it.
    assert env.client.get(f"/v1/jobs/{target}", headers=ada).status_code == 200
    assert listed(env, ada)["total"] == 0

    put_back(env, bob, target)  # no effect on Ada
    assert viewed(env, ada)["total"] == 1
    put_back(env, ada, target)
    put_back(env, ada, target)
    assert search(env, ada) == everything


def test_only_a_signed_in_user_can_record_an_existing_job(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    assert env.client.put(f"/v1/me/viewed-jobs/{uuid4()}", headers=ada).status_code == 404
    target = search(env)[0]
    assert env.client.put(f"/v1/me/viewed-jobs/{target}").status_code == 401
    assert env.client.get("/v1/me/viewed-jobs").status_code == 401
    assert viewed(env, ada)["items"] == []


def test_matches_and_every_count_agree(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    profile = create_profile(env, ada, BROAD)["id"]
    recalc(env, ada, profile)
    before = [m["job"]["id"] for m in recommendations(env, ada)["items"]]
    company = env.client.get(f"/v1/jobs/{before[0]}").json()["company"]["id"]
    path = f"/v1/companies/{company}"
    public = env.client.get(path).json()["open_jobs"]
    view(env, ada, before[0])
    assert [m["job"]["id"] for m in recommendations(env, ada)["items"]] == before[1:]
    assert recalc(env, ada, profile)["shown"] == len(before) - 1
    assert env.client.get(path, headers=ada).json()["open_jobs"] == public - 1
    assert env.client.get(path).json()["open_jobs"] == public
    # The match of an opened job can still be read on its page.
    assert env.client.get(f"/v1/me/matches/{before[0]}", headers=ada).status_code == 200


def test_opening_a_job_in_the_bot_counts_and_its_lists_leave_it_out(env: NotifyEnv) -> None:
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
    env.callback(f"job:{best['id']}")
    assert best["title"] in env.telegram.texts()[-1]
    assert [i["job_id"] for i in viewed(env, ada)["items"]] == [best["id"]]
    for command in ("/recommendations", "/top"):
        env.message(command)
        assert best["title"] not in env.telegram.texts()[-1]
    assert best["id"] not in search(env, ada)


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
    assert [s["job"]["id"] for s in saved] == [target]
    applications = env.client.get("/v1/me/applications", headers=ada).json()["items"]
    assert [a["job_id"] for a in applications] == [target]


def test_a_copy_on_another_board_goes_and_comes_back_with_it(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    a, b = by_external(env, "A-1002"), by_external(env, "B-80")
    view(env, ada, a)
    assert not {a, b} & set(search(env, ada))
    assert viewed(env, ada)["total"] == 1
    put_back(env, ada, b)
    assert {a, b} <= set(search(env, ada))


def test_a_job_hidden_after_it_was_opened_is_only_among_the_hidden(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    target = search(env)[0]
    view(env, ada, target)
    hide(env, ada, target)
    assert viewed(env, ada) == {"items": [], "next_cursor": None, "limit": 20, "total": 0}
    assert listed(env, ada)["total"] == 1
    show(env, ada, target)
    assert viewed(env, ada)["total"] == 1
    assert target not in search(env, ada)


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


def test_copies_are_looked_up_through_the_index(env: NotifyEnv) -> None:
    """Otherwise PostgreSQL works out the title of every job there is, on every list."""
    ada = env.user("ada@example.com")
    view(env, ada, search(env)[0])
    with env.factory() as session:
        user_id = session.scalar(select(ViewedJob.user_id))
        plan = session.scalars(text("EXPLAIN " + _VIEWED_JOBS).bindparams(user_ids=[user_id])).all()
    assert "Index Scan using ix_jobs_company_title_key on jobs" in "\n".join(plan)

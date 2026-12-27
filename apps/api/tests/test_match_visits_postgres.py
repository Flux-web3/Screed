"""New since the previous visit: what is new, for whom, for how long, and the list below it."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from test_hidden_jobs_postgres import change, clone, hide
from test_matching_postgres import create_profile, recalc, recommendations
from test_notifications_postgres import NotifyEnv
from test_notifications_postgres import env as notify_env

from screed_api.catalogue import duplicates as dup
from screed_api.models import Job, JobDuplicateCandidate, JobMatch, MatchVisit

pytestmark = pytest.mark.postgres

env = pytest.fixture(name="env")(notify_env.__wrapped__)

Headers = dict[str, str]


def new(env: NotifyEnv, headers: Headers, **params: Any) -> dict[str, Any]:
    response = env.client.get("/v1/me/recommendations/new", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def ids(page: dict[str, Any]) -> list[str]:
    return [match["job"]["id"] for match in page["items"]]


def look(env: NotifyEnv, headers: Headers, profile: str) -> dict[str, Any]:
    """Open the matches the way the page does: read them, then say they are on the screen."""
    page = new(env, headers, preference_id=profile)
    say(env, headers, profile, seen_through=page["seen_through"])
    return page


def say(env: NotifyEnv, headers: Headers, profile: str, **body: Any) -> None:
    body = {"preference_id": profile, **body}
    response = env.client.post("/v1/me/matches/visit", headers=headers, json=body)
    assert response.status_code == 204, response.text


def arrive(env: NotifyEnv, like: str, **values: Any) -> str:
    """A job like another one, imported now."""
    now = env.clock()
    values = {"title": f"Backend Engineer {uuid4()}", **values}
    return clone(env, like, first_seen_at=now, listed_at=now, content_changed_at=now, **values)


@pytest.fixture
def ada(env: NotifyEnv) -> tuple[Headers, str, str]:
    """Signed in, with calculated matches: headers, profile and best job."""
    headers = env.user("ada@example.com")
    profile = create_profile(env, headers)["id"]
    recalc(env, headers, profile)
    return headers, profile, recommendations(env, headers)["items"][0]["job"]["id"]


def test_a_first_visit_calls_nothing_new(env: NotifyEnv, ada: tuple[Headers, str, str]) -> None:
    headers, profile, best = ada
    everything = recommendations(env, headers)
    page = look(env, headers, profile)
    assert (page["since"], page["total"], page["items"]) == (None, 0, [])
    # Still the first visit when more arrives: there is no earlier one to compare with.
    env.clock.advance(minutes=10)
    arrive(env, best)
    recalc(env, headers, profile)
    assert look(env, headers, profile)["since"] is None
    assert (
        len(recommendations(env, headers, without_new=5)["items"]) == len(everything["items"]) + 1
    )


def test_a_returning_user_sees_what_came_since_and_only_once(
    env: NotifyEnv, ada: tuple[Headers, str, str]
) -> None:
    headers, profile, best = ada
    look(env, headers, profile)
    left = env.clock()
    env.clock.advance(hours=5)
    job = arrive(env, best)
    recalc(env, headers, profile)
    page = look(env, headers, profile)
    assert (ids(page), page["total"]) == ([job], 1)
    assert page["since"].replace("Z", "+00:00") == left.isoformat()
    # The visit goes on: opening a job and coming back keeps the section.
    for _ in range(3):
        env.clock.advance(minutes=20)
        assert ids(look(env, headers, profile)) == [job]
    # The next visit does not call it new again, also when the matches are recalculated.
    env.clock.advance(hours=2)
    recalc(env, headers, profile)
    page = look(env, headers, profile)
    assert (ids(page), page["total"]) == ([], 0) and page["since"] is not None
    assert job in ids(recommendations(env, headers, without_new=5))


def test_reading_alone_is_not_a_visit(env: NotifyEnv, ada: tuple[Headers, str, str]) -> None:
    headers, profile, best = ada
    look(env, headers, profile)
    env.clock.advance(hours=5)
    job = arrive(env, best)
    recalc(env, headers, profile)
    for _ in range(3):  # a page loaded ahead of time, or a preview
        assert ids(new(env, headers)) == [job]
        env.clock.advance(hours=3)


def test_every_device_agrees(env: NotifyEnv, ada: tuple[Headers, str, str]) -> None:
    phone, profile, best = ada
    look(env, phone, profile)
    env.clock.advance(hours=5)
    job = arrive(env, best)
    recalc(env, phone, profile)
    assert ids(look(env, phone, profile)) == [job]
    token = env.login("ada@example.com").json()["access_token"]
    laptop = {"Authorization": f"Bearer {token}"}
    assert laptop != phone
    assert ids(look(env, laptop, profile)) == [job]  # the same visit
    env.clock.advance(hours=1)
    assert ids(look(env, laptop, profile)) == []  # seen on the phone


def test_another_user_has_visits_of_their_own(
    env: NotifyEnv, ada: tuple[Headers, str, str]
) -> None:
    headers, profile, best = ada
    look(env, headers, profile)
    env.clock.advance(hours=5)
    job = arrive(env, best)
    recalc(env, headers, profile)
    bob = env.user("bob@example.com")
    theirs = create_profile(env, bob)["id"]
    recalc(env, bob, theirs)
    assert look(env, bob, theirs)["since"] is None
    assert ids(look(env, headers, profile)) == [job]
    for body in ({"preference_id": profile}, {"preference_id": str(uuid4())}):
        refused = env.client.post("/v1/me/matches/visit", headers=bob, json=body)
        assert refused.status_code == 404
    assert (
        env.client.get(
            "/v1/me/recommendations/new", headers=bob, params={"preference_id": profile}
        ).status_code
        == 404
    )
    for call in (
        env.client.get("/v1/me/recommendations/new"),
        env.client.post("/v1/me/matches/visit", json={"preference_id": profile}),
    ):
        assert call.status_code == 401


def test_the_ranking_below_keeps_its_order_and_its_pages(
    env: NotifyEnv, ada: tuple[Headers, str, str]
) -> None:
    headers, profile, best = ada
    look(env, headers, profile)
    env.clock.advance(hours=5)
    arrived = {arrive(env, best) for _ in range(7)}
    recalc(env, headers, profile)

    page = new(env, headers, limit=3)
    found, total = ids(page), page["total"]
    while page["next_cursor"]:
        page = new(env, headers, limit=3, cursor=page["next_cursor"])
        found += ids(page)
    ranking = ids(recommendations(env, headers, limit=50))
    assert (total, set(found), len(found)) == (7, arrived, 7)
    assert found == [job for job in ranking if job in arrived]  # best first, as in the list

    above = found[:5]
    page = recommendations(env, headers, limit=2, without_new=5)
    below = ids(page)
    while page["next_cursor"]:
        assert len(page["items"]) == 2
        page = recommendations(env, headers, limit=2, without_new=5, cursor=page["next_cursor"])
        below += ids(page)
    assert below == [job for job in ranking if job not in above]
    assert ids(recommendations(env, headers, limit=50)) == ranking  # untouched without asking
    assert (
        env.client.get(
            "/v1/me/recommendations/new", headers=headers, params={"cursor": "nonsense"}
        ).status_code
        == 422
    )


def test_a_job_the_user_dealt_with_is_not_new(
    env: NotifyEnv, ada: tuple[Headers, str, str]
) -> None:
    headers, profile, best = ada
    look(env, headers, profile)
    env.clock.advance(hours=5)
    hidden, saved, applied, closed, left = (arrive(env, best) for _ in range(5))
    recalc(env, headers, profile)
    hide(env, headers, hidden)
    env.client.put(f"/v1/me/saved-jobs/{saved}", headers=headers)
    created = env.client.post("/v1/me/applications", headers=headers, json={"job_id": applied})
    assert created.status_code == 201, created.text
    change(env, closed, status="closed")
    page = new(env, headers)
    assert (ids(page), page["total"]) == ([left], 1)


def test_a_copy_of_a_listed_job_is_not_new(env: NotifyEnv, ada: tuple[Headers, str, str]) -> None:
    headers, profile, best = ada
    look(env, headers, profile)
    env.clock.advance(hours=5)
    copy, first, second = (arrive(env, best) for _ in range(3))
    recalc(env, headers, profile)
    with env.factory() as session, session.begin():
        for one, two in ((best, copy), (first, second)):
            a, b = sorted((UUID(one), UUID(two)))
            session.add(
                JobDuplicateCandidate(
                    job_a_id=a, job_b_id=b, confidence=80, evidence={},
                    detector_version=dup.DETECTOR_VERSION, status="pending", detected_at=env.clock(),
                )
            )  # fmt: skip
    page = new(env, headers)
    assert page["total"] == 1 and ids(page)[0] in (first, second)
    assert copy in ids(recommendations(env, headers, limit=50, without_new=5))
    with env.factory() as session, session.begin():
        for pair in session.scalars(select(JobDuplicateCandidate)):
            pair.status = "distinct"  # an operator says these are different jobs
    assert set(ids(new(env, headers))) == {copy, first, second}


def test_edited_preferences_and_reopened_jobs_are_not_new(
    env: NotifyEnv, ada: tuple[Headers, str, str]
) -> None:
    headers, profile, best = ada
    env.clock.advance(days=1)
    recalc(env, headers, profile)
    look(env, headers, profile)
    before = set(ids(recommendations(env, headers, limit=50)))
    env.clock.advance(hours=5)
    # Reopened: the match is calculated for the first time again.
    with env.factory() as session, session.begin():
        session.query(JobMatch).filter(JobMatch.job_id == UUID(best)).delete()
    wider = {"work_modes": ["remote", "hybrid", "on_site"]}
    edited = env.client.put(
        f"/v1/me/preferences/{profile}", headers=headers, json={"name": "Wide", "criteria": wider}
    )
    assert edited.status_code == 200, edited.text
    recalc(env, headers, profile)
    now = set(ids(recommendations(env, headers, limit=50)))
    assert best in now and now - before  # there are matches the user never had before
    assert new(env, headers)["total"] == 0


def test_a_visit_covers_only_what_was_on_the_screen(
    env: NotifyEnv, ada: tuple[Headers, str, str]
) -> None:
    headers, profile, best = ada
    shown = new(env, headers)["seen_through"]
    env.clock.advance(minutes=1)
    job = arrive(env, best)
    recalc(env, headers, profile)  # between reading the page and reporting it
    say(env, headers, profile, seen_through=shown)
    env.clock.advance(hours=1)
    assert ids(new(env, headers)) == [job]
    # A page further down keeps the visit going and marks nothing as seen.
    say(env, headers, profile)
    env.clock.advance(hours=1)
    assert ids(new(env, headers)) == [job]
    # Nobody can mark the future as seen.
    say(env, headers, profile, seen_through=(env.clock() + timedelta(days=9)).isoformat())
    env.clock.advance(hours=1)
    later = arrive(env, best)
    recalc(env, headers, profile)
    assert ids(new(env, headers)) == [later]
    naive = {"preference_id": profile, "seen_through": "2026-01-01T00:00:00"}
    assert env.client.post("/v1/me/matches/visit", headers=headers, json=naive).status_code == 422


def test_nothing_is_recorded_before_there_are_matches(env: NotifyEnv) -> None:
    headers = env.user("ada@example.com")
    profile = create_profile(env, headers)["id"]
    look(env, headers, profile)
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(MatchVisit)) == 0
        assert session.scalar(select(func.count()).select_from(Job)) > 0


def test_two_devices_at_the_same_moment(env: NotifyEnv, ada: tuple[Headers, str, str]) -> None:
    headers, profile, best = ada
    seen = new(env, headers)["seen_through"]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda _: say(env, headers, profile, seen_through=seen), range(16)))
    env.clock.advance(hours=5)
    job = arrive(env, best)
    recalc(env, headers, profile)
    seen = new(env, headers)["seen_through"]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda _: say(env, headers, profile, seen_through=seen), range(16)))
    assert ids(new(env, headers)) == [job]
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(MatchVisit)) == 1

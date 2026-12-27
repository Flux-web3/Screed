"""One vacancy from the search to the answer: every feature on its way, together.

Each step is tested in detail in its own module. This one shows that they fit: several
roles in a search (D-167), the three levels (D-168), the 30 days (D-165), hidden jobs
(D-166), the shared link and the tracking (D-169) and the reminder (D-170)."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy import update
from test_applications_postgres import APPS, AppEnv, env  # noqa: F401 - env is a fixture
from test_apply_flow_postgres import at, remind, start
from test_matching_postgres import create_profile, recalc, recommendations

from screed_api.models import Job

pytestmark = pytest.mark.postgres


def test_from_the_search_to_the_offer(env: AppEnv) -> None:  # noqa: F811
    client, ada = env.client, env.user("ada@example.com")
    env.link(ada)
    assert env.alerts(ada, timezone="UTC").status_code == 200
    at(env, 12)
    chief, manager, stale = env.jobs(3)
    duties = "You own the product roadmap, the product strategy and the user stories."
    with env.factory() as session, session.begin():
        for job_id, title, text, days in (
            (manager, "Product Manager", "Work.", 1),
            (chief, "Chief of Staff", duties, 2),
            (stale, "Product Manager", "Work.", 31),
        ):
            posted = env.clock() - timedelta(days=days)
            session.execute(
                update(Job).where(Job.id == job_id).values(
                    title=title, description=text, published_at=posted, listed_at=posted,
                    content_changed_at=env.clock(), skills=[], job_function=None,
                )
            )  # fmt: skip

    def search() -> list[UUID]:
        found = client.get(
            "/v1/jobs", headers=ada, params={"q": ["product manager", "astronaut"], "limit": 50}
        )
        return [UUID(item["id"]) for item in found.json()["items"]]

    # Found: the role, then the advert that describes its work; not the old one.
    assert search() == [manager, chief]

    # Shared with Ada, who finishes a profile and gets the same two as matches.
    env.message(f"/start job_{manager}")
    assert "Product Manager" in env.telegram.sent[-1]["text"]
    profile = create_profile(env, ada, {"titles": ["Product Manager"]})["id"]
    recalc(env, ada, profile)
    matched = [m["job"]["id"] for m in recommendations(env, ada, limit=50)["items"]]
    assert matched[:2] == [str(manager), str(chief)] and str(stale) not in matched

    # Hidden and shown again, long afterwards or not: always up to the user.
    client.put(f"/v1/me/hidden-jobs/{chief}", headers=ada)
    assert search() == [manager]

    # Documents first, then the advert: one application, not sent yet.
    app_id = start(env, ada, manager).json()["application_id"]
    made = client.post(f"/v1/me/documents/applications/{app_id}/prepare", headers=ada)
    assert {d["kind"] for d in made.json()} == {"resume", "cover_letter"}
    assert start(env, ada, manager).json()["application_id"] == app_id

    # Nobody looks for a day: asked once, in the evening.
    env.clock.advance(days=1)
    at(env, 20)
    assert remind(env).sent == 1 and "Did you apply?" in env.telegram.sent[0]["text"]

    # The answers of the user move it on, also after the advert has left the lists.
    assert env.patch(ada, app_id, status="applied").json()["status"] == "applied"
    env.clock.advance(days=30)
    ada = {"Authorization": f"Bearer {env.login('ada@example.com').json()['access_token']}"}
    assert search() == []
    for status in ("interview", "offer"):
        moved = env.patch(ada, app_id, status=status)
        assert moved.status_code == 200 and moved.json()["status"] == status
    final = client.get(f"{APPS}/{app_id}", headers=ada).json()
    assert final["job_state"]["state"] == "aged_out"
    history = [event["to_status"] for event in final["events"] if event["to_status"]]
    assert sorted(history) == sorted(["started", "applied", "interview", "offer"])
    documents = client.get("/v1/me/documents", headers=ada)
    assert documents.status_code == 200 and app_id in documents.text

    # A month later the hidden job is still on its list and can be shown again.
    (hidden,) = client.get("/v1/me/hidden-jobs", headers=ada).json()["items"]
    assert hidden["job_id"] == str(chief)
    assert client.delete(f"/v1/me/hidden-jobs/{chief}", headers=ada).status_code == 204
    with env.factory() as session, session.begin():
        session.execute(update(Job).where(Job.id == chief).values(published_at=env.clock()))
    assert search() == [chief]

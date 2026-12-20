"""Saved searches with Telegram alerts, and job reports (migration 0009)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select, update
from test_notifications_postgres import NotifyEnv, env  # noqa: F401 - fixture

from screed_api.models import Job, JobReport, SavedSearch

pytestmark = pytest.mark.postgres

DESIGN = {"name": "Design", "query": {"q": "designer"}}


def linked_user(env: NotifyEnv, email: str = "ada@example.com", tg: int = 1001) -> dict[str, str]:
    headers = env.user(email)
    env.link(headers, tg)
    assert env.alerts(headers, enabled=True).status_code == 200
    env.telegram.sent.clear()
    return headers


def backdate(env: NotifyEnv, days: int = 60) -> None:
    """Pretend the searches were saved before the fixture jobs were listed."""
    with env.factory() as session, session.begin():
        session.execute(
            update(SavedSearch).values(checked_through=env.clock() - timedelta(days=days))
        )


def test_crud_validation_and_isolation(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    bob = env.user("bob@example.com")
    created = env.client.post("/v1/me/saved-searches", headers=ada, json=DESIGN)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["query"] == {"q": "designer"} and body["alerts_enabled"] is True
    assert env.client.post("/v1/me/saved-searches", headers=ada, json=DESIGN).status_code == 409
    bad = [
        {"name": "Empty", "query": {}},
        {"name": "X", "query": {"countries": ["Germany"]}},
        {"name": "X", "query": {"salary_min": 1000}},
        {"name": "X", "query": {"work_modes": ["moon"]}},
        {"name": "X", "query": {"q": "x", "unknown": 1}},
        {"name": "   ", "query": {"q": "x"}},
    ]
    for payload in bad:
        assert (
            env.client.post("/v1/me/saved-searches", headers=ada, json=payload).status_code == 422
        )
    # Another user can neither see nor change it.
    sid = body["id"]
    assert env.client.get("/v1/me/saved-searches", headers=bob).json() == []
    assert (
        env.client.patch(
            f"/v1/me/saved-searches/{sid}", headers=bob, json={"name": "Z"}
        ).status_code
        == 404
    )
    assert env.client.delete(f"/v1/me/saved-searches/{sid}", headers=bob).status_code == 404
    patched = env.client.patch(
        f"/v1/me/saved-searches/{sid}", headers=ada, json={"alerts_enabled": False, "name": "UX"}
    )
    assert patched.status_code == 200 and patched.json()["name"] == "UX"
    assert env.client.get("/v1/me/saved-searches").status_code == 401
    for n in range(9):
        r = env.client.post(
            "/v1/me/saved-searches", headers=ada, json={"name": f"s{n}", "query": {"q": f"x{n}"}}
        )
        assert r.status_code == 201
    over = env.client.post(
        "/v1/me/saved-searches", headers=ada, json={"name": "s10", "query": {"q": "y"}}
    )
    assert over.status_code == 409
    assert env.client.delete(f"/v1/me/saved-searches/{sid}", headers=ada).status_code == 204


def test_new_matching_jobs_are_alerted_once_and_delivered(env: NotifyEnv) -> None:
    headers = linked_user(env)
    assert env.client.post("/v1/me/saved-searches", headers=headers, json=DESIGN).status_code == 201
    # Saving a search does not alert on the existing catalogue.
    assert env.generate().created == 0
    backdate(env)
    result = env.generate()
    rows = env.notifications(kind="saved_search")
    assert result.created == len(rows) >= 1
    with env.factory() as session:
        titles = {session.get(Job, n.job_id).title for n in rows}
    assert "Product Designer" in titles  # full-text search also matches descriptions
    assert all(n.eligibility["saved_search_name"] == "Design" for n in rows)
    # Idempotent, and the watermark has moved on.
    backdate(env)
    assert env.generate().created == 0
    env.deliver()
    sent = env.telegram.texts(1001)
    assert sent and "Saved search" in sent[0] and "/100" not in sent[0]
    assert {n.status for n in env.notifications(kind="saved_search")} == {"sent"}
    history = env.client.get("/v1/me/notifications", headers=headers).json()
    assert len(history["items"]) == len(rows)


def test_no_alerts_when_disabled_unlinked_or_paused(env: NotifyEnv) -> None:
    headers = linked_user(env)
    sid = env.client.post(
        "/v1/me/saved-searches", headers=headers, json={**DESIGN, "alerts_enabled": False}
    ).json()["id"]
    backdate(env)
    assert env.generate().created == 0
    env.client.patch(f"/v1/me/saved-searches/{sid}", headers=headers, json={"alerts_enabled": True})
    backdate(env)
    assert env.alerts(headers, enabled=False).status_code == 200
    assert env.generate().created == 0
    # Without a Telegram channel nothing is created either.
    other = env.user("bob@example.com")
    env.client.post("/v1/me/saved-searches", headers=other, json=DESIGN)
    env.alerts(other, enabled=True)
    backdate(env)
    assert env.generate().created == 0


def test_a_job_is_alerted_once_across_profiles_and_searches(env: NotifyEnv) -> None:
    headers = env.subscriber()  # broad profile: profile alerts for all fixture jobs
    env.client.post(
        "/v1/me/saved-searches", headers=headers, json={"name": "All", "query": {"q": "engineer"}}
    )
    env.client.post(
        "/v1/me/saved-searches", headers=headers, json={"name": "Eng", "query": {"q": "engineer"}}
    )
    backdate(env)
    env.generate()
    rows = env.notifications()
    pairs = [(n.user_id, n.job_id) for n in rows]
    assert len(pairs) == len(set(pairs))


def test_job_reports(env: NotifyEnv) -> None:
    headers = env.user("ada@example.com")
    with env.factory() as session:
        job_id = session.scalars(select(Job.id).limit(1)).one()
    url = f"/v1/jobs/{job_id}/report"
    assert env.client.post(url, json={"reason": "expired"}).status_code == 401
    assert env.client.post(url, headers=headers, json={"reason": "bogus"}).status_code == 422
    assert env.client.post(url, headers=headers, json={"reason": "expired"}).status_code == 202
    again = env.client.post(url, headers=headers, json={"reason": "spam", "note": " bad "})
    assert again.status_code == 202
    missing = "00000000-0000-0000-0000-000000000000"
    assert (
        env.client.post(
            f"/v1/jobs/{missing}/report", headers=headers, json={"reason": "spam"}
        ).status_code
        == 404
    )
    with env.factory() as session:
        reports = list(session.scalars(select(JobReport)))
    assert [(r.reason, r.note, r.status) for r in reports] == [("spam", "bad", "open")]

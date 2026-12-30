"""Saved searches with Telegram alerts, and job reports (migration 0009)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select, update
from test_notifications_postgres import NotifyEnv
from test_notifications_postgres import env as notify_env

from screed_api.catalogue.freshness import listed_at
from screed_api.models import Job, JobReport, SavedSearch, UserNotificationSettings

pytestmark = pytest.mark.postgres

env = pytest.fixture(name="env")(notify_env.__wrapped__)

DESIGN = {"name": "Design", "query": {"q": "designer"}}


def linked_user(env: NotifyEnv, email: str = "ada@example.com", tg: int = 1001) -> dict[str, str]:
    headers = env.user(email)
    env.link(headers, tg)
    assert env.alerts(headers, enabled=True).status_code == 200
    env.telegram.sent.clear()
    return headers


def backdate(env: NotifyEnv, days: int = 60, *, alerts_too: bool = True) -> None:
    """Pretend the searches were saved, and alerts turned on, before the fixture
    jobs were listed."""
    with env.factory() as session, session.begin():
        session.execute(
            update(SavedSearch).values(checked_through=env.clock() - timedelta(days=days))
        )
        if alerts_too:
            session.execute(
                update(UserNotificationSettings).values(
                    created_at=env.clock() - timedelta(days=days)
                )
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
    # Nor does an old search release jobs found before alerts were turned on (D-089).
    env.clock.advance(minutes=1)
    env.alerts(headers, enabled=False)
    env.alerts(headers, enabled=True)
    backdate(env, alerts_too=False)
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
    assert len(sent) == 1 and "Saved search" in sent[0] and not re.search(r"· \d+/100", sent[0])
    assert {n.status for n in env.notifications(kind="saved_search")} == {"sent"}
    history = env.client.get("/v1/me/notifications", headers=headers).json()
    assert len(history["items"]) == len(rows)


def test_a_job_found_long_after_its_publication(env: NotifyEnv) -> None:
    """Published before the last check, found after it: alerted once if it is recent. Never
    as something new: the message states the date, and an older advert brings nothing."""
    headers = linked_user(env)
    assert env.client.post("/v1/me/saved-searches", headers=headers, json=DESIGN).status_code == 201
    env.turned_on_long_ago(headers)
    env.settings = env.settings.model_copy(update={"notify_max_job_age_days": 7})  # the default
    now = env.clock()

    def found(published: timedelta, seen: timedelta) -> None:
        with env.factory() as session, session.begin():
            session.execute(update(SavedSearch).values(checked_through=now - timedelta(hours=2)))
            session.execute(
                update(Job).values(
                    published_at=now - published,
                    original_published_at=now - published,
                    listed_at=now - published,
                    first_seen_at=now - seen,
                )
            )

    found(timedelta(hours=9), seen=timedelta(hours=3))  # already there at the last check
    assert env.generate().created == 0
    for days in (8, 20):  # an old advert that an import found only now
        found(timedelta(days=days), seen=timedelta(hours=1))
        assert env.generate().created == 0, days
    found(timedelta(days=3), seen=timedelta(hours=1))
    created = env.generate().created
    assert created >= 1
    env.deliver()
    text = "\n".join(env.telegram.texts(1001))
    assert "Saved search" in text and not re.search(r"\bnew\b|🆕", text, re.IGNORECASE)
    published = now - timedelta(days=3)
    assert text.count(f"Published {published:%d %b %Y}") == created
    assert env.generate().created == 0  # once
    # An alert changes neither when the job was published nor when it was found.
    with env.factory() as session:
        kept = session.execute(
            select(Job.published_at, Job.original_published_at, Job.first_seen_at).distinct()
        ).all()
    assert kept == [(published, published, now - timedelta(hours=1))]


def test_a_repost_is_as_old_as_its_first_advert(env: NotifyEnv) -> None:
    """The board says "published today"; the vacancy was first published nine days ago."""
    headers = linked_user(env)
    assert env.client.post("/v1/me/saved-searches", headers=headers, json=DESIGN).status_code == 201
    env.turned_on_long_ago(headers)
    env.settings = env.settings.model_copy(update={"notify_max_job_age_days": 7})
    now = env.clock()

    def first_published(days: int) -> None:
        with env.factory() as session, session.begin():
            session.execute(update(SavedSearch).values(checked_through=now - timedelta(hours=2)))
            session.execute(
                update(Job).values(
                    published_at=now,
                    original_published_at=now - timedelta(days=days),
                    first_seen_at=now - timedelta(hours=1),
                )
            )
            session.execute(update(Job).values(listed_at=listed_at()))

    first_published(9)
    assert env.generate().created == 0
    first_published(5)
    assert env.generate().created >= 1
    env.deliver()
    text = "\n".join(env.telegram.texts(1001))
    assert f"Published {now - timedelta(days=5):%d %b %Y}" in text
    assert f"Published {now:%d %b %Y}" not in text


def test_matches_follow_the_same_age_rule_and_are_not_called_new(env: NotifyEnv) -> None:
    env.subscriber()
    env.settings = env.settings.model_copy(update={"notify_max_job_age_days": 7})
    now = env.clock()
    for days, expected in ((8, False), (6, True)):
        with env.factory() as session, session.begin():
            date = now - timedelta(days=days)
            session.execute(
                update(Job).values(
                    published_at=date, original_published_at=date, listed_at=date, first_seen_at=now
                )
            )
        assert (env.generate().created > 0) is expected, days
    env.deliver()
    text = "\n".join(env.telegram.texts(1001))
    assert f"Published {now - timedelta(days=6):%d %b %Y}" in text
    assert not re.search(r"\bnew (job )?match|🆕", text, re.IGNORECASE)


def test_a_job_saved_while_the_searches_were_checked_is_not_lost(env: NotifyEnv) -> None:
    headers = linked_user(env)
    assert env.client.post("/v1/me/saved-searches", headers=headers, json=DESIGN).status_code == 201
    env.turned_on_long_ago(headers)
    saved_at = env.clock()
    env.generate()  # right after saving: the backlog stays out
    env.clock.advance(minutes=30)
    env.generate()
    with env.factory() as session:
        assert session.scalar(select(SavedSearch.checked_through)) == saved_at
    env.clock.advance(hours=3)
    env.generate()
    checked = env.clock()
    with env.factory() as session, session.begin():
        # Stamped when its import began, ten minutes before the check, and visible after it.
        session.execute(
            update(Job).values(
                first_seen_at=checked - timedelta(minutes=10),
                listed_at=checked - timedelta(hours=6),
            )
        )
    env.clock.advance(minutes=5)
    assert env.generate().created >= 1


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


def test_bot_lists_saved_searches(env: NotifyEnv) -> None:
    headers = linked_user(env)
    env.message("/searches")
    assert "no saved searches" in env.telegram.texts(1001)[-1]
    env.client.post("/v1/me/saved-searches", headers=headers, json=DESIGN)
    env.message("/searches")
    assert "Design · alerts on" in env.telegram.texts(1001)[-1]


def test_admin_abuse_and_report_review(env: NotifyEnv) -> None:
    from test_accounts_postgres import ADMIN_TOKEN

    admin = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
    assert env.client.get("/v1/admin/abuse").status_code == 401
    ada = env.user("ada@example.com")
    bob = env.user("bob@example.com")
    with env.factory() as session:
        job_id = session.scalars(select(Job.id).limit(1)).one()
    for headers, reason in ((ada, "expired"), (bob, "spam")):
        env.client.post(f"/v1/jobs/{job_id}/report", headers=headers, json={"reason": reason})
    assert env.login("ada@example.com", "not her password").status_code == 401
    abuse = env.client.get("/v1/admin/abuse", headers=admin).json()
    assert abuse["failed_sign_ins"] == {"last_hour": 1, "last_24h": 1, "last_7d": 1}
    assert abuse["registrations"]["last_hour"] == 2 and abuse["accounts"] == {"active": 2}
    assert abuse["open_job_reports"] == {"expired": 1, "spam": 1}
    assert "ada@" not in str(abuse)
    reports = env.client.get("/v1/admin/reports", headers=admin).json()
    assert reports[0]["job_id"] == str(job_id) and reports[0]["reports"] == 2
    assert reports[0]["reasons"] == ["expired", "spam"]
    url = f"/v1/admin/reports/{job_id}/resolve"
    assert env.client.post(url, headers=ada, json={"status": "resolved"}).status_code in (401, 403)
    done = env.client.post(url, headers=admin, json={"status": "dismissed"})
    assert done.status_code == 200 and done.json()["reports"] == 2
    assert env.client.get("/v1/admin/reports", headers=admin).json() == []
    assert env.client.post(url, headers=admin, json={"status": "dismissed"}).status_code == 404


@pytest.mark.parametrize("evidence", ["applications_open", "new_round"])
def test_an_undated_job_brings_no_alert_whatever_was_recorded(
    env: NotifyEnv, evidence: str
) -> None:
    """An alert states the original publication date. Without one there is no alert (D-174)."""
    headers = linked_user(env)
    assert env.client.post("/v1/me/saved-searches", headers=headers, json=DESIGN).status_code == 201
    env.turned_on_long_ago(headers)
    env.settings = env.settings.model_copy(update={"notify_max_job_age_days": 7})
    now = env.clock()

    def generated(**dates: datetime | None) -> int:
        with env.factory() as session, session.begin():
            session.execute(update(SavedSearch).values(checked_through=now - timedelta(hours=2)))
            session.execute(update(Job).values(first_seen_at=now - timedelta(hours=1), **dates))
            session.execute(update(Job).values(listed_at=listed_at()))
        return env.generate().created

    recorded = {
        "applications_open": {"open_confirmed_at": now},
        "new_round": {"recruited_at": now - timedelta(days=2), "reopened_at": now},
    }[evidence]
    old = now - timedelta(days=60)
    assert generated(published_at=None, original_published_at=None, **recorded) == 0
    # With its original date, a verified round is a reason for an alert, an opening is not.
    created = generated(published_at=old, original_published_at=old, **recorded)
    assert bool(created) is (evidence == "new_round")
    if created:
        env.deliver()
        text = "\n".join(env.telegram.texts(1001))
        assert f"Published {old:%d %b %Y}" in text
        assert f"Recruiting again since {now - timedelta(days=2):%d %b %Y}" in text


def test_a_round_that_started_long_ago_brings_no_alert(env: NotifyEnv) -> None:
    headers = linked_user(env)
    assert env.client.post("/v1/me/saved-searches", headers=headers, json=DESIGN).status_code == 201
    env.turned_on_long_ago(headers)
    env.settings = env.settings.model_copy(update={"notify_max_job_age_days": 7})
    now = env.clock()
    old = now - timedelta(days=60)
    with env.factory() as session, session.begin():
        session.execute(update(SavedSearch).values(checked_through=now - timedelta(hours=2)))
        dates = {"published_at": old, "original_published_at": old, "listed_at": old}
        session.execute(
            update(Job).values(recruited_at=now - timedelta(days=8), reopened_at=now, **dates)
        )
    assert env.generate().created == 0

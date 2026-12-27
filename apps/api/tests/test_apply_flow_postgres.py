"""Sharing a job, tracking it when the user goes to apply, and the reminder to review
applications (D-169, D-170). Jobs are synthetic and Telegram is a fake."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, update
from test_applications_postgres import APPS, AppEnv, env  # noqa: F401 - env is a fixture
from test_notifications_postgres import BLOCKED, RETRYABLE, tg_error

from screed_api.applications import review, service
from screed_api.ingestion.connectors import build_default_registry
from screed_api.models import Application, Job, NotificationChannel, User, ViewedJob
from screed_api.telegram.client import SendThrottle
from screed_api.worker.tasks import plan_schedules

pytestmark = pytest.mark.postgres

START = f"{APPS}/start"


def start(env: AppEnv, headers: dict[str, str], job_id: Any) -> Any:  # noqa: F811
    return env.client.post(START, headers=headers, json={"job_id": str(job_id)})


# --- a shared job ---------------------------------------------------------------------------


def test_a_shared_link_opens_the_job_and_makes_an_account(env: AppEnv) -> None:  # noqa: F811
    job_id = env.jobs(1)[0]
    env.message(f"/start job_{job_id}", tg=77)
    welcome, card = env.telegram.sent[-2:]
    assert "Welcome to SCREED" in welcome["text"] and "Finish your profile" in welcome["text"]
    with env.factory() as session:
        assert session.get(Job, job_id).title in card["text"]
        assert session.scalar(select(ViewedJob.job_id)) == job_id  # their account, their view
    buttons = [b for row in card["reply_markup"]["inline_keyboard"] for b in row]
    apply = next(b for b in buttons if b["text"] == "Apply")
    assert apply["web_app"]["url"].endswith(f"/miniapp?start=job_{job_id}")

    env.telegram.sent.clear()
    env.message(f"/start job_{job_id}", tg=77)  # known by now: only the job
    assert len(env.telegram.sent) == 1


@pytest.mark.parametrize("value", [str(uuid4()), "nonsense", ""])
def test_a_shared_link_to_no_job_says_so(env: AppEnv, value: str) -> None:  # noqa: F811
    env.message(f"/start job_{value}", tg=78)
    welcome, answer = env.telegram.texts(78)
    assert "Welcome to SCREED" in welcome and "Here is the job" not in welcome
    assert "no longer available" in answer


def test_a_shared_job_that_aged_out_is_shown_without_apply(env: AppEnv) -> None:  # noqa: F811
    job_id = env.jobs(1)[0]
    with env.factory() as session, session.begin():
        old = env.clock() - timedelta(days=40)
        session.execute(update(Job).where(Job.id == job_id).values(published_at=old))
    env.message(f"/start job_{job_id}", tg=79)
    card = env.telegram.sent[-1]
    assert "⚠️" in card["text"] and "'Apply'" not in str(card["reply_markup"])


# --- tracking ---------------------------------------------------------------------------------


def test_going_to_apply_tracks_the_job_once(env: AppEnv) -> None:  # noqa: F811
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    job_id = env.jobs(1)[0]
    first = start(env, ada, job_id)
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "started"
    assert start(env, ada, job_id).json() == first.json()
    assert start(env, bob, job_id).json()["application_id"] != first.json()["application_id"]
    assert start(env, ada, uuid4()).status_code == 404
    assert env.client.post(START, json={"job_id": str(job_id)}).status_code == 401
    assert env.client.get(APPS, headers=ada).json()["counts"] == {"started": 1}


def test_apply_and_track_at_the_same_time_make_one_application(env: AppEnv) -> None:  # noqa: F811
    ada = env.user("ada@example.com")
    job_id = env.jobs(1)[0]
    with ThreadPoolExecutor(1) as pool, env.factory() as session:
        user_id = session.scalars(select(User.id)).one()
        started = service.start(
            session, env.settings, user_id, session.get_one(Job, job_id), env.clock()
        )
        tracked = pool.submit(env.create, ada, job_id=str(job_id))
        with pytest.raises(FutureTimeout):
            tracked.result(timeout=1)  # it waits for the first one
        session.commit()
        answer = tracked.result(timeout=30)
    assert answer.status_code == 409 and answer.json()["existing_application_id"] == str(started)


def test_an_application_in_progress_is_never_set_back(env: AppEnv) -> None:  # noqa: F811
    ada = env.user("ada@example.com")
    job_id = env.jobs(1)[0]
    app = env.create(ada, job_id=str(job_id), status="interview").json()
    assert start(env, ada, job_id).json() == {
        "job_id": str(job_id),
        "application_id": app["id"],
        "status": "interview",
    }


def test_only_the_user_says_that_they_applied(env: AppEnv) -> None:  # noqa: F811
    ada = env.user("ada@example.com")
    app_id = start(env, ada, env.jobs(1)[0]).json()["application_id"]
    opened = env.client.get(f"{APPS}/{app_id}", headers=ada).json()
    assert env.client.get(f"{APPS}/analytics", headers=ada).json()["total"] == 0

    env.clock.advance(days=2)
    sent = env.patch(ada, app_id, status="applied").json()
    assert sent["status"] == "applied" and sent["first_response_at"] is None
    before, after = (datetime.fromisoformat(a["applied_on"]) for a in (opened, sent))
    assert after - before == timedelta(days=2)  # the day it was sent, not the day it was opened
    assert env.client.get(f"{APPS}/analytics", headers=ada).json()["total"] == 1


def test_giving_up_before_applying_is_not_an_application_sent(env: AppEnv) -> None:  # noqa: F811
    ada = env.user("ada@example.com")
    app_id = start(env, ada, env.jobs(1)[0]).json()["application_id"]
    opened = env.client.get(f"{APPS}/{app_id}", headers=ada).json()
    assert opened["sent"] is False

    def total() -> int:
        return env.client.get(f"{APPS}/analytics", headers=ada).json()["total"]

    env.clock.advance(days=1)
    gone = env.patch(ada, app_id, status="withdrawn").json()
    assert (gone["sent"], gone["applied_on"]) == (False, opened["applied_on"])
    assert total() == 0
    listed = env.client.get(APPS, headers=ada).json()["items"]
    assert [a["sent"] for a in listed] == [False]

    env.clock.advance(days=1)
    sent = env.patch(ada, app_id, status="applied").json()  # they applied after all
    assert sent["sent"] is True and sent["applied_on"] > opened["applied_on"]
    assert total() == 1
    env.clock.advance(days=1)
    withdrawn = env.patch(ada, app_id, status="withdrawn").json()  # after sending it
    assert (withdrawn["sent"], withdrawn["applied_on"]) == (True, sent["applied_on"])
    assert total() == 1


def test_documents_can_be_made_before_applying(env: AppEnv) -> None:  # noqa: F811
    ada = env.user("ada@example.com")
    app_id = start(env, ada, env.jobs(1)[0]).json()["application_id"]
    made = env.client.post(f"/v1/me/documents/applications/{app_id}/prepare", headers=ada)
    assert made.status_code == 200, made.text
    assert {d["kind"] for d in made.json()} == {"resume", "cover_letter"}
    assert env.client.get(f"{APPS}/{app_id}", headers=ada).json()["status"] == "started"


# --- the reminder -----------------------------------------------------------------------------


def at(env: AppEnv, hour: int, days: int = 0) -> None:  # noqa: F811
    now = env.clock()
    env.clock.value = now.replace(hour=hour, minute=5, second=0, microsecond=0) + timedelta(
        days=days
    )


def remind(env: AppEnv) -> review.ReviewResult:  # noqa: F811
    env.telegram.sent.clear()
    return review.deliver(
        env.factory,
        env.settings,
        env.telegram,  # type: ignore[arg-type]
        clock=env.clock,
        worker_id="w1",
        throttle=SendThrottle(30, 1.0, monotonic=env.ticks.monotonic, sleep=env.ticks.sleep),
        remaining=lambda: 1000.0,
    )


@pytest.fixture()
def tracker(env: AppEnv) -> dict[str, str]:  # noqa: F811
    """Someone who tracked a job two days ago and has not looked since. Their time is UTC."""
    headers = env.user("ada@example.com")
    env.link(headers)
    assert env.alerts(headers, timezone="UTC").status_code == 200
    at(env, 12)
    start(env, headers, env.jobs(1)[0])
    env.clock.advance(days=2)
    return headers


def test_a_reminder_every_evening_and_morning_nobody_looked(
    env: AppEnv,  # noqa: F811
    tracker: dict[str, str],
) -> None:
    at(env, 15)
    assert remind(env).sent == 0  # neither morning nor evening
    at(env, 20)
    assert remind(env).sent == 1
    (message,) = env.telegram.sent
    assert "1 open application" in message["text"] and "Did you apply?" in message["text"]
    assert "today" in message["text"]
    assert "/miniapp?start=applications" in str(message["reply_markup"])
    at(env, 22)
    assert remind(env).sent == 0  # once an evening
    at(env, 9, days=1)
    assert remind(env).sent == 1
    assert "yesterday" in env.telegram.sent[0]["text"]
    at(env, 11)
    assert remind(env).sent == 0  # once a morning


def test_looking_or_changing_something_is_enough(
    env: AppEnv,  # noqa: F811
    tracker: dict[str, str],
) -> None:
    at(env, 10)
    assert env.client.post(f"{APPS}/reviewed", headers=tracker).status_code == 204
    at(env, 20)
    assert remind(env).sent == 0
    at(env, 9, days=1)
    assert remind(env).sent == 0  # they looked yesterday
    app_id = env.client.get(APPS, headers=tracker).json()["items"][0]["id"]
    env.patch(tracker, app_id, notes="Called them")
    at(env, 20)
    assert remind(env).sent == 0
    at(env, 9, days=1)
    env.message("/applications")  # the bot's list counts as well
    at(env, 20)
    assert remind(env).sent == 0
    at(env, 20, days=1)
    assert remind(env).sent == 1


@pytest.mark.parametrize("reason", ["off", "paused", "quiet", "closed", "disabled", "unlinked"])
def test_nobody_is_reminded_who_should_not_be(
    env: AppEnv,  # noqa: F811
    tracker: dict[str, str],
    reason: str,
) -> None:
    at(env, 20)
    if reason == "off":
        assert env.alerts(tracker, reminders_enabled=False).status_code == 200
    elif reason == "paused":
        env.message("/pause 3d")
    elif reason == "quiet":
        assert env.alerts(
            tracker, quiet_hours_start="19:00", quiet_hours_end="07:00"
        ).is_success  # fmt: skip
    else:
        with env.factory() as session, session.begin():
            if reason == "closed":
                session.execute(update(Application).values(status="rejected"))
            elif reason == "disabled":
                session.execute(update(User).values(status="disabled"))
            else:
                session.execute(update(NotificationChannel).values(status="revoked"))
    assert remind(env).sent == 0


def test_the_users_own_clock_decides(env: AppEnv, tracker: dict[str, str]) -> None:  # noqa: F811
    env.alerts(tracker, timezone="Asia/Tokyo")  # nine hours ahead
    at(env, 20)
    assert remind(env).sent == 0
    at(env, 11, days=1)
    assert remind(env).sent == 1


def test_a_failed_send_is_tried_again_and_a_blocked_chat_is_not(
    env: AppEnv,  # noqa: F811
    tracker: dict[str, str],
) -> None:
    at(env, 20)
    env.telegram.failures = [tg_error(RETRYABLE, 502, "Bad Gateway")]
    first = remind(env)
    assert (first.failed, first.sent) == (1, 0)
    assert remind(env).sent == 1
    at(env, 20, days=1)
    env.telegram.failures = [tg_error(BLOCKED, 403, "Forbidden")]
    assert remind(env).failed == 1
    with env.factory() as session:
        assert session.scalar(select(NotificationChannel.status)) != "active"
    assert remind(env).checked == 0


def test_many_users_are_reached_in_batches(env: AppEnv, tracker: dict[str, str]) -> None:  # noqa: F811
    job_id = env.jobs(1)[0]
    for number in range(4):
        headers = env.user(f"user{number}@example.com")
        env.link(headers, tg=2000 + number)
        start(env, headers, job_id)
    env.settings = env.settings.model_copy(update={"notify_claim_batch_size": 2})
    at(env, 20, days=1)
    assert remind(env).sent == 5


def test_the_reminder_runs_only_with_both_switches(env: AppEnv) -> None:  # noqa: F811
    def planned(**values: bool) -> bool:
        settings = env.settings.model_copy(update=values)
        return "applications:review" in {
            s.task_key for s in plan_schedules(build_default_registry(), settings)
        }

    names = ("application_reminders_enabled", "application_review_reminders_enabled")
    assert not any(env.settings.model_fields[name].default for name in names)
    assert planned(**dict.fromkeys(names, True))
    assert not planned(**{names[0]: False, names[1]: True})
    assert not planned(**{names[0]: True, names[1]: False})


def test_the_export_says_when_applications_were_reviewed(env: AppEnv) -> None:  # noqa: F811
    ada = env.user("ada@example.com")
    env.client.post(f"{APPS}/reviewed", headers=ada)
    account = env.client.get("/v1/me/export", headers=ada).json()["account"]
    assert account["applications_reviewed_at"] and UUID(account["id"])

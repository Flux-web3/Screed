"""Application workspace: tracking, history, ownership, interviews, reminders
(delivered through the existing worker and Telegram client), analytics,
export, deletion, duplicate merges and bot commands.

All data is synthetic: jobs come from the fixture boards, Telegram is a fake.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker
from test_accounts_postgres import PASSWORD
from test_notifications_postgres import BLOCKED, RETRYABLE, TELEGRAM, NotifyEnv, tg_error
from test_search_api_postgres import ingest

from screed_api.applications import reminders
from screed_api.catalogue import duplicates
from screed_api.config import Settings
from screed_api.ingestion.connectors import build_default_registry
from screed_api.models import (
    Application,
    ApplicationEvent,
    ApplicationReminder,
    Job,
    JobSource,
    NotificationChannel,
)
from screed_api.telegram.client import SendThrottle
from screed_api.worker.tasks import HANDLERS, TaskContext, plan_schedules

pytestmark = pytest.mark.postgres

APPS = "/v1/me/applications"


class AppEnv(NotifyEnv):
    def jobs(self, n: int = 3) -> list[UUID]:
        with self.factory() as session:
            return list(
                session.scalars(
                    select(Job.id).where(Job.status != "closed").order_by(Job.id).limit(n)
                )
            )

    def create(self, headers: dict[str, str], **body: Any) -> Any:
        return self.client.post(APPS, headers=headers, json=body)

    def manual(
        self, headers: dict[str, str], company: str = "Acme", title: str = "Engineer", **body: Any
    ) -> dict[str, Any]:
        response = self.create(headers, company_name=company, job_title=title, **body)
        assert response.status_code == 201, response.text
        return response.json()

    def patch(self, headers: dict[str, str], app_id: str, **body: Any) -> Any:
        return self.client.patch(f"{APPS}/{app_id}", headers=headers, json=body)

    def reminder_rows(self, **where: Any) -> list[ApplicationReminder]:
        with self.factory() as session:
            statement = select(ApplicationReminder).order_by(ApplicationReminder.created_at)
            for key, value in where.items():
                statement = statement.where(getattr(ApplicationReminder, key) == value)
            return list(session.scalars(statement))

    def deliver_reminders(self, worker: str = "w1") -> reminders.ReminderResult:
        throttle = SendThrottle(100, 0, monotonic=self.ticks.monotonic, sleep=self.ticks.sleep)
        return reminders.deliver(
            self.factory,
            self.settings,
            self.telegram,  # type: ignore[arg-type]
            clock=self.clock,
            worker_id=worker,
            throttle=throttle,
            remaining=lambda: 1000.0,
        )

    def linked_user(self, email: str = "ada@example.com", tg: int = 1001) -> dict[str, str]:
        headers = self.user(email)
        self.link(headers, tg)
        self.telegram.sent.clear()
        return headers


@pytest.fixture()
def env(pg_session_factory: sessionmaker[Session]) -> AppEnv:
    ingest(pg_session_factory, "fixture_board_a")
    ingest(pg_session_factory, "fixture_board_b")
    return AppEnv(pg_session_factory, application_reminders_enabled=True)


def iso(moment: datetime) -> str:
    return moment.isoformat()


# --- tracking and duplicates ----------------------------------------------------------------


def test_linked_application_is_unique_per_user_and_job(env: AppEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    job_id = env.jobs(1)[0]
    first = env.create(ada, job_id=str(job_id))
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["job_id"] == str(job_id) and body["status"] == "applied"
    assert body["company_name"] and body["job_title"] and body["application_url"]
    assert body["job_state"]["state"] == "active"
    assert body["applied_on"] == env.clock().date().isoformat()
    assert [e["kind"] for e in body["events"]] == ["created"]
    again = env.create(ada, job_id=str(job_id))
    assert again.status_code == 409 and again.json()["code"] == "already_tracked"
    assert again.json()["existing_application_id"] == body["id"]
    assert env.create(bob, job_id=str(job_id)).status_code == 201  # per user
    status = env.client.get(f"{APPS}/by-job", headers=ada, params={"job_id": [str(job_id)]})
    assert status.json() == [
        {"job_id": str(job_id), "application_id": body["id"], "status": "applied"}
    ]
    assert env.create(ada, job_id="00000000-0000-0000-0000-000000000000").status_code == 404


def test_saved_job_converts_only_on_request(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    job_id = env.jobs(1)[0]
    env.client.put(f"/v1/me/saved-jobs/{job_id}", headers=ada)
    assert env.client.get(APPS, headers=ada).json()["total"] == 0  # saving is not applying
    converted = env.create(ada, job_id=str(job_id), from_saved=True, status="assessment")
    assert converted.status_code == 201
    assert converted.json()["status"] == "assessment"
    other = env.jobs(2)[1]
    assert env.create(ada, job_id=str(other), from_saved=True).status_code == 404  # not saved
    # The saved job stays saved.
    assert env.client.get("/v1/me/saved-jobs", headers=ada).json()["items"]


def test_manual_duplicates_are_flagged_but_distinct_ones_allowed(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    first = env.manual(ada, "Acme Ltd", "Data Engineer", location="Lagos", source="LinkedIn")
    similar = env.create(ada, company_name="ACME ltd.", job_title="data  engineer")
    assert similar.status_code == 409 and similar.json()["code"] == "similar_application"
    assert similar.json()["existing_application_id"] == first["id"]
    distinct = env.create(
        ada, company_name="ACME ltd.", job_title="data  engineer", confirm_distinct=True
    )
    assert distinct.status_code == 201
    later = env.create(
        ada,
        company_name="Acme Ltd",
        job_title="Data Engineer",
        applied_on=(env.clock().date() + timedelta(days=60)).isoformat(),
    )
    assert later.status_code == 201  # a re-application months later is a new one
    assert env.create(ada, company_name="Acme").status_code == 422  # title required
    assert env.client.get(APPS, headers=ada).json()["total"] == 3


def test_application_survives_when_the_listing_expires(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    job_id = env.jobs(1)[0]
    app = env.create(ada, job_id=str(job_id)).json()
    with env.factory() as session, session.begin():
        session.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(status="closed", closed_reason="expired", closed_at=env.clock())
        )
    detail = env.client.get(f"{APPS}/{app['id']}", headers=ada).json()
    assert detail["job_state"]["state"] == "expired"
    assert detail["company_name"] == app["company_name"]
    assert env.patch(ada, app["id"], status="interview").status_code == 200


# --- history and ownership ------------------------------------------------------------------


def test_changes_are_recorded_without_private_text(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada)
    env.clock.advance(hours=1)
    env.patch(ada, app["id"], status="assessment", notes="secret salary 90k")
    env.clock.advance(hours=1)
    detail = env.patch(ada, app["id"], location="Remote", recruiter_name="Grace").json()
    kinds = [e["kind"] for e in reversed(detail["events"])]
    assert kinds == ["created", "note_updated", "status_changed", "details_updated"]
    change = next(e for e in detail["events"] if e["kind"] == "status_changed")
    assert (change["from_status"], change["to_status"], change["actor"]) == (
        "applied",
        "assessment",
        "you",
    )
    assert next(e for e in detail["events"] if e["kind"] == "details_updated")["details"] == {
        "fields": ["location", "recruiter_name"]
    }
    assert detail["first_response_at"] is not None
    with env.factory() as session:
        stored = session.scalars(select(ApplicationEvent.details)).all()
    assert "secret" not in str(stored) and "90k" not in str(stored)
    assert detail["notes"] == "secret salary 90k"
    # No-op updates add no history.
    same = env.patch(ada, app["id"], status="assessment", location="Remote").json()
    assert len(same["events"]) == len(detail["events"])
    assert env.patch(ada, app["id"], status=None).status_code == 422


def test_other_users_cannot_see_or_change_an_application(env: AppEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    app = env.manual(ada, notes="private")
    path = f"{APPS}/{app['id']}"
    assert env.client.get(path, headers=bob).status_code == 404
    assert env.client.patch(path, headers=bob, json={"status": "offer"}).status_code == 404
    assert env.client.delete(path, headers=bob).status_code == 404
    interview = {"scheduled_at": iso(env.clock() + timedelta(days=3))}
    assert env.client.post(f"{path}/interviews", headers=bob, json=interview).status_code == 404
    assert env.client.get(APPS, headers=bob).json()["total"] == 0
    assert env.client.get(f"{APPS}/overview", headers=bob).json()["total"] == 0
    assert env.client.get(APPS).status_code == 401
    assert env.client.get(path, headers=ada).json()["status"] == "applied"


def test_list_filters_search_and_counts(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    a = env.manual(ada, "Acme", "Backend Engineer", location="Lagos", source="LinkedIn")
    env.manual(ada, "Globex", "Designer", location="Nairobi", source="Referral")
    env.manual(
        ada,
        "Initech",
        "Engineer II",
        applied_on=(env.clock().date() - timedelta(days=40)).isoformat(),
    )
    env.patch(ada, a["id"], status="interview")
    listing = lambda **p: env.client.get(APPS, headers=ada, params=p).json()  # noqa: E731
    assert listing(q="engineer")["total"] == 2
    assert listing(q="globex")["items"][0]["company_name"] == "Globex"
    assert listing(status="interview")["total"] == 1
    assert listing(status="interview")["counts"] == {"interview": 1, "applied": 2}
    assert listing(location="nairobi")["total"] == 1
    assert listing(source="linked")["total"] == 1
    assert listing(applied_from=(env.clock().date() - timedelta(days=7)).isoformat())["total"] == 2
    assert [i["company_name"] for i in listing(sort="company")["items"]] == [
        "Acme",
        "Globex",
        "Initech",
    ]


def test_delete_removes_history(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada, next_follow_up_at=iso(env.clock() + timedelta(days=2)))
    assert env.client.delete(f"{APPS}/{app['id']}", headers=ada).status_code == 204
    with env.factory() as session:
        assert session.scalar(select(ApplicationEvent.id)) is None
        assert session.scalar(select(ApplicationReminder.id)) is None


# --- interviews and reminders ---------------------------------------------------------------


def test_every_interview_to_come_is_listed(env: AppEnv) -> None:
    """The overview looks 30 days ahead; the list, like the bot, has no end."""
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    app = env.manual(ada)
    for days in (45, 3):
        env.client.post(
            f"{APPS}/{app['id']}/interviews",
            headers=ada,
            json={"scheduled_at": iso(env.clock() + timedelta(days=days))},
        )
    listed = env.client.get(f"{APPS}/interviews", headers=ada).json()
    assert [i["application_id"] for i in listed] == [app["id"]] * 2
    assert listed[0]["scheduled_at"] < listed[1]["scheduled_at"]
    assert listed[0]["company_name"] == app["company_name"]
    overview = env.client.get(f"{APPS}/overview", headers=ada).json()
    assert overview["upcoming_interviews"] == listed[:1]
    env.clock.advance(days=4)
    assert env.client.get(f"{APPS}/interviews", headers=ada).json() == listed[1:]
    assert env.client.get(f"{APPS}/interviews", headers=bob).json() == []
    assert env.client.get(f"{APPS}/interviews").status_code == 401


def test_interviews_move_the_pipeline_and_schedule_reminders(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada)
    when = env.clock() + timedelta(days=3)
    detail = env.client.post(
        f"{APPS}/{app['id']}/interviews",
        headers=ada,
        json={
            "scheduled_at": iso(when),
            "kind": "video",
            "location": "https://meet.example/x",
            "preparation": "STAR stories",
            "duration_minutes": 45,
        },
    ).json()
    assert detail["status"] == "interview"
    assert detail["next_interview_at"] is not None
    interview = detail["interviews"][0]
    assert interview["preparation"] == "STAR stories"
    [reminder] = env.reminder_rows(kind="interview")
    assert reminder.remind_at == when - timedelta(hours=24) and reminder.status == "pending"
    # Rescheduling replaces the reminder; cancelling cancels it.
    later = when + timedelta(days=1)
    env.client.patch(
        f"{APPS}/{app['id']}/interviews/{interview['id']}",
        headers=ada,
        json={"scheduled_at": iso(later)},
    )
    active = env.reminder_rows(kind="interview", status="pending")
    assert [r.remind_at for r in active] == [later - timedelta(hours=24)]
    detail = env.client.patch(
        f"{APPS}/{app['id']}/interviews/{interview['id']}",
        headers=ada,
        json={"status": "cancelled"},
    ).json()
    assert env.reminder_rows(kind="interview", status="pending") == []
    assert "interview_cancelled" in [e["kind"] for e in detail["events"]]
    assert env.client.get(f"{APPS}/interviews", headers=ada).json() == []
    # An interview booked within 24 hours is reminded now.
    soon = env.clock() + timedelta(hours=3)
    env.client.post(f"{APPS}/{app['id']}/interviews", headers=ada, json={"scheduled_at": iso(soon)})
    assert env.reminder_rows(kind="interview", status="pending")[0].remind_at == env.clock()
    overview = env.client.get(f"{APPS}/overview", headers=ada).json()
    assert [u["scheduled_at"][:16] for u in overview["upcoming_interviews"]] == [iso(soon)[:16]]
    naive = {"scheduled_at": "2027-01-01T10:00:00"}
    assert (
        env.client.post(f"{APPS}/{app['id']}/interviews", headers=ada, json=naive).status_code
        == 422
    )


def test_follow_ups_and_closing_an_application(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    at = env.clock() + timedelta(days=5)
    app = env.manual(ada, next_follow_up_at=iso(at), follow_up_note="Email Grace")
    [reminder] = env.reminder_rows(kind="follow_up")
    assert (reminder.remind_at, reminder.note) == (at, "Email Grace")
    moved = at + timedelta(days=2)
    env.patch(ada, app["id"], next_follow_up_at=iso(moved))
    assert [r.remind_at for r in env.reminder_rows(kind="follow_up", status="pending")] == [moved]
    custom = env.client.post(
        f"{APPS}/{app['id']}/reminders",
        headers=ada,
        json={"remind_at": iso(env.clock() + timedelta(days=1)), "note": "Check portal"},
    )
    assert custom.status_code == 201
    same = env.client.post(
        f"{APPS}/{app['id']}/reminders",
        headers=ada,
        json={"remind_at": iso(env.clock() + timedelta(days=1))},
    )
    assert same.status_code == 201 and len(env.reminder_rows(kind="custom")) == 1  # idempotent
    past = {"remind_at": iso(env.clock() - timedelta(hours=1))}
    assert (
        env.client.post(f"{APPS}/{app['id']}/reminders", headers=ada, json=past).status_code == 422
    )
    env.patch(ada, app["id"], status="withdrawn")
    assert env.reminder_rows(status="pending") == []
    assert {r.status_reason for r in env.reminder_rows(status="cancelled")} >= {
        "application_withdrawn"
    }
    closed = env.client.post(
        f"{APPS}/{app['id']}/reminders",
        headers=ada,
        json={"remind_at": iso(env.clock() + timedelta(days=1))},
    )
    assert closed.status_code == 409
    overdue = env.manual(
        ada, "Globex", "Designer", next_follow_up_at=iso(env.clock() + timedelta(hours=1))
    )
    env.clock.advance(hours=2)
    overview = env.client.get(f"{APPS}/overview", headers=ada).json()
    assert [a["id"] for a in overview["overdue_follow_ups"]] == [overdue["id"]]


def test_reminders_are_delivered_once_through_telegram(env: AppEnv) -> None:
    ada = env.linked_user()
    app = env.manual(
        ada,
        "Acme <b>",
        "Engineer",
        notes="private note",
        next_follow_up_at=iso(env.clock() + timedelta(hours=1)),
        follow_up_note="Email Grace",
    )
    assert env.deliver_reminders().claimed == 0  # not yet due
    env.clock.advance(hours=1)
    result = env.deliver_reminders()
    assert (result.claimed, result.sent) == (1, 1)
    [message] = env.telegram.sent
    assert message["chat_id"] == 1001
    assert "Follow-up due" in message["text"] and "Email Grace" in message["text"]
    assert "Acme &lt;b&gt;" in message["text"] and "private note" not in message["text"]
    assert f"https://screed.example/applications/{app['id']}" in message["text"]
    [row] = env.reminder_rows()
    assert (row.status, row.sent_at, row.attempt_count, row.lease_owner) == (
        "sent",
        env.clock(),
        1,
        None,
    )
    assert env.deliver_reminders().claimed == 0  # never twice


def test_ineligible_reminders_are_cancelled_not_sent(env: AppEnv) -> None:
    ada = env.linked_user()
    soon = iso(env.clock() + timedelta(minutes=5))
    closed = env.manual(ada, "A", "One", next_follow_up_at=soon)
    disabled = env.manual(ada, "B", "Two", next_follow_up_at=soon)
    with env.factory() as session, session.begin():
        # Closed behind the service's back: delivery re-checks eligibility.
        session.execute(
            update(Application)
            .where(Application.id == UUID(closed["id"]))
            .values(status="rejected")
        )
    env.clock.advance(minutes=10)
    result = env.deliver_reminders()
    assert (result.sent, result.cancelled) == (1, 1)
    assert (
        env.reminder_rows(application_id=UUID(closed["id"]))[0].status_reason
        == "application_rejected"
    )
    # Turning reminders off cancels what is queued; on again re-creates them.
    env.patch(ada, disabled["id"], next_follow_up_at=iso(env.clock() + timedelta(days=1)))
    assert env.alerts(ada, reminders_enabled=False).json()["reminders_enabled"] is False
    assert env.reminder_rows(status="pending") == []
    assert env.alerts(ada, reminders_enabled=True).json()["reminders_enabled"] is True
    assert len(env.reminder_rows(status="pending")) == 1
    # Without a linked Telegram account nothing is sent.
    bob = env.user("bob@example.com")
    env.manual(bob, next_follow_up_at=iso(env.clock() + timedelta(minutes=1)))
    env.clock.advance(minutes=2)
    result = env.deliver_reminders()
    assert result.sent == 0 and result.cancelled == 1
    assert env.reminder_rows(status="cancelled")[-1].status_reason == "no_active_channel"


def test_quiet_hours_pause_and_staleness(env: AppEnv) -> None:
    ada = env.linked_user()
    # T0 is 09:00 UTC: quiet hours 08:00-10:00 in UTC defer to 10:00.
    assert (
        env.alerts(
            ada, quiet_hours_start="08:00", quiet_hours_end="10:00", timezone="UTC"
        ).status_code
        == 200
    )
    env.manual(ada, next_follow_up_at=iso(env.clock()))
    [row] = env.reminder_rows()
    assert row.deliver_at == env.clock().replace(hour=10)
    assert env.deliver_reminders().claimed == 0
    env.clock.advance(hours=1)
    assert env.deliver_reminders().sent == 1
    env.alerts(ada, quiet_hours_start=None, quiet_hours_end=None)
    # A reminder more than 48 hours late (worker down) expires instead of nagging.
    env.manual(ada, "Old", "Thing", next_follow_up_at=iso(env.clock() + timedelta(minutes=1)))
    env.clock.advance(hours=50)
    result = env.deliver_reminders()
    assert result.expired == 1 and result.sent == 0


def test_failures_retry_then_stop_and_blocked_bots_stop_the_channel(env: AppEnv) -> None:
    ada = env.linked_user()
    env.manual(ada, next_follow_up_at=iso(env.clock()))
    env.telegram.failures = [tg_error(RETRYABLE, 502, "Bad Gateway")]
    assert env.deliver_reminders().retrying == 1
    [row] = env.reminder_rows()
    assert (row.status, row.attempt_count, row.last_error_code) == ("retrying", 1, RETRYABLE)
    assert row.deliver_at > env.clock()
    env.clock.value = row.deliver_at
    assert env.deliver_reminders().sent == 1
    env.manual(ada, "B", "Two", next_follow_up_at=iso(env.clock()))
    env.telegram.failures = [tg_error(BLOCKED, 403, "Forbidden: bot was blocked by the user")]
    assert env.deliver_reminders().failed == 1
    with env.factory() as session:
        assert session.scalar(select(NotificationChannel.status)) != "active"


def test_expired_leases_are_recovered(env: AppEnv) -> None:
    ada = env.linked_user()
    env.manual(ada, next_follow_up_at=iso(env.clock()))
    with env.factory() as session, session.begin():
        batch = reminders.claim(
            session, env.settings, env.clock(), "dead", 10, reminders.ReminderResult()
        )
    assert len(batch) == 1  # claimed by a worker that then died
    assert env.deliver_reminders().claimed == 0  # lease still held
    env.clock.advance(seconds=env.settings.notify_lease_seconds + 1)
    result = env.deliver_reminders("w2")
    assert (result.recovered_leases, result.sent) == (1, 1)


def test_reminder_task_runs_in_the_existing_worker_only_when_enabled(env: AppEnv) -> None:
    keys = lambda s: [t.task_key for t in plan_schedules(build_default_registry(), s)]  # noqa: E731
    base = {"environment": "test", **TELEGRAM}
    assert "applications:reminders" not in keys(Settings(_env_file=None, **base))
    assert "applications:reminders" not in keys(
        Settings(_env_file=None, environment="test", application_reminders_enabled=True)
    )  # no Telegram, no reminders
    assert "applications:reminders" in keys(
        Settings(_env_file=None, application_reminders_enabled=True, **base)
    )
    ada = env.linked_user()
    env.manual(ada, next_follow_up_at=iso(env.clock()))
    ctx = TaskContext(
        registry=build_default_registry(),
        pipeline_factory=lambda: None,  # type: ignore[arg-type,return-value]
        settings=env.settings,
        session_factory=env.factory,
        now=env.clock,
        worker_id="worker-1",
        telegram_factory=lambda: env.telegram,  # type: ignore[arg-type,return-value]
        monotonic=env.ticks.monotonic,
        sleep=env.ticks.sleep,
    )
    details = HANDLERS["application_reminders"](ctx, {})
    assert details["sent"] == 1 and len(env.telegram.sent) == 1


# --- analytics, export, deletion, merges, bot -----------------------------------------------


def test_analytics_withhold_rates_on_small_samples(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    first = env.manual(ada, "A", "One")
    env.patch(ada, first["id"], status="offer")
    small = env.client.get(f"{APPS}/analytics", headers=ada).json()
    assert small["total"] == 1
    assert small["offer_rate"]["value"] is None and "at least 5" in small["offer_rate"]["reason"]
    assert small["definitions"]["interview_rate"]
    old = (env.clock().date() - timedelta(days=30)).isoformat()
    ids = [env.manual(ada, c, "Role", applied_on=old)["id"] for c in "BCDEF"]
    env.patch(ada, ids[0], status="rejected")
    env.patch(ada, ids[1], status="interview")
    data = env.client.get(f"{APPS}/analytics", headers=ada).json()
    assert data["total"] == 6
    assert data["interview_rate"] == {
        "value": round(2 / 6, 4),
        "numerator": 2,
        "denominator": 6,
        "reason": None,
    }
    assert data["offer_rate"]["value"] == round(1 / 6, 4)
    # Response rate: the 5 older ones plus the answered recent one.
    assert (data["response_rate"]["numerator"], data["response_rate"]["denominator"]) == (3, 6)
    assert data["average_days_to_response"] is not None
    ranged = env.client.get(
        f"{APPS}/analytics", headers=ada, params={"start": env.clock().date().isoformat()}
    ).json()
    assert ranged["total"] == 1
    assert (
        env.client.get(
            f"{APPS}/analytics", headers=ada, params={"start": "2027-01-02", "end": "2027-01-01"}
        ).status_code
        == 422
    )


def test_export_and_account_deletion(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada, notes="my notes", next_follow_up_at=iso(env.clock() + timedelta(days=1)))
    env.client.post(
        f"{APPS}/{app['id']}/interviews",
        headers=ada,
        json={"scheduled_at": iso(env.clock() + timedelta(days=2))},
    )
    export = env.client.get("/v1/me/export", headers=ada).json()
    [exported] = export["applications"]
    assert exported["notes"] == "my notes" and exported["interviews"] and exported["reminders"]
    assert {e["kind"] for e in exported["events"]} >= {"created", "interview_scheduled"}
    assert "lease_owner" not in str(exported["reminders"])
    gone = env.client.request("DELETE", "/v1/me", headers=ada, json={"password": PASSWORD})
    assert gone.status_code in (200, 204), gone.text
    with env.factory() as session:
        for model in (Application, ApplicationEvent, ApplicationReminder):
            assert session.scalar(select(model.id)) is None


def test_merged_duplicate_jobs_keep_applications_linked(env: AppEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    with env.factory() as session:
        pairs = session.execute(
            select(Job.id, JobSource.source_id).join(JobSource).order_by(Job.id)
        ).all()
    sources: dict[UUID, set[Any]] = {}
    for job_id, source_id in pairs:
        sources.setdefault(job_id, set()).add(source_id)
    canonical, duplicate = next(
        (c, d) for c in sources for d in sources if c != d and not sources[c] & sources[d]
    )
    a = env.create(ada, job_id=str(duplicate)).json()
    env.create(bob, job_id=str(canonical))
    b = env.create(bob, job_id=str(duplicate)).json()
    with env.factory() as session, session.begin():
        duplicates.merge_jobs(
            session, canonical_id=canonical, duplicate_id=duplicate, now=env.clock()
        )
    assert env.client.get(f"{APPS}/{a['id']}", headers=ada).json()["job_id"] == str(canonical)
    kept = env.client.get(f"{APPS}/{b['id']}", headers=bob).json()
    assert kept["job_id"] == str(duplicate) and kept["job_state"]["state"] == "merged"


def test_bot_commands_use_the_linked_account(env: AppEnv) -> None:
    ada = env.linked_user()
    env.message("/applications")
    assert "not tracking any applications" in env.telegram.texts(1001)[-1]
    app = env.manual(
        ada, "Acme", "Engineer", next_follow_up_at=iso(env.clock() - timedelta(hours=1))
    )
    env.client.post(
        f"{APPS}/{app['id']}/interviews",
        headers=ada,
        json={"scheduled_at": iso(env.clock() + timedelta(days=2)), "kind": "onsite"},
    )
    env.message("/applications")
    text = env.telegram.texts(1001)[-1]
    assert "Applications</b> (1)" in text and "Interview: 1" in text
    # The Mini App knows the user. A plain link opens a browser that may not.
    opens = {"web_app": {"url": "https://screed.example/miniapp?start=applications"}}
    workspace = [[{"text": "Open workspace", **opens}]]
    assert env.telegram.sent[-1]["reply_markup"]["inline_keyboard"] == workspace
    env.message("/interviews")
    assert "miniapp?start=interviews" in str(env.telegram.sent[-1]["reply_markup"])
    assert "onsite" in env.telegram.texts(1001)[-1]
    env.message("/followups")
    assert "miniapp?start=followups" in str(env.telegram.sent[-1]["reply_markup"])
    assert "overdue" in env.telegram.texts(1001)[-1]
    env.message("/profile")
    (button,) = env.telegram.sent[-1]["reply_markup"]["inline_keyboard"][0]
    assert button["web_app"] == {"url": "https://screed.example/miniapp?start=profile"}
    env.message("/applications", tg=2002)  # an unlinked Telegram user sees nothing
    assert "Acme" not in env.telegram.texts(2002)[-1]

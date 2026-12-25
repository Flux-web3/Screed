"""Who may be messaged, and what happens when Telegram's answer is lost (D-097).

Telegram is a fake that can accept a message and then lose the answer, as a
timeout does. Nothing here sends anything; all data is synthetic.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from test_accounts_postgres import ADMIN_TOKEN
from test_applications_postgres import APPS, AppEnv, iso
from test_notifications_postgres import (
    BLOCKED,
    RETRYABLE,
    TELEGRAM,
    TOKEN,
    FakeTelegram,
    change_job,
    rescore,
    tg_error,
)
from test_search_api_postgres import ingest

from screed_api.applications import reminders
from screed_api.config import Settings
from screed_api.ingestion.connectors import build_default_registry
from screed_api.models import (
    Application,
    ApplicationReminder,
    Job,
    Notification,
    NotificationChannel,
    User,
    UserNotificationSettings,
)
from screed_api.notifications import delivery
from screed_api.notifications.outcomes import MAX_UNKNOWN_IN_A_ROW, PERSIST_DELAYS, SENDING
from screed_api.telegram.client import (
    CONFIGURATION,
    RATE_LIMITED,
    UNKNOWN_OUTCOME,
    SendThrottle,
    SentMessage,
    TelegramClient,
)
from screed_api.worker.tasks import (
    HANDLERS,
    TaskContext,
    TaskFailed,
    TaskSkipped,
    plan_schedules,
)

pytestmark = pytest.mark.postgres


class Killed(BaseException):
    """The worker process stops here."""


class LossyTelegram(FakeTelegram):
    """``script`` says what happens to the next sends: "ok", "lost" (accepted, but the
    answer never arrives), "killed" (accepted, then the worker dies), an error
    (certainly not accepted), or a function to call before accepting."""

    def __init__(self) -> None:
        super().__init__()
        self.script: list[Any] = []

    def send_message(self, chat_id: Any, text: str, **kwargs: Any) -> SentMessage:
        step = self.script.pop(0) if self.script else "ok"
        if isinstance(step, Exception):
            raise step
        if callable(step):
            step()
        sent = super().send_message(chat_id, text, **kwargs)
        if step == "lost":
            raise tg_error(UNKNOWN_OUTCOME, 0, "timeout (ReadTimeout)")
        if step == "killed":
            raise Killed
        return sent


class SafetyEnv(AppEnv):
    telegram: LossyTelegram

    def __init__(self, factory: sessionmaker[Session], **overrides: Any) -> None:
        super().__init__(factory, application_reminders_enabled=True, **overrides)
        self.telegram = LossyTelegram()
        self.client.app.state.telegram_client = self.telegram

    def run_reminders(
        self, factory: Any = None, worker: str = "w1", remaining: float = 1000.0
    ) -> reminders.ReminderResult:
        return reminders.deliver(
            factory or self.factory,
            self.settings,
            self.telegram,  # type: ignore[arg-type]
            clock=self.clock,
            worker_id=worker,
            throttle=SendThrottle(100, 0, monotonic=self.ticks.monotonic, sleep=self.ticks.sleep),
            remaining=lambda: remaining,
        )

    def follow_up(self, headers: dict[str, str], company: str = "Acme") -> dict[str, Any]:
        """An application whose reminder is due now."""
        return self.manual(headers, company, next_follow_up_at=iso(self.clock()))

    def lease_runs_out(self) -> None:
        self.clock.advance(seconds=self.settings.notify_lease_seconds + 1)

    def settings_row(self, email: str = "ada@example.com") -> UserNotificationSettings | None:
        with self.factory() as session:
            return session.get(UserNotificationSettings, self.user_id(email))


@pytest.fixture()
def catalogue(pg_session_factory: sessionmaker[Session]) -> sessionmaker[Session]:
    ingest(pg_session_factory, "fixture_board_a")
    ingest(pg_session_factory, "fixture_board_b")
    with pg_session_factory() as session, session.begin():
        session.execute(update(Job).values(is_synthetic=False))  # test database only
    return pg_session_factory


@pytest.fixture()
def env(catalogue: sessionmaker[Session]) -> SafetyEnv:
    return SafetyEnv(catalogue)


@pytest.fixture()
def one_each(monkeypatch: pytest.MonkeyPatch) -> None:
    """One reminder per message, for tests that follow several at once by counting
    messages. What goes out together is tested in test_combined_reminders_postgres.py."""
    monkeypatch.setattr(reminders, "MAX_PER_MESSAGE", 1)


class FlakyDatabase:
    """A session factory whose commits fail while ``down`` is positive. ``after_send``
    makes it fail only once Telegram has accepted something."""

    def __init__(self, env: SafetyEnv, down: float, *, stored: bool = False) -> None:
        self.env, self.down, self.stored = env, down, stored
        self.failed = 0

    def __call__(self) -> Session:
        session = self.env.factory()
        commit = session.commit

        def flaky() -> None:
            if self.env.telegram.sent and self.down > 0:
                self.down -= 1
                self.failed += 1
                if self.stored:  # the commit was stored; only its answer was lost
                    commit()
                raise OperationalError("COMMIT", {}, Exception("connection lost"))
            commit()

        session.commit = flaky  # type: ignore[method-assign]
        return session


def alert(env: SafetyEnv) -> Notification:
    (row,) = env.notifications()
    return row


def reminder(env: SafetyEnv) -> ApplicationReminder:
    (row,) = env.reminder_rows()
    return row


# --- A. consent -----------------------------------------------------------------------------


def test_nothing_is_sent_to_a_user_who_never_chose_anything(env: SafetyEnv) -> None:
    ada = env.linked_user(reminders=False)
    assert env.settings_row() is None
    env.follow_up(ada)
    shown = env.client.get("/v1/me/notifications/settings", headers=ada).json()
    assert shown["enabled"] is False and shown["reminders_enabled"] is False
    result = env.run_reminders()
    assert (result.claimed, result.sent, result.cancelled) == (0, 0, 1)
    assert reminder(env).status_reason == "reminders_disabled"
    assert env.generate().created == 0 and env.deliver().claimed == 0
    assert env.telegram.sent == []


@pytest.mark.parametrize("how", ["api", "bot", "pause", "resume"])
def test_no_other_choice_turns_reminders_on(env: SafetyEnv, how: str) -> None:
    ada = env.linked_user(reminders=False)
    if how == "api":
        assert env.alerts(ada, enabled=True, min_score=60).json()["reminders_enabled"] is False
    elif how == "bot":
        env.message("/alerts on")
        env.message("/settings")
    elif how == "pause":
        until = iso(env.clock() + timedelta(days=1))
        env.client.post("/v1/me/notifications/pause", headers=ada, json={"until": until})
        env.client.post("/v1/me/notifications/resume", headers=ada)
    else:
        env.client.post("/v1/me/notifications/resume", headers=ada)
    row = env.settings_row()
    assert row is not None and row.reminders_enabled is False
    assert row.enabled is (how in ("api", "bot"))
    env.telegram.sent.clear()
    env.follow_up(ada)
    assert env.run_reminders().sent == 0 and env.telegram.sent == []


def test_alerts_and_reminders_are_separate_choices(env: SafetyEnv) -> None:
    ada = env.linked_user(reminders=False)
    chosen = env.alerts(ada, reminders_enabled=True).json()
    assert chosen["reminders_enabled"] is True and chosen["enabled"] is False
    env.follow_up(ada)
    assert env.run_reminders().sent == 1  # reminders need no alerts
    assert env.generate().created == 0
    # Neither switch moves the other, in any order.
    for change, expected in (
        ({"enabled": True}, (True, True)),
        ({"reminders_enabled": False}, (True, False)),
        ({"enabled": False}, (False, False)),
        ({"enabled": True}, (True, False)),
        ({"reminders_enabled": True}, (True, True)),
        ({"enabled": False}, (False, True)),
        ({"reminders_enabled": None}, (False, False)),  # null is the default: off
    ):
        got = env.alerts(ada, **change).json()
        assert (got["enabled"], got["reminders_enabled"]) == expected, change


def test_the_application_page_promises_reminders_only_to_who_asked(env: SafetyEnv) -> None:
    ada = env.linked_user(reminders=False)
    app = env.follow_up(ada)
    url = f"{APPS}/{app['id']}"
    assert env.client.get(url, headers=ada).json()["reminders_active"] is False
    env.alerts(ada, enabled=True)
    assert env.client.get(url, headers=ada).json()["reminders_active"] is False
    env.alerts(ada, reminders_enabled=True)
    assert env.client.get(url, headers=ada).json()["reminders_active"] is True


def test_opting_in_and_out_never_repeats_a_reminder(env: SafetyEnv) -> None:
    ada = env.linked_user()
    app = env.follow_up(ada)
    soon = iso(env.clock() + timedelta(hours=3))
    path = f"{APPS}/{app['id']}/interviews"
    env.client.post(path, headers=ada, json={"scheduled_at": soon, "kind": "video"})
    assert env.run_reminders().sent == 2
    env.clock.advance(minutes=5)
    env.alerts(ada, reminders_enabled=False)
    env.alerts(ada, reminders_enabled=True)
    env.patch(ada, app["id"], notes="an unrelated edit")
    assert env.run_reminders().sent == 0
    # A new time is a new reminder.
    later = iso(env.clock() + timedelta(hours=1))
    env.patch(ada, app["id"], next_follow_up_at=later)
    env.clock.advance(hours=1)
    assert env.run_reminders().sent == 1


# --- B. job alerts: an unknown outcome is final ------------------------------------------------


def test_an_alert_that_may_have_arrived_is_never_sent_again(env: SafetyEnv) -> None:
    ada = env.subscriber(min_score=85)
    env.generate()
    env.telegram.script = ["lost"]
    result = env.deliver()
    assert (result.sent, result.failed, result.unknown) == (0, 1, 1)
    row = alert(env)
    assert (row.status, row.status_reason, row.last_error_code) == (
        "failed",
        UNKNOWN_OUTCOME,
        UNKNOWN_OUTCOME,
    )
    assert row.sent_at is None and row.lease_owner is None
    for _ in range(4):  # later runs, a settings change, maintenance: still one message
        env.clock.advance(hours=1)
        env.alerts(ada, min_score=84)
        env.generate()
        env.deliver()
    assert len([t for t in env.telegram.texts() if "New job match" in t]) == 1
    # The alert is not lost: it stays in the app, with an honest state.
    (item,) = env.client.get("/v1/me/notifications", headers=ada).json()["items"]
    assert (item["status"], item["status_reason"]) == ("failed", UNKNOWN_OUTCOME)
    assert env.client.get(f"/v1/jobs/{item['job_id']}").status_code == 200
    env.telegram.sent.clear()
    env.message("/history")
    assert "not confirmed" in env.telegram.texts()[0]
    # Operators see it, and cannot resend it by mistake.
    admin = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
    health = env.client.get("/v1/admin/notifications/health", headers=admin).json()
    assert health["by_status"] == {"failed": 1}
    retry = env.client.post(f"/v1/admin/notifications/{row.id}/retry", headers=admin)
    assert retry.status_code == 409 and "may already have delivered" in retry.json()["detail"]
    assert alert(env).status == "failed"


def test_an_unknown_update_alert_is_not_generated_again(env: SafetyEnv) -> None:
    ada = env.subscriber(min_score=85)
    env.generate()
    assert env.deliver().sent == 1
    job_id = alert(env).job_id
    env.clock.advance(hours=1)
    change_job(env, job_id, closes_at=env.clock() + timedelta(days=30))
    rescore(env, ada)
    assert env.generate().by_kind == {"job_updated": 1}
    env.telegram.script = ["lost"]
    assert env.deliver().unknown == 1
    for hours in (1, 25):  # within the cool-down, and after it
        env.clock.advance(hours=hours)
        assert env.generate().created == 0
    # A different change later is news.
    change_job(env, job_id, employment_type="contract")
    rescore(env, ada)
    assert env.generate().by_kind == {"job_updated": 1}
    env.telegram.sent.clear()
    assert env.deliver().sent == 1
    assert "<b>Changed:</b> employment type" in env.telegram.texts()[0]


def test_a_worker_killed_after_sending_an_alert_does_not_repeat_it(env: SafetyEnv) -> None:
    env.subscriber(min_score=85)
    env.generate()
    env.telegram.script = ["killed"]
    with pytest.raises(Killed):
        env.deliver()
    row = alert(env)
    assert (row.status, row.status_reason) == ("processing", SENDING)
    assert env.deliver(worker="w2").claimed == 0  # leased
    env.lease_runs_out()
    result = env.deliver(worker="w2")
    assert (result.recovered_leases, result.sent) == (1, 0)
    assert (alert(env).status, alert(env).status_reason) == ("failed", UNKNOWN_OUTCOME)
    assert len(env.telegram.sent) == 1


def test_a_worker_killed_before_sending_loses_nothing(env: SafetyEnv) -> None:
    ada = env.subscriber(min_score=85)
    env.alerts(ada, reminders_enabled=True)
    env.generate()
    env.follow_up(ada)
    with env.factory() as session:
        delivery.claim(session, env.settings, env.clock(), "dead", 10, delivery.DeliveryResult())
        reminders.claim(session, env.settings, env.clock(), "dead", 10, reminders.ReminderResult())
        session.commit()
    env.lease_runs_out()
    assert env.deliver(worker="w2").sent == 1
    assert env.run_reminders(worker="w2").sent == 1
    assert len(env.telegram.sent) == 2
    assert reminders.MAYBE_REPEATED not in env.telegram.texts()[1]


def test_an_outage_costs_a_few_alerts_not_all(env: SafetyEnv) -> None:
    people = MAX_UNKNOWN_IN_A_ROW + 2
    for n in range(people):
        env.subscriber(f"user{n}@example.com", tg=5000 + n, min_score=85)
    env.generate()
    env.telegram.script = ["lost"] * people
    result = env.deliver()
    assert result.stopped == "telegram_unavailable"
    assert (result.unknown, result.released) == (MAX_UNKNOWN_IN_A_ROW, 2)
    env.telegram.script = []
    env.clock.advance(hours=1)
    assert env.deliver().sent == 2
    chats = [m["chat_id"] for m in env.telegram.sent]
    assert len(chats) == len(set(chats)) == people  # each person exactly one message


# --- B. reminders: one marked repeat --------------------------------------------------------------


def test_a_reminder_that_may_not_have_arrived_is_repeated_once(env: SafetyEnv) -> None:
    ada = env.linked_user()
    app = env.follow_up(ada)
    env.telegram.script = ["lost", "lost"]
    result = env.run_reminders()
    assert (result.sent, result.retrying, result.unknown) == (0, 1, 1)
    assert (reminder(env).status, reminder(env).status_reason) == ("retrying", UNKNOWN_OUTCOME)
    assert env.run_reminders().claimed == 0  # not at once
    env.clock.value = reminder(env).deliver_at
    result = env.run_reminders()
    assert (result.sent, result.failed, result.unknown) == (0, 1, 1)
    first, second = env.telegram.texts()
    assert (
        reminders.MAYBE_REPEATED not in first and second == f"{first}\n{reminders.MAYBE_REPEATED}"
    )
    for _ in range(3):
        env.clock.advance(hours=1)
        env.patch(ada, app["id"], notes=f"edit {env.clock()}")
        env.run_reminders()
    assert len(env.telegram.sent) == 2
    (shown,) = env.client.get(f"{APPS}/{app['id']}", headers=ada).json()["reminders"]
    assert (shown["status"], shown["status_reason"]) == ("failed", UNKNOWN_OUTCOME)


def test_a_confirmed_repeat_settles_the_reminder(env: SafetyEnv) -> None:
    env.follow_up(env.linked_user())
    env.telegram.script = ["lost"]
    env.run_reminders()
    env.clock.advance(hours=1)
    assert env.run_reminders().sent == 1
    assert reminder(env).status == "sent" and len(env.telegram.sent) == 2


def test_other_errors_do_not_earn_a_second_repeat(env: SafetyEnv) -> None:
    env.follow_up(env.linked_user())
    env.telegram.script = [
        "lost",
        tg_error(RATE_LIMITED, 429, "Too Many Requests", retry_after=5),
        tg_error(RETRYABLE, 0, "timeout (ConnectTimeout)"),
        "lost",
    ]
    for _ in range(6):
        env.run_reminders()
        env.clock.advance(hours=1)
    assert len(env.telegram.sent) == 2
    assert (reminder(env).status, reminder(env).status_reason) == ("failed", UNKNOWN_OUTCOME)


def test_a_repeat_is_checked_like_the_first_time(env: SafetyEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada)
    soon = iso(env.clock() + timedelta(minutes=30))
    path = f"{APPS}/{app['id']}/interviews"
    env.client.post(path, headers=ada, json={"scheduled_at": soon, "kind": "video"})
    env.telegram.script = ["lost"]
    env.run_reminders()
    env.clock.advance(hours=1)  # the interview is over: a repeat would only confuse
    assert env.run_reminders().sent == 0
    assert (reminder(env).status, reminder(env).status_reason) == (
        "cancelled",
        "interview_not_upcoming",
    )
    env.follow_up(ada, "Globex")
    env.telegram.script = ["lost"]
    env.run_reminders()
    env.alerts(ada, reminders_enabled=False)
    env.clock.advance(hours=1)
    assert env.run_reminders().claimed == 0 and len(env.telegram.sent) == 2


def test_a_worker_killed_after_sending_a_reminder(env: SafetyEnv) -> None:
    env.follow_up(env.linked_user())
    for expected in ("retrying", "failed"):
        env.telegram.script = ["killed"]
        with pytest.raises(Killed):
            env.run_reminders()
        env.lease_runs_out()
        with env.factory() as session, session.begin():
            assert reminders.recover_leases(session, env.settings, env.clock()) == 1
        assert (reminder(env).status, reminder(env).status_reason) == (expected, UNKNOWN_OUTCOME)
    env.clock.advance(hours=1)
    assert env.run_reminders().claimed == 0
    assert len(env.telegram.sent) == 2 and reminders.MAYBE_REPEATED in env.telegram.texts()[1]


# --- B. saving a confirmed outcome ----------------------------------------------------------------


@pytest.mark.parametrize("stored", [False, True], ids=["not stored", "stored, answer lost"])
@pytest.mark.parametrize("kind", ["alert", "reminder"])
def test_saving_a_confirmed_message_is_repeated_not_the_message(
    env: SafetyEnv, kind: str, stored: bool
) -> None:
    ada = env.subscriber(min_score=85)
    env.alerts(ada, reminders_enabled=True)
    database = FlakyDatabase(env, 4, stored=stored)
    if kind == "alert":
        env.generate()
        result: Any = env.deliver(factory=database)
    else:
        env.follow_up(ada)
        result = env.run_reminders(database)
    # Repeats after a commit that was stored find nothing left to do, so only one is needed.
    assert database.failed == 4 and 10 <= sum(PERSIST_DELAYS) < env.settings.notify_lease_seconds
    assert result.sent == 1 and result.lost_leases == 0
    row = alert(env) if kind == "alert" else reminder(env)
    assert (row.status, row.status_reason, row.attempt_count) == ("sent", "delivered", 1)
    env.lease_runs_out()
    env.deliver()
    env.run_reminders()
    assert len(env.telegram.sent) == 1


def test_a_database_that_stays_down_after_an_alert_was_confirmed(
    env: SafetyEnv, caplog: pytest.LogCaptureFixture
) -> None:
    env.subscriber(min_score=85)
    env.subscriber("bob@example.com", tg=2002, min_score=85)
    env.generate()
    with pytest.raises(OperationalError):
        env.deliver(factory=FlakyDatabase(env, float("inf")))
    assert len(env.telegram.sent) == 1  # it stops: the next outcome could not be saved either
    assert "telegram confirmed a message that could not be saved" in caplog.text
    env.lease_runs_out()
    assert env.deliver(worker="w2").sent == 1
    # The confirmed one is not repeated; the one that was only claimed goes out.
    assert sorted(m["chat_id"] for m in env.telegram.sent) == [1001, 2002]
    assert env.statuses() == {"failed": 1, "sent": 1}


def test_a_database_that_stays_down_after_a_reminder_was_confirmed(env: SafetyEnv) -> None:
    env.follow_up(env.linked_user())
    with pytest.raises(OperationalError):
        env.run_reminders(FlakyDatabase(env, float("inf")))
    env.lease_runs_out()
    assert env.run_reminders(worker="w2").sent == 1
    # Nothing recorded the confirmation, so this is the one marked repeat, not a loop.
    assert len(env.telegram.sent) == 2 and reminders.MAYBE_REPEATED in env.telegram.texts()[1]
    env.lease_runs_out()
    assert env.run_reminders().claimed == 0


def test_a_late_confirmation_corrects_an_unknown_outcome(env: SafetyEnv) -> None:
    ada = env.subscriber(min_score=85)
    env.alerts(ada, reminders_enabled=True)
    env.generate()
    env.follow_up(ada)

    def lease_ends_while_telegram_is_slow() -> None:
        env.lease_runs_out()
        with env.factory() as session, session.begin():
            delivery.recover_leases(session, env.settings, env.clock())
            reminders.recover_leases(session, env.settings, env.clock())

    env.telegram.script = [lease_ends_while_telegram_is_slow]
    assert env.deliver().sent == 1
    assert alert(env).status == "sent" and alert(env).provider_message_id
    env.telegram.script = [lease_ends_while_telegram_is_slow]
    assert env.run_reminders().sent == 1
    assert reminder(env).status == "sent"
    env.lease_runs_out()
    env.deliver()
    env.run_reminders()
    assert len(env.telegram.sent) == 2


# --- B. rate limits, exhaustion, configuration ------------------------------------------------------


@pytest.mark.usefixtures("one_each")
def test_reminders_honour_a_rate_limit_and_keep_their_attempts(env: SafetyEnv) -> None:
    ada = env.linked_user()
    for company in ("Acme", "Globex", "Initech"):
        env.follow_up(ada, company)
    env.telegram.script = [tg_error(RATE_LIMITED, 429, "Too Many Requests", retry_after=300)]
    result = env.run_reminders(remaining=60)
    assert result.stopped == "backpressure" and (result.retrying, result.released) == (1, 2)
    assert env.telegram.sent == [] and max(env.ticks.sleeps, default=0) < 60
    rows = env.reminder_rows()
    assert {r.attempt_count for r in rows} == {0}
    assert all(r.deliver_at >= env.clock() + timedelta(seconds=299) for r in rows)
    env.clock.advance(minutes=6)
    assert env.run_reminders().sent == 3


def test_confirmed_failures_are_retried_until_attempts_run_out(
    catalogue: sessionmaker[Session],
) -> None:
    env = SafetyEnv(catalogue, notify_max_attempts=3)
    ada = env.linked_user()
    app = env.follow_up(ada)
    refused = tg_error(RETRYABLE, 0, "network error (ConnectError)")
    env.telegram.script = [refused] * 9
    for _ in range(5):
        env.run_reminders()
        env.clock.advance(hours=1)
    row = reminder(env)
    assert (row.status, row.status_reason, row.attempt_count) == ("failed", "attempts_exhausted", 3)
    assert len(env.telegram.script) == 6 and env.telegram.sent == []
    (shown,) = env.client.get(f"{APPS}/{app['id']}", headers=ada).json()["reminders"]
    assert shown["status"] == "failed"  # visible, not silent


def test_a_worker_that_keeps_dying_does_not_retry_for_ever(
    catalogue: sessionmaker[Session],
) -> None:
    env = SafetyEnv(catalogue, notify_max_attempts=2)
    env.follow_up(env.linked_user())
    for _ in range(2):
        with env.factory() as session, session.begin():
            batch = reminders.claim(
                session, env.settings, env.clock(), "dead", 10, reminders.ReminderResult()
            )
            assert len(batch) == 1
        env.lease_runs_out()
        with env.factory() as session, session.begin():
            reminders.recover_leases(session, env.settings, env.clock())
    assert (reminder(env).status, reminder(env).status_reason) == ("failed", "attempts_exhausted")


def context(env: SafetyEnv, client: Any = None) -> TaskContext:
    return TaskContext(
        registry=build_default_registry(),
        pipeline_factory=lambda: None,  # type: ignore[arg-type,return-value]
        settings=env.settings,
        session_factory=env.factory,
        now=env.clock,
        worker_id="worker-1",
        telegram_factory=lambda: client or env.telegram,
        monotonic=env.ticks.monotonic,
        sleep=env.ticks.sleep,
    )


def test_a_wrong_token_keeps_every_reminder(env: SafetyEnv) -> None:
    ada = env.linked_user()
    env.follow_up(ada)
    env.follow_up(ada, "Globex")
    env.telegram.script = [tg_error(CONFIGURATION, 401, "Unauthorized")]
    with pytest.raises(TaskFailed, match="rejected the bot token"):
        HANDLERS["application_reminders"](context(env), {})
    assert {(r.status, r.attempt_count) for r in env.reminder_rows()} == {("pending", 0)}
    env.clock.advance(hours=2)
    assert env.run_reminders().sent == 2


# --- the same through the real client ---------------------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        lambda request: (_ for _ in ()).throw(httpx.ReadTimeout("late")),
        lambda request: (_ for _ in ()).throw(httpx.RemoteProtocolError("closed")),
        lambda request: httpx.Response(502, json={"ok": False, "error_code": 502}),
        lambda request: httpx.Response(200, content=b"<html>"),
    ],
    ids=["timeout", "disconnect", "bad gateway", "unreadable"],
)
def test_a_lost_answer_through_the_real_client(
    env: SafetyEnv, answer: Callable[[httpx.Request], httpx.Response]
) -> None:
    ada = env.subscriber(min_score=85)
    env.alerts(ada, reminders_enabled=True)
    env.generate()
    env.follow_up(ada)
    accepted: list[str] = []

    def telegram(request: httpx.Request) -> httpx.Response:
        accepted.append(request.url.path)
        return answer(request)

    client = TelegramClient(TOKEN, transport=httpx.MockTransport(telegram))
    for _ in range(4):
        HANDLERS["notifications_deliver"](context(env, client), {})
        HANDLERS["application_reminders"](context(env, client), {})
        env.clock.advance(hours=1)
    assert len(accepted) == 3  # the alert once; the reminder and its one repeat
    assert alert(env).status_reason == reminder(env).status_reason == UNKNOWN_OUTCOME


# --- C. switches, and whose message it is -------------------------------------------------------------


def test_delivery_is_off_unless_configured(env: SafetyEnv) -> None:
    def keys(**values: Any) -> set[str]:
        settings = Settings(_env_file=None, environment="test", **values)
        planned = {t.task_key for t in plan_schedules(build_default_registry(), settings)}
        return planned & {
            "notifications:generate",
            "notifications:deliver",
            "applications:reminders",
        }

    alerts = {"notifications:generate", "notifications:deliver"}
    assert Settings(_env_file=None, environment="test").application_reminders_enabled is False
    assert keys() == set()
    assert keys(application_reminders_enabled=True) == set()  # not switched on
    token_only = {**TELEGRAM, "screed_alerts_enabled": None}
    assert keys(application_reminders_enabled=True, **token_only) == set()
    assert keys(**TELEGRAM) == alerts  # alerts do not turn reminders on
    assert keys(application_reminders_enabled=True, **TELEGRAM) == alerts | {
        "applications:reminders"
    }
    # A task left over from an earlier configuration sends nothing either.
    env.follow_up(env.linked_user())
    env.settings = env.settings.model_copy(update={"application_reminders_enabled": False})
    with pytest.raises(TaskSkipped):
        HANDLERS["application_reminders"](context(env), {})
    unconfigured = context(env)
    unconfigured.telegram_factory = lambda: None
    with pytest.raises(TaskFailed, match="telegram_not_configured"):
        HANDLERS["notifications_deliver"](unconfigured, {})
    assert env.telegram.sent == []


def _disable_account(env: SafetyEnv, ada: dict[str, str]) -> None:
    with env.factory() as session, session.begin():
        session.execute(update(User).values(status="disabled"))


def _move_chat_to_bob(env: SafetyEnv, ada: dict[str, str]) -> None:
    """Ada's row now points at a chat that belongs to Bob."""
    bob = env.user("bob@example.com")
    env.client.delete("/v1/me/telegram", headers=ada)
    env.link(bob, 1001)
    env.telegram.sent.clear()


@pytest.mark.parametrize(
    ("change", "alert_reason", "reminder_reason"),
    [
        (
            lambda env, ada: env.alerts(ada, enabled=False, reminders_enabled=False),
            "alerts_disabled",
            "reminders_disabled",
        ),
        (_disable_account, "account_inactive", "account_inactive"),
        (
            lambda env, ada: env.client.delete("/v1/me/telegram", headers=ada),
            "channel_inactive",
            "no_active_channel",
        ),
        (_move_chat_to_bob, "channel_inactive", "no_active_channel"),
    ],
    ids=["consent withdrawn", "account disabled", "unlinked", "chat now another user's"],
)
def test_nothing_leaves_after_the_situation_changed(
    env: SafetyEnv,
    monkeypatch: pytest.MonkeyPatch,
    change: Callable[[SafetyEnv, dict[str, str]], Any],
    alert_reason: str,
    reminder_reason: str,
) -> None:
    """The change happens after the claim and before the message."""
    ada = env.subscriber(min_score=85)
    env.alerts(ada, reminders_enabled=True)
    env.generate()
    env.follow_up(ada)
    wait, changed = SendThrottle.wait, []

    def change_first(self: SendThrottle, chat_id: Any) -> float:
        if not changed:
            changed.append(change(env, ada))
        return wait(self, chat_id)

    with env.factory() as session:
        batch = reminders.claim(
            session, env.settings, env.clock(), "w1", 10, reminders.ReminderResult()
        )
        session.commit()
    monkeypatch.setattr(SendThrottle, "wait", change_first)
    result = env.deliver()
    assert (result.claimed, result.sent, result.cancelled) == (1, 0, 1)
    throttle = SendThrottle(100, 0, monotonic=env.ticks.monotonic, sleep=env.ticks.sleep)
    reminders._send_batch(
        env.factory,
        env.settings,
        env.telegram,  # type: ignore[arg-type]
        batch,
        env.clock,
        "w1",
        throttle,
        lambda: 100,
        reminders.ReminderResult(),
    )
    assert env.telegram.sent == []
    assert (alert(env).status, alert(env).status_reason) == ("cancelled", alert_reason)
    assert (reminder(env).status, reminder(env).status_reason) == ("cancelled", reminder_reason)


def test_a_pause_after_the_claim_holds_the_messages(env: SafetyEnv) -> None:
    ada = env.subscriber(min_score=85)
    env.alerts(ada, reminders_enabled=True)
    env.generate()
    env.follow_up(ada)
    until = iso(env.clock() + timedelta(hours=5))
    batches = []
    with env.factory() as session:
        alerts_, reminders_ = delivery.DeliveryResult(), reminders.ReminderResult()
        now = env.clock()
        batches.append(delivery.claim(session, env.settings, now, "w1", 10, alerts_))
        batches.append(reminders.claim(session, env.settings, now, "w1", 10, reminders_))
        session.commit()
    env.client.post("/v1/me/notifications/pause", headers=ada, json={"until": until})
    throttle = SendThrottle(100, 0, monotonic=env.ticks.monotonic, sleep=env.ticks.sleep)
    for module, batch, result in zip(
        (delivery, reminders), batches, (alerts_, reminders_), strict=True
    ):
        module._send_batch(  # type: ignore[attr-defined]
            env.factory,
            env.settings,
            env.telegram,
            batch,
            env.clock,
            "w1",
            throttle,
            lambda: 100,
            result,
        )
    assert env.telegram.sent == []
    assert env.deliver().rescheduled == 1 and env.run_reminders().claimed == 0
    assert iso(reminder(env).deliver_at) == until
    env.clock.advance(hours=6)
    assert env.deliver().sent == 1 and env.run_reminders().sent == 1


def test_messages_reach_only_their_own_user(env: SafetyEnv) -> None:
    ada = env.subscriber(min_score=85)
    bob = env.subscriber("bob@example.com", tg=2002, min_score=85)
    eve = env.linked_user("eve@example.com", tg=3003, reminders=False)
    env.alerts(ada, reminders_enabled=True)
    for headers, company in ((ada, "AdaCorp"), (bob, "BobCorp"), (eve, "EveCorp")):
        env.follow_up(headers, company)
    env.generate()
    env.telegram.script = ["lost", tg_error(BLOCKED, 403, "Forbidden: bot was blocked")]
    for _ in range(4):
        env.run_reminders()
        env.deliver()
        env.clock.advance(hours=1)
    by_chat: dict[int, str] = {}
    for m in env.telegram.sent:
        by_chat[m["chat_id"]] = by_chat.get(m["chat_id"], "") + m["text"]
    # Ada opted in to both, Bob to alerts, Eve to nothing.
    assert "BobCorp" not in str(by_chat) and "EveCorp" not in str(by_chat)
    assert "AdaCorp" not in by_chat.get(2002, "") and 3003 not in by_chat
    with env.factory() as session:
        wrong = session.scalar(
            select(func.count())
            .select_from(Notification)
            .join(NotificationChannel, NotificationChannel.id == Notification.channel_id)
            .where(NotificationChannel.user_id != Notification.user_id)
        )
        assert wrong == 0
        owners = session.execute(
            select(ApplicationReminder.user_id, Application.user_id).join(Application)
        ).all()
    assert owners and all(isinstance(a, UUID) and a == b for a, b in owners)


def test_two_workers_send_one_message(env: SafetyEnv) -> None:
    """The second run starts while the first is waiting for Telegram."""
    ada = env.subscriber(min_score=85)
    env.alerts(ada, reminders_enabled=True)
    env.generate()
    env.follow_up(ada)
    env.telegram.script = [lambda: env.deliver(worker="w2")]
    assert env.deliver(worker="w1").sent == 1
    env.telegram.script = [lambda: env.run_reminders(worker="w2")]
    assert env.run_reminders(worker="w1").sent == 1
    assert len(env.telegram.sent) == 2


def test_a_message_whose_lease_was_lost_is_not_sent_by_the_old_worker(env: SafetyEnv) -> None:
    env.subscriber()  # six alerts in one message
    env.generate()
    result = delivery.DeliveryResult()
    with env.factory() as session:
        (out,) = delivery.claim(session, env.settings, env.clock(), "w1", 10, result)
        session.commit()
    with env.factory() as session, session.begin():  # one of them was taken over
        session.execute(
            update(Notification)
            .where(Notification.id == out.message.notification_ids[0])
            .values(lease_owner="w2")
        )
    with env.factory() as session, session.begin():
        assert not delivery.begin_send(session, env.settings, out, "w1", env.clock(), result)
    assert (result.lost_leases, result.released) == (1, 5)
    assert env.statuses() == {"processing": 1, "pending": 5}

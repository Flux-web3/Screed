"""Reminders and alerts under edits, races, outages and restarts (D-097).

Every case runs on PostgreSQL with the fake Telegram of ``test_delivery_safety``.
The races are real: separate connections, made deterministic by holding a
transaction open and waiting until the other side is blocked on it.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import create_engine, func, select, text, update
from sqlalchemy.orm import Session, sessionmaker
from test_accounts_postgres import ADMIN_TOKEN
from test_applications_postgres import APPS, iso
from test_delivery_safety_postgres import (
    Killed,
    SafetyEnv,
    _move_chat_to_bob,
    catalogue,
    context,
    one_each,
    reminder,
)
from test_notifications_postgres import BLOCKED, RETRYABLE, TOKEN, FakeTelegram, tg_error

from screed_api.applications import reminders, service
from screed_api.auth.service import REMINDERS_CHOSEN, prune_auth_records
from screed_api.ingestion.registry import ConnectorRegistry
from screed_api.models import (
    Application,
    ApplicationInterview,
    ApplicationReminder,
    Notification,
    NotificationChannel,
    SecurityAuditEvent,
    TaskRun,
    User,
    UserNotificationSettings,
    WorkerHeartbeat,
)
from screed_api.notifications.outcomes import MAX_UNKNOWN_IN_A_ROW, Breaker
from screed_api.telegram.client import (
    BAD_REQUEST,
    INVALID_CHAT,
    RATE_LIMITED,
    UNKNOWN_OUTCOME,
    SendThrottle,
    TelegramClient,
)
from screed_api.worker.runner import Worker
from screed_api.worker.tasks import HANDLERS

pytestmark = pytest.mark.postgres
__all__ = ["catalogue", "one_each"]

REPEAT = reminders.MAYBE_REPEATED
ADMIN = {"Authorization": f"Bearer {ADMIN_TOKEN}"}


class HardEnv(SafetyEnv):
    def claimed(self, worker: str = "w0") -> list[reminders.Outbound]:
        """What a worker holds that has not sent anything yet."""
        with self.factory() as session, session.begin():
            return reminders.claim(
                session, self.settings, self.clock(), worker, 100, reminders.ReminderResult()
            )

    def send(self, batch: list[reminders.Outbound], worker: str = "w0") -> reminders.ReminderResult:
        result = reminders.ReminderResult()
        throttle = SendThrottle(100, 0, monotonic=self.ticks.monotonic, sleep=self.ticks.sleep)
        reminders._send_batch(
            self.factory,
            self.settings,
            self.telegram,  # type: ignore[arg-type]
            batch,
            self.clock,
            worker,
            throttle,
            lambda: 1000,
            result,
        )
        return result

    def interview(self, headers: dict[str, str], app_id: str, **ahead: float) -> str:
        response = self.client.post(
            f"{APPS}/{app_id}/interviews",
            headers=headers,
            json={"scheduled_at": iso(self.clock() + timedelta(**ahead)), "kind": "video"},
        )
        assert response.status_code == 201, response.text
        return response.json()["interviews"][-1]["id"]

    def edit_interview(
        self, headers: dict[str, str], app_id: str, interview_id: str, **v: Any
    ) -> None:
        url = f"{APPS}/{app_id}/interviews/{interview_id}"
        response = self.client.patch(url, headers=headers, json=v)
        assert response.status_code == 200, response.text

    def custom(self, headers: dict[str, str], app_id: str, at: datetime, note: str = "") -> Any:
        body = {"remind_at": iso(at), "note": note or None}
        return self.client.post(f"{APPS}/{app_id}/reminders", headers=headers, json=body)

    def toggle(self, headers: dict[str, str]) -> None:
        for value in (False, True):
            assert self.alerts(headers, reminders_enabled=value).status_code == 200

    def reminder_rows(self, **where: Any) -> list[ApplicationReminder]:
        return sorted(super().reminder_rows(**where), key=lambda r: r.remind_at)

    def states(self) -> list[tuple[str, str | None]]:
        return [(r.status, r.status_reason) for r in self.reminder_rows()]

    def sql(self, statement: str, **values: Any) -> None:
        with self.factory() as session, session.begin():
            session.execute(text(statement), values)

    def health(self) -> dict[str, Any]:
        response = self.client.get("/v1/admin/notifications/health", headers=ADMIN)
        assert response.status_code == 200
        return response.json()["reminders"]

    @contextmanager
    def editing(self, app_id: str) -> Iterator[tuple[Session, Application]]:
        """A request that has the application open and has not committed yet."""
        with self.factory() as session, session.begin():
            app = session.get(Application, UUID(app_id))
            assert app is not None
            yield session, app

    def wait_until_blocked(self, count: int = 1) -> None:
        """Until ``count`` connections wait for a lock that another one holds."""
        waiting = text(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
            " AND cardinality(pg_blocking_pids(pid)) > 0"
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            with self.factory() as session:
                if (session.scalar(waiting) or 0) >= count:
                    return
            time.sleep(0.02)
        raise AssertionError("nobody is waiting: the two sides do not exclude each other")


class Background:
    """Work on another thread; ``join`` re-raises what went wrong there."""

    def __init__(self, *work: Callable[[], Any]) -> None:
        self.results: list[Any] = [None] * len(work)
        self.errors: list[BaseException] = []

        def run(index: int, job: Callable[[], Any]) -> None:
            try:
                self.results[index] = job()
            except BaseException as error:  # noqa: BLE001 - shown by join
                self.errors.append(error)

        self.threads = [
            threading.Thread(target=run, args=(i, job), daemon=True) for i, job in enumerate(work)
        ]
        for thread in self.threads:
            thread.start()

    def join(self) -> list[Any]:
        for thread in self.threads:
            thread.join(30)
            assert not thread.is_alive(), "stuck"
        if self.errors:
            raise self.errors[0]
        return self.results


@pytest.fixture()
def env(catalogue: sessionmaker[Session]) -> Iterator[HardEnv]:  # noqa: F811
    """With enough connections for every thread of a race to have its own."""
    url = catalogue.kw["bind"].url
    engine = create_engine(url, pool_size=12)
    yield HardEnv(sessionmaker(bind=engine, autoflush=False, expire_on_commit=False))
    engine.dispose()


# --- 1. the time changes while a reminder is being delivered -----------------------------------------


def test_a_follow_up_moved_while_its_message_is_leaving(env: HardEnv) -> None:
    ada = env.linked_user()
    app = env.follow_up(ada)
    new = env.clock() + timedelta(days=3)
    env.telegram.script = [lambda: env.patch(ada, app["id"], next_follow_up_at=iso(new))]
    assert env.run_reminders().sent == 1
    old, fresh = env.reminder_rows()
    assert old.status == "sent"  # confirmed after the edit had taken it out of the queue
    assert (fresh.status, fresh.remind_at) == ("pending", new)
    env.clock.advance(days=3)
    env.run_reminders()
    assert len(env.telegram.sent) == 2 and REPEAT not in "".join(env.telegram.texts())


@pytest.mark.parametrize("kind", ["follow_up", "interview"])
def test_a_crashed_worker_cannot_send_the_old_time(env: HardEnv, kind: str) -> None:
    ada = env.linked_user()
    app = env.manual(ada)
    if kind == "follow_up":
        env.patch(ada, app["id"], next_follow_up_at=iso(env.clock()))
    else:
        interview = env.interview(ada, app["id"], hours=20)
    held = env.claimed()
    assert len(held) == 1
    due = env.clock() + timedelta(days=9)
    if kind == "follow_up":
        env.patch(ada, app["id"], next_follow_up_at=iso(due))
    else:
        moved = iso(due + timedelta(days=1))
        env.edit_interview(ada, app["id"], interview, scheduled_at=moved)
    # The old worker wakes up late; others run meanwhile.
    assert env.send(held).lost_leases == 1
    env.lease_runs_out()
    assert env.run_reminders(worker="w1").claimed == 0
    assert env.send(held).sent == 0 and env.telegram.sent == []
    # An interview this far ahead also gets one to prepare for it.
    waiting = 1 if kind == "follow_up" else 2
    assert env.states() == [("cancelled", "rescheduled"), *[("pending", None)] * waiting]
    env.clock.value = due
    assert env.run_reminders(worker="w1").sent == waiting
    assert len(env.telegram.sent) == 1


Change = Callable[[HardEnv, Session, Application], Any]
OPEN_EDITS: dict[str, tuple[str, Change]] = {
    "moved": (
        "follow_up",
        lambda env, session, app: service.update_application(
            session,
            env.settings,
            app,
            {"next_follow_up_at": env.clock() + timedelta(days=2)},
            env.clock(),
            actor=app.user_id,
        ),
    ),
    "cleared": (
        "follow_up",
        lambda env, session, app: service.update_application(
            session,
            env.settings,
            app,
            {"next_follow_up_at": None},
            env.clock(),
            actor=app.user_id,
        ),
    ),
    "withdrawn": (
        "follow_up",
        lambda env, session, app: service.update_application(
            session, env.settings, app, {"status": "withdrawn"}, env.clock(), actor=app.user_id
        ),
    ),
    "interview cancelled": (
        "interview",
        lambda env, session, app: service.update_interview(
            session,
            env.settings,
            app,
            session.scalars(select(ApplicationInterview.id)).one(),
            {"status": "cancelled"},
            env.clock(),
            actor=app.user_id,
        ),
    ),
    "deleted": ("follow_up", lambda env, session, app: (session.delete(app), session.flush())),
}


@pytest.mark.parametrize("name", OPEN_EDITS)
def test_an_edit_under_way_is_waited_for_and_respected(env: HardEnv, name: str) -> None:
    kind, change = OPEN_EDITS[name]
    ada = env.linked_user()
    app = env.manual(ada)
    if kind == "follow_up":
        env.patch(ada, app["id"], next_follow_up_at=iso(env.clock()))
    else:
        env.interview(ada, app["id"], hours=20)
    held = env.claimed()
    with env.editing(app["id"]) as (session, row):
        change(env, session, row)
        worker = Background(lambda: env.send(held))
        env.wait_until_blocked()
        assert env.telegram.sent == []
    (result,) = worker.join()
    assert (result.sent, result.lost_leases) == (0, 1) and env.telegram.sent == []


def test_an_edit_waits_for_a_check_under_way_and_then_knows_it_left(env: HardEnv) -> None:
    ada = env.linked_user()
    app = env.follow_up(ada)
    (out,) = env.claimed()
    new = env.clock() + timedelta(days=2)
    result = reminders.ReminderResult()
    with env.factory() as session, session.begin():
        assert reminders.begin_send(session, env.settings, out, "w0", env.clock(), result)
        edit = Background(lambda: env.patch(ada, app["id"], next_follow_up_at=iso(new)))
        env.wait_until_blocked()
    assert edit.join()[0].status_code == 200
    # The worker dies here. The old reminder may have arrived and is not repeated: its
    # time is no longer right. The new one is unaffected.
    old, fresh = env.reminder_rows()
    assert (old.status, old.last_error_code) == ("cancelled", UNKNOWN_OUTCOME)
    env.lease_runs_out()
    assert env.run_reminders(worker="w1").claimed == 0
    assert (fresh.status, fresh.remind_at, fresh.last_error_code) == ("pending", new, None)


def test_simultaneous_edits_leave_one_reminder_for_the_final_time(env: HardEnv) -> None:
    ada = env.linked_user()
    app = env.follow_up(ada)
    times = [env.clock() + timedelta(days=n) for n in (1, 2, 3)]
    with env.editing(app["id"]) as (session, row):
        service.lock(session, row)
        edits = Background(
            *(lambda t=t: env.patch(ada, app["id"], next_follow_up_at=iso(t)) for t in times),
            lambda: env.patch(ada, app["id"], notes="unrelated"),
        )
        env.wait_until_blocked(4)
    assert [r.status_code for r in edits.join()] == [200] * 4
    detail = env.client.get(f"{APPS}/{app['id']}", headers=ada).json()
    (active,) = env.reminder_rows(status="pending")
    assert active.remind_at == datetime.fromisoformat(detail["next_follow_up_at"])
    assert active.remind_at in times and detail["notes"] == "unrelated"


def test_closing_wins_over_a_simultaneous_new_time(env: HardEnv) -> None:
    ada = env.linked_user()
    app = env.follow_up(ada)
    with env.editing(app["id"]) as (session, row):
        OPEN_EDITS["withdrawn"][1](env, session, row)
        later = iso(env.clock() + timedelta(days=1))
        edit = Background(lambda: env.patch(ada, app["id"], next_follow_up_at=later))
        env.wait_until_blocked()
    assert edit.join()[0].status_code == 200
    assert env.reminder_rows(status="pending") == []


def test_simultaneous_additions_do_not_collide(env: HardEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada)
    at = env.clock() + timedelta(days=1)
    meeting = {"scheduled_at": iso(env.clock() + timedelta(days=3)), "kind": "video"}
    url = f"{APPS}/{app['id']}/interviews"
    with env.editing(app["id"]) as (session, row):
        service.lock(session, row)
        adding = Background(
            lambda: env.custom(ada, app["id"], at),
            lambda: env.custom(ada, app["id"], at),
            lambda: env.client.post(url, headers=ada, json=meeting),
            lambda: env.client.post(url, headers=ada, json=meeting),
        )
        env.wait_until_blocked(4)
    assert [r.status_code for r in adding.join()] == [201] * 4
    assert len(env.reminder_rows(kind="custom")) == 1
    assert len(env.reminder_rows(kind="interview")) == 2  # two interviews, one each


@pytest.mark.usefixtures("one_each")
def test_edits_switches_and_workers_all_at_once(env: HardEnv) -> None:
    """No order of events may deadlock, send one reminder twice or leave two active."""
    ada = env.linked_user()
    apps = [env.follow_up(ada, f"Corp{n}x")["id"] for n in range(6)]
    start = threading.Barrier(8)

    def together(work: Callable[[], Any]) -> Callable[[], Any]:
        def run() -> None:
            start.wait(10)
            work()

        return run

    def edit(offset: int) -> None:
        for n, app_id in enumerate(apps[offset::2]):
            later = iso(env.clock() + timedelta(days=1, minutes=n))
            assert env.patch(ada, app_id, next_follow_up_at=later).status_code == 200
            assert env.patch(ada, app_id, follow_up_note=f"note {n}").status_code == 200

    Background(
        *(together(lambda w=w: env.run_reminders(worker=f"w{w}")) for w in range(4)),
        together(lambda: edit(0)),
        together(lambda: edit(1)),
        together(lambda: env.toggle(ada)),
        together(lambda: env.toggle(ada)),
    ).join()
    now_due = env.telegram.texts()
    assert len(now_due) == len(set(now_due)) <= 6 and REPEAT not in "".join(now_due)
    env.toggle(ada)
    env.clock.advance(days=1, hours=1)
    env.telegram.sent.clear()
    env.run_reminders(worker="late")
    assert sorted(t.split("Corp")[1][0] for t in env.telegram.texts()) == list("012345")
    assert {r.status for r in env.reminder_rows()} <= {"sent", "cancelled"}


# --- 2. the last check --------------------------------------------------------------------------------


def _set(table: str, assignment: str) -> Callable[[HardEnv, dict[str, str], str], Any]:
    """A change that leaves the reminder alone, as older code or an operator would."""
    return lambda env, ada, app: env.sql(f"UPDATE {table} SET {assignment}")  # noqa: S608


LAST_MOMENT: dict[str, tuple[str, Any, str]] = {
    "rejected": ("follow_up", _set("applications", "status='rejected'"), "application_rejected"),
    "withdrawn": ("custom", _set("applications", "status='withdrawn'"), "application_withdrawn"),
    "follow-up cleared": (
        "follow_up",
        _set("applications", "next_follow_up_at=NULL"),
        "follow_up_cleared",
    ),
    "follow-up moved": (
        "follow_up",
        _set("applications", "next_follow_up_at=next_follow_up_at + interval '1 day'"),
        "rescheduled",
    ),
    "interview cancelled": (
        "interview",
        _set("application_interviews", "status='cancelled'"),
        "interview_not_upcoming",
    ),
    "interview completed": (
        "interview",
        _set("application_interviews", "status='completed'"),
        "interview_not_upcoming",
    ),
    "interview over": (
        "interview",
        _set("application_interviews", "scheduled_at=scheduled_at - interval '2 days'"),
        "interview_not_upcoming",
    ),
    "interview moved": (
        "interview",
        _set("application_interviews", "scheduled_at=scheduled_at + interval '9 days'"),
        "rescheduled",
    ),
    "switched off": (
        "custom",
        _set("user_notification_settings", "reminders_enabled=false"),
        "reminders_disabled",
    ),
    "choice not on record": (
        "custom",
        lambda env, ada, app: env.sql("DELETE FROM security_audit_events"),
        "reminders_disabled",
    ),
    "account disabled": ("custom", _set("users", "status='disabled'"), "account_inactive"),
    "chat blocked": (
        "custom",
        _set("notification_channels", "status='blocked'"),
        "no_active_channel",
    ),
    "chat changed": ("custom", _set("notification_channels", "address='4004'"), "channel_inactive"),
}


@pytest.mark.parametrize("name", LAST_MOMENT)
def test_everything_is_checked_again_just_before_sending(env: HardEnv, name: str) -> None:
    kind, change, reason = LAST_MOMENT[name]
    ada = env.linked_user()
    app = env.manual(ada)
    if kind == "follow_up":
        env.patch(ada, app["id"], next_follow_up_at=iso(env.clock()))
    elif kind == "interview":
        env.interview(ada, app["id"], hours=20)
    else:
        env.custom(ada, app["id"], env.clock() + timedelta(minutes=1))
        env.clock.advance(minutes=1)
    held = env.claimed()
    assert len(held) == 1
    change(env, ada, app["id"])
    result = env.send(held)
    assert env.telegram.sent == [] and (result.sent, result.cancelled) == (0, 1)
    assert env.states() == [("cancelled", reason)]


def test_quiet_hours_that_begin_after_the_claim(env: HardEnv) -> None:
    ada = env.linked_user()
    env.follow_up(ada)
    held = env.claimed()  # 09:00 UTC
    env.alerts(ada, quiet_hours_start="08:00", quiet_hours_end="10:00", timezone="UTC")
    assert env.send(held).released == 1 and env.telegram.sent == []
    assert reminder(env).deliver_at == env.clock().replace(hour=10)
    env.clock.advance(hours=1)
    assert env.run_reminders().sent == 1


def test_the_message_says_what_is_true_when_it_leaves(env: HardEnv) -> None:
    ada = env.linked_user()
    app = env.follow_up(ada)
    held = env.claimed()
    env.patch(ada, app["id"], job_title="Lead Engineer", follow_up_note="Call Grace")
    assert env.send(held).sent == 1
    (message,) = env.telegram.texts()
    assert "Lead Engineer" in message and "Call Grace" in message


# --- 3. one repeat, whatever happens in between ------------------------------------------------------


def _again(env: HardEnv, ada: dict[str, str], app: str, how: str) -> None:
    if how == "switch":
        env.toggle(ada)
    elif how == "note":
        env.patch(ada, app, follow_up_note=f"note {uuid4().hex[:5]}")
    elif how == "other field":
        env.patch(ada, app, notes=uuid4().hex)
    elif how == "pause":
        until = iso(env.clock() + timedelta(minutes=5))
        env.client.post("/v1/me/notifications/pause", headers=ada, json={"until": until})
        env.client.post("/v1/me/notifications/resume", headers=ada)
    elif how == "close and reopen":
        env.patch(ada, app, status="withdrawn")
        env.patch(ada, app, status="applied")
    elif how == "relink":
        env.client.delete("/v1/me/telegram", headers=ada)
        env.link(ada, 1001)


@pytest.mark.parametrize(
    "how", ["nothing", "switch", "note", "other field", "pause", "close and reopen", "relink"]
)
@pytest.mark.parametrize("ending", ["lost", "killed"])
def test_a_reminder_is_repeated_once_and_says_so(env: HardEnv, how: str, ending: str) -> None:
    ada = env.linked_user()
    app = env.follow_up(ada)
    for n in range(5):  # five workers, one after the other
        env.telegram.script = [ending]
        try:
            env.run_reminders(worker=f"w{n}")
        except Killed:
            pass
        env.telegram.script = []
        _again(env, ada, app["id"], how)
        env.clock.advance(minutes=20)
    texts = [t for t in env.telegram.texts() if "Follow-up due" in t]
    assert [REPEAT in t for t in texts] == [False, True]
    assert env.states() == [("failed", UNKNOWN_OUTCOME)]


@pytest.mark.parametrize("how", ["switch", "cancel and add again"])
def test_a_custom_reminder_is_repeated_once_too(env: HardEnv, how: str) -> None:
    ada = env.linked_user()
    app = env.manual(ada)["id"]
    at = env.clock() + timedelta(hours=1)
    env.custom(ada, app, at)
    env.clock.advance(hours=1)

    def meanwhile() -> None:  # while the message is on its way
        if how == "switch":
            env.toggle(ada)
        else:
            url = f"{APPS}/{app}/reminders/{reminder(env).id}"
            assert env.client.delete(url, headers=ada).status_code in (200, 204)
            env.clock.advance(minutes=-30)  # the time is still ahead for this request
            assert env.custom(ada, app, at).status_code == 201
            env.clock.advance(minutes=30)

    def lost_meanwhile() -> None:
        meanwhile()
        FakeTelegram.send_message(env.telegram, 1001, "Reminder (first)")
        raise tg_error(UNKNOWN_OUTCOME, 0, "timeout")

    env.telegram.script = [lost_meanwhile, "lost", "lost", "lost"]
    for _ in range(4):
        env.run_reminders()
        env.clock.advance(minutes=10)
    assert len(env.telegram.sent) == 2 and REPEAT in env.telegram.texts()[1]
    assert env.states() == [("failed", UNKNOWN_OUTCOME)]


def test_a_repeat_taken_back_while_it_leaves_is_the_last(env: HardEnv) -> None:
    ada = env.linked_user()
    env.follow_up(ada)
    env.telegram.script = ["lost"]
    env.run_reminders()
    env.clock.advance(minutes=10)

    def toggled_then_killed() -> None:
        env.toggle(ada)
        raise Killed

    env.telegram.script = [toggled_then_killed]
    with pytest.raises(Killed):
        env.run_reminders()
    assert env.states() == [("failed", UNKNOWN_OUTCOME)]
    env.lease_runs_out()
    assert env.run_reminders(worker="w2").claimed == 0


def test_confirmed_failures_before_do_not_use_up_the_repeat(env: HardEnv) -> None:
    env.follow_up(env.linked_user())
    refused = tg_error(RETRYABLE, 0, "network error (ConnectError)")
    env.telegram.script = [refused] * (env.settings.notify_max_attempts - 1) + ["lost", "lost"]
    for _ in range(12):
        env.run_reminders()
        env.clock.advance(hours=2)
    assert [REPEAT in t for t in env.telegram.texts()] == [False, True]
    assert env.states() == [("failed", UNKNOWN_OUTCOME)]


def test_the_repeat_is_checked_like_the_first(env: HardEnv) -> None:
    ada = env.linked_user()
    app = env.follow_up(ada)

    def done_then_lost() -> None:
        env.patch(ada, app["id"], next_follow_up_at=None)
        FakeTelegram.send_message(env.telegram, 1001, "first")
        raise tg_error(UNKNOWN_OUTCOME, 0, "timeout")

    env.telegram.script = [done_then_lost]
    env.run_reminders()
    env.clock.advance(hours=1)
    assert env.run_reminders().claimed == 0
    assert len(env.telegram.sent) == 1 and env.states() == [("cancelled", "follow_up_cleared")]


@pytest.mark.parametrize("repeat", ["claimed", "leaving"])
def test_a_confirmation_that_arrives_during_the_repeat(env: HardEnv, repeat: str) -> None:
    env.follow_up(env.linked_user())
    (first,) = env.claimed("slow")
    result = reminders.ReminderResult()
    with env.factory() as session, session.begin():
        assert reminders.begin_send(session, env.settings, first, "slow", env.clock(), result)
    env.lease_runs_out()

    def confirmed_late() -> None:
        with env.factory() as session, session.begin():
            reminders.record_sent(session, first, "slow", env.clock(), result)

    if repeat == "claimed":
        with env.factory() as session, session.begin():
            reminders.recover_leases(session, env.settings, env.clock())
        second = env.claimed("w1")
        assert len(second) == 1
        confirmed_late()
        assert env.send(second, "w1").sent == 0 and env.telegram.sent == []
    else:

        def late_and_lost() -> None:
            confirmed_late()
            raise tg_error(UNKNOWN_OUTCOME, 0, "timeout")

        env.telegram.script = [late_and_lost]
        env.run_reminders(worker="w1")
    assert env.states() == [("sent", "delivered")]
    env.lease_runs_out()
    assert env.run_reminders(worker="w2").claimed == 0


# --- 4. reminders come back when the reason has passed ----------------------------------------------


def test_custom_reminders_survive_switching_off_and_on(env: HardEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada)["id"]
    at = env.clock() + timedelta(days=2)
    env.custom(ada, app, at, "kept")
    env.custom(ada, app, at + timedelta(hours=1), "dropped by the user")
    dropped = env.reminder_rows()[1]
    env.client.delete(f"{APPS}/{app}/reminders/{dropped.id}", headers=ada)
    env.alerts(ada, reminders_enabled=False)
    assert env.states() == [
        ("cancelled", "reminders_disabled"),
        ("cancelled", service.CANCELLED_BY_USER),
    ]
    env.patch(ada, app, notes="an edit while off changes nothing")
    assert env.reminder_rows(status="pending") == []
    env.toggle(ada)
    assert env.states() == [("pending", "restored"), ("cancelled", service.CANCELLED_BY_USER)]
    env.clock.advance(days=2, hours=2)
    env.run_reminders()
    assert len(env.telegram.sent) == 1 and "kept" in env.telegram.texts()[0]


@pytest.mark.parametrize("stopped_by", ["user", "switch"])
def test_adding_a_cancelled_reminder_again_really_adds_it(env: HardEnv, stopped_by: str) -> None:
    ada = env.linked_user()
    app = env.manual(ada)["id"]
    at = env.clock() + timedelta(days=1)
    env.custom(ada, app, at, "first")
    if stopped_by == "user":
        env.client.delete(f"{APPS}/{app}/reminders/{reminder(env).id}", headers=ada)
    else:
        env.alerts(ada, reminders_enabled=False)
    again = env.custom(ada, app, at, "second")
    assert again.status_code == 201
    (shown,) = again.json()["reminders"]
    assert (shown["status"], shown["note"]) == ("pending", "second")
    assert [e["kind"] for e in again.json()["events"]].count("reminder_added") == 2
    env.alerts(ada, reminders_enabled=True)
    env.clock.advance(days=1)
    assert env.run_reminders().sent == 1 and "second" in env.telegram.texts()[0]


def test_a_reminder_set_before_opting_in(env: HardEnv) -> None:
    ada = env.linked_user(reminders=False)
    app = env.manual(ada)["id"]
    env.custom(ada, app, env.clock() + timedelta(hours=1))
    env.clock.advance(hours=1)
    env.run_reminders()
    assert env.telegram.sent == [] and env.states() == [("cancelled", "reminders_disabled")]
    env.alerts(ada, reminders_enabled=True)
    assert env.run_reminders().sent == 1


@pytest.mark.parametrize("why", [BLOCKED, INVALID_CHAT])
@pytest.mark.usefixtures("one_each")
def test_reminders_missed_while_telegram_was_blocked(env: HardEnv, why: str) -> None:
    ada = env.linked_user()
    first = env.follow_up(ada, "FirstCorp")["id"]
    env.custom(ada, first, env.clock() + timedelta(hours=1), "custom one")
    env.follow_up(ada, "SecondCorp")
    env.manual(ada, "LaterCorp", next_follow_up_at=iso(env.clock() + timedelta(hours=40)))
    env.telegram.script = [tg_error(why, 403, "Forbidden: bot was blocked by the user")]
    result = env.run_reminders()
    assert (result.failed, result.cancelled, result.sent) == (1, 1, 0)
    env.clock.advance(hours=2)
    for _ in range(3):  # nothing is tried while it stays blocked
        result = env.run_reminders()
        assert (result.claimed, result.restored) == (0, 0)
        env.clock.advance(minutes=5)
    assert env.telegram.sent == []
    assert ("cancelled", "no_active_channel") in env.states()  # visible, not silent
    env.message("/start")  # writing to the bot opens the chat again
    env.telegram.sent.clear()
    result = env.run_reminders()
    assert (result.restored, result.sent) == (3, 3)
    texts = "".join(env.telegram.texts())
    assert all(name in texts for name in ("FirstCorp", "SecondCorp", "custom one"))
    assert "LaterCorp" not in texts and REPEAT not in texts
    assert env.run_reminders().claimed == 0
    env.clock.advance(hours=39)
    assert env.run_reminders().sent == 1


def test_reminders_missed_too_long_ago_stay_missed(env: HardEnv) -> None:
    ada = env.linked_user()
    app = env.follow_up(ada)["id"]
    env.telegram.script = [tg_error(BLOCKED, 403, "Forbidden")]
    env.run_reminders()
    env.clock.advance(hours=49)
    env.message("/start")
    env.telegram.sent.clear()
    for change in (lambda: None, lambda: env.patch(ada, app, notes="x"), lambda: env.toggle(ada)):
        change()
        result = env.run_reminders()
        assert (result.restored, result.claimed) == (0, 0) and env.telegram.sent == []
        assert env.states() == [("failed", BLOCKED)]


def test_unblocking_does_not_bring_back_what_the_user_no_longer_wants(env: HardEnv) -> None:
    ada = env.linked_user()
    off, moved, closed = (env.follow_up(ada, name)["id"] for name in ("A", "B", "C"))
    env.telegram.script = [tg_error(BLOCKED, 403, "Forbidden")]
    env.run_reminders()
    env.patch(ada, off, next_follow_up_at=None)
    env.patch(ada, moved, next_follow_up_at=iso(env.clock() + timedelta(days=5)))
    env.patch(ada, closed, status="rejected")
    env.message("/start")
    env.telegram.sent.clear()
    env.run_reminders()
    assert env.telegram.sent == []
    env.clock.advance(days=5)
    assert env.run_reminders().sent == 1


def test_a_chat_that_moved_to_someone_else_gets_nothing_back(env: HardEnv) -> None:
    ada = env.linked_user()
    env.follow_up(ada, "AdaCorp")
    env.telegram.script = [tg_error(BLOCKED, 403, "Forbidden")]
    env.run_reminders()
    _move_chat_to_bob(env, ada)
    assert env.run_reminders().restored == 0 and env.telegram.sent == []
    # Ada connects another Telegram account: only that one hears of it.
    env.link(ada, 4004)
    env.telegram.sent.clear()
    assert env.run_reminders().sent == 1
    assert [m["chat_id"] for m in env.telegram.sent] == [4004]


@pytest.mark.parametrize("ending", ["runs out", "ended early"])
def test_a_long_pause_does_not_make_reminders_late(env: HardEnv, ending: str) -> None:
    ada = env.linked_user()
    env.manual(ada, next_follow_up_at=iso(env.clock() + timedelta(hours=1)))
    days = 4 if ending == "runs out" else 30
    until = iso(env.clock() + timedelta(days=days))
    env.client.post("/v1/me/notifications/pause", headers=ada, json={"until": until})
    env.clock.advance(hours=2)
    assert env.run_reminders().deferred == 1
    env.clock.advance(days=4)
    if ending == "ended early":
        assert env.run_reminders().claimed == 0
        resumed = env.client.post("/v1/me/notifications/resume", headers=ada).json()
        assert resumed["paused_until"] is None
    env.telegram.script = [tg_error(RETRYABLE, 0, "ConnectError")]
    env.run_reminders()
    env.clock.advance(minutes=5)
    assert env.run_reminders().sent == 1
    # The pause explains only its own time.
    env.manual(ada, "Old", next_follow_up_at=iso(env.clock() + timedelta(hours=1)))
    env.clock.advance(hours=50)
    assert env.run_reminders().expired == 1


# --- 5. answers that are not Telegram's --------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "sends"),
    [(429, 2), (403, 2), (400, 2), (404, 2), (407, 2), (302, 2), (502, 2), (200, 2)],
)
def test_a_proxys_answer_never_ends_a_reminder(env: HardEnv, status: int, sends: int) -> None:
    ada = env.linked_user()
    env.follow_up(ada)
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.content.decode())
        if len(asked) == 1:
            return httpx.Response(status, text="<html>proxy</html>", headers={"Retry-After": "90"})
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 7}})

    client = TelegramClient(TOKEN, transport=httpx.MockTransport(answer))
    details = HANDLERS["application_reminders"](context(env, client), {})
    row = reminder(env)
    assert row.status == "retrying" and details["failed"] == 0
    if status == 429:
        assert row.deliver_at == env.clock() + timedelta(seconds=90) and row.attempt_count == 0
    env.clock.advance(minutes=5)
    HANDLERS["application_reminders"](context(env, client), {})
    assert reminder(env).status == "sent" and len(asked) == sends
    # Only an answer that may have hidden a delivery makes the second one a repeat.
    assert ("You may have this reminder already" in asked[1]) is (status in (200, 502))
    with env.factory() as session:
        assert session.scalar(select(NotificationChannel.status)) == "active"


# --- 6. the circuit breaker ----------------------------------------------------------------------------


def _queue(env: HardEnv, what: str, count: int) -> None:
    """``count`` separate messages that are due now."""
    ada = env.subscriber(min_score=85) if what == "alerts" else env.linked_user()
    now = env.clock()
    if what == "reminders":
        with env.factory() as session, session.begin():
            user_id = env.user_id("ada@example.com")
            for n in range(count):
                values = service.NewApplication(company_name=f"Corp{n}", job_title="Engineer")
                values.next_follow_up_at = now
                service.create(session, env.settings, user_id, values, now)
        return
    env.generate()
    assert ada
    with env.factory() as session, session.begin():
        first = session.scalars(select(Notification)).one()
        columns = {
            c.name: getattr(first, c.name)
            for c in Notification.__table__.columns
            if c.name not in ("id", "user_id", "preference_id", "match_id")
        }
        for n in range(count - 1):  # one message per user
            user = User(status="active")
            session.add(user)
            session.flush()
            session.add(UserNotificationSettings(user_id=user.id, enabled=True))
            session.add(
                NotificationChannel(
                    user_id=user.id,
                    channel="telegram",
                    address=str(90_000 + n),
                    status="active",
                    created_at=now,
                    status_changed_at=now,
                )
            )
            session.flush()
            session.add(Notification(user_id=user.id, **columns))


TASKS = {"alerts": "notifications_deliver", "reminders": "application_reminders"}


@pytest.mark.usefixtures("one_each")
@pytest.mark.parametrize("size", [1, 2, 50])
@pytest.mark.parametrize("what", ["alerts", "reminders"])
def test_an_outage_costs_three_messages_whatever_the_batch(
    catalogue: sessionmaker[Session],  # noqa: F811
    what: str,
    size: int,
) -> None:
    env = HardEnv(catalogue, notify_claim_batch_size=size, notify_retry_max_seconds=3600)
    _queue(env, what, 50)
    worker = context(env)
    env.telegram.script = ["lost"] * 100
    details = HANDLERS[TASKS[what]](worker, {})
    assert details["stopped"] == "telegram_unavailable"
    assert details["unknown"] == len(env.telegram.sent) == MAX_UNKNOWN_IN_A_ROW
    for _ in range(3):  # later runs of the same worker, still inside the outage
        env.clock.advance(minutes=5)
        env.ticks.sleep(300)
        details = HANDLERS[TASKS[what]](worker, {})
        assert (details["claimed"], details["stopped"]) == (0, "telegram_unavailable")
    assert len(env.telegram.sent) == MAX_UNKNOWN_IN_A_ROW
    env.ticks.sleep(3600)
    env.clock.advance(hours=1)
    assert HANDLERS[TASKS[what]](worker, {})["unknown"] == 1  # one more try, then shut again
    # Telegram is back: everything else goes out, and what was unknown follows its rule.
    env.telegram.script = []
    lost = env.telegram.sent[:]
    assert HANDLERS[TASKS[what]](context(env), {})["stopped"] is None
    env.clock.advance(minutes=10)
    HANDLERS[TASKS[what]](context(env), {})
    assert len(lost) == MAX_UNKNOWN_IN_A_ROW + 1
    if what == "alerts":
        assert len({m["chat_id"] for m in env.telegram.sent}) == len(env.telegram.sent) == 50
    else:
        copies: dict[str, list[bool]] = {}
        for message in env.telegram.texts():
            copies.setdefault(message.split("Corp")[1].split("\n")[0], []).append(REPEAT in message)
        assert len(copies) == 50
        assert all(marks in ([False], [False, True]) for marks in copies.values())


@pytest.mark.usefixtures("one_each")
@pytest.mark.parametrize("size", [1, 2, 50])
def test_batches_deliver_everything_once(
    catalogue: sessionmaker[Session],  # noqa: F811
    size: int,
) -> None:
    env = HardEnv(catalogue, notify_claim_batch_size=size)
    _queue(env, "reminders", 50)
    result = env.run_reminders()
    assert (result.claimed, result.sent, result.stopped) == (50, 50, None)
    assert len(set(env.telegram.texts())) == 50 and env.run_reminders().claimed == 0


@pytest.mark.usefixtures("one_each")
def test_alerts_and_reminders_share_the_breaker(env: HardEnv) -> None:
    ada = env.subscriber(min_score=85)
    env.alerts(ada, reminders_enabled=True)
    for n in range(4):
        env.follow_up(ada, f"Corp{n}")
    env.generate()
    worker = context(env)
    env.telegram.script = ["lost"] * 9
    assert HANDLERS["notifications_deliver"](worker, {})["unknown"] == 1
    assert HANDLERS["application_reminders"](worker, {})["unknown"] == 2
    assert len(env.telegram.sent) == MAX_UNKNOWN_IN_A_ROW


def test_the_breaker_outlives_the_worker_process(env: HardEnv) -> None:
    """Every scheduled run is a new process. An outage must not cost three messages
    in each of them."""
    _queue(env, "reminders", 30)

    def new_process() -> dict[str, Any]:
        """One batch: a fresh worker that runs only the reminders, and its record."""
        worker = Worker(
            env.factory,
            env.settings,
            ConnectorRegistry(),
            now=env.clock,
            telegram_factory=lambda: env.telegram,  # type: ignore[arg-type,return-value]
        )
        worker.context.monotonic, worker.context.sleep = env.ticks.monotonic, env.ticks.sleep
        worker.start()
        worker.run_due(only="applications:reminders")
        with env.factory() as session:
            return session.scalars(
                select(TaskRun.details)
                .where(TaskRun.task_key == "applications:reminders")
                .order_by(TaskRun.finished_at.desc())
            ).first()  # type: ignore[return-value]

    env.telegram.script = ["lost"] * 99
    first = new_process()
    assert first["unknown"] == 3 and first["breaker"]["unknown_in_a_row"] == 3
    env.clock.advance(minutes=30)
    second = new_process()
    assert (second["claimed"], second["stopped"]) == (0, "telegram_unavailable")
    ends = [datetime.fromisoformat(r["breaker"]["open_until"]) for r in (first, second)]
    assert abs(ends[0] - ends[1]) < timedelta(seconds=1)  # continued, not started anew
    env.clock.advance(hours=2)
    assert new_process()["unknown"] == 1  # one probe, not three more
    assert len(env.telegram.sent) == 4
    env.clock.advance(hours=2)
    env.telegram.script = []
    healthy = new_process()
    assert healthy["stopped"] is None
    assert healthy["breaker"] == {"unknown_in_a_row": 0, "open_until": None}


@pytest.mark.parametrize("ending", ["worker stops", "refused"])
def test_the_repeat_has_attempts_of_its_own(env: HardEnv, ending: str) -> None:
    """A reminder that used its last attempt on an unknown outcome is still repeated,
    also when the worker stops, or Telegram cannot be reached, before the repeat."""
    env.follow_up(env.linked_user())
    failed = tg_error(RETRYABLE, 0, "ConnectError")
    env.telegram.script = [failed] * (env.settings.notify_max_attempts - 1) + ["lost"]
    for _ in range(env.settings.notify_max_attempts):
        env.run_reminders()
        env.clock.advance(hours=2)
    if ending == "worker stops":
        assert len(env.claimed("gone")) == 1
        env.lease_runs_out()
    else:
        env.telegram.script = [failed]
        env.run_reminders()
        env.clock.advance(hours=2)
    env.telegram.script = []
    assert env.run_reminders().sent == 1
    assert [REPEAT in m for m in env.telegram.texts()] == [False, True]


def test_only_an_answer_from_telegram_resets_the_breaker() -> None:
    now = [0.0]
    breaker = Breaker(100, lambda: now[0])

    def feed(*kinds: str | None) -> list[bool]:
        return [breaker.record(kind) for kind in kinds]

    lost = UNKNOWN_OUTCOME
    assert feed(lost, lost, None, lost, lost, BAD_REQUEST, lost, lost) == [False] * 8
    assert feed(RETRYABLE, RATE_LIMITED, lost) == [False, False, True]
    now[0] = 99
    assert breaker.is_open
    now[0] = 100
    assert not breaker.is_open and feed(lost) == [True]
    now[0] = 200
    assert feed(None, lost, lost, lost) == [False, False, False, True]


# --- 7. what operators see ----------------------------------------------------------------------------


@pytest.mark.usefixtures("one_each")
def test_operators_see_reminders_without_personal_data(env: HardEnv) -> None:
    assert env.health()["by_status"] == {} and env.health()["due_backlog_oldest_seconds"] == 0
    ada = env.linked_user()
    apps = [
        env.follow_up(ada, f"SecretCorp{n}x")["id"]
        for n in range(6)  # sent, lost, refused for good, cancelled, claimed, waiting
    ]
    for n, app_id in enumerate(apps):
        env.patch(ada, app_id, follow_up_note=f"private note {n}")
    env.sql("UPDATE applications SET status = 'rejected' WHERE id = :id", id=apps[3])
    env.telegram.script = [
        "ok",
        "lost",
        tg_error(RETRYABLE, 0, "x"),
        tg_error(BAD_REQUEST, 400, "Bad Request: private"),
    ]
    with env.factory() as session, session.begin():  # a fixed order
        for n, app_id in enumerate(apps):
            session.execute(
                update(ApplicationReminder)
                .where(ApplicationReminder.application_id == UUID(app_id))
                .values(deliver_at=env.clock() + timedelta(seconds=n - 10))
            )
    env.settings = env.settings.model_copy(update={"notify_delivery_max_per_run": 4})
    env.run_reminders()
    env.clock.advance(seconds=1)
    held = env.claimed("gone")
    assert len(held) == 1
    health = env.health()
    assert health["enabled"] is True
    assert health["by_status"] == {
        "sent": 1,
        "retrying": 2,
        "failed": 1,
        "cancelled": 1,
        "processing": 1,
    }
    assert health["failed_last_24h_by_reason"] == {BAD_REQUEST: 1}
    assert health["cancelled_last_24h_by_reason"] == {"application_rejected": 1}
    assert (health["created_last_24h"], health["sent_last_24h"]) == (6, 1)
    assert (health["delivery_unknown_last_24h"], health["possible_repeats_queued"]) == (1, 1)
    assert (health["stale_leases"], health["being_sent"]) == (0, 0)
    env.clock.advance(minutes=45)
    health = env.health()
    assert health["stale_leases"] == 1 and health["due"] == 2
    assert 40 * 60 < health["due_backlog_oldest_seconds"] < 46 * 60
    response = env.client.get("/v1/admin/health", headers=ADMIN)
    report = response.json()
    assert report["notifications"]["reminders"] == env.health()
    assert {
        "reminder_backlog",
        "reminder_leases_expired",
        "reminders_failed_24h",
        "reminders_delivery_unknown_24h",
    } <= set(report["reasons"])
    env.run_reminders()
    assert env.health()["retries_last_24h"] >= 2
    listing = env.client.get("/v1/admin/notifications/health", headers=ADMIN)
    for private in ("SecretCorp", "private", "ada@", "1001", TOKEN, *apps):
        assert private not in response.text and private not in listing.text
    assert env.client.get("/v1/admin/notifications/health").status_code == 401
    env.clock.advance(hours=25)
    health = env.health()
    assert health["failed_last_24h_by_reason"] == {} and health["created_last_24h"] == 0


def test_operators_can_tell_a_waiting_repeat_from_a_reminder_that_is_not_resent(
    env: HardEnv,
) -> None:
    def seen() -> tuple[int, dict[str, int], bool, list[str]]:
        health = env.client.get("/v1/admin/health", headers=ADMIN).json()
        r = health["notifications"]["reminders"]
        alerts = [reason for reason in health["reasons"] if reason.startswith("alerts_")]
        unknown = "reminders_delivery_unknown_24h" in health["reasons"]
        assert "notifications_failed_24h" not in health["reasons"]
        return r["possible_repeats_queued"], r["failed_last_24h_by_reason"], unknown, alerts

    env.follow_up(env.linked_user())
    env.telegram.script = ["lost", "lost"]
    env.run_reminders()
    assert seen() == (1, {}, True, [])  # one repeat to come; alerts are not affected
    env.clock.advance(hours=1)
    env.run_reminders()
    given_up = (0, {UNKNOWN_OUTCOME: 1}, True, [])
    assert seen() == given_up and len(env.telegram.sent) == 2
    for _ in range(3):
        env.clock.advance(hours=2)
        assert env.run_reminders().claimed == 0
    assert len(env.telegram.sent) == 2 and seen() == given_up
    env.clock.advance(hours=25)
    assert seen() == (0, {}, False, [])


def test_waiting_reminders_are_no_problem_while_the_feature_is_off(
    catalogue: sessionmaker[Session],  # noqa: F811
) -> None:
    env = HardEnv(catalogue)
    env.follow_up(env.linked_user())
    off = env.settings.model_copy(update={"application_reminders_enabled": False})
    env.client.app.state.settings = off  # type: ignore[attr-defined]
    env.clock.advance(hours=5)
    report = env.client.get("/v1/admin/health", headers=ADMIN).json()
    assert report["notifications"]["reminders"]["due_backlog_oldest_seconds"] == 5 * 3600
    if report["notifications"]["reminders"]["enabled"] is False:
        assert "reminder_backlog" not in report["reasons"]
    else:
        pytest.fail("the test did not switch the feature off")


def test_a_reminder_waiting_for_the_next_scheduled_run_is_not_late(env: HardEnv) -> None:
    """Hours pass between scheduled runs. Only what a finished run left behind, or what
    waits longer than the allowed gap, is a backlog (D-094)."""

    def backlog() -> bool:
        report = env.client.get("/v1/admin/health", headers=ADMIN).json()
        return "reminder_backlog" in report["reasons"]

    now = env.clock()
    with env.factory() as session, session.begin():
        session.add(
            WorkerHeartbeat(worker_id="batch:one", started_at=now, last_seen_at=now, stopped_at=now)
        )
    env.clock.advance(minutes=5)
    env.follow_up(env.linked_user())
    env.clock.advance(hours=2)
    assert not backlog()
    env.clock.advance(minutes=env.settings.ops_worker_max_gap_minutes)
    assert backlog()


# --- 8. the API that is live now writes, this worker reads --------------------------------------------


def _old_row(env: HardEnv, email: str, **values: Any) -> None:
    """The settings row that API f23847e writes when a user turns on job alerts: it
    also sets ``reminders_enabled``, and keeps no record of a choice."""
    now = env.clock()
    with env.factory() as session, session.begin():
        session.add(
            UserNotificationSettings(
                user_id=env.user_id(email),
                **{"enabled": True, "reminders_enabled": True, "version": 1, **values},
                created_at=now,
                updated_at=now,
            )
        )


def test_a_switch_that_older_code_turned_on_is_no_choice(env: HardEnv) -> None:
    ada = env.linked_user(reminders=False)
    _old_row(env, "ada@example.com")
    app = env.follow_up(ada)["id"]
    assert env.run_reminders().sent == 0 and env.telegram.sent == []
    assert env.states() == [("cancelled", "reminders_disabled")]
    # It is shown as off, and saving other settings does not turn it on.
    shown = env.client.get("/v1/me/notifications/settings", headers=ada).json()
    assert (shown["enabled"], shown["reminders_enabled"]) == (True, False)
    assert env.alerts(ada, min_score=70).json()["reminders_enabled"] is False
    assert env.client.get(f"{APPS}/{app}", headers=ada).json()["reminders_active"] is False
    assert env.run_reminders().restored == 0
    # The user's own choice does, although the stored switch does not change.
    assert env.alerts(ada, reminders_enabled=True).json()["reminders_enabled"] is True
    assert env.run_reminders().sent == 1


@pytest.mark.usefixtures("one_each")
def test_an_edit_by_older_code_during_a_delivery_is_healed(env: HardEnv) -> None:
    """Older code leaves a claimed reminder alone and creates none for the new time."""
    ada = env.linked_user()
    follow_up = env.follow_up(ada)["id"]
    meeting = env.manual(ada, "Globex")["id"]
    env.interview(ada, meeting, hours=20)
    held = env.claimed()
    assert len(held) == 2
    new = env.clock() + timedelta(days=2)
    env.sql("UPDATE applications SET next_follow_up_at = :t WHERE id = :id", t=new, id=follow_up)
    env.sql("UPDATE application_interviews SET scheduled_at = :t", t=new + timedelta(hours=23))
    assert env.send(held).cancelled == 2 and env.telegram.sent == []
    env.clock.value = new
    result = env.run_reminders()
    assert (result.restored, result.sent) == (2, 2)
    assert env.run_reminders().restored == 0 and len(env.telegram.sent) == 2


def test_an_edit_by_older_code_under_way_is_waited_for(env: HardEnv) -> None:
    """Older code locks and changes the application only, not the claimed reminder."""
    app = env.follow_up(env.linked_user())["id"]
    held = env.claimed()
    with env.editing(app) as (session, row):
        row.next_follow_up_at = env.clock() + timedelta(days=2)
        session.flush()
        worker = Background(lambda: env.send(held))
        env.wait_until_blocked()
    assert worker.join()[0].cancelled == 1 and env.telegram.sent == []
    assert env.states() == [("cancelled", "rescheduled")]


def _old_edit(env: HardEnv) -> None:
    """What API f23847e does to a reminder when the user edits anything about it: it
    cancels an active one, and makes a new one for the same time in every case."""
    env.clock.advance(seconds=1)
    now = env.clock()
    with env.factory() as session, session.begin():
        last = session.scalars(
            select(ApplicationReminder).order_by(ApplicationReminder.created_at.desc())
        ).first()
        assert last is not None
        if last.status in ("pending", "retrying"):
            last.status, last.status_reason, last.updated_at = "cancelled", "rescheduled", now
            session.flush()
        session.add(
            ApplicationReminder(
                user_id=last.user_id,
                application_id=last.application_id,
                interview_id=last.interview_id,
                kind=last.kind,
                remind_at=last.remind_at,
                deliver_at=now,
                status="pending",
                created_at=now,
                updated_at=now,
            )
        )


@pytest.mark.parametrize("kind", ["follow_up", "interview"])
@pytest.mark.parametrize("first", ["ok", "lost", "refused", "cancelled"])
def test_older_code_cannot_reset_the_history_of_a_reminder(
    env: HardEnv, kind: str, first: str
) -> None:
    ada = env.linked_user()
    app = env.manual(ada)["id"]
    if kind == "follow_up":
        env.patch(ada, app, next_follow_up_at=iso(env.clock()))
    else:
        env.interview(ada, app, hours=20)
    if first == "cancelled":
        env.client.delete(f"{APPS}/{app}/reminders/{reminder(env).id}", headers=ada)
    else:
        refused = tg_error(BAD_REQUEST, 400, "Bad Request")
        env.telegram.script = [refused if first == "refused" else first]
        env.run_reminders()
    env.telegram.script = ["lost"] * 9 if first == "lost" else []
    for n in range(4):
        _old_edit(env)
        _old_edit(env)
        env.run_reminders(worker=f"w{n}")
        env.clock.advance(minutes=20)
        env.patch(ada, app, notes=f"and one through the new API {n}")
        env.run_reminders(worker=f"w{n}")
    marked = [REPEAT in t for t in env.telegram.texts()]
    expected = {"ok": [False], "lost": [False, True], "refused": [], "cancelled": []}
    assert marked == expected[first]


def test_an_interview_moved_away_and_back_is_a_new_choice(env: HardEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada)["id"]
    start = env.clock() + timedelta(hours=20)
    interview = env.interview(ada, app, hours=20)
    assert env.run_reminders().sent == 1
    for at in (start + timedelta(days=3), start):
        env.clock.advance(minutes=1)
        env.edit_interview(ada, app, interview, scheduled_at=iso(at))
    assert env.run_reminders().sent == 1 and REPEAT not in env.telegram.texts()[1]


@pytest.mark.parametrize("hours", [-3, 4], ids=["earlier", "later"])
@pytest.mark.parametrize("first", ["sent", "unknown"])
def test_an_interview_moved_by_a_few_hours_is_reminded_again(
    env: HardEnv, first: str, hours: int
) -> None:
    """The reminder for the old time says nothing about the new one, even when the two
    are less than a day apart. The new one is sent once, whatever is edited later."""
    ada = env.linked_user()
    app = env.manual(ada)["id"]
    interview = env.interview(ada, app, hours=20)
    env.telegram.script = [] if first == "sent" else ["lost", "lost"]
    env.run_reminders()
    env.clock.advance(minutes=1)
    env.edit_interview(
        ada, app, interview, scheduled_at=iso(env.clock() + timedelta(hours=20 + hours))
    )
    before = len(env.telegram.texts())
    env.telegram.script = []
    assert env.run_reminders().sent == 1
    assert REPEAT not in env.telegram.texts()[-1]
    for change in ({"interviewer": "Grace"}, {"notes": "Room 4"}):
        env.clock.advance(minutes=20)
        env.edit_interview(ada, app, interview, **change)
        env.toggle(ada)
        assert env.run_reminders().sent == 0
    assert len(env.telegram.texts()) == before + 1


def test_an_interview_moved_while_it_was_cancelled_is_reminded_at_its_new_time(
    env: HardEnv,
) -> None:
    ada = env.linked_user()
    app = env.manual(ada)["id"]
    interview = env.interview(ada, app, hours=20)
    assert env.run_reminders().sent == 1
    for change in (
        {"status": "cancelled"},
        {"scheduled_at": iso(env.clock() + timedelta(hours=16))},
        {"status": "scheduled"},
    ):
        env.clock.advance(minutes=1)
        env.edit_interview(ada, app, interview, **change)
    assert env.run_reminders().sent == 1
    env.edit_interview(ada, app, interview, status="cancelled")
    env.edit_interview(ada, app, interview, status="scheduled")  # the same time: nothing new
    assert env.run_reminders().sent == 0


def test_the_record_of_a_choice_outlives_the_audit_trail(env: HardEnv) -> None:
    ada = env.linked_user()
    env.toggle(ada)
    env.toggle(ada)

    def kept() -> int:
        with env.factory() as session, session.begin():
            prune_auth_records(session, now=env.clock(), audit_retention=timedelta(days=30))
            return session.scalar(select(func.count()).select_from(SecurityAuditEvent)) or 0

    env.clock.advance(days=400)
    assert kept() == 1  # one record however often it is switched
    with env.factory() as session:
        assert session.scalar(select(SecurityAuditEvent.event_type)) == REMINDERS_CHOSEN
    env.sql("DELETE FROM users")
    assert kept() == 0


# --- unknown alerts, once more, together with everything above ---------------------------------------


def test_an_unknown_alert_is_never_sent_again(env: HardEnv) -> None:
    ada = env.subscriber(min_score=85)
    env.generate()
    env.telegram.script = ["killed"]
    with pytest.raises(Killed):
        env.deliver()
    for n in range(4):
        env.lease_runs_out()
        env.alerts(ada, enabled=False)
        env.alerts(ada, enabled=True)
        env.turned_on_long_ago(ada)
        env.client.post(
            "/v1/me/notifications/pause",
            headers=ada,
            json={"until": iso(env.clock() + timedelta(minutes=1))},
        )
        env.client.post("/v1/me/notifications/resume", headers=ada)
        env.generate()
        env.deliver(worker=f"w{n}")
    assert len([t for t in env.telegram.texts() if "New job match" in t]) == 1
    (row,) = env.notifications()
    assert (row.status, row.status_reason) == ("failed", UNKNOWN_OUTCOME)

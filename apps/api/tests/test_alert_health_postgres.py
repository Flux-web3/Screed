"""Alerts that cannot be sent are reported, and only as long as they cannot (D-106)."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from typing import Any

import pytest
from recovery_support import API_ROOT, child_env
from sqlalchemy import select, update
from test_lifecycle_worker_postgres import make_worker, schedules
from test_notifications_postgres import TELEGRAM, TOKEN, NotifyEnv, tg_error
from test_notifications_postgres import env as env
from test_notifications_unit import settings
from test_release_postgres import HEADERS, health, make_client

from screed_api.config import Settings
from screed_api.ingestion.connectors import build_default_registry
from screed_api.models import NotificationTransition, ScheduledTask, TaskRun, User
from screed_api.notifications.alert_health import (
    DELAYED,
    DELIVER,
    GENERATE,
    MISCONFIGURED,
    REJECTED,
    SWITCHED_OFF,
    UNCONFIRMED,
    alert_health,
)
from screed_api.telegram.client import (
    BAD_REQUEST,
    BLOCKED,
    CONFIGURATION,
    INVALID_CHAT,
    INVALID_FORMAT,
    RATE_LIMITED,
    RETRYABLE,
    UNKNOWN_OUTCOME,
)
from screed_api.worker import batch
from screed_api.worker.tasks import (
    TaskSkipped,
    application_reminders_deliver,
    notifications_deliver,
    notifications_generate,
    plan_schedules,
)

pytestmark = pytest.mark.postgres
ALERT_TASKS = {GENERATE, DELIVER}
ON: dict[str, Any] = {**TELEGRAM, "screed_alerts_enabled": True}
NO_TOKEN = {**ON, "telegram_bot_token": None}
OFF = {**TELEGRAM, "telegram_bot_token": None, "screed_alerts_enabled": False}
HEALTHY = {"status": "ok", "delivery": "on", "users_with_alerts": 0, "problems": []}


def ticking(env: NotifyEnv) -> datetime:
    """Time passes between tasks: that is how a batch knows alerts were queued after
    its first delivery attempt."""
    env.clock.advance(seconds=0.001)
    return env.clock()


def run(env: NotifyEnv, settings: dict[str, Any] = ON) -> batch.BatchResult:
    """One scheduled batch, as the workflow starts it, at the env's present time."""
    worker = make_worker(env.factory, env.clock, worker_schedule_fixture_sources=False, **settings)
    worker.now = worker.context.now = lambda: ticking(env)
    if settings.get("telegram_bot_token"):
        worker.context.telegram_factory = lambda: env.telegram  # type: ignore[assignment,return-value]
    worker.context.monotonic, worker.context.sleep = env.ticks.monotonic, env.ticks.sleep
    return batch.run_batch(worker, max_seconds=300, require_restricted=False)


def report(env: NotifyEnv) -> tuple[list[str], dict[str, Any]]:
    with env.factory() as session:
        return alert_health(session, env.clock())


def problem(env: NotifyEnv) -> dict[str, Any]:
    (only,) = report(env)[1]["problems"]
    return only


def ran(result: batch.BatchResult) -> dict[str, str]:
    return {r["task_key"]: r["status"] for r in result.ran}


# --- the switch and the token ------------------------------------------------------------


def test_alerts_switched_off_on_purpose_leave_the_run_as_it_was(env: NotifyEnv) -> None:
    result = run(env, OFF)
    assert (result.exit_code, result.outcome, result.alerts) == (batch.OK, "completed", "off")
    assert not ALERT_TASKS & set(ran(result)) and set(ran(result).values()) == {"succeeded"}
    assert not ALERT_TASKS & set(schedules(env.factory))
    assert report(env) == ([], HEALTHY | {"delivery": "switched_off"})


def test_switching_off_is_reported_once_a_user_waits_for_alerts(env: NotifyEnv) -> None:
    env.subscriber()
    run(env, ON)
    assert report(env)[0] == []
    result = run(env, OFF)
    assert result.exit_code == batch.OK and env.notifications(status="failed") == []
    assert not any(schedules(env.factory)[key].enabled for key in ALERT_TASKS)
    reasons, alerts = report(env)
    assert reasons == [SWITCHED_OFF] and alerts["status"] == "degraded"
    assert {(p["task"], p["category"], p["affected_users"]) for p in alerts["problems"]} == {
        (GENERATE, "configuration", 1),
        (DELIVER, "configuration", 1),
    }
    run(env, ON)
    assert report(env)[1]["status"] == "ok"


def test_alerts_on_without_a_token_fail_the_run_but_not_the_other_tasks(env: NotifyEnv) -> None:
    env.subscriber()
    run(env, ON)
    delivered = len(env.telegram.sent)
    env.clock.advance(hours=6)
    result = run(env, NO_TOKEN)
    assert result.exit_code == batch.TELEGRAM_NOT_CONFIGURED == 6
    assert (result.outcome, result.alerts) == ("telegram_not_configured", "not_configured")
    statuses = ran(result)
    assert statuses.pop(DELIVER) == "failed"
    assert GENERATE in statuses and set(statuses.values()) == {"succeeded"}
    assert all(schedules(env.factory)[key].enabled for key in ALERT_TASKS)
    assert len(env.telegram.sent) == delivered

    # The next run fails too, although the failed task still waits for its retry.
    env.clock.advance(seconds=5)
    again = run(env, NO_TOKEN)
    assert DELIVER not in ran(again) and again.exit_code == batch.TELEGRAM_NOT_CONFIGURED

    assert report(env)[0] == [MISCONFIGURED]
    found = problem(env)
    assert (found["category"], found["cause"]) == ("configuration", "telegram_not_configured")
    assert (found["task"], found["affected_users"]) == (DELIVER, 1) and found["impact"]


def test_a_missing_token_is_reported_before_any_user_turned_alerts_on(env: NotifyEnv) -> None:
    assert run(env, NO_TOKEN).exit_code == batch.TELEGRAM_NOT_CONFIGURED
    assert problem(env)["affected_users"] == 0


@pytest.mark.parametrize("token", ["", "   "])
def test_an_empty_token_counts_as_missing(env: NotifyEnv, token: str) -> None:
    assert run(env, {**ON, "telegram_bot_token": token}).exit_code == batch.TELEGRAM_NOT_CONFIGURED


def test_without_the_switch_the_token_alone_decides_as_before(env: NotifyEnv) -> None:
    assert ALERT_TASKS <= set(ran(run(env, TELEGRAM)))
    result = run(env, {**TELEGRAM, "telegram_bot_token": None, "screed_alerts_enabled": ""})
    assert result.exit_code == batch.OK and result.alerts == "off"


def test_in_production_only_an_explicit_yes_turns_alerts_on() -> None:
    def chosen(switch: object, **values: object) -> Settings:
        return settings(**{**TELEGRAM, "screed_alerts_enabled": switch, **values})

    for switch in (None, "", "  ", "false"):
        off = chosen(switch, environment="production")
        assert off.telegram_enabled and off.alerts_switched_off and not off.alerts_scheduled
        assert not ALERT_TASKS & {
            spec.task_key for spec in plan_schedules(build_default_registry(), off)
        }
    on = chosen("true", environment="production")
    assert on.alerts_scheduled and not on.alerts_switched_off
    assert chosen(None, environment="local").alerts_scheduled  # development, as before


def test_health_says_what_delivery_can_do_before_anyone_turned_alerts_on(env: NotifyEnv) -> None:
    """After a release there may be no user with alerts: "ok" alone would not show
    whether the switch is off or simply unused."""

    def state() -> tuple[str, str]:
        found = report(env)[1]
        assert found["users_with_alerts"] == 0
        return found["delivery"], found["status"]

    assert state() == ("switched_off", "ok")  # no worker has run yet
    run(env, ON)
    assert state() == ("on", "ok")
    env.clock.advance(hours=1)
    run(env, NO_TOKEN)
    assert state() == ("not_configured", "degraded")
    env.clock.advance(hours=1)
    run(env, OFF)
    assert state() == ("switched_off", "ok")


def test_alerts_queued_without_a_token_arrive_once_after_the_correction(env: NotifyEnv) -> None:
    env.subscriber()
    run(env, NO_TOKEN)
    queued = env.notifications()
    assert queued and {n.status for n in queued} == {"pending"}
    assert {n.attempt_count for n in queued} == {0}
    env.clock.advance(hours=1)
    assert run(env, ON).exit_code == batch.OK
    env.clock.advance(hours=6)
    run(env, ON)
    assert env.statuses() == {"sent": len(queued)} and len(env.telegram.sent) == 1
    assert report(env) == ([], HEALTHY | {"users_with_alerts": 1})


def test_a_schema_that_is_behind_outranks_a_missing_token(
    env: NotifyEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    def behind(*_: Any, **__: Any) -> batch.BatchResult:
        return batch.BatchResult(exit_code=batch.SCHEMA_NOT_READY, outcome="schema_not_ready")

    monkeypatch.setattr(batch, "_run_due", behind)
    result = run(env, NO_TOKEN)
    assert result.exit_code == batch.SCHEMA_NOT_READY  # no task ran at all (D-054)
    assert (result.outcome, result.alerts) == ("schema_not_ready", "not_configured")
    assert run(env, ON).exit_code == batch.SCHEMA_NOT_READY


def test_the_command_names_the_setting_and_never_a_secret(pg_engine, tmp_path) -> None:
    url = pg_engine.url.render_as_string(hide_password=False)
    summary = tmp_path / "summary.md"

    def cli(command: str, **extra: str) -> subprocess.CompletedProcess[str]:
        args = ["--allow-owner-role"] if command == "batch" else []
        return subprocess.run(
            [sys.executable, "-m", "screed_api.worker.cli", command, *args],
            cwd=API_ROOT,
            env=child_env(
                url,
                ENVIRONMENT="test",
                GITHUB_ACTIONS="true",
                GITHUB_STEP_SUMMARY=str(summary),
                **extra,
            ),
            capture_output=True,
            text=True,
            timeout=120,
        )

    failed = cli("batch", SCREED_ALERTS_ENABLED="true", TELEGRAM_BOT_TOKEN="")
    assert failed.returncode == 6, failed.stderr[-2000:]
    assert json.loads(failed.stdout)["alerts"] == "not_configured"
    assert "TELEGRAM_BOT_TOKEN` is missing" in summary.read_text()
    assert url.split("@")[0] not in failed.stdout + failed.stderr + summary.read_text()
    assert cli("once", SCREED_ALERTS_ENABLED="true", TELEGRAM_BOT_TOKEN="").returncode == 6

    off = cli("batch", SCREED_ALERTS_ENABLED="false", TELEGRAM_BOT_TOKEN="")
    assert off.returncode == 0 and "::error" not in off.stderr
    assert "Alerts: switched off" in summary.read_text()
    on = cli("batch", SCREED_ALERTS_ENABLED="true", TELEGRAM_BOT_TOKEN=TOKEN)
    assert on.returncode == 0 and TOKEN not in on.stdout + on.stderr + summary.read_text()


# --- delivery ----------------------------------------------------------------------------


def test_a_delivered_alert_is_healthy_and_sent_once(env: NotifyEnv) -> None:
    env.subscriber()
    result = run(env)
    assert (result.exit_code, result.outcome, result.alerts) == (batch.OK, "completed", "on")
    assert ran(result)[DELIVER] == "succeeded" and len(env.telegram.sent) == 1
    for _ in range(3):
        env.clock.advance(hours=1)
        run(env)
    assert len(env.telegram.sent) == 1 and set(env.statuses()) == {"sent"}
    assert report(env)[1]["status"] == "ok"


@pytest.mark.parametrize(
    "error",
    [
        tg_error(RETRYABLE, 502, "Bad Gateway"),
        tg_error(RATE_LIMITED, 429, "Too Many Requests", retry_after=5),
    ],
)
def test_a_transient_failure_is_degraded_until_its_retry_arrives(env: NotifyEnv, error) -> None:  # noqa: ANN001
    env.subscriber()
    env.telegram.failures = [error]
    result = run(env)
    assert result.exit_code == batch.OK  # retries are the normal way out, not a failed run
    assert report(env)[0] == [DELAYED]
    found = problem(env)
    total = len(env.notifications())
    assert (found["category"], found["cause"]) == ("transient", error.kind)
    assert (found["alerts_waiting"], found["alerts_lost"]) == (total, 0)
    env.clock.advance(hours=1)
    run(env)
    assert env.statuses() == {"sent": total} and len(env.telegram.sent) == 1
    assert report(env)[1]["status"] == "ok"


def test_attempts_that_run_out_are_lost_alerts_until_a_later_delivery(env: NotifyEnv) -> None:
    headers = env.subscriber(min_score=85)
    env.settings.notify_max_attempts = 1
    env.generate()
    env.telegram.failures = [tg_error(RETRYABLE, 502, "Bad Gateway")]
    env.deliver()
    run(env, ON)
    found = problem(env)
    assert (found["reason"], found["alerts_waiting"], found["alerts_lost"]) == (DELAYED, 0, 1)
    env.alerts(headers, min_score=50)
    env.clock.advance(hours=1)
    run(env, ON)
    assert env.telegram.sent and report(env)[1]["status"] == "ok"


def test_an_unconfirmed_alert_is_reported_as_such_and_never_repeated(env: NotifyEnv) -> None:
    headers = env.subscriber(min_score=85)
    env.telegram.failures = [tg_error(UNKNOWN_OUTCOME, 0, "timeout (ReadTimeout)")]
    assert run(env).exit_code == batch.OK
    assert report(env)[0] == [UNCONFIRMED]
    found = problem(env)
    assert (found["category"], found["cause"]) == ("unknown", "delivery_unknown")
    # It may have arrived: neither waiting for a retry nor lost.
    assert (found["alerts_waiting"], found["alerts_lost"], found["alerts_unconfirmed"]) == (0, 0, 1)
    assert "not sent again" in found["impact"] and "tries again" not in found["impact"]
    (unconfirmed,) = env.notifications()
    env.alerts(headers, min_score=50)
    env.clock.advance(hours=1)
    run(env)
    assert len(env.telegram.sent) == 1 and report(env)[1]["status"] == "ok"
    for _ in range(3):
        env.clock.advance(hours=2)
        run(env)
    assert len(env.telegram.sent) == 1
    (still,) = env.notifications(status="failed")
    assert (still.id, still.attempt_count) == (unconfirmed.id, unconfirmed.attempt_count)


def test_the_switch_holds_even_for_tasks_that_are_still_scheduled(env: NotifyEnv) -> None:
    """Another worker's settings scheduled them, and this one has a token."""
    env.subscriber()
    env.generate()
    run(env, NO_TOKEN)
    env.clock.advance(hours=2)
    worker = make_worker(
        env.factory,
        env.clock,
        worker_schedule_fixture_sources=False,
        **{**ON, "screed_alerts_enabled": False, "application_reminders_enabled": True},
    )
    worker.context.telegram_factory = lambda: env.telegram  # type: ignore[assignment,return-value]
    unset = {**ON, "screed_alerts_enabled": None, "environment": "production"}
    for chosen in (worker.context.settings, settings(**unset)):
        worker.context.settings = chosen
        for task in (notifications_generate, notifications_deliver, application_reminders_deliver):
            with pytest.raises(TaskSkipped, match="alerts_off"):
                task(worker.context, {})
    assert env.telegram.sent == [] and set(env.statuses()) == {"pending"}


@pytest.mark.parametrize("kind", [BLOCKED, INVALID_CHAT])
def test_an_unreachable_chat_is_permanent_until_the_user_returns(env: NotifyEnv, kind: str) -> None:
    env.subscriber()
    run(env, OFF)
    env.telegram.failures = [tg_error(kind, 403, "Forbidden")]
    run(env)
    assert report(env)[0] == [REJECTED]
    found = problem(env)
    assert (found["category"], found["cause"], found["affected_users"]) == ("permanent", kind, 1)
    assert found["alerts_waiting"] == 0 and found["alerts_lost"] > 0
    env.clock.advance(hours=1)
    run(env)
    assert env.telegram.sent == []  # never repeated
    env.message("/settings")
    assert report(env)[1]["status"] == "ok"


@pytest.mark.parametrize("kind", [INVALID_FORMAT, BAD_REQUEST])
def test_a_refused_message_is_not_cleared_by_another_one(env: NotifyEnv, kind: str) -> None:
    headers = env.subscriber(min_score=85)
    env.telegram.failures = [tg_error(kind, 400, "Bad Request")]
    run(env)
    env.alerts(headers, min_score=50)
    env.clock.advance(hours=1)
    run(env)
    assert env.telegram.sent and env.statuses()["failed"] == 1
    assert problem(env)["cause"] == kind and report(env)[0] == [REJECTED]
    env.clock.advance(hours=24)
    run(env)
    assert report(env)[1]["status"] == "ok" and env.statuses()["failed"] == 1


def test_a_rejected_token_is_configuration_until_an_alert_arrives(env: NotifyEnv) -> None:
    env.subscriber()
    env.telegram.failures = [tg_error(CONFIGURATION, 401, "Unauthorized")]
    result = run(env)
    assert result.exit_code == batch.TASKS_FAILED and ran(result)[DELIVER] == "failed"
    reasons, alerts = report(env)
    assert reasons == [MISCONFIGURED]
    assert {(p["category"], p["cause"]) for p in alerts["problems"]} == {
        ("configuration", "telegram_token_rejected")
    }
    # A run with nothing due yet proves nothing about the token.
    with env.factory() as session, session.begin():
        session.execute(
            update(ScheduledTask)
            .where(ScheduledTask.task_key == DELIVER)
            .values(last_status="succeeded", last_error=None)
        )
    assert report(env)[0] == [MISCONFIGURED]
    env.clock.advance(hours=2)
    run(env)
    assert set(env.statuses()) == {"sent"} and report(env)[1]["status"] == "ok"


def test_an_alert_task_that_breaks_is_reported_the_first_time(env: NotifyEnv) -> None:
    env.subscriber()
    run(env)

    def broken() -> Any:
        raise RuntimeError("a private detail")

    env.clock.advance(hours=1)
    worker = make_worker(env.factory, env.clock, worker_schedule_fixture_sources=False, **ON)
    worker.context.telegram_factory = broken
    batch.run_batch(worker, max_seconds=300, require_restricted=False)
    found = problem(env)
    assert (found["reason"], found["cause"], found["task"]) == (DELAYED, "task_failed", DELIVER)
    assert "private" not in json.dumps(found)
    env.clock.advance(hours=1)
    run(env)
    assert report(env)[1]["status"] == "ok"


def test_only_users_who_want_alerts_count(env: NotifyEnv) -> None:
    ada = env.subscriber()
    env.subscriber("bob@example.com", tg=2002)
    env.telegram.failures = [tg_error(RETRYABLE, 502, "Bad Gateway")] * 2
    run(env)
    assert problem(env)["affected_users"] == 2
    env.alerts(ada, enabled=False)
    assert problem(env)["affected_users"] == 1
    with env.factory() as session, session.begin():
        session.execute(update(User).values(status="disabled"))
    assert report(env)[1]["status"] == "ok"


# --- the admin endpoints -------------------------------------------------------------------


def test_health_shows_the_problem_and_its_end_without_personal_data(env: NotifyEnv) -> None:
    env.subscriber("private.person@example.com", tg=987654321)
    env.telegram.failures = [tg_error(RETRYABLE, 502, "Bad Gateway for 987654321")]
    run(env)
    # The endpoint uses real time; keep the failure inside its window.
    body = health(env.factory)
    assert body["status"] in ("degraded", "failing") and DELAYED in body["reasons"]
    assert body["alerts"]["status"] == "degraded"
    text = json.dumps(body["alerts"])
    for secret in ("private.person", "987654321", "Bad Gateway", TOKEN):
        assert secret not in text
    env.clock.advance(hours=1)
    run(env)
    body = health(env.factory)
    assert body["alerts"]["problems"] == [] and DELAYED not in body["reasons"]
    detail = make_client(env.factory).get("/v1/admin/notifications/health", headers=HEADERS).json()
    assert detail["alerts"] == body["alerts"]


def test_reporting_changes_nothing(env: NotifyEnv) -> None:
    env.subscriber()
    env.telegram.failures = [tg_error(RETRYABLE, 502, "Bad Gateway")]
    run(env)

    def state() -> list[Any]:
        with env.factory() as session:
            return [
                [
                    (n.id, n.status, n.attempt_count, n.scheduled_at, n.updated_at)
                    for n in env.notifications()
                ],
                len(session.scalars(select(NotificationTransition.id)).all()),
                len(session.scalars(select(TaskRun.id)).all()),
            ]

    before = state()
    for _ in range(3):
        report(env)
        health(env.factory)
    assert state() == before


def test_schedules_are_the_same_with_and_without_the_switch(env: NotifyEnv) -> None:
    def plan(**values: Any) -> list[Any]:
        return plan_schedules(build_default_registry(), Settings(_env_file=None, **values))

    before = plan(**TELEGRAM)
    assert plan(**ON) == plan(**NO_TOKEN) == before
    assert plan(**OFF) == [spec for spec in before if spec.task_key not in ALERT_TASKS]

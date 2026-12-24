"""The owner's off switch holds by itself, whatever token, schedule or older settings
a worker finds (D-106). The workflow also withholds the token; that is a second lock."""

from __future__ import annotations

from typing import Any

import pytest
from test_alert_health_postgres import ALERT_TASKS, NO_TOKEN, OFF, ON, ran, report, run
from test_lifecycle_worker_postgres import make_worker, schedules
from test_notifications_postgres import TELEGRAM, TOKEN, NotifyEnv, tg_error
from test_notifications_postgres import env as env
from test_notifications_unit import settings

from screed_api.ingestion.connectors import build_default_registry
from screed_api.models import ScheduledTask
from screed_api.notifications.alert_health import DELIVER, GENERATE, SWITCHED_OFF
from screed_api.telegram.client import CONFIGURATION
from screed_api.worker import batch
from screed_api.worker.tasks import (
    HANDLERS,
    TaskSkipped,
    application_reminders_deliver,
    notifications_deliver,
    notifications_generate,
    plan_schedules,
)

REMINDERS = "applications:reminders"
SENDING = ALERT_TASKS | {REMINDERS}
#: Everything a worker needs to send, except the owner's yes.
READY = {**TELEGRAM, "application_reminders_enabled": True}


def planned(**values: Any) -> set[str]:
    chosen = settings(**values)
    return SENDING & {spec.task_key for spec in plan_schedules(build_default_registry(), chosen)}


@pytest.mark.parametrize("environment", ["production", "staging", "local", ""])
@pytest.mark.parametrize("token", [TOKEN, None])
@pytest.mark.parametrize("switch", ["missing", None, "", "  ", "false", "0", "off"])
def test_only_an_explicit_yes_turns_sending_on(switch: Any, token: Any, environment: str) -> None:
    values = {**READY, "telegram_bot_token": token, "environment": environment}
    values.pop("screed_alerts_enabled", None)
    if switch != "missing":
        values["screed_alerts_enabled"] = switch
    chosen = settings(**values)
    assert not chosen.alerts_scheduled and not chosen.alerts_token_missing
    assert planned(**values) == set()


@pytest.mark.parametrize("switch", ["true", "TRUE", True, "1"])
def test_an_explicit_yes_works_as_before(switch: Any) -> None:
    assert planned(**{**READY, "screed_alerts_enabled": switch}) == SENDING
    no_reminders = {**READY, "application_reminders_enabled": False}
    assert planned(**{**no_reminders, "screed_alerts_enabled": switch}) == ALERT_TASKS


def test_a_misspelt_switch_stops_the_worker_instead_of_guessing() -> None:
    with pytest.raises(ValueError, match="screed_alerts_enabled"):
        settings(**{**READY, "screed_alerts_enabled": "ture"})


pg = pytest.mark.postgres
SWITCHES = pytest.mark.parametrize("switch", [None, False])


@pg
@SWITCHES
def test_alerts_queued_while_on_stay_put_once_it_is_off(env: NotifyEnv, switch: Any) -> None:
    """The setting changes between queueing and delivery. The token is still there."""
    env.subscriber()
    run(env, NO_TOKEN)  # queues, cannot send
    waiting = env.statuses()
    assert set(waiting) == {"pending"}
    env.clock.advance(minutes=30)
    result = run(env, {**READY, "screed_alerts_enabled": switch})
    assert (result.exit_code, result.alerts) == (batch.OK, "off")
    assert not SENDING & set(ran(result))
    assert env.telegram.sent == [] and env.statuses() == waiting
    env.clock.advance(hours=1)
    run(env, ON)  # the owner's yes sends them, once
    env.clock.advance(hours=1)
    run(env, ON)
    assert len(env.telegram.sent) == 1 and set(env.statuses()) == {"sent"}


@pg
@SWITCHES
def test_a_task_that_is_still_scheduled_does_not_send(env: NotifyEnv, switch: Any) -> None:
    """Another worker's older settings put the tasks back after this one started."""
    env.subscriber()
    run(env, NO_TOKEN)
    waiting = env.statuses()
    env.clock.advance(hours=2)
    worker = make_worker(
        env.factory,
        env.clock,
        worker_schedule_fixture_sources=False,
        **{**READY, "screed_alerts_enabled": switch},
    )
    worker.context.telegram_factory = lambda: env.telegram  # type: ignore[assignment,return-value]
    worker.start()
    with env.factory() as session, session.begin():
        for key, kind in (
            (GENERATE, "notifications_generate"),
            (DELIVER, "notifications_deliver"),
            (REMINDERS, "application_reminders"),
        ):
            assert kind in HANDLERS
            task = session.query(ScheduledTask).filter_by(task_key=key).one_or_none()
            if task is None:
                task = ScheduledTask(task_key=key, task_type=kind, interval_seconds=300, params={})
                session.add(task)
            task.enabled, task.next_run_at = True, env.clock()
    statuses = {r["task_key"]: r["status"] for r in worker.run_due().ran}
    assert {statuses[key] for key in SENDING} == {"skipped"}
    assert env.telegram.sent == [] and env.statuses() == waiting
    # Health calls it what it is, not a delivery problem that will pass.
    reasons, alerts = report(env)
    assert reasons == [SWITCHED_OFF] and alerts["delivery"] == "switched_off"


@pg
@SWITCHES
def test_the_task_itself_refuses(env: NotifyEnv, switch: Any) -> None:
    worker = make_worker(env.factory, env.clock, **{**READY, "screed_alerts_enabled": switch})
    worker.context.telegram_factory = lambda: pytest.fail("no client may be made")
    for task in (notifications_generate, notifications_deliver, application_reminders_deliver):
        with pytest.raises(TaskSkipped, match="alerts_off"):
            task(worker.context, {})


@pg
def test_health_tells_the_states_apart_before_anyone_uses_alerts(env: NotifyEnv) -> None:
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


@pg
def test_health_tells_a_rejected_token_from_another_failure(
    env: NotifyEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.subscriber()
    env.telegram.failures = [tg_error(CONFIGURATION, 401, "Unauthorized")]
    run(env, ON)
    assert report(env)[1]["delivery"] == "token_rejected"

    def broken(*_: Any, **__: Any) -> dict[str, Any]:
        raise RuntimeError("synthetic")

    env.clock.advance(hours=2)
    monkeypatch.setitem(HANDLERS, "notifications_deliver", broken)
    run(env, ON)
    assert report(env)[1]["delivery"] == "failing"
    assert schedules(env.factory)[DELIVER].last_status == "failed"

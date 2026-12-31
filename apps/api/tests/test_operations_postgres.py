"""Production operations layer on real PostgreSQL (local; no provider is contacted).

Scheduled worker batches (restricted role, deadlines, signals, interruption,
outages), admin-health detections for scheduled workers and ingestion
freshness, and the webhook report. Backups: ``test_backup_postgres.py``.
"""

from __future__ import annotations

import json
import subprocess
import threading
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from test_db_roles_postgres import app_engine  # noqa: F401 - fixture
from test_lifecycle_worker_postgres import (  # noqa: F401 - bundled_dates: for every test here
    T0,
    MutableClock,
    bundled_dates,
    make_worker,
    schedules,
)
from test_notifications_postgres import NotifyEnv
from test_notifications_postgres import env as notify_env  # noqa: F401 - fixture
from test_release_postgres import HEADERS, health, make_client

from screed_api.config import Settings
from screed_api.ingestion.connectors import build_default_registry
from screed_api.ingestion.registry import ConnectorRegistry, sync_registered_sources
from screed_api.models import (
    JobMatch,
    Notification,
    PreferenceProfile,
    ScheduledTask,
    Source,
    SourceRun,
    TaskRun,
    User,
    WorkerHeartbeat,
)
from screed_api.preferences import fingerprint, load_criteria
from screed_api.telegram.client import TelegramClient
from screed_api.worker import batch, cli
from screed_api.worker.runner import Worker
from screed_api.worker.scheduler import is_outdated
from screed_api.worker.tasks import HANDLERS
from screed_api.worker.trigger import TriggerContext

pytestmark = pytest.mark.postgres


class Ticker:
    """A monotonic clock that advances ``step`` seconds per call."""

    def __init__(self, step: float = 0.0) -> None:
        self.value, self.step = 0.0, step

    def __call__(self) -> float:
        self.value += self.step
        return self.value


# -- worker batches -------------------------------------------------------------------------


def test_owner_credentials_are_refused_before_any_task_runs(pg_session_factory) -> None:
    with pg_session_factory() as session:
        problems = batch.role_problems(session)
    assert "owns_database" in problems or "superuser" in problems
    worker = make_worker(pg_session_factory, MutableClock(T0))
    result = batch.run_batch(worker, max_seconds=60)
    assert result.exit_code == batch.UNSAFE_ROLE and result.ran == []
    assert schedules(pg_session_factory) == {}  # not even started


def test_restricted_role_runs_the_batch_to_completion(app_engine) -> None:  # noqa: F811
    engine, _owner = app_engine
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        assert batch.role_problems(session) == []
    worker = make_worker(factory, MutableClock(T0), worker_id="w-batch")
    result = batch.run_batch(worker, max_seconds=600)
    assert result.exit_code == batch.OK, result.summary()
    assert result.outcome == "completed" and result.ran
    # A clean stop is recorded, and a second batch finds nothing due (idempotent).
    with factory() as session:
        beat = session.get(WorkerHeartbeat, "w-batch")
        assert beat is not None and beat.stopped_at is not None
    again = batch.run_batch(make_worker(factory, MutableClock(T0), "w-batch-2"), max_seconds=600)
    assert again.ran == []


def trigger(origin: str, run_id: str, execution_id: str | None = None) -> TriggerContext:
    return TriggerContext(
        origin=origin,
        github_event="schedule" if origin == "github_schedule" else "workflow_dispatch",
        github_run_id=run_id,
        github_run_attempt="1",
        execution_id=execution_id,
    )


def triggered_worker(factory, clock: MutableClock, context: TriggerContext):  # noqa: ANN001, ANN201
    worker = make_worker(factory, clock, context.worker_id())
    worker.trigger = context
    return worker


def test_a_batch_records_its_trigger_and_ingestion_result(app_engine) -> None:  # noqa: F811
    engine, _owner = app_engine
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    context = trigger("vercel_schedule", "4711", "schx_1")
    worker = triggered_worker(factory, MutableClock(T0), context)
    result = batch.run_batch(worker, max_seconds=600)
    assert result.exit_code == batch.OK, result.summary()
    ingested = [r for r in result.ran if r["task_key"].startswith("ingest:")]
    assert ingested and all(r["ingestion"]["inserted"] > 0 for r in ingested)
    assert all("ingestion" not in r for r in result.ran if r not in ingested)
    with factory() as session:
        task_runs = session.scalars(select(TaskRun)).all()
        assert len(task_runs) == len(result.ran)
        for run in task_runs:
            assert run.details["trigger"] == context.as_dict()
            assert run.worker_id.startswith("gha-4711-1:")


def test_simultaneous_triggers_ingest_each_source_once(pg_session_factory) -> None:
    """Both schedulers, and the same occurrence delivered twice, at one moment.

    GitHub's concurrency group already queues these runs; this is the database's
    own guarantee, should two ever run together.
    """
    clock = MutableClock(T0)
    make_worker(pg_session_factory, clock, "w-setup").start()
    triggers = [
        trigger("vercel_schedule", "1", "schx_1"),
        trigger("vercel_schedule", "2", "schx_1"),
        trigger("github_schedule", "3"),
    ]
    results: list[batch.BatchResult] = []
    barrier = threading.Barrier(len(triggers))

    def run(context: TriggerContext) -> None:
        worker = triggered_worker(pg_session_factory, clock, context)
        barrier.wait(30)
        results.append(batch.run_batch(worker, max_seconds=600, require_restricted=False))

    threads = [threading.Thread(target=run, args=(context,)) for context in triggers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(120)
    assert [r.exit_code for r in results] == [batch.OK] * 3, [r.summary() for r in results]
    ran = [item["task_key"] for r in results for item in r.ran]
    ingested = [key for key in ran if key.startswith("ingest:")]
    assert ingested and len(ran) == len(set(ran))  # every due task ran exactly once
    with pg_session_factory() as session:
        source_runs = session.scalars(select(SourceRun.source_id)).all()
    assert len(source_runs) == len(set(source_runs)) == len(ingested)


def test_simultaneous_triggers_send_each_message_once(
    pg_session_factory,
    notify_env: NotifyEnv,  # noqa: F811
) -> None:
    """The same for Telegram: four runs at one moment, one message per user."""
    env = notify_env
    people = [("ada@example.com", 1001), ("ben@example.com", 1002)]
    for email, chat in people:
        env.subscriber(email, chat, min_score=0)
    env.generate()
    results: list[batch.BatchResult] = []
    barrier = threading.Barrier(4)

    def run(number: int) -> None:
        worker = Worker(
            pg_session_factory,
            env.settings,
            ConnectorRegistry(),
            worker_id=trigger("github_schedule", str(number)).worker_id(),
            now=env.clock,
            telegram_factory=lambda: env.telegram,  # type: ignore[arg-type,return-value]
        )
        worker.context.monotonic, worker.context.sleep = env.ticks.monotonic, env.ticks.sleep
        barrier.wait(30)
        results.append(batch.run_batch(worker, max_seconds=600, require_restricted=False))

    threads = [threading.Thread(target=run, args=(n,)) for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(120)
    assert [r.exit_code for r in results] == [batch.OK] * 4, [r.summary() for r in results]
    texts = [(int(m["chat_id"]), m["text"]) for m in env.telegram.sent]
    assert {chat for chat, _ in texts} == {1001, 1002}
    assert len(texts) == len(set(texts))
    with pg_session_factory() as session:
        rows = session.execute(select(Notification.status, Notification.attempt_count)).all()
    assert rows and {tuple(row) for row in rows} == {("sent", 1)}


def test_a_late_run_says_how_late_it_is(
    pg_session_factory, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    clock = MutableClock(T0)

    def run(number: int, *, dies: bool = False) -> batch.BatchResult:
        worker = make_worker(pg_session_factory, clock, f"gha-{number}-1:x")
        if dies:  # started, never stopped: it proves nothing was finished
            worker.start()
            return batch.BatchResult()
        return batch.run_batch(worker, max_seconds=600, require_restricted=False)

    first = run(1)
    assert (first.gap, first.late) == (None, False)
    clock.advance(hours=2)
    second = run(2)
    assert second.summary()["minutes_since_last_run"] == 120 and not second.late
    clock.advance(hours=2)
    run(3, dies=True)
    clock.advance(hours=3)
    third = run(4)
    assert third.summary()["minutes_since_last_run"] == 300 and third.late
    clock.advance(hours=8)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    worker = make_worker(pg_session_factory, clock, "gha-5-1:x")
    code = cli._batch(worker, 600, False, Settings(_env_file=None, environment="test"))
    assert code == batch.OK
    assert "::warning::late: the last finished run was 8.0 hours ago" in capsys.readouterr().out


def test_deadline_stops_claiming_and_the_next_batch_resumes(pg_session_factory) -> None:
    clock = MutableClock(T0)
    first = make_worker(pg_session_factory, clock, "w-deadline", worker_import_concurrency=1)
    # Each monotonic read advances 40 s: one import fits before the 60 s after which none starts.
    result = batch.run_batch(first, max_seconds=120, require_restricted=False, monotonic=Ticker(40))
    assert result.outcome == "deadline_reached" and len(result.ran) == 1
    due = [t for t in schedules(pg_session_factory).values() if t.next_run_at <= T0]
    assert due, "unclaimed tasks stay due for the next run"
    rest = batch.run_batch(
        make_worker(pg_session_factory, clock, "w-resume"),
        max_seconds=600,
        require_restricted=False,
    )
    assert rest.outcome == "completed"
    assert {r["task_key"] for r in rest.ran}.isdisjoint({r["task_key"] for r in result.ran})


def test_slow_housekeeping_does_not_keep_matching_from_running(
    pg_session_factory,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production, 30 December: merging duplicates took nine minutes and the time was up
    before the most overdue task, matching, had its turn."""
    clock = MutableClock(T0)
    make_worker(pg_session_factory, clock).start()
    with pg_session_factory() as session, session.begin():
        session.execute(
            update(ScheduledTask)
            .where(ScheduledTask.task_key == "maintenance:duplicates")
            .values(next_run_at=T0 - timedelta(days=1))
        )
    now = [0.0]

    def slow(ctx, params):  # noqa: ANN001, ANN202
        now[0] += 10_000
        return {}

    monkeypatch.setitem(HANDLERS, "detect_duplicates", slow)
    worker = make_worker(pg_session_factory, clock, "w-slow")
    result = batch.run_batch(
        worker, max_seconds=780, require_restricted=False, monotonic=lambda: now[0]
    )
    keys = [r["task_key"] for r in result.ran]
    assert result.outcome == "deadline_reached" and keys[-1] == "maintenance:duplicates"
    assert keys.index("maintenance:matching") < keys.index("maintenance:duplicates")


class NoTelegram:
    """Stands in for the Bot API client; there is nobody to send to here."""

    def close(self) -> None: ...


def late_batch(factory, *, hours: int = 7, alerts: bool = True, **kwargs):  # noqa: ANN001, ANN003, ANN201
    """One batch hours after the last, with everything overdue in the order
    production had: alerts, then matching, then the import."""

    class Ticking(MutableClock):
        def __call__(self) -> datetime:
            self.advance(seconds=1)
            return self.value

    clock = Ticking(T0)
    overrides = {"telegram_bot_token": "1:test", "telegram_webhook_secret": "s" * 32}
    worker = make_worker(factory, clock, "w-late", **(overrides if alerts else {}))
    worker.context.telegram_factory = NoTelegram
    worker.start()
    order = ["notifications:deliver", "notifications:generate", "maintenance:matching"]
    with factory() as session, session.begin():
        for task in session.scalars(select(ScheduledTask)):
            position = order.index(task.task_key) if task.task_key in order else len(order)
            task.next_run_at = T0 + timedelta(minutes=position)
    clock.advance(hours=hours)
    return batch.run_batch(worker, max_seconds=600, require_restricted=False, **kwargs)


def test_jobs_imported_in_a_late_run_are_matched_and_alerted_in_that_run(
    pg_session_factory,  # noqa: ANN001
) -> None:
    with pg_session_factory() as session, session.begin():
        user = User(status="active")
        session.add(user)
        session.flush()
        criteria = {"job_functions": ["engineering"], "titles": ["Engineer"]}
        session.add(
            PreferenceProfile(
                user_id=user.id,
                name="Search",
                criteria=criteria,
                notifications={},
                fingerprint=fingerprint(load_criteria(criteria)),
            )
        )
    result = late_batch(pg_session_factory)
    assert result.exit_code == batch.OK, result.summary()
    keys = [r["task_key"] for r in result.ran]
    # Imports go first although the alert tasks were due before them ...
    assert [k.startswith("ingest:") for k in keys] == [True] * 2 + [False] * (len(keys) - 2)
    # ... so matching sees every new job in one pass, classified by today's rules. It does
    # not wait for the housekeeping behind it, and looks again at what that changed.
    due = ["notifications:deliver", "notifications:generate", "maintenance:matching"]
    assert keys[2:6] == ["maintenance:reclassify", due[2], due[0], due[1]]
    assert keys[-3:] == [due[2], due[1], due[0]]
    assert [keys.count(k) for k in due] == [2, 2, 2]
    with pg_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(JobMatch)) > 0


def test_the_follow_up_starts_no_alert_task_while_alerts_are_off(pg_session_factory) -> None:
    keys = [r["task_key"] for r in late_batch(pg_session_factory, alerts=False).ran]
    assert [k.startswith("ingest:") for k in keys[:3]] == [True, True, False]
    assert keys[2:4] == ["maintenance:reclassify", "maintenance:matching"]
    assert not {"notifications:generate", "notifications:deliver"} & set(keys)


def test_the_follow_up_runs_only_what_new_work_made_outdated(pg_session_factory) -> None:
    make_worker(pg_session_factory, MutableClock(T0)).start()
    key, inputs = batch.FOLLOW_UP[0]
    before, after = T0 - timedelta(minutes=1), T0 + timedelta(minutes=1)

    def outdated(ingested: tuple[str, datetime], matching: tuple[str | None, datetime | None]):  # noqa: ANN202
        with pg_session_factory() as session, session.begin():
            for name, (status, at) in (("ingest:fixture_board_a", ingested), (key, matching)):
                session.execute(
                    update(ScheduledTask)
                    .where(ScheduledTask.task_key == name)
                    .values(last_status=status, last_started_at=at, last_finished_at=at)
                )
        with pg_session_factory() as session:
            return is_outdated(session, key, inputs)

    assert outdated(("succeeded", after), ("succeeded", T0))
    assert outdated(("succeeded", T0), (None, None))  # never matched yet
    assert not outdated(("succeeded", before), ("succeeded", T0))
    assert not outdated(("succeeded", after), ("failed", T0))  # keeps its backoff
    assert not outdated(("skipped", after), ("succeeded", T0))
    assert not outdated(("failed", after), ("succeeded", T0))


def test_a_stop_signal_finishes_cleanly(pg_session_factory) -> None:
    worker = make_worker(
        pg_session_factory, MutableClock(T0), "w-signal", worker_import_concurrency=1
    )
    original = worker._execute

    def run_one_then_signal(task):  # noqa: ANN001, ANN202
        outcome = original(task)
        worker.stop()  # as the SIGTERM handler does
        return outcome

    worker._execute = run_one_then_signal  # type: ignore[method-assign]
    result = batch.run_batch(worker, max_seconds=600, require_restricted=False)
    assert result.outcome == "stopped" and result.stopped_by == "signal"
    assert len(result.ran) == 1 and result.exit_code == batch.OK
    with pg_session_factory() as session:
        assert session.get(WorkerHeartbeat, "w-signal").stopped_at is not None


def test_an_interrupted_run_is_recovered_by_lease_expiry(pg_session_factory) -> None:
    clock = MutableClock(T0)
    crashed = make_worker(pg_session_factory, clock, "w-crashed")
    crashed.start()
    with pg_session_factory() as session, session.begin():
        task = session.scalars(select(ScheduledTask).order_by(ScheduledTask.task_key)).first()
        task.lease_owner, task.lease_expires_at = "w-crashed", T0 + timedelta(seconds=120)
        key = task.task_key
    # The job was killed mid-task (no completion, no clean stop). After the lease
    # expires, the next scheduled batch claims and completes the task.
    clock.advance(minutes=5)
    result = batch.run_batch(
        make_worker(pg_session_factory, clock, "w-next"), max_seconds=600, require_restricted=False
    )
    assert key in {r["task_key"] for r in result.ran}
    assert schedules(pg_session_factory)[key].lease_owner is None


@pytest.mark.parametrize(("outages", "expected"), [(2, batch.OK), (9, batch.DATABASE_UNAVAILABLE)])
def test_database_outages_are_retried_with_a_bound(pg_session_factory, outages, expected) -> None:
    worker = make_worker(pg_session_factory, MutableClock(T0), "w-outage")
    waits: list[int] = []
    worker._wait_out_outage = lambda n, _e: waits.append(n)  # type: ignore[method-assign]
    original, failures = worker.run_due, {"left": outages}

    def flaky(max_tasks: int = 100, **kwargs):  # noqa: ANN003, ANN202
        if failures["left"]:
            failures["left"] -= 1
            raise OperationalError("SELECT 1", {}, Exception("server closed the connection"))
        return original(max_tasks=max_tasks, **kwargs)

    worker.run_due = flaky  # type: ignore[method-assign]
    result = batch.run_batch(worker, max_seconds=600, require_restricted=False)
    assert result.exit_code == expected
    assert waits == list(range(1, min(outages, 4) + 1))  # exponential backoff steps, bounded


def test_overlapping_batches_never_run_a_task_twice(pg_session_factory) -> None:
    clock = MutableClock(T0)
    results: list[batch.BatchResult] = []

    def run(name: str) -> None:
        worker = make_worker(pg_session_factory, clock, name)
        results.append(batch.run_batch(worker, max_seconds=600, require_restricted=False))

    threads = [threading.Thread(target=run, args=(f"w-par-{i}",)) for i in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    keys = [r["task_key"] for res in results for r in res.ran]
    assert keys and len(keys) == len(set(keys))


def test_step_summary_holds_no_urls_or_secrets(tmp_path, pg_session_factory) -> None:
    worker = make_worker(pg_session_factory, MutableClock(T0), "w-summary")
    result = batch.run_batch(worker, max_seconds=600, require_restricted=False)
    target = tmp_path / "summary.md"
    batch.write_step_summary({"worker_id": "w", **result.summary()}, str(target))
    written = target.read_text()
    assert "Worker batch: completed" in written and "| `" in written
    assert "postgresql" not in written and "://" not in written


# -- admin health: scheduled worker mode and ingestion freshness -------------------------------


def heartbeat(
    factory,  # noqa: ANN001
    ago: timedelta,
    *,
    finished: bool = True,
    worker_id: str = "batch:runner:1:abc",
    ran_for: timedelta = timedelta(minutes=1),
) -> None:
    """A worker that was last seen ``ago`` and started ``ran_for`` before that."""
    seen = datetime.now(UTC) - ago
    with factory() as session, session.begin():
        session.add(
            WorkerHeartbeat(
                worker_id=worker_id,
                hostname="runner",
                started_at=seen - ran_for,
                last_seen_at=seen,
                stopped_at=seen if finished else None,
            )
        )


def task_due(factory, ago: timedelta) -> None:  # noqa: ANN001
    with factory() as session, session.begin():
        session.add(
            ScheduledTask(
                task_key="ingest:test",
                task_type="ingest",
                enabled=True,
                interval_seconds=7200,
                next_run_at=datetime.now(UTC) - ago,
            )
        )


CONTINUOUS = "host:1:abc"
H, M = timedelta(hours=1), timedelta(minutes=1)


def worker_reasons(factory, **settings) -> set[str]:  # noqa: ANN001, ANN003
    body = health(factory, **settings)
    found = {r for r in body["reasons"] if r.startswith(("worker_", "tasks_", "notification_b"))}
    assert not found or body["status"] != "ok"
    return found


def test_the_worker_mode_comes_from_the_worker_itself(pg_session_factory) -> None:
    assert Settings(_env_file=None).ops_worker_mode == "auto"
    body = health(pg_session_factory)
    assert body["worker"]["mode"] == "unknown" and "worker_not_running" in body["reasons"]
    heartbeat(pg_session_factory, 3 * H, worker_id=CONTINUOUS)
    body = health(pg_session_factory)
    assert body["worker"]["mode"] == "continuous" and "worker_not_running" in body["reasons"]
    heartbeat(pg_session_factory, 2 * H)
    body = health(pg_session_factory)
    assert body["worker"]["mode"] == "scheduled"
    assert body["worker"]["last_seen_seconds_ago"] == pytest.approx(7200, abs=60)
    heartbeat(pg_session_factory, 1 * H, worker_id="gha-51370742228-1:host:abc")  # PR #37's id
    body = health(pg_session_factory)
    assert body["worker"]["mode"] == "scheduled"
    assert body["worker"]["last_seen_seconds_ago"] == pytest.approx(3600, abs=60)


def test_healthy_scheduled_worker_stays_healthy_until_the_next_run_is_late(
    pg_session_factory,
) -> None:
    """The permanent false alarm: tasks that wait for the next run are not overdue."""
    heartbeat(pg_session_factory, 8 * H)
    task_due(pg_session_factory, 6 * H)  # came due two hours after that run
    assert worker_reasons(pg_session_factory) == set()
    assert worker_reasons(pg_session_factory, ops_worker_mode="scheduled") == set()
    # The same silence from a long-running worker is a failure.
    assert worker_reasons(pg_session_factory, ops_worker_mode="continuous") == {
        "worker_not_running",
        "tasks_overdue",
    }


def test_a_task_the_last_run_left_behind_is_overdue_at_once(pg_session_factory) -> None:
    heartbeat(pg_session_factory, 5 * M)
    task_due(pg_session_factory, 10 * M)  # due before the run started, still due after it
    assert worker_reasons(pg_session_factory) == {"tasks_overdue"}


def test_a_worker_that_stopped_arriving_is_failing(pg_session_factory) -> None:
    heartbeat(pg_session_factory, 13 * H)
    task_due(pg_session_factory, 12 * H + 30 * M)
    body = health(pg_session_factory)
    assert body["status"] == "failing"
    assert worker_reasons(pg_session_factory) == {"worker_runs_missing", "tasks_overdue"}
    assert worker_reasons(pg_session_factory, ops_worker_max_gap_minutes=15 * 60) == set()


def test_runs_that_never_finish_do_not_count_as_a_working_worker(pg_session_factory) -> None:
    heartbeat(pg_session_factory, 14 * H)
    heartbeat(pg_session_factory, 1 * H, finished=False, worker_id="batch:runner:2:killed")
    assert "worker_runs_missing" in worker_reasons(pg_session_factory)
    heartbeat(pg_session_factory, 30 * M, worker_id="batch:runner:3:ok")
    assert worker_reasons(pg_session_factory) == set()


def test_continuous_worker_running_and_stopped(pg_session_factory) -> None:
    heartbeat(pg_session_factory, 2 * M, finished=False, worker_id=CONTINUOUS, ran_for=30 * H)
    assert worker_reasons(pg_session_factory) == set()
    task_due(pg_session_factory, 20 * M)
    assert worker_reasons(pg_session_factory) == {"tasks_overdue"}
    with pg_session_factory() as session, session.begin():
        session.execute(update(WorkerHeartbeat).values(stopped_at=func.now()))
    assert "worker_not_running" in worker_reasons(pg_session_factory)


def test_a_waiting_alert_is_a_backlog_only_if_a_run_missed_it(
    pg_session_factory, monkeypatch
) -> None:
    from screed_api.api import admin

    real = admin.queue_health
    waiting = 0

    def with_backlog(session, now):  # noqa: ANN001, ANN202
        return {**real(session, now), "due_backlog_oldest_seconds": waiting}

    monkeypatch.setattr(admin, "queue_health", with_backlog)
    heartbeat(pg_session_factory, 5 * H)
    waiting = 4 * 3600  # a retry that came due an hour after the run
    assert worker_reasons(pg_session_factory) == set()
    assert "notification_backlog" in worker_reasons(
        pg_session_factory, ops_worker_mode="continuous"
    )
    waiting = 6 * 3600  # the run should have sent it
    assert worker_reasons(pg_session_factory) == {"notification_backlog"}


# -- webhook registration ------------------------------------------------------------------------


def webhook_report(factory, telegram) -> dict:  # noqa: ANN001
    client = make_client(factory)
    client.app.state.telegram_client = telegram and TelegramClient(
        "123:product-bot-token", transport=httpx.MockTransport(telegram)
    )
    assert client.get("/v1/admin/telegram/webhook").status_code == 401
    response = client.get("/v1/admin/telegram/webhook", headers=HEADERS)
    assert response.status_code == 200 and "product-bot-token" not in response.text
    return response.json()


def test_webhook_report_says_what_telegram_says(pg_session_factory) -> None:
    calls: list[str] = []

    def telegram(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path.rsplit("/", 1)[-1])
        info = {
            "url": "https://api.example/v1/telegram/webhook",
            "pending_update_count": 3,
            "last_error_date": int(datetime.now(UTC).timestamp()) - 120,
            "last_error_message": "Wrong response from the webhook: 500",
            "ip_address": "203.0.113.9",
            "allowed_updates": ["message", "callback_query"],
        }
        return httpx.Response(200, json={"ok": True, "result": info})

    body = webhook_report(pg_session_factory, telegram)
    assert body.pop("last_error_seconds_ago") == pytest.approx(120, abs=10)
    assert body == {
        "state": "ok",
        "url": "https://api.example/v1/telegram/webhook",
        "pending_updates": 3,
        "allowed_updates": ["message", "callback_query"],
    }
    assert set(calls) == {"getWebhookInfo"}  # read-only


def test_webhook_report_when_telegram_cannot_answer(pg_session_factory) -> None:
    def rejected(_request: httpx.Request) -> httpx.Response:
        body = {"ok": False, "error_code": 401, "description": "Unauthorized"}
        return httpx.Response(401, json=body)

    def down(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow")

    assert webhook_report(pg_session_factory, rejected) == {"state": "token_rejected"}
    assert webhook_report(pg_session_factory, down) == {"state": "unreachable"}
    assert webhook_report(pg_session_factory, None) == {"state": "not_configured"}


def test_stale_ingestion_is_reported(pg_session_factory) -> None:
    with pg_session_factory() as session, session.begin():
        sync_registered_sources(session, build_default_registry(Settings(_env_file=None)))
        session.execute(
            update(Source)
            .where(Source.source_key == "jobicy")
            .values(is_enabled=True, last_success_at=datetime.now(UTC) - timedelta(days=3))
        )
    body = health(pg_session_factory, ops_ingestion_stale_hours=36)
    assert "ingestion_stale" in body["reasons"]
    assert body["ingestion"]["stale_enabled_sources"] == ["jobicy"]


def test_batch_cli_as_the_workflow_runs_it(pg_engine, tmp_path) -> None:
    import sys

    from recovery_support import API_ROOT, child_env

    url = pg_engine.url.render_as_string(hide_password=False)
    summary = tmp_path / "summary.md"
    env = child_env(url, GITHUB_STEP_SUMMARY=str(summary), ENVIRONMENT="test")

    def cli(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "screed_api.worker.cli", "batch", *args],
            cwd=API_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
        )

    env.pop("GITHUB_RUN_ID", None)  # started by hand
    refused = cli("--max-seconds", "60")
    assert refused.returncode == batch.UNSAFE_ROLE
    assert json.loads(refused.stdout)["worker_id"].startswith("batch:")
    assert json.loads(refused.stdout)["outcome"] == "unsafe_database_role"
    assert url.split("@")[0] not in refused.stdout + refused.stderr  # no credentials
    env |= {"GITHUB_ACTIONS": "true", "GITHUB_RUN_ID": "4711", "GITHUB_RUN_ATTEMPT": "2"}
    done = cli("--max-seconds", "300", "--allow-owner-role")
    assert done.returncode == 0, done.stderr[-2000:]
    report = json.loads(done.stdout)
    assert report["outcome"] == "completed" and report["tasks"]
    with pg_engine.connect() as connection:  # the id health recognises a batch by
        ids = list(connection.scalars(text("SELECT worker_id FROM worker_heartbeats")))
    assert report["worker_id"] in ids and report["worker_id"].startswith("gha-4711-2:")
    assert "Worker batch: completed" in summary.read_text()
    # Production never accepts the owner-role override.
    prod = subprocess.run(
        [sys.executable, "-m", "screed_api.worker.cli", "batch", "--allow-owner-role"],
        cwd=API_ROOT,
        env={**env, "ENVIRONMENT": "production"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert prod.returncode != 0

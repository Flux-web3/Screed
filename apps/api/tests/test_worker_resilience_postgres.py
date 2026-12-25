"""Batch 8: worker interruption, restart and outage recovery on real PostgreSQL.

These complement the scheduler tests in ``test_lifecycle_worker_postgres.py``
(retry backoff, lease reclaim, SKIP LOCKED) with whole-process scenarios:
graceful stop, SIGKILL, overlapping ``once`` runs, a poison task and a
database that disappears and comes back.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import subprocess
import sys
import textwrap
import threading
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from recovery_support import API_ROOT, child_env
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.orm import Session, sessionmaker
from test_accounts_postgres import ADMIN_TOKEN, Env
from test_lifecycle_worker_postgres import T0, MutableClock, make_worker, schedules, settings

from screed_api.ingestion.connectors import build_default_registry
from screed_api.models import ScheduledTask, TaskRun, WorkerHeartbeat
from screed_api.worker import runner as worker_runner
from screed_api.worker import tasks as worker_tasks
from screed_api.worker.runner import Worker

pytestmark = pytest.mark.postgres

PRUNE = "maintenance:prune"


def url_of(factory: sessionmaker[Session]) -> str:
    return factory.kw["bind"].url.render_as_string(hide_password=False)


def runs(factory: sessionmaker[Session], task_key: str) -> list[tuple[str, str, str | None]]:
    with factory() as session:
        return [
            tuple(row)
            for row in session.execute(
                select(TaskRun.worker_id, TaskRun.status, TaskRun.error)
                .where(TaskRun.task_key == task_key)
                .order_by(TaskRun.started_at, TaskRun.id)
            )
        ]


def wait_until(condition, timeout: float = 60.0) -> None:  # noqa: ANN001
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("condition not reached in time")
        time.sleep(0.05)


# --- graceful shutdown ----------------------------------------------------------------------


def test_stop_finishes_the_current_task_and_leases_nothing_more(
    pg_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = MutableClock(T0)
    worker = make_worker(pg_session_factory, clock, worker_id="w-graceful")
    worker.start()
    with pg_session_factory() as session, session.begin():  # prune is claimed first
        session.execute(
            update(ScheduledTask)
            .where(ScheduledTask.task_key == PRUNE)
            .values(next_run_at=T0 - timedelta(minutes=1))
        )
    entered, release = threading.Event(), threading.Event()

    def slow_prune(ctx: Any, params: Any) -> dict[str, Any]:
        entered.set()
        assert release.wait(30)
        return {"pruned": 0}

    monkeypatch.setitem(worker_tasks.HANDLERS, "prune", slow_prune)
    thread = threading.Thread(target=worker.run_forever)
    thread.start()
    assert entered.wait(30)
    worker.stop()  # SIGTERM handler does exactly this
    release.set()
    thread.join(30)
    assert not thread.is_alive()

    assert runs(pg_session_factory, PRUNE) == [("w-graceful", "succeeded", None)]
    tasks = schedules(pg_session_factory)
    assert all(task.lease_owner is None for task in tasks.values())  # nothing left leased
    with pg_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(TaskRun)) == 1
        beat = session.get(WorkerHeartbeat, "w-graceful")
        assert beat.stopped_at is not None and beat.current_task is None
    # Work that was not started is still due for the next worker.
    successor = make_worker(pg_session_factory, clock, worker_id="w-next")
    assert successor.run_due().count == 8


# --- unexpected termination (SIGKILL) -----------------------------------------------------

KILLED_WORKER = textwrap.dedent(
    """
    import sys, time
    from sqlalchemy import text, update
    from screed_api.config import get_settings
    from screed_api.db.session import get_session_factory
    from screed_api.ingestion.connectors import build_default_registry
    from screed_api.models import ScheduledTask
    from screed_api.worker import tasks
    from screed_api.worker.runner import Worker

    def hang(ctx, params):
        print("task-running", flush=True)
        time.sleep(600)

    tasks.HANDLERS["prune"] = hang
    factory = get_session_factory()
    worker = Worker(factory, get_settings(), build_default_registry(), worker_id="w-killed")
    worker.start()
    with factory() as session, session.begin():
        session.execute(
            update(ScheduledTask)
            .where(ScheduledTask.task_key != "maintenance:prune")
            .values(next_run_at=text("now() + interval '1 day'"))
        )
    worker.run_due(max_tasks=1)
    """
)


def test_killed_worker_loses_no_work_and_its_task_runs_once_after_lease_expiry(
    pg_session_factory: sessionmaker[Session],
) -> None:
    lease_seconds = 60
    process = subprocess.Popen(
        [sys.executable, "-c", KILLED_WORKER],
        cwd=API_ROOT,
        env=child_env(
            url_of(pg_session_factory), ENVIRONMENT="test", WORKER_LEASE_SECONDS=str(lease_seconds)
        ),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout is not None
        assert process.stdout.readline().strip() == "task-running", process.stderr
        os.kill(process.pid, signal.SIGKILL)  # OOM kill, host failure, kill -9
        process.wait(timeout=30)
    finally:
        if process.poll() is None:
            process.kill()
    killed_at = datetime.now(UTC)

    task = schedules(pg_session_factory)[PRUNE]
    assert task.lease_owner == "w-killed"  # the claim was committed before the work began
    assert runs(pg_session_factory, PRUNE) == [("w-killed", "running", None)]
    with pg_session_factory() as session:
        assert session.get(WorkerHeartbeat, "w-killed").stopped_at is None  # no clean stop

    # Admin health shows the dead worker's lease once it has expired.
    env = Env(pg_session_factory)
    env.clock.value = killed_at + timedelta(seconds=lease_seconds + 5)
    health = env.client.get(
        "/v1/admin/health", headers={"Authorization": f"Bearer {ADMIN_TOKEN}"}
    ).json()
    assert "task_leases_expired" in health["reasons"]
    assert health["worker"]["expired_task_leases"] == 1

    # A replacement worker does not touch the lease while it is valid...
    clock = MutableClock(killed_at + timedelta(seconds=5))
    replacement = Worker(
        pg_session_factory,
        settings(worker_lease_seconds=lease_seconds),
        build_default_registry(),
        worker_id="w-replacement",
        now=clock,
    )
    assert replacement.run_due().count == 0
    # ...then reclaims it once expired, closes the orphaned run and runs the task once.
    clock.advance(seconds=lease_seconds + 5)
    outcome = replacement.run_due().ran
    assert [(r["task_key"], r["status"], r["attempt"]) for r in outcome] == [
        (PRUNE, "succeeded", 1)
    ]
    assert runs(pg_session_factory, PRUNE) == [
        ("w-killed", "failed", "lease expired before completion"),
        ("w-replacement", "succeeded", None),
    ]
    assert schedules(pg_session_factory)[PRUNE].lease_owner is None


# --- overlapping ``once`` invocations -----------------------------------------------------


def test_overlapping_once_invocations_run_each_task_exactly_once(
    pg_session_factory: sessionmaker[Session],
) -> None:
    command = [sys.executable, "-m", "screed_api.worker.cli", "once"]
    env = child_env(url_of(pg_session_factory), ENVIRONMENT="test")
    processes = [
        subprocess.Popen(
            command, cwd=API_ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        for _ in range(3)
    ]
    outputs = [process.communicate(timeout=300) for process in processes]
    for process, (_, stderr) in zip(processes, outputs, strict=True):
        assert process.returncode == 0, stderr.decode()[-2000:]
    ran = Counter(run["task_key"] for stdout, _ in outputs for run in json.loads(stdout)["ran"])
    # Seven maintenance and notification tasks, two fixtures and the sixty approved
    # live sources (49 on the owner's decision alone), which are skipped because no operator
    # has enabled them.
    assert len(ran) == 69 and set(ran.values()) == {1}
    with pg_session_factory() as session:
        per_task = dict(
            session.execute(select(TaskRun.task_key, func.count()).group_by(TaskRun.task_key)).all()
        )
        assert per_task == dict.fromkeys(ran, 1)
        # A real process sees the shipped approvals: approved but off, so skipped.
        unfinished = session.execute(
            select(TaskRun.task_key, TaskRun.status).where(TaskRun.status != "succeeded")
        ).all()
        assert sorted(tuple(row) for row in unfinished) == [
            (f"ingest:{key}", "skipped")
            for key in (
                "ashby-idinsight",
                "ashby-lemfi",
                "ashby-livekit",
                "ashby-m-kopa",
                "ashby-oyster",
                "ashby-ozow",
                "ashby-supabase",
                "ashby-taptapsend",
                "authenticjobs",
                "bamboohr-africapractice",
                "bamboohr-busara",
                "bamboohr-cellulant",
                "bamboohr-chowdeck",
                "bamboohr-duplo",
                "bamboohr-flutterwavego",
                "bamboohr-raenest",
                "bamboohr-yellowcard",
                "breezy-busha",
                "breezy-cowrywise",
                "cryptojobslist",
                "greenhouse-beaconpowerservices",
                "greenhouse-binance",
                "greenhouse-canonical",
                "greenhouse-cloudflare",
                "greenhouse-consensys",
                "greenhouse-datadog",
                "greenhouse-educate",
                "greenhouse-elastic",
                "greenhouse-flyzipline",
                "greenhouse-gitlab",
                "greenhouse-givedirectly",
                "greenhouse-grafanalabs",
                "greenhouse-jumia",
                "greenhouse-luno",
                "greenhouse-mongodb",
                "greenhouse-moniepoint",
                "greenhouse-monzo",
                "greenhouse-mozilla",
                "greenhouse-okx",
                "greenhouse-oneacrefund",
                "greenhouse-payoneer",
                "greenhouse-ripple",
                "greenhouse-stripe",
                "greenhouse-teachforall",
                "greenhouse-thunes",
                "greenhouse-wikimedia",
                "himalayas",
                "hotnigerianjobs",
                "jobicy",
                "jobsly",
                "jobzilla",
                "myjobmag-ng",
                "myjobnigeria",
                "nelex",
                "nycjobs",
                "pinpoint-sunking",
                "platsbanken",
                "pythonorg",
                "realworkfromanywhere",
                "remotefirstjobs",
                "remoteok",
                "smartrecruiters-huskpowersystems",
                "teachingvacancies",
                "usajobs",
                "web3career",
                "weworkremotely",
                "workable-kuda",
            )
        ]
        stopped = session.scalars(select(WorkerHeartbeat.stopped_at)).all()
        assert len(stopped) == 3 and all(stopped)  # every invocation recorded its stop


# --- poison task ---------------------------------------------------------------------------


def test_poison_task_backs_off_to_the_cap_without_blocking_other_work(
    pg_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    cap = 900
    clock = MutableClock(T0)
    worker = make_worker(
        pg_session_factory,
        clock,
        worker_retry_base_seconds=60,
        worker_retry_max_seconds=cap,
    )
    worker.start()

    def poison(ctx: Any, params: Any) -> dict[str, Any]:
        raise ValueError("malformed input that never parses")

    monkeypatch.setitem(worker_tasks.HANDLERS, "lifecycle", poison)
    delays = []
    for _ in range(8):
        worker.run_due()
        task = schedules(pg_session_factory)["maintenance:lifecycle"]
        assert task.lease_owner is None
        delays.append((task.next_run_at - clock.value).total_seconds())
        clock.value = task.next_run_at + timedelta(seconds=1)
    # 60 s doubling (+ up to 10 % jitter) until the cap, then the cap (+ jitter) for good.
    for failures, delay in enumerate(delays, start=1):
        expected = min(cap, 60 * 2 ** (failures - 1))
        assert expected <= delay <= expected * 1.1, (failures, delay)
    task = schedules(pg_session_factory)["maintenance:lifecycle"]
    assert task.consecutive_failures == 8 and task.enabled  # never silently disabled
    assert "ValueError: malformed input" in task.last_error
    # Other tasks kept running on their own schedules.
    statuses = {
        key: value.last_status
        for key, value in schedules(pg_session_factory).items()
        if key != "maintenance:lifecycle"
    }
    assert set(statuses.values()) == {"succeeded"}

    env = Env(pg_session_factory)
    env.clock.value = clock.value
    health = env.client.get(
        "/v1/admin/health", headers={"Authorization": f"Bearer {ADMIN_TOKEN}"}
    ).json()
    assert "tasks_failing" in health["reasons"]
    assert health["worker"]["failing_tasks"] == ["maintenance:lifecycle"]
    assert "malformed" not in json.dumps(health)  # no error text in health output


# --- database outage ----------------------------------------------------------------------


class SwitchableFactory:
    """A session factory whose database can be taken away and given back."""

    def __init__(self, good: sessionmaker[Session]) -> None:
        self.good = good
        self.bad_engine = create_engine(
            "postgresql+psycopg://screed:never-logged-secret@127.0.0.1:9/screed",
            connect_args={"connect_timeout": 2},
        )
        self.bad = sessionmaker(bind=self.bad_engine)
        self.available = False
        self.released = 0

    def __call__(self) -> Session:
        return (self.good if self.available else self.bad)()

    def release(self) -> None:
        self.released += 1


def test_worker_survives_a_database_outage_and_resumes(
    pg_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(worker_runner, "OUTAGE_BACKOFF_BASE_SECONDS", 0.05)
    monkeypatch.setattr(worker_runner, "OUTAGE_BACKOFF_CAP_SECONDS", 0.2)
    factory = SwitchableFactory(pg_session_factory)
    worker = Worker(
        factory,  # type: ignore[arg-type]
        settings(),
        build_default_registry(),
        worker_id="w-outage",
        release_connections=factory.release,
    )
    caplog.set_level(logging.INFO, logger="screed.worker")
    thread = threading.Thread(target=worker.run_forever)
    thread.start()
    try:
        outage_logs = lambda: [  # noqa: E731
            r for r in caplog.records if r.getMessage() == "database unavailable; worker will retry"
        ]
        wait_until(lambda: len(outage_logs()) >= 3)  # still alive, still retrying
        assert thread.is_alive()
        factory.available = True  # the database comes back
        wait_until(lambda: len(runs(pg_session_factory, PRUNE)) == 1)
        wait_until(
            lambda: any(r.getMessage() == "database available again" for r in caplog.records)
        )
    finally:
        worker.stop()
        thread.join(60)
        factory.bad_engine.dispose()
    assert not thread.is_alive()

    first = outage_logs()[0]
    assert first.error == "OperationalError" and first.consecutive_outages == 1
    assert [r.consecutive_outages for r in outage_logs()[:3]] == [1, 2, 3]
    assert factory.released >= 3  # pooled connections dropped on every outage
    logged = "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert "never-logged-secret" not in logged
    with pg_session_factory() as session:
        assert session.scalar(select(func.count()).where(TaskRun.status == "succeeded")) == 9
        assert session.get(WorkerHeartbeat, "w-outage").stopped_at is not None


def test_outage_while_recording_a_result_keeps_the_lease_for_a_rerun(
    pg_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The database disappears after the task ran but before its result was stored."""
    clock = MutableClock(T0)
    worker = make_worker(pg_session_factory, clock, worker_id="w-flaky")
    worker.start()
    with pg_session_factory() as session, session.begin():
        session.execute(
            update(ScheduledTask)
            .where(ScheduledTask.task_key != PRUNE)
            .values(next_run_at=T0 + timedelta(days=1))
        )
    factory = SwitchableFactory(pg_session_factory)
    factory.available = True
    worker.session_factory = factory  # type: ignore[assignment]
    real_prune = worker_tasks.HANDLERS["prune"]

    def prune_then_outage(ctx: Any, params: Any) -> Any:
        result = real_prune(ctx, params)
        factory.available = False
        return result

    monkeypatch.setitem(worker_tasks.HANDLERS, "prune", prune_then_outage)
    with pytest.raises(worker_runner.DATABASE_OUTAGE):
        worker.run_due()
    factory.bad_engine.dispose()
    assert schedules(pg_session_factory)[PRUNE].lease_owner == "w-flaky"
    assert runs(pg_session_factory, PRUNE) == [("w-flaky", "running", None)]

    monkeypatch.setitem(worker_tasks.HANDLERS, "prune", real_prune)
    clock.advance(seconds=worker.settings.worker_lease_seconds + 1)
    successor = make_worker(pg_session_factory, clock, worker_id="w-after")
    assert [r["status"] for r in successor.run_due().ran] == ["succeeded"]
    assert runs(pg_session_factory, PRUNE)[-1] == ("w-after", "succeeded", None)


# --- notification delivery across an interruption and a restart ---------------------------


def test_restart_after_interrupted_delivery_sends_each_alert_exactly_once(
    pg_session_factory: sessionmaker[Session],
) -> None:
    from test_notifications_postgres import RETRYABLE, NotifyEnv, tg_error
    from test_search_api_postgres import ingest

    from screed_api.models import Job

    ingest(pg_session_factory, "fixture_board_a")
    ingest(pg_session_factory, "fixture_board_b")
    with pg_session_factory() as session, session.begin():
        session.execute(update(Job).values(is_synthetic=False))  # test database only
    env = NotifyEnv(pg_session_factory)
    env.subscriber(min_score=85)
    env.subscriber("bob@example.com", tg=2002, min_score=85)
    env.generate()
    pending = len(env.notifications())
    assert pending >= 2
    # Telegram goes away after the first message of the batch.
    real_send = env.telegram.send_message

    def send_then_outage(*args: Any, **kwargs: Any) -> Any:
        if env.telegram.sent:
            raise tg_error(RETRYABLE, 0, "timeout (ReadTimeout)")
        return real_send(*args, **kwargs)

    env.telegram.send_message = send_then_outage  # type: ignore[method-assign]
    first = env.deliver(worker="w-before-restart")
    assert first.sent == 1 and first.retrying >= 1
    assert env.statuses().get("sent") == 1  # only Telegram-confirmed sends are "sent"

    # The worker restarts: generation runs again and a new worker id delivers.
    env.telegram.send_message = real_send  # type: ignore[method-assign]
    env.generate()
    assert len(env.notifications()) == pending  # no duplicate notification rows
    env.clock.advance(hours=1)
    env.deliver(worker="w-after-restart")
    assert env.statuses() == {"sent": pending}
    delivered = Counter(
        (int(m["chat_id"]), m["text"]) for m in env.telegram.sent
    )  # each alert reached its chat exactly once
    assert len(delivered) == pending and set(delivered.values()) == {1}


# --- diagnostics --------------------------------------------------------------------------


def test_admin_health_reports_leases_unclean_stops_sources_and_storage(
    pg_session_factory: sessionmaker[Session],
) -> None:
    from screed_api.models import Source

    clock = MutableClock(T0)
    worker = make_worker(pg_session_factory, clock, worker_id="w-diag")
    worker.start()
    with pg_session_factory() as session, session.begin():
        session.execute(
            update(Source).where(Source.source_key == "fixture_board_b").values(is_enabled=False)
        )
        session.add(
            WorkerHeartbeat(
                worker_id="w-vanished",
                started_at=T0 - timedelta(hours=2),
                last_seen_at=T0 - timedelta(hours=1),
            )
        )
        session.add(  # long gone: outside the 7-day window
            WorkerHeartbeat(
                worker_id="w-ancient",
                started_at=T0 - timedelta(days=30),
                last_seen_at=T0 - timedelta(days=30),
            )
        )
    from screed_api.worker.scheduler import claim_next

    with pg_session_factory() as session, session.begin():
        claim_next(session, worker_id="w-diag", now=T0, lease=timedelta(hours=2))

    env = Env(pg_session_factory)
    env.clock.value = T0 + timedelta(minutes=40)
    health = env.client.get(
        "/v1/admin/health", headers={"Authorization": f"Bearer {ADMIN_TOKEN}"}
    ).json()
    assert health["worker"]["oldest_task_lease_seconds"] == 40 * 60
    assert health["worker"]["expired_task_leases"] == 0  # held, not yet expired
    assert health["worker"]["unclean_stops_7d"] == 2  # w-diag and w-vanished; not w-ancient
    # Unapproved live sources stay registered but disabled (APPROVED_SOURCES is empty).
    assert health["ingestion"]["disabled_sources"] == [
        "authenticjobs",
        "cryptojobslist",
        "devitjobs-ch",
        "devitjobs-de",
        "devitjobs-uk",
        "devitjobs-us",
        "djangojobs",
        "elixirjobs",
        "euraxess",
        "fixture_board_b",
        "getonboard",
        "golangprojects",
        "himalayas",
        "hotnigerianjobs",
        "jobicy",
        "jobsly",
        "jobweb-gh",
        "jobweb-ke",
        "jobzilla",
        "mycareersfuture",
        "myjobmag-gh",
        "myjobmag-ke",
        "myjobmag-ng",
        "myjobmag-za",
        "myjobnigeria",
        "naturecareers",
        "nelex",
        "nhsjobs",
        "nycjobs",
        "platsbanken",
        "pythonorg",
        "realworkfromanywhere",
        "remotefirstjobs",
        "remoteok",
        "sciencecareers",
        "teachingvacancies",
        "ugandanjobline",
        "usajobs",
        "vacancymail",
        "vuejobs",
        "web3career",
        "weworkremotely",
        "wordpressjobs",
        "workingnomads",
    ]
    storage = health["storage"]
    assert storage["database_bytes"] > 0 and storage["source_runs"] == 0
    assert 0 < len(storage["largest_tables"]) <= 8
    assert {"table", "bytes", "rows_estimate"} == set(storage["largest_tables"][0])
    body = json.dumps(health)
    assert "screed-ci-password" not in body and "postgresql" not in body


# --- retention ----------------------------------------------------------------------------


def test_prune_removes_old_heartbeats_but_never_a_live_worker(
    pg_session_factory: sessionmaker[Session],
) -> None:
    clock = MutableClock(T0 + timedelta(days=40))
    with pg_session_factory() as session, session.begin():
        session.add_all(
            [
                WorkerHeartbeat(  # stopped cleanly 35 days ago
                    worker_id="w-old-stopped",
                    started_at=T0,
                    last_seen_at=T0 + timedelta(days=5),
                    stopped_at=T0 + timedelta(days=5),
                ),
                WorkerHeartbeat(  # killed 39 days ago, never recorded a stop
                    worker_id="w-old-killed", started_at=T0, last_seen_at=T0 + timedelta(days=1)
                ),
                WorkerHeartbeat(  # stopped recently: kept
                    worker_id="w-recent",
                    started_at=T0 + timedelta(days=38),
                    last_seen_at=T0 + timedelta(days=39),
                    stopped_at=T0 + timedelta(days=39),
                ),
            ]
        )
    worker = make_worker(pg_session_factory, clock, worker_id="w-live")
    worker.start()
    outcome = {r["task_key"]: r for r in worker.run_due().ran}
    assert outcome[PRUNE]["status"] == "succeeded"
    with pg_session_factory() as session:
        details = session.scalar(
            select(TaskRun.details).where(TaskRun.task_key == PRUNE, TaskRun.status == "succeeded")
        )
        assert details["worker_heartbeats_deleted"] == 2
        remaining = set(session.scalars(select(WorkerHeartbeat.worker_id)))
        assert remaining == {"w-recent", "w-live"}

"""The background worker process loop.

The worker never polls the database at a fixed high frequency. After running
whatever is due it reads the earliest ``next_run_at`` once, releases its pooled
connections and sleeps until then (bounded by ``WORKER_MAX_SLEEP_SECONDS``), so
Neon can scale to zero between scheduled runs.

Batch 8 resilience:
* ``check_schema`` reports the database's migration state. The CLI refuses to
  run against a database that is behind this code (``pending``) or was never
  migrated.
* ``run_forever`` survives a temporarily unavailable database. A connection
  error at startup, while claiming or while recording a result is logged with
  its class name only; pooled connections are dropped, and the loop retries
  with capped exponential backoff and jitter. Work is never lost: a task whose
  completion could not be recorded keeps its lease, and that lease expires and
  the task runs again (at-least-once, as before).
"""

from __future__ import annotations

import logging
import os
import random
import socket
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, DisconnectionError
from sqlalchemy.orm import Session, sessionmaker

from screed_api import __version__
from screed_api.config import Settings
from screed_api.db.migration_state import database_migration_state
from screed_api.ingestion.pipeline import IngestionPipeline
from screed_api.ingestion.registry import ConnectorRegistry, sync_registered_sources
from screed_api.models import Source
from screed_api.telegram.client import TelegramClient
from screed_api.worker.scheduler import (
    ClaimedTask,
    bring_forward_switched_on,
    claim_next,
    complete,
    next_due_at,
    record_heartbeat,
    sync_schedules,
)
from screed_api.worker.tasks import (
    HANDLERS,
    IMPORT_FIRST,
    TaskContext,
    TaskFailed,
    TaskSkipped,
    plan_schedules,
)
from screed_api.worker.trigger import TriggerContext

logger = logging.getLogger("screed.worker")

#: Connection-level failures the loop waits out instead of exiting.
DATABASE_OUTAGE = (DBAPIError, DisconnectionError)
OUTAGE_BACKOFF_BASE_SECONDS = 5.0
OUTAGE_BACKOFF_CAP_SECONDS = 300.0


#: Ingestion counts a batch reports per source (counts only: run logs are public).
INGESTION_COUNTS = (
    "fetched",
    "accepted",
    "rejected",
    "inserted",
    "merged",
    "updated",
    "unchanged",
    "missing_marked",
)


class SchemaNotReady(RuntimeError):
    """The database is behind this code (``pending``) or was never migrated."""


#: States in which the worker must not run: its queries would hit missing tables or columns.
REFUSED_SCHEMA_STATES = frozenset({"pending", "not_migrated"})


@dataclass
class TickResult:
    ran: list[dict[str, Any]] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.ran)


def default_worker_id() -> str:
    return f"{socket.gethostname()[:60]}:{os.getpid()}:{uuid4().hex[:6]}"


class Worker:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        settings: Settings,
        registry: ConnectorRegistry,
        *,
        worker_id: str | None = None,
        now: Callable[[], datetime] | None = None,
        pipeline_factory: Callable[[], IngestionPipeline] | None = None,
        release_connections: Callable[[], None] | None = None,
        rng: random.Random | None = None,
        telegram_factory: Callable[[], TelegramClient | None] | None = None,
        require_current_schema: bool = False,
        trigger: TriggerContext | None = None,
    ) -> None:
        self.trigger = trigger
        self.require_current_schema = require_current_schema
        self.session_factory = session_factory
        self.settings = settings
        self.registry = registry
        self.worker_id = worker_id or (trigger.worker_id() if trigger else default_worker_id())
        self.now = now or (lambda: datetime.now(UTC))
        self.release_connections = release_connections or (lambda: None)
        self.rng = rng or random.Random()
        self.stop_event = threading.Event()
        self.context = TaskContext(
            session_factory=session_factory,
            settings=settings,
            registry=registry,
            now=self.now,
            pipeline_factory=pipeline_factory
            or (lambda: IngestionPipeline(session_factory, settings, now=self.now)),
            worker_id=self.worker_id,
            telegram_factory=telegram_factory,
        )

    # -- lifecycle ---------------------------------------------------------
    def check_schema(self) -> dict[str, str | None]:
        """The database's migration state relative to this code."""
        with self.session_factory() as session:
            state, current, expected = database_migration_state(session)
        return {"state": state, "current": current, "expected": expected}

    def start(self) -> dict[str, int]:
        if self.require_current_schema:
            schema = self.check_schema()
            if schema["state"] in REFUSED_SCHEMA_STATES:
                raise SchemaNotReady(
                    f"database migration state is {schema['state']} "
                    f"(database {schema['current']}, code {schema['expected']}); "
                    "apply migrations before starting the worker"
                )
            if schema["state"] != "ok":
                logger.warning("worker starting with migration state", extra=schema)
        now = self.now()
        with self.session_factory() as session, session.begin():
            record_heartbeat(
                session,
                worker_id=self.worker_id,
                now=now,
                hostname=socket.gethostname()[:255],
                version=__version__,
                starting=True,
            )
            registered = sync_registered_sources(session, self.registry)
            enabled = session.scalars(select(Source.source_key).where(Source.is_enabled))
            specs = plan_schedules(self.registry, self.settings, enabled=frozenset(enabled))
            result = sync_schedules(session, specs, now)
            switched_on = bring_forward_switched_on(session, now)
            result["registered_sources"] = registered
        logger.info("worker started", extra={"worker_id": self.worker_id, **result})
        if switched_on:
            logger.info("sources switched on are due now", extra={"task_keys": switched_on})
        return result

    def stop(self) -> None:
        self.stop_event.set()

    def shutdown(self) -> None:
        with self.session_factory() as session, session.begin():
            record_heartbeat(session, worker_id=self.worker_id, now=self.now(), stopping=True)
        logger.info("worker stopped", extra={"worker_id": self.worker_id})

    # -- execution ----------------------------------------------------------
    def run_due(
        self, max_tasks: int = 100, *, only: str | None = None, first: Sequence[str] = ()
    ) -> TickResult:
        """Run every task due now (up to ``max_tasks``), one at a time. With
        ``only``, run that task once, due or not (nothing if it is disabled or
        already running elsewhere). Tasks in ``first`` go before the others
        that are due, in that order."""
        max_tasks = 1 if only else max_tasks
        tick = TickResult()
        lease = timedelta(seconds=self.settings.worker_lease_seconds)
        while not self.stop_event.is_set() and tick.count < max_tasks:
            with self.session_factory() as session, session.begin():
                task = claim_next(
                    session,
                    worker_id=self.worker_id,
                    now=self.now(),
                    lease=lease,
                    only=only,
                    first=first,
                    in_order=True,
                )
                if task is not None:
                    record_heartbeat(
                        session,
                        worker_id=self.worker_id,
                        now=self.now(),
                        current_task=task.task_key,
                    )
            if task is None:
                break
            tick.ran.append(self._execute(task))
        return tick

    def run_imports(
        self, ran: list[dict[str, Any]], *, may_start: Callable[[], bool] = lambda: True
    ) -> None:
        """Run every due import, several sources side by side, and append the outcomes.

        Every import has its own lease, connector, limits and transactions, so one that
        fails or hangs does not stop the others. Sources of one provider run one after
        another: their limits are per provider. An outage of the database ends the
        threads and is raised here once all of them have stopped."""
        providers = {
            f"ingest:{key}": self.registry.descriptor(key).provider_family
            for key in self.registry.keys()
        }
        running: dict[str, str] = {}  # task -> provider being read now
        outages: list[Exception] = []
        changed = threading.Condition()
        lease = timedelta(seconds=self.settings.worker_lease_seconds)

        def work() -> None:
            while True:
                with changed:
                    if outages or self.stop_event.is_set() or not may_start():
                        return
                    skip = [t for t, provider in providers.items() if provider in running.values()]
                    with self.session_factory() as session, session.begin():
                        task = claim_next(
                            session,
                            worker_id=self.worker_id,
                            now=self.now(),
                            lease=lease,
                            task_type="ingest",
                            first=IMPORT_FIRST,
                            skip=skip,
                        )
                    if task is None:
                        if set(skip) <= running.keys():
                            return
                        # What is left may belong to a provider being read: look again
                        # when an import ends.
                        changed.wait()
                        continue
                    running[task.task_key] = providers.get(task.task_key, task.task_key)
                try:
                    outcome = self._execute(task)
                    with changed:
                        ran.append(outcome)
                finally:
                    with changed:
                        del running[task.task_key]
                        changed.notify_all()

        def guarded() -> None:
            try:
                work()
            except Exception as error:  # noqa: BLE001 - raised below, in the caller's thread
                with changed:
                    outages.append(error)
                    changed.notify_all()

        threads = [
            threading.Thread(target=guarded, name=f"import-{n}")
            for n in range(self.settings.worker_import_concurrency)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        if outages:
            raise outages[0]

    def _execute(self, task: ClaimedTask) -> dict[str, Any]:
        started = self.now()
        clock_start = time.monotonic()
        handler = HANDLERS.get(task.task_type)
        details: dict[str, Any] = {}
        error: str | None = None
        retry_at: datetime | None = None
        try:
            if handler is None:
                raise TaskFailed(f"unknown task type {task.task_type!r}")
            details = handler(self.context, task.params) or {}
            status = "succeeded"
        except TaskSkipped as skipped:
            status, error, retry_at = "skipped", str(skipped), skipped.retry_at
        except TaskFailed as failed:
            status, error, details = "failed", str(failed), failed.details
        except Exception as unexpected:  # noqa: BLE001 - a task must not kill the worker
            status, error = "failed", f"{type(unexpected).__name__}: {unexpected}"
            logger.exception("task %s raised", task.task_key)
        details = _json_safe(details)
        if self.trigger is not None:
            details["trigger"] = self.trigger.as_dict()
        finished = self.now()
        with self.session_factory() as session, session.begin():
            next_run = complete(
                session,
                task,
                worker_id=self.worker_id,
                status=status,
                now=finished,
                started_at=started,
                details=details,
                error=error,
                retry_base_seconds=self.settings.worker_retry_base_seconds,
                retry_cap_seconds=self.settings.worker_retry_max_seconds,
                rng=self.rng,
                retry_at=retry_at,
            )
            record_heartbeat(
                session,
                worker_id=self.worker_id,
                now=finished,
                current_task=None,
                succeeded=int(status == "succeeded"),
                failed=int(status == "failed"),
            )
        outcome = {
            "task_key": task.task_key,
            "status": status,
            "attempt": task.attempt,
            "error": error,
            "next_run_at": next_run.isoformat(),
            "duration_s": round(time.monotonic() - clock_start, 3),
        }
        if task.task_type == "ingest":
            outcome["ingestion"] = {k: details[k] for k in INGESTION_COUNTS if k in details}
        log = logger.info if status != "failed" else logger.warning
        log("task finished", extra={"worker_id": self.worker_id, **outcome})
        return outcome

    def seconds_until_next(self) -> float:
        with self.session_factory() as session:
            due = next_due_at(session)
        if due is None:
            return float(self.settings.worker_max_sleep_seconds)
        delay = (due - self.now()).total_seconds()
        return max(1.0, min(float(self.settings.worker_max_sleep_seconds), delay))

    def outage_delay(self, failures: int) -> float:
        base = min(OUTAGE_BACKOFF_CAP_SECONDS, OUTAGE_BACKOFF_BASE_SECONDS * 2 ** (failures - 1))
        return base * (0.5 + self.rng.random() / 2)

    def _wait_out_outage(self, failures: int, error: Exception) -> None:
        delay = self.outage_delay(failures)
        logger.warning(
            "database unavailable; worker will retry",
            extra={
                "worker_id": self.worker_id,
                "error": type(error).__name__,
                "consecutive_outages": failures,
                "retry_in_seconds": round(delay, 1),
            },
        )
        self.release_connections()
        self.stop_event.wait(delay)

    def run_forever(self) -> None:
        started = False
        outages = 0
        try:
            while not self.stop_event.is_set():
                try:
                    if not started:
                        self.start()
                        started = True
                    self.run_due()
                    if self.stop_event.is_set():
                        break
                    delay = self.seconds_until_next()
                except DATABASE_OUTAGE as error:
                    outages += 1
                    self._wait_out_outage(outages, error)
                    continue
                if outages:
                    logger.info("database available again", extra={"worker_id": self.worker_id})
                    outages = 0
                # Close pooled connections before a long idle period.
                self.release_connections()
                logger.info("worker sleeping", extra={"seconds": round(delay, 1)})
                self.stop_event.wait(delay)
        finally:
            if started:
                try:
                    self.shutdown()
                except DATABASE_OUTAGE as error:
                    logger.warning(
                        "could not record worker stop", extra={"error": type(error).__name__}
                    )
            self.release_connections()


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_json_safe(v) for v in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, int | float | str | bool) or value is None:
        return value
    return str(value)

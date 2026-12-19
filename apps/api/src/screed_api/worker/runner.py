"""The background worker process loop.

The worker never polls the database at a fixed high frequency. After running
whatever is due it reads the earliest ``next_run_at`` once, releases its pooled
connections and sleeps until then (bounded by ``WORKER_MAX_SLEEP_SECONDS``), so
Neon can scale to zero between scheduled runs.
"""

from __future__ import annotations

import logging
import os
import random
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session, sessionmaker

from screed_api import __version__
from screed_api.config import Settings
from screed_api.ingestion.pipeline import IngestionPipeline
from screed_api.ingestion.registry import ConnectorRegistry, sync_registered_sources
from screed_api.telegram.client import TelegramClient
from screed_api.worker.scheduler import (
    ClaimedTask,
    claim_next,
    complete,
    next_due_at,
    record_heartbeat,
    sync_schedules,
)
from screed_api.worker.tasks import HANDLERS, TaskContext, TaskFailed, TaskSkipped, plan_schedules

logger = logging.getLogger("screed.worker")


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
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.registry = registry
        self.worker_id = worker_id or default_worker_id()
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
    def start(self) -> dict[str, int]:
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
            result = sync_schedules(session, plan_schedules(self.registry, self.settings), now)
            result["registered_sources"] = sync_registered_sources(session, self.registry)
        logger.info("worker started", extra={"worker_id": self.worker_id, **result})
        return result

    def stop(self) -> None:
        self.stop_event.set()

    def shutdown(self) -> None:
        with self.session_factory() as session, session.begin():
            record_heartbeat(session, worker_id=self.worker_id, now=self.now(), stopping=True)
        logger.info("worker stopped", extra={"worker_id": self.worker_id})

    # -- execution ----------------------------------------------------------
    def run_due(self, max_tasks: int = 100) -> TickResult:
        """Run every task due now (up to ``max_tasks``), one at a time."""
        tick = TickResult()
        lease = timedelta(seconds=self.settings.worker_lease_seconds)
        while not self.stop_event.is_set() and tick.count < max_tasks:
            with self.session_factory() as session, session.begin():
                task = claim_next(session, worker_id=self.worker_id, now=self.now(), lease=lease)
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

    def _execute(self, task: ClaimedTask) -> dict[str, Any]:
        started = self.now()
        clock_start = time.monotonic()
        handler = HANDLERS.get(task.task_type)
        details: dict[str, Any] = {}
        error: str | None = None
        try:
            if handler is None:
                raise TaskFailed(f"unknown task type {task.task_type!r}")
            details = handler(self.context, task.params) or {}
            status = "succeeded"
        except TaskSkipped as skipped:
            status, error = "skipped", str(skipped)
        except TaskFailed as failed:
            status, error, details = "failed", str(failed), failed.details
        except Exception as unexpected:  # noqa: BLE001 - a task must not kill the worker
            status, error = "failed", f"{type(unexpected).__name__}: {unexpected}"
            logger.exception("task %s raised", task.task_key)
        details = _json_safe(details)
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

    def run_forever(self) -> None:
        self.start()
        try:
            while not self.stop_event.is_set():
                self.run_due()
                if self.stop_event.is_set():
                    break
                delay = self.seconds_until_next()
                # Close pooled connections before a long idle period.
                self.release_connections()
                logger.info("worker sleeping", extra={"seconds": round(delay, 1)})
                self.stop_event.wait(delay)
        finally:
            self.shutdown()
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

"""Durable task scheduling for the background worker.

Schedules live in ``scheduled_tasks``. A worker claims a due task by taking a
time-limited lease (``FOR UPDATE SKIP LOCKED`` so concurrent workers never
claim the same task). If a worker dies, its lease expires and the task becomes
claimable again; the orphaned ``task_runs`` row is closed as ``failed``.

Retry policy: a failed task is retried after ``base * 2**(failures-1)`` seconds
(capped, never later than its normal interval) with up to 10% jitter, and never
sooner than the task's ``min_retry_seconds`` parameter.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, exists, func, insert, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, aliased

from screed_api.models import ScheduledTask, Source, TaskRun, WorkerHeartbeat

MAX_ERROR_LENGTH = 1000
#: Task parameter: a failed run is not retried sooner than this many seconds.
MIN_RETRY_SECONDS = "min_retry_seconds"


@dataclass(frozen=True)
class TaskSpec:
    task_key: str
    task_type: str
    interval_seconds: int
    params: dict[str, Any]


@dataclass(frozen=True)
class ClaimedTask:
    id: UUID
    task_key: str
    task_type: str
    params: dict[str, Any]
    interval_seconds: int
    consecutive_failures: int
    run_id: UUID

    @property
    def attempt(self) -> int:
        return self.consecutive_failures + 1


def _truncate(value: str | None) -> str | None:
    if value is None:
        return None
    return value if len(value) <= MAX_ERROR_LENGTH else value[: MAX_ERROR_LENGTH - 3] + "..."


def sync_schedules(session: Session, specs: list[TaskSpec], now: datetime) -> dict[str, int]:
    """Upsert desired schedules; disable (never delete) schedules no longer desired.

    Existing ``next_run_at``, leases and history are preserved; a schedule that
    was disabled by sync and is desired again is re-enabled.
    """
    desired = {spec.task_key for spec in specs}
    for spec in specs:
        statement = pg_insert(ScheduledTask).values(
            task_key=spec.task_key,
            task_type=spec.task_type,
            interval_seconds=spec.interval_seconds,
            params=spec.params,
            enabled=True,
            next_run_at=now,
        )
        session.execute(
            statement.on_conflict_do_update(
                index_elements=[ScheduledTask.task_key],
                set_={
                    "task_type": statement.excluded.task_type,
                    "interval_seconds": statement.excluded.interval_seconds,
                    "params": statement.excluded.params,
                    "enabled": True,
                    "updated_at": now,
                },
            )
        )
    disabled = (
        session.execute(
            update(ScheduledTask)
            .where(ScheduledTask.task_key.not_in(desired), ScheduledTask.enabled.is_(True))
            .values(enabled=False, updated_at=now)
            .execution_options(synchronize_session=False)
        ).rowcount
        or 0
    )
    return {"desired": len(desired), "disabled": disabled}


def bring_forward_switched_on(session: Session, now: datetime) -> list[str]:
    """Make the import of a source due now if it was switched on since the task last ran.

    While a source is off, its task is skipped and moves on by a whole interval, so the
    first import could be a day away. The provider's own limits still apply when the
    import starts (``runs.start_run``)."""
    return sorted(
        session.scalars(
            update(ScheduledTask)
            .where(
                ScheduledTask.task_type == "ingest",
                ScheduledTask.enabled.is_(True),
                ScheduledTask.next_run_at > now,
                ScheduledTask.lease_owner.is_(None),
                exists().where(
                    ScheduledTask.task_key == "ingest:" + Source.source_key,
                    Source.is_enabled.is_(True),
                    Source.enabled_changed_at > ScheduledTask.last_started_at,
                ),
            )
            .values(next_run_at=now, updated_at=now)
            .returning(ScheduledTask.task_key)
            .execution_options(synchronize_session=False)
        )
    )


def claim_next(
    session: Session,
    *,
    worker_id: str,
    now: datetime,
    lease: timedelta,
    only: str | None = None,
    task_type: str | None = None,
    first: Sequence[str] = (),
    in_order: bool = False,
    skip: Sequence[str] = (),
) -> ClaimedTask | None:
    """Atomically lease the most overdue task, or return ``None``. With ``only``,
    lease that task whether it is due or not. ``task_type`` limits the choice,
    ``first`` names tasks that go before the others (with ``in_order``, one
    after another as listed, not by how overdue they are) and ``skip`` tasks to leave."""
    row = session.execute(
        text(
            """
            UPDATE scheduled_tasks AS t
               SET lease_owner = :worker_id,
                   lease_expires_at = :lease_until,
                   last_started_at = :now,
                   updated_at = :now
             WHERE t.id = (
                   SELECT id FROM scheduled_tasks
                    WHERE enabled
                      AND CASE WHEN CAST(:only AS text) IS NULL THEN next_run_at <= :now
                               ELSE task_key = :only END
                      AND (lease_expires_at IS NULL OR lease_expires_at < :now)
                      AND (CAST(:task_type AS text) IS NULL OR task_type = :task_type)
                      AND task_key <> ALL(CAST(:skip AS text[]))
                    ORDER BY task_key = ANY(CAST(:first AS text[])) DESC,
                             CASE WHEN :in_order
                                  THEN array_position(CAST(:first AS text[]), task_key::text) END,
                             next_run_at, task_key
                    LIMIT 1
                    FOR UPDATE SKIP LOCKED)
         RETURNING t.id, t.task_key, t.task_type, t.params, t.interval_seconds,
                   t.consecutive_failures, t.lease_owner
            """
        ),
        {
            "worker_id": worker_id,
            "now": now,
            "lease_until": now + lease,
            "only": only,
            "task_type": task_type,
            "in_order": in_order,
            "first": list(first),
            "skip": list(skip),
        },
    ).one_or_none()
    if row is None:
        return None
    task_id, task_key, task_type, params, interval, failures, _ = row
    # A previous holder whose lease expired left its run open: close it.
    session.execute(
        update(TaskRun)
        .where(TaskRun.task_key == task_key, TaskRun.status == "running")
        .values(status="failed", finished_at=now, error="lease expired before completion")
        .execution_options(synchronize_session=False)
    )
    run_id = session.execute(
        insert(TaskRun)
        .values(
            task_key=task_key,
            task_type=task_type,
            worker_id=worker_id,
            attempt=failures + 1,
            status="running",
            started_at=now,
        )
        .returning(TaskRun.id)
    ).scalar_one()
    return ClaimedTask(task_id, task_key, task_type, dict(params or {}), interval, failures, run_id)


def is_outdated(session: Session, task_key: str, inputs: tuple[str, ...]) -> bool:
    """Whether work ``task_key`` depends on succeeded after it last started, in
    this or any other worker. A failed task is left to its retry backoff."""
    source = aliased(ScheduledTask)
    return bool(
        session.scalar(
            select(
                exists().where(
                    ScheduledTask.task_key == task_key,
                    ScheduledTask.enabled.is_(True),
                    ScheduledTask.last_status.is_distinct_from("failed"),
                    or_(*(source.task_key.startswith(i, autoescape=True) for i in inputs)),
                    source.last_status == "succeeded",
                    or_(
                        ScheduledTask.last_started_at.is_(None),
                        source.last_finished_at > ScheduledTask.last_started_at,
                    ),
                )
            )
        )
    )


def retry_delay(failures: int, interval: int, base: int, cap: int, rng: random.Random) -> float:
    delay = min(cap, interval, base * (2 ** max(0, failures - 1)))
    return delay + rng.uniform(0, delay * 0.1)


def complete(
    session: Session,
    task: ClaimedTask,
    *,
    worker_id: str,
    status: str,
    now: datetime,
    started_at: datetime,
    details: dict[str, Any] | None = None,
    error: str | None = None,
    retry_base_seconds: int = 60,
    retry_cap_seconds: int = 3600,
    rng: random.Random | None = None,
    retry_at: datetime | None = None,
) -> datetime:
    """Record the outcome, release the lease and schedule the next run.

    ``retry_at`` marks work that is still due but was not allowed to start yet: it
    runs from then on, and a failure streak is neither extended nor cleared."""
    if status not in ("succeeded", "failed", "skipped"):
        raise ValueError(f"invalid task status {status!r}")
    rng = rng or random.Random()
    if status == "failed":
        failures = task.consecutive_failures + 1
        delay = retry_delay(
            failures, task.interval_seconds, retry_base_seconds, retry_cap_seconds, rng
        )
        delay = max(delay, float(task.params.get(MIN_RETRY_SECONDS, 0)))
    else:
        failures = 0
        delay = task.interval_seconds + rng.uniform(0, min(60.0, task.interval_seconds * 0.05))
    next_run = now + timedelta(seconds=delay)
    if retry_at is not None:
        failures, next_run = task.consecutive_failures, max(now, retry_at)
    session.execute(
        update(ScheduledTask)
        .where(ScheduledTask.id == task.id, ScheduledTask.lease_owner == worker_id)
        .values(
            lease_owner=None,
            lease_expires_at=None,
            last_finished_at=now,
            last_status=status,
            last_error=_truncate(error),
            consecutive_failures=failures,
            next_run_at=next_run,
            updated_at=now,
        )
        .execution_options(synchronize_session=False)
    )
    session.execute(
        update(TaskRun)
        .where(TaskRun.id == task.run_id)
        .values(
            status=status,
            finished_at=now,
            duration_ms=max(0, int((now - started_at).total_seconds() * 1000)),
            error=_truncate(error),
            details=details or {},
        )
        .execution_options(synchronize_session=False)
    )
    return next_run


def next_due_at(session: Session) -> datetime | None:
    """Earliest moment any enabled task becomes claimable."""
    return session.scalar(
        select(
            func.min(
                func.greatest(
                    ScheduledTask.next_run_at,
                    func.coalesce(ScheduledTask.lease_expires_at, ScheduledTask.next_run_at),
                )
            )
        ).where(ScheduledTask.enabled.is_(True))
    )


def record_heartbeat(
    session: Session,
    *,
    worker_id: str,
    now: datetime,
    hostname: str | None = None,
    version: str | None = None,
    current_task: str | None = None,
    succeeded: int = 0,
    failed: int = 0,
    starting: bool = False,
    stopping: bool = False,
) -> None:
    statement = pg_insert(WorkerHeartbeat).values(
        worker_id=worker_id,
        hostname=hostname,
        version=version,
        started_at=now,
        last_seen_at=now,
        current_task=current_task,
        tasks_succeeded=succeeded,
        tasks_failed=failed,
        stopped_at=now if stopping else None,
    )
    values: dict[str, Any] = {
        "last_seen_at": now,
        "current_task": current_task,
        "tasks_succeeded": WorkerHeartbeat.tasks_succeeded + succeeded,
        "tasks_failed": WorkerHeartbeat.tasks_failed + failed,
    }
    if starting:
        values.update(started_at=now, stopped_at=None, hostname=hostname, version=version)
    if stopping:
        values["stopped_at"] = now
    session.execute(statement.on_conflict_do_update(index_elements=["worker_id"], set_=values))


def prune_heartbeats(session: Session, *, now: datetime, keep: timedelta) -> int:
    """Delete heartbeat rows of workers that stopped, or went silent, before ``now - keep``.

    Every worker process start adds a row (its id includes the pid), so without
    this the table grows with every deploy and ``once`` run. A live worker
    refreshes ``last_seen_at`` continually and is never touched.
    """
    cutoff = now - keep
    return (
        session.execute(
            delete(WorkerHeartbeat)
            .where(WorkerHeartbeat.last_seen_at < cutoff)
            .execution_options(synchronize_session=False)
        ).rowcount
        or 0
    )


def prune_history(session: Session, *, now: datetime, keep: timedelta) -> int:
    return (
        session.execute(
            delete(TaskRun)
            .where(TaskRun.started_at < now - keep, TaskRun.status != "running")
            .execution_options(synchronize_session=False)
        ).rowcount
        or 0
    )

"""Bounded worker runs for a scheduler without a long-running process.

``screed-worker batch`` is what the GitHub Actions workflow runs on a schedule
(the free alternative to a paid always-on background worker). It reuses the same
``Worker`` as ``run``/``once``: task leases make overlapping runs safe, failed
tasks retry with backoff through the scheduler, and a run interrupted by a
cancel or a crash leaves leases that expire and are claimed again.

On top of that a batch run:

* refuses to start with database-owner or superuser credentials (the worker
  must use the least-privilege runtime role, ``db.roles``);
* stops claiming new tasks once ``--max-seconds`` has passed, and on SIGTERM or
  SIGINT finishes the current task and records a clean stop;
* finishes what it started: due tasks run most overdue first, so matching and
  alerts can run before the import that gives them work. Runs may be hours
  apart, so one follow-up pass brings those steps forward (``FOLLOW_UP``);
* fails when alerts are switched on but there is no bot token to send them with,
  after doing everything else (D-106);
* waits out a database outage with bounded exponential backoff instead of
  failing on the first dropped connection (Neon's compute may be resuming);
* prints a JSON summary and, under GitHub Actions, a Markdown step summary
  holding the trigger, task keys, statuses, counts and durations only, never URLs
  or secrets.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker

from screed_api.models import WorkerHeartbeat
from screed_api.worker.runner import DATABASE_OUTAGE, SchemaNotReady, Worker
from screed_api.worker.scheduler import is_outdated

#: Exit codes (documented in docs/OPERATIONS.md).
OK, TASKS_FAILED, SCHEMA_NOT_READY, UNSAFE_ROLE, DATABASE_UNAVAILABLE = 0, 1, 3, 4, 5
TELEGRAM_NOT_CONFIGURED = 6
#: Runs are meant to start at most two hours apart (D-102). Beyond this one is late.
LATE_AFTER = timedelta(hours=3)

#: Steps that use the output of others, in order. A step that ran before the
#: work it depends on (or was not due) runs once more at the end of the batch.
#: Inputs are task keys or prefixes of them.
FOLLOW_UP = (
    ("maintenance:matching", ("ingest:",)),
    ("notifications:generate", ("ingest:", "maintenance:matching")),
    ("notifications:deliver", ("notifications:generate",)),
)

ROLE_CHECK = text(
    """
    SELECT r.rolsuper,
           r.rolcreaterole,
           r.rolcreatedb,
           pg_get_userbyid(d.datdba) = current_user AS owns_database,
           has_schema_privilege(current_user, 'public', 'CREATE') AS can_create
    FROM pg_roles r, pg_database d
    WHERE r.rolname = current_user AND d.datname = current_database()
    """
)


class UnsafeRole(RuntimeError):
    """The worker is connected with more privilege than it needs."""


def role_problems(session: Session) -> list[str]:
    """Privileges the runtime role must not have. Names only, never the role or URL."""
    row = session.execute(ROLE_CHECK).one()
    problems = []
    if row.rolsuper:
        problems.append("superuser")
    if row.rolcreaterole:
        problems.append("can_create_roles")
    if row.rolcreatedb:
        problems.append("can_create_databases")
    if row.owns_database:
        problems.append("owns_database")
    if row.can_create:
        problems.append("can_create_in_public_schema")
    return problems


def require_restricted_role(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as session:
        problems = role_problems(session)
    if problems:
        raise UnsafeRole(
            "the worker's DATABASE_URL has owner-level privileges ("
            + ", ".join(problems)
            + "); use the restricted runtime role (python -m screed_api.db.roles)"
        )


@dataclass
class BatchResult:
    exit_code: int = OK
    outcome: str = "completed"
    ran: list[dict[str, Any]] = field(default_factory=list)
    outages: int = 0
    stopped_by: str | None = None
    duration_s: float = 0.0
    #: "on", "off" or "not_configured" (on, without a token).
    alerts: str = "off"
    #: Time since the last run that finished; None for the first one.
    gap: timedelta | None = None

    @property
    def late(self) -> bool:
        return self.gap is not None and self.gap > LATE_AFTER

    def summary(self) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for item in self.ran:
            counts[item["status"]] = counts.get(item["status"], 0) + 1
        return {
            "outcome": self.outcome,
            "exit_code": self.exit_code,
            "alerts": self.alerts,
            "tasks": counts,
            "ran": self.ran,
            "database_outages": self.outages,
            "stopped_by": self.stopped_by,
            "duration_s": round(self.duration_s, 1),
            "minutes_since_last_run": self.gap and round(self.gap.total_seconds() / 60),
            "late": self.late,
        }


def time_since_last_run(worker: Worker) -> timedelta | None:
    """How long the queue was left alone before this worker started."""
    with worker.session_factory() as session:
        own = session.get(WorkerHeartbeat, worker.worker_id)
        assert own is not None  # written by worker.start()
        finished = session.scalar(
            select(func.max(WorkerHeartbeat.stopped_at)).where(
                WorkerHeartbeat.worker_id != own.worker_id,
                WorkerHeartbeat.stopped_at <= own.started_at,
            )
        )
        return own.started_at - finished if finished else None


def run_batch(worker: Worker, **options: Any) -> BatchResult:
    """Run due tasks (``_run_due``), then report whether alerts could be sent at all.
    The missing token outranks failed tasks, which the summary lists anyway. It never
    hides what stopped the run itself: a schema that is behind (D-054), owner
    credentials or an unavailable database keep their own exit code."""
    result = _run_due(worker, **options)
    settings = worker.settings
    result.alerts = "on" if settings.alerts_scheduled else "off"
    if settings.alerts_token_missing:
        result.alerts = "not_configured"
        if result.exit_code in (OK, TASKS_FAILED):
            result.exit_code = TELEGRAM_NOT_CONFIGURED
        if result.outcome in ("completed", "tasks_failed"):
            result.outcome = "telegram_not_configured"
    return result


def _run_due(
    worker: Worker,
    *,
    max_seconds: float,
    max_outage_retries: int = 4,
    require_restricted: bool = True,
    monotonic: Callable[[], float] = time.monotonic,
    stop_event: threading.Event | None = None,
) -> BatchResult:
    """Run due tasks until none is due, the deadline passes or a stop is requested."""
    result = BatchResult()
    started = monotonic()
    deadline = started + max_seconds
    stop = stop_event or worker.stop_event
    began = False
    try:
        while True:
            try:
                if require_restricted:
                    require_restricted_role(worker.session_factory)
                if not began:
                    worker.start()
                    began = True
                    result.gap = time_since_last_run(worker)
                while not stop.is_set() and monotonic() < deadline:
                    tick = worker.run_due(max_tasks=1)
                    if not tick.ran:
                        break
                    result.ran.extend(tick.ran)
                for key, inputs in FOLLOW_UP:
                    if stop.is_set() or monotonic() >= deadline:
                        break
                    with worker.session_factory() as session:
                        outdated = is_outdated(session, key, inputs)
                    if outdated:
                        result.ran.extend(worker.run_due(only=key).ran)
                break
            except DATABASE_OUTAGE as error:
                result.outages += 1
                if result.outages > max_outage_retries or monotonic() >= deadline:
                    result.exit_code, result.outcome = DATABASE_UNAVAILABLE, "database_unavailable"
                    return result
                worker._wait_out_outage(result.outages, error)
                if stop.is_set():
                    break
        if stop.is_set():
            result.stopped_by = "signal"
            result.outcome = "stopped"
        elif monotonic() >= deadline:
            result.stopped_by = "deadline"
            result.outcome = "deadline_reached"
        if any(item["status"] == "failed" for item in result.ran):
            result.exit_code = TASKS_FAILED
            if result.outcome == "completed":
                result.outcome = "tasks_failed"
        return result
    except SchemaNotReady:
        result.exit_code, result.outcome = SCHEMA_NOT_READY, "schema_not_ready"
        return result
    except UnsafeRole:
        result.exit_code, result.outcome = UNSAFE_ROLE, "unsafe_database_role"
        return result
    finally:
        result.duration_s = monotonic() - started
        if began:
            try:
                worker.shutdown()
            except DATABASE_OUTAGE:
                pass
        worker.release_connections()


ALERTS_TEXT = {
    "on": "on",
    "off": "switched off (`SCREED_ALERTS_ENABLED` is not `true`)",
    "not_configured": "**not sent**: switched on, but `TELEGRAM_BOT_TOKEN` is missing",
}


def write_step_summary(summary: dict[str, Any], path: str | None = None) -> None:
    """GitHub Actions step summary (Markdown). Trigger, task keys, statuses and counts only."""
    target = path or os.environ.get("GITHUB_STEP_SUMMARY")
    if not target:
        return
    lines = [
        f"## Worker batch: {summary['outcome']}",
        "",
        f"- Exit code: {summary['exit_code']}",
        f"- Duration: {summary['duration_s']} s",
        f"- Alerts: {ALERTS_TEXT[summary['alerts']]}",
        f"- Database outages waited out: {summary['database_outages']}",
        f"- Minutes since the last finished run: {summary.get('minutes_since_last_run', '?')}"
        + (" (**late**)" if summary.get("late") else ""),
        f"- Tasks: {json.dumps(summary['tasks'], sort_keys=True) or '{}'}",
    ]
    if summary.get("trigger"):
        lines += ["", "| Trigger | |", "|---|---|"]
        lines += [f"| {k} | {v or 'not known'} |" for k, v in summary["trigger"].items()]
    ingested = [r for r in summary["ran"] if "ingestion" in r]
    lines += ["", "### Ingestion", ""]
    lines += [
        f"- `{r['task_key']}`: {r['status']}"
        + "".join(f", {name} {count}" for name, count in r["ingestion"].items())
        for r in ingested
    ] or ["- No source was due in this run."]
    if summary["ran"]:
        lines += ["", "| Task | Status | Attempt | Seconds |", "|---|---|---|---|"]
        lines += [
            f"| `{r['task_key']}` | {r['status']} | {r['attempt']} | {r['duration_s']} |"
            for r in summary["ran"]
        ]
    with open(target, "a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")

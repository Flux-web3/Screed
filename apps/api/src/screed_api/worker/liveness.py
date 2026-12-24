"""Is the worker alive? The answer depends on how it runs (D-094).

* **continuous**: one long process. Silence for ten minutes means it is down.
* **scheduled**: short ``screed-worker batch`` runs with hours between them.
  Silence is normal; what matters is that a run *finished* within the allowed gap,
  and that it left nothing behind.

``OPS_WORKER_MODE=auto`` (the default) reads the mode from the worker itself: a
batch marks its heartbeat, so the API needs no matching setting that can be
forgotten or go stale. Set the mode explicitly only when both kinds run.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from screed_api.models import WorkerHeartbeat

SILENT_AFTER = timedelta(minutes=10)
OVERDUE_AFTER = timedelta(minutes=15)
BACKLOG_AFTER = timedelta(minutes=30)

#: Worker ids of scheduled batches. "gha-" is the id PR #37 gives a batch.
BATCH_PREFIX = "batch:"
SCHEDULED_PREFIXES = (BATCH_PREFIX, "gha-")


@dataclass(frozen=True)
class Liveness:
    mode: str  # "continuous" | "scheduled" | "unknown"
    #: Work due before this moment should have been done by now.
    tasks_due_by: datetime
    notifications_due_by: datetime
    age: timedelta | None
    reasons: list[str] = field(default_factory=list)


def _mode(session: Session, configured: str) -> str:
    if configured != "auto":
        return configured
    latest = session.scalar(
        select(WorkerHeartbeat.worker_id).order_by(WorkerHeartbeat.started_at.desc()).limit(1)
    )
    if latest is None:
        return "unknown"
    return "scheduled" if latest.startswith(SCHEDULED_PREFIXES) else "continuous"


def worker_liveness(
    session: Session, now: datetime, *, configured: str, max_gap: timedelta
) -> Liveness:
    mode = _mode(session, configured)
    if mode != "scheduled":
        seen = session.scalar(
            select(WorkerHeartbeat.last_seen_at)
            .where(WorkerHeartbeat.stopped_at.is_(None))
            .order_by(WorkerHeartbeat.last_seen_at.desc())
            .limit(1)
        )
        alive = seen is not None and now - seen <= SILENT_AFTER
        return Liveness(
            mode=mode,
            tasks_due_by=now - OVERDUE_AFTER,
            notifications_due_by=now - BACKLOG_AFTER,
            age=now - seen if seen else None,
            reasons=[] if alive else ["worker_not_running"],
        )

    # Only a run that finished counts: one that was killed proves nothing was done.
    # In auto mode, so does only a batch: another worker may have stopped later.
    finished = select(WorkerHeartbeat).where(WorkerHeartbeat.stopped_at.is_not(None))
    if configured == "auto":
        finished = finished.where(
            or_(*(WorkerHeartbeat.worker_id.startswith(p) for p in SCHEDULED_PREFIXES))
        )
    last = session.scalars(finished.order_by(WorkerHeartbeat.started_at.desc()).limit(1)).first()
    # A batch runs everything due when it starts, so whatever was due before then and
    # still is was missed. Waiting for the next run is not late, up to the allowed gap.
    due_by = now - max_gap - OVERDUE_AFTER
    if last is not None:
        due_by = max(due_by, last.started_at)
    missing = last is None or now - last.last_seen_at > max_gap
    return Liveness(
        mode=mode,
        tasks_due_by=due_by,
        notifications_due_by=due_by,
        age=now - last.last_seen_at if last else None,
        reasons=["worker_runs_missing"] if missing else [],
    )

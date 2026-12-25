"""Retention of closed jobs.

A closed job is removable only when all of these hold:

* it has been closed, and not seen at any source, for the retention period;
* **no user ever touched it**: nobody saved it (even if later unsaved), applied,
  was notified, reported it, or prepared or wrote documents for it;
* no operator decided a duplicate review about it, and no other job points to it.

Everything else is kept for good. Removal takes the job's own listings, match
scores and undecided duplicate suggestions with it, all of which are derived.

Off by default (``JOB_RETENTION_ENABLED``): it then only counts what it would
remove. Rows are locked first and the conditions are checked again in the
DELETE itself, so a user saving a job at that moment always wins.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, delete, exists, func, or_, select
from sqlalchemy.orm import Session, aliased

from screed_api.catalogue import takedown
from screed_api.models import Job
from screed_api.models.job import JobDuplicateCandidate, JobSource
from screed_api.models.personal import JobMatch

#: Tables whose rows are derived from the job and go with it. Every *other*
#: foreign key to ``jobs.id`` protects the job, including ones added later.
DERIVED_TABLES = frozenset(
    {JobSource.__tablename__, JobMatch.__tablename__, JobDuplicateCandidate.__tablename__}
)


def protecting_columns() -> list[Any]:
    """Columns that reference a job on behalf of a user (or another job)."""
    jobs = Job.__table__
    columns = []
    for table in Job.metadata.sorted_tables:
        if table.name in DERIVED_TABLES or table is jobs:
            continue
        columns += [fk.parent for fk in table.foreign_keys if fk.column is jobs.c.id]
    return columns


def removable(now: datetime, keep: timedelta) -> Any:
    cutoff = now - keep
    other = aliased(Job)
    review = JobDuplicateCandidate
    return and_(
        Job.status == "closed",
        Job.closed_at < cutoff,
        Job.last_seen_at < cutoff,
        *[~exists().where(column == Job.id) for column in protecting_columns()],
        ~exists().where(other.duplicate_of_job_id == Job.id),
        # Without its row, a listing that was taken down would come back as a new job.
        ~exists().where(
            JobSource.job_id == Job.id, JobSource.source_fingerprint == takedown.TAKEN_DOWN
        ),
        ~exists().where(
            or_(review.job_a_id == Job.id, review.job_b_id == Job.id),
            review.decided_at.is_not(None),
        ),
    )


@dataclass
class RetentionResult:
    enabled: bool
    eligible: int = 0
    removed: int = 0

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def count_removable(session: Session, *, now: datetime, keep: timedelta) -> int:
    return session.scalar(select(func.count()).select_from(Job).where(removable(now, keep))) or 0


def remove_batch(session: Session, *, now: datetime, keep: timedelta, limit: int = 500) -> int:
    """Remove up to ``limit`` jobs in the caller's transaction."""
    condition = removable(now, keep)
    ids = list(
        session.scalars(
            select(Job.id)
            .where(condition)
            .order_by(Job.closed_at, Job.id)
            .limit(limit)
            .with_for_update(of=Job, skip_locked=True)
        )
    )
    if not ids:
        return 0
    # The lock blocks new references; this second statement sees any that were
    # committed while the first one was choosing rows.
    return (
        session.execute(
            delete(Job)
            .where(Job.id.in_(ids), condition)
            .execution_options(synchronize_session=False)
        ).rowcount
        or 0
    )

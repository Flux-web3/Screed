"""Application links a user opened from SCREED ("Apply"), kept for a short time.

Opening a link is not an application: nothing here reads or writes
``applications``. There is one row per user and job, whatever the device, holding
only the last opening and when it expires. An expired row is never shown, even
before the daily prune removes it.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, select, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from screed_api.models import ApplicationLinkVisit as Visit

#: Opening the same link again this soon (a double click, a second device) writes nothing.
REPEAT_WINDOW = timedelta(minutes=1)


def record(
    session: Session, *, user_id: UUID, job_id: UUID, now: datetime, keep: timedelta
) -> None:
    """Remember that the user opened the job's application link, or that they did again."""
    values = {"opened_at": now, "expires_at": now + keep}
    session.execute(
        pg_insert(Visit)
        .values(user_id=user_id, job_id=job_id, **values)
        .on_conflict_do_update(
            index_elements=[Visit.user_id, Visit.job_id],
            set_=values,
            where=Visit.opened_at <= now - REPEAT_WINDOW,
        )
    )


def prune(session: Session, *, now: datetime, limit: int = 1000) -> int:
    """Delete up to ``limit`` expired rows. A row being renewed right now is skipped."""
    key = tuple_(Visit.user_id, Visit.job_id)
    expired = (
        select(Visit.user_id, Visit.job_id)
        .where(Visit.expires_at <= now)
        .order_by(Visit.expires_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    ids = [tuple(row) for row in session.execute(expired)]
    if not ids:
        return 0
    return (
        session.execute(
            delete(Visit).where(key.in_(ids)).execution_options(synchronize_session=False)
        ).rowcount
        or 0
    )

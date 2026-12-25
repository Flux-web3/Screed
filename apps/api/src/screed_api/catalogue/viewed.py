"""Jobs a user has opened.

An opened job, and copies of it (the rule of ``catalogue.hidden``), leaves the lists the
user looks through for something new: search, matches, open-job counts and the bot's
lists. It is on the "Viewed" page instead, until the user puts it back.

Saved jobs, applications, the job's own page and alerts are never filtered.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, and_, delete, or_, select
from sqlalchemy.orm import Session

from screed_api.catalogue.hidden import not_hidden, pairs_of, put_aside, remember
from screed_api.models import Job, ViewedJob

_VIEWED_JOBS = put_aside("viewed_jobs", "viewed_at")
_VIEW = remember("viewed_jobs", "viewed_at", again="DO UPDATE SET viewed_at = excluded.viewed_at")


def still_to_see(user_id: UUID) -> ColumnElement[bool]:
    """SQL condition on ``Job``: this user has neither hidden nor opened it, nor a copy."""
    viewed = pairs_of(_VIEWED_JOBS, [user_id])
    return and_(not_hidden(user_id), Job.id.not_in(select(viewed.c.job_id)))


def view(session: Session, *, user_id: UUID, job_id: UUID, now: datetime) -> None:
    """Opening a job again moves it to the top of the list."""
    session.execute(_VIEW, {"user_id": user_id, "job_id": job_id, "now": now})


def put_back(session: Session, *, user_id: UUID, job_id: UUID) -> None:
    """Bring a job back to the lists, whichever of its copies was the one opened."""
    viewed = pairs_of(_VIEWED_JOBS, [user_id])
    session.execute(
        delete(ViewedJob)
        .where(
            ViewedJob.user_id == user_id,
            or_(
                ViewedJob.job_id == job_id,
                ViewedJob.id.in_(select(viewed.c.hidden_id).where(viewed.c.job_id == job_id)),
            ),
        )
        .execution_options(synchronize_session=False)
    )


def put_all_back(session: Session, *, user_id: UUID) -> None:
    session.execute(delete(ViewedJob).where(ViewedJob.user_id == user_id))

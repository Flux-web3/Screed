"""Jobs a user has opened.

Only a mark: an opened job stays in every list, with the label "Viewed", and keeps its
match score. The page "Viewed jobs" lists them. The mark has nothing to do with hiding a job
(``catalogue.hidden``) or "Not interested" (``catalogue.not_interested``): each can be set
and removed without the others.

A job counts as opened when it was opened itself, or when the one opened was merged into
it. A copy on another board that is still a job of its own is another advert, not opened.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from screed_api.catalogue.marks import remember
from screed_api.models import Job, ViewedJob

_VIEW = remember("viewed_jobs", "viewed_at", again="DO UPDATE SET viewed_at = excluded.viewed_at")


def viewed_ids(session: Session, user_id: UUID, job_ids: Collection[UUID]) -> set[UUID]:
    """Which of ``job_ids`` this user has opened."""
    if not job_ids:
        return set()
    mine = ViewedJob.user_id == user_id
    itself = select(ViewedJob.job_id).where(mine, ViewedJob.job_id.in_(job_ids))
    merged = (
        select(Job.duplicate_of_job_id)
        .join(ViewedJob, ViewedJob.job_id == Job.id)
        .where(mine, Job.duplicate_of_job_id.in_(job_ids))
    )
    return set(session.scalars(itself.union(merged)))


def view(session: Session, *, user_id: UUID, job_id: UUID, now: datetime) -> None:
    """Opening a job again moves it to the top of the page."""
    session.execute(_VIEW, {"user_id": user_id, "job_id": job_id, "now": now})


def unview(session: Session, *, user_id: UUID, job_id: UUID) -> None:
    """Mark a job as unviewed, with the ones that were merged into it."""
    merged = select(Job.id).where(Job.duplicate_of_job_id == job_id)
    session.execute(
        delete(ViewedJob)
        .where(
            ViewedJob.user_id == user_id,
            or_(ViewedJob.job_id == job_id, ViewedJob.job_id.in_(merged)),
        )
        .execution_options(synchronize_session=False)
    )


def unview_all(session: Session, *, user_id: UUID) -> None:
    session.execute(delete(ViewedJob).where(ViewedJob.user_id == user_id))

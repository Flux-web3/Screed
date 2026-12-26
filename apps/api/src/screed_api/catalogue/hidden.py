"""Jobs a user hid.

A hidden job leaves the user's search results, matches, counts, bot answers and alerts,
and its copies leave with it (``catalogue.marks``). Saved jobs, applications and the job's
own page are never filtered.

It is the only way a user removes a job, and it is undone with "Show again". Having opened
a job (``catalogue.viewed``) has nothing to do with it and changes no list and no alert.

After ``LISTED_FOR`` a hidden job leaves the page "Hidden jobs" for good (D-166). It must
not come back into the user's lists, so the record itself is deleted only when the job is
no longer offered to anyone; the 30-day rule (``catalogue.freshness``) sees to that. Until
then the job's own page, which a saved job or an application may link to, can show it again.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import ColumnElement, delete, select
from sqlalchemy.orm import Session

from screed_api.catalogue.freshness import is_fresh
from screed_api.catalogue.marks import CopyMark
from screed_api.models import HiddenJob, Job

HIDDEN = CopyMark(HiddenJob, "hidden_at")

#: ``(user_id, job_id, mark_id)`` for every job the users ``:user_ids`` hid.
HIDDEN_JOBS = HIDDEN.jobs

#: SQL condition on ``Job``: this user has not hidden it, nor a copy of it.
not_hidden = HIDDEN.absent

#: How long the page "Hidden jobs" lists a job.
LISTED_FOR = timedelta(days=3)


def listed(now: datetime) -> ColumnElement[bool]:
    """SQL condition on ``HiddenJob``: still on the page."""
    return HiddenJob.hidden_at > now - LISTED_FOR


def delete_cleared(session: Session, now: datetime, *, users: int = 500) -> int:
    """Delete the records that left the page and keep nothing out of the lists any more."""
    deleted = 0
    after: UUID | None = None
    while True:
        batch = select(HiddenJob.user_id).where(~listed(now)).distinct()
        if after is not None:
            batch = batch.where(HiddenJob.user_id > after)
        user_ids = list(session.scalars(batch.order_by(HiddenJob.user_id).limit(users)))
        if not user_ids:
            return deleted
        needed = set(
            session.scalars(HIDDEN.marks_on(user_ids, Job.status != "closed", is_fresh(now)))
        )
        old = session.scalars(
            select(HiddenJob.id).where(HiddenJob.user_id.in_(user_ids), ~listed(now))
        )
        gone = set(old) - needed
        session.execute(
            delete(HiddenJob)
            .where(HiddenJob.id.in_(gone))
            .execution_options(synchronize_session=False)
        )
        deleted += len(gone)
        after = user_ids[-1]

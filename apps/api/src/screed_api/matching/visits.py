"""Which matches are new since the user's previous visit.

A visit to the matches of one preference profile ends after ``VISIT_GAP`` without looking
at them. What was calculated by then has been seen, and is not new again. During a visit
the answer stays the same, so opening a job and going back does not lose the new ones.

Reading never changes anything: only ``record`` does, and the page calls it once it is on
the screen (a page the browser loads ahead of time is not a visit).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, exists, or_, select, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, aliased

from screed_api.catalogue.freshness import is_fresh
from screed_api.models import (
    Application,
    Job,
    JobDuplicateCandidate,
    JobMatch,
    MatchVisit,
    PreferenceProfile,
    SavedJob,
)

VISIT_GAP = timedelta(minutes=30)
#: A job is matched minutes after its import. One that was in the catalogue for longer when
#: the user last looked is not new, even if edited preferences make it a match only now.
IMPORT_TO_MATCH = timedelta(hours=1)


@dataclass(frozen=True)
class Since:
    #: When the previous visit ended.
    seen_at: datetime
    new_after: datetime


def since_last_visit(session: Session, preference_id: UUID, now: datetime) -> Since | None:
    """``None`` for someone who has not been here before."""
    visit = session.get(MatchVisit, preference_id)
    if visit is None:
        return None
    if visit.last_seen_at < now - VISIT_GAP:
        return Since(visit.last_seen_at, visit.seen_through)
    if visit.new_after is None or visit.previous_seen_at is None:
        return None
    return Since(visit.previous_seen_at, visit.new_after)


def is_new(profile: PreferenceProfile, since: Since, now: datetime) -> Any:
    """SQL condition on ``Job`` joined to ``JobMatch``, on top of the ones for the list."""
    other, other_match = aliased(Job), aliased(JobMatch)
    pair = JobDuplicateCandidate
    copy_of_a_listed_job = exists().where(
        pair.status == "pending",
        or_(
            and_(pair.job_a_id == Job.id, pair.job_b_id == other.id),
            and_(pair.job_b_id == Job.id, pair.job_a_id == other.id),
        ),
        tuple_(other.first_seen_at, other.id) < tuple_(Job.first_seen_at, Job.id),
        other.status.in_(("open", "possibly_stale")),
        is_fresh(now, other),
        other_match.job_id == other.id,
        other_match.preference_id == profile.id,
    )
    return and_(
        JobMatch.first_matched_at > since.new_after,
        Job.first_seen_at > since.new_after - IMPORT_TO_MATCH,
        ~copy_of_a_listed_job,
        ~exists().where(SavedJob.user_id == profile.user_id, SavedJob.job_id == Job.id),
        ~exists().where(Application.user_id == profile.user_id, Application.job_id == Job.id),
    )


def record(
    session: Session, profile: PreferenceProfile, *, seen_through: datetime | None, now: datetime
) -> None:
    """The user is looking at the matches calculated at ``seen_through`` (``None``: at a page
    further down the list, which only keeps the visit going)."""
    calculated = profile.matches_computed_at
    if calculated is None:
        return  # Nothing has been shown yet, so nothing has been seen.
    if seen_through is not None:
        seen = min(seen_through, calculated)
        session.execute(
            pg_insert(MatchVisit)
            .values(
                preference_id=profile.id,
                user_id=profile.user_id,
                last_seen_at=now,
                seen_through=seen,
            )
            .on_conflict_do_nothing(index_elements=["preference_id"])
        )
    visit = session.scalar(
        select(MatchVisit)
        .where(MatchVisit.preference_id == profile.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if visit is None:
        return
    if visit.last_seen_at < now - VISIT_GAP:
        visit.previous_seen_at, visit.new_after = visit.last_seen_at, visit.seen_through
    visit.last_seen_at = max(visit.last_seen_at, now)
    if seen_through is not None:
        visit.seen_through = max(visit.seen_through, seen)

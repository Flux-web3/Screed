"""Take a publisher's listings down at once: one of them, or all of a source.

A publisher or employer who objects must not have to wait for an import or a release.
Taking down removes the link and the text and closes the job, unless another source
still lists it. Users who saved the job or applied keep its title.

* **One listing** stays down: its row is marked, and no later import touches it.
* **A whole source** is switched off in the same step. Its jobs come back only if an
  operator switches it on again.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, and_, cast, exists, or_, select, update
from sqlalchemy.dialects.postgresql import ARRAY, TEXT
from sqlalchemy.orm import Session, aliased

from screed_api.catalogue.reclassify import READ_IN_FULL
from screed_api.models import Job, JobSource
from screed_api.models.personal import JobReport

#: ``job_sources.source_fingerprint`` of a listing that was taken down. No import can
#: produce it: real ones are hexadecimal hashes.
TAKEN_DOWN = "taken-down"


def not_taken_down() -> ColumnElement[bool]:
    """Listings whose link may be given out. One that merely left its feed keeps its
    fingerprint; one that was taken down lost it, or carries the mark."""
    return or_(
        JobSource.missing_since.is_(None),
        JobSource.source_fingerprint.is_distinct_from(TAKEN_DOWN)
        & JobSource.source_fingerprint.is_not(None),
    )


def _take_down(session: Session, listings: Sequence[UUID], *, keep: bool, now: datetime) -> int:
    """Remove the listings; returns how many jobs were closed."""
    if not listings:
        return 0
    chosen = JobSource.id.in_(listings)
    jobs = set(session.scalars(select(JobSource.job_id).where(chosen)))
    # Text and extracted lines belong to the source whose text the job shows.
    session.execute(
        update(Job)
        .where(
            exists().where(
                chosen,
                JobSource.job_id == Job.id,
                or_(Job.primary_source_id == JobSource.source_id, Job.primary_source_id.is_(None)),
            )
        )
        .values(
            description=None,
            responsibilities=[],
            required_qualifications=[],
            preferred_qualifications=[],
            visa_sponsorship=None,
            relocation_support=None,
            described_roles=[],
            # They quote the advert, and say which text was read.
            field_provenance=Job.field_provenance.op("-")(
                cast(["visa_sponsorship", "relocation_support", READ_IN_FULL], ARRAY(TEXT))
            ),
            content_changed_at=now,
            updated_at=now,
        )
        .execution_options(synchronize_session=False)
    )
    session.execute(
        update(JobSource)
        .where(chosen)
        .values(
            missing_since=now,
            # Without a fingerprint the next import counts as a change and fills the job again.
            source_fingerprint=TAKEN_DOWN if keep else None,
            updated_at=now,
        )
        .execution_options(synchronize_session=False)
    )
    active = aliased(JobSource)
    closed = session.execute(
        update(Job)
        .where(
            Job.id.in_(jobs),
            Job.status != "closed",
            ~exists().where(active.job_id == Job.id, active.missing_since.is_(None)),
        )
        .values(
            status="closed",
            closed_reason="delisted",
            closed_at=now,
            status_changed_at=now,
            content_changed_at=now,
            updated_at=now,
        )
        .execution_options(synchronize_session=False)
    )
    return closed.rowcount or 0


def take_down_source(session: Session, source_id: UUID, *, now: datetime) -> dict[str, int]:
    """Every listing of a source. The caller switches the source off."""
    listings = session.scalars(
        select(JobSource.id).where(
            JobSource.source_id == source_id,
            JobSource.source_fingerprint.is_distinct_from(TAKEN_DOWN),
        )
    ).all()
    return {
        "listings_taken_down": len(listings),
        "jobs_closed": _take_down(session, listings, keep=False, now=now),
    }


def take_down_job(session: Session, job_id: UUID, *, now: datetime) -> bool:
    """One job with all its listings, for good. False when there is nothing to take down."""
    listings = session.scalars(
        select(JobSource.id).where(
            JobSource.job_id == job_id,
            JobSource.source_fingerprint.is_distinct_from(TAKEN_DOWN),
        )
    ).all()
    if not listings:
        return False
    _take_down(session, listings, keep=True, now=now)
    session.execute(
        update(JobReport)
        .where(and_(JobReport.job_id == job_id, JobReport.status == "open"))
        .values(status="resolved", resolved_at=now)
    )
    return True


__all__ = ["TAKEN_DOWN", "not_taken_down", "take_down_job", "take_down_source"]

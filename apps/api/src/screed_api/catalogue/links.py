"""The one listing a job is presented with: its Apply link and source credit.

Several sources can list the same job, each with its own page and its own rules
about credit and links. SCREED shows one of them at a time as a unit: the source
whose text the job shows (``jobs.primary_source_id``) while it still lists the
job, otherwise the earliest source that does. The Apply link and the credit then
always belong to the same source. Every other current listing stays on the job
page with its own link and credit.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from screed_api.models import Job, JobSource, Source


@dataclass(frozen=True)
class ShownListing:
    source_id: UUID
    #: The source's own page for the job; ``None`` once every source has dropped it.
    apply_url: str | None
    #: Name and link the source requires next to its jobs, when it requires any.
    credit: str | None
    credit_url: str | None


def shown_listings(session: Session, job_ids: Collection[UUID]) -> dict[UUID, ShownListing]:
    """The listing to present for each job, keyed by job id (one query)."""
    if not job_ids:
        return {}
    rows = session.execute(
        select(
            JobSource.job_id,
            JobSource.source_id,
            JobSource.original_url,
            JobSource.missing_since,
            Source.display_name,
            Source.policy,
        )
        .ext(distinct_on(JobSource.job_id))
        .join(Job, Job.id == JobSource.job_id)
        .join(Source, Source.id == JobSource.source_id)
        .where(JobSource.job_id.in_(job_ids))
        .order_by(
            JobSource.job_id,
            JobSource.missing_since.is_not(None),
            JobSource.source_id.is_distinct_from(Job.primary_source_id),
            JobSource.first_seen_at,
            JobSource.id,
        )
    ).all()
    shown = {}
    for row in rows:
        policy = row.policy or {}
        required = bool(policy.get("attribution_required"))
        shown[row.job_id] = ShownListing(
            source_id=row.source_id,
            apply_url=row.original_url if row.missing_since is None else None,
            credit=(policy.get("attribution_text") or row.display_name) if required else None,
            credit_url=policy.get("attribution_url") if required else None,
        )
    return shown

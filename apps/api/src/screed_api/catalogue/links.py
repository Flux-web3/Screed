"""Where "Apply" leads: the employer's or source's own page for a job."""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from screed_api.models import Job, JobSource


def apply_links(session: Session, job_ids: Iterable[UUID]) -> dict[UUID, str]:
    """The primary listing's original URL when that listing is still present, else the
    earliest present listing. A job whose listings are all gone is left out."""
    ids = list(dict.fromkeys(job_ids))
    if not ids:
        return {}
    links: dict[UUID, str] = {}
    for job_id, primary, source_id, url in session.execute(
        select(JobSource.job_id, Job.primary_source_id, JobSource.source_id, JobSource.original_url)
        .join(Job, Job.id == JobSource.job_id)
        .where(JobSource.job_id.in_(ids), JobSource.missing_since.is_(None))
        .order_by(JobSource.job_id, JobSource.first_seen_at, JobSource.id)
    ):
        if job_id not in links or source_id == primary:
            links[job_id] = url
    return links

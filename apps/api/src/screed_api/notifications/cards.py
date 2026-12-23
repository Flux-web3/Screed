"""Batched loading of the job facts shown in Telegram messages."""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from screed_api import geo
from screed_api.models import Company, Job, JobSource, Source
from screed_api.notifications.render import JobCard


def load_cards(session: Session, job_ids: Iterable[UUID]) -> dict[UUID, JobCard]:
    """Job cards keyed by id. The apply link is the primary listing's original
    URL when that listing is still present, else the earliest present listing
    (the same rule as ``GET /v1/jobs/{id}``); none when every listing is gone."""
    ids = list(dict.fromkeys(job_ids))
    if not ids:
        return {}
    rows = session.execute(
        select(Job, Company.name)
        .outerjoin(Company, Company.id == Job.company_id)
        .where(Job.id.in_(ids))
    ).all()
    listings = session.execute(
        select(JobSource.job_id, JobSource.source_id, JobSource.original_url)
        .where(JobSource.job_id.in_(ids), JobSource.missing_since.is_(None))
        .order_by(JobSource.job_id, JobSource.first_seen_at, JobSource.id)
    ).all()
    primary = {job.id: job.primary_source_id for job, _ in rows}
    source_ids = {sid for sid in primary.values() if sid is not None}
    credit_by_source: dict[UUID, tuple[str, str | None]] = {}
    if source_ids:
        for sid, name, policy in session.execute(
            select(Source.id, Source.display_name, Source.policy).where(Source.id.in_(source_ids))
        ).all():
            policy = policy or {}
            if policy.get("attribution_required"):
                credit_by_source[sid] = (
                    policy.get("attribution_text") or name,
                    policy.get("attribution_url"),
                )
    apply: dict[UUID, str] = {}
    for job_id, source_id, url in listings:
        if job_id not in apply or source_id == primary.get(job_id):
            apply[job_id] = url
    return {
        job.id: JobCard(
            id=job.id,
            title=job.title,
            company=company,
            location_text=job.location_text,
            city=job.city,
            country_code=job.country_code,
            work_mode=job.work_mode,
            eligibility=geo.summary(
                job.work_mode, job.remote_scope, job.eligible_countries, job.eligible_regions
            ),
            employment_type=job.employment_type,
            salary_min=job.salary_min,
            salary_max=job.salary_max,
            salary_currency=job.salary_currency,
            salary_period=job.salary_period,
            published_at=job.published_at,
            apply_url=apply.get(job.id),
            status=job.status,
            source_credit=credit_by_source.get(job.primary_source_id, (None, None))[0],
            source_credit_url=credit_by_source.get(job.primary_source_id, (None, None))[1],
        )
        for job, company in rows
    }

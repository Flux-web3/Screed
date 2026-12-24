"""Batched loading of the job facts shown in Telegram messages."""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from screed_api import geo
from screed_api.catalogue.links import apply_links
from screed_api.models import Company, Job, Source
from screed_api.notifications.render import JobCard


def load_cards(session: Session, job_ids: Iterable[UUID]) -> dict[UUID, JobCard]:
    """Job cards keyed by id, with the same apply link as ``GET /v1/jobs/{id}``."""
    ids = list(dict.fromkeys(job_ids))
    if not ids:
        return {}
    rows = session.execute(
        select(Job, Company.name)
        .outerjoin(Company, Company.id == Job.company_id)
        .where(Job.id.in_(ids))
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
    apply = apply_links(session, ids)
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

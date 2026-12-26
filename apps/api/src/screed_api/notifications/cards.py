"""Batched loading of the job facts shown in Telegram messages."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from screed_api import geo
from screed_api.catalogue.freshness import availability, original_date_of
from screed_api.catalogue.links import shown_listings
from screed_api.models import Company, Job
from screed_api.notifications.render import JobCard


def load_cards(session: Session, job_ids: Iterable[UUID], now: datetime) -> dict[UUID, JobCard]:
    """Job cards keyed by id, with the Apply link and credit of ``catalogue.links``."""
    ids = list(dict.fromkeys(job_ids))
    if not ids:
        return {}
    rows = session.execute(
        select(Job, Company.name)
        .outerjoin(Company, Company.id == Job.company_id)
        .where(Job.id.in_(ids))
    ).all()
    shown = shown_listings(session, ids)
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
            published_at=original_date_of(job),
            recruiting_since=job.recruited_at,
            open_confirmed_at=job.open_confirmed_at,
            availability=availability(job, now),
            apply_url=shown[job.id].apply_url if job.id in shown else None,
            status=job.status,
            source_credit=shown[job.id].credit if job.id in shown else None,
            source_credit_url=shown[job.id].credit_url if job.id in shown else None,
        )
        for job, company in rows
    }

"""/v1/jobs — search, browse and job details."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from screed_api import geo
from screed_api.api.deps import DbDep, SettingsDep
from screed_api.api.schemas import (
    CompanyRef,
    JobDetail,
    JobPage,
    JobSummary,
    Listing,
    RemoteEligibility,
    Salary,
    SourceCredit,
)
from screed_api.api.search import InvalidCursor, SearchParams, build_search, next_cursor
from screed_api.intelligence import taxonomy
from screed_api.models import Company, Job, JobSource, Source

router = APIRouter(prefix="/v1/jobs", tags=["jobs"])

WorkMode = Literal["remote", "hybrid", "on_site"]
Seniority = Literal["intern", "junior", "mid", "senior", "lead", "principal", "executive"]
EmploymentType = Literal[
    "full_time", "part_time", "contract", "temporary", "internship", "freelance"
]
JobFunction = Literal[
    "engineering",
    "data",
    "design",
    "product",
    "marketing",
    "sales",
    "customer_success",
    "operations",
    "finance",
    "people",
    "legal",
    "writing",
]
assert set(JobFunction.__args__) == set(taxonomy.JOB_FUNCTIONS)  # type: ignore[attr-defined]

MAX_LIST_VALUES = 20


def _salary(row: Any) -> Salary | None:
    if row.salary_min is None and row.salary_max is None:
        return None
    return Salary(
        min=row.salary_min,
        max=row.salary_max,
        currency=row.salary_currency,
        period=row.salary_period,
        annual_min=row.salary_annual_min,
        annual_max=row.salary_annual_max,
    )


def source_credits(db: Session, job_ids: list[Any]) -> dict[Any, SourceCredit]:
    """Required source credits for these jobs, keyed by job id (one query)."""
    if not job_ids:
        return {}
    rows = db.execute(
        select(Job.id, Source.display_name, Source.policy)
        .join(Source, Source.id == Job.primary_source_id)
        .where(Job.id.in_(job_ids))
    ).all()
    credits = {}
    for job_id, name, policy in rows:
        policy = policy or {}
        if policy.get("attribution_required"):
            credits[job_id] = SourceCredit(
                name=policy.get("attribution_text") or name, url=policy.get("attribution_url")
            )
    return credits


def with_credits(db: Session, summaries: list[JobSummary]) -> list[JobSummary]:
    credits = source_credits(db, [s.id for s in summaries])
    for summary in summaries:
        summary.source_credit = credits.get(summary.id)
    return summaries


def _remote_eligibility(row: Any) -> RemoteEligibility | None:
    countries, regions = list(row.eligible_countries or []), list(row.eligible_regions or [])
    summary = geo.summary(row.work_mode, row.remote_scope, countries, regions)
    if summary is None:
        return None
    return RemoteEligibility(
        scope=row.remote_scope, countries=countries, regions=regions, summary=summary
    )


def summary_fields(row: Any, company_name: str | None) -> dict[str, Any]:
    return {
        "id": row.id,
        "title": row.title,
        "company": CompanyRef(id=row.company_id, name=company_name) if row.company_id else None,
        "location_text": row.location_text,
        "country_code": row.country_code,
        "city": row.city,
        "work_mode": row.work_mode,
        "remote_eligibility": _remote_eligibility(row),
        "employment_type": row.employment_type,
        "seniority": row.seniority,
        "job_function": row.job_function,
        "skills": list(row.skills or []),
        "salary": _salary(row),
        "published_at": row.published_at,
        "listed_at": row.listed_at,
        "closes_at": row.closes_at,
        "status": row.status,
        "quality_score": row.quality_score,
        "is_synthetic": row.is_synthetic,
    }


_UNPROCESSABLE = 422  # constant name differs across Starlette versions
_COUNTRY = re.compile(r"[A-Za-z]{2}")


def _bounded(values: list[str] | None, name: str) -> tuple[str, ...]:
    values = values or []
    if len(values) > MAX_LIST_VALUES:
        raise HTTPException(_UNPROCESSABLE, f"at most {MAX_LIST_VALUES} values for {name}")
    return tuple(dict.fromkeys(values))


@router.get("", response_model=JobPage, summary="Search and browse jobs")
def search_jobs(
    db: DbDep,
    settings: SettingsDep,
    q: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    country: Annotated[
        list[str] | None, Query(description="ISO 3166-1 alpha-2 code; repeatable")
    ] = None,
    location: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    work_mode: Annotated[list[WorkMode] | None, Query()] = None,
    seniority: Annotated[list[Seniority] | None, Query()] = None,
    employment_type: Annotated[list[EmploymentType] | None, Query()] = None,
    job_function: Annotated[list[JobFunction] | None, Query()] = None,
    company_id: UUID | None = None,
    skill: Annotated[list[str] | None, Query(min_length=1, max_length=80)] = None,
    skills_match: Literal["any", "all"] = "any",
    salary_min: Annotated[Decimal | None, Query(ge=0, le=100_000_000)] = None,
    currency: Annotated[str | None, Query(pattern=r"^[A-Za-z]{3}$")] = None,
    posted_within_days: Annotated[int | None, Query(ge=1, le=365)] = None,
    include_stale: bool = False,
    sort: Literal["relevance", "recent", "salary"] | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> JobPage:
    if salary_min is not None and currency is None:
        raise HTTPException(_UNPROCESSABLE, "salary_min requires currency")
    if sort == "salary" and currency is None:
        # Amounts in different currencies are not comparable; SCREED does not
        # convert currencies, so a salary ordering is only offered per currency.
        raise HTTPException(_UNPROCESSABLE, "sort=salary requires currency")
    countries = _bounded(country, "country")
    if any(not _COUNTRY.fullmatch(c) for c in countries):
        raise HTTPException(_UNPROCESSABLE, "country must be an ISO 3166-1 alpha-2 code")
    skills = tuple(
        taxonomy.SKILL_ALIAS_INDEX.get(s.strip().casefold(), s.strip().casefold())
        for s in _bounded(skill, "skill")
    )
    params = SearchParams(
        q=q.strip() if q else None,
        countries=tuple(dict.fromkeys(c.upper() for c in countries)),
        location=location.strip() if location else None,
        work_modes=_bounded(work_mode, "work_mode"),
        seniorities=_bounded(seniority, "seniority"),
        employment_types=_bounded(employment_type, "employment_type"),
        job_functions=_bounded(job_function, "job_function"),
        company_id=company_id,
        skills=skills,
        skills_match=skills_match,
        salary_min=salary_min,
        currency=currency.upper() if currency else None,
        posted_within_days=posted_within_days,
        include_stale=include_stale,
        include_synthetic=settings.fixture_sources_allowed,
        sort=sort,
        limit=limit,
        cursor=cursor,
    )
    try:
        statement, effective_sort, offset = build_search(params, datetime.now(UTC))
    except InvalidCursor as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(error)) from None
    rows = db.execute(statement).all()
    return JobPage(
        items=with_credits(
            db, [JobSummary(**summary_fields(r, r.company_name)) for r in rows[:limit]]
        ),
        next_cursor=next_cursor(rows, params, effective_sort, offset),
        sort=effective_sort,
        limit=limit,
    )


def visible_job(db: DbDep, job_id: UUID, settings: SettingsDep) -> Job:
    """The job, or 404 when it does not exist or is a fixture where those are hidden."""
    job = db.get(Job, job_id)
    if job is None or (job.is_synthetic and not settings.fixture_sources_allowed):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return job


@router.get("/{job_id}", response_model=JobDetail, summary="Job details with source listings")
def get_job(job_id: UUID, db: DbDep, settings: SettingsDep) -> JobDetail:
    job = visible_job(db, job_id, settings)
    company_name = db.scalar(select(Company.name).where(Company.id == job.company_id))
    listing_rows = db.execute(
        select(JobSource, Source.source_key, Source.display_name, Source.policy)
        .join(Source, Source.id == JobSource.source_id)
        .where(JobSource.job_id == job.id)
        # The primary (content-owning) listing first, then in discovery order.
        .order_by(
            (JobSource.source_id != job.primary_source_id), JobSource.first_seen_at, JobSource.id
        )
    ).all()
    listings = []
    apply_url = None
    for listing, key, name, policy in listing_rows:
        policy = policy or {}
        listings.append(
            Listing(
                source_key=key,
                source_name=name,
                original_url=listing.original_url,
                external_job_id=listing.external_job_id,
                source_published_at=listing.source_published_at,
                first_seen_at=listing.first_seen_at,
                last_seen_at=listing.last_seen_at,
                missing_since=listing.missing_since,
                attribution=policy.get("attribution_text")
                if policy.get("attribution_required")
                else None,
                attribution_url=policy.get("attribution_url")
                if policy.get("attribution_required")
                else None,
                structured_data_allowed=policy.get("structured_data_allowed") is True,
            )
        )
        is_primary = listing.source_id == job.primary_source_id
        if listing.missing_since is None and (apply_url is None or is_primary):
            apply_url = listing.original_url
    credit = source_credits(db, [job.id]).get(job.id)
    return JobDetail(
        **summary_fields(job, company_name),
        source_credit=credit,
        description=job.description,
        responsibilities=list(job.responsibilities or []),
        required_qualifications=list(job.required_qualifications or []),
        preferred_qualifications=list(job.preferred_qualifications or []),
        first_seen_at=job.first_seen_at,
        last_verified_at=job.last_verified_at,
        closed_at=job.closed_at,
        closed_reason=job.closed_reason,
        apply_url=apply_url,
        quality_flags=list(job.quality_flags or []),
        field_provenance=job.field_provenance or {},
        classifier_version=job.classifier_version,
        listings=listings,
    )

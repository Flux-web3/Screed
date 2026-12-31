"""/v1/jobs — search, browse and job details."""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from screed_api import geo
from screed_api.api.deps import DbDep, NowDep, SettingsDep, ViewerDep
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
from screed_api.api.search import (
    MAX_TERMS,
    InvalidCursor,
    SearchIn,
    SearchParams,
    distinct,
    next_cursor,
    search_rows,
)
from screed_api.catalogue.duplicates import earlier_posting
from screed_api.catalogue.freshness import availability, original_date_of
from screed_api.catalogue.links import shown_listings
from screed_api.catalogue.not_interested import NOT_INTERESTED
from screed_api.catalogue.takedown import not_taken_down
from screed_api.catalogue.viewed import viewed_ids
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
    "healthcare",
    "education",
    "administration",
    "hospitality",
    "transport",
    "trades",
    "facilities",
]
#: What the advert says the employer offers. Silence is not a no, and is never found.
Support = Literal["visa_sponsorship", "relocation"]
assert set(JobFunction.__args__) == set(taxonomy.JOB_FUNCTIONS)  # type: ignore[attr-defined]

MAX_LIST_VALUES = 20
Role = Annotated[str, StringConstraints(min_length=1, max_length=200)]
PlaceText = Annotated[str, StringConstraints(min_length=1, max_length=100)]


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
    return {
        job_id: SourceCredit(name=shown.credit, url=shown.credit_url)
        for job_id, shown in shown_listings(db, job_ids).items()
        if shown.credit
    }


def with_credits(db: Session, summaries: list[JobSummary]) -> list[JobSummary]:
    credits = source_credits(db, [s.id for s in summaries])
    for summary in summaries:
        summary.source_credit = credits.get(summary.id)
    return summaries


def with_marks(db: Session, summaries: list[JobSummary], user_id: UUID) -> list[JobSummary]:
    """Say which of these jobs this user has opened, and which they are not interested in.
    Only for the user's own answer."""
    ids = [s.id for s in summaries]
    opened, unwanted = viewed_ids(db, user_id, ids), NOT_INTERESTED.among(db, user_id, ids)
    for summary in summaries:
        summary.viewed = summary.id in opened
        summary.not_interested = summary.id in unwanted
    return summaries


def _remote_eligibility(row: Any) -> RemoteEligibility | None:
    countries, regions = list(row.eligible_countries or []), list(row.eligible_regions or [])
    summary = geo.summary(row.work_mode, row.remote_scope, countries, regions)
    if summary is None:
        return None
    return RemoteEligibility(
        scope=row.remote_scope, countries=countries, regions=regions, summary=summary
    )


def summary_fields(row: Any, company_name: str | None, now: datetime) -> dict[str, Any]:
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
        "published_at": original_date_of(row),
        "recruiting_since": row.recruited_at,
        "open_confirmed_at": row.open_confirmed_at,
        "availability": availability(row, now),
        "listed_at": row.listed_at,
        "closes_at": row.closes_at,
        "status": row.status,
        "visa_sponsorship": row.visa_sponsorship,
        "relocation_support": row.relocation_support,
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
    viewer: ViewerDep,
    now: NowDep,
    q: Annotated[
        list[Role] | None,
        Query(description="Words to look for; repeatable. A job matches any of them."),
    ] = None,
    search_in: Annotated[
        SearchIn,
        Query(
            description="`title`: the words must fit the job's title, a tool among its skills "
            "or the employer's name. `advert`: they can be anywhere in the advert."
        ),
    ] = "title",
    country: Annotated[
        list[str] | None, Query(description="ISO 3166-1 alpha-2 code; repeatable")
    ] = None,
    location: Annotated[
        list[PlaceText] | None,
        Query(description="Text in the job's location, as written; repeatable."),
    ] = None,
    place: Annotated[
        list[PlaceText] | None,
        Query(
            description="A country, region, town or other place; repeatable. A country or "
            "region includes remote jobs open there. A job matches any place or location."
        ),
    ] = None,
    work_mode: Annotated[list[WorkMode] | None, Query()] = None,
    seniority: Annotated[list[Seniority] | None, Query()] = None,
    employment_type: Annotated[list[EmploymentType] | None, Query()] = None,
    job_function: Annotated[list[JobFunction] | None, Query()] = None,
    support: Annotated[
        list[Support] | None,
        Query(
            description="Only jobs whose advert says that the employer offers this; repeatable, "
            "and a job must offer all of it."
        ),
    ] = None,
    company_id: UUID | None = None,
    skill: Annotated[list[str] | None, Query(min_length=1, max_length=80)] = None,
    skills_match: Literal["any", "all"] = "any",
    salary_min: Annotated[Decimal | None, Query(ge=0, le=100_000_000)] = None,
    currency: Annotated[str | None, Query(pattern=r"^[A-Za-z]{3}$")] = None,
    posted_within_days: Annotated[
        int | None,
        Query(
            ge=1,
            le=30,
            description="By the publication date, or the start of a confirmed new round. "
            "Jobs without one are left out. Leave it away for every job on offer.",
        ),
    ] = None,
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
    roles = distinct(q or ())
    locations = distinct(location or ())
    places = distinct(p for text in place or () for p in geo.split_places(text))
    if len(roles) > MAX_TERMS:
        raise HTTPException(_UNPROCESSABLE, f"at most {MAX_TERMS} values for q")
    if len(locations) + len(places) > MAX_TERMS:
        raise HTTPException(_UNPROCESSABLE, f"at most {MAX_TERMS} places and locations")
    params = SearchParams(
        roles=tuple(roles),
        search_in=search_in,
        countries=tuple(dict.fromkeys(c.upper() for c in countries)),
        locations=tuple(locations),
        places=tuple(places),
        work_modes=_bounded(work_mode, "work_mode"),
        seniorities=_bounded(seniority, "seniority"),
        employment_types=_bounded(employment_type, "employment_type"),
        job_functions=_bounded(job_function, "job_function"),
        support=_bounded(support, "support"),
        company_id=company_id,
        skills=skills,
        skills_match=skills_match,
        salary_min=salary_min,
        currency=currency.upper() if currency else None,
        posted_within_days=posted_within_days,
        include_stale=include_stale,
        include_synthetic=settings.fixture_sources_allowed,
        viewer_id=viewer.user_id if viewer else None,
        sort=sort,
        limit=limit,
        cursor=cursor,
    )
    try:
        rows, effective_sort, offset = search_rows(db, params, now)
    except InvalidCursor as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(error)) from None
    items = with_credits(
        db, [JobSummary(**summary_fields(r, r.company_name, now)) for r in rows[:limit]]
    )
    if viewer is not None:
        with_marks(db, items, viewer.user_id)
    return JobPage(
        items=items,
        next_cursor=next_cursor(rows, params, effective_sort, offset),
        sort=effective_sort,
        limit=limit,
    )


@router.get("/{job_id}", response_model=JobDetail, summary="Job details with source listings")
def get_job(job_id: UUID, db: DbDep, settings: SettingsDep, now: NowDep) -> JobDetail:
    job = db.get(Job, job_id)
    if job is None or (job.is_synthetic and not settings.fixture_sources_allowed):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    company_name = db.scalar(select(Company.name).where(Company.id == job.company_id))
    listing_rows = db.execute(
        select(JobSource, Source.source_key, Source.display_name, Source.policy)
        .join(Source, Source.id == JobSource.source_id)
        .where(JobSource.job_id == job.id, not_taken_down())
        # The primary (content-owning) listing first, then in discovery order.
        .order_by(
            (JobSource.source_id != job.primary_source_id), JobSource.first_seen_at, JobSource.id
        )
    ).all()
    listings = []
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
                follow_links=policy.get("attribution_follow") is True,
                structured_data_allowed=policy.get("structured_data_allowed") is True,
            )
        )
    shown = shown_listings(db, [job.id]).get(job.id)
    earlier = earlier_posting(db, job)
    return JobDetail(
        **summary_fields(job, company_name, now),
        source_credit=SourceCredit(name=shown.credit, url=shown.credit_url)
        if shown and shown.credit
        else None,
        description=job.description,
        description_is_extract=any(
            row.JobSource.source_id == job.primary_source_id
            and (row.JobSource.source_metadata or {}).get("summary_only") is True
            for row in listing_rows
        ),
        responsibilities=list(job.responsibilities or []),
        required_qualifications=list(job.required_qualifications or []),
        preferred_qualifications=list(job.preferred_qualifications or []),
        first_seen_at=job.first_seen_at,
        last_verified_at=job.last_verified_at,
        closed_at=job.closed_at,
        closed_reason=job.closed_reason,
        reopened_at=job.reopened_at,
        earlier_posting_closed_at=earlier.closed_at if earlier else None,
        apply_url=shown.apply_url if shown else None,
        quality_flags=list(job.quality_flags or []),
        field_provenance=job.field_provenance or {},
        classifier_version=job.classifier_version,
        listings=listings,
    )

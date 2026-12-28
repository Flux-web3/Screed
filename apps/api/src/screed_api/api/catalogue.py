"""/v1/companies and /v1/sources — public catalogue metadata."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import and_, func, or_, select

from screed_api.api.deps import DbDep, NowDep, SettingsDep, ViewerDep
from screed_api.api.schemas import CompanyPage, CompanySummary, PublicSource
from screed_api.api.search import InvalidCursor, decode_cursor, encode_cursor
from screed_api.auth.service import Principal
from screed_api.catalogue.freshness import is_fresh
from screed_api.catalogue.hidden import not_hidden
from screed_api.ingestion.approvals import OPEN_PERMISSIONS
from screed_api.models import Company, Job, Source

router = APIRouter(prefix="/v1", tags=["catalogue"])


def _open_jobs(settings_allow_synthetic: bool, viewer: Principal | None, now: datetime):  # noqa: ANN202
    condition = and_(Job.company_id == Company.id, Job.status == "open", is_fresh(now))
    if not settings_allow_synthetic:
        condition = and_(condition, Job.is_synthetic.is_(False))
    if viewer is not None:
        condition = and_(condition, not_hidden(viewer.user_id))
    return select(func.count()).where(condition).correlate(Company).scalar_subquery()


@router.get("/companies", response_model=CompanyPage, summary="List or search companies")
def list_companies(
    db: DbDep,
    settings: SettingsDep,
    viewer: ViewerDep,
    now: NowDep,
    q: Annotated[str | None, Query(min_length=1, max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> CompanyPage:
    open_jobs = _open_jobs(settings.fixture_sources_allowed, viewer, now).label("open_jobs")
    statement = select(Company.id, Company.name, Company.website_url, open_jobs)
    if q:
        escaped = q.casefold().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        statement = statement.where(Company.normalized_name.like(f"%{escaped}%", escape="\\"))
    if cursor:
        try:
            after = decode_cursor(cursor, "companies")["n"]
        except (InvalidCursor, KeyError) as error:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "malformed cursor") from error
        statement = statement.where(Company.normalized_name > after)
    statement = statement.where(open_jobs > 0).order_by(Company.normalized_name).limit(limit + 1)
    rows = db.execute(statement.add_columns(Company.normalized_name)).all()
    next_cursor = (
        encode_cursor({"s": "companies", "n": rows[limit - 1].normalized_name})
        if len(rows) > limit
        else None
    )
    return CompanyPage(
        items=[
            CompanySummary(id=r.id, name=r.name, website_url=r.website_url, open_jobs=r.open_jobs)
            for r in rows[:limit]
        ],
        next_cursor=next_cursor,
    )


@router.get("/companies/{company_id}", response_model=CompanySummary, summary="Company details")
def get_company(
    company_id: UUID, db: DbDep, settings: SettingsDep, viewer: ViewerDep, now: NowDep
) -> CompanySummary:
    row = db.execute(
        select(
            Company.id,
            Company.name,
            Company.website_url,
            _open_jobs(settings.fixture_sources_allowed, viewer, now).label("open_jobs"),
        ).where(Company.id == company_id)
    ).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    return CompanySummary(
        id=row.id, name=row.name, website_url=row.website_url, open_jobs=row.open_jobs
    )


@router.get("/sources", response_model=list[PublicSource], summary="Sources jobs come from")
def list_sources(db: DbDep, settings: SettingsDep) -> list[PublicSource]:
    """Public attribution only — operational status is under /v1/admin."""
    statement = select(Source).where(Source.is_enabled.is_(True)).order_by(Source.source_key)
    if not settings.fixture_sources_allowed:
        statement = statement.where(Source.source_kind != "fixture")
    statement = statement.where(
        or_(
            Source.authorization_status.in_(("approved", "fixture")),
            Source.source_key.in_(OPEN_PERMISSIONS),
        )
    )
    return [
        PublicSource(
            source_key=s.source_key,
            display_name=s.display_name,
            kind=s.source_kind,
            attribution=(s.policy or {}).get("attribution_text"),
        )
        for s in db.scalars(statement)
    ]

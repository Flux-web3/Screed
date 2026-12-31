"""/v1/me/saved-searches — saved catalogue searches with optional alerts, and
/v1/jobs/{id}/report — signed-in users report a wrong listing.

A saved search stores the same filters as ``GET /v1/jobs``. With alerts on, the
worker notifies the user (Telegram, plus the in-app history) about jobs listed
*after* the search was saved or last checked; it never alerts on the backlog.
A job is alerted at most once per user whether it came from a preference
profile or a saved search (shared ``first`` episode key).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from screed_api import geo
from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit, throttle
from screed_api.api.jobs import (
    EmploymentType,
    JobFunction,
    PlaceText,
    Role,
    Seniority,
    Support,
    WorkMode,
)
from screed_api.api.search import MAX_TERMS, SearchParams, distinct
from screed_api.models import Job, JobReport, SavedSearch
from screed_api.models.personal import JOB_REPORT_REASONS, SAVED_SEARCH_LIMIT

router = APIRouter(tags=["saved searches"])

_MAX_VALUES = 20


class SearchQuery(BaseModel):
    """The filters of ``GET /v1/jobs`` (minus sorting and paging)."""

    model_config = ConfigDict(extra="forbid")

    #: One role is kept in ``q`` and one text location in ``location``, as they always were,
    #: so an earlier release can still run every search that does not need several.
    q: str | None = Field(default=None, max_length=200)
    roles: list[Role] = Field(default_factory=list, max_length=MAX_TERMS)
    #: Only stored when the whole advert is searched.
    search_in: Literal["advert"] | None = None
    countries: list[str] = Field(default_factory=list, max_length=_MAX_VALUES)
    location: str | None = Field(default=None, max_length=100)
    locations: list[PlaceText] = Field(default_factory=list, max_length=MAX_TERMS)
    places: list[PlaceText] = Field(default_factory=list, max_length=MAX_TERMS)
    work_modes: list[WorkMode] = Field(default_factory=list, max_length=_MAX_VALUES)
    seniorities: list[Seniority] = Field(default_factory=list, max_length=_MAX_VALUES)
    employment_types: list[EmploymentType] = Field(default_factory=list, max_length=_MAX_VALUES)
    job_functions: list[JobFunction] = Field(default_factory=list, max_length=_MAX_VALUES)
    support: list[Support] = Field(default_factory=list, max_length=_MAX_VALUES)
    skills: list[str] = Field(default_factory=list, max_length=_MAX_VALUES)
    skills_match: Literal["any", "all"] = "any"
    salary_min: Decimal | None = Field(default=None, ge=0, le=10_000_000)
    currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")

    @field_validator("countries")
    @classmethod
    def _countries(cls, values: list[str]) -> list[str]:
        out = []
        for value in values:
            if len(value) != 2 or not value.isalpha():
                raise ValueError("countries must be ISO 3166-1 alpha-2 codes")
            out.append(value.upper())
        return list(dict.fromkeys(out))

    @field_validator("skills")
    @classmethod
    def _skills(cls, values: list[str]) -> list[str]:
        cleaned = [v.strip().lower() for v in values if v.strip()]
        if any(len(v) > 60 for v in cleaned):
            raise ValueError("skills must be at most 60 characters")
        return list(dict.fromkeys(cleaned))

    @model_validator(mode="after")
    def _not_empty_and_currency(self) -> SearchQuery:
        if self.salary_min is not None and not self.currency:
            raise ValueError("salary_min requires currency")
        if self.currency:
            self.currency = self.currency.upper()
        if self.q is not None:
            self.q = self.q.strip() or None
        if self.roles:
            roles = distinct([self.q or "", *self.roles])
            if len(roles) > MAX_TERMS:
                raise ValueError(f"at most {MAX_TERMS} roles")
            self.q, self.roles = (roles[0] if len(roles) == 1 else None), roles[1:] and roles
        if self.locations:
            texts = distinct([self.location or "", *self.locations])
            self.location, self.locations = (
                texts[0] if len(texts) == 1 else None,
                texts[1:] and texts,
            )
        self.places = distinct(p for text in self.places for p in geo.split_places(text))
        written = len(self.locations) or bool(self.location)
        if written + len(self.places) > MAX_TERMS:
            raise ValueError(f"at most {MAX_TERMS} places")
        if not any(
            (
                self.q,
                self.roles,
                self.locations,
                self.places,
                self.countries,
                self.location,
                self.work_modes,
                self.seniorities,
                self.employment_types,
                self.job_functions,
                self.support,
                self.skills,
                self.salary_min,
            )
        ):
            raise ValueError("a saved search needs at least one filter or a query")
        return self


def to_params(query: dict[str, Any], *, limit: int, include_synthetic: bool) -> SearchParams:
    parsed = SearchQuery.model_validate(query)
    return SearchParams(
        q=parsed.q,
        roles=tuple(parsed.roles),
        search_in=parsed.search_in or "title",
        countries=tuple(parsed.countries),
        location=parsed.location,
        locations=tuple(parsed.locations),
        places=tuple(parsed.places),
        work_modes=tuple(parsed.work_modes),
        seniorities=tuple(parsed.seniorities),
        employment_types=tuple(parsed.employment_types),
        job_functions=tuple(parsed.job_functions),
        support=tuple(parsed.support),
        skills=tuple(parsed.skills),
        skills_match=parsed.skills_match,
        salary_min=parsed.salary_min,
        currency=parsed.currency,
        include_synthetic=include_synthetic,
        sort="recent",
        limit=limit,
    )


class SavedSearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    query: SearchQuery
    alerts_enabled: bool = True

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("name must not be blank")
        return value


class SavedSearchPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=80)
    query: SearchQuery | None = None
    alerts_enabled: bool | None = None


class SavedSearchOut(BaseModel):
    id: UUID
    name: str
    query: dict[str, Any]
    alerts_enabled: bool
    created_at: datetime
    updated_at: datetime


def _out(row: SavedSearch) -> SavedSearchOut:
    return SavedSearchOut(
        id=row.id,
        name=row.name,
        query=row.query,
        alerts_enabled=row.alerts_enabled,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _dump(query: SearchQuery) -> dict[str, Any]:
    data = query.model_dump(mode="json", exclude_defaults=True)
    return data


def _owned(db: DbDep, user_id: UUID, search_id: UUID) -> SavedSearch:
    row = db.get(SavedSearch, search_id)
    if row is None or row.user_id != user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Saved search not found")
    return row


def _name_taken(db: DbDep, user_id: UUID, name: str, exclude: UUID | None = None) -> bool:
    statement = select(SavedSearch.id).where(
        SavedSearch.user_id == user_id, func.lower(SavedSearch.name) == name.lower()
    )
    if exclude is not None:
        statement = statement.where(SavedSearch.id != exclude)
    return db.scalar(statement) is not None


@router.get("/v1/me/saved-searches", response_model=list[SavedSearchOut], summary="Saved searches")
def list_saved_searches(principal: PrincipalDep, db: DbDep) -> list[SavedSearchOut]:
    rows = db.scalars(
        select(SavedSearch)
        .where(SavedSearch.user_id == principal.user_id)
        .order_by(SavedSearch.created_at, SavedSearch.id)
    )
    return [_out(row) for row in rows]


@router.post(
    "/v1/me/saved-searches",
    response_model=SavedSearchOut,
    status_code=201,
    summary="Save a search (at most 10 per account)",
)
def create_saved_search(
    body: SavedSearchIn, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> SavedSearchOut:
    count = db.scalar(
        select(func.count())
        .select_from(SavedSearch)
        .where(SavedSearch.user_id == principal.user_id)
    )
    if (count or 0) >= SAVED_SEARCH_LIMIT:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"At most {SAVED_SEARCH_LIMIT} saved searches"
        )
    if _name_taken(db, principal.user_id, body.name):
        raise HTTPException(status.HTTP_409_CONFLICT, "A saved search with this name exists")
    row = SavedSearch(
        user_id=principal.user_id,
        name=body.name,
        query=_dump(body.query),
        alerts_enabled=body.alerts_enabled,
        created_at=now,
        updated_at=now,
        checked_through=now,
    )
    db.add(row)
    commit(db, settings)
    return _out(row)


@router.patch("/v1/me/saved-searches/{search_id}", response_model=SavedSearchOut, summary="Update")
def update_saved_search(
    search_id: UUID,
    body: SavedSearchPatch,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> SavedSearchOut:
    row = _owned(db, principal.user_id, search_id)
    if body.name is not None:
        name = " ".join(body.name.split())
        if not name:
            raise HTTPException(422, "name must not be blank")
        if _name_taken(db, principal.user_id, name, exclude=row.id):
            raise HTTPException(status.HTTP_409_CONFLICT, "A saved search with this name exists")
        row.name = name
    if body.query is not None:
        row.query = _dump(body.query)
        row.checked_through = now  # new filters: no alerts on the backlog
    if body.alerts_enabled is not None:
        if body.alerts_enabled and not row.alerts_enabled:
            row.checked_through = now
        row.alerts_enabled = body.alerts_enabled
    row.updated_at = now
    commit(db, settings)
    return _out(row)


@router.delete("/v1/me/saved-searches/{search_id}", status_code=204, summary="Delete")
def delete_saved_search(
    search_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep
) -> Response:
    db.delete(_owned(db, principal.user_id, search_id))
    commit(db, settings)
    return Response(status_code=204)


class JobReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Literal[JOB_REPORT_REASONS]  # type: ignore[valid-type]
    note: str | None = Field(default=None, max_length=500)


@router.post(
    "/v1/jobs/{job_id}/report",
    status_code=202,
    summary="Report a wrong listing (one report per user and job; repeat updates it)",
)
def report_job(
    job_id: UUID,
    body: JobReportIn,
    request: Request,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> dict[str, str]:
    throttle(request, "job_report", str(principal.user_id), 20, 3600.0)
    job = db.get(Job, job_id)
    if job is None or (job.is_synthetic and not settings.fixture_sources_allowed):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    note = body.note.strip() if body.note else None
    db.execute(
        pg_insert(JobReport)
        .values(
            user_id=principal.user_id,
            job_id=job_id,
            reason=body.reason,
            note=note or None,
            status="open",
            created_at=now,
        )
        .on_conflict_do_update(
            constraint="uq_job_reports_user_job",
            set_={
                "reason": body.reason,
                "note": note or None,
                "status": "open",
                "created_at": now,
                "resolved_at": None,
            },
        )
    )
    commit(db, settings)
    return {"status": "received"}

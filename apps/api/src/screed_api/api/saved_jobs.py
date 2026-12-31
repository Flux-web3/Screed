"""/v1/me/saved-jobs — the authenticated user's bookmarks.

Saving is idempotent (``PUT``); unsaving keeps the row as history and saving
again reactivates it with a new ``saved_at``. Closed jobs stay in the list with
their status. Synthetic fixture jobs cannot be saved where fixtures are not
allowed (production), and are hidden from the list there.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy import Text, cast, func, not_, select, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert

from screed_api.api.account_schemas import SavedJobOut, SavedJobPage
from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit
from screed_api.api.jobs import summary_fields, with_credits, with_marks
from screed_api.api.schemas import JobSummary
from screed_api.api.search import LIST_COLUMNS, InvalidCursor, decode_cursor, encode_cursor
from screed_api.catalogue.freshness import is_dated, is_offered, posted_within
from screed_api.models import Company, Job, SavedJob

router = APIRouter(prefix="/v1/me/saved-jobs", tags=["saved jobs"])

#: By date posted, the jobs whose advert states no date come last (D-174).
_SORTS: dict[str, tuple[Any, ...]] = {
    "saved": (SavedJob.saved_at, SavedJob.id),
    "posted": (is_dated(), Job.listed_at, SavedJob.id),
}


def _visible_job(db: DbDep, job_id: UUID, fixtures_allowed: bool) -> Job:
    job = db.get(Job, job_id)
    if job is None or (job.is_synthetic and not fixtures_allowed):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return job


def _saved_statement(user_id: UUID, fixtures_allowed: bool) -> Any:
    statement = (
        select(*LIST_COLUMNS, SavedJob.saved_at, SavedJob.id.label("saved_id"))
        .join(Job, Job.id == SavedJob.job_id)
        .outerjoin(Company, Company.id == Job.company_id)
        .where(SavedJob.user_id == user_id, SavedJob.unsaved_at.is_(None))
    )
    if not fixtures_allowed:
        statement = statement.where(Job.is_synthetic.is_(False))
    return statement


def _out(row: Any, now: datetime) -> SavedJobOut:
    return SavedJobOut(
        job=JobSummary(**summary_fields(row, row.company_name, now)), saved_at=row.saved_at
    )


@router.get("", response_model=SavedJobPage, summary="List saved jobs")
def list_saved_jobs(
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
    sort: Annotated[
        Literal["saved", "posted"],
        Query(description="Saved last, or latest date posted first"),
    ] = "saved",
    posted_within_days: Annotated[
        int | None, Query(ge=1, le=30, description="By publication date")
    ] = None,
    q: Annotated[
        str | None,
        Query(max_length=100, description="Part of the title, company, place or a skill"),
    ] = None,
    offered: Annotated[
        bool | None, Query(description="Only jobs still offered, or only those that are not")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> SavedJobPage:
    statement = _saved_statement(principal.user_id, settings.fixture_sources_allowed)
    if posted_within_days is not None:
        statement = statement.where(posted_within(now, posted_within_days))
    if offered is not None:
        still = is_offered(now)
        statement = statement.where(still if offered else not_(still))
    if q and q.strip():
        words = func.concat_ws(
            "\n", Job.title, Company.name, Job.location_text, cast(Job.skills, Text)
        )
        statement = statement.where(func.lower(words).contains(q.strip().lower(), autoescape=True))
    keys = _SORTS[sort]
    if cursor:
        try:
            payload = decode_cursor(cursor, sort)  # type: ignore[arg-type]
            after: tuple[Any, ...] = (datetime.fromisoformat(payload["t"]), UUID(payload["i"]))
        except (InvalidCursor, KeyError, TypeError, ValueError):
            raise HTTPException(422, "Invalid cursor") from None
        if sort == "posted":
            after = (payload.get("d") is not False, *after)
        statement = statement.where(tuple_(*keys) < after)
    rows = db.execute(statement.order_by(*(key.desc() for key in keys)).limit(limit + 1)).all()
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1]
        at = last.saved_at if sort == "saved" else last.listed_at
        place = {"s": sort, "t": at.isoformat(), "i": str(last.saved_id)}
        next_cursor = encode_cursor({**place, "d": last.published_at is not None})
    items = [_out(row, now) for row in rows]
    with_marks(db, with_credits(db, [item.job for item in items]), principal.user_id)
    return SavedJobPage(items=items, next_cursor=next_cursor, limit=limit)


@router.get("/{job_id}", response_model=SavedJobOut, summary="One saved job")
def get_saved_job(
    job_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> SavedJobOut:
    row = db.execute(
        _saved_statement(principal.user_id, settings.fixture_sources_allowed).where(
            SavedJob.job_id == job_id
        )
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Saved job not found")
    out = _out(row, now)
    with_marks(db, with_credits(db, [out.job]), principal.user_id)
    return out


@router.put("/{job_id}", response_model=SavedJobOut, summary="Save a job (idempotent)")
def save_job(
    job_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> SavedJobOut:
    _visible_job(db, job_id, settings.fixture_sources_allowed)
    statement = pg_insert(SavedJob).values(
        user_id=principal.user_id, job_id=job_id, saved_at=now, unsaved_at=None
    )
    # Concurrency-safe: the unique constraint decides. An active save keeps its
    # original timestamp; a previously unsaved row is reactivated.
    db.execute(
        statement.on_conflict_do_update(
            constraint="uq_saved_jobs_user_job",
            set_={"saved_at": now, "unsaved_at": None},
            where=SavedJob.unsaved_at.is_not(None),
        )
    )
    commit(db, settings)
    return get_saved_job(job_id, principal, db, settings, now)


@router.delete(
    "/{job_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Unsave a job (idempotent)"
)
def unsave_job(
    job_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Response:
    saved = db.scalar(
        select(SavedJob).where(SavedJob.user_id == principal.user_id, SavedJob.job_id == job_id)
    )
    if saved is not None and saved.unsaved_at is None:
        saved.unsaved_at = now
        commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

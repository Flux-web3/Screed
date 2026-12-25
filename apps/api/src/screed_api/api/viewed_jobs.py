"""/v1/me/viewed-jobs — jobs the authenticated user has opened.

The job page reports it (``PUT``) once it is on the screen: reading a job through the API
does not count, so a page loaded ahead of time stays unread. Affects this user only.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy import and_, func, or_, select

from screed_api.api.account_schemas import ViewedJobOut, ViewedJobPage
from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit
from screed_api.api.saved_jobs import _visible_job
from screed_api.api.search import InvalidCursor, decode_cursor, encode_cursor
from screed_api.catalogue import viewed
from screed_api.catalogue.hidden import not_hidden_id
from screed_api.models import Job, ViewedJob

router = APIRouter(prefix="/v1/me/viewed-jobs", tags=["viewed jobs"])

_SORT = "viewed"


@router.get("", response_model=ViewedJobPage, summary="List viewed jobs, newest first")
def list_viewed_jobs(
    principal: PrincipalDep,
    db: DbDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> ViewedJobPage:
    # One that was hidden after it was opened is on the page of hidden jobs only.
    mine = and_(
        ViewedJob.user_id == principal.user_id,
        not_hidden_id(principal.user_id, ViewedJob.job_id),
    )
    statement = (
        select(ViewedJob, Job.id.is_not(None).label("available"))
        .outerjoin(Job, Job.id == ViewedJob.job_id)
        .where(mine)
    )
    if cursor:
        try:
            payload = decode_cursor(cursor, _SORT)  # type: ignore[arg-type]
            after_at = datetime.fromisoformat(payload["t"])
            after_id = UUID(payload["i"])
        except (InvalidCursor, KeyError, TypeError, ValueError):
            raise HTTPException(422, "Invalid cursor") from None
        statement = statement.where(
            or_(
                ViewedJob.viewed_at < after_at,
                and_(ViewedJob.viewed_at == after_at, ViewedJob.id < after_id),
            )
        )
    rows = db.execute(
        statement.order_by(ViewedJob.viewed_at.desc(), ViewedJob.id.desc()).limit(limit + 1)
    ).all()
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1].ViewedJob
        next_cursor = encode_cursor(
            {"s": _SORT, "t": last.viewed_at.isoformat(), "i": str(last.id)}
        )
    return ViewedJobPage(
        items=[
            ViewedJobOut(
                job_id=row.ViewedJob.job_id,
                title=row.ViewedJob.title,
                company_name=row.ViewedJob.company_name,
                location_text=row.ViewedJob.location_text,
                viewed_at=row.ViewedJob.viewed_at,
                available=row.available,
            )
            for row in rows
        ],
        next_cursor=next_cursor,
        limit=limit,
        total=db.scalar(select(func.count()).select_from(ViewedJob).where(mine)) or 0,
    )


@router.put(
    "/{job_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Record that a job was opened"
)
def view_job(
    job_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Response:
    _visible_job(db, job_id, settings.fixture_sources_allowed)
    viewed.view(db, user_id=principal.user_id, job_id=job_id, now=now)
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/{job_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Put a job and its copies back in the lists (idempotent)",
)
def put_job_back(
    job_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep
) -> Response:
    viewed.put_back(db, user_id=principal.user_id, job_id=job_id)
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "", status_code=status.HTTP_204_NO_CONTENT, summary="Put every viewed job back in the lists"
)
def put_all_jobs_back(principal: PrincipalDep, db: DbDep, settings: SettingsDep) -> Response:
    viewed.put_all_back(db, user_id=principal.user_id)
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

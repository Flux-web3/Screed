"""/v1/me/hidden-jobs — jobs the authenticated user does not want to see again.

Hiding is idempotent (``PUT``) and affects this user only. The list is served from what
was stored when the job was hidden, so it still names jobs the catalogue no longer has.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy import and_, func, or_, select

from screed_api.api.account_schemas import HiddenJobOut, HiddenJobPage, HiddenJobState
from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit
from screed_api.api.saved_jobs import _visible_job
from screed_api.api.search import InvalidCursor, decode_cursor, encode_cursor
from screed_api.catalogue import hidden
from screed_api.models import HiddenJob, Job

router = APIRouter(prefix="/v1/me/hidden-jobs", tags=["hidden jobs"])

_SORT = "hidden"


@router.get("", response_model=HiddenJobPage, summary="List hidden jobs, newest first")
def list_hidden_jobs(
    principal: PrincipalDep,
    db: DbDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> HiddenJobPage:
    mine = HiddenJob.user_id == principal.user_id
    statement = (
        select(HiddenJob, Job.id.is_not(None).label("available"))
        .outerjoin(Job, Job.id == HiddenJob.job_id)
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
                HiddenJob.hidden_at < after_at,
                and_(HiddenJob.hidden_at == after_at, HiddenJob.id < after_id),
            )
        )
    rows = db.execute(
        statement.order_by(HiddenJob.hidden_at.desc(), HiddenJob.id.desc()).limit(limit + 1)
    ).all()
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1].HiddenJob
        next_cursor = encode_cursor(
            {"s": _SORT, "t": last.hidden_at.isoformat(), "i": str(last.id)}
        )
    return HiddenJobPage(
        items=[
            HiddenJobOut(
                job_id=row.HiddenJob.job_id,
                title=row.HiddenJob.title,
                company_name=row.HiddenJob.company_name,
                location_text=row.HiddenJob.location_text,
                hidden_at=row.HiddenJob.hidden_at,
                available=row.available,
            )
            for row in rows
        ],
        next_cursor=next_cursor,
        limit=limit,
        total=db.scalar(select(func.count()).select_from(HiddenJob).where(mine)) or 0,
    )


@router.get(
    "/{job_id}",
    response_model=HiddenJobState,
    summary="Whether this job, or a copy of it, is hidden",
)
def get_hidden_state(job_id: UUID, principal: PrincipalDep, db: DbDep) -> HiddenJobState:
    return HiddenJobState(hidden=hidden.is_hidden(db, principal.user_id, job_id))


@router.put("/{job_id}", response_model=HiddenJobState, summary="Hide a job (idempotent)")
def hide_job(
    job_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> HiddenJobState:
    _visible_job(db, job_id, settings.fixture_sources_allowed)
    hidden.hide(db, user_id=principal.user_id, job_id=job_id, now=now)
    commit(db, settings)
    return HiddenJobState(hidden=True)


@router.delete(
    "/{job_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Show a job and its copies again (idempotent)",
)
def show_job(job_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep) -> Response:
    hidden.show(db, user_id=principal.user_id, job_id=job_id)
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT, summary="Show every hidden job again")
def show_all_jobs(principal: PrincipalDep, db: DbDep, settings: SettingsDep) -> Response:
    hidden.show_all(db, user_id=principal.user_id)
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

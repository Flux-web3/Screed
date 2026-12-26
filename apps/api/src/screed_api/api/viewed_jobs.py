"""/v1/me/viewed-jobs — jobs the authenticated user has opened.

The job page reports it (``PUT``) once it is on the screen: reading a job through the API
does not count, so a page loaded ahead of time stays unviewed. Opening a job only marks it:
it stays in every list, and hiding it is a separate choice. Affects this user only.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status
from fastapi.responses import Response

from screed_api.api.account_schemas import ViewedJobPage
from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit
from screed_api.api.job_marks import page_of_marks
from screed_api.api.saved_jobs import _visible_job
from screed_api.catalogue import viewed
from screed_api.models import ViewedJob

router = APIRouter(prefix="/v1/me/viewed-jobs", tags=["viewed jobs"])


@router.get("", response_model=ViewedJobPage, summary="List viewed jobs, newest first")
def list_viewed_jobs(
    principal: PrincipalDep,
    db: DbDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> ViewedJobPage:
    fields = page_of_marks(
        db, ViewedJob, "viewed_at", principal.user_id, limit=limit, cursor=cursor
    )
    return ViewedJobPage(**fields)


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
    summary="Mark a job as unviewed (idempotent)",
)
def unview_job(job_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep) -> Response:
    viewed.unview(db, user_id=principal.user_id, job_id=job_id)
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT, summary="Mark every job as unviewed")
def unview_all_jobs(principal: PrincipalDep, db: DbDep, settings: SettingsDep) -> Response:
    viewed.unview_all(db, user_id=principal.user_id)
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

"""/v1/me/hidden-jobs — jobs the authenticated user hid from their lists.

Hiding is idempotent (``PUT``) and affects this user only. The list is served from what
was stored when the job was hidden, so it still names jobs the catalogue no longer has.
It holds a job for three days (``catalogue.hidden``); the job stays out of the lists.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status
from fastapi.responses import Response

from screed_api.api.account_schemas import HiddenJobPage, HiddenJobState
from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit
from screed_api.api.job_marks import page_of_marks
from screed_api.api.saved_jobs import _visible_job
from screed_api.catalogue.hidden import HIDDEN, listed
from screed_api.models import HiddenJob

router = APIRouter(prefix="/v1/me/hidden-jobs", tags=["hidden jobs"])


@router.get("", response_model=HiddenJobPage, summary="Jobs hidden in the last 3 days")
def list_hidden_jobs(
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> HiddenJobPage:
    fields = page_of_marks(
        db,
        HiddenJob,
        "hidden_at",
        principal.user_id,
        limit=limit,
        cursor=cursor,
        only=(listed(now),),
    )
    return HiddenJobPage(**fields)


@router.get(
    "/{job_id}",
    response_model=HiddenJobState,
    summary="Whether this job, or a copy of it, is hidden",
)
def get_hidden_state(job_id: UUID, principal: PrincipalDep, db: DbDep) -> HiddenJobState:
    return HiddenJobState(hidden=bool(HIDDEN.among(db, principal.user_id, [job_id])))


@router.put("/{job_id}", response_model=HiddenJobState, summary="Hide a job (idempotent)")
def hide_job(
    job_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> HiddenJobState:
    _visible_job(db, job_id, settings.fixture_sources_allowed)
    HIDDEN.put(db, user_id=principal.user_id, job_id=job_id, now=now)
    commit(db, settings)
    return HiddenJobState(hidden=True)


@router.delete(
    "/{job_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Show a job and its copies again (idempotent)",
)
def show_job(job_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep) -> Response:
    HIDDEN.clear(db, user_id=principal.user_id, job_id=job_id)
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT, summary="Show every listed job again")
def show_all_jobs(
    principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Response:
    HIDDEN.clear_all(db, listed(now), user_id=principal.user_id)
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

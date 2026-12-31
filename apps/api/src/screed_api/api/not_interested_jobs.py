"""/v1/me/not-interested-jobs — jobs the authenticated user is not interested in.

Such a job stays in the search and the matches, labelled, with its score; SCREED no longer
recommends it and sends no alerts about it (``catalogue.not_interested``).
Setting the mark is idempotent (``PUT``), affects this user only and has nothing to do with
hiding or having opened the job.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status
from fastapi.responses import Response

from screed_api.api.account_schemas import (
    NotInterestedJobPage,
    NotInterestedState,
)
from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit
from screed_api.api.job_marks import page_of_marks
from screed_api.api.saved_jobs import _visible_job
from screed_api.catalogue.not_interested import NOT_INTERESTED
from screed_api.models import NotInterestedJob

router = APIRouter(prefix="/v1/me/not-interested-jobs", tags=["not interested jobs"])


@router.get(
    "",
    response_model=NotInterestedJobPage,
    summary='List jobs marked "Not interested", newest first',
)
def list_not_interested_jobs(
    principal: PrincipalDep,
    db: DbDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> NotInterestedJobPage:
    fields = page_of_marks(
        db, NotInterestedJob, "not_interested_at", principal.user_id, limit=limit, cursor=cursor
    )
    return NotInterestedJobPage(**fields)


@router.get(
    "/{job_id}",
    response_model=NotInterestedState,
    summary='Whether this job, or a copy of it, is marked "Not interested"',
)
def get_not_interested_state(
    job_id: UUID, principal: PrincipalDep, db: DbDep
) -> NotInterestedState:
    return NotInterestedState(
        not_interested=bool(NOT_INTERESTED.among(db, principal.user_id, [job_id]))
    )


@router.put(
    "/{job_id}",
    response_model=NotInterestedState,
    summary='Mark a job "Not interested" (idempotent)',
)
def mark_not_interested(
    job_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> NotInterestedState:
    _visible_job(db, job_id, settings.fixture_sources_allowed)
    NOT_INTERESTED.put(db, user_id=principal.user_id, job_id=job_id, now=now)
    commit(db, settings)
    return NotInterestedState(not_interested=True)


@router.delete(
    "/{job_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Take the mark off a job and its copies (idempotent)",
)
def clear_not_interested(
    job_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep
) -> Response:
    NOT_INTERESTED.clear(db, user_id=principal.user_id, job_id=job_id)
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT, summary="Take the mark off every job")
def clear_all_not_interested(principal: PrincipalDep, db: DbDep, settings: SettingsDep) -> Response:
    NOT_INTERESTED.clear_all(db, user_id=principal.user_id)
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

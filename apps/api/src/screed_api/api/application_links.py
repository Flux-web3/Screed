"""/v1/me/application-links — jobs whose application link the user opened.

The list only says that a link was opened. It never creates or changes an
application (``/v1/me/applications``). Entries disappear after
``APPLICATION_LINK_RETENTION_HOURS``; opening the link again starts that anew.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select, tuple_

from screed_api.api.account_schemas import ApplicationLinkOut, ApplicationLinkPage
from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit
from screed_api.api.jobs import summary_fields, visible_job, with_credits
from screed_api.api.schemas import JobSummary
from screed_api.api.search import LIST_COLUMNS, InvalidCursor, decode_cursor, encode_cursor
from screed_api.applications import links
from screed_api.catalogue.links import apply_links
from screed_api.models import ApplicationLinkVisit, Company, Job

router = APIRouter(prefix="/v1/me/application-links", tags=["application links"])

_SORT = "opened"


def _statement(user_id: UUID, now: datetime, fixtures_allowed: bool) -> Any:
    visit = ApplicationLinkVisit
    statement = (
        select(*LIST_COLUMNS, visit.opened_at, visit.expires_at)
        .join(Job, Job.id == visit.job_id)
        .outerjoin(Company, Company.id == Job.company_id)
        .where(visit.user_id == user_id, visit.expires_at > now)
    )
    if not fixtures_allowed:
        statement = statement.where(Job.is_synthetic.is_(False))
    return statement


def _out(db: DbDep, rows: list[Any]) -> list[ApplicationLinkOut]:
    # A closed job stays listed with its status, but no longer offers its link.
    urls = apply_links(db, [row.id for row in rows if row.status != "closed"])
    items = [
        ApplicationLinkOut(
            job=JobSummary(**summary_fields(row, row.company_name)),
            opened_at=row.opened_at,
            expires_at=row.expires_at,
            apply_url=urls.get(row.id),
        )
        for row in rows
    ]
    with_credits(db, [item.job for item in items])
    return items


@router.get(
    "", response_model=ApplicationLinkPage, summary="Opened application links, newest first"
)
def list_application_links(
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> ApplicationLinkPage:
    visit = ApplicationLinkVisit
    statement = _statement(principal.user_id, now, settings.fixture_sources_allowed)
    if cursor:
        try:
            payload = decode_cursor(cursor, _SORT)  # type: ignore[arg-type]
            after = (datetime.fromisoformat(payload["t"]), UUID(payload["i"]))
        except (InvalidCursor, KeyError, TypeError, ValueError):
            raise HTTPException(422, "Invalid cursor") from None
        statement = statement.where(tuple_(visit.opened_at, visit.job_id) < after)
    rows = list(
        db.execute(
            statement.order_by(visit.opened_at.desc(), visit.job_id.desc()).limit(limit + 1)
        ).all()
    )
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = encode_cursor(
            {"s": _SORT, "t": rows[-1].opened_at.isoformat(), "i": str(rows[-1].id)}
        )
    return ApplicationLinkPage(
        items=_out(db, rows),
        next_cursor=next_cursor,
        limit=limit,
        retention_hours=settings.application_link_retention_hours,
    )


@router.put(
    "/{job_id}",
    response_model=ApplicationLinkOut,
    summary="Record that the user opened a job's application link",
)
def record_application_link(
    job_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> ApplicationLinkOut:
    visible_job(db, job_id, settings)
    links.record(
        db,
        user_id=principal.user_id,
        job_id=job_id,
        now=now,
        keep=timedelta(hours=settings.application_link_retention_hours),
    )
    commit(db, settings)
    row = db.execute(
        _statement(principal.user_id, now, settings.fixture_sources_allowed).where(
            ApplicationLinkVisit.job_id == job_id
        )
    ).one()
    return _out(db, [row])[0]

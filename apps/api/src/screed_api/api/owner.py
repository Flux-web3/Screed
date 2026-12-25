"""/v1/owner — the owner's dashboard, and the counting behind it.

Who may read it is decided here, on every request, by a role stored for the account
(``owner.roles``). Everyone else gets the answer a path that does not exist gives. Only
an operator, with the admin token, can give or take the role.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from screed_api.api.deps import (
    AdminDep,
    DbDep,
    NowDep,
    PrincipalDep,
    SettingsDep,
    ViewerDep,
    commit,
    throttle,
)
from screed_api.api.ratelimit import client_ip
from screed_api.auth.service import Principal
from screed_api.models import UserNotificationSettings
from screed_api.owner import clicks, roles, stats

DEFAULT_ZONE = "Africa/Lagos"
CLICKS_PER_MINUTE = 30

router = APIRouter(tags=["owner"])


def get_owner(principal: PrincipalDep, db: DbDep) -> Principal:
    if not roles.is_owner(db, principal.user_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    return principal


OwnerDep = Annotated[Principal, Depends(get_owner)]


# --- dashboard ----------------------------------------------------------------------------


class UserNumbers(BaseModel):
    total: int = Field(description="Accounts at the end of the period; deleted ones are gone")
    total_before: int
    registered: int
    registered_previous: int


class SourceClicks(BaseModel):
    source_key: str
    name: str
    clicks: int
    visitors: int


class JobClicks(BaseModel):
    job_id: UUID
    title: str
    company: str | None
    clicks: int
    visitors: int


class ClickNumbers(BaseModel):
    counted_since: datetime | None = Field(description="The first press counted, if any")
    total: int
    total_previous: int | None = Field(
        description="Null while counting has not covered the whole earlier period"
    )
    visitors: int = Field(description="Different visitors of each day, added up")
    jobs: int
    by_source: list[SourceClicks]
    by_job: list[JobClicks]


class DayNumbers(BaseModel):
    day: date
    registered: int
    clicks: int
    visitors: int


class OwnerDashboard(BaseModel):
    generated_at: datetime
    time_zone: str
    first_day: date
    last_day: date
    today: date
    users: UserNumbers
    clicks: ClickNumbers
    days: list[DayNumbers]


@router.get(
    "/v1/owner/dashboard", response_model=OwnerDashboard, summary="Users and application clicks"
)
def dashboard(
    owner: OwnerDep,
    db: DbDep,
    now: NowDep,
    days: Annotated[Literal["1", "7", "30", "90"], Query(description="Ending today")] = "30",
    first_day: Annotated[date | None, Query(description="With last_day, instead of days")] = None,
    last_day: date | None = None,
) -> OwnerDashboard:
    """Whole days in the owner's own time zone (from their alert settings)."""
    name = db.scalar(
        select(UserNotificationSettings.timezone).where(
            UserNotificationSettings.user_id == owner.user_id
        )
    )
    zone = ZoneInfo(name or DEFAULT_ZONE)
    today = now.astimezone(zone).date()
    if (first_day is None) != (last_day is None):
        raise HTTPException(422, "Give both the first and the last day")
    if first_day is None or last_day is None:
        first_day, last_day = today - timedelta(days=int(days) - 1), today
    if first_day > last_day:
        raise HTTPException(422, "The first day must not be after the last day")
    if last_day > today:
        raise HTTPException(422, "The last day must not be in the future")
    if first_day.year < 2000 or (last_day - first_day).days >= stats.MOST_DAYS:
        raise HTTPException(422, f"Choose at most {stats.MOST_DAYS} days")
    period = stats.period(first_day, last_day, zone, now)
    return OwnerDashboard(
        generated_at=now,
        time_zone=zone.key,
        first_day=first_day,
        last_day=last_day,
        today=today,
        users=UserNumbers(**stats.users(db, period)),
        clicks=ClickNumbers(**stats.clicks(db, period)),
        days=[DayNumbers(**row) for row in stats.by_day(db, period, zone)],
    )


# --- counting -----------------------------------------------------------------------------


class ClickIn(BaseModel):
    source_key: str = Field(min_length=1, max_length=80)


@router.post(
    "/v1/jobs/{job_id}/clicks",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Count a press on a link to the original advert",
)
def count_click(
    job_id: UUID,
    body: ClickIn,
    request: Request,
    viewer: ViewerDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Response:
    address = client_ip(request, settings.api_trust_proxy_headers, settings.relay_secret())
    visitor = f"user:{viewer.user_id}" if viewer else f"address:{address}"
    throttle(request, "apply-click", visitor, CLICKS_PER_MINUTE, 60)
    counted = clicks.record(
        db,
        job_id=job_id,
        source_key=body.source_key,
        visitor_key=clicks.visitor_day_key(settings.rate_limit_secret(), visitor, now),
        now=now,
        synthetic_allowed=settings.fixture_sources_allowed,
    )
    if counted is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    if counted:
        commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- who is an owner (operators only) -------------------------------------------------------


class OwnerGrant(BaseModel):
    provider: Literal["email", "telegram"]
    subject: str = Field(
        min_length=1, max_length=320, description="A confirmed e-mail address or a Telegram id"
    )


class OwnerRow(BaseModel):
    user_id: UUID
    granted_at: datetime


@router.get(
    "/v1/admin/owners",
    response_model=list[OwnerRow],
    dependencies=[AdminDep],
    summary="Accounts with the owner's role",
)
def list_owners(db: DbDep) -> list[OwnerRow]:
    return [OwnerRow(user_id=user_id, granted_at=at) for user_id, at in roles.owners(db)]


@router.post(
    "/v1/admin/owners",
    response_model=OwnerRow,
    dependencies=[AdminDep],
    summary="Give an existing account the owner's role",
)
def add_owner(body: OwnerGrant, db: DbDep, settings: SettingsDep, now: NowDep) -> OwnerRow:
    subject = body.subject.strip()
    user_id = roles.account_for(
        db, body.provider, subject.lower() if body.provider == "email" else subject
    )
    if user_id is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "No account has confirmed this address or Telegram id"
        )
    roles.grant(db, user_id, now)
    commit(db, settings)
    granted_at = dict(roles.owners(db))[user_id]
    return OwnerRow(user_id=user_id, granted_at=granted_at)


@router.delete(
    "/v1/admin/owners/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[AdminDep],
    summary="Take the owner's role away",
)
def remove_owner(user_id: UUID, db: DbDep, settings: SettingsDep, now: NowDep) -> Response:
    if not roles.revoke(db, user_id, now):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not an owner")
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

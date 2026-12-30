"""/v1/me/applications — the signed-in user's application workspace.

Every route derives the user from the session; an application, interview or
reminder is only ever looked up together with its owner's id, so another
user's record answers 404, never 403 (no existence oracle).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator
from sqlalchemy import func, select

from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit
from screed_api.applications import calendar, details, review, service
from screed_api.applications.service import ApplicationError, NewApplication
from screed_api.models import (
    Application,
    ApplicationEvent,
    ApplicationInterview,
    ApplicationOffer,
    ApplicationReminder,
    Job,
    ResumeDocument,
    UserProfile,
)
from screed_api.models.application import (
    APPLICATION_STATUSES,
    INTERVIEW_KINDS,
    OFFER_DECISIONS,
    PAY_PERIODS,
    is_running,
)

router = APIRouter(prefix="/v1/me/applications", tags=["applications"])

Status = Literal[
    "started", "applied", "screening", "assessment", "interview", "offer", "rejected", "withdrawn"
]
InterviewKind = Literal["phone", "video", "onsite", "technical", "assessment", "other"]
assert set(Status.__args__) == set(APPLICATION_STATUSES)  # type: ignore[attr-defined]
Decision = Literal["open", "negotiating", "accepted", "declined", "lapsed"]
Period = Literal["hour", "day", "week", "month", "year"]
assert set(Decision.__args__) == set(OFFER_DECISIONS)  # type: ignore[attr-defined]
assert set(Period.__args__) == set(PAY_PERIODS)  # type: ignore[attr-defined]
assert set(InterviewKind.__args__) == set(INTERVIEW_KINDS)  # type: ignore[attr-defined]


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        raise ValueError("datetime must include a timezone offset")
    return value


class _Fields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    company_name: str | None = Field(default=None, min_length=1, max_length=200)
    job_title: str | None = Field(default=None, min_length=1, max_length=300)
    application_url: HttpUrl | None = None
    location: str | None = Field(default=None, max_length=200)
    source: str | None = Field(default=None, max_length=100)
    applied_on: date | None = None
    contact_name: str | None = Field(default=None, max_length=200)
    contact_email: str | None = Field(default=None, max_length=320, pattern=r"^[^@\s]+@[^@\s]+$")
    contact_phone: str | None = Field(default=None, max_length=50)
    recruiter_name: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=20000)
    next_follow_up_at: datetime | None = None
    follow_up_note: str | None = Field(default=None, max_length=200)

    _tz = field_validator("next_follow_up_at")(_aware)


class ApplicationCreate(_Fields):
    job_id: UUID | None = None
    from_saved: bool = Field(
        default=False, description="Convert the user's saved job ``job_id`` into an application."
    )
    status: Status = "applied"
    confirm_distinct: bool = Field(
        default=False,
        description="Create a manual application even though a similar one exists "
        "(a different application to the same company and title).",
    )


class ApplicationUpdate(_Fields):
    status: Status | None = None
    #: Put away, or take back out. A new stage takes it back out as well.
    archived: bool | None = None


class ContactFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    role: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=320, pattern=r"^[^@\s]+@[^@\s]+$")
    phone: str | None = Field(default=None, max_length=50)
    note: str | None = Field(default=None, max_length=1000)


class ContactIn(ContactFields):
    name: str = Field(min_length=1, max_length=200)


class ContactPatch(ContactFields):
    name: str | None = Field(default=None, min_length=1, max_length=200)


class OfferIn(BaseModel):
    """The whole offer. A field left out is empty."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    amount: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    pay_period: Period | None = None
    benefits: str | None = Field(default=None, max_length=5000)
    received_on: date | None = None
    respond_by: date | None = None
    start_on: date | None = None
    decision: Decision = "open"
    notes: str | None = Field(default=None, max_length=5000)


class InterviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    scheduled_at: datetime
    duration_minutes: int | None = Field(default=None, ge=5, le=1440)
    kind: InterviewKind = "video"
    location: str | None = Field(default=None, max_length=500)
    interviewer: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=20000)
    preparation: str | None = Field(default=None, max_length=20000)

    _tz = field_validator("scheduled_at")(_aware)


class InterviewPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    scheduled_at: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=5, le=1440)
    kind: InterviewKind | None = None
    location: str | None = Field(default=None, max_length=500)
    interviewer: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=20000)
    preparation: str | None = Field(default=None, max_length=20000)
    status: Literal["scheduled", "completed", "cancelled"] | None = None

    _tz = field_validator("scheduled_at")(_aware)


class ReminderIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    remind_at: datetime
    note: str | None = Field(default=None, max_length=200)

    _tz = field_validator("remind_at")(_aware)


class JobState(BaseModel):
    state: Literal["active", "aged_out", "undated", "expired", "removed", "merged"]
    job_status: str
    closed_reason: str | None
    closes_at: datetime | None
    duplicate_of_job_id: UUID | None


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    job_id: UUID | None
    company_name: str
    job_title: str
    application_url: str | None
    location: str | None
    source: str | None
    applied_on: date
    status: str
    #: False until the user says that they applied, also when they gave up before that.
    sent: bool = True
    status_changed_at: datetime
    first_response_at: datetime | None
    contact_name: str | None
    contact_email: str | None
    contact_phone: str | None
    recruiter_name: str | None
    notes: str | None
    next_follow_up_at: datetime | None
    follow_up_note: str | None
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None = None
    job_state: JobState | None = None
    next_interview_at: datetime | None = None
    #: Which imported resume and profile version were used (optional).
    resume_document_id: UUID | None = None
    resume_name: str | None = None
    profile_version: int | None = None


class InterviewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    application_id: UUID
    scheduled_at: datetime
    duration_minutes: int | None
    kind: str
    location: str | None
    interviewer: str | None
    notes: str | None
    preparation: str | None
    status: str
    created_at: datetime
    updated_at: datetime


class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    role: str | None
    email: str | None
    phone: str | None
    note: str | None


class OfferOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    amount: float | None
    currency: str | None
    pay_period: str | None
    #: For a year, when the amount is paid by the week, month or year. Never converted.
    amount_per_year: int | None = None
    benefits: str | None
    received_on: date | None
    respond_by: date | None
    start_on: date | None
    decision: Decision
    decided_on: date | None
    notes: str | None


class OfferListItem(OfferOut):
    application_id: UUID
    company_name: str
    job_title: str
    location: str | None
    application_status: str
    archived: bool


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: str
    from_status: str | None
    to_status: str | None
    details: dict[str, Any]
    via: str
    actor: Literal["you", "system"]
    created_at: datetime


class ReminderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: str
    interview_id: UUID | None
    remind_at: datetime
    deliver_at: datetime
    note: str | None
    status: str
    status_reason: str | None
    sent_at: datetime | None


class ApplicationDetail(ApplicationOut):
    interviews: list[InterviewOut]
    contacts: list[ContactOut]
    offer: OfferOut | None
    events: list[EventOut]
    reminders: list[ReminderOut]
    reminders_active: bool


class ApplicationPage(BaseModel):
    items: list[ApplicationOut]
    total: int
    counts: dict[str, int]
    #: How many more the same filters find in the archive (or outside it).
    elsewhere: int


class UpcomingInterview(InterviewOut):
    company_name: str
    job_title: str


class Overview(BaseModel):
    #: Archived ones included; ``by_status`` leaves them out.
    total: int
    archived: int
    by_status: dict[str, int]
    upcoming_interviews: list[UpcomingInterview]
    overdue_follow_ups: list[ApplicationOut]
    follow_ups_due_soon: list[ApplicationOut]
    recently_updated: list[ApplicationOut]


class Rate(BaseModel):
    value: float | None
    numerator: int
    denominator: int
    reason: str | None


class Analytics(BaseModel):
    range: dict[str, date | None]
    total: int
    by_status: dict[str, int]
    over_time: list[dict[str, Any]]
    interview_rate: Rate
    offer_rate: Rate
    response_rate: Rate
    average_days_to_response: float | None
    responses_measured: int
    upcoming_interviews: int
    outstanding_follow_ups: int
    definitions: dict[str, str]


class JobApplicationStatus(BaseModel):
    job_id: UUID
    application_id: UUID
    status: str


# --- helpers ---------------------------------------------------------------------------------


def _owned(db: DbDep, user_id: UUID, application_id: UUID) -> Application:
    try:
        return service.get_owned(db, user_id, application_id)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Application not found") from None


def _conflict(error: ApplicationError) -> JSONResponse:
    """409 in the API's usual ``{detail, code}`` shape, plus the existing
    application's id so the client can open it."""
    return JSONResponse(
        {
            "detail": str(error),
            "code": error.code,
            "existing_application_id": str(error.existing_id) if error.existing_id else None,
        },
        status_code=status.HTTP_409_CONFLICT,
    )


def _outs(db: DbDep, apps: list[Application], now: datetime) -> list[ApplicationOut]:
    states = service.job_states(db, [a.job_id for a in apps if a.job_id], now)
    nexts = (
        dict(
            db.execute(
                select(
                    ApplicationInterview.application_id, func.min(ApplicationInterview.scheduled_at)
                )
                .where(
                    ApplicationInterview.application_id.in_([a.id for a in apps]),
                    ApplicationInterview.status == "scheduled",
                    ApplicationInterview.scheduled_at >= now,
                )
                .group_by(ApplicationInterview.application_id)
            ).all()
        )
        if apps
        else {}
    )
    resume_ids = [a.resume_document_id for a in apps if a.resume_document_id]
    resume_names = (
        {
            rid: label or filename
            for rid, label, filename in db.execute(
                select(ResumeDocument.id, ResumeDocument.label, ResumeDocument.filename).where(
                    ResumeDocument.id.in_(resume_ids)
                )
            )
        }
        if resume_ids
        else {}
    )
    never_sent = service.never_sent_ids(db, [a.id for a in apps])
    out = []
    for a in apps:
        item = ApplicationOut.model_validate(a)
        item.sent = a.id not in never_sent
        if a.job_id and a.job_id in states:
            item.job_state = JobState(**states[a.job_id])
        if is_running(a):
            item.next_interview_at = nexts.get(a.id)
        if a.resume_document_id and a.resume_document_id in resume_names:
            item.resume_name = resume_names[a.resume_document_id]
        out.append(item)
    return out


def _offer(found: ApplicationOffer) -> OfferOut:
    out = OfferOut.model_validate(found)
    out.amount_per_year = details.per_year(found)
    return out


def _detail(db: DbDep, settings: SettingsDep, app: Application, now: datetime) -> ApplicationDetail:
    base = _outs(db, [app], now)[0]
    interviews = db.scalars(
        select(ApplicationInterview)
        .where(ApplicationInterview.application_id == app.id)
        .order_by(ApplicationInterview.scheduled_at)
    ).all()
    events = db.scalars(
        select(ApplicationEvent)
        .where(ApplicationEvent.application_id == app.id)
        .order_by(ApplicationEvent.seq.desc())
    ).all()
    reminders = db.scalars(
        select(ApplicationReminder)
        .where(ApplicationReminder.application_id == app.id)
        .order_by(ApplicationReminder.remind_at.desc())
        .limit(50)
    ).all()
    offer = details.offer(db, app)
    return ApplicationDetail(
        **base.model_dump(),
        contacts=[ContactOut.model_validate(c) for c in details.contacts(db, app)],
        offer=_offer(offer) if offer else None,
        interviews=[InterviewOut.model_validate(i) for i in interviews],
        events=[
            EventOut(
                id=e.id,
                kind=e.kind,
                from_status=e.from_status,
                to_status=e.to_status,
                details=e.details or {},
                via=e.via,
                actor="you" if e.actor_user_id == app.user_id else "system",
                created_at=e.created_at,
            )
            for e in events
        ],
        reminders=[ReminderOut.model_validate(r) for r in reminders],
        reminders_active=settings.application_reminders_enabled and settings.telegram_enabled,
    )


def _values(body: BaseModel) -> dict[str, Any]:
    values = body.model_dump(exclude_unset=True)
    if values.get("application_url") is not None:
        values["application_url"] = str(values["application_url"])
    return values


# --- routes ---------------------------------------------------------------------------------


@router.get("", response_model=ApplicationPage, summary="List applications")
def list_applications(
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    status_: Annotated[list[Status] | None, Query(alias="status")] = None,
    applied_from: date | None = None,
    applied_to: date | None = None,
    location: Annotated[str | None, Query(max_length=100)] = None,
    source: Annotated[str | None, Query(max_length=100)] = None,
    sort: Literal["updated", "applied", "company", "follow_up"] = "updated",
    archived: Annotated[bool, Query(description="The archive instead of the board")] = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> ApplicationPage:
    conditions: list[Any] = [Application.user_id == principal.user_id]
    if q and q.strip():
        conditions.append(service.search_condition(q))
    if applied_from:
        conditions.append(Application.applied_on >= applied_from)
    if applied_to:
        conditions.append(Application.applied_on <= applied_to)
    if location and location.strip():
        conditions.append(Application.location.ilike(f"%{location.strip()}%"))
    if source and source.strip():
        conditions.append(Application.source.ilike(f"%{source.strip()}%"))
    where = {
        False: Application.archived_at.is_(None),
        True: Application.archived_at.is_not(None),
    }
    others = [*conditions, where[not archived]]
    conditions.append(where[archived])
    counts = dict(
        db.execute(
            select(Application.status, func.count()).where(*conditions).group_by(Application.status)
        ).all()
    )
    if status_:
        conditions.append(Application.status.in_(status_))
        others.append(Application.status.in_(status_))
    order = {
        "updated": (Application.updated_at.desc(), Application.id.desc()),
        "applied": (Application.applied_on.desc(), Application.id.desc()),
        "company": (func.lower(Application.company_name), Application.id),
        "follow_up": (Application.next_follow_up_at.asc().nulls_last(), Application.id),
    }[sort]
    total = db.scalar(select(func.count()).select_from(Application).where(*conditions)) or 0
    apps = db.scalars(
        select(Application).where(*conditions).order_by(*order).limit(limit).offset(offset)
    ).all()
    elsewhere = db.scalar(select(func.count()).select_from(Application).where(*others)) or 0
    return ApplicationPage(
        items=_outs(db, list(apps), now), total=total, counts=counts, elsewhere=elsewhere
    )


@router.post(
    "",
    response_model=ApplicationDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Track an application (linked to a job, from a saved job, or manual)",
    responses={409: {"description": "Already tracked, or a similar manual application exists"}},
)
def create_application(
    body: ApplicationCreate,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    values = _values(body)
    job_id = values.pop("job_id", None)
    from_saved = values.pop("from_saved", False)
    confirm = values.pop("confirm_distinct", False)
    data = NewApplication(**values)
    try:
        if job_id is not None:
            job = db.get(Job, job_id)
            if job is None or (job.is_synthetic and not settings.fixture_sources_allowed):
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
            if from_saved:
                app = service.create_from_saved(db, settings, principal.user_id, job_id, data, now)
            else:
                app = service.create(db, settings, principal.user_id, data, now, job=job)
        else:
            if from_saved:
                raise HTTPException(422, "from_saved needs job_id")
            app = service.create(db, settings, principal.user_id, data, now, allow_similar=confirm)
    except ApplicationError as error:
        db.rollback()
        return _conflict(error)  # type: ignore[return-value]
    except LookupError:
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Saved job not found") from None
    except ValueError as error:
        db.rollback()
        raise HTTPException(422, str(error)) from None
    commit(db, settings)
    return _detail(db, settings, app, now)


def _interviews(rows: list[dict[str, Any]]) -> list[UpcomingInterview]:
    return [
        UpcomingInterview(
            **InterviewOut.model_validate(row["interview"]).model_dump(),
            company_name=row["company_name"],
            job_title=row["job_title"],
        )
        for row in rows
    ]


@router.get(
    "/interviews",
    response_model=list[UpcomingInterview],
    summary="Every interview still to come (at most 100), the next one first",
)
def get_interviews(principal: PrincipalDep, db: DbDep, now: NowDep) -> list[UpcomingInterview]:
    return _interviews(
        service.upcoming_interviews(db, principal.user_id, now, within=None, limit=100)
    )


class StartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: UUID


@router.post(
    "/start",
    response_model=JobApplicationStatus,
    summary="Track a job the user is about to apply to",
    description="Used when the user opens the original advert to apply, or makes documents for "
    "the job. An application that exists already is returned unchanged.",
)
def start_application(
    body: StartIn, principal: PrincipalDep, db: DbDep, now: NowDep, settings: SettingsDep
) -> JobApplicationStatus:
    job = db.get(Job, body.job_id)
    if job is None or (job.is_synthetic and not settings.fixture_sources_allowed):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    app_id = service.start(db, settings, principal.user_id, job, now)
    commit(db, settings)
    app = _owned(db, principal.user_id, app_id)
    return JobApplicationStatus(job_id=job.id, application_id=app.id, status=app.status)


@router.post(
    "/reviewed",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="The user is looking at their applications",
    description="No reminder to review them is sent for the rest of the day.",
)
def applications_reviewed(principal: PrincipalDep, db: DbDep, now: NowDep) -> Response:
    review.reviewed(db, principal.user_id, now)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/overview", response_model=Overview, summary="Workspace overview")
def get_overview(principal: PrincipalDep, db: DbDep, now: NowDep) -> Overview:
    data = service.overview(db, principal.user_id, now)
    return Overview(
        total=data["total"],
        archived=data["archived"],
        by_status=data["by_status"],
        upcoming_interviews=_interviews(data["upcoming_interviews"]),
        overdue_follow_ups=_outs(db, data["overdue_follow_ups"], now),
        follow_ups_due_soon=_outs(db, data["follow_ups_due_soon"], now),
        recently_updated=_outs(db, data["recently_updated"], now),
    )


@router.get("/analytics", response_model=Analytics, summary="Personal application analytics")
def get_analytics(
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    start: date | None = None,
    end: date | None = None,
) -> Analytics:
    if start and end and start > end:
        raise HTTPException(422, "start must not be after end")
    return Analytics(**service.analytics(db, principal.user_id, now, start, end))


@router.get(
    "/by-job",
    response_model=list[JobApplicationStatus],
    summary="Application status for the given jobs (for job cards)",
)
def by_job(
    principal: PrincipalDep,
    db: DbDep,
    job_id: Annotated[list[UUID], Query(max_length=100)],
) -> list[JobApplicationStatus]:
    found = service.status_for_jobs(db, principal.user_id, job_id)
    return [JobApplicationStatus(job_id=k, **v) for k, v in found.items()]


class CalendarItem(BaseModel):
    kind: Literal[
        "interview",
        "assessment",
        "follow_up",
        "reminder",
        "offer_deadline",
        "deadline",
        "saved_deadline",
    ]
    #: The moment, or only the day (``on``) when no time is known.
    at: datetime | None = None
    on: date | None = None
    application_id: UUID | None
    #: The job on SCREED, if there is one.
    job_id: UUID | None
    company_name: str
    job_title: str
    application_status: str | None = None
    #: The kind of interview.
    detail: str | None = None
    duration_minutes: int | None = None
    note: str | None = None
    done: bool = False


class Calendar(BaseModel):
    items: list[CalendarItem]


@router.get(
    "/calendar",
    response_model=Calendar,
    summary="Interviews, assessments, follow-ups, reminders and last days",
)
def get_calendar(principal: PrincipalDep, db: DbDep, start: datetime, end: datetime) -> Calendar:
    if start.tzinfo is None or end.tzinfo is None:
        raise HTTPException(422, "start and end need a time zone offset")
    if not timedelta(0) < end - start <= timedelta(days=62):
        raise HTTPException(422, "end must be after start, by at most 62 days")
    found = calendar.items(db, principal.user_id, start, end)
    return Calendar(items=[CalendarItem(**item) for item in found])


@router.get(
    "/offers",
    response_model=list[OfferListItem],
    summary="Every offer (at most 100), those still to answer first",
)
def get_offers(principal: PrincipalDep, db: DbDep) -> list[OfferListItem]:
    return [
        OfferListItem(
            **_offer(offer).model_dump(),
            application_id=app.id,
            company_name=app.company_name,
            job_title=app.job_title,
            location=app.location,
            application_status=app.status,
            archived=app.archived_at is not None,
        )
        for offer, app in details.offers(db, principal.user_id)
    ]


@router.get("/{application_id}", response_model=ApplicationDetail, summary="One application")
def get_application(
    application_id: UUID,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    return _detail(db, settings, _owned(db, principal.user_id, application_id), now)


@router.patch("/{application_id}", response_model=ApplicationDetail, summary="Update")
def update_application(
    application_id: UUID,
    body: ApplicationUpdate,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _owned(db, principal.user_id, application_id)
    values = _values(body)
    for required in ("company_name", "job_title", "applied_on", "status"):
        if required in values and values[required] is None:
            raise HTTPException(422, f"{required} cannot be empty")
    archived = values.pop("archived", None)
    service.update_application(db, settings, app, values, now, actor=principal.user_id)
    if archived is not None:
        details.set_archived(db, settings, app, archived, now, actor=principal.user_id)
    commit(db, settings)
    return _detail(db, settings, app, now)


@router.post(
    "/{application_id}/contacts",
    response_model=ApplicationDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Add someone at the employer",
    responses={409: {"description": "The application holds as many contacts as it can"}},
)
def add_contact(
    application_id: UUID,
    body: ContactIn,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _owned(db, principal.user_id, application_id)
    try:
        details.add_contact(db, app, body.model_dump(), now, actor=principal.user_id)
    except ApplicationError as error:
        db.rollback()
        return _conflict(error)  # type: ignore[return-value]
    commit(db, settings)
    return _detail(db, settings, app, now)


@router.patch(
    "/{application_id}/contacts/{contact_id}",
    response_model=ApplicationDetail,
    summary="Correct a contact",
)
def update_contact(
    application_id: UUID,
    contact_id: UUID,
    body: ContactPatch,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _owned(db, principal.user_id, application_id)
    values = body.model_dump(exclude_unset=True)
    if "name" in values and values["name"] is None:
        raise HTTPException(422, "name cannot be empty")
    try:
        details.update_contact(db, app, contact_id, values, now, actor=principal.user_id)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found") from None
    commit(db, settings)
    return _detail(db, settings, app, now)


@router.delete(
    "/{application_id}/contacts/{contact_id}",
    response_model=ApplicationDetail,
    summary="Remove a contact",
)
def remove_contact(
    application_id: UUID,
    contact_id: UUID,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _owned(db, principal.user_id, application_id)
    try:
        details.remove_contact(db, app, contact_id, now, actor=principal.user_id)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found") from None
    commit(db, settings)
    return _detail(db, settings, app, now)


@router.put(
    "/{application_id}/offer",
    response_model=ApplicationDetail,
    summary="Write down the offer and what you decided",
    description="Replaces the whole offer. The stage of the application does not change.",
)
def save_offer(
    application_id: UUID,
    body: OfferIn,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _owned(db, principal.user_id, application_id)
    try:
        details.save_offer(
            db, app, body.model_dump(), now, today=now.date(), actor=principal.user_id
        )
    except ValueError as error:
        db.rollback()
        raise HTTPException(422, str(error)) from None
    commit(db, settings)
    return _detail(db, settings, app, now)


@router.delete(
    "/{application_id}/offer", response_model=ApplicationDetail, summary="Remove the offer"
)
def remove_offer(
    application_id: UUID, principal: PrincipalDep, db: DbDep, now: NowDep, settings: SettingsDep
) -> ApplicationDetail:
    app = _owned(db, principal.user_id, application_id)
    try:
        details.remove_offer(db, app, now, actor=principal.user_id)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Offer not found") from None
    commit(db, settings)
    return _detail(db, settings, app, now)


class MaterialsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resume_document_id: UUID | None = None
    #: Record the profile version current now (false clears it).
    record_profile_version: bool = True


@router.put(
    "/{application_id}/materials",
    response_model=ApplicationDetail,
    summary="Record which resume and profile version were used for this application",
)
def set_materials(
    application_id: UUID,
    body: MaterialsIn,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _owned(db, principal.user_id, application_id)
    if body.resume_document_id is not None:
        document = db.get(ResumeDocument, body.resume_document_id)
        if document is None or document.user_id != principal.user_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Resume not found")
    profile = db.get(UserProfile, principal.user_id)
    version = (profile.version if profile else 1) if body.record_profile_version else None
    if (app.resume_document_id, app.profile_version) != (body.resume_document_id, version):
        app.resume_document_id = body.resume_document_id
        app.profile_version = version
        app.updated_at = now
        service.event(
            db,
            app,
            "materials_updated",
            now,
            actor=principal.user_id,
            via="web",
            resume=body.resume_document_id is not None,
            profile_version=version,
        )
    commit(db, settings)
    return _detail(db, settings, app, now)


@router.delete(
    "/{application_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete an application and its history, interviews and reminders",
)
def delete_application(
    application_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep
) -> Response:
    db.delete(_owned(db, principal.user_id, application_id))
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{application_id}/interviews",
    response_model=ApplicationDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Schedule an interview",
)
def add_interview(
    application_id: UUID,
    body: InterviewIn,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _owned(db, principal.user_id, application_id)
    service.add_interview(db, settings, app, body.model_dump(), now, actor=principal.user_id)
    commit(db, settings)
    return _detail(db, settings, app, now)


@router.patch(
    "/{application_id}/interviews/{interview_id}",
    response_model=ApplicationDetail,
    summary="Update, complete or cancel an interview",
)
def update_interview(
    application_id: UUID,
    interview_id: UUID,
    body: InterviewPatch,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _owned(db, principal.user_id, application_id)
    values = body.model_dump(exclude_unset=True)
    for required in ("scheduled_at", "kind", "status"):
        if required in values and values[required] is None:
            raise HTTPException(422, f"{required} cannot be empty")
    try:
        service.update_interview(
            db, settings, app, interview_id, values, now, actor=principal.user_id
        )
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Interview not found") from None
    commit(db, settings)
    return _detail(db, settings, app, now)


@router.post(
    "/{application_id}/reminders",
    response_model=ApplicationDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Add a custom reminder",
)
def add_reminder(
    application_id: UUID,
    body: ReminderIn,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _owned(db, principal.user_id, application_id)
    if body.remind_at <= now:
        raise HTTPException(422, "remind_at must be in the future")
    try:
        service.add_custom_reminder(
            db, settings, app, body.remind_at, body.note, now, actor=principal.user_id
        )
    except ApplicationError as error:
        db.rollback()
        return _conflict(error)  # type: ignore[return-value]
    commit(db, settings)
    return _detail(db, settings, app, now)


@router.delete(
    "/{application_id}/reminders/{reminder_id}",
    response_model=ApplicationDetail,
    summary="Cancel a pending reminder",
)
def cancel_reminder(
    application_id: UUID,
    reminder_id: UUID,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _owned(db, principal.user_id, application_id)
    try:
        service.cancel_reminder(db, app, reminder_id, now, actor=principal.user_id)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reminder not found") from None
    commit(db, settings)
    return _detail(db, settings, app, now)

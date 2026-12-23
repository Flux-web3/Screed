"""/v1/me/applications — the signed-in user's application workspace.

Every route derives the user from the session; an application, interview or
reminder is only ever looked up together with its owner's id, so another
user's record answers 404, never 403 (no existence oracle).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator
from sqlalchemy import func, select

from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit
from screed_api.applications import service
from screed_api.applications.service import ApplicationError, NewApplication
from screed_api.models import (
    Application,
    ApplicationEvent,
    ApplicationInterview,
    ApplicationReminder,
    Job,
    ResumeDocument,
    UserProfile,
)
from screed_api.models.application import (
    APPLICATION_STATUSES,
    INTERVIEW_KINDS,
    SUBMISSION_CHANNELS,
)

router = APIRouter(prefix="/v1/me/applications", tags=["applications"])

Status = Literal[
    "interested",
    "preparing",
    "applied",
    "assessment",
    "interview",
    "offer",
    "rejected",
    "withdrawn",
]
Channel = Literal[
    "company_site", "job_board", "email", "recruiter", "referral", "in_person", "other"
]
InterviewKind = Literal["phone", "video", "onsite", "technical", "assessment", "other"]
assert set(Status.__args__) == set(APPLICATION_STATUSES)  # type: ignore[attr-defined]
assert set(Channel.__args__) == set(SUBMISSION_CHANNELS)  # type: ignore[attr-defined]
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
    applied_on: date | None = Field(
        default=None,
        description="The day you applied. Today when a status needs one and it is empty.",
    )
    submission_channel: Channel | None = Field(
        default=None, description="How you applied. SCREED does not submit or verify applications."
    )
    confirmation_reference: str | None = Field(default=None, max_length=200)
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
        description="Create it even though there is a similar manual application, or an earlier "
        "attempt at this job that is closed or archived.",
    )


class ApplicationUpdate(_Fields):
    status: Status | None = None
    status_note: str | None = Field(
        default=None, max_length=500, description="A note kept with this status change."
    )
    occurred_at: datetime | None = Field(
        default=None, description="When the status changed, if that was before now."
    )

    _when = field_validator("occurred_at")(_aware)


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
    state: Literal["active", "expired", "removed", "merged"]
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
    applied_on: date | None
    submission_channel: str | None
    confirmation_reference: str | None
    status: str
    status_changed_at: datetime
    first_response_at: datetime | None
    contact_name: str | None
    contact_email: str | None
    contact_phone: str | None
    recruiter_name: str | None
    notes: str | None
    next_follow_up_at: datetime | None
    follow_up_note: str | None
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime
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


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: str
    from_status: str | None
    to_status: str | None
    details: dict[str, Any]
    via: str
    actor: Literal["you", "system"]
    note: str | None
    #: When it happened; the same as ``created_at`` unless the user said otherwise.
    occurred_at: datetime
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


class Attempt(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: str
    applied_on: date | None
    archived_at: datetime | None
    created_at: datetime


class ApplicationDetail(ApplicationOut):
    #: The user's other applications for the same job, latest first.
    other_attempts: list[Attempt]
    interviews: list[InterviewOut]
    events: list[EventOut]
    reminders: list[ReminderOut]
    reminders_active: bool


class ApplicationPage(BaseModel):
    items: list[ApplicationOut]
    total: int
    counts: dict[str, int]


class UpcomingInterview(InterviewOut):
    company_name: str
    job_title: str


class Overview(BaseModel):
    #: Applications in the pipeline; ``archived`` ones are counted apart.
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
    archived: bool


# --- helpers ---------------------------------------------------------------------------------


def _owned(db: DbDep, user_id: UUID, application_id: UUID) -> Application:
    try:
        return service.get_owned(db, user_id, application_id)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Application not found") from None


def _for_change(
    db: DbDep, user_id: UUID, application_id: UUID, *, archived_too: bool = False
) -> Application:
    try:
        return service.for_change(db, user_id, application_id, archived_too=archived_too)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Application not found") from None


def conflict(error: ApplicationError) -> JSONResponse:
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
    states = service.job_states(db, [a.job_id for a in apps if a.job_id])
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
    out = []
    for a in apps:
        item = ApplicationOut.model_validate(a)
        if a.job_id and a.job_id in states:
            item.job_state = JobState(**states[a.job_id])
        item.next_interview_at = nexts.get(a.id)
        if a.resume_document_id and a.resume_document_id in resume_names:
            item.resume_name = resume_names[a.resume_document_id]
        out.append(item)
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
    siblings = service.attempts(db, app.user_id, [app.job_id]) if app.job_id else {}
    return ApplicationDetail(
        **base.model_dump(),
        other_attempts=[
            Attempt.model_validate(a)
            for found in siblings.values()
            for a in found
            if a.id != app.id
        ],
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
                note=e.note,
                occurred_at=e.occurred_at or e.created_at,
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
    archived: Annotated[
        bool, Query(description="Only archived applications, instead of the pipeline.")
    ] = False,
    sort: Literal["updated", "applied", "company", "follow_up"] = "updated",
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> ApplicationPage:
    conditions: list[Any] = [
        Application.user_id == principal.user_id,
        Application.archived_at.is_not(None) if archived else Application.archived_at.is_(None),
    ]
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
    counts = dict(
        db.execute(
            select(Application.status, func.count()).where(*conditions).group_by(Application.status)
        ).all()
    )
    if status_:
        conditions.append(Application.status.in_(status_))
    order = {
        "updated": (Application.updated_at.desc(), Application.id.desc()),
        "applied": (Application.applied_on.desc().nulls_last(), Application.id.desc()),
        "company": (func.lower(Application.company_name), Application.id),
        "follow_up": (Application.next_follow_up_at.asc().nulls_last(), Application.id),
    }[sort]
    total = db.scalar(select(func.count()).select_from(Application).where(*conditions)) or 0
    apps = db.scalars(
        select(Application).where(*conditions).order_by(*order).limit(limit).offset(offset)
    ).all()
    return ApplicationPage(items=_outs(db, list(apps), now), total=total, counts=counts)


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
                app = service.create_from_saved(
                    db,
                    settings,
                    principal.user_id,
                    job_id,
                    data,
                    now,
                    allow_similar=confirm,
                    via=principal.via,
                )
            else:
                app = service.create(
                    db,
                    settings,
                    principal.user_id,
                    data,
                    now,
                    job=job,
                    allow_similar=confirm,
                    via=principal.via,
                )
        else:
            if from_saved:
                raise HTTPException(422, "from_saved needs job_id")
            app = service.create(
                db,
                settings,
                principal.user_id,
                data,
                now,
                allow_similar=confirm,
                via=principal.via,
            )
    except ApplicationError as error:
        db.rollback()
        return conflict(error)  # type: ignore[return-value]
    except LookupError:
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Saved job not found") from None
    except ValueError as error:
        db.rollback()
        raise HTTPException(422, str(error)) from None
    commit(db, settings)
    return _detail(db, settings, app, now)


@router.get("/overview", response_model=Overview, summary="Workspace overview")
def get_overview(principal: PrincipalDep, db: DbDep, now: NowDep) -> Overview:
    data = service.overview(db, principal.user_id, now)
    return Overview(
        total=data["total"],
        archived=data["archived"],
        by_status=data["by_status"],
        upcoming_interviews=[
            UpcomingInterview(
                **InterviewOut.model_validate(u["interview"]).model_dump(),
                company_name=u["company_name"],
                job_title=u["job_title"],
            )
            for u in data["upcoming_interviews"]
        ],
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
    app = _for_change(db, principal.user_id, application_id)
    values = _values(body)
    for required in ("company_name", "job_title", "status"):
        if required in values and values[required] is None:
            raise HTTPException(422, f"{required} cannot be empty")
    try:
        service.update_application(
            db, settings, app, values, now, actor=principal.user_id, via=principal.via
        )
    except ValueError as error:
        db.rollback()
        raise HTTPException(422, str(error)) from None
    commit(db, settings)
    return _detail(db, settings, app, now)


@router.post(
    "/{application_id}/archive",
    response_model=ApplicationDetail,
    summary="Set an application aside, keeping its history",
)
def archive_application(
    application_id: UUID, principal: PrincipalDep, db: DbDep, now: NowDep, settings: SettingsDep
) -> ApplicationDetail:
    return _set_archived(True, application_id, principal, db, now, settings)


@router.post(
    "/{application_id}/restore",
    response_model=ApplicationDetail,
    summary="Bring an archived application back",
    responses={409: {"description": "Another application for the same job is open"}},
)
def restore_application(
    application_id: UUID, principal: PrincipalDep, db: DbDep, now: NowDep, settings: SettingsDep
) -> ApplicationDetail:
    return _set_archived(False, application_id, principal, db, now, settings)


def _set_archived(
    archived: bool,
    application_id: UUID,
    principal: PrincipalDep,
    db: DbDep,
    now: datetime,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _for_change(db, principal.user_id, application_id, archived_too=True)
    service.set_archived(
        db, settings, app, archived, now, actor=principal.user_id, via=principal.via
    )
    commit(db, settings)
    return _detail(db, settings, app, now)


class FollowUpDone(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    outcome: Literal["sent", "dismissed"]
    channel: Literal["email", "phone", "message", "in_person", "other"] | None = None
    #: The next follow-up, if there should be one.
    next_follow_up_at: datetime | None = None
    follow_up_note: str | None = Field(default=None, max_length=200)

    _tz = field_validator("next_follow_up_at")(_aware)


@router.post(
    "/{application_id}/follow-up",
    response_model=ApplicationDetail,
    summary="Record that the due follow-up was sent or dismissed",
    responses={409: {"description": "No follow-up is set"}},
)
def finish_follow_up(
    application_id: UUID,
    body: FollowUpDone,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    """SCREED sends nothing to the employer; this records what the user did."""
    app = _for_change(db, principal.user_id, application_id)
    if body.next_follow_up_at is not None and body.next_follow_up_at <= now:
        raise HTTPException(422, "next_follow_up_at must be in the future")
    try:
        service.finish_follow_up(
            db,
            settings,
            app,
            body.outcome,
            now,
            actor=principal.user_id,
            channel=body.channel,
            next_at=body.next_follow_up_at,
            next_note=body.follow_up_note,
            via=principal.via,
        )
    except ApplicationError as error:
        db.rollback()
        return conflict(error)  # type: ignore[return-value]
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
    app = _for_change(db, principal.user_id, application_id)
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
            via=principal.via,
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
    app = _for_change(db, principal.user_id, application_id)
    service.add_interview(
        db, settings, app, body.model_dump(), now, actor=principal.user_id, via=principal.via
    )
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
    app = _for_change(db, principal.user_id, application_id)
    values = body.model_dump(exclude_unset=True)
    for required in ("scheduled_at", "kind", "status"):
        if required in values and values[required] is None:
            raise HTTPException(422, f"{required} cannot be empty")
    try:
        service.update_interview(
            db,
            settings,
            app,
            interview_id,
            values,
            now,
            actor=principal.user_id,
            via=principal.via,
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
    app = _for_change(db, principal.user_id, application_id)
    if body.remind_at <= now:
        raise HTTPException(422, "remind_at must be in the future")
    try:
        service.add_custom_reminder(
            db,
            settings,
            app,
            body.remind_at,
            body.note,
            now,
            actor=principal.user_id,
            via=principal.via,
        )
    except ApplicationError as error:
        db.rollback()
        return conflict(error)  # type: ignore[return-value]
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
    app = _for_change(db, principal.user_id, application_id)
    try:
        service.cancel_reminder(
            db, app, reminder_id, now, actor=principal.user_id, via=principal.via
        )
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reminder not found") from None
    commit(db, settings)
    return _detail(db, settings, app, now)

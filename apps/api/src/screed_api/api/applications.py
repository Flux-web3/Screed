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

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema
from sqlalchemy import func, select

from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit
from screed_api.applications import activity, analytics, calendar, follow_up, offers, service
from screed_api.applications.service import ApplicationError, NewApplication
from screed_api.captures import service as captures
from screed_api.models import (
    Application,
    ApplicationInterview,
    ApplicationOffer,
    ApplicationReminder,
    Job,
    ResumeDocument,
    UserProfile,
)
from screed_api.models.application import (
    ACTIVITY_KINDS,
    APPLICATION_STATUSES,
    CONTACT_ROLES,
    EMPLOYMENT_TYPES,
    EVENT_KINDS,
    INTERVIEW_KINDS,
    OFFER_STATUSES,
    PAY_PERIODS,
    SUBMISSION_CHANNELS,
    WORK_MODES,
)
from screed_api.notifications.service import wants_reminders
from screed_api.preferences import valid_timezone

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
ContactRole = Literal["recruiter", "hiring_manager", "interviewer", "referrer", "other"]
ActivityKind = Literal[
    "email",
    "message",
    "call",
    "meeting",
    "assessment_received",
    "assessment_started",
    "assessment_completed",
    "offer_received",
    "offer_negotiated",
    "offer_accepted",
    "offer_declined",
    "note",
]
WorkMode = Literal["remote", "hybrid", "on_site"]
EmploymentType = Literal[
    "full_time", "part_time", "contract", "temporary", "internship", "freelance"
]
SalaryPeriod = Literal["year", "month", "week", "day", "hour"]
OfferStatus = Literal["open", "negotiating", "accepted", "declined", "withdrawn"]
assert set(OfferStatus.__args__) == set(OFFER_STATUSES)  # type: ignore[attr-defined]
assert set(WorkMode.__args__) == set(WORK_MODES)  # type: ignore[attr-defined]
assert set(EmploymentType.__args__) == set(EMPLOYMENT_TYPES)  # type: ignore[attr-defined]
assert set(SalaryPeriod.__args__) == set(PAY_PERIODS)  # type: ignore[attr-defined]
assert set(ActivityKind.__args__) == set(ACTIVITY_KINDS)  # type: ignore[attr-defined]
assert set(ContactRole.__args__) == set(CONTACT_ROLES)  # type: ignore[attr-defined]
assert set(Status.__args__) == set(APPLICATION_STATUSES)  # type: ignore[attr-defined]
assert set(Channel.__args__) == set(SUBMISSION_CHANNELS)  # type: ignore[attr-defined]
assert set(InterviewKind.__args__) == set(INTERVIEW_KINDS)  # type: ignore[attr-defined]


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        raise ValueError("datetime must include a timezone offset")
    return value


class _ContactFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=320, pattern=r"^[^@\s]+@[^@\s]+$")
    phone: str | None = Field(default=None, max_length=50)
    note: str | None = Field(default=None, max_length=500)


class ContactIn(_ContactFields):
    role: ContactRole = "other"

    @model_validator(mode="after")
    def _reachable(self) -> ContactIn:
        if not (self.name or self.email or self.phone):
            raise ValueError("A contact needs a name, an email address or a phone number")
        return self


class ContactPatch(_ContactFields):
    role: ContactRole | None = None


class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    role: str
    name: str | None
    email: str | None
    phone: str | None
    note: str | None
    created_at: datetime
    updated_at: datetime


def _former_contacts(data: Any, into: str) -> Any:
    """Read the contact fields that the website before 0018 sends, as contacts.

    A deploy serves the API first, and a page opened earlier keeps its old code, so
    that website must still be able to save. It sends all four, empty ones as null.
    """
    names = ("contact_name", "contact_email", "contact_phone", "recruiter_name")
    if not isinstance(data, dict) or not any(name in data for name in names):
        return data
    data = dict(data)
    name, email, phone, recruiter = (data.pop(key, None) or None for key in names)
    found: list[dict[str, Any]] = []
    if name or email or phone:
        found.append({"role": "other", "name": name, "email": email, "phone": phone})
    if recruiter:
        found.append({"role": "recruiter", "name": recruiter})
    if found:
        data[into] = [*(data.get(into) or []), *found]
    return data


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
    deadline_on: date | None = Field(default=None, description="The last day to apply.")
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
    contacts: list[ContactIn] = Field(default_factory=list, max_length=10)
    confirm_distinct: bool = Field(
        default=False,
        description="Create it even though there is a similar manual application, or an earlier "
        "attempt at this job that is closed or archived, or one with the same link.",
    )

    @model_validator(mode="before")
    @classmethod
    def _old_website(cls, data: Any) -> Any:
        return _former_contacts(data, "contacts")


class ApplicationUpdate(_Fields):
    status: Status | None = None
    status_note: str | None = Field(
        default=None, max_length=500, description="A note kept with this status change."
    )
    occurred_at: datetime | None = Field(
        default=None, description="When the status changed, if that was before now."
    )

    follow_up_reason: str | None = Field(
        default=None, max_length=500, description="Why the follow-up date changed."
    )
    employer_reply_by: date | None = Field(
        default=None, description="The day the employer said they would answer by."
    )
    no_follow_up: bool | None = Field(
        default=None,
        description="true: they asked not to be contacted. false: contact is fine, whatever the "
        "posting says. null: nothing was said.",
    )

    #: Only from the website before 0018; not part of the contract.
    former_contacts: SkipJsonSchema[list[ContactIn]] = Field(default_factory=list, max_length=2)

    _when = field_validator("occurred_at")(_aware)

    @model_validator(mode="before")
    @classmethod
    def _old_website(cls, data: Any) -> Any:
        return _former_contacts(data, "former_contacts")


class _InterviewFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    duration_minutes: int | None = Field(default=None, ge=5, le=1440)
    location: str | None = Field(default=None, max_length=500)
    interviewer: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=20000)
    preparation: str | None = Field(default=None, max_length=20000)
    round: int | None = Field(default=None, ge=1, le=20)
    label: str | None = Field(default=None, max_length=80)
    timezone: str | None = Field(
        default=None,
        max_length=64,
        description="The time zone the employer gave. The moment itself is ``scheduled_at``.",
    )
    contact_id: UUID | None = None
    instructions: str | None = Field(default=None, max_length=5000)

    _zone = field_validator("timezone")(valid_timezone)


class InterviewIn(_InterviewFields):
    scheduled_at: datetime
    kind: InterviewKind = "video"

    _tz = field_validator("scheduled_at")(_aware)


class InterviewPatch(_InterviewFields):
    scheduled_at: datetime | None = None
    kind: InterviewKind | None = None
    status: Literal["scheduled", "completed", "cancelled"] | None = None
    reason: str | None = Field(
        default=None, max_length=500, description="Why it moved or was cancelled."
    )

    _tz = field_validator("scheduled_at")(_aware)


class InterviewReviewIn(BaseModel):
    """The user's own look back. Private to them."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    rating: int | None = Field(default=None, ge=1, le=5)
    went_well: str | None = Field(default=None, max_length=5000)
    to_improve: str | None = Field(default=None, max_length=5000)
    questions: str | None = Field(
        default=None, max_length=5000, description="What they asked, for the next round."
    )

    @model_validator(mode="after")
    def _something(self) -> InterviewReviewIn:
        if not any((self.rating, self.went_well, self.to_improve, self.questions)):
            raise ValueError("Write something about the interview")
        return self


class InterviewReviewOut(BaseModel):
    rating: int | None = None
    went_well: str | None = None
    to_improve: str | None = None
    questions: str | None = None
    reviewed_at: datetime


class OfferIn(BaseModel):
    """Only the given fields change. Everything is what the user was told."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    status: OfferStatus = "open"
    received_on: date | None = Field(default=None, description="Today, when first added.")
    respond_by: date | None = None
    amount: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    pay_period: SalaryPeriod | None = None
    extra_pay: str | None = Field(default=None, max_length=1000)
    benefits: str | None = Field(default=None, max_length=5000)
    location: str | None = Field(default=None, max_length=200)
    work_mode: WorkMode | None = None
    employment_type: EmploymentType | None = None
    start_on: date | None = None
    notes: str | None = Field(default=None, max_length=20000)


class OfferOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    status: str
    received_on: date | None
    respond_by: date | None
    amount: Decimal | None
    currency: str | None
    pay_period: str | None
    extra_pay: str | None
    benefits: str | None
    location: str | None
    work_mode: str | None
    employment_type: str | None
    start_on: date | None
    notes: str | None
    created_at: datetime
    updated_at: datetime
    #: The amount for a year, for pay by the year, month or week. Never converted to
    #: another currency.
    yearly: Decimal | None = None


class OfferItem(OfferOut):
    application_id: UUID
    company_name: str
    job_title: str
    application_status: str
    archived: bool


class DraftIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    subject: str = Field(default="", max_length=200)
    body: str = Field(min_length=1, max_length=5000)


class DraftOut(BaseModel):
    subject: str
    body: str
    updated_at: datetime


class ComposedMessage(BaseModel):
    """A starting point for the user to change and copy. SCREED does not send it."""

    purpose: Literal["application", "interview", "thank_you", "assessment", "again"]
    contact_id: UUID | None
    contact_name: str | None
    contact_email: str | None
    subject: str
    body: str
    #: The recorded facts the text uses, and what would make it better.
    based_on: list[str]
    missing: list[str]


class FollowUpEvidence(BaseModel):
    label: str
    source: Literal["you", "posting", "history", "guidance"]
    quote: str | None


class FollowUpSuggestion(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    rule: str
    on: date
    at: datetime
    due: bool
    reason: str
    #: General guidance, because the employer gave no answer time.
    general: bool
    evidence: list[FollowUpEvidence]


class SentFollowUp(BaseModel):
    event_id: UUID
    sent_at: datetime
    channel: str | None
    note: str | None
    #: The first sign of an answer recorded after it.
    answered_at: datetime | None
    answered_by: str | None


class FollowUpOut(BaseModel):
    state: Literal[
        "over",
        "not_sent",
        "blocked",
        "planned",
        "answer_offer",
        "waiting",
        "enough",
        "dismissed",
        "suggested",
    ]
    message: str
    warnings: list[str]
    suggestion: FollowUpSuggestion | None
    #: The posting's own words, if it says anything about contact or answers.
    posting_no_contact: str | None
    posting_answer_time: str | None
    sent: list[SentFollowUp]
    draft: DraftOut | None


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
    deadline_on: date | None
    notes: str | None
    next_follow_up_at: datetime | None
    follow_up_note: str | None
    employer_reply_by: date | None
    no_follow_up: bool | None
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
    round: int | None
    label: str | None
    timezone: str | None
    contact_id: UUID | None
    instructions: str | None
    review: InterviewReviewOut | None
    status: str
    created_at: datetime
    updated_at: datetime


class CorrectionOut(BaseModel):
    """One correction, with what the entry said afterwards."""

    via: str
    occurred_at: datetime
    note: str | None
    retracted: bool
    created_at: datetime


class EventOut(BaseModel):
    """One entry of the history as it now reads. ``original_*`` and ``corrections``
    keep what it said before."""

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
    contact_id: UUID | None
    correctable: bool
    #: The user took the entry back. It stays, marked, and counts for nothing.
    retracted: bool
    original_occurred_at: datetime | None
    original_note: str | None
    corrections: list[CorrectionOut]


class ActivityItem(EventOut):
    application_id: UUID
    company_name: str
    job_title: str


class ActivityPage(BaseModel):
    items: list[ActivityItem]
    total: int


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
    #: Telegram did not take it, or it came too late: it can be sent once more.
    undelivered: bool = False


class Attempt(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: str
    applied_on: date | None
    archived_at: datetime | None
    created_at: datetime


class VacancyFields(BaseModel):
    """The vacancy as the user reviewed it. Private to their application."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    description: str | None = Field(default=None, max_length=60_000)
    work_mode: WorkMode | None = None
    employment_type: EmploymentType | None = None
    salary_text: str | None = Field(default=None, max_length=200)
    salary_min: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    salary_max: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    salary_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    salary_period: SalaryPeriod | None = None
    responsibilities: list[Annotated[str, Field(min_length=1, max_length=500)]] | None = Field(
        default=None, max_length=20
    )
    requirements: list[Annotated[str, Field(min_length=1, max_length=500)]] | None = Field(
        default=None, max_length=20
    )
    preferred: list[Annotated[str, Field(min_length=1, max_length=500)]] | None = Field(
        default=None, max_length=20
    )
    skills: list[Annotated[str, Field(min_length=1, max_length=100)]] | None = Field(
        default=None, max_length=30
    )


class VacancyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    method: Literal["url", "text", "file", "image", "manual"]
    source_url: str | None
    description: str | None
    work_mode: str | None
    employment_type: str | None
    salary_text: str | None
    salary_min: Decimal | None
    salary_max: Decimal | None
    salary_currency: str | None
    salary_period: str | None
    responsibilities: list[str]
    requirements: list[str]
    preferred: list[str]
    skills: list[str]
    #: For each value: read from the text (with the confidence and the words read), or
    #: entered by the user (with the reading it replaced).
    provenance: dict[str, Any]
    #: Read from the text but not reviewed yet, for example after a quick save in chat.
    suggestions: dict[str, Any] = Field(default_factory=dict)
    confirmed_at: datetime | None
    updated_at: datetime


class ApplicationDetail(ApplicationOut):
    #: The user's other applications for the same job, latest first.
    other_attempts: list[Attempt]
    contacts: list[ContactOut]
    vacancy: VacancyOut | None
    interviews: list[InterviewOut]
    follow_up: FollowUpOut
    offer: OfferOut | None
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


class SuggestedFollowUp(FollowUpSuggestion):
    application_id: UUID
    company_name: str
    job_title: str


class UndeliveredReminder(ReminderOut):
    application_id: UUID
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
    #: Follow-ups SCREED suggests within a week; the user has set no date for them.
    suggested_follow_ups: list[SuggestedFollowUp]
    #: In the last two weeks, without a review.
    interviews_to_review: list[UpcomingInterview]
    offers_to_answer: list[OfferItem]
    undelivered_reminders: list[UndeliveredReminder]
    #: Not sent yet, with a last day to apply within two weeks.
    deadlines: list[ApplicationOut]
    recently_updated: list[ApplicationOut]


class Rate(BaseModel):
    value: float | None
    numerator: int
    denominator: int
    reason: str | None


class StageTime(BaseModel):
    stage: str
    #: None below the minimum sample.
    median_days: float | None
    #: Finished stays with a known beginning and end.
    measured: int
    there_now: int
    longest_now_days: int | None


class Breakdown(BaseModel):
    #: The source in the user's words, or a submission channel. None: not stated.
    name: str | None
    total: int
    response_rate: Rate
    interview_rate: Rate
    offer_rate: Rate


class FollowUpResults(BaseModel):
    #: Followed up on while no answer had come.
    applications: int
    answered: Rate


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
    time_in_stage: list[StageTime]
    by_source: list[Breakdown]
    #: Applications from sources beyond the ones listed.
    other_sources: int
    by_channel: list[Breakdown]
    follow_ups: FollowUpResults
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


def _event_out(entry: activity.Entry, user_id: UUID) -> EventOut:
    e = entry.event
    return EventOut(
        id=e.id,
        kind=e.kind,
        from_status=e.from_status,
        to_status=e.to_status,
        details=e.details or {},
        via=e.via,
        actor="you" if e.actor_user_id == user_id else "system",
        note=entry.note,
        occurred_at=entry.occurred_at,
        created_at=e.created_at,
        contact_id=entry.contact_id,
        correctable=e.kind in activity.CORRECTABLE,
        retracted=entry.retracted,
        original_occurred_at=(e.occurred_at or e.created_at) if entry.corrections else None,
        original_note=e.note if entry.corrections else None,
        corrections=[
            CorrectionOut(
                via=c.via,
                occurred_at=c.occurred_at or c.created_at,
                note=c.note,
                retracted=bool((c.details or {}).get("retracted")),
                created_at=c.created_at,
            )
            for c in entry.corrections
        ],
    )


def _reminder_out(reminder: ApplicationReminder) -> ReminderOut:
    out = ReminderOut.model_validate(reminder)
    return out.model_copy(update={"undelivered": service.undelivered(reminder)})


def _offer_out(offer: ApplicationOffer) -> OfferOut:
    return OfferOut.model_validate(offer).model_copy(update={"yearly": offers.yearly(offer)})


def _offer_item(offer: ApplicationOffer, app: Application) -> OfferItem:
    return OfferItem(
        **_offer_out(offer).model_dump(),
        application_id=app.id,
        company_name=app.company_name,
        job_title=app.job_title,
        application_status=app.status,
        archived=app.archived_at is not None,
    )


def _follow_up_out(
    db: DbDep, settings: SettingsDep, app: Application, now: datetime
) -> FollowUpOut:
    plan, facts = follow_up.for_application(db, settings, app, now)
    return FollowUpOut(
        state=plan.state,  # type: ignore[arg-type]
        message=plan.message,
        warnings=plan.warnings,
        suggestion=FollowUpSuggestion.model_validate(plan.suggestion) if plan.suggestion else None,
        posting_no_contact=facts.posting.no_contact,
        posting_answer_time=facts.posting.answer_quote,
        sent=[
            SentFollowUp(
                event_id=s.event_id,
                sent_at=s.at,
                channel=s.channel,
                note=s.note,
                answered_at=s.answer.occurred_at if s.answer else None,
                answered_by=s.answer.event.kind if s.answer else None,
            )
            for s in reversed(facts.sent)
        ],
        draft=DraftOut(**app.follow_up_draft) if app.follow_up_draft else None,
    )


def detail(db: DbDep, settings: SettingsDep, app: Application, now: datetime) -> ApplicationDetail:
    base = _outs(db, [app], now)[0]
    interviews = db.scalars(
        select(ApplicationInterview)
        .where(ApplicationInterview.application_id == app.id)
        .order_by(ApplicationInterview.scheduled_at)
    ).all()
    reminders = db.scalars(
        select(ApplicationReminder)
        .where(ApplicationReminder.application_id == app.id)
        .order_by(ApplicationReminder.remind_at.desc())
        .limit(50)
    ).all()
    vacancy = captures.for_application(db, app.id)
    offer = offers.get(db, app)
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
        follow_up=_follow_up_out(db, settings, app, now),
        offer=_offer_out(offer) if offer else None,
        contacts=[ContactOut.model_validate(c) for c in activity.contacts(db, app.id)],
        vacancy=VacancyOut.model_validate(vacancy).model_copy(
            update={"suggestions": captures.suggestions(vacancy)}
        )
        if vacancy
        else None,
        events=[_event_out(e, app.user_id) for e in activity.timeline(db, app)],
        reminders=[_reminder_out(r) for r in reminders],
        reminders_active=settings.application_reminders_enabled
        and settings.telegram_enabled
        and app.user_id in wants_reminders(db, [app.user_id]),
    )


def _values(body: BaseModel) -> dict[str, Any]:
    values = body.model_dump(exclude_unset=True)
    if values.get("application_url") is not None:
        values["application_url"] = str(values["application_url"])
    return values


# --- routes ---------------------------------------------------------------------------------


def _filters(
    principal: PrincipalDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    applied_from: date | None = None,
    applied_to: date | None = None,
    location: Annotated[str | None, Query(max_length=100)] = None,
    source: Annotated[str | None, Query(max_length=100)] = None,
    archived: Annotated[
        bool, Query(description="Only archived applications, instead of the pipeline.")
    ] = False,
) -> list[Any]:
    """Which of the user's own applications. The same for the list and the timeline."""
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
    return conditions


FilterDep = Annotated[list[Any], Depends(_filters)]
StatusFilter = Annotated[list[Status] | None, Query(alias="status")]


@router.get("", response_model=ApplicationPage, summary="List applications")
def list_applications(
    conditions: FilterDep,
    db: DbDep,
    now: NowDep,
    status_: StatusFilter = None,
    sort: Literal["updated", "applied", "company", "follow_up"] = "updated",
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> ApplicationPage:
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
    return detail(db, settings, app, now)


@router.get("/overview", response_model=Overview, summary="Workspace overview")
def get_overview(
    principal: PrincipalDep, db: DbDep, now: NowDep, settings: SettingsDep
) -> Overview:
    data = service.overview(db, principal.user_id, now)

    def named(rows: list[dict[str, Any]]) -> list[UpcomingInterview]:
        return [
            UpcomingInterview(
                **InterviewOut.model_validate(u["interview"]).model_dump(),
                company_name=u["company_name"],
                job_title=u["job_title"],
            )
            for u in rows
        ]

    return Overview(
        total=data["total"],
        archived=data["archived"],
        by_status=data["by_status"],
        upcoming_interviews=named(data["upcoming_interviews"]),
        interviews_to_review=named(data["interviews_to_review"]),
        suggested_follow_ups=[
            SuggestedFollowUp(
                **FollowUpSuggestion.model_validate(suggestion).model_dump(),
                application_id=app.id,
                company_name=app.company_name,
                job_title=app.job_title,
            )
            for app, suggestion in follow_up.suggestions(db, settings, principal.user_id, now)
        ],
        offers_to_answer=[_offer_item(o, a) for o, a in offers.to_answer(db, principal.user_id)],
        undelivered_reminders=[
            UndeliveredReminder(
                **_reminder_out(u["reminder"]).model_dump(),
                application_id=u["reminder"].application_id,
                company_name=u["company_name"],
                job_title=u["job_title"],
            )
            for u in data["undelivered_reminders"]
        ],
        overdue_follow_ups=_outs(db, data["overdue_follow_ups"], now),
        follow_ups_due_soon=_outs(db, data["follow_ups_due_soon"], now),
        deadlines=_outs(db, data["deadlines"], now),
        recently_updated=_outs(db, data["recently_updated"], now),
    )


@router.get("/analytics", response_model=Analytics, summary="Personal application analytics")
def get_analytics(
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
    start: date | None = None,
    end: date | None = None,
) -> Analytics:
    if start and end and start > end:
        raise HTTPException(422, "start must not be after end")
    return Analytics(**analytics.analytics(db, settings, principal.user_id, now, start, end))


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
        "deadline",
        "offer_deadline",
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
    summary="Interviews, assessments, follow-ups, reminders and last days to apply or answer",
)
def get_calendar(principal: PrincipalDep, db: DbDep, start: datetime, end: datetime) -> Calendar:
    if start.tzinfo is None or end.tzinfo is None:
        raise HTTPException(422, "start and end need a time zone offset")
    if not timedelta(0) < end - start <= timedelta(days=62):
        raise HTTPException(422, "end must be after start, by at most 62 days")
    found = calendar.items(db, principal.user_id, start, end)
    return Calendar(items=[CalendarItem(**item) for item in found])


@router.get(
    "/activity",
    response_model=ActivityPage,
    summary="The timeline of all applications, latest first",
)
def get_activity(
    conditions: FilterDep,
    principal: PrincipalDep,
    db: DbDep,
    status_: StatusFilter = None,
    kind: Annotated[list[str] | None, Query(max_length=len(EVENT_KINDS))] = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> ActivityPage:
    if any(k not in EVENT_KINDS for k in kind or []):
        raise HTTPException(422, "Unknown kind")
    if any(t is not None and t.tzinfo is None for t in (since, until)):
        raise HTTPException(422, "since and until need a time zone")
    if status_:
        conditions = [*conditions, Application.status.in_(status_)]
    found, total = activity.feed(
        db, conditions, kinds=kind, since=since, until=until, limit=limit, offset=offset
    )
    return ActivityPage(
        items=[
            ActivityItem(
                **_event_out(entry, principal.user_id).model_dump(),
                application_id=app.id,
                company_name=app.company_name,
                job_title=app.job_title,
            )
            for entry, app in found
        ],
        total=total,
    )


@router.get(
    "/offers", response_model=list[OfferItem], summary="All offers, to compare side by side"
)
def list_offers(principal: PrincipalDep, db: DbDep) -> list[OfferItem]:
    return [_offer_item(offer, app) for offer, app in offers.listing(db, principal.user_id)]


@router.get("/{application_id}", response_model=ApplicationDetail, summary="One application")
def get_application(
    application_id: UUID,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    return detail(db, settings, _owned(db, principal.user_id, application_id), now)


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
    values.pop("former_contacts", None)
    for required in ("company_name", "job_title", "status"):
        if required in values and values[required] is None:
            raise HTTPException(422, f"{required} cannot be empty")
    try:
        service.update_application(
            db, settings, app, values, now, actor=principal.user_id, via=principal.via
        )
        activity.add_missing_contacts(
            db, app, [c.model_dump() for c in body.former_contacts], now, via=principal.via
        )
    except ValueError as error:
        db.rollback()
        raise HTTPException(422, str(error)) from None
    commit(db, settings)
    return detail(db, settings, app, now)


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
    return detail(db, settings, app, now)


class FollowUpDone(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    outcome: Literal["sent", "dismissed"]
    channel: Literal["email", "phone", "message", "in_person", "other"] | None = None
    #: The next follow-up, if there should be one.
    next_follow_up_at: datetime | None = None
    follow_up_note: str | None = Field(default=None, max_length=200)
    sent_at: datetime | None = Field(default=None, description="When, if that was before now.")
    reason: str | None = Field(
        default=None, max_length=500, description="Why it was dismissed, or a note about it."
    )
    contact_id: UUID | None = None
    unplanned: bool = Field(
        default=False, description="Record one that was sent though no date was set for it."
    )

    _tz = field_validator("next_follow_up_at", "sent_at")(_aware)


@router.post(
    "/{application_id}/follow-up",
    response_model=ApplicationDetail,
    summary="Record that a follow-up was sent, or that the due one is dismissed",
    responses={409: {"description": "No follow-up is set, or it was just recorded"}},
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
            sent_at=body.sent_at,
            reason=body.reason,
            contact_id=body.contact_id,
            unplanned=body.unplanned,
            via=principal.via,
        )
    except ApplicationError as error:
        db.rollback()
        return conflict(error)  # type: ignore[return-value]
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found") from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    commit(db, settings)
    return detail(db, settings, app, now)


class DismissIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str | None = Field(default=None, max_length=500)


@router.post(
    "/{application_id}/follow-up/dismiss-suggestion",
    response_model=ApplicationDetail,
    summary="Put the suggested follow-up away until something new happens",
    responses={409: {"description": "There is no suggestion"}},
)
def dismiss_suggestion(
    application_id: UUID,
    body: DismissIn,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _for_change(db, principal.user_id, application_id)
    try:
        follow_up.dismiss(db, settings, app, now, note=body.reason, via=principal.via)
    except ApplicationError as error:
        db.rollback()
        return conflict(error)  # type: ignore[return-value]
    commit(db, settings)
    return detail(db, settings, app, now)


@router.get(
    "/{application_id}/follow-up/message",
    response_model=ComposedMessage,
    summary="A follow-up message from the recorded facts, to change and copy",
)
def compose_message(
    application_id: UUID,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
    purpose: Literal["application", "interview", "thank_you", "assessment", "again"] | None = None,
    contact_id: UUID | None = None,
) -> ComposedMessage:
    app = _owned(db, principal.user_id, application_id)
    try:
        message = follow_up.compose(db, settings, app, now, purpose=purpose, contact_id=contact_id)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found") from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    return ComposedMessage(**message)


@router.put(
    "/{application_id}/follow-up/draft",
    response_model=ApplicationDetail,
    summary="Keep the user's own version of the message",
)
def save_draft(
    application_id: UUID,
    body: DraftIn,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _for_change(db, principal.user_id, application_id)
    follow_up.save_draft(db, app, body.model_dump(), now, via=principal.via)
    commit(db, settings)
    return detail(db, settings, app, now)


@router.delete(
    "/{application_id}/follow-up/draft",
    response_model=ApplicationDetail,
    summary="Throw the saved message away",
)
def delete_draft(
    application_id: UUID, principal: PrincipalDep, db: DbDep, now: NowDep, settings: SettingsDep
) -> ApplicationDetail:
    app = _for_change(db, principal.user_id, application_id)
    follow_up.save_draft(db, app, None, now, via=principal.via)
    commit(db, settings)
    return detail(db, settings, app, now)


@router.put(
    "/{application_id}/offer",
    response_model=ApplicationDetail,
    summary="Add the offer, or change it",
    responses={409: {"description": "The application is closed"}},
)
def save_offer(
    application_id: UUID,
    body: OfferIn,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _for_change(db, principal.user_id, application_id)
    try:
        offers.save(db, settings, app, body.model_dump(exclude_unset=True), now, via=principal.via)
    except ApplicationError as error:
        db.rollback()
        return conflict(error)  # type: ignore[return-value]
    except ValueError as error:
        db.rollback()
        raise HTTPException(422, str(error)) from None
    commit(db, settings)
    return detail(db, settings, app, now)


@router.delete(
    "/{application_id}/offer",
    response_model=ApplicationDetail,
    summary="Delete the offer's details",
)
def delete_offer(
    application_id: UUID, principal: PrincipalDep, db: DbDep, now: NowDep, settings: SettingsDep
) -> ApplicationDetail:
    app = _for_change(db, principal.user_id, application_id)
    try:
        offers.remove(db, settings, app, now, via=principal.via)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Offer not found") from None
    commit(db, settings)
    return detail(db, settings, app, now)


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
    return detail(db, settings, app, now)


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
    try:
        service.add_interview(
            db, settings, app, body.model_dump(), now, actor=principal.user_id, via=principal.via
        )
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found") from None
    commit(db, settings)
    return detail(db, settings, app, now)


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
    reason = values.pop("reason", None)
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
            reason=reason,
            via=principal.via,
        )
    except LookupError as error:
        what = "Contact not found" if "contact" in str(error) else "Interview not found"
        raise HTTPException(status.HTTP_404_NOT_FOUND, what) from None
    commit(db, settings)
    return detail(db, settings, app, now)


@router.put(
    "/{application_id}/interviews/{interview_id}/review",
    response_model=ApplicationDetail,
    summary="Look back at an interview that is over",
    responses={409: {"description": "It has not taken place"}},
)
def review_interview(
    application_id: UUID,
    interview_id: UUID,
    body: InterviewReviewIn,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _for_change(db, principal.user_id, application_id)
    try:
        service.review_interview(
            db,
            settings,
            app,
            interview_id,
            body.model_dump(exclude_none=True),
            now,
            via=principal.via,
        )
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Interview not found") from None
    except ApplicationError as error:
        db.rollback()
        return conflict(error)  # type: ignore[return-value]
    commit(db, settings)
    return detail(db, settings, app, now)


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
    return detail(db, settings, app, now)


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
    return detail(db, settings, app, now)


@router.post(
    "/{application_id}/reminders/{reminder_id}/retry",
    response_model=ApplicationDetail,
    summary="Send a reminder that did not arrive once more",
    responses={409: {"description": "It did not fail, or Telegram cannot reach the user"}},
)
def retry_reminder(
    application_id: UUID,
    reminder_id: UUID,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _for_change(db, principal.user_id, application_id)
    try:
        service.retry_reminder(db, settings, app, reminder_id, now)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reminder not found") from None
    except ApplicationError as error:
        db.rollback()
        return conflict(error)  # type: ignore[return-value]
    commit(db, settings)
    return detail(db, settings, app, now)


# --- contacts, activity and corrections -------------------------------------------------------


@router.post(
    "/{application_id}/contacts",
    response_model=ApplicationDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Add a contact",
    responses={409: {"description": "Archived, or too many contacts"}},
)
def add_contact(
    application_id: UUID,
    body: ContactIn,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _for_change(db, principal.user_id, application_id)
    try:
        activity.add_contact(db, app, body.model_dump(), now, via=principal.via)
    except ApplicationError as error:
        db.rollback()
        return conflict(error)  # type: ignore[return-value]
    commit(db, settings)
    return detail(db, settings, app, now)


@router.patch(
    "/{application_id}/contacts/{contact_id}",
    response_model=ApplicationDetail,
    summary="Change a contact",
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
    app = _for_change(db, principal.user_id, application_id)
    values = body.model_dump(exclude_unset=True)
    if values.get("role", "") is None:
        raise HTTPException(422, "role cannot be empty")
    try:
        activity.update_contact(db, app, contact_id, values, now, via=principal.via)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found") from None
    except ValueError as error:
        db.rollback()
        raise HTTPException(422, str(error)) from None
    commit(db, settings)
    return detail(db, settings, app, now)


@router.delete(
    "/{application_id}/contacts/{contact_id}",
    response_model=ApplicationDetail,
    summary="Delete a contact and their details",
)
def remove_contact(
    application_id: UUID,
    contact_id: UUID,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _for_change(db, principal.user_id, application_id)
    try:
        activity.remove_contact(db, app, contact_id, now, via=principal.via)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found") from None
    commit(db, settings)
    return detail(db, settings, app, now)


class ActivityIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: ActivityKind
    occurred_at: datetime | None = Field(
        default=None, description="When it happened, if that was before now."
    )
    note: str | None = Field(default=None, max_length=500)
    direction: Literal["sent", "received"] | None = None
    contact_id: UUID | None = None
    interview_id: UUID | None = None
    document_id: UUID | None = None
    status: Status | None = Field(
        default=None, description="Also move the application to this status, in the same step."
    )
    reply_by: date | None = Field(
        default=None, description="The day they said they would answer by, if they did."
    )

    _tz = field_validator("occurred_at")(_aware)

    @model_validator(mode="after")
    def _fits(self) -> ActivityIn:
        if self.kind == "note" and not self.note:
            raise ValueError("Write the note")
        if self.direction and self.kind not in ("email", "message", "call"):
            raise ValueError("direction is for an email, a message or a call")
        return self


@router.post(
    "/{application_id}/activity",
    response_model=ApplicationDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Record something that happened outside SCREED",
)
def log_activity(
    application_id: UUID,
    body: ActivityIn,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    """The user's own report. SCREED does not contact the employer or confirm it."""
    app = _for_change(db, principal.user_id, application_id)
    values = body.model_dump()
    reply_by = values.pop("reply_by")
    try:
        activity.log_activity(
            db, settings, app, values.pop("kind"), now, via=principal.via, **values
        )
        if reply_by is not None:
            service.update_application(
                db,
                settings,
                app,
                {"employer_reply_by": reply_by},
                now,
                actor=principal.user_id,
                via=principal.via,
            )
    except LookupError:
        db.rollback()
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Contact, interview or document not found"
        ) from None
    except ValueError as error:
        db.rollback()
        raise HTTPException(422, str(error)) from None
    except ApplicationError as error:
        db.rollback()
        return conflict(error)  # type: ignore[return-value]
    commit(db, settings)
    return detail(db, settings, app, now)


class CorrectionIn(BaseModel):
    """What the entry should say. Only the given fields change."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    occurred_at: datetime | None = None
    note: str | None = Field(default=None, max_length=500)
    contact_id: UUID | None = None
    retracted: bool | None = Field(
        default=None, description="true takes the entry back, false brings it back."
    )

    _tz = field_validator("occurred_at")(_aware)


@router.post(
    "/{application_id}/events/{event_id}/correct",
    response_model=ApplicationDetail,
    summary="Correct a history entry, keeping what it said before",
    responses={409: {"description": "This entry cannot be corrected"}},
)
def correct_event(
    application_id: UUID,
    event_id: UUID,
    body: CorrectionIn,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _for_change(db, principal.user_id, application_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("retracted", False) is None:
        del changes["retracted"]
    try:
        activity.correct(db, app, event_id, changes, now, via=principal.via)
    except LookupError:
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Entry or contact not found") from None
    except ValueError as error:
        db.rollback()
        raise HTTPException(422, str(error)) from None
    except ApplicationError as error:
        db.rollback()
        return conflict(error)  # type: ignore[return-value]
    commit(db, settings)
    return detail(db, settings, app, now)


@router.patch(
    "/{application_id}/vacancy",
    response_model=ApplicationDetail,
    summary="Change the vacancy kept with this application",
)
def edit_vacancy(
    application_id: UUID,
    body: VacancyFields,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    app = _for_change(db, principal.user_id, application_id)
    try:
        captures.edit(db, app, body.model_dump(exclude_unset=True), now, via=principal.via)
    except ValueError as error:
        db.rollback()
        raise HTTPException(422, str(error)) from None
    commit(db, settings)
    return detail(db, settings, app, now)

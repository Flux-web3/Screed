"""A user's job applications: pipeline, history, contacts, interviews and reminders,
and the private copy of a vacancy they found outside SCREED.

Every row belongs to exactly one user (``user_id``, ``ON DELETE CASCADE``), so
deleting an account removes all application data and pending reminders.
Applications linked to a catalogue job keep working after the job closes: the
company, title and URL are copied at creation.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from screed_api.db.base import Base
from screed_api.db.types import JSONDocument, OptionalJSONDocument

#: Stages before anything was sent to the employer: such an application has no date.
UNSENT_STATUSES = ("interested", "preparing")
APPLICATION_STATUSES = (
    *UNSENT_STATUSES,
    "applied",
    "assessment",
    "interview",
    "offer",
    "rejected",
    "withdrawn",
)
#: Statuses after which reminders stop (the process is over for this application).
CLOSED_STATUSES = ("rejected", "withdrawn")
#: How the candidate says they applied. SCREED never submits or verifies it.
SUBMISSION_CHANNELS = (
    "company_site",
    "job_board",
    "email",
    "recruiter",
    "referral",
    "in_person",
    "other",
)
#: An assessment with a time or a due date is kept as an interview of that kind, so it
#: has the same reminder and place in the calendar.
INTERVIEW_KINDS = ("phone", "video", "onsite", "technical", "assessment", "other")
INTERVIEW_STATUSES = ("scheduled", "completed", "cancelled")
#: What a user can write into the history themselves: things that happened outside SCREED.
ACTIVITY_KINDS = (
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
)
CONTACT_ROLES = ("recruiter", "hiring_manager", "interviewer", "referrer", "other")
#: How the details of an outside vacancy reached SCREED.
CAPTURE_METHODS = ("url", "text", "file", "image", "manual")
EVENT_KINDS = (
    "created",
    "status_changed",
    "details_updated",
    "note_updated",
    "follow_up_set",
    "follow_up_cleared",
    "interview_scheduled",
    "interview_updated",
    "interview_completed",
    "interview_cancelled",
    "reminder_added",
    "reminder_cancelled",
    "materials_updated",
    "archived",
    "restored",
    *ACTIVITY_KINDS,
    "assessment_scheduled",
    "assessment_updated",
    "assessment_cancelled",
    "contact_added",
    "contact_updated",
    "contact_removed",
    "vacancy_updated",
    # A suggested follow-up the user does not want, and a message they wrote for one.
    "follow_up_dismissed",
    "follow_up_drafted",
    "interview_reviewed",
    "offer_updated",
    # Replaces the date, note or contact of an earlier entry, or takes it back.
    "correction",
)
REMINDER_KINDS = ("follow_up", "interview", "custom", "preparation", "deadline", "offer")
#: Reminders about one interview, and those an application has one of at a time.
INTERVIEW_REMINDER_KINDS = ("interview", "preparation")
OFFER_STATUSES = ("open", "negotiating", "accepted", "declined", "withdrawn")
#: Offers that still wait for the user's answer.
OPEN_OFFER_STATUSES = ("open", "negotiating")
WORK_MODES = ("remote", "hybrid", "on_site")
EMPLOYMENT_TYPES = (
    "full_time",
    "part_time",
    "contract",
    "temporary",
    "internship",
    "freelance",
)
PAY_PERIODS = ("year", "month", "week", "day", "hour")
REMINDER_STATUSES = (
    "pending",  # waiting for its delivery time
    "processing",  # leased by a worker
    "retrying",  # a temporary Telegram failure; due again at deliver_at
    "sent",
    "failed",  # permanent failure or attempts exhausted
    "cancelled",  # replaced, application closed/withdrawn, interview cancelled
    "expired",  # not deliverable within its window (e.g. worker was down)
)
ACTIVE_REMINDER_STATUSES = ("pending", "processing", "retrying")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _pk() -> Mapped[UUID]:
    return mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )


def _user() -> Mapped[UUID]:
    return mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (
        CheckConstraint(_in("status", APPLICATION_STATUSES), name="valid_status"),
        CheckConstraint(
            "applied_on IS NOT NULL OR " + _in("status", (*UNSENT_STATUSES, *CLOSED_STATUSES)),
            name="sent_has_date",
        ),
        CheckConstraint(
            "submission_channel IS NULL OR " + _in("submission_channel", SUBMISSION_CHANNELS),
            name="valid_channel",
        ),
        # One open attempt per user per linked vacancy; closed and archived ones stay.
        Index(
            "uq_applications_user_open_job",
            "user_id",
            "job_id",
            unique=True,
            postgresql_where=text(
                "job_id IS NOT NULL AND archived_at IS NULL "
                "AND status NOT IN ('rejected', 'withdrawn')"
            ),
        ),
        Index("ix_applications_user_updated", "user_id", "updated_at", "id"),
        Index(
            "ix_applications_resume_document",
            "resume_document_id",
            postgresql_where=text("resume_document_id IS NOT NULL"),
        ),
        Index("ix_applications_user_status", "user_id", "status"),
        Index("ix_applications_user_applied", "user_id", "applied_on"),
        Index(
            "ix_applications_follow_up",
            "user_id",
            "next_follow_up_at",
            postgresql_where=text("next_follow_up_at IS NOT NULL"),
        ),
        Index("ix_applications_job_id", "job_id"),
        Index(
            "ix_applications_deadline",
            "user_id",
            "deadline_on",
            postgresql_where=text("deadline_on IS NOT NULL"),
        ),
        # Manual duplicate detection (normalized company and title, same user).
        Index("ix_applications_user_dedupe", "user_id", "dedupe_key"),
    )

    id: Mapped[UUID] = _pk()
    user_id: Mapped[UUID] = _user()
    # RESTRICT like saved jobs: a job someone applied to is never deleted.
    job_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("jobs.id", ondelete="RESTRICT")
    )
    company_name: Mapped[str] = mapped_column(String(200), nullable=False)
    job_title: Mapped[str] = mapped_column(String(300), nullable=False)
    application_url: Mapped[str | None] = mapped_column(String(2048))
    location: Mapped[str | None] = mapped_column(String(200))
    #: Where the opportunity was found ("SCREED" for linked jobs, free text otherwise).
    source: Mapped[str | None] = mapped_column(String(100))
    #: The day the candidate applied. Empty until then.
    applied_on: Mapped[date | None] = mapped_column(Date)
    submission_channel: Mapped[str | None] = mapped_column(String(16))
    #: What the employer's site gave the candidate, as typed. Not verified.
    confirmation_reference: Mapped[str | None] = mapped_column(String(200))
    #: The last day to apply, when the vacancy or the user says so.
    deadline_on: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    status_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    #: First move away from "applied" other than withdrawing: the employer responded.
    first_response_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Whether the application ever reached the interview (or a later) stage.
    reached_interview: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false")
    )
    # Moved to ``application_contacts`` by 0018 and no longer read or written. The columns
    # stay so that the previous release still runs on this schema.
    contact_name: Mapped[str | None] = mapped_column(String(200))
    contact_email: Mapped[str | None] = mapped_column(String(320))
    contact_phone: Mapped[str | None] = mapped_column(String(50))
    recruiter_name: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)
    #: Which resume and profile version the candidate used (optional).
    resume_document_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("resume_documents.id", ondelete="SET NULL")
    )
    profile_version: Mapped[int | None] = mapped_column(Integer)
    next_follow_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    follow_up_note: Mapped[str | None] = mapped_column(String(500))
    #: The day the employer said they would answer by, as the user reports it.
    employer_reply_by: Mapped[date | None] = mapped_column(Date)
    #: Whether the employer asked not to be contacted. NULL: the user has not said, so
    #: what the posting says counts.
    no_follow_up: Mapped[bool | None] = mapped_column(Boolean)
    #: The user's own text for the next message: {subject, body, updated_at}.
    follow_up_draft: Mapped[dict[str, Any] | None] = mapped_column(OptionalJSONDocument)
    dedupe_key: Mapped[str] = mapped_column(String(520), nullable=False)
    #: Set aside by the user: kept with its history, out of the pipeline, read-only.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ApplicationContact(Base):
    """A person the user deals with on one application. Private like the application."""

    __tablename__ = "application_contacts"
    __table_args__ = (
        CheckConstraint(_in("role", CONTACT_ROLES), name="valid_role"),
        CheckConstraint(
            "name IS NOT NULL OR email IS NOT NULL OR phone IS NOT NULL", name="reachable"
        ),
        Index("ix_application_contacts_application", "application_id", "created_at"),
        Index("ix_application_contacts_user", "user_id"),
    )

    id: Mapped[UUID] = _pk()
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = _user()
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str | None] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(50))
    note: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CapturedVacancy(Base):
    """A vacancy a user brought to SCREED: a link, pasted text or a file.

    It belongs to that user only. It is never a row in ``jobs``, never searched, matched
    or shown to anyone else. Without ``application_id`` it is a draft waiting for the
    user's review, and is deleted after a week. ``proposals`` is what the rules read,
    with the words they read it from; ``provenance`` says, for each saved value, whether
    the user kept that reading, changed it or typed the value.
    """

    __tablename__ = "captured_vacancies"
    __table_args__ = (
        CheckConstraint(_in("method", CAPTURE_METHODS), name="valid_method"),
        CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max",
            name="salary_range",
        ),
        Index(
            "uq_captured_vacancies_application",
            "application_id",
            unique=True,
            postgresql_where=text("application_id IS NOT NULL"),
        ),
        Index("ix_captured_vacancies_user", "user_id", "created_at"),
        Index(
            "ix_captured_vacancies_drafts",
            "created_at",
            postgresql_where=text("application_id IS NULL"),
        ),
    )

    id: Mapped[UUID] = _pk()
    user_id: Mapped[UUID] = _user()
    application_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE")
    )
    method: Mapped[str] = mapped_column(String(8), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(2048))
    #: The posting's text. In a draft, as given; afterwards, as the user reviewed it.
    description: Mapped[str | None] = mapped_column(Text)
    work_mode: Mapped[str | None] = mapped_column(String(16))
    employment_type: Mapped[str | None] = mapped_column(String(16))
    #: The pay as the posting words it, and its parts where they are unambiguous.
    salary_text: Mapped[str | None] = mapped_column(String(200))
    salary_min: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    salary_max: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    salary_currency: Mapped[str | None] = mapped_column(String(3))
    salary_period: Mapped[str | None] = mapped_column(String(8))
    responsibilities: Mapped[list[str]] = mapped_column(JSONDocument, nullable=False, default=list)
    requirements: Mapped[list[str]] = mapped_column(JSONDocument, nullable=False, default=list)
    preferred: Mapped[list[str]] = mapped_column(JSONDocument, nullable=False, default=list)
    skills: Mapped[list[str]] = mapped_column(JSONDocument, nullable=False, default=list)
    proposals: Mapped[dict[str, Any]] = mapped_column(JSONDocument, nullable=False, default=dict)
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONDocument, nullable=False, default=dict)
    extractor_version: Mapped[str | None] = mapped_column(String(32))
    via: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'web'"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ApplicationEvent(Base):
    """Append-only history. ``details`` names changed fields and dates, never the
    text of the application's notes. ``note`` is what the user wrote about this one
    change; it is shown only in the signed-in app and in their export.

    A mistake is not edited away: a ``correction`` row names the entry it corrects and
    holds the whole corrected state (or ``details.retracted``). The first one stays."""

    __tablename__ = "application_events"
    __table_args__ = (
        CheckConstraint(_in("kind", EVENT_KINDS), name="valid_kind"),
        CheckConstraint(
            "(kind = 'correction') = (corrects_id IS NOT NULL)", name="correction_link"
        ),
        Index("ix_application_events_application", "application_id", "seq"),
        Index("ix_application_events_user", "user_id"),
        Index(
            "ix_application_events_corrects",
            "corrects_id",
            "seq",
            postgresql_where=text("corrects_id IS NOT NULL"),
        ),
        Index(
            "ix_application_events_contact",
            "contact_id",
            postgresql_where=text("contact_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = _pk()
    #: Insertion order (several events can share one timestamp).
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), nullable=False)
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = _user()
    #: Who made the change (today always the owner; kept for auditability).
    actor_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(16))
    to_status: Mapped[str | None] = mapped_column(String(16))
    details: Mapped[dict[str, Any]] = mapped_column(JSONDocument, nullable=False, default=dict)
    #: "web", "miniapp", "telegram" or "system".
    via: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'web'"))
    note: Mapped[str | None] = mapped_column(String(500))
    corrects_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("application_events.id", ondelete="CASCADE")
    )
    #: Who it was with. Deleting the contact removes their details everywhere.
    contact_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("application_contacts.id", ondelete="SET NULL")
    )
    #: When it happened, if the user gave another moment than when they recorded it.
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ApplicationInterview(Base):
    __tablename__ = "application_interviews"
    __table_args__ = (
        CheckConstraint(_in("kind", INTERVIEW_KINDS), name="valid_kind"),
        CheckConstraint(_in("status", INTERVIEW_STATUSES), name="valid_status"),
        CheckConstraint(
            "duration_minutes IS NULL OR duration_minutes BETWEEN 5 AND 1440",
            name="valid_duration",
        ),
        CheckConstraint("round IS NULL OR round BETWEEN 1 AND 20", name="valid_round"),
        Index("ix_application_interviews_application", "application_id", "scheduled_at"),
        Index("ix_application_interviews_user_upcoming", "user_id", "status", "scheduled_at"),
        Index(
            "ix_application_interviews_contact",
            "contact_id",
            postgresql_where=text("contact_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = _pk()
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = _user()
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_minutes: Mapped[int | None] = mapped_column(SmallInteger)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    #: Meeting address or video link, as entered by the user.
    location: Mapped[str | None] = mapped_column(String(500))
    interviewer: Mapped[str | None] = mapped_column(String(200))
    round: Mapped[int | None] = mapped_column(SmallInteger)
    #: What the round is about, in the user's words ("Panel", "Hiring manager").
    label: Mapped[str | None] = mapped_column(String(80))
    #: The time zone the employer named (IANA). ``scheduled_at`` is always the moment.
    timezone: Mapped[str | None] = mapped_column(String(64))
    contact_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("application_contacts.id", ondelete="SET NULL")
    )
    #: What the employer asked for: documents, a task, how to join.
    instructions: Mapped[str | None] = mapped_column(Text)
    #: The user's look back: {rating, went_well, to_improve, questions, reviewed_at}.
    review: Mapped[dict[str, Any] | None] = mapped_column(OptionalJSONDocument)
    notes: Mapped[str | None] = mapped_column(Text)
    preparation: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ApplicationOffer(Base):
    """The offer an application led to, as the user enters it. One per application: a
    better offer from the same employer changes this row, and the history says when.
    Pay and notes are private: they are never put in a message or a log."""

    __tablename__ = "application_offers"
    __table_args__ = (
        CheckConstraint(_in("status", OFFER_STATUSES), name="valid_status"),
        CheckConstraint(_in("pay_period", PAY_PERIODS), name="valid_pay_period"),
        CheckConstraint(_in("work_mode", WORK_MODES), name="valid_work_mode"),
        CheckConstraint(_in("employment_type", EMPLOYMENT_TYPES), name="valid_employment_type"),
        CheckConstraint("amount IS NULL OR amount >= 0", name="non_negative_amount"),
        CheckConstraint(
            "amount IS NULL OR (currency IS NOT NULL AND pay_period IS NOT NULL)",
            name="amount_has_unit",
        ),
        Index("uq_application_offers_application", "application_id", unique=True),
        Index("ix_application_offers_user", "user_id", "respond_by"),
    )

    id: Mapped[UUID] = _pk()
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = _user()
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    received_on: Mapped[date | None] = mapped_column(Date)
    #: The last day to answer.
    respond_by: Mapped[date | None] = mapped_column(Date)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    pay_period: Mapped[str | None] = mapped_column(String(8))
    #: Bonus, equity and other pay that is not the base amount.
    extra_pay: Mapped[str | None] = mapped_column(String(500))
    benefits: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(200))
    work_mode: Mapped[str | None] = mapped_column(String(16))
    employment_type: Mapped[str | None] = mapped_column(String(16))
    start_on: Mapped[date | None] = mapped_column(Date)
    #: Negotiation and anything else worth remembering.
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ApplicationReminder(Base):
    """A Telegram reminder. At most one active reminder of a kind per application
    (follow-up, last day to apply, offer) or per interview (interview, preparation);
    custom reminders are unique per application and time, so retries never duplicate one."""

    __tablename__ = "application_reminders"
    __table_args__ = (
        CheckConstraint(_in("kind", REMINDER_KINDS), name="valid_kind"),
        CheckConstraint(_in("status", REMINDER_STATUSES), name="valid_status"),
        CheckConstraint("attempt_count >= 0", name="non_negative_attempts"),
        CheckConstraint(
            "status <> 'processing' OR lease_expires_at IS NOT NULL", name="processing_has_lease"
        ),
        CheckConstraint(
            f"({_in('kind', INTERVIEW_REMINDER_KINDS)}) = (interview_id IS NOT NULL)",
            name="interview_link",
        ),
        Index(
            "uq_application_reminders_follow_up",
            "application_id",
            unique=True,
            postgresql_where=text(
                "kind = 'follow_up' AND status IN ('pending', 'processing', 'retrying')"
            ),
        ),
        Index(
            "uq_application_reminders_interview",
            "interview_id",
            unique=True,
            postgresql_where=text(
                "kind = 'interview' AND status IN ('pending', 'processing', 'retrying')"
            ),
        ),
        Index(
            "uq_application_reminders_preparation",
            "interview_id",
            unique=True,
            postgresql_where=text(
                "kind = 'preparation' AND status IN ('pending', 'processing', 'retrying')"
            ),
        ),
        Index(
            "uq_application_reminders_date",
            "application_id",
            "kind",
            unique=True,
            postgresql_where=text(
                "kind IN ('deadline', 'offer') AND status IN ('pending', 'processing', 'retrying')"
            ),
        ),
        Index(
            "uq_application_reminders_custom",
            "application_id",
            "remind_at",
            unique=True,
            postgresql_where=text("kind = 'custom'"),
        ),
        Index(
            "ix_application_reminders_due",
            "deliver_at",
            postgresql_where=text("status IN ('pending', 'retrying')"),
        ),
        Index(
            "ix_application_reminders_lease",
            "lease_expires_at",
            postgresql_where=text("status = 'processing'"),
        ),
        Index("ix_application_reminders_user", "user_id", "remind_at"),
    )

    id: Mapped[UUID] = _pk()
    user_id: Mapped[UUID] = _user()
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    interview_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("application_interviews.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    #: The moment the user asked to be reminded (what they see).
    remind_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    #: When the worker may send it: ``remind_at`` moved past quiet hours or a retry delay.
    deliver_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    note: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    status_reason: Mapped[str | None] = mapped_column(String(64))
    attempt_count: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default=text("0")
    )
    lease_owner: Mapped[str | None] = mapped_column(String(128))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: When the user asked to try a failed reminder again.
    retried_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Sanitized error code only (never message text or tokens).
    last_error_code: Mapped[str | None] = mapped_column(String(48))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

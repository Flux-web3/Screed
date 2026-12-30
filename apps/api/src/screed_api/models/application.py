"""A user's job applications: pipeline, history, interviews and reminders.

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
    CheckConstraint,
    ColumnElement,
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
    UniqueConstraint,
    and_,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from screed_api.db.base import Base
from screed_api.db.types import JSONDocument

APPLICATION_STATUSES = (
    "started",  # the advert was opened or documents were made; not confirmed as sent (D-170)
    "applied",
    "screening",  # a recruiter looks at it or makes the first call (D-179)
    "assessment",
    "interview",
    "offer",
    "rejected",
    "withdrawn",
)
#: Statuses after which reminders stop (the process is over for this application).
CLOSED_STATUSES = ("rejected", "withdrawn")
INTERVIEW_KINDS = ("phone", "video", "onsite", "technical", "assessment", "other")
INTERVIEW_STATUSES = ("scheduled", "completed", "cancelled")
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
    "unarchived",
    "contact_added",
    "contact_updated",
    "contact_removed",
    "offer_updated",
    "offer_removed",
)
PAY_PERIODS = ("hour", "day", "week", "month", "year")
OFFER_DECISIONS = ("open", "negotiating", "accepted", "declined", "lapsed")
REMINDER_KINDS = ("follow_up", "interview", "custom")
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
        # One application per user per linked vacancy.
        Index(
            "uq_applications_user_job",
            "user_id",
            "job_id",
            unique=True,
            postgresql_where=text("job_id IS NOT NULL"),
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
    applied_on: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    status_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    #: First move away from "applied" other than withdrawing: the employer responded.
    first_response_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Whether the application ever reached the interview (or a later) stage.
    reached_interview: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false")
    )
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
    dedupe_key: Mapped[str] = mapped_column(String(520), nullable=False)
    #: Put out of the way by the user, or by SCREED when an opened advert was never
    #: touched again. The stage stays what it was.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ApplicationEvent(Base):
    """Append-only history. ``details`` names changed fields and dates, never
    the text of notes (the user sees the current note on the application)."""

    __tablename__ = "application_events"
    __table_args__ = (
        CheckConstraint(_in("kind", EVENT_KINDS), name="valid_kind"),
        Index("ix_application_events_application", "application_id", "seq"),
        Index("ix_application_events_user", "user_id"),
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
        Index("ix_application_interviews_application", "application_id", "scheduled_at"),
        Index("ix_application_interviews_user_upcoming", "user_id", "status", "scheduled_at"),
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
    notes: Mapped[str | None] = mapped_column(Text)
    preparation: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ApplicationContact(Base):
    """Someone at the employer, beside the main contact kept on the application."""

    __tablename__ = "application_contacts"
    __table_args__ = (
        Index("ix_application_contacts_application", "application_id", "created_at"),
        Index("ix_application_contacts_user", "user_id"),
    )

    id: Mapped[UUID] = _pk()
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = _user()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[str | None] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(50))
    note: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ApplicationOffer(Base):
    """What the employer offered, as the user wrote it down, and what became of it."""

    __tablename__ = "application_offers"
    __table_args__ = (
        UniqueConstraint("application_id"),
        CheckConstraint(_in("decision", OFFER_DECISIONS), name="valid_decision"),
        CheckConstraint(
            f"pay_period IS NULL OR {_in('pay_period', PAY_PERIODS)}", name="valid_period"
        ),
        CheckConstraint(
            "amount IS NULL OR (amount > 0 AND currency IS NOT NULL AND pay_period IS NOT NULL)",
            name="whole_amount",
        ),
        Index("ix_application_offers_user", "user_id"),
    )

    id: Mapped[UUID] = _pk()
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = _user()
    amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    pay_period: Mapped[str | None] = mapped_column(String(8))
    benefits: Mapped[str | None] = mapped_column(Text)
    received_on: Mapped[date | None] = mapped_column(Date)
    respond_by: Mapped[date | None] = mapped_column(Date)
    start_on: Mapped[date | None] = mapped_column(Date)
    decision: Mapped[str] = mapped_column(
        String(12), nullable=False, default="open", server_default=text("'open'")
    )
    decided_on: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ApplicationReminder(Base):
    """A Telegram reminder. At most one active follow-up reminder per
    application and one active reminder per interview; custom reminders are
    unique per application and time, so retries never duplicate a reminder."""

    __tablename__ = "application_reminders"
    __table_args__ = (
        CheckConstraint(_in("kind", REMINDER_KINDS), name="valid_kind"),
        CheckConstraint(_in("status", REMINDER_STATUSES), name="valid_status"),
        CheckConstraint("attempt_count >= 0", name="non_negative_attempts"),
        CheckConstraint(
            "status <> 'processing' OR lease_expires_at IS NOT NULL", name="processing_has_lease"
        ),
        CheckConstraint("(kind = 'interview') = (interview_id IS NOT NULL)", name="interview_link"),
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
    #: Sanitized error code only (never message text or tokens).
    last_error_code: Mapped[str | None] = mapped_column(String(48))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


def running() -> ColumnElement[bool]:
    """SQL condition on ``Application``: neither closed nor archived. Only these have
    follow-ups, interviews to come and reminders."""
    return and_(Application.status.not_in(CLOSED_STATUSES), Application.archived_at.is_(None))


def is_running(app: Application) -> bool:
    return app.status not in CLOSED_STATUSES and app.archived_at is None

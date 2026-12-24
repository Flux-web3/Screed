"""Interview preparation: plans, checklist tasks, question bank, STAR answers
and text-based practice sessions.

Everything is private to its owner (``user_id`` with ON DELETE CASCADE). A plan
keeps a snapshot of the job requirements and the profile/resume version it was
prepared against, so it stays meaningful if the listing closes or the profile
changes. Questions are produced by deterministic rules (``source = 'rules'``)
or written by the user (``source = 'user'``); nothing here is AI-generated.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from screed_api.db.base import Base
from screed_api.db.types import JSONDocument
from screed_api.models.candidate import _in, _pk, _stamp, _user

PLAN_STATUSES = ("active", "archived")
QUESTION_CATEGORIES = ("behavioural", "technical", "situational", "collaboration", "experience")
QUESTION_SOURCES = ("rules", "user")
TASK_SOURCES = ("suggested", "user")
TASK_PRIORITIES = ("high", "normal", "low")
#: What the user found out, a point to make, and a question to ask the employer.
NOTE_KINDS = ("research", "talking_point", "ask")
SESSION_STATUSES = ("in_progress", "completed")
SESSION_CATEGORIES = ("mixed", *QUESTION_CATEGORIES)


def _fk(table: str, ondelete: str = "SET NULL") -> Mapped[UUID | None]:
    return mapped_column(Uuid(as_uuid=True), ForeignKey(f"{table}.id", ondelete=ondelete))


def _json_list() -> Mapped[list[Any]]:
    return mapped_column(JSONDocument, nullable=False, default=list, server_default=text("'[]'"))


class PrepPlan(Base):
    __tablename__ = "prep_plans"
    __table_args__ = (
        CheckConstraint(_in("status", PLAN_STATUSES), name="valid_status"),
        Index("ix_prep_plans_user", "user_id", "updated_at"),
        Index("ix_prep_plans_application", "application_id"),
        Index("ix_prep_plans_interview", "interview_id"),
    )

    id: Mapped[UUID] = _pk()
    user_id: Mapped[UUID] = _user()
    job_id: Mapped[UUID | None] = _fk("jobs")
    application_id: Mapped[UUID | None] = _fk("applications")
    interview_id: Mapped[UUID | None] = _fk("application_interviews")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    #: Snapshot of the listing when the plan was made (or refreshed).
    job_title: Mapped[str] = mapped_column(String(300), nullable=False)
    company_name: Mapped[str | None] = mapped_column(String(300))
    #: {responsibilities, required, preferred, skills, captured_at}
    requirements: Mapped[dict[str, Any]] = mapped_column(
        JSONDocument, nullable=False, default=dict, server_default=text("'{}'")
    )
    profile_version: Mapped[int | None] = mapped_column(Integer)
    resume_document_id: Mapped[UUID | None] = _fk("resume_documents")
    #: Private free-text notes.
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = _stamp()
    updated_at: Mapped[datetime] = _stamp()


class PrepTask(Base):
    __tablename__ = "prep_tasks"
    __table_args__ = (
        CheckConstraint(_in("source", TASK_SOURCES), name="valid_source"),
        CheckConstraint(_in("priority", TASK_PRIORITIES), name="valid_priority"),
        Index("ix_prep_tasks_plan", "plan_id", "position"),
    )

    id: Mapped[UUID] = _pk()
    plan_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("prep_plans.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = _user()
    label: Mapped[str] = mapped_column(String(300), nullable=False)
    done: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    source: Mapped[str] = mapped_column(String(12), nullable=False, default="user")
    priority: Mapped[str] = mapped_column(
        String(8), nullable=False, default="normal", server_default=text("'normal'")
    )
    created_at: Mapped[datetime] = _stamp()
    updated_at: Mapped[datetime] = _stamp()


class PrepNote(Base):
    """Research, a talking point or a question for the employer. Research always says
    where it was found and when: SCREED does not look anything up or vouch for it."""

    __tablename__ = "prep_notes"
    __table_args__ = (
        CheckConstraint(_in("kind", NOTE_KINDS), name="valid_kind"),
        CheckConstraint(_in("source", QUESTION_SOURCES), name="valid_source"),
        CheckConstraint(
            "kind <> 'research' OR (found_on IS NOT NULL AND "
            "(source_url IS NOT NULL OR source_name IS NOT NULL))",
            name="research_has_source",
        ),
        Index("ix_prep_notes_plan", "plan_id", "kind", "created_at"),
        Index("ix_prep_notes_user", "user_id"),
    )

    id: Mapped[UUID] = _pk()
    plan_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("prep_plans.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = _user()
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    text: Mapped[str] = mapped_column(String(2000), nullable=False)
    source_name: Mapped[str | None] = mapped_column(String(200))
    source_url: Mapped[str | None] = mapped_column(String(2048))
    found_on: Mapped[date | None] = mapped_column(Date)
    #: "rules" when the user kept a suggestion, with what it was built from.
    source: Mapped[str] = mapped_column(String(8), nullable=False, default="user")
    evidence: Mapped[list[Any]] = _json_list()
    created_at: Mapped[datetime] = _stamp()
    updated_at: Mapped[datetime] = _stamp()


class PrepQuestion(Base):
    __tablename__ = "prep_questions"
    __table_args__ = (
        CheckConstraint(_in("category", QUESTION_CATEGORIES), name="valid_category"),
        CheckConstraint(_in("source", QUESTION_SOURCES), name="valid_source"),
        Index("ix_prep_questions_plan", "plan_id", "category", "position"),
    )

    id: Mapped[UUID] = _pk()
    plan_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("prep_plans.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = _user()
    category: Mapped[str] = mapped_column(String(16), nullable=False)
    text: Mapped[str] = mapped_column(String(600), nullable=False)
    competency: Mapped[str] = mapped_column(String(80), nullable=False)
    #: Why the question is relevant, in plain words.
    rationale: Mapped[str] = mapped_column(String(600), nullable=False, default="")
    #: [{kind: job_skill|responsibility|qualification|experience|project|skill, label, id?}]
    evidence: Mapped[list[dict[str, Any]]] = _json_list()
    source: Mapped[str] = mapped_column(String(8), nullable=False)
    #: The rule that produced it (``rules`` questions only).
    rule: Mapped[str | None] = mapped_column(String(48))
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    answer_id: Mapped[UUID | None] = _fk("star_answers")
    created_at: Mapped[datetime] = _stamp()


class StarAnswer(Base):
    """A STAR answer in the user's library. ``plan_id`` set means a job-specific
    version; ``base_answer_id`` names the library answer it was adapted from."""

    __tablename__ = "star_answers"
    __table_args__ = (Index("ix_star_answers_user", "user_id", "updated_at"),)

    id: Mapped[UUID] = _pk()
    user_id: Mapped[UUID] = _user()
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    situation: Mapped[str | None] = mapped_column(Text)
    task: Mapped[str | None] = mapped_column(Text)
    action: Mapped[str | None] = mapped_column(Text)
    result: Mapped[str | None] = mapped_column(Text)
    competencies: Mapped[list[str]] = _json_list()
    #: [{kind: experience|project|skill, id, label}]
    links: Mapped[list[dict[str, Any]]] = _json_list()
    plan_id: Mapped[UUID | None] = _fk("prep_plans")
    base_answer_id: Mapped[UUID | None] = _fk("star_answers")
    created_at: Mapped[datetime] = _stamp()
    updated_at: Mapped[datetime] = _stamp()


class PracticeSession(Base):
    __tablename__ = "practice_sessions"
    __table_args__ = (
        CheckConstraint(_in("status", SESSION_STATUSES), name="valid_status"),
        CheckConstraint(_in("category", SESSION_CATEGORIES), name="valid_category"),
        Index("ix_practice_sessions_user", "user_id", "created_at"),
    )

    id: Mapped[UUID] = _pk()
    user_id: Mapped[UUID] = _user()
    plan_id: Mapped[UUID | None] = _fk("prep_plans")
    #: Snapshot of the plan title (the plan may be deleted later).
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="in_progress")
    created_at: Mapped[datetime] = _stamp()
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PracticeResponse(Base):
    __tablename__ = "practice_responses"
    __table_args__ = (Index("ix_practice_responses_session", "session_id", "position"),)

    id: Mapped[UUID] = _pk()
    session_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("practice_sessions.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = _user()
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    question_id: Mapped[UUID | None] = _fk("prep_questions")
    #: Snapshots, so history survives edits or deletion of the question.
    question_text: Mapped[str] = mapped_column(String(600), nullable=False)
    category: Mapped[str] = mapped_column(String(16), nullable=False)
    competency: Mapped[str] = mapped_column(String(80), nullable=False)
    response: Mapped[str | None] = mapped_column(Text)
    #: {criterion: 1..4} chosen by the user against the published rubric.
    self_scores: Mapped[dict[str, int]] = mapped_column(
        JSONDocument, nullable=False, default=dict, server_default=text("'{}'")
    )
    #: Rule-based coaching notes computed when the response was saved.
    feedback: Mapped[list[dict[str, Any]]] = _json_list()
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PrepEvent(Base):
    """Audit trail: what happened to which record, never the content."""

    __tablename__ = "prep_events"
    __table_args__ = (Index("ix_prep_events_user", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[UUID] = _user()
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    entity: Mapped[str] = mapped_column(String(24), nullable=False)
    entity_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    fields: Mapped[list[str]] = _json_list()
    via: Mapped[str] = mapped_column(String(12), nullable=False, default="web")
    created_at: Mapped[datetime] = _stamp()

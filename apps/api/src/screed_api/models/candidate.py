"""Candidate profile: structured experience, education, skills with evidence,
resume imports and their review items.

Everything is private to its owner (``user_id`` with ON DELETE CASCADE).
Resume files are never stored: only a content hash (duplicate detection),
basic file facts and the extracted items awaiting the user's review.
``source`` says where a record came from (``manual`` or ``resume``);
records from a resume exist only after the user accepted the extracted item.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from screed_api.db.base import Base
from screed_api.db.types import JSONDocument

RECORD_SOURCES = ("manual", "resume")
LANGUAGE_LEVELS = ("basic", "conversational", "professional", "native")
SKILL_LEVELS = ("beginner", "intermediate", "advanced", "expert")
SKILL_VERIFICATION = ("confirmed", "unconfirmed")
RESUME_STATUSES = ("parsed", "failed", "reviewed")
EXTRACTION_SECTIONS = (
    "contact",
    "headline",
    "summary",
    "experience",
    "education",
    "certification",
    "project",
    "skill",
    "language",
)
EXTRACTION_DECISIONS = ("pending", "accepted", "rejected")
AVAILABILITY = ("immediately", "two_weeks", "one_month", "three_months", "not_looking")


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


def _resume() -> Mapped[UUID | None]:
    # SET NULL: deleting a resume keeps records the user accepted, unless the
    # user asks to remove them too (done explicitly by the service).
    return mapped_column(Uuid(as_uuid=True), ForeignKey("resume_documents.id", ondelete="SET NULL"))


def _stamp() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False)


class ResumeDocument(Base):
    __tablename__ = "resume_documents"
    __table_args__ = (
        CheckConstraint(_in("status", RESUME_STATUSES), name="valid_status"),
        CheckConstraint("size_bytes > 0", name="positive_size"),
        UniqueConstraint("user_id", "content_sha256", name="uq_resume_documents_user_content"),
        Index("ix_resume_documents_user", "user_id", "created_at"),
        Index("ix_resume_documents_user_text", "user_id", "text_sha256"),
    )

    id: Mapped[UUID] = _pk()
    user_id: Mapped[UUID] = _user()
    filename: Mapped[str] = mapped_column(String(200), nullable=False)
    file_type: Mapped[str] = mapped_column(String(8), nullable=False)  # pdf | docx
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    #: Hash of the normalized extracted text: the same resume saved again.
    text_sha256: Mapped[str | None] = mapped_column(String(64))
    page_count: Mapped[int | None] = mapped_column(SmallInteger)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(40))
    parser_version: Mapped[str] = mapped_column(String(40), nullable=False)
    #: Codes only (e.g. ``no_experience_entries``), never document text.
    warnings: Mapped[list[str]] = mapped_column(
        JSONDocument, nullable=False, default=list, server_default=text("'[]'")
    )
    label: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = _stamp()
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ResumeExtraction(Base):
    """One extracted item awaiting (or past) the user's decision."""

    __tablename__ = "resume_extractions"
    __table_args__ = (
        CheckConstraint(_in("section", EXTRACTION_SECTIONS), name="valid_section"),
        CheckConstraint(_in("decision", EXTRACTION_DECISIONS), name="valid_decision"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="valid_confidence"),
        Index("ix_resume_extractions_resume", "resume_id", "position"),
        Index(
            "ix_resume_extractions_user_pending",
            "user_id",
            postgresql_where=text("decision = 'pending'"),
        ),
    )

    id: Mapped[UUID] = _pk()
    resume_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("resume_documents.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = _user()
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    section: Mapped[str] = mapped_column(String(16), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONDocument, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    #: Which rule found it and the line it came from (attribution).
    rule: Mapped[str] = mapped_column(String(40), nullable=False)
    source_excerpt: Mapped[str | None] = mapped_column(String(300))
    decision: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    applied_record_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProfileExperience(Base):
    __tablename__ = "profile_experiences"
    __table_args__ = (
        CheckConstraint(_in("source", RECORD_SOURCES), name="valid_source"),
        CheckConstraint(
            "end_date IS NULL OR start_date IS NULL OR end_date >= start_date",
            name="valid_dates",
        ),
        Index("ix_profile_experiences_user", "user_id", "start_date"),
    )

    id: Mapped[UUID] = _pk()
    user_id: Mapped[UUID] = _user()
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    company: Mapped[str | None] = mapped_column(String(200))
    location: Mapped[str | None] = mapped_column(String(200))
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    is_current: Mapped[bool] = mapped_column(nullable=False, default=False)
    description: Mapped[str | None] = mapped_column(Text)
    achievements: Mapped[list[str]] = mapped_column(
        JSONDocument, nullable=False, default=list, server_default=text("'[]'")
    )
    source: Mapped[str] = mapped_column(String(8), nullable=False, default="manual")
    resume_id: Mapped[UUID | None] = _resume()
    created_at: Mapped[datetime] = _stamp()
    updated_at: Mapped[datetime] = _stamp()


class ProfileEducation(Base):
    __tablename__ = "profile_education"
    __table_args__ = (
        CheckConstraint(_in("source", RECORD_SOURCES), name="valid_source"),
        Index("ix_profile_education_user", "user_id"),
    )

    id: Mapped[UUID] = _pk()
    user_id: Mapped[UUID] = _user()
    institution: Mapped[str] = mapped_column(String(200), nullable=False)
    qualification: Mapped[str | None] = mapped_column(String(200))
    field_of_study: Mapped[str | None] = mapped_column(String(200))
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    grade: Mapped[str | None] = mapped_column(String(80))
    source: Mapped[str] = mapped_column(String(8), nullable=False, default="manual")
    resume_id: Mapped[UUID | None] = _resume()
    created_at: Mapped[datetime] = _stamp()
    updated_at: Mapped[datetime] = _stamp()


class ProfileCertification(Base):
    __tablename__ = "profile_certifications"
    __table_args__ = (
        CheckConstraint(_in("source", RECORD_SOURCES), name="valid_source"),
        Index("ix_profile_certifications_user", "user_id"),
    )

    id: Mapped[UUID] = _pk()
    user_id: Mapped[UUID] = _user()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    issuer: Mapped[str | None] = mapped_column(String(200))
    issued_on: Mapped[date | None] = mapped_column(Date)
    expires_on: Mapped[date | None] = mapped_column(Date)
    credential_url: Mapped[str | None] = mapped_column(String(2048))
    source: Mapped[str] = mapped_column(String(8), nullable=False, default="manual")
    resume_id: Mapped[UUID | None] = _resume()
    created_at: Mapped[datetime] = _stamp()
    updated_at: Mapped[datetime] = _stamp()


class ProfileProject(Base):
    __tablename__ = "profile_projects"
    __table_args__ = (
        CheckConstraint(_in("source", RECORD_SOURCES), name="valid_source"),
        Index("ix_profile_projects_user", "user_id"),
    )

    id: Mapped[UUID] = _pk()
    user_id: Mapped[UUID] = _user()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(String(2048))
    skills: Mapped[list[str]] = mapped_column(
        JSONDocument, nullable=False, default=list, server_default=text("'[]'")
    )
    source: Mapped[str] = mapped_column(String(8), nullable=False, default="manual")
    resume_id: Mapped[UUID | None] = _resume()
    created_at: Mapped[datetime] = _stamp()
    updated_at: Mapped[datetime] = _stamp()


class ProfileLanguage(Base):
    __tablename__ = "profile_languages"
    __table_args__ = (
        CheckConstraint(_in("source", RECORD_SOURCES), name="valid_source"),
        CheckConstraint(
            f"proficiency IS NULL OR {_in('proficiency', LANGUAGE_LEVELS)}",
            name="valid_proficiency",
        ),
        UniqueConstraint("user_id", "language_key", name="uq_profile_languages_user_language"),
    )

    id: Mapped[UUID] = _pk()
    user_id: Mapped[UUID] = _user()
    language: Mapped[str] = mapped_column(String(80), nullable=False)
    language_key: Mapped[str] = mapped_column(String(80), nullable=False)
    proficiency: Mapped[str | None] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(String(8), nullable=False, default="manual")
    resume_id: Mapped[UUID | None] = _resume()
    created_at: Mapped[datetime] = _stamp()
    updated_at: Mapped[datetime] = _stamp()


class CandidateSkill(Base):
    """A skill the candidate claims. Proficiency, years and last use are only
    ever what the candidate supplied; evidence links to their own records."""

    __tablename__ = "candidate_skills"
    __table_args__ = (
        CheckConstraint(_in("source", RECORD_SOURCES), name="valid_source"),
        CheckConstraint(_in("verification", SKILL_VERIFICATION), name="valid_verification"),
        CheckConstraint(
            f"proficiency IS NULL OR {_in('proficiency', SKILL_LEVELS)}",
            name="valid_proficiency",
        ),
        CheckConstraint(
            "years_experience IS NULL OR (years_experience >= 0 AND years_experience <= 60)",
            name="valid_years",
        ),
        UniqueConstraint("user_id", "skill_key", name="uq_candidate_skills_user_skill"),
    )

    id: Mapped[UUID] = _pk()
    user_id: Mapped[UUID] = _user()
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    #: Canonical key shared with job enrichment (aliases collapse here).
    skill_key: Mapped[str] = mapped_column(String(80), nullable=False)
    aliases: Mapped[list[str]] = mapped_column(
        JSONDocument, nullable=False, default=list, server_default=text("'[]'")
    )
    proficiency: Mapped[str | None] = mapped_column(String(16))
    years_experience: Mapped[float | None] = mapped_column(Float)
    last_used_on: Mapped[date | None] = mapped_column(Date)
    #: ``[{"kind": "experience"|"education"|"project"|"certification", "id", "label"}]``
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONDocument, nullable=False, default=list, server_default=text("'[]'")
    )
    source: Mapped[str] = mapped_column(String(8), nullable=False, default="manual")
    verification: Mapped[str] = mapped_column(String(12), nullable=False, default="confirmed")
    resume_id: Mapped[UUID | None] = _resume()
    created_at: Mapped[datetime] = _stamp()
    updated_at: Mapped[datetime] = _stamp()


class ProfileChangeEvent(Base):
    """Audit trail of profile changes: what kind of record and which fields,
    never the values themselves."""

    __tablename__ = "profile_change_events"
    __table_args__ = (Index("ix_profile_change_events_user", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[UUID] = _user()
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    entity: Mapped[str] = mapped_column(String(24), nullable=False)
    entity_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    fields: Mapped[list[str]] = mapped_column(
        JSONDocument, nullable=False, default=list, server_default=text("'[]'")
    )
    via: Mapped[str] = mapped_column(String(12), nullable=False, default="web")
    created_at: Mapped[datetime] = _stamp()

"""Career documents: tailored resumes and cover letters, their immutable
versions, and which version was submitted with an application.

Everything is private to its owner (``user_id`` with ON DELETE CASCADE).
Versions are never edited in place: saving creates a new version, so earlier
versions stay reviewable. Generated files are never stored; PDF and DOCX are
rendered on request from a version's content.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from screed_api.db.base import Base
from screed_api.db.types import JSONDocument
from screed_api.models.candidate import _in, _pk, _stamp, _user

DOCUMENT_KINDS = ("resume", "cover_letter")
DOCUMENT_STATUSES = ("active", "archived")


def _fk(table: str, ondelete: str = "SET NULL") -> Mapped[UUID | None]:
    return mapped_column(Uuid(as_uuid=True), ForeignKey(f"{table}.id", ondelete=ondelete))


class CareerDocument(Base):
    __tablename__ = "career_documents"
    __table_args__ = (
        CheckConstraint(_in("kind", DOCUMENT_KINDS), name="valid_kind"),
        CheckConstraint(_in("status", DOCUMENT_STATUSES), name="valid_status"),
        Index("ix_career_documents_user", "user_id", "updated_at"),
        Index("ix_career_documents_application", "application_id"),
    )

    id: Mapped[UUID] = _pk()
    user_id: Mapped[UUID] = _user()
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    application_id: Mapped[UUID | None] = _fk("applications")
    job_id: Mapped[UUID | None] = _fk("jobs")
    #: Snapshot of the target so history survives an expired or removed listing.
    job_title: Mapped[str | None] = mapped_column(String(300))
    company_name: Mapped[str | None] = mapped_column(String(200))
    requirements: Mapped[dict[str, Any]] = mapped_column(
        JSONDocument, nullable=False, default=dict, server_default=text("'{}'")
    )
    #: Set when the document was adapted from another one (reuse).
    based_on_id: Mapped[UUID | None] = _fk("career_documents")
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active")
    created_at: Mapped[datetime] = _stamp()
    updated_at: Mapped[datetime] = _stamp()


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    __table_args__ = (
        UniqueConstraint("document_id", "number", name="uq_document_versions_number"),
        Index("ix_document_versions_user", "user_id"),
    )

    id: Mapped[UUID] = _pk()
    document_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("career_documents.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = _user()
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    #: ``{"header": {...}, "sections": [{key, title, included, items: [...]}]}``
    content: Mapped[dict[str, Any]] = mapped_column(JSONDocument, nullable=False)
    profile_version: Mapped[int] = mapped_column(Integer, nullable=False)
    source_resume_id: Mapped[UUID | None] = _fk("resume_documents")
    note: Mapped[str | None] = mapped_column(String(300))
    #: ``generated`` (rules from the profile) or ``edited`` (saved by the user).
    origin: Mapped[str] = mapped_column(String(10), nullable=False, default="edited")
    created_at: Mapped[datetime] = _stamp()


class ApplicationDocument(Base):
    """The version submitted with an application, one per kind."""

    __tablename__ = "application_documents"
    __table_args__ = (
        CheckConstraint(_in("kind", DOCUMENT_KINDS), name="valid_kind"),
        UniqueConstraint("application_id", "kind", name="uq_application_documents_kind"),
    )

    id: Mapped[UUID] = _pk()
    user_id: Mapped[UUID] = _user()
    application_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    # NO ACTION: a submitted version cannot disappear from the application's history.
    version_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("document_versions.id", ondelete="NO ACTION"), nullable=False
    )
    profile_version: Mapped[int] = mapped_column(Integer, nullable=False)
    selected_at: Mapped[datetime] = _stamp()


class DocumentEvent(Base):
    """Audit trail: what happened to which record, never the content."""

    __tablename__ = "document_events"
    __table_args__ = (Index("ix_document_events_user", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[UUID] = _user()
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    entity: Mapped[str] = mapped_column(String(24), nullable=False)
    entity_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    detail: Mapped[str | None] = mapped_column(String(40))
    via: Mapped[str] = mapped_column(String(12), nullable=False, default="web")
    created_at: Mapped[datetime] = _stamp()

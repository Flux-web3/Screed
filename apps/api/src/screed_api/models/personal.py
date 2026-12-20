"""User-owned job-discovery state: preference profiles, saved jobs and matches."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from screed_api.db.base import Base
from screed_api.db.types import JSONDocument

MATCH_CATEGORIES = ("strong", "partial", "weak", "insufficient_information", "ineligible")


class PreferenceProfile(Base):
    """A named, versioned set of job criteria plus notification settings.

    ``criteria`` is a JSON document validated by
    ``screed_api.preferences.Criteria`` (``schema_version`` inside). ``version``
    increments on every change (optimistic concurrency); ``fingerprint`` is a
    digest of the criteria that matching depends on, so stored matches can be
    recognised as stale. The ``matches_*`` columns describe the last
    recalculation.
    """

    __tablename__ = "preference_profiles"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_preference_profiles_user_name"),
        Index(
            "uq_preference_profiles_one_default",
            "user_id",
            unique=True,
            postgresql_where=text("is_default"),
        ),
        Index("ix_preference_profiles_active_refresh", "is_active", "matches_computed_at"),
        CheckConstraint("version >= 1", name="positive_version"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    is_default: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )
    version: Mapped[int] = mapped_column(
        Integer, default=1, server_default=text("1"), nullable=False
    )
    criteria: Mapped[dict[str, Any]] = mapped_column(JSONDocument, nullable=False)
    notifications: Mapped[dict[str, Any]] = mapped_column(JSONDocument, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    matches_fingerprint: Mapped[str | None] = mapped_column(String(64))
    matches_model_version: Mapped[str | None] = mapped_column(String(64))
    matches_computed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Newest ``jobs.content_changed_at`` included in the last recalculation.
    matches_job_watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    matches_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class SavedJob(Base):
    """A user's bookmark. Unsaving keeps the row (``unsaved_at``) as history;
    saving again reactivates it. Jobs are never deleted by the catalogue, so a
    closed job stays visible in the list with its status."""

    __tablename__ = "saved_jobs"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id", name="uq_saved_jobs_user_job"),
        Index(
            "ix_saved_jobs_user_active",
            "user_id",
            "saved_at",
            "id",
            postgresql_where=text("unsaved_at IS NULL"),
        ),
        Index("ix_saved_jobs_job_id", "job_id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # RESTRICT: catalogue jobs are closed, never deleted; deleting one that a
    # user saved must be an explicit, reviewed operation.
    job_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("jobs.id", ondelete="RESTRICT"), nullable=False
    )
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    unsaved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class JobMatch(Base):
    """Persisted result of scoring one job against one preference profile.

    Derived data: rows are replaced on recalculation and removed when a job
    falls below ``MATCH_MIN_STORED_SCORE`` or becomes ineligible. A row is
    *current* only while its ``model_version``, ``preference_fingerprint`` and
    ``job_version`` equal the live values.
    """

    __tablename__ = "job_matches"
    __table_args__ = (
        UniqueConstraint("preference_id", "job_id", name="uq_job_matches_preference_job"),
        CheckConstraint("score >= 0 AND score <= 100", name="valid_score"),
        CheckConstraint(
            "category IN ('strong', 'partial', 'weak', 'insufficient_information', 'ineligible')",
            name="valid_category",
        ),
        Index("ix_job_matches_preference_score", "preference_id", "score", "job_id"),
        Index("ix_job_matches_preference_first_matched", "preference_id", "first_matched_at"),
        Index("ix_job_matches_user_id", "user_id"),
        Index("ix_job_matches_job_id", "job_id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    preference_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("preference_profiles.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    score: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    preference_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    job_version: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    explanation: Mapped[dict[str, Any]] = mapped_column(JSONDocument, nullable=False)
    first_matched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    previous_score: Mapped[int | None] = mapped_column(SmallInteger)
    score_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

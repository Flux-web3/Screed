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
    Text,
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
    #: ``Criteria.remote_areas``. Read the two together with ``preferences.profile_criteria``.
    remote_areas: Mapped[list[str]] = mapped_column(
        JSONDocument, default=list, server_default=text("'[]'"), nullable=False
    )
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
    saving again reactivates it. A job someone saved is never deleted, so a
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


class _JobMark:
    """What describes a vacancy that a user hid or opened.

    ``job_id`` is deliberately not a foreign key, and the row carries what describes the
    vacancy: it must neither keep the job in the catalogue nor be forgotten when the
    catalogue drops the job and imports it again under another id.
    """

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    #: Compared with other titles in ``catalogue.marks``.
    title_key: Mapped[str] = mapped_column(Text, nullable=False)
    company_name: Mapped[str | None] = mapped_column(Text)
    #: ``companies.normalized_name``.
    company_key: Mapped[str | None] = mapped_column(String(240))
    location_text: Mapped[str | None] = mapped_column(Text)
    country_code: Mapped[str | None] = mapped_column(String(2))
    city: Mapped[str | None] = mapped_column(Text)
    work_mode: Mapped[str | None] = mapped_column(Text)
    employment_type: Mapped[str | None] = mapped_column(Text)
    #: The sources that listed the job at the time: a second posting from one of them is
    #: another vacancy, not a copy.
    source_ids: Mapped[list[str]] = mapped_column(JSONDocument, nullable=False)


class HiddenJob(_JobMark, Base):
    """A job this user hid (``catalogue.hidden``)."""

    __tablename__ = "hidden_jobs"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id", name="uq_hidden_jobs_user_job"),
        Index("ix_hidden_jobs_user_hidden", "user_id", "hidden_at", "id"),
    )

    hidden_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class NotInterestedJob(_JobMark, Base):
    """Deprecated since D-165: nothing reads or writes this table.

    It stays, with its rows, until a cleanup is reviewed on its own. The rows are not
    "hidden" jobs and must not be turned into them. The class is kept so that the schema
    check knows the table and deleting an account still deletes its rows (``user_id``).
    """

    __tablename__ = "not_interested_jobs"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id", name="uq_not_interested_jobs_user_job"),
        Index("ix_not_interested_jobs_user_at", "user_id", "not_interested_at", "id"),
    )

    not_interested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ViewedJob(_JobMark, Base):
    """A job whose page this user has opened, last at ``viewed_at`` (``catalogue.viewed``)."""

    __tablename__ = "viewed_jobs"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id", name="uq_viewed_jobs_user_job"),
        Index("ix_viewed_jobs_user_viewed", "user_id", "viewed_at", "id"),
    )

    viewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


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


class MatchVisit(Base):
    """When the user last looked at the matches of one preference profile (``matching.visits``).

    One row per profile, on the server, so every device agrees on what is new. Times with
    "seen" are when the user looked; the other two are times of the match calculation they
    were shown, which decide what counts as new."""

    __tablename__ = "match_visits"
    __table_args__ = (Index("ix_match_visits_user_id", "user_id"),)

    preference_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("preference_profiles.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    #: The latest calculation this user has been shown.
    seen_through: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    #: The end of the visit before the current one; empty during the first visit.
    previous_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: During the current visit, a match first calculated after this is new.
    new_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


SAVED_SEARCH_LIMIT = 10
JOB_REPORT_REASONS = ("expired", "spam", "inaccurate", "duplicate", "other")


class SavedSearch(Base):
    """A user's saved catalogue search. ``query`` holds the search filters
    (validated by ``api.saved_searches.SearchQuery``); with ``alerts_enabled``
    the worker alerts on new jobs that match it (``notifications.generation``).
    ``checked_through`` is the alert watermark: only jobs listed after it are
    considered, so saving a search never alerts on the existing backlog."""

    __tablename__ = "saved_searches"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_saved_searches_user_name"),
        Index("ix_saved_searches_alerts", "user_id", postgresql_where=text("alerts_enabled")),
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
    query: Mapped[dict[str, Any]] = mapped_column(JSONDocument, nullable=False)
    alerts_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    checked_through: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class JobReport(Base):
    """A signed-in user's report that a listing is wrong (expired, spam, ...).
    One open report per user and job; operators review them in ``/v1/admin``."""

    __tablename__ = "job_reports"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id", name="uq_job_reports_user_job"),
        CheckConstraint(
            "reason IN (" + ", ".join(f"'{r}'" for r in JOB_REPORT_REASONS) + ")",
            name="valid_reason",
        ),
        CheckConstraint("status IN ('open', 'resolved', 'dismissed')", name="valid_status"),
        Index("ix_job_reports_job_status", "job_id", "status"),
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
    job_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    reason: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="open", server_default=text("'open'")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

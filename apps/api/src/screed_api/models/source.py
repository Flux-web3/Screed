"""Registered vacancy sources and source-run telemetry."""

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
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from screed_api.db.base import Base
from screed_api.db.types import JSONDocument

SOURCE_KINDS = ("fixture", "live")
AUTHORIZATION_STATUSES = ("fixture", "pending_review", "approved", "rejected", "suspended")
HEALTH_STATUSES = ("unknown", "healthy", "degraded", "failing")
RUN_STATUSES = ("running", "succeeded", "partial", "failed")


class Source(Base):
    __tablename__ = "sources"
    __table_args__ = (
        CheckConstraint("rate_limit_per_minute > 0", name="positive_rate_limit"),
        CheckConstraint("source_kind IN ('fixture', 'live')", name="valid_source_kind"),
        CheckConstraint(
            "authorization_status IN "
            "('fixture', 'pending_review', 'approved', 'rejected', 'suspended')",
            name="valid_authorization_status",
        ),
        CheckConstraint(
            "(source_kind = 'fixture') = (authorization_status = 'fixture')",
            name="fixture_authorization_consistent",
        ),
        CheckConstraint(
            "health_status IN ('unknown', 'healthy', 'degraded', 'failing')",
            name="valid_health_status",
        ),
        CheckConstraint("consecutive_failures >= 0", name="nonnegative_consecutive_failures"),
        CheckConstraint(
            "disabled_reason IS NULL OR length(disabled_reason) <= 500",
            name="disabled_reason_length",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    source_key: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(180), nullable=False)
    base_url: Mapped[str | None] = mapped_column(String(2048))
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )
    rate_limit_per_minute: Mapped[int] = mapped_column(
        Integer, default=30, server_default=text("30"), nullable=False
    )
    # Build 2: authorization, policy and health. Unknown sources default to
    # "live" + "pending_review" so nothing is runnable without an explicit review.
    source_kind: Mapped[str] = mapped_column(
        String(16), default="live", server_default=text("'live'"), nullable=False
    )
    authorization_status: Mapped[str] = mapped_column(
        String(24),
        default="pending_review",
        server_default=text("'pending_review'"),
        nullable=False,
    )
    policy: Mapped[dict[str, Any]] = mapped_column(
        JSONDocument, default=dict, server_default=text("'{}'"), nullable=False
    )
    sync_state: Mapped[dict[str, Any]] = mapped_column(
        JSONDocument, default=dict, server_default=text("'{}'"), nullable=False
    )
    health_status: Mapped[str] = mapped_column(
        String(16), default="unknown", server_default=text("'unknown'"), nullable=False
    )
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    last_run_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_summary: Mapped[str | None] = mapped_column(Text)
    # Batch 6: operator kill switch audit (why and when enabled/disabled).
    disabled_reason: Mapped[str | None] = mapped_column(Text)
    enabled_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class SourceRun(Base):
    __tablename__ = "source_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'succeeded', 'partial', 'failed')",
            name="valid_status",
        ),
        CheckConstraint("fetched_count >= 0", name="nonnegative_fetched_count"),
        CheckConstraint("accepted_count >= 0", name="nonnegative_accepted_count"),
        CheckConstraint("rejected_count >= 0", name="nonnegative_rejected_count"),
        Index("ix_source_runs_source_started", "source_id", "started_at"),
        # At most one running run per source: the database enforces run exclusivity
        # without session-level advisory locks (unsafe behind transaction poolers).
        Index(
            "uq_source_runs_one_running_per_source",
            "source_id",
            unique=True,
            postgresql_where=text("status = 'running'"),
            sqlite_where=text("status = 'running'"),
        ),
        CheckConstraint("inserted_count >= 0", name="nonnegative_inserted_count"),
        CheckConstraint("updated_count >= 0", name="nonnegative_updated_count"),
        CheckConstraint("unchanged_count >= 0", name="nonnegative_unchanged_count"),
        CheckConstraint("merged_count >= 0", name="nonnegative_merged_count"),
        CheckConstraint("duplicate_count >= 0", name="nonnegative_duplicate_count"),
        CheckConstraint("pages_fetched >= 0", name="nonnegative_pages_fetched"),
        CheckConstraint("retry_count >= 0", name="nonnegative_retry_count"),
        CheckConstraint("rate_limit_wait_ms >= 0", name="nonnegative_rate_limit_wait_ms"),
        CheckConstraint("missing_count >= 0", name="nonnegative_missing_count"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    source_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("sources.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(20), default="running", server_default=text("'running'"), nullable=False
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetched_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    accepted_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    rejected_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    error_summary: Mapped[str | None] = mapped_column(Text)
    # Build 2 run telemetry.
    trigger: Mapped[str] = mapped_column(
        String(32), default="manual", server_default=text("'manual'"), nullable=False
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(64))
    last_cursor: Mapped[str | None] = mapped_column(Text)
    inserted_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    updated_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    unchanged_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    merged_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    duplicate_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    pages_fetched: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    retry_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    rate_limit_wait_ms: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    missing_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )


class SourceRunRejection(Base):
    """A candidate refused during ingestion, with a stable reason code.

    Only a bounded number of rejections are recorded per run; the run's
    ``rejected_count`` remains the authoritative total.
    """

    __tablename__ = "source_run_rejections"
    __table_args__ = (Index("ix_source_run_rejections_run_id", "source_run_id"),)

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    source_run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("source_runs.id", ondelete="CASCADE"), nullable=False
    )
    external_job_id: Mapped[str | None] = mapped_column(String(300))
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

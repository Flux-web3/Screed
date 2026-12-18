"""Registered vacancy sources and source-run telemetry."""

from datetime import datetime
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


class Source(Base):
    __tablename__ = "sources"
    __table_args__ = (
        CheckConstraint("rate_limit_per_minute > 0", name="positive_rate_limit"),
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
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"), nullable=False)
    rate_limit_per_minute: Mapped[int] = mapped_column(Integer, default=30, server_default=text("30"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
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
    status: Mapped[str] = mapped_column(String(20), default="running", server_default=text("'running'"), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetched_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"), nullable=False)
    accepted_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"), nullable=False)
    rejected_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"), nullable=False)
    error_summary: Mapped[str | None] = mapped_column(Text)

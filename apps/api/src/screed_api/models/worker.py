"""Background worker state: schedules with leases, task run history, heartbeats."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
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

TASK_RUN_STATUSES = ("running", "succeeded", "failed", "skipped")


class ScheduledTask(Base):
    """A recurring task. Claimed with a lease so only one worker runs it at a time;
    a crashed worker's lease simply expires."""

    __tablename__ = "scheduled_tasks"
    __table_args__ = (
        CheckConstraint("interval_seconds >= 60", name="min_interval"),
        CheckConstraint("consecutive_failures >= 0", name="nonnegative_consecutive_failures"),
        CheckConstraint(
            "last_status IS NULL OR last_status IN ('succeeded', 'failed', 'skipped')",
            name="valid_last_status",
        ),
        Index("ix_scheduled_tasks_due", "enabled", "next_run_at"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    task_key: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    task_type: Mapped[str] = mapped_column(String(40), nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(
        JSONDocument, default=dict, server_default=text("'{}'"), nullable=False
    )
    interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )
    next_run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    lease_owner: Mapped[str | None] = mapped_column(String(120))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(16))
    last_error: Mapped[str | None] = mapped_column(Text)
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class TaskRun(Base):
    """One execution of a scheduled task (observability; pruned by retention)."""

    __tablename__ = "task_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'succeeded', 'failed', 'skipped')", name="valid_status"
        ),
        Index("ix_task_runs_task_started", "task_key", "started_at"),
        Index("ix_task_runs_started_at", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    task_key: Mapped[str] = mapped_column(String(120), nullable=False)
    task_type: Mapped[str] = mapped_column(String(40), nullable=False)
    worker_id: Mapped[str] = mapped_column(String(120), nullable=False)
    attempt: Mapped[int] = mapped_column(
        Integer, default=1, server_default=text("1"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONDocument, default=dict, server_default=text("'{}'"), nullable=False
    )


class WorkerHeartbeat(Base):
    """Last known activity of each worker process. Updated when a worker starts,
    claims a task and stops — never by idle polling (keeps Neon able to suspend)."""

    __tablename__ = "worker_heartbeats"

    worker_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    hostname: Mapped[str | None] = mapped_column(String(255))
    version: Mapped[str | None] = mapped_column(String(40))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    current_task: Mapped[str | None] = mapped_column(String(120))
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tasks_succeeded: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    tasks_failed: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )

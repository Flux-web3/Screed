"""The owner's side of the product: who may see it, and what it counts."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from screed_api.db.base import Base


class UserRole(Base):
    """A role an operator gave to one account. Accounts have none unless there is a row."""

    __tablename__ = "user_roles"
    __table_args__ = (CheckConstraint("role IN ('owner')", name="valid_role"),)

    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(String(16), primary_key=True)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ApplyClick(Base):
    """One press on a link to a job's original advert.

    Names no person: ``visitor_day_key`` is a keyed hash that changes every day, so
    presses of one visitor can be told apart within a day and not linked across days
    (``owner.clicks``). ``job_id`` is not a foreign key and the row carries the job's
    names, so the numbers stay right after the catalogue drops the job.
    """

    __tablename__ = "apply_clicks"
    __table_args__ = (
        Index("ix_apply_clicks_clicked_at", "clicked_at"),
        Index(
            "ix_apply_clicks_visitor_job", "visitor_day_key", "job_id", "source_key", "clicked_at"
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    clicked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    visitor_day_key: Mapped[str] = mapped_column(String(32), nullable=False)
    job_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    job_title: Mapped[str] = mapped_column(Text, nullable=False)
    company_name: Mapped[str | None] = mapped_column(Text)
    source_key: Mapped[str] = mapped_column(String(80), nullable=False)
    source_name: Mapped[str] = mapped_column(Text, nullable=False)

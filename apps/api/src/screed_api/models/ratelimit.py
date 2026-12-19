"""Shared rate-limit counters (Batch 7).

One row per (scope, client) key. The key is an HMAC of the scope and the
client identifier (IP address or user id) under ``RATE_LIMIT_HASH_SECRET``, so
raw IP addresses are never stored and keys cannot be reversed by brute force
over the IPv4 space without the secret. Rows are disposable: deleting any or
all of them only resets limits.
"""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from screed_api.db.base import Base


class RateLimitCounter(Base):
    __tablename__ = "rate_limit_counters"
    __table_args__ = (
        CheckConstraint("current_count >= 0 AND previous_count >= 0", name="nonnegative_counts"),
        CheckConstraint("period_seconds > 0", name="positive_period"),
        Index("ix_rate_limit_counters_expires_at", "expires_at"),
    )

    #: Hex HMAC-SHA256 of ``scope:identifier``.
    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope: Mapped[str] = mapped_column(String(32), nullable=False)
    period_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    current_count: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_count: Mapped[int] = mapped_column(Integer, nullable=False)
    #: After this the row carries no information (two windows have passed).
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

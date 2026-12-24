"""Notification delivery state (Batch 4): channels, Telegram linking, per-user
settings, notifications with their transition log, and received Telegram updates.

No credential is stored here: the bot token lives only in server configuration.
"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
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

NOTIFICATION_STATUSES = (
    "pending",  # due now, waiting for a delivery worker
    "scheduled",  # due later (digest time, quiet hours, pause)
    "processing",  # leased by a delivery worker
    "sent",  # Telegram confirmed delivery
    "retrying",  # a temporary failure; due again at scheduled_at
    "failed",  # permanent failure or attempts exhausted
    "cancelled",  # no longer valid (alerts off, unlinked, job closed, ...)
    "expired",  # not delivered before expires_at
)
QUEUED_STATUSES = ("pending", "scheduled", "retrying")
TERMINAL_STATUSES = ("sent", "failed", "cancelled", "expired")
NOTIFICATION_KINDS = ("new_match", "job_reopened", "job_updated", "saved_search")
IN_FLIGHT_STATUSES = (*QUEUED_STATUSES, "processing")
CHANNELS = ("telegram",)
CHANNEL_STATUSES = ("active", "blocked", "revoked")
FREQUENCIES = ("immediate", "daily", "weekly")
LINK_STATUSES = ("pending", "consumed", "superseded", "refused")
LOGIN_STATUSES = ("pending", "approved", "consumed", "refused")


def _uuid_pk() -> Mapped[UUID]:
    return mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class UserNotificationSettings(Base):
    """Account-level alert controls. ``NULL`` values mean "use the configured
    default" (``NOTIFY_DEFAULT_*``), so defaults stay changeable."""

    __tablename__ = "user_notification_settings"
    __table_args__ = (
        CheckConstraint(
            f"frequency IS NULL OR {_in('frequency', FREQUENCIES)}", name="valid_frequency"
        ),
        CheckConstraint("min_score IS NULL OR min_score BETWEEN 0 AND 100", name="min_score_range"),
        CheckConstraint(
            "max_per_day IS NULL OR max_per_day BETWEEN 1 AND 100", name="max_per_day_range"
        ),
        CheckConstraint(
            "(quiet_hours_start IS NULL) = (quiet_hours_end IS NULL)", name="quiet_hours_pair"
        ),
        CheckConstraint("version >= 1", name="positive_version"),
        Index("ix_user_notification_settings_enabled", "enabled", "paused_until"),
    )

    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    paused_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    frequency: Mapped[str | None] = mapped_column(String(16))
    min_score: Mapped[int | None] = mapped_column(SmallInteger)
    #: No longer used: there is no daily cap (D-074). Kept so older code still runs.
    max_per_day: Mapped[int | None] = mapped_column(SmallInteger)
    quiet_hours_start: Mapped[str | None] = mapped_column(String(5))
    quiet_hours_end: Mapped[str | None] = mapped_column(String(5))
    timezone: Mapped[str | None] = mapped_column(String(64))
    #: Application follow-up and interview reminders: opt-in, independent of job
    #: alerts (D-097). The column's own default is still true (migration 0011);
    #: every row is written through this model, so it never applies.
    reminders_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("true")
    )
    #: Generation watermark: matches computed after this are considered next.
    #: Reset to NULL whenever settings change.
    generated_through: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    #: When these alerts began: the row's creation, then every time the user
    #: turns alerts on again. Jobs found before it are never alerted (D-089).
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class NotificationChannel(Base):
    """A delivery destination. For Telegram, ``address`` is the private chat id.

    At most one *active* channel per user and channel type, and an address is
    active for at most one user. Unlinking or a block keeps the row (history)
    with a non-active status; the Telegram identity itself is removed on unlink.
    """

    __tablename__ = "notification_channels"
    __table_args__ = (
        CheckConstraint(_in("channel", CHANNELS), name="valid_channel"),
        CheckConstraint(_in("status", CHANNEL_STATUSES), name="valid_status"),
        Index(
            "uq_notification_channels_one_active_per_user",
            "user_id",
            "channel",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index(
            "uq_notification_channels_active_address",
            "channel",
            "address",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index("ix_notification_channels_user_id", "user_id"),
    )

    id: Mapped[UUID] = _uuid_pk()
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    identity_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("user_identities.id", ondelete="SET NULL")
    )
    address: Mapped[str] = mapped_column(String(64), nullable=False)
    #: Telegram @username at link time, for display only (may change).
    display_name: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    status_reason: Mapped[str | None] = mapped_column(String(48))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TelegramLinkChallenge(Base):
    """A short-lived, single-use code proving which SCREED account a Telegram
    user is linking. Only the SHA-256 digest of the code is stored."""

    __tablename__ = "telegram_link_challenges"
    __table_args__ = (
        CheckConstraint(_in("status", LINK_STATUSES), name="valid_status"),
        CheckConstraint("failed_attempts >= 0", name="non_negative_attempts"),
        Index("ix_telegram_link_challenges_user_id", "user_id", "created_at"),
    )

    id: Mapped[UUID] = _uuid_pk()
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_attempts: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default=text("0")
    )


class TelegramLoginRequest(Base):
    """A website sign-in approved from the Telegram bot.

    The website holds ``poll_token``; the bot deep link carries ``code``. Only
    SHA-256 digests of both are stored. ``user_id`` is set when the Telegram
    user approves the request in a private chat; the website then exchanges
    the poll token once for a session.
    """

    __tablename__ = "telegram_login_requests"
    __table_args__ = (
        CheckConstraint(_in("status", LOGIN_STATUSES), name="valid_status"),
        Index("ix_telegram_login_requests_expires_at", "expires_at"),
    )

    id: Mapped[UUID] = _uuid_pk()
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    poll_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    confirm_word: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    user_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Notification(Base):
    """One logical alert about one job for one user.

    ``(user_id, job_id, episode_key)`` is unique, so generation retries and
    overlapping preference profiles can never create a second logical
    notification. ``episode_key`` is ``first``, ``reopen:<timestamp>`` (a job
    that was closed and listed again may be alerted once more) or
    ``update:<timestamp>`` (a material change, D-033). At most one update alert
    per user and job is queued or processing at a time
    (``uq_notifications_one_inflight_update``).
    """

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "job_id", "episode_key", name="uq_notifications_user_job_episode"
        ),
        CheckConstraint(_in("status", NOTIFICATION_STATUSES), name="valid_status"),
        CheckConstraint(_in("kind", NOTIFICATION_KINDS), name="valid_kind"),
        CheckConstraint(_in("channel", CHANNELS), name="valid_channel"),
        CheckConstraint("score BETWEEN 0 AND 100", name="score_range"),
        CheckConstraint("attempt_count >= 0", name="non_negative_attempts"),
        CheckConstraint(
            "status <> 'processing' OR lease_expires_at IS NOT NULL", name="processing_has_lease"
        ),
        CheckConstraint("status <> 'sent' OR sent_at IS NOT NULL", name="sent_has_time"),
        Index(
            "ix_notifications_due",
            "scheduled_at",
            postgresql_where=text("status IN ('pending', 'scheduled', 'retrying')"),
        ),
        Index(
            "ix_notifications_lease",
            "lease_expires_at",
            postgresql_where=text("status = 'processing'"),
        ),
        Index("ix_notifications_user_created", "user_id", "created_at", "id"),
        Index(
            "ix_notifications_user_sent",
            "user_id",
            "sent_at",
            postgresql_where=text("status = 'sent'"),
        ),
        Index("ix_notifications_job_id", "job_id"),
        Index(
            "uq_notifications_one_inflight_update",
            "user_id",
            "job_id",
            unique=True,
            postgresql_where=text(
                "kind = 'job_updated' AND status IN ('pending', 'scheduled', 'retrying', "
                "'processing')"
            ),
        ),
    )

    id: Mapped[UUID] = _uuid_pk()
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    #: The profile and stored match that qualified the job (history survives
    #: their deletion or recalculation).
    preference_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("preference_profiles.id", ondelete="SET NULL")
    )
    match_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("job_matches.id", ondelete="SET NULL")
    )
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    #: The channel the message was (last) sent through.
    channel_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("notification_channels.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    episode_key: Mapped[str] = mapped_column(String(64), nullable=False)
    #: Why it was created: profile, score, category, thresholds, model version.
    eligibility: Mapped[dict[str, Any]] = mapped_column(JSONDocument, nullable=False)
    score: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    #: The job's material facts (``notifications.facts.material_facts``) as
    #: rendered for the user, captured when the message is claimed for sending;
    #: the baseline for update alerts. NULL for rows from before migration 0006.
    job_facts: Mapped[dict[str, Any] | None] = mapped_column(JSONDocument)
    template_version: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    status_reason: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempt_count: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default=text("0")
    )
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_owner: Mapped[str | None] = mapped_column(String(128))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider_message_id: Mapped[str | None] = mapped_column(String(64))
    #: Sanitized: an error code and a short provider description, never tokens.
    last_error_code: Mapped[str | None] = mapped_column(String(48))
    last_error: Mapped[str | None] = mapped_column(String(300))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class NotificationTransition(Base):
    """Append-only log of every status change of a notification."""

    __tablename__ = "notification_transitions"
    __table_args__ = (Index("ix_notification_transitions_notification", "notification_id", "at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    notification_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("notifications.id", ondelete="CASCADE"), nullable=False
    )
    from_status: Mapped[str | None] = mapped_column(String(16))
    to_status: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(64))
    attempt: Mapped[int | None] = mapped_column(SmallInteger)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONDocument, nullable=False, default=dict, server_default=text("'{}'")
    )


class TelegramUpdate(Base):
    """Telegram updates already processed (webhook idempotency); pruned after a week."""

    __tablename__ = "telegram_updates"
    __table_args__ = (Index("ix_telegram_updates_received_at", "received_at"),)

    update_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    telegram_user_id: Mapped[str | None] = mapped_column(String(32))
    outcome: Mapped[str | None] = mapped_column(String(48))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

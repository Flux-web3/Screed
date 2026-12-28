"""Accounts, identities, credentials, sessions, one-time tokens and audit events.

Account identity (``users``) is separate from the ways a person proves it:
``user_identities`` (email today; Telegram and OAuth providers later) and
``user_credentials`` (a password hash). Secrets never live in profile or
preference tables, and no reusable secret is stored in plaintext: passwords
are Argon2id hashes, session and one-time tokens are SHA-256 digests of
high-entropy random values.
"""

from datetime import date, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    Date,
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

USER_STATUSES = ("active", "disabled")
IDENTITY_PROVIDERS = ("email", "telegram", "oauth")
TOKEN_PURPOSES = ("email_verification", "password_reset")
EDUCATION_LEVELS = (
    "secondary",
    "vocational",
    "associate",
    "bachelor",
    "master",
    "doctorate",
    "other",
)


def _uuid_pk() -> Mapped[UUID]:
    return mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def _user_fk(ondelete: str = "CASCADE", nullable: bool = False) -> Mapped[Any]:
    return mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete=ondelete), nullable=nullable
    )


class User(Base):
    """An account. Holds no credentials and no contact data of its own."""

    __tablename__ = "users"
    __table_args__ = (CheckConstraint("status IN ('active', 'disabled')", name="valid_status"),)

    id: Mapped[UUID] = _uuid_pk()
    status: Mapped[str] = mapped_column(
        String(16), default="active", server_default=text("'active'"), nullable=False
    )
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: When the user last looked at their applications, and was last reminded to (D-170).
    applications_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    applications_reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class UserIdentity(Base):
    """A verified-or-pending way to identify a user with an external namespace.

    ``(provider, provider_subject)`` is globally unique, so one external
    identity can never be linked to two accounts. ``provider_subject`` is the
    normalized email address for ``email``, the numeric user id for
    ``telegram``, and ``<issuer>|<sub>`` for ``oauth``.
    """

    __tablename__ = "user_identities"
    __table_args__ = (
        CheckConstraint("provider IN ('email', 'telegram', 'oauth')", name="valid_provider"),
        UniqueConstraint("provider", "provider_subject", name="uq_user_identities_subject"),
        # At most one identity per provider per user (one email, one Telegram, ...).
        # OAuth accounts are distinguished by issuer inside provider_subject, so
        # they are excluded from this rule.
        Index(
            "uq_user_identities_one_per_provider",
            "user_id",
            "provider",
            unique=True,
            postgresql_where=text("provider <> 'oauth'"),
        ),
    )

    id: Mapped[UUID] = _uuid_pk()
    user_id: Mapped[UUID] = _user_fk()
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    provider_subject: Mapped[str] = mapped_column(String(320), nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at()


class UserCredential(Base):
    """Password credential (Argon2id hash) and login-throttling state."""

    __tablename__ = "user_credentials"
    __table_args__ = (
        CheckConstraint("failed_login_count >= 0", name="nonnegative_failed_login_count"),
    )

    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    password_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    failed_login_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AuthSession(Base):
    """A login session. The bearer token is never stored, only its SHA-256."""

    __tablename__ = "auth_sessions"
    __table_args__ = (
        Index("ix_auth_sessions_user_id", "user_id"),
        Index("ix_auth_sessions_expires_at", "expires_at"),
    )

    id: Mapped[UUID] = _uuid_pk()
    user_id: Mapped[UUID] = _user_fk()
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = _created_at()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_reason: Mapped[str | None] = mapped_column(String(40))
    #: Coarse client description supplied by the client ("web", "telegram-mini-app").
    client_label: Mapped[str | None] = mapped_column(String(60))


class AuthToken(Base):
    """Single-use token for email verification or password reset (digest only)."""

    __tablename__ = "auth_tokens"
    __table_args__ = (
        CheckConstraint(
            "purpose IN ('email_verification', 'password_reset')", name="valid_purpose"
        ),
        Index("ix_auth_tokens_user_purpose", "user_id", "purpose"),
        Index("ix_auth_tokens_expires_at", "expires_at"),
    )

    id: Mapped[UUID] = _uuid_pk()
    user_id: Mapped[UUID] = _user_fk()
    identity_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("user_identities.id", ondelete="CASCADE")
    )
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = _created_at()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SecurityAuditEvent(Base):
    """Security-relevant event. Contains no secrets and no free-form user input.

    ``user_id`` is nulled (not deleted) when an account is deleted, so the
    event trail survives without identifying the person; events are pruned
    after ``SECURITY_AUDIT_RETENTION_DAYS``.
    """

    __tablename__ = "security_audit_events"
    __table_args__ = (
        Index("ix_security_audit_events_user_created", "user_id", "created_at"),
        Index("ix_security_audit_events_created_at", "created_at"),
    )

    id: Mapped[UUID] = _uuid_pk()
    user_id: Mapped[UUID | None] = _user_fk(ondelete="SET NULL", nullable=True)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    created_at: Mapped[datetime] = _created_at()
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONDocument, default=dict, server_default=text("'{}'"), nullable=False
    )


class UserProfile(Base):
    """Professional profile. Every field is optional and user-supplied."""

    __tablename__ = "user_profiles"
    __table_args__ = (
        CheckConstraint(
            "years_experience IS NULL OR (years_experience >= 0 AND years_experience <= 60)",
            name="valid_years_experience",
        ),
        CheckConstraint(
            "education_level IS NULL OR education_level IN "
            "('secondary', 'vocational', 'associate', 'bachelor', 'master', 'doctorate', 'other')",
            name="valid_education_level",
        ),
        CheckConstraint(
            "availability IS NULL OR availability IN "
            "('immediately', 'two_weeks', 'one_month', 'three_months', 'not_looking')",
            name="valid_availability",
        ),
    )

    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    display_name: Mapped[str | None] = mapped_column(String(80))
    headline: Mapped[str | None] = mapped_column(String(160))
    summary: Mapped[str | None] = mapped_column(Text)
    years_experience: Mapped[int | None] = mapped_column(SmallInteger)
    country_code: Mapped[str | None] = mapped_column(String(2))
    preferred_locations: Mapped[list[str]] = mapped_column(
        JSONDocument, default=list, server_default=text("'[]'"), nullable=False
    )
    skills: Mapped[list[str]] = mapped_column(
        JSONDocument, default=list, server_default=text("'[]'"), nullable=False
    )
    industries: Mapped[list[str]] = mapped_column(
        JSONDocument, default=list, server_default=text("'[]'"), nullable=False
    )
    education_level: Mapped[str | None] = mapped_column(String(16))
    profile_urls: Mapped[list[str]] = mapped_column(
        JSONDocument, default=list, server_default=text("'[]'"), nullable=False
    )
    #: Voluntary: when the candidate could start, and where they may work.
    availability: Mapped[str | None] = mapped_column(String(16))
    available_from: Mapped[date | None] = mapped_column(Date)
    work_authorization_countries: Mapped[list[str]] = mapped_column(
        JSONDocument, default=list, server_default=text("'[]'"), nullable=False
    )
    #: Bumped on each structured-profile change; applications record it.
    version: Mapped[int] = mapped_column(
        Integer, default=1, server_default=text("1"), nullable=False
    )
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

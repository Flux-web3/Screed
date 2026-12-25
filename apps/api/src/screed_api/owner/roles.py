"""The owner's role. It is stored, given by an operator, and read on every request."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from screed_api.auth.service import audit
from screed_api.models import User, UserIdentity, UserRole

OWNER = "owner"


def is_owner(session: Session, user_id: UUID) -> bool:
    return (
        session.scalar(
            select(UserRole.role)
            .join(User, User.id == UserRole.user_id)
            .where(UserRole.user_id == user_id, UserRole.role == OWNER, User.status == "active")
        )
        is not None
    )


def account_for(session: Session, provider: str, subject: str) -> UUID | None:
    """The account that proved it holds this e-mail address or Telegram id. An address
    nobody has confirmed identifies no one: anybody can type it when registering."""
    return session.scalar(
        select(UserIdentity.user_id).where(
            UserIdentity.provider == provider,
            UserIdentity.provider_subject == subject,
            UserIdentity.verified_at.is_not(None),
        )
    )


def grant(session: Session, user_id: UUID, now: datetime) -> bool:
    """Make the account an owner. False when it already was."""
    added = session.execute(
        insert(UserRole)
        .values(user_id=user_id, role=OWNER, granted_at=now)
        .on_conflict_do_nothing()
        .returning(UserRole.user_id)
    ).scalar_one_or_none()
    if added is not None:
        audit(session, "owner_role_granted", user_id, now)
    return added is not None


def revoke(session: Session, user_id: UUID, now: datetime) -> bool:
    removed = session.execute(
        delete(UserRole)
        .where(UserRole.user_id == user_id, UserRole.role == OWNER)
        .returning(UserRole.user_id)
    ).scalar_one_or_none()
    if removed is not None:
        audit(session, "owner_role_revoked", user_id, now)
    return removed is not None


def owners(session: Session) -> list[tuple[UUID, datetime]]:
    return [
        (row.user_id, row.granted_at)
        for row in session.scalars(
            select(UserRole).where(UserRole.role == OWNER).order_by(UserRole.granted_at)
        )
    ]

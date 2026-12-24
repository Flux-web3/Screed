"""Notification settings, Telegram account linking and channel state.

Shared by the HTTP API and the Telegram bot so both enforce the same rules.
Every function runs inside the caller's transaction and never performs
network I/O.
"""

from __future__ import annotations

import secrets
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, delete, exists, func, select, update
from sqlalchemy.orm import Session

from screed_api.auth import tokens
from screed_api.auth.errors import IdentityAlreadyLinked
from screed_api.auth.service import REMINDERS_CHOSEN, audit, has_password, link_identity
from screed_api.config import Settings
from screed_api.models import (
    Application,
    ApplicationReminder,
    Notification,
    NotificationChannel,
    NotificationTransition,
    SecurityAuditEvent,
    TelegramLinkChallenge,
    TelegramUpdate,
    User,
    UserIdentity,
    UserNotificationSettings,
)
from screed_api.models.application import ACTIVE_REMINDER_STATUSES
from screed_api.models.notification import QUEUED_STATUSES
from screed_api.notifications import schedule
from screed_api.preferences import AlertSettingsUpdate

MAX_PAUSE = timedelta(days=90)
LINK_CHALLENGES_PER_HOUR = 5
#: Telegram deep-link ``start`` parameters allow [A-Za-z0-9_-], at most 64 chars.
LINK_CODE_BYTES = 24  # 32 URL-safe characters, 192 bits


class NotificationError(Exception):
    """A rule violation with a client-safe message and an HTTP-like status."""

    def __init__(self, message: str, status: int = 409, code: str = "notification_error") -> None:
        super().__init__(message)
        self.status = status
        self.code = code


ONLY_SIGN_IN_METHOD = (
    "Telegram is the only way to sign in to this account, so it cannot be disconnected. "
    "You can turn alerts off, or delete the account on the website's account page."
)


# --- transition log ---------------------------------------------------------------


def log_transitions(session: Session, rows: list[dict[str, Any]]) -> None:
    """Append transition records: dicts with notification_id, from_status,
    to_status, reason, attempt, at, details (optional)."""
    if rows:
        session.execute(
            NotificationTransition.__table__.insert(),
            [{"details": {}, "attempt": None, "reason": None, **row} for row in rows],
        )


def cancel_queued(session: Session, *, user_id: UUID, reason: str, now: datetime) -> int:
    """Cancel every queued (not leased) notification of a user. Rows leased by
    a delivery worker are left alone: the worker re-checks the account, the
    settings and the channel before sending and records its own outcome."""
    rows = session.execute(
        select(Notification.id, Notification.status, Notification.attempt_count)
        .where(Notification.user_id == user_id, Notification.status.in_(QUEUED_STATUSES))
        .with_for_update()
    ).all()
    if not rows:
        return 0
    session.execute(
        update(Notification)
        .where(Notification.id.in_([row.id for row in rows]))
        .values(status="cancelled", status_reason=reason, updated_at=now)
        .execution_options(synchronize_session=False)
    )
    log_transitions(
        session,
        [
            {
                "notification_id": row.id,
                "from_status": row.status,
                "to_status": "cancelled",
                "reason": reason,
                "attempt": row.attempt_count,
                "at": now,
            }
            for row in rows
        ],
    )
    return len(rows)


# --- settings ------------------------------------------------------------------------


def settings_row(
    session: Session, user_id: UUID, *, lock: bool = False
) -> UserNotificationSettings | None:
    if lock:
        return session.get(UserNotificationSettings, user_id, with_for_update=True)
    return session.get(UserNotificationSettings, user_id)


def reminders_on() -> ColumnElement[bool]:
    """SQL condition on ``UserNotificationSettings``: this user chose application
    reminders. The switch alone is not enough, because older code turned it on for
    users who never chose; the choice itself is on record (D-097)."""
    return UserNotificationSettings.reminders_enabled.is_(True) & exists().where(
        SecurityAuditEvent.user_id == UserNotificationSettings.user_id,
        SecurityAuditEvent.event_type == REMINDERS_CHOSEN,
    )


def wants_reminders(session: Session, user_ids: Iterable[UUID]) -> set[UUID]:
    """Those of ``user_ids`` who turned application reminders on."""
    return set(
        session.scalars(
            select(UserNotificationSettings.user_id).where(
                UserNotificationSettings.user_id.in_(set(user_ids)), reminders_on()
            )
        )
    )


def _ensure_row(session: Session, user_id: UUID, now: datetime) -> UserNotificationSettings:
    row = settings_row(session, user_id, lock=True)
    if row is None:
        # Both kinds of message are opt-in, each on its own (D-029, D-097).
        row = UserNotificationSettings(
            user_id=user_id,
            enabled=False,
            reminders_enabled=False,
            version=1,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        session.flush()
    return row


def _touch(row: UserNotificationSettings, now: datetime) -> None:
    row.version += 1
    row.updated_at = now
    row.generated_through = None  # re-scan recent matches under the new rules


def _reschedule_queued(
    session: Session, settings: Settings, row: UserNotificationSettings, now: datetime
) -> None:
    eff = schedule.effective(row, settings)
    queued = session.scalars(
        select(Notification)
        .where(
            Notification.user_id == row.user_id, Notification.status.in_(("pending", "scheduled"))
        )
        .with_for_update()
    ).all()
    transitions = []
    for notification in queued:
        when = schedule.delivery_time(now, eff)
        status = "scheduled" if when > now else "pending"
        if when >= notification.expires_at:
            when, status = notification.scheduled_at, "expired"
        if (when, status) != (notification.scheduled_at, notification.status):
            transitions.append(
                {
                    "notification_id": notification.id,
                    "from_status": notification.status,
                    "to_status": status,
                    "reason": "settings_changed",
                    "at": now,
                }
            )
            notification.status, notification.scheduled_at = status, when
            notification.status_reason = "settings_changed"
            notification.updated_at = now
    log_transitions(session, transitions)


def update_alert_settings(
    session: Session,
    settings: Settings,
    *,
    user_id: UUID,
    update_: AlertSettingsUpdate,
    now: datetime,
) -> UserNotificationSettings:
    row = _ensure_row(session, user_id, now)
    if "enabled" in update_.model_fields_set and update_.enabled and not row.enabled:
        row.created_at = now  # alerts begin now: nothing found earlier is sent (D-089)
    for name in update_.model_fields_set:
        value = getattr(update_, name)
        if name == "reminders_enabled" and value is None:
            value = False  # the default
        setattr(row, name, value)
    _touch(row, now)
    session.flush()
    if "reminders_enabled" in update_.model_fields_set:
        from screed_api.applications.service import stop, sync_reminders  # avoid import cycle

        if row.reminders_enabled:
            if user_id not in wants_reminders(session, [user_id]):
                audit(session, REMINDERS_CHOSEN, user_id, now)
            for app in session.scalars(
                select(Application).where(Application.user_id == user_id).order_by(Application.id)
            ).all():
                sync_reminders(session, settings, app, now)
        else:
            for reminder in session.scalars(
                select(ApplicationReminder)
                .where(
                    ApplicationReminder.user_id == user_id,
                    ApplicationReminder.status.in_(ACTIVE_REMINDER_STATUSES),
                )
                .order_by(ApplicationReminder.id)
                .with_for_update()
            ).all():
                stop(reminder, "reminders_disabled", now)
    if not row.enabled:
        cancel_queued(session, user_id=user_id, reason="alerts_disabled", now=now)
    else:
        _reschedule_queued(session, settings, row, now)
    return row


def pause(
    session: Session, *, user_id: UUID, until: datetime, now: datetime
) -> UserNotificationSettings:
    if until <= now:
        raise NotificationError("pause end must be in the future", 422, "invalid_pause")
    if until > now + MAX_PAUSE:
        raise NotificationError("alerts can be paused for at most 90 days", 422, "invalid_pause")
    row = _ensure_row(session, user_id, now)
    row.paused_until = until
    _touch(row, now)
    return row


def resume(session: Session, *, user_id: UUID, now: datetime) -> UserNotificationSettings:
    row = _ensure_row(session, user_id, now)
    if row.paused_until is not None:
        # Keep when the pause ended: a reminder that fell due during it is not late.
        row.paused_until = min(row.paused_until, now)
    _touch(row, now)
    return row


# --- channels -------------------------------------------------------------------------


def active_channel(
    session: Session, user_id: UUID, channel: str = "telegram"
) -> NotificationChannel | None:
    return session.scalar(
        select(NotificationChannel).where(
            NotificationChannel.user_id == user_id,
            NotificationChannel.channel == channel,
            NotificationChannel.status == "active",
        )
    )


def telegram_channel(session: Session, user_id: UUID) -> NotificationChannel | None:
    """The user's current Telegram channel: active, else the latest blocked one
    still tied to a linked identity."""
    return session.scalar(
        select(NotificationChannel)
        .where(
            NotificationChannel.user_id == user_id,
            NotificationChannel.channel == "telegram",
            NotificationChannel.status.in_(("active", "blocked")),
            NotificationChannel.identity_id.is_not(None),
        )
        .order_by(
            (NotificationChannel.status == "active").desc(),
            NotificationChannel.status_changed_at.desc(),
        )
        .limit(1)
    )


def mark_channel_unreachable(
    session: Session, *, channel_id: UUID, reason: str, now: datetime
) -> None:
    """A permanent delivery failure (blocked bot, chat gone): stop deliveries
    and cancel what is queued. The user stays linked and can reactivate by
    messaging the bot again."""
    channel = session.get(NotificationChannel, channel_id, with_for_update=True)
    if channel is None or channel.status != "active":
        return
    channel.status, channel.status_reason, channel.status_changed_at = "blocked", reason, now
    cancel_queued(session, user_id=channel.user_id, reason=f"channel_{reason}", now=now)


def reactivate_channel(session: Session, *, user_id: UUID, chat_id: str, now: datetime) -> bool:
    """The user wrote to the bot again after a block: deliveries may resume."""
    channel = session.scalar(
        select(NotificationChannel)
        .where(
            NotificationChannel.user_id == user_id,
            NotificationChannel.channel == "telegram",
            NotificationChannel.status == "blocked",
            NotificationChannel.address == chat_id,
            NotificationChannel.identity_id.is_not(None),
        )
        .with_for_update()
    )
    if channel is None or active_channel(session, user_id) is not None:
        return False
    channel.status, channel.status_reason, channel.status_changed_at = "active", "resumed", now
    return True


# --- linking ---------------------------------------------------------------------------


@dataclass(frozen=True)
class IssuedLink:
    code: str
    deep_link: str
    expires_at: datetime


def create_link_challenge(
    session: Session, settings: Settings, *, user_id: UUID, now: datetime
) -> IssuedLink:
    if not settings.telegram_enabled or not settings.telegram_bot_username:
        raise NotificationError(
            "Telegram is not configured on this server", 503, "telegram_unavailable"
        )
    if telegram_identity(session, user_id) is not None:
        raise NotificationError(
            "A Telegram account is already linked; unlink it first", 409, "already_linked"
        )
    session.get(User, user_id, with_for_update=True)  # serialize per user
    recent = session.scalar(
        select(func.count()).where(
            TelegramLinkChallenge.user_id == user_id,
            TelegramLinkChallenge.created_at > now - timedelta(hours=1),
        )
    )
    if (recent or 0) >= LINK_CHALLENGES_PER_HOUR:
        raise NotificationError(
            "Too many linking attempts; try again later", 429, "too_many_link_attempts"
        )
    session.execute(
        update(TelegramLinkChallenge)
        .where(TelegramLinkChallenge.user_id == user_id, TelegramLinkChallenge.status == "pending")
        .values(status="superseded", resolved_at=now)
    )
    code = secrets.token_urlsafe(LINK_CODE_BYTES)
    expires_at = now + timedelta(minutes=settings.telegram_link_ttl_minutes)
    session.add(
        TelegramLinkChallenge(
            user_id=user_id,
            code_hash=tokens.digest(code),
            status="pending",
            created_at=now,
            expires_at=expires_at,
            failed_attempts=0,
        )
    )
    audit(session, "telegram_link_requested", user_id, now)
    return IssuedLink(
        code=code,
        deep_link=f"https://t.me/{settings.telegram_bot_username}?start={code}",
        expires_at=expires_at,
    )


def telegram_identity(session: Session, user_id: UUID) -> UserIdentity | None:
    return session.scalar(
        select(UserIdentity).where(
            UserIdentity.user_id == user_id, UserIdentity.provider == "telegram"
        )
    )


def user_for_telegram(session: Session, telegram_user_id: int | str) -> User | None:
    return session.scalar(
        select(User)
        .join(UserIdentity, UserIdentity.user_id == User.id)
        .where(
            UserIdentity.provider == "telegram",
            UserIdentity.provider_subject == str(telegram_user_id),
        )
    )


@dataclass(frozen=True)
class LinkOutcome:
    ok: bool
    reason: str  # linked | already_linked | invalid | expired | used | not_private | linked_elsewhere | account_has_other | account_inactive
    user_id: UUID | None = None


def consume_link(
    session: Session,
    settings: Settings,
    *,
    code: str,
    telegram_user_id: int,
    chat_id: int,
    chat_type: str,
    username: str | None,
    now: datetime,
) -> LinkOutcome:
    """Validate and atomically consume a link code presented in a ``/start``
    message. ``telegram_user_id`` comes from the webhook update (authenticated
    by the webhook secret), never from a client payload."""
    if not code or len(code) > 64:
        return LinkOutcome(False, "invalid")
    challenge = session.scalar(
        select(TelegramLinkChallenge)
        .where(TelegramLinkChallenge.code_hash == tokens.digest(code))
        .with_for_update()
    )
    if challenge is None:
        audit(session, "telegram_link_refused", None, now, reason="unknown_code")
        return LinkOutcome(False, "invalid")
    user_id = challenge.user_id
    if challenge.status != "pending":
        audit(session, "telegram_link_refused", user_id, now, reason=f"code_{challenge.status}")
        return LinkOutcome(False, "used")
    if challenge.expires_at <= now:
        challenge.status, challenge.resolved_at = "refused", now
        audit(session, "telegram_link_refused", user_id, now, reason="expired")
        return LinkOutcome(False, "expired")

    def refuse(reason: str) -> LinkOutcome:
        challenge.failed_attempts += 1
        if challenge.failed_attempts >= settings.telegram_link_max_failed_attempts:
            challenge.status, challenge.resolved_at = "refused", now
        audit(session, "telegram_link_refused", user_id, now, reason=reason)
        return LinkOutcome(False, reason, user_id)

    if chat_type != "private":
        return refuse("not_private")
    user = session.get(User, user_id)
    if user is None or user.status != "active":
        challenge.status, challenge.resolved_at = "refused", now
        audit(session, "telegram_link_refused", user_id, now, reason="account_inactive")
        return LinkOutcome(False, "account_inactive")
    # Refuse before releasing anything: a refused link must change no account.
    existing = telegram_identity(session, user_id)
    if existing is not None and existing.provider_subject != str(telegram_user_id):
        return refuse("account_has_other")
    owner = user_for_telegram(session, telegram_user_id)
    if owner is not None and owner.id != user_id:
        from screed_api.telegram.identity import is_disposable, release_disposable

        if not is_disposable(session, owner.id):
            return refuse("linked_elsewhere")
        release_disposable(session, owner.id, now, to=user_id)
    try:
        identity = link_identity(
            session,
            user_id=user_id,
            provider="telegram",
            subject=str(telegram_user_id),
            verified_at=now,
            now=now,
        )
    except IdentityAlreadyLinked:
        return refuse("linked_elsewhere")
    challenge.status, challenge.resolved_at = "consumed", now
    already = existing is not None
    channel = active_channel(session, user_id) or telegram_channel(session, user_id)
    if channel is not None and channel.status == "blocked":
        channel.status, channel.status_reason, channel.status_changed_at = "active", "relinked", now
    if channel is None:
        session.add(
            NotificationChannel(
                user_id=user_id,
                channel="telegram",
                identity_id=identity.id,
                address=str(chat_id),
                display_name=(username or None) and username[:64],
                status="active",
                created_at=now,
                status_changed_at=now,
            )
        )
    else:
        channel.address, channel.identity_id = str(chat_id), identity.id
    session.flush()
    audit(session, "telegram_linked", user_id, now)
    return LinkOutcome(True, "already_linked" if already else "linked", user_id)


def link_status(session: Session, *, user_id: UUID, now: datetime) -> dict[str, Any]:
    identity = telegram_identity(session, user_id)
    channel = telegram_channel(session, user_id) if identity else None
    pending = session.scalar(
        select(TelegramLinkChallenge)
        .where(
            TelegramLinkChallenge.user_id == user_id,
            TelegramLinkChallenge.status == "pending",
            TelegramLinkChallenge.expires_at > now,
        )
        .order_by(TelegramLinkChallenge.created_at.desc())
        .limit(1)
    )
    return {
        "linked": identity is not None,
        "linked_at": identity.verified_at if identity else None,
        "username": channel.display_name if channel else None,
        "channel_status": channel.status if channel else None,
        "channel_status_reason": channel.status_reason if channel else None,
        "pending_link_expires_at": pending.expires_at if pending else None,
    }


def unlink(session: Session, *, user_id: UUID, now: datetime, via: str) -> bool:
    """Remove the Telegram identity and stop deliveries. Keeps the account,
    preferences, saved jobs and notification history.

    Refused when Telegram is the only way to sign in: the next Telegram sign-in
    would open a new account, and nobody could reach or delete this one."""
    identity = telegram_identity(session, user_id)
    if identity is not None and not has_password(session, user_id):
        raise NotificationError(ONLY_SIGN_IN_METHOD, 409, "only_sign_in_method")
    channels = session.scalars(
        select(NotificationChannel)
        .where(
            NotificationChannel.user_id == user_id,
            NotificationChannel.channel == "telegram",
            NotificationChannel.status.in_(("active", "blocked")),
        )
        .with_for_update()
    ).all()
    if identity is None and not channels:
        return False
    for channel in channels:
        channel.status, channel.status_reason, channel.status_changed_at = (
            "revoked",
            "unlinked",
            now,
        )
    cancel_queued(session, user_id=user_id, reason="channel_revoked", now=now)
    session.execute(
        update(TelegramLinkChallenge)
        .where(TelegramLinkChallenge.user_id == user_id, TelegramLinkChallenge.status == "pending")
        .values(status="superseded", resolved_at=now)
    )
    if identity is not None:
        # After this, nothing ties the webhook records to the account, so a
        # later export or deletion could not find them.
        session.execute(
            update(TelegramUpdate)
            .where(TelegramUpdate.telegram_user_id == identity.provider_subject)
            .values(telegram_user_id=None)
        )
        session.execute(delete(UserIdentity).where(UserIdentity.id == identity.id))
    audit(session, "telegram_unlinked", user_id, now, via=via)
    return True

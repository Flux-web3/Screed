"""Telegram-first identity.

SCREED accounts are founded on a verified Telegram identity. A Telegram user
gets an account the first time they start the bot or open the Mini App; the
website signs in by asking the bot to approve the browser.

The Telegram user id is only ever taken from a verified source: a webhook
update (authenticated by the webhook secret) or Mini App ``initData``
(signature and freshness checked by ``telegram.initdata``). Never call these
functions with a client-asserted id.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from screed_api.auth import tokens
from screed_api.auth.service import audit
from screed_api.config import Settings
from screed_api.models import (
    Base,
    NotificationChannel,
    TelegramLoginRequest,
    User,
    UserIdentity,
)
from screed_api.notifications.service import active_channel, start_alerts, telegram_channel

LOGIN_CODE_PREFIX = "login_"
LOGIN_TTL = timedelta(minutes=5)
#: How long after expiry an already-approved request can still be collected.
LOGIN_POLL_GRACE = timedelta(minutes=1)
#: Words shown on the website and in the bot so the user can tell they are
#: approving their own browser. Short, distinct and easy to compare.
_CONFIRM_WORDS = (
    "AMBER", "BIRCH", "CEDAR", "DELTA", "EMBER", "FJORD", "GROVE", "HAVEN",
    "IVORY", "JADE", "KOALA", "LUNAR", "MAPLE", "NORTH", "OCEAN", "PIXEL",
    "QUARTZ", "RIVER", "SOLAR", "TIGER", "ULTRA", "VIVID", "WILLOW", "ZEBRA",
)  # fmt: skip


@dataclass(frozen=True)
class TelegramAccount:
    user: User
    created: bool


def _identity(session: Session, telegram_user_id: int) -> UserIdentity | None:
    return session.scalar(
        select(UserIdentity).where(
            UserIdentity.provider == "telegram",
            UserIdentity.provider_subject == str(telegram_user_id),
        )
    )


def ensure_account(
    session: Session,
    *,
    telegram_user_id: int,
    now: datetime,
    via: str,
    chat_id: int | None = None,
    username: str | None = None,
) -> TelegramAccount:
    """Return the account for a verified Telegram user, creating it if needed.

    ``chat_id`` is the user's private chat with the bot. When given, alert
    delivery to that chat is set up (Telegram only lets a bot message users who
    have started it, so the Mini App path passes ``None``).
    """
    identity = _identity(session, telegram_user_id)
    created = False
    if identity is None:
        try:
            with session.begin_nested():
                user = User(status="active", created_at=now, updated_at=now)
                session.add(user)
                session.flush()
                identity = UserIdentity(
                    user_id=user.id,
                    provider="telegram",
                    provider_subject=str(telegram_user_id),
                    verified_at=now,
                    created_at=now,
                )
                session.add(identity)
                session.flush()
            created = True
            audit(session, "account_created", user.id, now, via=via)
        except IntegrityError:
            # A concurrent update created it first.
            identity = _identity(session, telegram_user_id)
            if identity is None:
                raise
    user = session.get(User, identity.user_id)
    assert user is not None
    identity.last_used_at = now
    if chat_id is not None and user.status == "active":
        _ensure_channel(session, user.id, identity.id, chat_id, username, now)
        if active_channel(session, user.id) is not None:
            start_alerts(session, user.id, now)
    return TelegramAccount(user=user, created=created)


def _ensure_channel(
    session: Session,
    user_id: UUID,
    identity_id: UUID,
    chat_id: int,
    username: str | None,
    now: datetime,
) -> None:
    # Only set up delivery the first time; a blocked or unlinked channel is
    # reactivated by ``notifications.service.reactivate_channel`` (which tells
    # the user) or by relinking.
    if active_channel(session, user_id) is not None or telegram_channel(session, user_id):
        return
    session.add(
        NotificationChannel(
            user_id=user_id,
            channel="telegram",
            identity_id=identity_id,
            address=str(chat_id),
            display_name=(username or None) and username[:64],
            status="active",
            created_at=now,
            status_changed_at=now,
        )
    )
    session.flush()


#: Tables that do not count as "user data" when deciding whether a
#: Telegram-only account is empty: identity, sign-in, delivery plumbing and
#: the security audit trail.
_NON_DATA_TABLES = frozenset(
    {
        "auth_sessions",
        "auth_tokens",
        "notification_channels",
        "security_audit_events",
        "telegram_link_challenges",
        "telegram_login_requests",
        "user_identities",
        "user_notification_settings",
    }
)


def is_disposable(session: Session, user_id: UUID) -> bool:
    """True for an account created from Telegram that holds no user data and
    has no other way to sign in, so its Telegram identity can move to the
    account the user is linking without losing anything.

    The user row is locked first. Every insert that references a user takes a
    key-share lock on that row, so no record can be added to this account
    between this check and ``release_disposable`` in the same transaction.
    """
    if session.get(User, user_id, with_for_update=True, populate_existing=True) is None:
        return False
    for table in Base.metadata.sorted_tables:
        if table.name in _NON_DATA_TABLES or "user_id" not in table.c:
            continue
        if session.scalar(select(exists().where(table.c.user_id == user_id))):
            return False
    other_identity = session.scalar(
        select(exists().where(UserIdentity.user_id == user_id, UserIdentity.provider != "telegram"))
    )
    return not other_identity


def release_disposable(session: Session, user_id: UUID, now: datetime, *, to: UUID) -> None:
    """Delete an empty Telegram-only account so its identity can be linked to ``to``."""
    audit(session, "telegram_account_merged", to, now, released=str(user_id))
    session.execute(delete(User).where(User.id == user_id))
    session.flush()


# --- website sign-in approved from the bot ------------------------------------------------


@dataclass(frozen=True)
class LoginRequest:
    code: str
    poll_token: str
    confirm_word: str
    expires_at: datetime


def create_login_request(session: Session, *, now: datetime) -> LoginRequest:
    code = LOGIN_CODE_PREFIX + secrets.token_urlsafe(24)
    poll_token, poll_hash = tokens.new_token(tokens.ONE_TIME_PREFIX)
    word = secrets.choice(_CONFIRM_WORDS)
    expires_at = now + LOGIN_TTL
    session.add(
        TelegramLoginRequest(
            code_hash=tokens.digest(code),
            poll_hash=poll_hash,
            confirm_word=word,
            status="pending",
            created_at=now,
            expires_at=expires_at,
        )
    )
    session.flush()
    return LoginRequest(code=code, poll_token=poll_token, confirm_word=word, expires_at=expires_at)


def pending_login(session: Session, *, code: str, now: datetime) -> TelegramLoginRequest | None:
    """The pending, unexpired request a bot deep link refers to."""
    if not code.startswith(LOGIN_CODE_PREFIX) or len(code) > 64:
        return None
    request = session.scalar(
        select(TelegramLoginRequest)
        .where(TelegramLoginRequest.code_hash == tokens.digest(code))
        .with_for_update()
    )
    if request is None or request.status != "pending" or request.expires_at <= now:
        return None
    return request


def resolve_login(
    session: Session, *, request_id: UUID, user_id: UUID, approve: bool, now: datetime
) -> bool:
    """Approve or refuse a pending request from the bot. Returns True if it changed."""
    request = session.get(TelegramLoginRequest, request_id, with_for_update=True)
    if request is None or request.status != "pending" or request.expires_at <= now:
        return False
    request.status = "approved" if approve else "refused"
    request.user_id = user_id if approve else None
    request.resolved_at = now
    audit(
        session,
        "website_login_approved" if approve else "website_login_refused",
        user_id,
        now,
    )
    return True


@dataclass(frozen=True)
class PollResult:
    status: str  # pending | approved | expired | refused
    user_id: UUID | None = None


def poll_login(session: Session, *, poll_token: str, now: datetime) -> PollResult:
    """Exchange the website's poll token. An approved request is consumed once."""
    if not tokens.plausible(poll_token, tokens.ONE_TIME_PREFIX):
        return PollResult("expired")
    request = session.scalar(
        select(TelegramLoginRequest)
        .where(TelegramLoginRequest.poll_hash == tokens.digest(poll_token))
        .with_for_update()
    )
    if request is None or request.status == "consumed":
        return PollResult("expired")
    if request.status == "refused":
        return PollResult("refused")
    if request.status == "pending":
        return PollResult("expired" if request.expires_at <= now else "pending")
    user = session.get(User, request.user_id) if request.user_id else None
    request.status, request.resolved_at = "consumed", now
    if request.expires_at + LOGIN_POLL_GRACE <= now:
        # Approved but never collected: the browser gave up, so the approval lapses.
        return PollResult("expired")
    if user is None or user.status != "active":
        return PollResult("refused")
    return PollResult("approved", user.id)


def bot_username(settings: Settings) -> str | None:
    name = settings.telegram_bot_username
    return name.lstrip("@") if name else None

"""Account and authentication operations.

Every function works inside the caller's transaction and returns any email to
send; callers commit first and dispatch afterwards (``mailer.dispatch``).
Responses that could reveal whether an email address has an account
(registration, password-reset requests, login failures) are identical for
both cases, and unknown accounts still pay the cost of a password hash.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote
from uuid import UUID

from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from screed_api.auth import passwords, tokens
from screed_api.auth.errors import (
    AccountDisabled,
    AuthError,
    ConfirmationRequired,
    EmailNotVerified,
    IdentityAlreadyLinked,
    InvalidCredentials,
    InvalidInitData,
    InvalidToken,
    ReauthenticationRequired,
    TelegramNotConfigured,
    WrongPassword,
)
from screed_api.auth.mailer import OutboundEmail
from screed_api.config import Settings
from screed_api.models import (
    AuthSession,
    AuthToken,
    SecurityAuditEvent,
    TelegramUpdate,
    User,
    UserCredential,
    UserIdentity,
    UserProfile,
)
from screed_api.telegram import initdata

EMAIL_PATTERN = re.compile(
    r"^[^@\s]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*\.[A-Za-z]{2,63}$"
)
MAX_EMAIL_LENGTH = 254
SESSION_TOUCH_INTERVAL = timedelta(minutes=5)
#: Client label of sessions opened by the Mini App.
MINIAPP_CLIENT = "telegram-miniapp"
#: What someone without a password types to delete their account, and how
#: recently they must have signed in.
DELETION_CONFIRMATION = "DELETE"
DELETION_SIGN_IN_WINDOW = timedelta(minutes=15)
CLIENT_LABEL_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,59}$")


class InvalidEmail(ValueError):
    pass


__all__ = [
    "AuthError",
    "InvalidEmail",
    "Principal",
    "ReauthenticationRequired",
    "WrongPassword",
]


def normalize_email(value: str) -> str:
    """Trim and lowercase. The whole address is case-folded: providers treat
    local parts case-insensitively in practice, and one person must not be
    able to hold two accounts that differ only by case."""
    email = value.strip().lower()
    if len(email) > MAX_EMAIL_LENGTH or not EMAIL_PATTERN.fullmatch(email):
        raise InvalidEmail("invalid email address")
    return email


#: The user turned application reminders on. The settings column alone does not show
#: it: older code wrote ``true`` for users who never chose (D-097). Kept for as long
#: as the account exists.
REMINDERS_CHOSEN = "application_reminders_chosen"


def audit(
    session: Session, event_type: str, user_id: UUID | None, now: datetime, **details: Any
) -> None:
    """Record a security event. ``details`` must hold no secrets or free text."""
    session.add(
        SecurityAuditEvent(user_id=user_id, event_type=event_type, created_at=now, details=details)
    )


def _link(settings: Settings, path: str, token: str) -> str:
    return f"{settings.app_base_url.rstrip('/')}{path}?token={quote(token)}"


def _issue_one_time_token(
    session: Session,
    *,
    user_id: UUID,
    identity_id: UUID | None,
    purpose: str,
    ttl: timedelta,
    now: datetime,
) -> str:
    # A new token supersedes outstanding ones for the same purpose.
    session.execute(
        update(AuthToken)
        .where(
            AuthToken.user_id == user_id,
            AuthToken.purpose == purpose,
            AuthToken.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )
    plaintext, token_digest = tokens.new_token(tokens.ONE_TIME_PREFIX)
    session.add(
        AuthToken(
            user_id=user_id,
            identity_id=identity_id,
            purpose=purpose,
            token_hash=token_digest,
            created_at=now,
            expires_at=now + ttl,
        )
    )
    return plaintext


def _email_identity(session: Session, email: str) -> UserIdentity | None:
    return session.scalar(
        select(UserIdentity).where(
            UserIdentity.provider == "email", UserIdentity.provider_subject == email
        )
    )


# --- registration ----------------------------------------------------------------


@dataclass
class Outcome:
    user_id: UUID | None = None
    emails: list[OutboundEmail] = field(default_factory=list)


def register(
    session: Session,
    settings: Settings,
    *,
    email: str,
    password: str,
    display_name: str | None,
    now: datetime,
) -> Outcome:
    """Create an account, or — if the email is taken — notify its owner.

    Both paths return the same response to the client. The password is
    validated and hashed in both paths so their timing is comparable.
    """
    email = normalize_email(email)
    passwords.check_policy(password, min_length=settings.auth_password_min_length, email=email)
    password_hash = passwords.hash_password(password)

    existing = _email_identity(session, email)
    if existing is not None:
        audit(session, "registration_duplicate", existing.user_id, now)
        return Outcome(
            user_id=None,
            emails=[
                OutboundEmail(
                    "account_exists",
                    email,
                    {"reset_url": f"{settings.app_base_url.rstrip('/')}/auth/reset-password"},
                )
            ],
        )

    try:
        with session.begin_nested():
            user = User(status="active", created_at=now, updated_at=now)
            session.add(user)
            session.flush()
            identity = UserIdentity(
                user_id=user.id, provider="email", provider_subject=email, created_at=now
            )
            session.add(identity)
            session.add(
                UserCredential(
                    user_id=user.id, password_hash=password_hash, password_changed_at=now
                )
            )
            session.add(UserProfile(user_id=user.id, display_name=display_name))
            session.flush()
    except IntegrityError:
        # Lost a race with a concurrent registration for the same email.
        return Outcome(user_id=None)

    audit(session, "account_registered", user.id, now)
    token = _issue_one_time_token(
        session,
        user_id=user.id,
        identity_id=identity.id,
        purpose="email_verification",
        ttl=timedelta(hours=settings.auth_email_verification_ttl_hours),
        now=now,
    )
    audit(session, "email_verification_requested", user.id, now)
    return Outcome(
        user_id=user.id,
        emails=[
            OutboundEmail(
                "email_verification", email, {"url": _link(settings, "/auth/verify-email", token)}
            )
        ],
    )


# --- login and sessions ---------------------------------------------------------------


@dataclass(frozen=True)
class IssuedSession:
    token: str
    session: AuthSession


def _create_session(
    session: Session, settings: Settings, user_id: UUID, now: datetime, client_label: str | None
) -> IssuedSession:
    plaintext, token_digest = tokens.new_token(tokens.SESSION_PREFIX)
    record = AuthSession(
        user_id=user_id,
        token_hash=token_digest,
        created_at=now,
        expires_at=now + timedelta(hours=settings.auth_session_ttl_hours),
        last_used_at=now,
        client_label=client_label
        if client_label and CLIENT_LABEL_PATTERN.fullmatch(client_label)
        else None,
    )
    session.add(record)
    session.flush()
    # Bound the number of live sessions: revoke the oldest beyond the limit.
    live = session.scalars(
        select(AuthSession.id)
        .where(
            AuthSession.user_id == user_id,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > now,
        )
        .order_by(AuthSession.created_at.desc(), AuthSession.id.desc())
        .offset(settings.auth_max_sessions_per_user)
    ).all()
    if live:
        session.execute(
            update(AuthSession)
            .where(AuthSession.id.in_(live))
            .values(revoked_at=now, revoked_reason="session_limit")
        )
    return IssuedSession(plaintext, record)


def authenticate(
    session: Session,
    settings: Settings,
    *,
    email: str,
    password: str,
    now: datetime,
    client_label: str | None = None,
) -> IssuedSession:
    try:
        email = normalize_email(email)
    except InvalidEmail:
        passwords.verify_password(None, password)
        raise InvalidCredentials() from None
    identity = _email_identity(session, email)
    credential = (
        session.get(UserCredential, identity.user_id, with_for_update=True)
        if identity is not None
        else None
    )
    if identity is None or credential is None:
        passwords.verify_password(None, password)
        audit(session, "login_failed", None, now, reason="unknown_account")
        raise InvalidCredentials()

    if credential.locked_until is not None and credential.locked_until > now:
        passwords.verify_password(None, password)
        audit(session, "login_blocked", identity.user_id, now, reason="locked")
        raise InvalidCredentials()

    if not passwords.verify_password(credential.password_hash, password):
        credential.failed_login_count += 1
        reason = "bad_password"
        if credential.failed_login_count >= settings.auth_max_failed_logins:
            credential.locked_until = now + timedelta(minutes=settings.auth_lockout_minutes)
            credential.failed_login_count = 0
            reason = "bad_password_locked"
        audit(session, "login_failed", identity.user_id, now, reason=reason)
        raise InvalidCredentials()

    user = session.get(User, identity.user_id)
    if user is None or user.status != "active":
        audit(session, "login_blocked", identity.user_id, now, reason="disabled")
        raise AccountDisabled()
    if settings.auth_require_verified_email and identity.verified_at is None:
        audit(session, "login_blocked", identity.user_id, now, reason="email_not_verified")
        raise EmailNotVerified()

    credential.failed_login_count = 0
    credential.locked_until = None
    if passwords.needs_rehash(credential.password_hash):
        credential.password_hash = passwords.hash_password(password)
    user.last_login_at = now
    identity.last_used_at = now
    issued = _create_session(session, settings, user.id, now, client_label)
    audit(session, "login_succeeded", user.id, now, session_id=str(issued.session.id))
    return issued


def miniapp_login(
    session: Session, settings: Settings, *, raw_init_data: str, now: datetime
) -> IssuedSession:
    """Sign in from the Telegram Mini App with signed ``initData``.

    The signature and freshness are checked first (``telegram.initdata``); the
    Telegram user id is taken only from the signed payload. A Telegram user
    without an account gets one (Telegram is SCREED's identity foundation).
    """
    token = settings.telegram_bot_token
    if token is None:
        raise TelegramNotConfigured()
    try:
        init = initdata.validate(
            raw_init_data,
            bot_token=token.get_secret_value(),
            now=now,
            max_age_seconds=settings.telegram_init_data_max_age_seconds,
        )
    except initdata.InitDataError as error:
        audit(session, "miniapp_login_failed", None, now, reason=error.reason)
        raise InvalidInitData() from None
    # Telegram-first: a verified Telegram user who has no account yet gets one.
    from screed_api.telegram.identity import ensure_account

    user = ensure_account(session, telegram_user_id=init.user.id, now=now, via="miniapp").user
    if user.status != "active":
        audit(session, "miniapp_login_blocked", user.id, now, reason="disabled")
        raise AccountDisabled()
    user.last_login_at = now
    issued = _create_session(session, settings, user.id, now, MINIAPP_CLIENT)
    audit(
        session,
        "miniapp_login_succeeded",
        user.id,
        now,
        session_id=str(issued.session.id),
    )
    return issued


def issue_session(
    session: Session, settings: Settings, user_id: UUID, now: datetime, client_label: str
) -> IssuedSession:
    """Issue a session for an already-verified sign-in (e.g. approved in Telegram)."""
    user = session.get(User, user_id)
    if user is None or user.status != "active":
        raise AccountDisabled()
    user.last_login_at = now
    issued = _create_session(session, settings, user_id, now, client_label)
    audit(
        session,
        "login_succeeded",
        user_id,
        now,
        session_id=str(issued.session.id),
        via=client_label,
    )
    return issued


@dataclass(frozen=True)
class Principal:
    user_id: UUID
    session_id: UUID
    #: True when ``last_used_at`` was updated; the caller must commit.
    touched: bool = False
    #: Where this session was opened, for the user's own history: "web" or "miniapp".
    via: str = "web"


def resolve_session(
    session: Session, settings: Settings, token: str | None, now: datetime
) -> Principal | None:
    """Validate a bearer token. Returns ``None`` for any invalid token."""
    if not tokens.plausible(token, tokens.SESSION_PREFIX):
        return None
    row = session.execute(
        select(AuthSession, User.status)
        .join(User, User.id == AuthSession.user_id)
        .where(AuthSession.token_hash == tokens.digest(token))
    ).one_or_none()
    if row is None:
        return None
    record, user_status = row
    idle_limit = timedelta(hours=settings.auth_session_idle_timeout_hours)
    if (
        record.revoked_at is not None
        or record.expires_at <= now
        or record.last_used_at + idle_limit <= now
        or user_status != "active"
    ):
        return None
    via = "miniapp" if record.client_label == MINIAPP_CLIENT else "web"
    if now - record.last_used_at >= SESSION_TOUCH_INTERVAL:
        # Throttled so authenticated reads do not write on every request.
        session.execute(
            update(AuthSession).where(AuthSession.id == record.id).values(last_used_at=now)
        )
        return Principal(record.user_id, record.id, touched=True, via=via)
    return Principal(record.user_id, record.id, via=via)


def revoke_session(
    session: Session, *, user_id: UUID, session_id: UUID, now: datetime, reason: str
) -> bool:
    revoked = session.execute(
        update(AuthSession)
        .where(
            AuthSession.id == session_id,
            AuthSession.user_id == user_id,
            AuthSession.revoked_at.is_(None),
        )
        .values(revoked_at=now, revoked_reason=reason)
    ).rowcount
    if revoked:
        audit(session, "session_revoked", user_id, now, session_id=str(session_id), reason=reason)
    return bool(revoked)


def revoke_all_sessions(
    session: Session, *, user_id: UUID, now: datetime, reason: str, keep: UUID | None = None
) -> int:
    condition = [AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None)]
    if keep is not None:
        condition.append(AuthSession.id != keep)
    count = (
        session.execute(
            update(AuthSession).where(*condition).values(revoked_at=now, revoked_reason=reason)
        ).rowcount
        or 0
    )
    audit(session, "sessions_revoked", user_id, now, count=count, reason=reason)
    return count


# --- passwords ------------------------------------------------------------------------


def _primary_email(session: Session, user_id: UUID) -> UserIdentity | None:
    return session.scalar(
        select(UserIdentity).where(
            UserIdentity.user_id == user_id, UserIdentity.provider == "email"
        )
    )


def change_password(
    session: Session,
    settings: Settings,
    principal: Principal,
    *,
    current_password: str,
    new_password: str,
    now: datetime,
) -> Outcome:
    credential = session.get(UserCredential, principal.user_id, with_for_update=True)
    if credential is None or not passwords.verify_password(
        credential.password_hash, current_password
    ):
        audit(session, "password_change_failed", principal.user_id, now)
        raise WrongPassword("Current password is incorrect")
    identity = _primary_email(session, principal.user_id)
    email = identity.provider_subject if identity else None
    passwords.check_policy(new_password, min_length=settings.auth_password_min_length, email=email)
    credential.password_hash = passwords.hash_password(new_password)
    credential.password_changed_at = now
    revoke_all_sessions(
        session,
        user_id=principal.user_id,
        now=now,
        reason="password_changed",
        keep=principal.session_id,
    )
    audit(session, "password_changed", principal.user_id, now)
    emails = [OutboundEmail("password_changed", email, {})] if email else []
    return Outcome(user_id=principal.user_id, emails=emails)


def request_password_reset(
    session: Session, settings: Settings, *, email: str, now: datetime
) -> Outcome:
    """Issue a reset link if the account exists and is active; silent otherwise."""
    try:
        email = normalize_email(email)
    except InvalidEmail:
        return Outcome()
    identity = _email_identity(session, email)
    if identity is None:
        return Outcome()
    user = session.get(User, identity.user_id)
    if user is None or user.status != "active":
        audit(session, "password_reset_refused", identity.user_id, now, reason="disabled")
        return Outcome()
    token = _issue_one_time_token(
        session,
        user_id=user.id,
        identity_id=identity.id,
        purpose="password_reset",
        ttl=timedelta(minutes=settings.auth_password_reset_ttl_minutes),
        now=now,
    )
    audit(session, "password_reset_requested", user.id, now)
    return Outcome(
        user_id=user.id,
        emails=[
            OutboundEmail(
                "password_reset", email, {"url": _link(settings, "/auth/reset-password", token)}
            )
        ],
    )


def _consume(session: Session, token: str, purpose: str, now: datetime) -> AuthToken:
    if not tokens.plausible(token, tokens.ONE_TIME_PREFIX):
        raise InvalidToken()
    record = session.scalar(
        select(AuthToken)
        .where(AuthToken.token_hash == tokens.digest(token), AuthToken.purpose == purpose)
        .with_for_update()
    )
    if record is None or record.consumed_at is not None or record.expires_at <= now:
        raise InvalidToken()
    record.consumed_at = now
    return record


def complete_password_reset(
    session: Session, settings: Settings, *, token: str, new_password: str, now: datetime
) -> Outcome:
    record = _consume(session, token, "password_reset", now)
    user = session.get(User, record.user_id)
    if user is None or user.status != "active":
        raise InvalidToken()
    identity = session.get(UserIdentity, record.identity_id) if record.identity_id else None
    email = identity.provider_subject if identity else None
    passwords.check_policy(new_password, min_length=settings.auth_password_min_length, email=email)
    credential = session.get(UserCredential, user.id, with_for_update=True)
    hashed = passwords.hash_password(new_password)
    if credential is None:
        session.add(UserCredential(user_id=user.id, password_hash=hashed, password_changed_at=now))
    else:
        credential.password_hash = hashed
        credential.password_changed_at = now
        credential.failed_login_count = 0
        credential.locked_until = None
    if identity is not None and identity.verified_at is None:
        identity.verified_at = now  # the reset link proved control of the address
    revoke_all_sessions(session, user_id=user.id, now=now, reason="password_reset")
    audit(session, "password_reset_completed", user.id, now)
    emails = [OutboundEmail("password_changed", email, {})] if email else []
    return Outcome(user_id=user.id, emails=emails)


# --- email verification ---------------------------------------------------------------


def request_email_verification(
    session: Session, settings: Settings, principal: Principal, now: datetime
) -> Outcome:
    identity = _primary_email(session, principal.user_id)
    if identity is None or identity.verified_at is not None:
        return Outcome(user_id=principal.user_id)
    token = _issue_one_time_token(
        session,
        user_id=principal.user_id,
        identity_id=identity.id,
        purpose="email_verification",
        ttl=timedelta(hours=settings.auth_email_verification_ttl_hours),
        now=now,
    )
    audit(session, "email_verification_requested", principal.user_id, now)
    return Outcome(
        user_id=principal.user_id,
        emails=[
            OutboundEmail(
                "email_verification",
                identity.provider_subject,
                {"url": _link(settings, "/auth/verify-email", token)},
            )
        ],
    )


def confirm_email_verification(session: Session, *, token: str, now: datetime) -> UUID:
    record = _consume(session, token, "email_verification", now)
    identity = session.get(UserIdentity, record.identity_id) if record.identity_id else None
    if identity is None or identity.user_id != record.user_id:
        raise InvalidToken()
    if identity.verified_at is None:
        identity.verified_at = now
    audit(session, "email_verified", record.user_id, now)
    return record.user_id


# --- identities ------------------------------------------------------------------------


def link_identity(
    session: Session,
    *,
    user_id: UUID,
    provider: str,
    subject: str,
    verified_at: datetime,
    now: datetime,
) -> UserIdentity:
    """Attach an external identity whose ownership a provider-specific
    verifier has *already proven* (for Telegram: validated login or Mini App
    init data). Never call this with client-asserted identifiers.

    Idempotent for the same account; raises ``IdentityAlreadyLinked`` if the
    identity belongs to another account or the account already has a
    different identity for this provider.
    """
    if provider not in ("email", "telegram", "oauth"):
        raise ValueError(f"unsupported identity provider {provider!r}")
    subject = normalize_email(subject) if provider == "email" else subject.strip()
    if not subject or len(subject) > 320:
        raise ValueError("invalid provider subject")
    existing = session.scalar(
        select(UserIdentity).where(
            UserIdentity.provider == provider, UserIdentity.provider_subject == subject
        )
    )
    if existing is not None:
        if existing.user_id != user_id:
            audit(session, "identity_link_refused", user_id, now, provider=provider)
            raise IdentityAlreadyLinked()
        return existing
    identity = UserIdentity(
        user_id=user_id,
        provider=provider,
        provider_subject=subject,
        verified_at=verified_at,
        created_at=now,
    )
    try:
        with session.begin_nested():
            session.add(identity)
            session.flush()
    except IntegrityError:
        audit(session, "identity_link_refused", user_id, now, provider=provider)
        raise IdentityAlreadyLinked() from None
    audit(session, "identity_linked", user_id, now, provider=provider)
    return identity


# --- account status and deletion ---------------------------------------------------------


def set_account_status(session: Session, *, user_id: UUID, status: str, now: datetime) -> bool:
    user = session.get(User, user_id, with_for_update=True)
    if user is None:
        return False
    if user.status != status:
        user.status = status
        user.status_changed_at = now
        if status != "active":
            revoke_all_sessions(session, user_id=user_id, now=now, reason=f"account_{status}")
        audit(session, f"account_{status}", user_id, now, actor="operator")
    return True


def has_password(session: Session, user_id: UUID) -> bool:
    return bool(session.scalar(select(exists().where(UserCredential.user_id == user_id))))


def delete_account(
    session: Session,
    principal: Principal,
    *,
    password: str | None,
    confirm: str | None,
    now: datetime,
) -> None:
    """Permanently delete the account and all personal data (cascade).

    An account with a password must give it. An account without one (created
    from Telegram) has nothing to type that proves who is asking, so it must
    confirm in words from a session opened in the last
    ``DELETION_SIGN_IN_WINDOW``: without a password, every session was opened
    by a sign-in Telegram verified.

    Deleting the user removes every session, so all devices are signed out.
    Audit events survive with ``user_id`` set to NULL; they hold no personal
    data. Catalogue data (jobs, companies) is unaffected.
    """
    # Every insert that references a user takes a key-share lock on this row, so
    # nothing can be added to the account between here and the delete.
    user = session.get(User, principal.user_id, with_for_update=True, populate_existing=True)
    if user is None:  # a concurrent request deleted it first
        return
    credential = session.get(UserCredential, user.id)
    if credential is not None:
        if password is None or not passwords.verify_password(credential.password_hash, password):
            audit(session, "account_deletion_failed", user.id, now, reason="wrong_password")
            raise WrongPassword()
    else:
        if confirm != DELETION_CONFIRMATION:
            raise ConfirmationRequired()
        opened_at = session.scalar(
            select(AuthSession.created_at).where(AuthSession.id == principal.session_id)
        )
        if opened_at is None or now - opened_at > DELETION_SIGN_IN_WINDOW:
            audit(session, "account_deletion_failed", user.id, now, reason="sign_in_too_old")
            raise ReauthenticationRequired()
    erase_account(session, user_id=user.id, now=now)


def erase_account(session: Session, *, user_id: UUID, now: datetime, **details: Any) -> None:
    """Delete an account and all its data. The caller has decided that it may."""
    # Webhook records are kept by Telegram user id, not account id. The rows stay
    # until they age out so a repeated update is still ignored, but not whose they were.
    telegram_ids = session.scalars(
        select(UserIdentity.provider_subject).where(
            UserIdentity.user_id == user_id, UserIdentity.provider == "telegram"
        )
    ).all()
    if telegram_ids:
        session.execute(
            update(TelegramUpdate)
            .where(TelegramUpdate.telegram_user_id.in_(telegram_ids))
            .values(telegram_user_id=None)
        )
    audit(session, "account_deleted", user_id, now, **details)
    session.flush()
    session.execute(delete(User).where(User.id == user_id))


def prune_auth_records(
    session: Session, *, now: datetime, audit_retention: timedelta
) -> dict[str, int]:
    """Delete expired/revoked sessions and tokens and old audit events."""
    grace = timedelta(days=7)
    sessions = (
        session.execute(
            delete(AuthSession).where(
                func.coalesce(AuthSession.revoked_at, AuthSession.expires_at) < now - grace
            )
        ).rowcount
        or 0
    )
    one_time = (
        session.execute(
            delete(AuthToken).where(
                func.coalesce(AuthToken.consumed_at, AuthToken.expires_at) < now - grace
            )
        ).rowcount
        or 0
    )
    events = (
        session.execute(
            delete(SecurityAuditEvent).where(
                SecurityAuditEvent.created_at < now - audit_retention,
                (SecurityAuditEvent.event_type != REMINDERS_CHOSEN)
                | SecurityAuditEvent.user_id.is_(None),
            )
        ).rowcount
        or 0
    )
    return {
        "auth_sessions_deleted": sessions,
        "auth_tokens_deleted": one_time,
        "audit_events_deleted": events,
    }

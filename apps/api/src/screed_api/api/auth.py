"""/v1/auth — registration, login, logout, password reset, email verification.

Every endpoint that accepts credentials or account identifiers is
rate-limited per client (``AUTH_RATE_LIMIT_PER_MINUTE``). Registration and
password-reset requests return the same 202 response whether or not the email
already has an account; login failures are always the same 401.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from screed_api.api.account_schemas import (
    Accepted,
    EmailRequest,
    LoginRequest,
    MiniAppLoginRequest,
    PasswordResetConfirm,
    RegisterRequest,
    SessionToken,
    TokenRequest,
)
from screed_api.api.deps import (
    AuthThrottle,
    DbDep,
    MailerDep,
    NowDep,
    PrincipalDep,
    RegisterThrottle,
    SettingsDep,
    client_ip,
    commit,
    throttle,
)
from screed_api.auth import service
from screed_api.auth.errors import TelegramNotConfigured
from screed_api.auth.mailer import Mailer, delivery_mode, dispatch
from screed_api.telegram import identity

router = APIRouter(prefix="/v1/auth", tags=["auth"])

REGISTER_MESSAGE = (
    "If this email can be used, the account is ready: sign in, and check your inbox "
    "to verify your address."
)
RESET_MESSAGE = "If an account exists for this email, a reset link has been sent."
#: Batch 7: never claim an email was sent when delivery is not configured.
REGISTER_MESSAGE_NO_EMAIL = (
    "If this email can be used, the account is ready: sign in. Email verification is "
    "not available yet, so no email was sent."
)
RESET_MESSAGE_NO_EMAIL = (
    "Password reset by email is not available yet on this server, so no email was sent."
)
VERIFY_MESSAGE = "If your email is not yet verified, a new link has been sent."
VERIFY_MESSAGE_NO_EMAIL = "Email verification is not available yet, so no email was sent."


def accepted(mailer: Mailer, message: str, unavailable_message: str) -> Accepted:
    mode = delivery_mode(mailer)
    return Accepted(
        message=unavailable_message if mode == "unavailable" else message,
        email_delivery=mode,
    )


def miniapp_throttle(request: Request, settings: SettingsDep) -> None:
    """Hourly per-client budget for Mini App sign-in, on top of the auth limit."""
    throttle(
        request,
        "telegram_login",
        client_ip(request, settings.api_trust_proxy_headers, settings.relay_secret()),
        settings.telegram_rate_limit_per_hour,
        3600.0,
    )


@router.post(
    "/register",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=Accepted,
    dependencies=[AuthThrottle, RegisterThrottle],
    summary="Create an account (enumeration-safe)",
)
def register(
    body: RegisterRequest, db: DbDep, settings: SettingsDep, mailer: MailerDep, now: NowDep
) -> Accepted:
    outcome = service.register(
        db,
        settings,
        email=body.email,
        password=body.password,
        display_name=body.display_name.strip() if body.display_name else None,
        now=now,
    )
    commit(db, settings)
    dispatch(mailer, outcome.emails)
    return accepted(mailer, REGISTER_MESSAGE, REGISTER_MESSAGE_NO_EMAIL)


@router.post(
    "/login",
    response_model=SessionToken,
    dependencies=[AuthThrottle],
    summary="Exchange email and password for a session token",
)
def login(body: LoginRequest, db: DbDep, settings: SettingsDep, now: NowDep) -> SessionToken:
    try:
        issued = service.authenticate(
            db,
            settings,
            email=body.email,
            password=body.password,
            now=now,
            client_label=body.client_label,
        )
    except service.AuthError:
        # Failed attempts, lockout counters and their audit events must persist.
        commit(db, settings)
        raise
    commit(db, settings)
    return SessionToken(
        access_token=issued.token,
        session_id=issued.session.id,
        expires_at=issued.session.expires_at,
    )


@router.post(
    "/telegram/miniapp",
    response_model=SessionToken,
    dependencies=[AuthThrottle, Depends(miniapp_throttle)],
    summary="Exchange signed Telegram Mini App init data for a session",
    responses={
        401: {"description": "Init data invalid, tampered or expired"},
        403: {"description": "The account is disabled"},
        503: {"description": "Telegram is not configured on this server"},
    },
)
def telegram_miniapp_login(
    body: MiniAppLoginRequest, db: DbDep, settings: SettingsDep, now: NowDep
) -> SessionToken:
    try:
        issued = service.miniapp_login(db, settings, raw_init_data=body.init_data, now=now)
    except service.AuthError:
        commit(db, settings)  # failed attempts are audited
        raise
    commit(db, settings)
    return SessionToken(
        access_token=issued.token,
        session_id=issued.session.id,
        expires_at=issued.session.expires_at,
    )


class TelegramLoginStart(BaseModel):
    deep_link: str
    poll_token: str
    confirm_word: str
    expires_at: datetime


class TelegramLoginPoll(BaseModel):
    poll_token: str = Field(min_length=1, max_length=128)


class TelegramLoginPending(BaseModel):
    status: Literal["pending"] = "pending"


@router.post(
    "/telegram/login",
    response_model=TelegramLoginStart,
    status_code=status.HTTP_201_CREATED,
    dependencies=[AuthThrottle],
    summary="Start a website sign-in that the user approves in the Telegram bot",
    responses={503: {"description": "Telegram is not configured on this server"}},
)
def telegram_login_start(db: DbDep, settings: SettingsDep, now: NowDep) -> TelegramLoginStart:
    bot = identity.bot_username(settings)
    if bot is None or not settings.telegram_enabled:
        raise TelegramNotConfigured()
    request = identity.create_login_request(db, now=now)
    commit(db, settings)
    return TelegramLoginStart(
        deep_link=f"https://t.me/{bot}?start={request.code}",
        poll_token=request.poll_token,
        confirm_word=request.confirm_word,
        expires_at=request.expires_at,
    )


@router.post(
    "/telegram/login/poll",
    response_model=SessionToken,
    responses={
        202: {"model": TelegramLoginPending, "description": "Not approved yet"},
        403: {"description": "Refused in Telegram, or the account is disabled"},
        410: {"description": "Expired or already used"},
    },
    summary="Exchange an approved Telegram sign-in for a session",
)
def telegram_login_poll(
    body: TelegramLoginPoll, db: DbDep, settings: SettingsDep, now: NowDep
) -> Any:
    result = identity.poll_login(db, poll_token=body.poll_token, now=now)
    if result.status == "pending":
        return JSONResponse(status_code=202, content={"status": "pending"})
    if result.status == "approved" and result.user_id is not None:
        issued = service.issue_session(db, settings, result.user_id, now, "telegram-web")
        commit(db, settings)
        return SessionToken(
            access_token=issued.token,
            session_id=issued.session.id,
            expires_at=issued.session.expires_at,
        )
    commit(db, settings)
    if result.status == "refused":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Sign-in was declined in Telegram.")
    raise HTTPException(status.HTTP_410_GONE, "This sign-in request expired. Start again.")


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, summary="Revoke this session")
def logout(principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep) -> Response:
    service.revoke_session(
        db, user_id=principal.user_id, session_id=principal.session_id, now=now, reason="logout"
    )
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT, summary="Revoke every session")
def logout_all(principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep) -> Response:
    service.revoke_all_sessions(db, user_id=principal.user_id, now=now, reason="logout_all")
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/password-reset/request",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=Accepted,
    dependencies=[AuthThrottle],
    summary="Send a password-reset link (enumeration-safe)",
)
def request_password_reset(
    request: Request,
    body: EmailRequest,
    db: DbDep,
    settings: SettingsDep,
    mailer: MailerDep,
    now: NowDep,
) -> Accepted:
    # Per-address budget (keyed by an HMAC of the address): one inbox cannot be
    # flooded with reset emails from many client addresses.
    try:
        address = service.normalize_email(body.email)
    except service.InvalidEmail:
        address = body.email.strip().lower()  # still 202 below: enumeration-safe
    throttle(request, "reset_email", address, 5, 3600.0)
    outcome = service.request_password_reset(db, settings, email=body.email, now=now)
    commit(db, settings)
    dispatch(mailer, outcome.emails)
    return accepted(mailer, RESET_MESSAGE, RESET_MESSAGE_NO_EMAIL)


@router.post(
    "/password-reset/confirm",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[AuthThrottle],
    summary="Set a new password with a reset token; signs out every session",
)
def confirm_password_reset(
    body: PasswordResetConfirm, db: DbDep, settings: SettingsDep, mailer: MailerDep, now: NowDep
) -> Response:
    outcome = service.complete_password_reset(
        db, settings, token=body.token, new_password=body.new_password, now=now
    )
    commit(db, settings)
    dispatch(mailer, outcome.emails)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/email-verification/request",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=Accepted,
    dependencies=[AuthThrottle],
    summary="Send a new verification link to the account's email",
)
def request_email_verification(
    principal: PrincipalDep, db: DbDep, settings: SettingsDep, mailer: MailerDep, now: NowDep
) -> Accepted:
    outcome = service.request_email_verification(db, settings, principal, now)
    commit(db, settings)
    dispatch(mailer, outcome.emails)
    return accepted(mailer, VERIFY_MESSAGE, VERIFY_MESSAGE_NO_EMAIL)


@router.post(
    "/email-verification/confirm",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[AuthThrottle],
    summary="Verify an email address with a verification token",
)
def confirm_email_verification(
    body: TokenRequest, db: DbDep, settings: SettingsDep, now: NowDep
) -> Response:
    service.confirm_email_verification(db, token=body.token, now=now)
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

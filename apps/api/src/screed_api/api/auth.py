"""/v1/auth — registration, login, logout, password reset, email verification.

Every endpoint that accepts credentials or account identifiers is
rate-limited per client (``AUTH_RATE_LIMIT_PER_MINUTE``). Registration and
password-reset requests return the same 202 response whether or not the email
already has an account; login failures are always the same 401.
"""

from __future__ import annotations

from fastapi import APIRouter, status
from fastapi.responses import Response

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
    SettingsDep,
    commit,
)
from screed_api.auth import service
from screed_api.auth.mailer import dispatch

router = APIRouter(prefix="/v1/auth", tags=["auth"])

REGISTER_MESSAGE = (
    "If this email can be used, the account is ready: sign in, and check your inbox "
    "to verify your address."
)
RESET_MESSAGE = "If an account exists for this email, a reset link has been sent."


@router.post(
    "/register",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=Accepted,
    dependencies=[AuthThrottle],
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
    return Accepted(message=REGISTER_MESSAGE)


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
    dependencies=[AuthThrottle],
    summary="Exchange signed Telegram Mini App init data for a session (linked accounts only)",
    responses={
        401: {"description": "Init data invalid, tampered or expired"},
        403: {"description": "Telegram not linked to an account, or the account is disabled"},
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
    body: EmailRequest, db: DbDep, settings: SettingsDep, mailer: MailerDep, now: NowDep
) -> Accepted:
    outcome = service.request_password_reset(db, settings, email=body.email, now=now)
    commit(db, settings)
    dispatch(mailer, outcome.emails)
    return Accepted(message=RESET_MESSAGE)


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
    return Accepted(message="If your email is not yet verified, a new link has been sent.")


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

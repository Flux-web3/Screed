"""Shared API dependencies: settings, bounded DB sessions, admin authorization."""

from __future__ import annotations

import hmac
from collections.abc import Callable, Generator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from screed_api.api.ratelimit import client_ip, retry_after
from screed_api.auth.mailer import Mailer, NullMailer
from screed_api.auth.service import Principal, resolve_session
from screed_api.config import Settings
from screed_api.db.session import get_session_factory


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


SettingsDep = Annotated[Settings, Depends(get_app_settings)]


def get_read_session(request: Request, settings: SettingsDep) -> Generator[Session, None, None]:
    """Request-scoped session whose transaction carries a statement timeout.

    ``set_config(..., is_local => true)`` is transaction-scoped, so it is safe
    behind Neon's transaction-mode connection pooler. The engine is created
    lazily on first use (or injected via ``app.state.session_factory``).
    """
    factory = getattr(request.app.state, "session_factory", None) or get_session_factory()
    session = factory()
    try:
        apply_statement_timeout(session, settings)
        yield session
    finally:
        session.rollback()
        session.close()


DbDep = Annotated[Session, Depends(get_read_session)]


def apply_statement_timeout(session: Session, settings: Settings) -> None:
    """Transaction-local; call again after a commit starts a new transaction."""
    session.execute(
        text("SELECT set_config('statement_timeout', :ms, true)"),
        {"ms": str(settings.api_statement_timeout_ms)},
    )


def commit(session: Session, settings: Settings) -> None:
    session.commit()
    apply_statement_timeout(session, settings)


def get_now(request: Request) -> datetime:
    """Current UTC time; tests may inject ``app.state.clock``."""
    clock: Callable[[], datetime] | None = getattr(request.app.state, "clock", None)
    return clock() if clock is not None else datetime.now(UTC)


NowDep = Annotated[datetime, Depends(get_now)]


def get_mailer(request: Request) -> Mailer:
    return getattr(request.app.state, "mailer", None) or NullMailer()


MailerDep = Annotated[Mailer, Depends(get_mailer)]


def get_principal(
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
    authorization: Annotated[str | None, Header()] = None,
) -> Principal:
    """Authenticated user from an ``Authorization: Bearer <session token>`` header."""
    scheme, _, token = (authorization or "").partition(" ")
    principal = resolve_session(
        db, settings, token.strip() if scheme.lower() == "bearer" else None, now
    )
    if principal is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if principal.touched:
        commit(db, settings)
    return principal


PrincipalDep = Annotated[Principal, Depends(get_principal)]


def get_viewer(
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
    authorization: Annotated[str | None, Header()] = None,
) -> Principal | None:
    """The signed-in user of a public page, or ``None``. A session that has ended reads
    the page as a visitor does; it is not an error."""
    if not authorization:
        return None
    try:
        return get_principal(db, settings, now, authorization)
    except HTTPException:
        return None


ViewerDep = Annotated[Principal | None, Depends(get_viewer)]


def throttle(request: Request, name: str, key: str, limit: int, period_seconds: float) -> None:
    """Shared (all API instances) limit for a sensitive operation; 429 with Retry-After.

    ``key`` is hashed before storage (see ``screed_api.ratelimit``).
    """
    if limit <= 0:
        return
    wait = request.app.state.rate_limiter.hit(name, key, limit, int(period_seconds))
    if wait > 0:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many requests; try again later",
            headers={"Retry-After": retry_after(wait)},
        )


def auth_throttle(request: Request, settings: SettingsDep) -> None:
    """Per-client limit shared by register/login/reset/verification endpoints."""
    throttle(
        request,
        "auth",
        client_ip(request, settings.api_trust_proxy_headers, settings.relay_secret()),
        settings.auth_rate_limit_per_minute,
        60.0,
    )


AuthThrottle = Depends(auth_throttle)


def register_throttle(request: Request, settings: SettingsDep) -> None:
    """A-1: registration attempts per client IP per rolling hour (shared limiter)."""
    throttle(
        request,
        "register",
        client_ip(request, settings.api_trust_proxy_headers, settings.relay_secret()),
        settings.auth_register_limit_per_hour,
        3600.0,
    )


RegisterThrottle = Depends(register_throttle)


def require_admin(
    settings: SettingsDep, authorization: Annotated[str | None, Header()] = None
) -> None:
    """Bearer-token guard for operational endpoints.

    When ``ADMIN_API_TOKEN`` is unset the endpoints respond 404, so their
    existence is not advertised. Interim mechanism until user identity and
    roles arrive (Batch 3).
    """
    if settings.admin_api_token is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    expected = settings.admin_api_token.get_secret_value()
    scheme, _, supplied = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(supplied.encode(), expected.encode()):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Invalid or missing admin token",
            headers={"WWW-Authenticate": "Bearer"},
        )


AdminDep = Depends(require_admin)

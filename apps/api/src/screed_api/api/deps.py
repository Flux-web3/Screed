"""Shared API dependencies: settings, bounded DB sessions, admin authorization."""

from __future__ import annotations

import hmac
from collections.abc import Generator
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import text
from sqlalchemy.orm import Session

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
        session.execute(
            text("SELECT set_config('statement_timeout', :ms, true)"),
            {"ms": str(settings.api_statement_timeout_ms)},
        )
        yield session
    finally:
        session.rollback()
        session.close()


DbDep = Annotated[Session, Depends(get_read_session)]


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

"""Health routes (Batch 7: liveness, readiness, capabilities).

* ``GET /health/live`` — the process can serve requests. Never touches the
  database, so a Neon cold start or outage does not get the process restarted.
* ``GET /health/ready`` — required dependencies and configuration are usable:
  the database answers, its schema is at the code's migration head, and the
  configuration passes the production safety checks. 503 otherwise. Reports
  check names and states only — no URLs, revisions, hosts or error text.
* ``GET /v1/capabilities`` — what this deployment can do for users (email
  delivery, Telegram), so clients never imply a capability that is off.

Operational health (worker, ingestion, notification backlog) is under the
admin API: ``GET /v1/admin/health``.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from screed_api import __version__
from screed_api.api.deps import get_mailer
from screed_api.auth.mailer import delivery_mode
from screed_api.config import Settings
from screed_api.db.migration_state import (
    current_revision,
    expected_migration_head,
    migration_state,
)
from screed_api.db.session import get_session_factory

logger = logging.getLogger("screed.health")
router = APIRouter(tags=["health"])
READINESS_TIMEOUT_MS = 2000


def database_checks(request: Request) -> dict[str, str]:
    factory = getattr(request.app.state, "session_factory", None)
    try:
        factory = factory or get_session_factory()
        with factory() as session:
            session.execute(
                text("SELECT set_config('statement_timeout', :ms, true)"),
                {"ms": str(READINESS_TIMEOUT_MS)},
            )
            session.execute(text("SELECT 1"))
            current = current_revision(session)
    except (SQLAlchemyError, RuntimeError) as error:
        # RuntimeError: DATABASE_URL unset. Log the class only (no URL).
        logger.warning("readiness: database unavailable", extra={"error": type(error).__name__})
        return {"database": "unavailable", "migrations": "unknown"}
    return {"database": "ok", "migrations": migration_state(current, expected_migration_head())}


_COMMIT = re.compile(r"[0-9a-fA-F]{7,40}")


def deployed_commit() -> str | None:
    """The commit this process runs: ``SCREED_RELEASE_COMMIT``, which the gated
    deploy workflow sets, else Vercel's ``VERCEL_GIT_COMMIT_SHA``. Lets a deploy
    confirm the new release is the one serving. The repository is public, so
    the commit id is not sensitive."""
    value = os.environ.get("SCREED_RELEASE_COMMIT") or os.environ.get("VERCEL_GIT_COMMIT_SHA") or ""
    return value.lower() if _COMMIT.fullmatch(value) else None


@router.get("/health/live", name="liveness")
def liveness() -> dict[str, str | None]:
    """Report that the API process can accept requests without touching Neon."""
    return {"status": "ok", "service": "screed-api", "commit": deployed_commit()}


@router.get("/health/ready", name="readiness")
def readiness(request: Request) -> JSONResponse:
    settings: Settings = request.app.state.settings
    checks = database_checks(request)
    checks["configuration"] = "ok" if not settings.production_problems() else "invalid"
    ready = all(value == "ok" for value in checks.values())
    body: dict[str, Any] = {
        "status": "ready" if ready else "not_ready",
        "service": "screed-api",
        "version": __version__,
        "checks": checks,
    }
    return JSONResponse(body, status_code=200 if ready else 503)


@router.get("/v1/capabilities", tags=["service"], summary="What this deployment can do")
def capabilities(request: Request) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    return {
        "email_delivery": delivery_mode(get_mailer(request)),
        "telegram_bot": settings.telegram_enabled,
        "telegram_bot_username": settings.telegram_bot_username
        if settings.telegram_enabled
        else None,
    }

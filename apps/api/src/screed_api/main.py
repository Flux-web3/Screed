"""FastAPI application factory and ASGI entry point."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.requests import Request
from starlette.responses import Response

from screed_api import __version__
from screed_api.api.admin import router as admin_router
from screed_api.api.applications import router as applications_router
from screed_api.api.auth import router as auth_router
from screed_api.api.candidate import router as candidate_router
from screed_api.api.catalogue import router as catalogue_router
from screed_api.api.documents import router as documents_router
from screed_api.api.health import router as health_router
from screed_api.api.hidden_jobs import router as hidden_jobs_router
from screed_api.api.jobs import router as jobs_router
from screed_api.api.matches import router as matches_router
from screed_api.api.me import router as me_router
from screed_api.api.not_interested_jobs import router as not_interested_jobs_router
from screed_api.api.notifications_api import router as notifications_router
from screed_api.api.owner import router as owner_router
from screed_api.api.preferences_api import router as preferences_router
from screed_api.api.prep import router as prep_router
from screed_api.api.ratelimit import RateLimitMiddleware
from screed_api.api.saved_jobs import router as saved_jobs_router
from screed_api.api.saved_searches import router as saved_searches_router
from screed_api.api.support import router as support_router
from screed_api.api.telegram_webhook import router as telegram_webhook_router
from screed_api.api.viewed_jobs import router as viewed_jobs_router
from screed_api.auth.errors import AuthError
from screed_api.auth.mailer import build_mailer
from screed_api.auth.passwords import PasswordPolicyError
from screed_api.auth.service import InvalidEmail
from screed_api.config import Settings, get_settings, require_safe_production
from screed_api.db.session import dispose_engine, get_session_factory
from screed_api.logging_config import configure_logging
from screed_api.observability import RequestIdMiddleware
from screed_api.ratelimit import MemoryRateLimiter, PostgresRateLimiter, RateLimiter

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Release pooled resources on shutdown without connecting during startup."""
    yield
    dispose_engine()


def build_rate_limiter(application: FastAPI, settings: Settings) -> RateLimiter:
    if settings.rate_limit_backend == "memory":
        return MemoryRateLimiter()
    return PostgresRateLimiter(
        lambda: getattr(application.state, "session_factory", None) or get_session_factory(),
        settings.rate_limit_secret(),
        now=lambda: _clock_now(application),
    )


def _clock_now(application: FastAPI) -> datetime:
    clock = getattr(application.state, "clock", None)
    return clock() if clock is not None else datetime.now(UTC)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create the API without opening a database connection at startup.

    Called without arguments (the deployed ``screed_api.main:app``), settings
    come from the environment, logging is configured, and an unsafe production
    configuration stops start-up (``Settings.production_problems``).
    """
    if settings is None:
        settings = get_settings()
        configure_logging(settings)
        require_safe_production(settings)
    application = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="SCREED job-discovery platform API.",
        lifespan=lifespan,
    )
    application.state.settings = settings
    application.state.rate_limiter = build_rate_limiter(application, settings)
    application.state.mailer = build_mailer(settings)
    application.include_router(health_router)
    application.include_router(jobs_router)
    application.include_router(owner_router)
    application.include_router(support_router)
    application.include_router(catalogue_router)
    application.include_router(admin_router)
    application.include_router(auth_router)
    application.include_router(candidate_router)
    application.include_router(prep_router)
    application.include_router(documents_router)
    application.include_router(me_router)
    application.include_router(preferences_router)
    application.include_router(matches_router)
    application.include_router(saved_jobs_router)
    application.include_router(hidden_jobs_router)
    application.include_router(viewed_jobs_router)
    application.include_router(not_interested_jobs_router)
    application.include_router(saved_searches_router)
    application.include_router(applications_router)
    application.include_router(notifications_router)
    application.include_router(telegram_webhook_router)

    @application.exception_handler(AuthError)
    async def auth_error(_: Request, error: AuthError) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if error.status_code == 401 else None
        return JSONResponse(
            {"detail": str(error), "code": error.code},
            status_code=error.status_code,
            headers=headers,
        )

    @application.exception_handler(PasswordPolicyError)
    @application.exception_handler(InvalidEmail)
    async def validation_error(_: Request, error: ValueError) -> JSONResponse:
        return JSONResponse(
            {"detail": str(error), "code": "invalid_input"},
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT
            if hasattr(status, "HTTP_422_UNPROCESSABLE_CONTENT")
            else 422,
        )

    if settings.api_rate_limit_per_minute > 0:
        application.add_middleware(
            RateLimitMiddleware,
            limiter=application.state.rate_limiter,
            trust_proxy=settings.api_trust_proxy_headers,
            per_minute=settings.api_rate_limit_per_minute,
            relay_secret=settings.relay_secret(),
        )
    if settings.cors_allowed_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_allowed_origins,
            # Bearer tokens only, no cookies: credentials mode stays off.
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
        )

    @application.middleware("http")
    async def security_headers(request: Request, call_next) -> Response:  # noqa: ANN001
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    # Outermost: every response (including errors) carries X-Request-ID.
    application.add_middleware(RequestIdMiddleware)

    @application.get("/", tags=["service"])
    def service_info() -> dict[str, str]:
        return {
            "name": settings.app_name,
            "version": __version__,
            "environment": settings.environment,
            "status": "running",
        }

    return application


app = create_app()

"""FastAPI application factory and ASGI entry point."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.requests import Request
from starlette.responses import Response

from screed_api import __version__
from screed_api.api.admin import router as admin_router
from screed_api.api.auth import router as auth_router
from screed_api.api.catalogue import router as catalogue_router
from screed_api.api.health import router as health_router
from screed_api.api.jobs import router as jobs_router
from screed_api.api.matches import router as matches_router
from screed_api.api.me import router as me_router
from screed_api.api.notifications_api import router as notifications_router
from screed_api.api.preferences_api import router as preferences_router
from screed_api.api.ratelimit import RateLimitMiddleware, TokenBucketLimiter
from screed_api.api.saved_jobs import router as saved_jobs_router
from screed_api.api.telegram_webhook import router as telegram_webhook_router
from screed_api.auth.errors import AuthError
from screed_api.auth.passwords import PasswordPolicyError
from screed_api.auth.service import InvalidEmail
from screed_api.config import Settings, get_settings
from screed_api.db.session import dispose_engine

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


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create the API without opening a database connection at startup."""
    settings = settings or get_settings()
    application = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="SCREED job-discovery platform API.",
        lifespan=lifespan,
    )
    application.state.settings = settings
    # Named token-bucket limiters for sensitive endpoints (see deps.throttle).
    application.state.limiters = {}
    application.include_router(health_router)
    application.include_router(jobs_router)
    application.include_router(catalogue_router)
    application.include_router(admin_router)
    application.include_router(auth_router)
    application.include_router(me_router)
    application.include_router(preferences_router)
    application.include_router(matches_router)
    application.include_router(saved_jobs_router)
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
            limiter=TokenBucketLimiter(settings.api_rate_limit_per_minute),
            trust_proxy=settings.api_trust_proxy_headers,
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

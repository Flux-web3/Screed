"""FastAPI application factory and ASGI entry point."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import Response

from screed_api import __version__
from screed_api.api.admin import router as admin_router
from screed_api.api.catalogue import router as catalogue_router
from screed_api.api.health import router as health_router
from screed_api.api.jobs import router as jobs_router
from screed_api.api.ratelimit import RateLimitMiddleware, TokenBucketLimiter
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
    application.include_router(health_router)
    application.include_router(jobs_router)
    application.include_router(catalogue_router)
    application.include_router(admin_router)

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
            allow_methods=["GET"],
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

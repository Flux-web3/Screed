"""FastAPI application factory and ASGI entry point."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from screed_api import __version__
from screed_api.api.health import router as health_router
from screed_api.config import get_settings
from screed_api.db.session import dispose_engine


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Release pooled resources on shutdown without connecting during startup."""
    yield
    dispose_engine()


def create_app() -> FastAPI:
    """Create the API without opening a database connection at startup."""
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="SCREED job-discovery platform API.",
        lifespan=lifespan,
    )
    application.include_router(health_router)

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

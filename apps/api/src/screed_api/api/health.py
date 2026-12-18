"""Health routes. Liveness is deliberately database-independent."""

from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/health/live", name="liveness")
def liveness() -> dict[str, str]:
    """Report that the API process can accept requests without touching Neon."""
    return {"status": "ok", "service": "screed-api"}

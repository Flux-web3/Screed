"""In-process per-client rate limiting for the public API.

A token bucket per client IP. State is per process, so with N API instances
the effective limit is up to N times higher; that is acceptable abuse
protection for a single small instance and is documented in docs/SECURITY.md.
Client IPs are taken from ``X-Forwarded-For`` only when
``API_TRUST_PROXY_HEADERS`` is set (i.e. behind exactly one trusted proxy such
as Render). The *rightmost* entry is used: it is the address the trusted proxy
saw, whereas earlier entries are supplied by the client and trivially spoofed.

Memory is bounded: at most ``MAX_TRACKED_CLIENTS`` buckets are kept. Idle
buckets are evicted first; under a flood of distinct keys the oldest buckets
are dropped (those clients restart with a full bucket — the limiter fails open
for them rather than growing without bound).
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from threading import Lock

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

MAX_TRACKED_CLIENTS = 10_000


class TokenBucketLimiter:
    """``per_minute`` requests per ``period_seconds`` (default one minute), with
    bursts up to the same number."""

    def __init__(
        self,
        per_minute: int,
        clock: Callable[[], float] = time.monotonic,
        *,
        period_seconds: float = 60.0,
    ) -> None:
        self.capacity = float(per_minute)
        self.refill_per_second = per_minute / period_seconds
        self.clock = clock
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = Lock()

    def check(self, key: str) -> float:
        """Consume one token; return 0 if allowed, else seconds until allowed."""
        now = self.clock()
        with self._lock:
            tokens, updated = self._buckets.get(key, (self.capacity, now))
            tokens = min(self.capacity, tokens + (now - updated) * self.refill_per_second)
            if tokens >= 1:
                self._buckets[key] = (tokens - 1, now)
                allowed = 0.0
            else:
                self._buckets[key] = (tokens, now)
                allowed = (1 - tokens) / self.refill_per_second
            if len(self._buckets) > MAX_TRACKED_CLIENTS:
                self._evict(now)
            return allowed

    def _evict(self, now: float) -> None:
        full_after = self.capacity / self.refill_per_second
        for key in [k for k, (_, t) in self._buckets.items() if now - t > full_after]:
            del self._buckets[key]
        excess = len(self._buckets) - MAX_TRACKED_CLIENTS // 2
        if excess > 0 and len(self._buckets) > MAX_TRACKED_CLIENTS:
            oldest = sorted(self._buckets.items(), key=lambda item: item[1][1])[:excess]
            for key, _ in oldest:
                del self._buckets[key]

    def __len__(self) -> int:
        return len(self._buckets)


def client_ip(request: Request, trust_proxy: bool) -> str:
    if trust_proxy:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.rsplit(",", 1)[-1].strip()
    return request.client.host if request.client else "unknown"


def retry_after(wait_seconds: float) -> str:
    return str(max(1, math.ceil(wait_seconds)))


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, limiter: TokenBucketLimiter, trust_proxy: bool, prefix: str = "/v1"):  # noqa: ANN001
        super().__init__(app)
        self.limiter = limiter
        self.trust_proxy = trust_proxy
        self.prefix = prefix

    def client_key(self, request: Request) -> str:
        return client_ip(request, self.trust_proxy)

    async def dispatch(self, request: Request, call_next) -> Response:  # noqa: ANN001
        if not request.url.path.startswith(self.prefix):
            return await call_next(request)
        wait = self.limiter.check(self.client_key(request))
        if wait > 0:
            return JSONResponse(
                {"detail": "Too many requests"},
                status_code=429,
                headers={"Retry-After": retry_after(wait)},
            )
        return await call_next(request)

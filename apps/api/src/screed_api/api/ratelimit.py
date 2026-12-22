"""Per-client rate limiting for the public API.

Batch 7: the middleware counts requests in the shared PostgreSQL limiter
(``screed_api.ratelimit.PostgresRateLimiter``) so the limit holds across API
instances. ``TokenBucketLimiter`` below is the per-process fallback
(``RATE_LIMIT_BACKEND=memory``) for local single-instance development.
Client IPs are taken from ``X-Forwarded-For`` only when
``API_TRUST_PROXY_HEADERS`` is set (i.e. behind exactly one trusted proxy such
as Vercel). The *rightmost* entry is used: it is the address the trusted proxy
saw, whereas earlier entries are supplied by the client and trivially spoofed.

Batch 7: when the website's server calls the API through a public URL there is
a second proxy in between, so the rightmost entry is the web server's own
address and every visitor would share one budget. With
``API_CLIENT_IP_RELAY_SECRET`` set, a request that carries the same secret in
``X-Screed-Relay-Secret`` may name the visitor in ``X-Screed-Client-IP``. The
secret is compared in constant time; a wrong or missing secret, or a value that
is not an IP address, is ignored and the normal rules apply.

Memory is bounded: at most ``MAX_TRACKED_CLIENTS`` buckets are kept. Idle
buckets are evicted first; under a flood of distinct keys the oldest buckets
are dropped (those clients restart with a full bucket — the limiter fails open
for them rather than growing without bound).
"""

from __future__ import annotations

import hmac
import ipaddress
import math
import time
from collections.abc import Callable
from threading import Lock

from starlette.concurrency import run_in_threadpool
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


RELAY_SECRET_HEADER = "x-screed-relay-secret"
RELAY_CLIENT_HEADER = "x-screed-client-ip"


def relayed_client_ip(request: Request, relay_secret: str | None) -> str | None:
    """The visitor address named by the authenticated web relay, if any."""
    if not relay_secret:
        return None
    supplied = request.headers.get(RELAY_SECRET_HEADER)
    claimed = request.headers.get(RELAY_CLIENT_HEADER)
    if not supplied or not claimed:
        return None
    if not hmac.compare_digest(supplied.encode(), relay_secret.encode()):
        return None
    try:
        return str(ipaddress.ip_address(claimed.strip()))
    except ValueError:
        return None


def client_ip(request: Request, trust_proxy: bool, relay_secret: str | None = None) -> str:
    relayed = relayed_client_ip(request, relay_secret)
    if relayed:
        return relayed
    if trust_proxy:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.rsplit(",", 1)[-1].strip()
    return request.client.host if request.client else "unknown"


def retry_after(wait_seconds: float) -> str:
    return str(max(1, math.ceil(wait_seconds)))


class RateLimitMiddleware(BaseHTTPMiddleware):
    """``limiter`` is a ``TokenBucketLimiter`` (per process) or any limiter with
    ``hit(scope, identifier, limit, period_seconds)`` (shared; ``per_minute``
    required)."""

    def __init__(
        self,
        app,  # noqa: ANN001
        limiter,  # noqa: ANN001
        trust_proxy: bool,
        prefix: str = "/v1",
        per_minute: int | None = None,
        relay_secret: str | None = None,
    ) -> None:
        super().__init__(app)
        self.relay_secret = relay_secret
        self.limiter = limiter
        self.trust_proxy = trust_proxy
        self.prefix = prefix
        self.per_minute = per_minute

    def client_key(self, request: Request) -> str:
        return client_ip(request, self.trust_proxy, self.relay_secret)

    async def dispatch(self, request: Request, call_next) -> Response:  # noqa: ANN001
        if not request.url.path.startswith(self.prefix):
            return await call_next(request)
        key = self.client_key(request)
        if isinstance(self.limiter, TokenBucketLimiter):
            wait = self.limiter.check(key)
        else:
            wait = await run_in_threadpool(self.limiter.hit, "api", key, self.per_minute or 0, 60)
        if wait > 0:
            return JSONResponse(
                {"detail": "Too many requests"},
                status_code=429,
                headers={"Retry-After": retry_after(wait)},
            )
        return await call_next(request)

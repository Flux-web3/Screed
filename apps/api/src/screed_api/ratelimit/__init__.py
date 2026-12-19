"""Rate limiting shared by every API instance (Batch 7).

``PostgresRateLimiter`` keeps a sliding-window counter per (scope, client)
in ``rate_limit_counters`` and updates it with one atomic
``INSERT … ON CONFLICT DO UPDATE``: concurrent requests from any number of API
instances serialize on the row, so a limit holds across instances.

* Approximated sliding window: ``previous × (1 − elapsed/period) + current``
  must stay within the limit. Denied requests are counted too, so a client
  that keeps hammering stays limited.
* Privacy: the row key is ``HMAC-SHA256(secret, scope ∥ identifier)``. Raw IP
  addresses and user ids are never written.
* Availability: if the database cannot be reached the limiter fails open and
  logs a warning — the endpoints it protects need the same database anyway.
* Clean-up: rows expire two windows after their window started; the worker's
  daily ``prune`` task deletes expired rows in bounded batches.

``MemoryRateLimiter`` (a per-process token bucket) remains for local
single-process development and unit tests without PostgreSQL.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import math
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy import case, delete, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from screed_api.api.ratelimit import TokenBucketLimiter
from screed_api.models import RateLimitCounter

logger = logging.getLogger("screed.ratelimit")

#: Used only outside production when RATE_LIMIT_HASH_SECRET is unset.
DEVELOPMENT_SECRET = b"screed-development-rate-limit-key"
STATEMENT_TIMEOUT_MS = 2000


class RateLimiter(Protocol):
    def hit(self, scope: str, identifier: str, limit: int, period_seconds: int) -> float:
        """Count one request. Return 0 when allowed, else seconds to wait."""


class MemoryRateLimiter:
    """Per-process token buckets (one per scope/limit/period)."""

    def __init__(self, clock: Callable[[], float] | None = None) -> None:
        self._buckets: dict[tuple[str, int, int], TokenBucketLimiter] = {}
        self._clock = clock

    def hit(self, scope: str, identifier: str, limit: int, period_seconds: int) -> float:
        if limit <= 0:
            return 0.0
        key = (scope, limit, period_seconds)
        bucket = self._buckets.get(key)
        if bucket is None:
            kwargs = {"clock": self._clock} if self._clock else {}
            bucket = self._buckets.setdefault(
                key, TokenBucketLimiter(limit, period_seconds=period_seconds, **kwargs)
            )
        return bucket.check(identifier)


def key_hash(secret: bytes, scope: str, identifier: str) -> str:
    return hmac.new(secret, f"{scope}\x00{identifier}".encode(), hashlib.sha256).hexdigest()


def window_start(now: datetime, period_seconds: int) -> datetime:
    epoch = int(now.timestamp())
    return datetime.fromtimestamp(epoch - epoch % period_seconds, UTC)


def estimate(
    current: int, previous: int, started: datetime, now: datetime, period_seconds: int
) -> float:
    elapsed = max(0.0, (now - started).total_seconds())
    weight = max(0.0, 1.0 - elapsed / period_seconds)
    return previous * weight + current


def wait_seconds(
    limit: int, current: int, previous: int, started: datetime, now: datetime, period: int
) -> float:
    """Approximate time until the estimate is back within the limit."""
    elapsed = max(0.0, (now - started).total_seconds())
    if current > limit or previous == 0:
        return max(1.0, period - elapsed)
    # previous × (1 − (elapsed + t)/period) + current ≤ limit
    needed = period * (1 - (limit - current) / previous) - elapsed
    return max(1.0, math.ceil(needed))


class PostgresRateLimiter:
    def __init__(
        self,
        factory: Callable[[], sessionmaker[Session]],
        secret: bytes,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._factory = factory
        self._secret = secret
        self._now = now

    def hit(self, scope: str, identifier: str, limit: int, period_seconds: int) -> float:
        if limit <= 0:
            return 0.0
        now = self._now()
        started = window_start(now, period_seconds)
        try:
            current, previous, row_start = self._count(scope, identifier, period_seconds, started)
        except SQLAlchemyError:
            logger.warning(
                "rate limiter unavailable; allowing request",
                extra={"rate_limit_scope": scope},
                exc_info=True,
            )
            return 0.0
        if estimate(current, previous, row_start, now, period_seconds) <= limit:
            return 0.0
        return wait_seconds(limit, current, previous, row_start, now, period_seconds)

    def _count(
        self, scope: str, identifier: str, period: int, started: datetime
    ) -> tuple[int, int, datetime]:
        table = RateLimitCounter.__table__
        previous_window = started - timedelta(seconds=period)
        # A row whose window is the same or newer (another instance's clock is
        # slightly ahead) keeps counting in its window.
        same = table.c.window_start >= started
        statement = pg_insert(RateLimitCounter).values(
            key_hash=key_hash(self._secret, scope, identifier),
            scope=scope,
            period_seconds=period,
            window_start=started,
            current_count=1,
            previous_count=0,
            expires_at=started + timedelta(seconds=2 * period),
        )
        statement = statement.on_conflict_do_update(
            index_elements=[table.c.key_hash],
            set_={
                "previous_count": case(
                    (same, table.c.previous_count),
                    (table.c.window_start == previous_window, table.c.current_count),
                    else_=0,
                ),
                "current_count": case((same, table.c.current_count + 1), else_=1),
                "window_start": case((same, table.c.window_start), else_=started),
                "expires_at": case((same, table.c.expires_at), else_=statement.excluded.expires_at),
                "period_seconds": period,
                "scope": scope,
            },
        ).returning(table.c.current_count, table.c.previous_count, table.c.window_start)
        with self._factory()() as session, session.begin():
            session.execute(
                text("SELECT set_config('statement_timeout', :ms, true)"),
                {"ms": str(STATEMENT_TIMEOUT_MS)},
            )
            current, previous, row_start = session.execute(statement).one()
        return current, previous, row_start


def prune_rate_limits(session: Session, *, now: datetime, batch: int = 5000) -> int:
    """Delete expired counters in bounded batches (inside the caller's tx)."""
    deleted = 0
    while True:
        keys = (
            select(RateLimitCounter.key_hash).where(RateLimitCounter.expires_at < now).limit(batch)
        )
        count = (
            session.execute(
                delete(RateLimitCounter)
                .where(RateLimitCounter.key_hash.in_(keys))
                .execution_options(synchronize_session=False)
            ).rowcount
            or 0
        )
        deleted += count
        if count < batch:
            return deleted

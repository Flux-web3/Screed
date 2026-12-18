"""Rate limiting and retry with exponential backoff and full jitter.

Time and randomness are injectable so behaviour is deterministic in tests.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TypeVar

from screed_api.ingestion.contracts import ConnectorError

T = TypeVar("T")


@dataclass
class Clock:
    """Monotonic clock + sleep pair; replace both in tests."""

    monotonic: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep


class RateLimiter:
    """Spaces requests so a source never sees more than ``per_minute`` per minute.

    A fixed minimum interval (rather than a bursty token bucket) is the most
    conservative reading of a provider's per-minute limit.
    """

    def __init__(self, per_minute: int, clock: Clock | None = None) -> None:
        if per_minute <= 0:
            raise ValueError("per_minute must be positive")
        self.interval = 60.0 / per_minute
        self.clock = clock or Clock()
        self._next_allowed: float | None = None
        self.total_wait_seconds = 0.0

    def acquire(self) -> float:
        """Block until the next request is allowed; return seconds waited."""
        now = self.clock.monotonic()
        waited = 0.0
        if self._next_allowed is not None and now < self._next_allowed:
            waited = self._next_allowed - now
            self.clock.sleep(waited)
            now = self._next_allowed
        self._next_allowed = now + self.interval
        self.total_wait_seconds += waited
        return waited

    def defer(self, seconds: float) -> None:
        """Push the next allowed request back (e.g. after a 429 Retry-After)."""
        target = self.clock.monotonic() + max(0.0, seconds)
        if self._next_allowed is None or target > self._next_allowed:
            self._next_allowed = target


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 4
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 30.0

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if self.base_delay_seconds < 0 or self.max_delay_seconds < 0:
            raise ValueError("delays must be non-negative")

    def backoff(self, retry_number: int, rng: random.Random) -> float:
        """Full-jitter backoff: uniform(0, min(cap, base * 2**(n-1)))."""
        ceiling = min(self.max_delay_seconds, self.base_delay_seconds * (2 ** (retry_number - 1)))
        return rng.uniform(0.0, ceiling)


@dataclass
class RetryStats:
    attempts: int = 0
    retries: int = 0
    slept_seconds: float = 0.0
    errors: list[str] = field(default_factory=list)


def call_with_retry(
    operation: Callable[[], T],
    policy: RetryPolicy,
    *,
    clock: Clock | None = None,
    rng: random.Random | None = None,
    stats: RetryStats | None = None,
    before_attempt: Callable[[], None] | None = None,
) -> T:
    """Run ``operation`` retrying retryable :class:`ConnectorError` failures.

    Non-connector exceptions are wrapped as non-retryable ``connector_bug``
    errors so a programming defect cannot loop. ``Retry-After`` hints are
    honoured but capped at ``max_delay_seconds``.
    """
    clock = clock or Clock()
    rng = rng or random.Random()
    stats = stats if stats is not None else RetryStats()
    for attempt in range(1, policy.max_attempts + 1):
        stats.attempts += 1
        if before_attempt is not None:
            before_attempt()
        try:
            return operation()
        except ConnectorError as error:
            stats.errors.append(error.code)
            if not error.retryable or attempt == policy.max_attempts:
                raise
            delay = policy.backoff(attempt, rng)
            if error.retry_after_seconds is not None:
                delay = max(delay, min(error.retry_after_seconds, policy.max_delay_seconds))
        except Exception as error:  # noqa: BLE001 - deliberately converted
            stats.errors.append("connector_bug")
            raise ConnectorError(
                "connector_bug",
                f"unexpected {type(error).__name__} in connector",
                retryable=False,
            ) from error
        stats.retries += 1
        stats.slept_seconds += delay
        clock.sleep(delay)
    raise AssertionError("unreachable")  # pragma: no cover

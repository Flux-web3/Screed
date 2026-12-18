"""Unit tests for API support code: rate limiting, cursors, logging."""

from __future__ import annotations

import json
import logging

import pytest
from starlette.requests import Request

from screed_api.api import ratelimit
from screed_api.api.ratelimit import RateLimitMiddleware, TokenBucketLimiter
from screed_api.api.search import InvalidCursor, decode_cursor, encode_cursor
from screed_api.logging_config import JsonFormatter


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def test_token_bucket_allows_burst_then_refills() -> None:
    clock = Clock()
    limiter = TokenBucketLimiter(60, clock=clock)  # one token per second
    assert all(limiter.check("a") == 0 for _ in range(60))
    assert limiter.check("a") == pytest.approx(1.0)
    assert limiter.check("b") == 0  # clients are independent
    clock.t += 1.0
    assert limiter.check("a") == 0
    assert limiter.check("a") > 0


def test_token_bucket_memory_is_bounded_under_key_flood(monkeypatch) -> None:
    monkeypatch.setattr(ratelimit, "MAX_TRACKED_CLIENTS", 100)
    limiter = TokenBucketLimiter(60, clock=Clock())  # nothing ever goes idle
    for i in range(1000):
        limiter.check(f"client-{i}")
    assert len(limiter) <= 100


def _request(headers: dict[str, str], client: str = "10.0.0.1") -> Request:
    return Request(
        {
            "type": "http",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
            "client": (client, 1234),
        }
    )


def test_client_key_uses_proxy_appended_address_only_when_trusted() -> None:
    spoofed = {"X-Forwarded-For": "1.2.3.4, 203.0.113.9"}
    trusted = RateLimitMiddleware(None, TokenBucketLimiter(1), trust_proxy=True)
    untrusted = RateLimitMiddleware(None, TokenBucketLimiter(1), trust_proxy=False)
    assert trusted.client_key(_request(spoofed)) == "203.0.113.9"
    assert untrusted.client_key(_request(spoofed)) == "10.0.0.1"
    assert trusted.client_key(_request({})) == "10.0.0.1"


def test_cursor_round_trip_and_sort_binding() -> None:
    cursor = encode_cursor({"s": "relevance", "o": 20})
    assert decode_cursor(cursor, "relevance") == {"s": "relevance", "o": 20}
    with pytest.raises(InvalidCursor):
        decode_cursor(cursor, "recent")
    for garbage in ("", "!!!", encode_cursor({"o": 1}), "W10"):  # W10 = "[]"
        with pytest.raises(InvalidCursor):
            decode_cursor(garbage, "relevance")


def test_json_formatter_includes_structured_fields() -> None:
    record = logging.LogRecord("screed.worker", logging.INFO, __file__, 1, "task %s", ("x",), None)
    record.task_key = "ingest:a"
    line = json.loads(JsonFormatter().format(record))
    assert line["message"] == "task x" and line["task_key"] == "ingest:a"
    assert line["level"] == "INFO" and line["ts"].endswith("+00:00")

"""Request correlation (Batch 7).

Every API request gets an id: a well-formed incoming ``X-Request-ID`` (from the
web server or a proxy) is reused, anything else is replaced by a fresh UUID.
The id is returned in the ``X-Request-ID`` response header, attached to every
log record emitted while the request is handled (``request_id``), and included
in 500 responses so a user-reported error can be found in the logs.
"""

from __future__ import annotations

import logging
import re
import threading
import time
import uuid
from collections.abc import Callable
from contextvars import ContextVar

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUEST_ID_HEADER = "X-Request-ID"
_VALID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
access_logger = logging.getLogger("screed.access")
error_logger = logging.getLogger("screed.api")


def current_request_id() -> str | None:
    return request_id_var.get()


def accept_request_id(value: str | None) -> str:
    return value if value and _VALID.fullmatch(value) else uuid.uuid4().hex


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id"):
            record.request_id = request_id_var.get()
        return True


class ResponseStats:
    """Per-process request and server-error counts in one-minute buckets (Batch 10).

    Bounded memory (``window_minutes`` buckets), counts only: no paths, client
    addresses or user data. Figures are for *this* process since it started, so
    they reset when a free instance sleeps or restarts; ``started_at`` says how
    much history they cover. An external uptime check remains the signal for
    total outages, which no in-process counter can see.
    """

    def __init__(self, window_minutes: int = 15, clock: Callable[[], float] = time.time) -> None:
        self.window_minutes = window_minutes
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[int, list[int]] = {}
        self.started_at = clock()
        self.total = 0
        self.server_errors = 0

    def record(self, status_code: int) -> None:
        minute = int(self._clock() // 60)
        error = 1 if status_code >= 500 else 0
        with self._lock:
            bucket = self._buckets.setdefault(minute, [0, 0])
            bucket[0] += 1
            bucket[1] += error
            self.total += 1
            self.server_errors += error
            oldest = minute - self.window_minutes + 1
            for key in [key for key in self._buckets if key < oldest]:
                del self._buckets[key]

    def reset(self) -> None:
        """Forget all counts (tests; the process-wide instance is shared)."""
        with self._lock:
            self._buckets.clear()
            self.started_at = self._clock()
            self.total = 0
            self.server_errors = 0

    def snapshot(self) -> dict[str, int | float]:
        oldest = int(self._clock() // 60) - self.window_minutes + 1
        with self._lock:
            recent = [bucket for key, bucket in self._buckets.items() if key >= oldest]
            return {
                "window_minutes": self.window_minutes,
                "requests": sum(bucket[0] for bucket in recent),
                "server_errors": sum(bucket[1] for bucket in recent),
                "requests_since_start": self.total,
                "server_errors_since_start": self.server_errors,
                "process_uptime_seconds": round(self._clock() - self.started_at),
            }


response_stats = ResponseStats()


class RequestIdMiddleware:
    """Pure ASGI middleware (no response buffering). Logs one access line per
    request: method, route path (no query string), status and duration."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        request_id = accept_request_id(request.headers.get(REQUEST_ID_HEADER))
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status_code = 500
        started_response = False

        async def send_with_id(message: Message) -> None:
            nonlocal status_code, started_response
            if message["type"] == "http.response.start":
                started_response = True
                status_code = message["status"]
                headers = list(message.get("headers", []))
                headers.append((REQUEST_ID_HEADER.lower().encode(), request_id.encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception as error:
            # Unhandled error: details (with the request id) go to the log; the
            # client gets a generic body. Never internal messages or tracebacks.
            error_logger.error(
                "unhandled error", exc_info=(type(error), error, error.__traceback__)
            )
            if started_response:
                raise
            response = JSONResponse(
                {
                    "detail": "Internal server error",
                    "code": "internal_error",
                    "request_id": request_id,
                },
                status_code=500,
            )
            await response(scope, receive, send_with_id)
        finally:
            response_stats.record(status_code)
            access_logger.info(
                "request",
                extra={
                    "http_method": scope.get("method"),
                    "http_path": scope.get("path"),
                    "http_status": status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
            request_id_var.reset(token)

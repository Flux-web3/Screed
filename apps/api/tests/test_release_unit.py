"""Batch 10 release verification and monitoring, against mocked HTTP endpoints."""

from __future__ import annotations

import httpx

from screed_api.observability import ResponseStats
from screed_api.release import monitor, verify

API = "https://api.screed.example"
WEB = "https://screed.example"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def healthy(request: httpx.Request) -> httpx.Response:
    host, path = request.url.host, request.url.path
    rid = {"x-request-id": "abc12345"}
    if host == "api.screed.example":
        if path == "/health/live":
            return httpx.Response(200, json={"status": "ok", "commit": COMMIT}, headers=rid)
        if path == "/health/ready":
            return httpx.Response(
                200,
                json={"status": "ready", "checks": {"database": "ok", "migrations": "ok"}},
            )
        if path == "/v1/capabilities":
            return httpx.Response(200, json={})
        if path == "/v1/admin/health":
            return httpx.Response(401)
        if path == "/v1/telegram/webhook":
            return httpx.Response(404)
    if host == "screed.example":
        if path == "/healthz":
            return httpx.Response(200, json={"status": "ok"})
        if path == "/":
            return httpx.Response(
                200,
                headers={
                    "x-content-type-options": "nosniff",
                    "content-security-policy": "frame-ancestors 'self'",
                    "referrer-policy": "strict-origin-when-cross-origin",
                    "strict-transport-security": "max-age=31536000",
                },
            )
        if path == "/robots.txt":
            return httpx.Response(200, text="User-Agent: *\nDisallow: /api/\nDisallow: /admin\n")
        if path == "/api/proxy/jobs":
            return httpx.Response(200, json={"items": []})
        if path == "/dashboard":
            return httpx.Response(
                307,
                headers={
                    "location": "/login?next=%2Fdashboard",
                    "cache-control": "private, no-store",
                },
            )
    return httpx.Response(404)


def client(handler) -> httpx.Client:  # noqa: ANN001
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_verify_passes_a_healthy_release() -> None:
    report = verify(API, WEB, expect_commit=COMMIT[:12], client=client(healthy), wait=0)
    failed = [check for check in report.checks if not check["ok"]]
    assert failed == [] and report.ok


def test_verify_catches_each_kind_of_regression() -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/health/ready":
            return httpx.Response(
                503, json={"status": "not_ready", "checks": {"migrations": "pending"}}
            )
        if path == "/v1/admin/health":
            return httpx.Response(200, json={"status": "ok"})  # admin exposed
        if path == "/api/proxy/admin/health":
            return httpx.Response(200)  # BFF forwards admin
        if path == "/admin/login":
            return httpx.Response(200)  # console on without being expected
        if path == "/":
            return httpx.Response(200)  # no security headers
        return healthy(request)

    report = verify(API, WEB, expect_commit="ffffffffffff", client=client(broken), wait=0)
    failed = {check["check"] for check in report.checks if not check["ok"]}
    assert {
        "api_commit",
        "api_ready",
        "api_migrations_ok",
        "api_admin_requires_token",
        "web_proxy_blocks_admin",
        "web_admin_console_off",
        "web_nosniff",
        "web_frame_ancestors",
        "web_hsts",
    } <= failed
    assert not report.ok


def test_rollback_accepts_only_a_schema_ahead_with_the_database_up() -> None:
    def readiness(checks: dict[str, str]):  # noqa: ANN202
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/health/ready":
                return httpx.Response(503, json={"status": "not_ready", "checks": checks})
            return healthy(request)

        return client(handler)

    def failed(report) -> set[str]:  # noqa: ANN001
        return {c["check"] for c in report.checks if not c["ok"]}

    ahead = {"database": "ok", "migrations": "ahead"}
    # Without --rollback a newer schema is a failure; with it, it is the expected state.
    assert {"api_ready", "api_migrations_ok"} <= failed(
        verify(API, WEB, client=readiness(ahead), wait=0)
    )
    assert verify(API, WEB, rollback=True, client=readiness(ahead), wait=0).ok
    # --rollback never excuses a pending schema or a database outage.
    for checks in (
        {"database": "ok", "migrations": "pending"},
        {"database": "unavailable", "migrations": "ahead"},
    ):
        report = verify(API, WEB, rollback=True, client=readiness(checks), wait=0)
        assert "api_ready" in failed(report) and not report.ok


def test_verify_requires_https_unless_explicitly_local() -> None:
    plain = verify("http://api", "http://web", client=client(lambda r: httpx.Response(503)), wait=0)
    assert any(c["check"] == "https_urls" and not c["ok"] for c in plain.checks)
    local = verify("http://api", "http://web", require_https=False, client=client(healthy), wait=0)
    assert all(c["check"] != "https_urls" for c in local.checks)


def test_verify_waits_for_a_cold_start() -> None:
    calls = {"live": 0}

    def sleepy(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health/live":
            calls["live"] += 1
            if calls["live"] < 3:
                raise httpx.ConnectError("waking up")
        return healthy(request)

    slept: list[float] = []
    report = verify(API, WEB, client=client(sleepy), wait=60, sleep=slept.append)
    assert report.ok and calls["live"] == 3 and slept == [5, 5]


def test_monitor_exit_codes_and_no_leakage() -> None:
    token = "admin-token-value-for-monitor-test-0001"

    def admin(status_value: str):  # noqa: ANN202
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/health/live":
                return httpx.Response(200, json={"status": "ok"})
            assert request.headers["authorization"] == f"Bearer {token}"
            return httpx.Response(
                200,
                json={
                    "status": status_value,
                    "reasons": ["worker_not_running"],
                    "storage": {"database_bytes": 1},
                },
            )

        return handler

    assert monitor(API, token, client=client(admin("ok")), wait=0)[0] == 0
    code, summary = monitor(API, token, client=client(admin("degraded")), wait=0)
    assert code == 2 and summary == {"status": "degraded", "reasons": ["worker_not_running"]}
    assert monitor(API, token, client=client(admin("failing")), wait=0)[0] == 1
    assert token not in str(summary)

    down = monitor(API, token, client=client(lambda r: httpx.Response(502)), wait=0)
    assert down[0] == 1 and down[1]["reasons"] == ["api_unreachable"]
    assert monitor(API, None, client=client(admin("ok")), wait=0)[1]["reasons"] == [
        "admin_token_missing"
    ]


def test_response_stats_window_is_bounded() -> None:
    now = [0.0]
    stats = ResponseStats(window_minutes=15, clock=lambda: now[0])
    for status in (200, 500, 503, 404):
        stats.record(status)
    assert stats.snapshot()["requests"] == 4 and stats.snapshot()["server_errors"] == 2
    now[0] += 16 * 60
    stats.record(200)
    snap = stats.snapshot()
    assert (snap["requests"], snap["server_errors"]) == (1, 0)
    assert (snap["requests_since_start"], snap["server_errors_since_start"]) == (5, 2)
    for _minute in range(100):
        now[0] += 60
        stats.record(200)
    assert len(stats._buckets) <= 15


def test_response_stats_reset_clears_every_count() -> None:
    stats = ResponseStats()
    stats.record(500)
    stats.record(200)
    stats.reset()
    snapshot = stats.snapshot()
    assert snapshot["requests"] == snapshot["server_errors"] == 0
    assert snapshot["requests_since_start"] == snapshot["server_errors_since_start"] == 0


def _server_header_check(headers: dict[str, str]) -> dict:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health/live":
            return httpx.Response(
                200,
                json={"status": "ok", "commit": COMMIT},
                headers={"x-request-id": "abc12345", **headers},
            )
        return healthy(request)

    report = verify(API, WEB, client=client(handler), wait=0)
    (check,) = [c for c in report.checks if c["check"] == "api_no_server_header"]
    return check


def test_server_header_absent_passes() -> None:
    assert _server_header_check({})["ok"]


def test_server_header_accepts_only_the_vercel_platform_name() -> None:
    for value in ("Vercel", "vercel", "VERCEL", " Vercel "):
        assert _server_header_check({"Server": value})["ok"], value
    assert _server_header_check({"sErVeR": "Vercel"})["ok"]


def test_server_header_rejects_software_versions_and_unexpected_values() -> None:
    for value in (
        "uvicorn",
        "Uvicorn/0.58.0",
        "Python/3.12 aiohttp/3.9",
        "Werkzeug/3.0 Python/3.12",
        "Vercel uvicorn",
        "vercel/1.0",
        "nginx",
        "",
    ):
        check = _server_header_check({"Server": value})
        assert not check["ok"], value


def test_x_powered_by_is_rejected_even_behind_vercel() -> None:
    check = _server_header_check({"Server": "Vercel", "X-Powered-By": "FastAPI"})
    assert not check["ok"]
    assert not _server_header_check({"x-powered-by": "Next.js"})["ok"]

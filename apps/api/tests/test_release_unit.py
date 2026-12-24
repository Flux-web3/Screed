"""Batch 10 release verification and monitoring, against mocked HTTP endpoints."""

from __future__ import annotations

import httpx
import pytest

from screed_api import heartbeat, ops_alert, release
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


TOKEN = "admin-token-value-for-monitor-test-0001"
GOOD_WEBHOOK = {
    "state": "ok",
    "url": f"{API}/v1/telegram/webhook",
    "pending_updates": 0,
    "last_error_seconds_ago": None,
    "allowed_updates": ["message", "callback_query"],
}


def production(  # noqa: ANN201
    *,
    live: int = 200,
    health: object = None,
    health_status: int = 200,
    ready: object = None,
    webhook: object = None,
    webhook_status: int = 200,
    web: int = 200,
):
    """A stand-in for production; each argument breaks one part of it."""

    def handler(request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if host == "screed.example":
            return httpx.Response(web)
        if path == "/health/live":
            return httpx.Response(live, json={"status": "ok"})
        if path == "/health/ready":
            return httpx.Response(503, json=ready or {})
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        if path == "/v1/admin/health":
            body = {"status": "ok", "reasons": []} if health is None else health
            return httpx.Response(health_status, json=body)
        assert path == "/v1/admin/telegram/webhook"
        return httpx.Response(webhook_status, json=GOOD_WEBHOOK if webhook is None else webhook)

    return handler


def check(token: str | None = TOKEN, **broken: object) -> tuple[int, str, list[str]]:
    code, summary = monitor(
        API, token, web=WEB, client=client(production(**broken)), wait=0, sleep=lambda _s: None
    )
    assert TOKEN not in str(summary) and "https://" not in str(summary)
    return code, summary["status"], summary["reasons"]


def test_monitor_healthy_overdue_and_stopped() -> None:
    assert check() == (0, "ok", [])
    overdue = {"status": "degraded", "reasons": ["tasks_overdue"], "storage": {"bytes": 1}}
    assert check(health=overdue) == (2, "degraded", ["tasks_overdue"])
    stopped = {"status": "failing", "reasons": ["worker_runs_missing"]}
    assert check(health=stopped) == (1, "failing", ["worker_runs_missing"])


def test_monitor_unreachable_services() -> None:
    assert check(live=502) == (1, "down", ["api_unreachable"])
    assert check(live=502, web=503) == (1, "down", ["api_unreachable", "web_unreachable"])
    assert check(web=503) == (1, "failing", ["web_unreachable"])
    no_database = {"checks": {"database": "unavailable"}}
    assert check(health_status=500, ready=no_database) == (1, "unknown", ["database_unavailable"])
    assert check(health_status=500) == (1, "unknown", ["admin_health_unavailable"])


def test_monitor_never_passes_a_check_it_could_not_make() -> None:
    assert check(token=None) == (1, "unknown", ["admin_token_missing"])
    for status in (401, 404):
        assert check(health_status=status) == (1, "unknown", ["admin_token_rejected"])
    for nonsense in ({}, {"status": None}, {"status": "fine"}, ["ok"]):
        assert check(health=nonsense) == (1, "unknown", ["admin_health_unavailable"])
    # An API without the endpoint yet, or a broken answer from it.
    assert check(webhook_status=404) == (2, "degraded", ["telegram_webhook_unchecked"])
    assert check(webhook={}) == (2, "degraded", ["telegram_webhook_unchecked"])


@pytest.mark.parametrize(
    ("change", "code", "reasons"),
    [
        ({"state": "not_configured"}, 2, ["telegram_not_configured"]),
        ({"state": "token_rejected"}, 1, ["telegram_token_rejected"]),
        ({"state": "unreachable"}, 2, ["telegram_unreachable"]),
        ({"url": ""}, 1, ["telegram_webhook_missing"]),
        ({"url": "https://old.example/v1/telegram/webhook"}, 1, ["telegram_webhook_wrong_url"]),
        ({"pending_updates": 1, "last_error_seconds_ago": 30}, 1, ["telegram_webhook_failing"]),
        ({"last_error_seconds_ago": 30}, 2, ["telegram_webhook_recent_errors"]),
        ({"pending_updates": 26}, 2, ["telegram_webhook_backlog"]),
        ({"allowed_updates": ["message"]}, 2, ["telegram_webhook_updates_missing"]),
        # Fine: an old error that is over, a few updates in flight, Telegram's default set.
        ({"last_error_seconds_ago": 90_000}, 0, []),
        ({"pending_updates": 3}, 0, []),
        ({"allowed_updates": []}, 0, []),
    ],
)
def test_monitor_watches_the_webhook(change: dict, code: int, reasons: list[str]) -> None:
    status = {0: "ok", 1: "failing", 2: "degraded"}[code]
    assert check(webhook={**GOOD_WEBHOOK, **change}) == (code, status, reasons)


def test_monitor_keeps_the_worst_status_and_every_reason() -> None:
    failing = {"status": "failing", "reasons": ["worker_runs_missing"]}
    degraded_hook = {**GOOD_WEBHOOK, "pending_updates": 99}
    assert check(health=failing, webhook=degraded_hook) == (
        1,
        "failing",
        ["worker_runs_missing", "telegram_webhook_backlog"],
    )


def test_a_passing_telegram_outage_is_retried_before_it_counts() -> None:
    answers = [{"state": "unreachable"}, GOOD_WEBHOOK]
    base = production()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/admin/telegram/webhook":
            return httpx.Response(200, json=answers.pop(0))
        return base(request)

    slept: list[float] = []
    code, _ = monitor(API, TOKEN, client=client(handler), wait=0, sleep=slept.append)
    assert code == 0 and slept == [5]


@pytest.mark.parametrize(
    ("result", "alert", "exit_code", "heartbeat_ok"),
    [
        ((0, "ok", []), "delivered", 0, True),
        # Production is failing but the monitor works: the alert carries the news.
        ((1, "failing", ["web_unreachable"]), "delivered", 1, True),
        # The alert reached nobody: the second channel must say so.
        ((1, "failing", ["web_unreachable"]), "broken", 1, False),
        ((1, "failing", ["web_unreachable"]), "unconfigured", 1, False),
    ],
)
def test_the_heartbeat_reports_whether_the_monitor_itself_works(
    result, alert, exit_code, heartbeat_ok, monkeypatch, tmp_path, capsys
) -> None:
    code, status, reasons = result
    monkeypatch.setattr(
        release, "monitor", lambda *_a, **_k: (code, {"status": status, "reasons": reasons})
    )

    def send(_text: str) -> None:
        if alert == "broken":
            raise httpx.ConnectError("telegram down")

    monkeypatch.setattr(
        ops_alert, "telegram_sender", lambda: None if alert == "unconfigured" else send
    )
    pings: list[tuple[str, bool]] = []
    monkeypatch.setattr(heartbeat, "send", lambda url, ok: pings.append((url, ok)) or True)
    monkeypatch.setenv("MONITOR_HEARTBEAT_URL", "https://hc-ping.example/secret-uuid")
    argv = ["monitor", "--api", API, "--alert-state", str(tmp_path / "s.json"), "--heartbeat"]
    assert release.main(argv) == exit_code
    assert pings == [("https://hc-ping.example/secret-uuid", heartbeat_ok)]
    assert "secret-uuid" not in capsys.readouterr().out


def test_a_healthy_check_that_cannot_report_itself_fails(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(release, "monitor", lambda *_a, **_k: (0, {"status": "ok", "reasons": []}))
    monkeypatch.setattr(ops_alert, "telegram_sender", lambda: None)
    monkeypatch.delenv("MONITOR_HEARTBEAT_URL", raising=False)
    argv = ["monitor", "--api", API, "--alert-state", str(tmp_path / "s.json")]
    assert release.main(argv) == 0
    assert release.main([*argv, "--heartbeat"]) == 1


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

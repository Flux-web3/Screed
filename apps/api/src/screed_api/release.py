"""Release gates for deploying SCREED (Batch 10).

``python -m screed_api.release <command>``. Each step of the deploy procedure
(docs/PRODUCTION_LAUNCH.md) is a command with an exit code, so a person or the
manual deploy workflow cannot skip a failed check by accident:

* ``check-config``  production settings from the environment pass the startup
  guard (names problems, never values).
* ``preflight``     the database is reachable and its migration state is known
  (0 ok, 2 migrations pending, 1 anything else).
* ``migrate``       applies migrations, but only after a named restore point is
  given, and only when the code knows the database's revision. Confirms
  the head afterwards.
* ``verify``        post-deploy HTTP checks of the API and website.
* ``monitor``       one operational check for a scheduler: liveness,
  ``/v1/admin/health``, the Telegram webhook and the website (0 ok, 2 degraded,
  1 failing, unreachable, or an alert that could not be delivered).

Output is JSON on stdout. No secret is accepted on the command line: the admin
token comes from ``SCREED_ADMIN_TOKEN`` and database URLs from the usual
settings, and none of them is ever printed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

OK, FAILED, PENDING = 0, 1, 2
DEGRADED = 2


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, indent=2, default=str, sort_keys=True))


# --- configuration --------------------------------------------------------------------------


def check_config() -> int:
    from screed_api.config import Settings

    try:
        settings = Settings()
    except Exception as error:  # noqa: BLE001 - validation errors name fields, not values
        names = sorted({".".join(map(str, e["loc"])) for e in getattr(error, "errors", list)()})
        _emit({"ok": False, "invalid_settings": names or [type(error).__name__]})
        return FAILED
    problems = settings.production_problems()
    ok = settings.is_production and not problems
    _emit(
        {
            "ok": ok,
            "environment": settings.environment,
            "problems": problems
            if settings.is_production
            else ["ENVIRONMENT must be production for a production release check"],
        }
    )
    return OK if ok else FAILED


# --- database -------------------------------------------------------------------------------


def _engine():  # noqa: ANN202
    from sqlalchemy import create_engine

    from screed_api.config import Settings
    from screed_api.db.session import normalize_postgres_url

    # The same URL migrations/env.py uses: the direct (unpooled) one when set.
    url = normalize_postgres_url(Settings().migration_database_url)
    return create_engine(url, pool_pre_ping=True)


def _state() -> dict[str, Any]:
    from sqlalchemy.orm import Session

    from screed_api.db.migration_state import database_migration_state

    engine = _engine()
    try:
        with Session(engine) as session:
            state, current, expected = database_migration_state(session)
    finally:
        engine.dispose()
    return {"state": state, "current_revision": current, "expected_revision": expected}


def preflight() -> int:
    try:
        result = _state()
    except Exception as error:  # noqa: BLE001 - report the kind only (no URLs)
        _emit({"ok": False, "database": "unreachable", "error": type(error).__name__})
        return FAILED
    state = result["state"]
    # "ahead" is a rollback onto a newer additive schema: safe to deploy (D-054).
    code = (
        OK
        if state in ("ok", "ahead")
        else PENDING
        if state in ("pending", "not_migrated")
        else FAILED
    )
    _emit({"ok": code == OK, "database": "ok", **result})
    return code


def migrate(restore_point: str, upgrade: Callable[[], None] | None = None) -> int:
    label = (restore_point or "").strip()
    if len(label) < 3:
        _emit(
            {
                "ok": False,
                "error": "a restore point is required before migrating (docs/PRODUCTION_LAUNCH.md)",
            }
        )
        return FAILED
    try:
        before = _state()
    except Exception as error:  # noqa: BLE001
        _emit({"ok": False, "database": "unreachable", "error": type(error).__name__})
        return FAILED
    if before["state"] in ("ahead", "unknown"):
        _emit({"ok": False, "refused": f"migration state is {before['state']}", **before})
        return FAILED
    if before["state"] != "ok":
        (upgrade or _alembic_upgrade)()
    after = _state()
    ok = after["state"] == "ok"
    _emit({"ok": ok, "restore_point": label, "before": before, "after": after})
    return OK if ok else FAILED


def _alembic_upgrade() -> None:
    from alembic import command
    from alembic.config import Config

    from screed_api.db.migration_state import migrations_dir

    directory = migrations_dir()
    if directory is None:
        raise RuntimeError("migrations directory not found")
    config = Config(str(Path(directory).parent / "alembic.ini"))
    config.set_main_option("script_location", str(directory))
    # migrations/env.py takes the URL from the settings and holds an advisory lock.
    command.upgrade(config, "head")


# --- HTTP verification ----------------------------------------------------------------------


@dataclass
class Report:
    checks: list[dict[str, Any]] = field(default_factory=list)

    def add(self, name: str, ok: bool, detail: str = "") -> None:
        self.checks.append({"check": name, "ok": bool(ok), "detail": detail})

    @property
    def ok(self) -> bool:
        return all(check["ok"] for check in self.checks)


def _get(client: httpx.Client, url: str, **kwargs: Any) -> httpx.Response | None:
    try:
        return client.request(kwargs.pop("method", "GET"), url, **kwargs)
    except httpx.HTTPError:
        return None


def _json(response: httpx.Response | None) -> dict[str, Any]:
    """The JSON object body, or {} (proxies return HTML or empty bodies on errors)."""
    if response is None:
        return {}
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _status(response: httpx.Response | None) -> str:
    return "unreachable" if response is None else f"HTTP {response.status_code}"


def _wait_live(
    client: httpx.Client, api: str, wait: float, sleep: Callable[[float], None]
) -> httpx.Response | None:
    """Free instances cold-start: retry liveness for up to ``wait`` seconds."""
    deadline = time.monotonic() + wait
    while True:
        response = _get(client, f"{api}/health/live")
        if response is not None and response.status_code == 200:
            return response
        if time.monotonic() >= deadline:
            return response
        sleep(5)


#: The only server-identification value accepted: the hosting platform's own
#: edge (Vercel adds ``Server: Vercel`` to every response and the app cannot
#: remove it). It names no software or version.
ALLOWED_SERVER_HEADERS = frozenset({"vercel"})


def server_identification_safe(headers: httpx.Headers) -> tuple[bool, str]:
    """No response may identify the server software beyond the platform name.

    ``Server`` must be absent or exactly ``Vercel`` (case-insensitive);
    anything else, such as ``uvicorn`` or ``Python/3.12``, fails, as does any
    ``X-Powered-By``. Header names are case-insensitive in ``httpx.Headers``.
    """
    server = headers.get("server")
    if server is not None and server.strip().lower() not in ALLOWED_SERVER_HEADERS:
        return False, f"unexpected Server header {server[:40]!r}"
    powered = headers.get("x-powered-by")
    if powered is not None:
        return False, f"unexpected X-Powered-By header {powered[:40]!r}"
    if server is None:
        return True, "no Server header"
    return True, "Server header is the platform name only"


def verify(
    api: str,
    web: str,
    *,
    expect_commit: str | None = None,
    expect_admin_ui: bool = False,
    rollback: bool = False,
    require_https: bool = True,
    wait: float = 120,
    client: httpx.Client | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> Report:
    api, web = api.rstrip("/"), web.rstrip("/")
    report = Report()
    http = client or httpx.Client(timeout=30, follow_redirects=False)
    if require_https:
        report.add(
            "https_urls",
            urlsplit(api).scheme == "https" and urlsplit(web).scheme == "https",
            "API and website URLs must be https://",
        )

    live = _wait_live(http, api, wait, sleep)
    live_ok = live is not None and live.status_code == 200
    report.add("api_live", live_ok, _status(live))
    if live_ok and expect_commit:
        commit = str(_json(live).get("commit") or "")
        report.add(
            "api_commit",
            bool(commit) and commit.startswith(expect_commit[:12]),
            f"serving {commit[:12] or 'unknown'}, expected {expect_commit[:12]}",
        )
    if live is not None:
        report.add("api_request_id", "x-request-id" in live.headers, "X-Request-ID echoed")
        ok, detail = server_identification_safe(live.headers)
        report.add("api_no_server_header", ok, detail)

    ready = _get(http, f"{api}/health/ready")
    body = _json(ready)
    checks = body.get("checks") if isinstance(body.get("checks"), dict) else {}
    # A code rollback runs on a schema newer than itself (additive, D-054), which
    # readiness reports as 503 "ahead". Only an explicit rollback accepts exactly
    # that, and only with the database itself answering.
    rolled_back = (
        rollback
        and ready is not None
        and ready.status_code == 503
        and checks.get("database") == "ok"
        and checks.get("migrations") == "ahead"
    )
    report.add(
        "api_ready",
        ready is not None and (ready.status_code == 200 or rolled_back),
        f"{_status(ready)} checks={checks}" + (" (rollback)" if rolled_back else ""),
    )
    report.add(
        "api_migrations_ok",
        checks.get("migrations") == "ok" or rolled_back,
        str(checks.get("migrations")),
    )
    capabilities = _get(http, f"{api}/v1/capabilities")
    report.add(
        "api_capabilities",
        capabilities is not None and capabilities.status_code == 200,
        _status(capabilities),
    )
    admin = _get(http, f"{api}/v1/admin/health")
    report.add(
        "api_admin_requires_token",
        admin is not None and admin.status_code in (401, 404),
        _status(admin),
    )
    hook = _get(http, f"{api}/v1/telegram/webhook", method="POST", json={"update_id": 1})
    report.add(
        "api_webhook_requires_secret",
        hook is not None and hook.status_code in (401, 404),
        _status(hook),
    )

    health = _get(http, f"{web}/healthz")
    report.add("web_live", health is not None and health.status_code == 200, _status(health))
    home = _get(http, f"{web}/")
    report.add("web_home", home is not None and home.status_code == 200, _status(home))
    if home is not None:
        headers = home.headers
        report.add("web_nosniff", headers.get("x-content-type-options") == "nosniff")
        report.add(
            "web_frame_ancestors", "frame-ancestors" in headers.get("content-security-policy", "")
        )
        report.add("web_referrer_policy", bool(headers.get("referrer-policy")))
        if require_https:
            report.add("web_hsts", "max-age=" in headers.get("strict-transport-security", ""))
    robots = _get(http, f"{web}/robots.txt")
    text = robots.text if robots is not None and robots.status_code == 200 else ""
    report.add(
        "web_robots_private",
        "Disallow: /admin" in text and "Disallow: /api/" in text,
        _status(robots),
    )
    proxied = _get(http, f"{web}/api/proxy/jobs?limit=1")
    report.add(
        "web_reaches_api", proxied is not None and proxied.status_code == 200, _status(proxied)
    )
    blocked = _get(http, f"{web}/api/proxy/admin/health")
    report.add(
        "web_proxy_blocks_admin",
        blocked is not None and blocked.status_code == 404,
        _status(blocked),
    )
    console = _get(http, f"{web}/admin/login")
    if expect_admin_ui:
        report.add(
            "web_admin_console",
            console is not None and console.status_code == 200,
            _status(console),
        )
    else:
        report.add(
            "web_admin_console_off",
            console is not None and console.status_code == 404,
            _status(console),
        )
    private = _get(http, f"{web}/dashboard")
    report.add(
        "web_private_redirects",
        private is not None
        and private.status_code in (302, 303, 307, 308)
        and "/login" in private.headers.get("location", ""),
        _status(private),
    )
    if private is not None:
        report.add("web_private_no_store", "no-store" in private.headers.get("cache-control", ""))
    return report


# --- monitoring ---------------------------------------------------------------------------


def monitor(
    api: str,
    token: str | None,
    *,
    web: str | None = None,
    wait: float = 120,
    client: httpx.Client | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[int, dict[str, Any]]:
    """API liveness, admin health and the Telegram webhook, plus the website when
    ``web`` is given. A check that could not be made is a reason, never a pass."""
    http = client or httpx.Client(timeout=30)
    api = api.rstrip("/")
    code, summary = _monitor_api(api, token, http, wait, sleep)
    if code != FAILED or summary["status"] == "failing":  # the API answers and accepts us
        severity, reasons = _webhook_problems(api, token or "", http, sleep)
        code, summary = _worsen(code, summary, severity, reasons)
    if web:
        site = _wait_ok(http, f"{web.rstrip('/')}/healthz", wait, sleep)
        if site is None or site.status_code != 200:
            code, summary = _worsen(code, summary, FAILED, ["web_unreachable"])
    return code, summary


def _worsen(
    code: int, summary: dict[str, Any], severity: int, reasons: list[str]
) -> tuple[int, dict[str, Any]]:
    """``summary`` with another check's result added; the worse status wins."""
    if severity == OK:
        return code, summary
    status_value = summary["status"]
    if severity == FAILED and status_value in ("ok", "degraded"):
        status_value = "failing"
    elif severity == DEGRADED and status_value == "ok":
        status_value = "degraded"
    return (
        FAILED if FAILED in (code, severity) else DEGRADED,
        {**summary, "status": status_value, "reasons": [*summary["reasons"], *reasons]},
    )


WEBHOOK_PATH = "/v1/telegram/webhook"
WEBHOOK_UPDATES = frozenset({"message", "callback_query"})
#: Updates Telegram may hold before it counts as a queue rather than a moment's traffic.
WEBHOOK_PENDING_LIMIT = 25
WEBHOOK_RECENT_ERROR_SECONDS = 3600


def _webhook_problems(
    api: str, token: str, http: httpx.Client, sleep: Callable[[float], None]
) -> tuple[int, list[str]]:
    """What Telegram says about the bot's webhook, compared with this API's address."""
    body: dict[str, Any] = {}
    for attempt in range(3):
        if attempt:
            sleep(5)
        response = _get(
            http,
            f"{api}/v1/admin/telegram/webhook",
            headers={"Authorization": f"Bearer {token}"},
        )
        body = _json(response) if response is not None and response.status_code == 200 else {}
        if body.get("state") in ("ok", "not_configured", "token_rejected"):
            break
    state = body.get("state")
    if state == "not_configured":
        return DEGRADED, ["telegram_not_configured"]
    if state == "token_rejected":
        return FAILED, ["telegram_token_rejected"]
    if state == "unreachable":
        return DEGRADED, ["telegram_unreachable"]
    if state != "ok":
        return DEGRADED, ["telegram_webhook_unchecked"]
    url = str(body.get("url") or "")
    if not url:
        return FAILED, ["telegram_webhook_missing"]
    if url != api + WEBHOOK_PATH:
        return FAILED, ["telegram_webhook_wrong_url"]
    pending = int(body.get("pending_updates") or 0)
    error_age = body.get("last_error_seconds_ago")
    recent_error = error_age is not None and error_age <= WEBHOOK_RECENT_ERROR_SECONDS
    if recent_error and pending:
        return FAILED, ["telegram_webhook_failing"]
    reasons = []
    if recent_error:
        reasons.append("telegram_webhook_recent_errors")
    if pending > WEBHOOK_PENDING_LIMIT:
        reasons.append("telegram_webhook_backlog")
    updates = set(body.get("allowed_updates") or [])
    if updates and not updates >= WEBHOOK_UPDATES:
        reasons.append("telegram_webhook_updates_missing")
    return (DEGRADED if reasons else OK), reasons


def _wait_ok(
    http: httpx.Client, url: str, wait: float, sleep: Callable[[float], None]
) -> httpx.Response | None:
    """GET until 200 or ``wait`` seconds pass (a free service may be cold-starting)."""
    deadline = time.monotonic() + wait
    while True:
        response = _get(http, url)
        if response is not None and response.status_code == 200:
            return response
        if time.monotonic() >= deadline:
            return response
        sleep(10)


def _monitor_api(
    api: str,
    token: str | None,
    http: httpx.Client,
    wait: float,
    sleep: Callable[[float], None],
) -> tuple[int, dict[str, Any]]:
    live = _wait_live(http, api, wait, sleep)
    if live is None or live.status_code != 200:
        return FAILED, {"status": "down", "reasons": ["api_unreachable"], "live": _status(live)}
    if not token:
        return FAILED, {"status": "unknown", "reasons": ["admin_token_missing"]}
    response = _get(http, f"{api}/v1/admin/health", headers={"Authorization": f"Bearer {token}"})
    body = _json(response)
    status_value = body.get("status")
    if (
        response is None
        or response.status_code != 200
        or status_value not in ("ok", "degraded", "failing")
    ):
        if response is not None and response.status_code in (401, 403, 404):
            reason = "admin_token_rejected"  # 404: the API has no ADMIN_API_TOKEN
        else:
            checks = _json(_get(http, f"{api}/health/ready")).get("checks")
            down = isinstance(checks, dict) and checks.get("database") == "unavailable"
            reason = "database_unavailable" if down else "admin_health_unavailable"
        return FAILED, {
            "status": "unknown",
            "reasons": [reason],
            "admin_health": _status(response),
        }
    # Status and reason codes only: no counts of personal data, no URLs.
    summary = {"status": status_value, "reasons": list(body.get("reasons") or [])}
    code = OK if status_value == "ok" else DEGRADED if status_value == "degraded" else FAILED
    return code, summary


# --- CLI ------------------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m screed_api.release", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check-config", help="production settings pass the startup guard")
    commands.add_parser("preflight", help="database reachable; migration state")
    mig = commands.add_parser("migrate", help="apply migrations after a named restore point")
    mig.add_argument("--restore-point", required=True, help="name of the Neon branch/snapshot")
    ver = commands.add_parser("verify", help="post-deploy HTTP checks")
    ver.add_argument("--api", required=True)
    ver.add_argument("--web", required=True)
    ver.add_argument("--expect-commit")
    ver.add_argument("--expect-admin-ui", action="store_true")
    ver.add_argument(
        "--rollback",
        action="store_true",
        help="accept a schema ahead of this code (a code rollback onto additive migrations)",
    )
    ver.add_argument("--allow-http", action="store_true", help="local/CI only")
    ver.add_argument("--wait", type=float, default=120)
    mon = commands.add_parser("monitor", help="liveness + admin health (token from env)")
    mon.add_argument("--api", required=True)
    mon.add_argument("--fail-on-degraded", action="store_true")
    mon.add_argument("--wait", type=float, default=120)
    mon.add_argument("--web", help="website base URL; checks /healthz")
    mon.add_argument(
        "--alert-state",
        help="JSON state file: send deduplicated Telegram alerts (TELEGRAM_OPS_CHAT_ID)",
    )
    mon.add_argument(
        "--heartbeat",
        action="store_true",
        help="report to MONITOR_HEARTBEAT_URL that the check ran and its alert was delivered",
    )
    args = parser.parse_args(argv)

    if args.command == "check-config":
        return check_config()
    if args.command == "preflight":
        return preflight()
    if args.command == "migrate":
        return migrate(args.restore_point)
    if args.command == "verify":
        report = verify(
            args.api,
            args.web,
            expect_commit=args.expect_commit,
            expect_admin_ui=args.expect_admin_ui,
            rollback=args.rollback,
            require_https=not args.allow_http,
            wait=args.wait,
        )
        _emit({"ok": report.ok, "checks": report.checks})
        return OK if report.ok else FAILED
    code, summary = monitor(
        args.api, os.environ.get("SCREED_ADMIN_TOKEN"), web=args.web, wait=args.wait
    )
    delivered = True
    if args.alert_state:
        from screed_api.ops_alert import notify, telegram_sender

        try:
            decision = notify(
                str(summary.get("status")), list(summary.get("reasons", [])), Path(args.alert_state)
            )
            delivered = not decision.send or telegram_sender() is not None
            summary = {**summary, "alert": decision.kind if delivered else "not_configured"}
        except Exception as error:  # noqa: BLE001 - alerting must not hide the health result
            delivered = False
            summary = {**summary, "alert": f"send_failed:{type(error).__name__}"}
    if args.heartbeat:
        from screed_api.heartbeat import send

        # "The monitor works", not "production works": Telegram carries the latter. An
        # alert nobody received is the monitor failing, so the second channel says so.
        reported = send(os.environ.get("MONITOR_HEARTBEAT_URL", ""), delivered)
        summary = {**summary, "heartbeat": "accepted" if reported else "not_delivered"}
        delivered = delivered and reported
    _emit(summary)
    if not delivered:
        return FAILED
    if code == DEGRADED and not args.fail_on_degraded:
        return OK
    return code


if __name__ == "__main__":
    sys.exit(main())

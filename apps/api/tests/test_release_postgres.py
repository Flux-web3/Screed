"""Batch 10 release gates and operational detections, against real PostgreSQL.

The release CLI runs in a child process exactly as an operator or the deploy
workflow would run it; databases are disposable scratch databases.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest
from recovery_support import API_ROOT, alembic, child_env, scratch_database
from sqlalchemy import create_engine, select, text, update
from test_search_api_postgres import ADMIN_TOKEN, ingest, make_client

from screed_api.config import Settings
from screed_api.ingestion.connectors import build_default_registry
from screed_api.ingestion.registry import sync_registered_sources
from screed_api.models import Source, SourceRun
from screed_api.observability import response_stats

pytestmark = pytest.mark.postgres
HEADERS = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
PASSWORD = "screed-ci-password"


def release(url: str, *args: str, **env: str) -> tuple[int, dict, str]:
    result = subprocess.run(
        [sys.executable, "-m", "screed_api.release", *args],
        cwd=API_ROOT,
        env=child_env(url, **env),
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    try:
        body = json.loads(result.stdout) if result.stdout.strip() else {}
    except json.JSONDecodeError:
        body = {}
    return result.returncode, body, result.stdout + result.stderr


def execute(url: str, statement: str) -> None:
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(text(statement))
    finally:
        engine.dispose()


# --- preflight and migrate ------------------------------------------------------------


def test_preflight_and_migrate_gate_the_schema() -> None:
    with scratch_database("screed_release") as url:
        code, body, _ = release(url, "preflight")
        assert (code, body["state"]) == (2, "not_migrated")

        alembic(url, "upgrade", "0007_source_kill_switch")
        code, body, _ = release(url, "preflight")
        assert (code, body["state"]) == (2, "pending")

        # No restore point, no migration.
        code, _, output = release(url, "migrate")
        assert code == 2 and "--restore-point" in output  # argparse: required
        code, body, _ = release(url, "migrate", "--restore-point", " x ")
        assert code == 1 and "restore point is required" in body["error"]
        code, body, _ = release(url, "preflight")
        assert body["state"] == "pending"  # untouched

        code, body, _ = release(url, "migrate", "--restore-point", "neon-branch-pre-rc")
        assert code == 0, body
        assert body["before"]["state"] == "pending" and body["after"]["state"] == "ok"
        assert body["restore_point"] == "neon-branch-pre-rc"
        assert release(url, "preflight")[0] == 0
        # Re-running is a no-op that still confirms the head.
        code, body, _ = release(url, "migrate", "--restore-point", "neon-branch-pre-rc")
        assert code == 0 and body["before"]["state"] == "ok"


def test_migrate_refuses_a_database_ahead_of_the_code() -> None:
    with scratch_database("screed_release_ahead") as url:
        alembic(url, "upgrade", "head")
        execute(url, "UPDATE alembic_version SET version_num = '9999_future_release'")
        code, body, _ = release(url, "preflight")
        assert (code, body["state"]) == (0, "ahead")  # rollback onto an additive schema
        code, body, _ = release(url, "migrate", "--restore-point", "rollback-check")
        assert code == 1 and "ahead" in body["refused"]


def test_unreachable_database_fails_without_printing_the_url() -> None:
    with scratch_database("screed_release_gone") as url:
        bad = url.rsplit("/", 1)[0] + "/screed_database_that_does_not_exist"
    code, body, output = release(bad, "preflight")
    assert code == 1 and body["database"] == "unreachable"
    assert PASSWORD not in output and "screed_database_that_does_not_exist" not in output


# --- configuration -----------------------------------------------------------------------


def test_check_config_names_problems_never_values() -> None:
    with scratch_database("screed_release_cfg") as url:
        code, body, output = release(
            url, "check-config", ENVIRONMENT="production", ADMIN_API_TOKEN="short-secret-x"
        )
        assert code == 1
        assert "ADMIN_API_TOKEN must be at least 32 characters" in body["problems"]
        assert "short-secret-x" not in output and PASSWORD not in output

        good = {
            "ENVIRONMENT": "production",
            "APP_BASE_URL": "https://screed.example",
            "CORS_ALLOWED_ORIGINS": "[]",
            "ADMIN_API_TOKEN": "a" * 40,
            "RATE_LIMIT_BACKEND": "postgres",
            "RATE_LIMIT_HASH_SECRET": "b" * 40,
            "EMAIL_BACKEND": "none",
            "LOG_FORMAT": "json",
            "INGESTION_ALLOW_FIXTURE_SOURCES": "false",
        }
        code, body, _ = release(url, "check-config", **good)
        assert code == 0, body

        code, body, _ = release(url, "check-config", ENVIRONMENT="development")
        assert code == 1  # a release check only passes for production settings


# --- operational detections (admin health) -----------------------------------------------


def health(factory, **overrides) -> dict:  # noqa: ANN001, ANN003
    client = make_client(factory, **overrides)
    response = client.get("/v1/admin/health", headers=HEADERS)
    assert response.status_code == 200
    return response.json()


def test_enabled_unapproved_live_source_is_a_failing_violation(pg_session_factory) -> None:
    with pg_session_factory() as session, session.begin():
        sync_registered_sources(session, build_default_registry(Settings(_env_file=None)))
        # Bypass the kill-switch API (which refuses this) as a stray SQL change would.
        session.execute(update(Source).where(Source.source_key == "jobicy").values(is_enabled=True))
    body = health(pg_session_factory)
    assert body["status"] == "failing"
    assert "source_enabled_without_approval" in body["reasons"]
    assert body["ingestion"]["enabled_without_approval"] == ["jobicy"]


def test_a_run_by_an_unapproved_live_source_is_reported(pg_session_factory) -> None:
    with pg_session_factory() as session, session.begin():
        sync_registered_sources(session, build_default_registry(Settings(_env_file=None)))
        source_id = session.scalar(select(Source.id).where(Source.source_key == "jobicy"))
        session.add(SourceRun(source_id=source_id, status="succeeded", trigger="manual"))
    body = health(pg_session_factory)
    assert "unapproved_source_ran" in body["reasons"]
    assert body["ingestion"]["unapproved_runs_24h"] == ["jobicy"]


def test_fixture_runs_are_a_violation_only_in_production(pg_session_factory) -> None:
    ingest(pg_session_factory, "fixture_board_a", at=datetime.now(UTC))
    body = health(pg_session_factory)
    assert "fixture_source_ran_in_production" not in body["reasons"]
    assert body["ingestion"]["fixture_runs_24h"] == ["fixture_board_a"]


def test_database_growth_and_api_errors_degrade_health(pg_session_factory) -> None:
    # The size covers every database of the server, here also those of other tests.
    body = health(pg_session_factory, ops_database_size_warn_mb=1_000_000)
    assert "database_size_high" not in body["reasons"]
    body = health(pg_session_factory, ops_database_size_warn_mb=1)
    assert "database_size_high" in body["reasons"]
    assert body["storage"]["database_bytes"] > body["storage_warn_bytes"]
    with pg_session_factory() as session:
        own = session.scalar(text("SELECT pg_database_size(current_database())"))
        other = session.scalar(text("SELECT pg_database_size('postgres')"))
    assert body["storage"]["database_bytes"] >= own + other - 1024**2

    for _ in range(3):
        response_stats.record(500)
    body = health(pg_session_factory, ops_api_error_threshold=3)
    assert "api_server_errors" in body["reasons"]
    assert body["api"]["server_errors"] >= 3
    assert set(body["api"]) == {
        "window_minutes",
        "requests",
        "server_errors",
        "requests_since_start",
        "server_errors_since_start",
        "process_uptime_seconds",
    }


def test_old_runs_do_not_count_as_recent_violations(pg_session_factory) -> None:
    with pg_session_factory() as session, session.begin():
        sync_registered_sources(session, build_default_registry(Settings(_env_file=None)))
        source_id = session.scalar(select(Source.id).where(Source.source_key == "jobicy"))
        session.add(
            SourceRun(
                source_id=source_id,
                status="failed",
                trigger="manual",
                started_at=datetime.now(UTC) - timedelta(days=3),
            )
        )
    assert "unapproved_source_ran" not in health(pg_session_factory)["reasons"]

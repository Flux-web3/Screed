"""Batch 8: migration resilience against real, disposable PostgreSQL databases.

Each test creates its own database and runs the real Alembic command line in a
child process, as a deploy does. Historical migrations are never modified.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient
from recovery_support import (
    API_ROOT,
    alembic,
    child_env,
    popen_alembic,
    revision,
    scratch_database,
    session_factory,
)
from sqlalchemy import create_engine, text

from screed_api import recovery
from screed_api.config import Settings
from screed_api.db.migration_state import expected_migration_head
from screed_api.ingestion.connectors import build_default_registry
from screed_api.main import create_app
from screed_api.worker.runner import SchemaNotReady, Worker

pytestmark = pytest.mark.postgres

REVISIONS = (
    "0001_initial_schema",
    "0002_ingestion_framework",
    "0003_intelligence_search_worker",
    "0004_accounts_prefs_matching",
    "0005_notifications_telegram",
    "0006_job_update_alerts",
    "0007_source_kill_switch",
    "0008_shared_rate_limits",
    "0009_saved_searches_job_reports",
    "0010_duplicate_review",
    "0011_applications",
    "0012_candidate_profile",
    "0013_interview_prep",
    "0014_career_documents",
    "0015_telegram_login",
    "0016_remote_eligibility",
    "0016a_hidden_jobs",
    "0016b_owner_dashboard",
    "0016c_support_contacts",
    "0016d_match_visits",
    "0016e_remote_areas",
    "0016f_viewed_jobs",
    "0016g_copy_index",
    "0016h_not_interested_jobs",
    "0017_job_freshness",
    "0018_job_retention",
    "0019_started_applications",
    "0020_advert_facts",
    "0021_career_details",
)
HEAD = REVISIONS[-1]
COLUMNS = text(
    """
    SELECT table_name, column_name, data_type, is_nullable, coalesce(column_default, '')
    FROM information_schema.columns WHERE table_schema = 'public'
    ORDER BY 1, 2
    """
)


def test_revision_list_matches_the_migration_directory() -> None:
    assert expected_migration_head() == HEAD  # a new migration must be added to REVISIONS


def schema(url: str) -> dict[str, Any]:
    """Columns, constraints and indexes: what a fresh install and an upgrade must share."""
    shape = recovery.fingerprint(url)
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            columns = [list(row) for row in connection.execute(COLUMNS)]
    finally:
        engine.dispose()
    return {
        "revision": shape["revision"],
        "columns": columns,
        "constraints": shape["constraints"],
        "indexes": shape["indexes"],
    }


@pytest.fixture(scope="module")
def head_schema() -> Iterator[dict[str, Any]]:
    with scratch_database("screed_fresh") as url:
        alembic(url, "upgrade", "head")
        yield schema(url)


def execute(url: str, *statements: str, **params: Any) -> None:
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            for statement in statements:
                connection.execute(text(statement), params)
    finally:
        engine.dispose()


def scalar(url: str, statement: str, **params: Any) -> Any:
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            return connection.execute(text(statement), params).scalar()
    finally:
        engine.dispose()


def seed_at(url: str, at: str) -> None:
    """Synthetic rows using only columns that exist at revision ``at``."""
    execute(
        url,
        "INSERT INTO companies (id, name, normalized_name) VALUES "
        "('00000000-0000-4000-8000-000000000001', 'Probe Co (synthetic)', 'probe co')",
        "INSERT INTO sources (id, source_key, display_name, is_enabled) VALUES "
        "('00000000-0000-4000-8000-000000000002', 'migration_probe', 'Probe', false)",
        "INSERT INTO jobs (id, company_id, title, canonical_url) VALUES "
        "('00000000-0000-4000-8000-000000000003', '00000000-0000-4000-8000-000000000001', "
        "'Probe engineer (synthetic)', 'https://example.invalid/jobs/1')",
    )
    if REVISIONS.index(at) >= REVISIONS.index("0004_accounts_prefs_matching"):
        execute(
            url,
            "INSERT INTO users (id) VALUES ('00000000-0000-4000-8000-000000000004')",
            "INSERT INTO user_identities (user_id, provider, provider_subject) VALUES "
            "('00000000-0000-4000-8000-000000000004', 'email', 'probe@example.invalid')",
        )


def seeded_rows(url: str) -> dict[str, Any]:
    return {
        "company": scalar(url, "SELECT name FROM companies"),
        "source": scalar(url, "SELECT display_name || ':' || is_enabled FROM sources"),
        "job": scalar(url, "SELECT title || ':' || company_id FROM jobs"),
    }


@pytest.mark.parametrize("start", ("base", *REVISIONS[:-1]))
def test_upgrade_from_every_previous_revision_converges_and_keeps_data(
    start: str, head_schema: dict[str, Any]
) -> None:
    with scratch_database("screed_upgrade") as url:
        if start != "base":
            alembic(url, "upgrade", start)
            assert revision(url) == start
            seed_at(url, start)
            before = seeded_rows(url)
        alembic(url, "upgrade", "head")
        assert schema(url) == head_schema  # identical to a fresh install
        if start != "base":
            assert seeded_rows(url) == before
            if REVISIONS.index(start) >= REVISIONS.index("0004_accounts_prefs_matching"):
                assert scalar(url, "SELECT count(*) FROM user_identities") == 1
        report = recovery.integrity_report(url)
        assert report["ok"], report["problems"]
        assert alembic(url, "check").returncode == 0  # ORM and migrations agree


def test_downgrade_and_reupgrade_of_additive_migrations(head_schema: dict[str, Any]) -> None:
    """0008 and 0007 only add objects; reverting them drops only what they added."""
    with scratch_database("screed_downgrade") as url:
        alembic(url, "upgrade", "0006_job_update_alerts")
        seed_at(url, "0006_job_update_alerts")
        alembic(url, "upgrade", "head")
        before = seeded_rows(url)
        execute(
            url,
            "UPDATE sources SET disabled_reason = 'probe' WHERE source_key = 'migration_probe'",
        )
        alembic(url, "downgrade", "0006_job_update_alerts")
        assert revision(url) == "0006_job_update_alerts"
        assert scalar(url, "SELECT to_regclass('rate_limit_counters')") is None
        assert seeded_rows(url) == before  # earlier data untouched
        alembic(url, "upgrade", "head")
        assert schema(url) == head_schema
        assert seeded_rows(url) == before
        # The downgrade dropped 0007's column, so its values are gone (documented).
        assert scalar(url, "SELECT disabled_reason FROM sources") is None


MARK = (
    "(user_id, job_id, title, title_key, company_name, company_key, location_text, country_code,"
    " city, work_mode, employment_type, source_ids, {at}) VALUES "
    "('00000000-0000-4000-8000-000000000004', '00000000-0000-4000-8000-00000000000{n}', "
    "'Probe {n}', 'probe {n}', 'Probe Co (synthetic)', 'probe co', 'Lagos', 'NG', 'Lagos', "
    "'hybrid', 'full_time', '[\"x\"]', '2026-01-0{n} 10:00+00')"
)


def test_hidden_and_viewed_rows_are_not_touched_by_the_not_interested_table(
    head_schema: dict[str, Any],
) -> None:
    """0016h copies nothing: what was hidden stays hidden, and nothing else. Its downgrade
    drops only its own table."""

    def rows(url: str) -> list[Any]:
        return [
            scalar(url, f"SELECT json_agg(t ORDER BY t.id)::text FROM {table} t")
            for table in ("hidden_jobs", "viewed_jobs")
        ]

    with scratch_database("screed_marks") as url:
        alembic(url, "upgrade", "0016g_copy_index")
        seed_at(url, "0016g_copy_index")
        for n in (3, 5, 6):  # the seeded job, and two the catalogue no longer has
            execute(url, "INSERT INTO hidden_jobs " + MARK.format(at="hidden_at", n=n))
        for n in (3, 7):
            execute(url, "INSERT INTO viewed_jobs " + MARK.format(at="viewed_at", n=n))
        before = rows(url)
        assert "Probe 5" in before[0] and "Probe 7" in before[1]
        alembic(url, "upgrade", "head")
        assert rows(url) == before
        assert scalar(url, "SELECT count(*) FROM not_interested_jobs") == 0
        execute(url, "INSERT INTO not_interested_jobs " + MARK.format(at="not_interested_at", n=3))
        alembic(url, "downgrade", "0016g_copy_index")
        assert scalar(url, "SELECT to_regclass('not_interested_jobs')") is None
        assert rows(url) == before
        alembic(url, "upgrade", "head")
        assert schema(url) == head_schema
        assert rows(url) == before


def test_the_freshness_columns_change_no_row(head_schema: dict[str, Any]) -> None:
    """0017 adds empty columns and a table; marks of the deprecated kind stay as they are."""
    with scratch_database("screed_fresh") as url:
        alembic(url, "upgrade", "0016h_not_interested_jobs")
        seed_at(url, "0016h_not_interested_jobs")
        execute(url, "INSERT INTO not_interested_jobs " + MARK.format(at="not_interested_at", n=3))
        before = seeded_rows(url)
        marks = scalar(url, "SELECT json_agg(t)::text FROM not_interested_jobs t")
        file = scalar(url, "SELECT pg_relation_filenode('jobs')")
        alembic(url, "upgrade", "head")
        assert scalar(url, "SELECT pg_relation_filenode('jobs')") == file  # not rewritten
        assert seeded_rows(url) == before
        assert scalar(url, "SELECT json_agg(t)::text FROM not_interested_jobs t") == marks
        assert scalar(url, "SELECT count(*) FROM hidden_jobs") == 0
        alembic(url, "downgrade", "0016h_not_interested_jobs")
        assert seeded_rows(url) == before
        alembic(url, "upgrade", "head")
        assert schema(url) == head_schema


def test_0019_to_0021_change_nothing_a_user_has_recorded(head_schema: dict[str, Any]) -> None:
    """From production's revision and back: every value of every row stays as it was."""
    tables = ("users", "jobs", "applications", "application_events", "saved_jobs", "hidden_jobs")
    with scratch_database("screed_records") as url:
        alembic(url, "upgrade", "0018_job_retention")
        seed_at(url, "0018_job_retention")
        execute(
            url,
            "INSERT INTO applications (user_id, job_id, company_name, job_title, applied_on, "
            "status, status_changed_at, notes, dedupe_key, created_at, updated_at) "
            "SELECT u.id, j.id, 'A', 'B', '2026-12-01', 'interview', now(), 'Mine', 'a|b', "
            "now(), now() FROM users u, jobs j",
            "INSERT INTO application_events (application_id, user_id, kind, details, created_at) "
            "SELECT id, user_id, 'created', '{}', now() FROM applications",
            "INSERT INTO saved_jobs (user_id, job_id, saved_at) "
            "SELECT u.id, j.id, now() FROM users u, jobs j",
            "INSERT INTO hidden_jobs (user_id, job_id, title, title_key, source_ids, hidden_at) "
            "SELECT u.id, j.id, j.title, 'k', '[]', now() FROM users u, jobs j",
        )
        before = {t: scalar(url, f"SELECT json_agg(to_jsonb(t)) FROM {t} t") for t in tables}
        assert all(len(rows) == 1 for rows in before.values())
        alembic(url, "upgrade", "head")
        assert schema(url) == head_schema
        for table, rows in before.items():
            now = scalar(url, f"SELECT json_agg(to_jsonb(t)) FROM {table} t")
            assert {key: now[0][key] for key in rows[0]} == rows[0], table
        alembic(url, "downgrade", "0018_job_retention")
        after = {t: scalar(url, f"SELECT json_agg(to_jsonb(t)) FROM {t} t") for t in tables}
        assert after == before


def test_a_downgrade_never_drops_an_application_in_progress() -> None:
    """0019 allows one more status. With such an application the downgrade is refused whole."""
    with scratch_database("screed_started") as url:
        alembic(url, "upgrade", "head")
        execute(
            url,
            "WITH u AS (INSERT INTO users DEFAULT VALUES RETURNING id) INSERT INTO applications "
            "(user_id, company_name, job_title, applied_on, status, status_changed_at, "
            "dedupe_key, created_at, updated_at) SELECT id, 'A', 'B', '2026-12-01', 'started', "
            "now(), 'a|b', now(), now() FROM u",
        )
        with pytest.raises(Exception, match="valid_status"):
            alembic(url, "downgrade", "0017_job_freshness")
        assert scalar(url, "SELECT version_num FROM alembic_version") == HEAD
        execute(url, "UPDATE applications SET status = 'applied'")
        alembic(url, "downgrade", "0017_job_freshness")
        assert scalar(url, "SELECT count(*) FROM applications") == 1


def test_full_downgrade_to_base_and_back_on_an_empty_database(
    head_schema: dict[str, Any],
) -> None:
    with scratch_database("screed_roundtrip") as url:
        alembic(url, "upgrade", "head")
        alembic(url, "downgrade", "base")
        assert revision(url) is None
        tables = scalar(
            url,
            "SELECT count(*) FROM pg_tables WHERE schemaname = 'public' "
            "AND tablename <> 'alembic_version'",
        )
        assert tables == 0
        alembic(url, "upgrade", "head")
        assert schema(url) == head_schema


def other_backends(url: str) -> int:
    return scalar(
        url,
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE datname = current_database() AND pid <> pg_backend_pid()",
    )


def wait_until(condition, timeout: float = 30.0) -> None:  # noqa: ANN001
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("condition not reached in time")
        time.sleep(0.1)


def test_killed_upgrade_rolls_back_completely_and_can_be_rerun(
    head_schema: dict[str, Any],
) -> None:
    with scratch_database("screed_interrupt") as url:
        alembic(url, "upgrade", "0006_job_update_alerts")
        seed_at(url, "0006_job_update_alerts")
        before = seeded_rows(url)

        # Hold a lock on ``sources`` so 0007 (ALTER TABLE sources) blocks mid-upgrade.
        blocker = create_engine(url).connect()
        blocker.execute(text("LOCK TABLE sources IN ACCESS EXCLUSIVE MODE"))
        upgrade = popen_alembic(url, "upgrade", "head")
        try:
            wait_until(
                lambda: (
                    scalar(
                        url,
                        "SELECT count(*) FROM pg_locks l JOIN pg_class c ON c.oid = l.relation "
                        "WHERE c.relname = 'sources' AND NOT l.granted",
                    )
                    == 1
                )
            )
            os.kill(upgrade.pid, signal.SIGKILL)  # the deploy process dies mid-migration
            upgrade.wait(timeout=30)
        finally:
            blocker.rollback()
            blocker.close()
            blocker.engine.dispose()
        assert upgrade.returncode == -signal.SIGKILL
        # The orphaned server session notices the dead client and rolls back.
        wait_until(lambda: other_backends(url) == 0)

        assert revision(url) == "0006_job_update_alerts"
        assert (
            scalar(
                url,
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_name = 'sources' AND column_name = 'disabled_reason'",
            )
            == 0
        )
        assert scalar(url, "SELECT to_regclass('rate_limit_counters')") is None
        assert seeded_rows(url) == before
        # The migration advisory lock died with the session: a rerun is not blocked.
        assert scalar(url, "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'") == 0

        alembic(url, "upgrade", "head")
        assert schema(url) == head_schema
        assert seeded_rows(url) == before
        assert recovery.integrity_report(url)["ok"]


def test_failed_upgrade_leaves_the_previous_revision_intact() -> None:
    with scratch_database("screed_failed") as url:
        alembic(url, "upgrade", "0006_job_update_alerts")
        seed_at(url, "0006_job_update_alerts")
        before = seeded_rows(url)
        # A conflicting object makes 0008 fail after 0007 already ran in the same upgrade.
        execute(url, "CREATE TABLE rate_limit_counters (conflict integer)")
        failed = alembic(url, "upgrade", "head", check=False)
        assert failed.returncode != 0
        assert "already exists" in failed.stderr
        # One transaction for the whole upgrade: 0007 was rolled back too.
        assert revision(url) == "0006_job_update_alerts"
        assert (
            scalar(
                url,
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_name = 'sources' AND column_name = 'enabled_changed_at'",
            )
            == 0
        )
        assert seeded_rows(url) == before
        execute(url, "DROP TABLE rate_limit_counters")  # the operator removes the conflict
        alembic(url, "upgrade", "head")
        assert revision(url) == HEAD


def test_concurrent_upgrades_are_serialised_by_the_advisory_lock(
    head_schema: dict[str, Any],
) -> None:
    with scratch_database("screed_concurrent") as url:
        first = popen_alembic(url, "upgrade", "head")
        second = popen_alembic(url, "upgrade", "head")
        results = [process.communicate(timeout=300) for process in (first, second)]
        assert first.returncode == 0, results[0][1][-2000:]
        assert second.returncode == 0, results[1][1][-2000:]
        assert schema(url) == head_schema
        assert scalar(url, "SELECT count(*) FROM alembic_version") == 1


def worker_cli(url: str, command: str = "once") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "screed_api.worker.cli", command],
        cwd=API_ROOT,
        env=child_env(url, ENVIRONMENT="test"),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def test_worker_refuses_a_database_that_is_behind_the_code() -> None:
    with scratch_database("screed_behind") as url:
        refused = worker_cli(url)  # never migrated
        assert refused.returncode == 3, refused.stderr
        assert json.loads(refused.stderr.strip().splitlines()[-1])["error"] == "schema_not_ready"

        alembic(url, "upgrade", "0007_source_kill_switch")
        refused = worker_cli(url)
        assert refused.returncode == 3
        message = json.loads(refused.stderr.strip().splitlines()[-1])["message"]
        assert "pending" in message and "0007_source_kill_switch" in message
        # Nothing was scheduled or recorded against the old schema.
        assert scalar(url, "SELECT count(*) FROM scheduled_tasks") == 0
        assert scalar(url, "SELECT count(*) FROM worker_heartbeats") == 0

        alembic(url, "upgrade", "head")
        ran = worker_cli(url)
        assert ran.returncode == 0, ran.stderr
        # Seven maintenance tasks, two fixtures, sixty approved-but-off live sources.
        assert len(json.loads(ran.stdout)["ran"]) == 75


def test_a_scheduled_run_that_a_pending_migration_stops_is_not_reported_as_a_success(
    tmp_path: Path,
) -> None:
    """The workflow's own shell step around the real worker: green only if it did its work."""
    flow = yaml.safe_load((API_ROOT.parents[1] / ".github/workflows/worker.yml").read_text())
    (job,) = flow["jobs"].values()
    step = next(s for s in job["steps"] if s.get("id") == "batch")
    python = tmp_path / "python"  # the test database has no restricted role
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@" --allow-owner-role\n')
    python.chmod(0o755)
    output = tmp_path / "output"

    def scheduled_run(url: str) -> subprocess.CompletedProcess[str]:
        output.unlink(missing_ok=True)
        env = child_env(url, ENVIRONMENT="test", TELEGRAM_BOT_TOKEN="", GITHUB_OUTPUT=str(output))
        return subprocess.run(
            ["bash", "-e", "-c", step["run"]],  # the options GitHub uses
            cwd=API_ROOT,
            env={**env, "PATH": f"{tmp_path}:{env['PATH']}"},
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )

    with scratch_database("screed_behind_scheduled") as url:
        alembic(url, "upgrade", "head")
        alembic(url, "downgrade", "-1")
        stopped = scheduled_run(url)
        assert '"outcome": "schema_not_ready"' in stopped.stdout
        assert scalar(url, "SELECT count(*) FROM source_runs") == 0
        assert not output.exists()  # nor does the outside heartbeat count it as done
        assert stopped.returncode == 3, stopped.stdout[-500:]
        assert "::error::" in stopped.stdout

        alembic(url, "upgrade", "head")
        ran = scheduled_run(url)
        # Sources that are switched off are skipped on purpose: that is no failure.
        assert ran.returncode == 0, ran.stdout[-2000:] + ran.stderr[-2000:]
        assert '"skipped"' in ran.stdout and "::error::" not in ran.stdout
        assert output.read_text() == "finished=true\n"


def test_database_ahead_of_the_code_is_reported_and_tolerated() -> None:
    """A rolled-back release meets a database migrated by the newer release."""
    with scratch_database("screed_ahead") as url:
        alembic(url, "upgrade", "head")
        execute(url, "UPDATE alembic_version SET version_num = '0099_from_a_newer_release'")
        settings = Settings(_env_file=None, environment="test")
        with session_factory(url) as factory:
            app = create_app(settings)
            app.state.session_factory = factory
            ready = TestClient(app).get("/health/ready")
            assert ready.status_code == 503
            assert ready.json()["checks"]["migrations"] == "ahead"
            assert "0099" not in ready.text  # readiness never reveals revisions

            worker = Worker(
                factory, settings, build_default_registry(), require_current_schema=True
            )
            assert worker.check_schema()["state"] == "ahead"
            assert worker.start()["desired"] == 9  # additive migrations: older code still runs

            execute(url, "DELETE FROM alembic_version")
            with pytest.raises(SchemaNotReady):
                worker.start()

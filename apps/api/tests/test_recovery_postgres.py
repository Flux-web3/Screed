"""Batch 8: a real backup → restore → verify round trip on disposable PostgreSQL.

The data is synthetic: fixture jobs, test accounts and a fake Telegram. Every
database other than the main test database is created and dropped by the test.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from recovery_support import (
    API_ROOT,
    alembic,
    child_env,
    revision,
    scratch_database,
    session_factory,
)
from sqlalchemy import create_engine, func, select, text, update
from sqlalchemy.orm import Session, sessionmaker
from test_accounts_postgres import Env
from test_lifecycle_worker_postgres import MutableClock, make_worker
from test_notifications_postgres import NotifyEnv
from test_search_api_postgres import ingest

from screed_api import recovery
from screed_api.models import (
    AuthSession,
    Job,
    Notification,
    RateLimitCounter,
    SavedJob,
    ScheduledTask,
    SourceRun,
    User,
)
from screed_api.ratelimit import PostgresRateLimiter
from screed_api.worker.scheduler import claim_next

pytestmark = pytest.mark.postgres

ROW_TABLES = (
    "users",
    "user_identities",
    "user_credentials",
    "auth_sessions",
    "preference_profiles",
    "saved_jobs",
    "notification_channels",
    "user_notification_settings",
    "notifications",
    "notification_transitions",
    "sources",
    "source_runs",
    "job_sources",
    "jobs",
    "companies",
    "scheduled_tasks",
    "task_runs",
    "worker_heartbeats",
    "rate_limit_counters",
    "security_audit_events",
)


def seed(factory: sessionmaker[Session]) -> dict[str, object]:
    """Populate every area the recovery procedure must preserve."""
    ingest(factory, "fixture_board_a")
    ingest(factory, "fixture_board_b")
    with factory() as session, session.begin():
        session.execute(update(Job).values(is_synthetic=False))  # test database only
    env = NotifyEnv(factory)
    env.subscriber(min_score=50)
    env.generate()
    assert env.deliver().sent >= 1  # fake Telegram confirmed delivery
    saver = env.user("grace@example.com")
    with factory() as session:
        job_id = session.scalar(select(Job.id).order_by(Job.id).limit(1))
    assert env.client.put(f"/v1/me/saved-jobs/{job_id}", headers=saver).status_code in (200, 201)

    # Scheduled work, with one task leased by a worker that is "still running".
    clock = MutableClock(env.clock())
    worker = make_worker(factory, clock, worker_id="w-before-backup")
    worker.start()
    with factory() as session, session.begin():
        leased = claim_next(
            session, worker_id="w-before-backup", now=clock(), lease=timedelta(hours=2)
        )
        assert leased is not None

    limiter = PostgresRateLimiter(lambda: factory, b"test-secret", now=env.clock)
    for _ in range(3):
        limiter.hit("login", "203.0.113.9", 10, 60)
    return {"leased_task": leased.task_key, "saved_job": job_id}


def counts(factory: sessionmaker[Session]) -> dict[str, int]:
    with factory() as session:
        return {
            table: session.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()
            for table in ROW_TABLES
        }


def run_cli(*args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "screed_api.recovery", *args],
        cwd=API_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def test_backup_restore_round_trip_preserves_everything(
    pg_session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    seeded = seed(pg_session_factory)
    source_url = pg_session_factory.kw["bind"].url.render_as_string(hide_password=False)
    before = counts(pg_session_factory)
    assert all(before[t] > 0 for t in ROW_TABLES), before  # every area really holds data

    dump = tmp_path / "screed.dump"
    with scratch_database("screed_restore") as target_url:
        # The real command line, as the runbook uses it; the password is only in the env.
        backed_up = run_cli("backup", str(dump), env=child_env(source_url))
        assert backed_up.returncode == 0, backed_up.stderr
        assert "screed-ci-password" not in backed_up.stdout + backed_up.stderr
        manifest = json.loads(recovery.manifest_path(dump).read_text())
        assert manifest["fingerprint"]["revision"] == revision(source_url)
        assert "ada@example.com" not in recovery.manifest_path(dump).read_text()  # hashes only

        restored = run_cli(
            "restore", str(dump), env=child_env(source_url, SCREED_RESTORE_TARGET_URL=target_url)
        )
        assert restored.returncode == 0, restored.stderr
        verified = run_cli(
            "verify",
            "--url",
            target_url,
            "--manifest",
            str(recovery.manifest_path(dump)),
            env=child_env(source_url),
        )
        assert verified.returncode == 0, verified.stdout + verified.stderr
        report = json.loads(verified.stdout)
        assert report["ok"] and report["matches_backup"] and report["differences"] == []
        assert report["migration_state"] == "ok" and report["problems"] == []
        assert report["keys_checked"] > 50  # every PK, unique and FK constraint

        with session_factory(target_url) as restored_factory:
            assert counts(restored_factory) == before
            with restored_factory() as session:
                task = session.scalars(
                    select(ScheduledTask).where(ScheduledTask.task_key == seeded["leased_task"])
                ).one()
                assert task.lease_owner == "w-before-backup"  # the lease survived
                assert session.scalar(
                    select(func.count()).where(SavedJob.job_id == seeded["saved_job"])
                )
                login_window = session.scalars(
                    select(RateLimitCounter).where(RateLimitCounter.scope == "login")
                ).one()
                assert login_window.current_count == 3  # the window survives a restore
                assert session.scalar(
                    select(func.count()).where(Notification.status == "sent")
                ) == before_sent(pg_session_factory)
                assert session.scalar(select(func.count()).select_from(SourceRun)) == 2
            # Nobody can use it yet, whatever connects to it.
            restored_env = Env(restored_factory)
            assert restored_env.login("grace@example.com").status_code == 500
            made_safe = subprocess.run(
                [sys.executable, "-m", "screed_api.after_restore", "secure"],
                cwd=API_ROOT,
                env=child_env(
                    source_url,
                    SCREED_RESTORE_TARGET_URL=target_url,
                    SCREED_PREVIOUS_URL=source_url,
                ),
                capture_output=True,
                text=True,
                timeout=120,
            )
            assert made_safe.returncode == 0, made_safe.stderr
            assert "example.com" not in made_safe.stdout and json.loads(made_safe.stdout)["ok"]
            restored_factory.kw["bind"].dispose()  # connections opened before then

            # The restored database is usable: an existing user signs in and sees their data.
            login = restored_env.login("grace@example.com")
            assert login.status_code == 200, login.text
            headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
            saved = restored_env.client.get("/v1/me/saved-jobs", headers=headers)
            assert saved.status_code == 200 and len(saved.json()["items"]) == 1

            # A worker on the restored database waits for the lease, then recovers it.
            clock = MutableClock(restored_env.clock() + timedelta(minutes=1))
            worker = make_worker(restored_factory, clock, worker_id="w-after-restore")
            ran = {r["task_key"] for r in worker.run_due().ran}
            assert seeded["leased_task"] not in ran
            clock.advance(hours=3)
            ran = {r["task_key"] for r in worker.run_due().ran}
            assert seeded["leased_task"] in ran

        # Migrations treat the restored database as current.
        assert alembic(target_url, "upgrade", "head").returncode == 0
        assert alembic(target_url, "check").returncode == 0


def before_sent(factory: sessionmaker[Session]) -> int:
    with factory() as session:
        return session.scalar(select(func.count()).where(Notification.status == "sent"))


def test_restore_refuses_a_database_that_has_tables(
    pg_session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    source_url = pg_session_factory.kw["bind"].url.render_as_string(hide_password=False)
    dump = tmp_path / "screed.dump"
    recovery.backup(source_url, dump)
    with pytest.raises(recovery.RecoveryError, match="already exists"):
        recovery.backup(source_url, dump)  # never overwrites a backup
    with pytest.raises(recovery.RecoveryError, match="already has"):
        recovery.restore(dump, source_url)  # the live database is never replaced
    with pytest.raises(recovery.RecoveryError, match="does not exist"):
        recovery.restore(tmp_path / "missing.dump", source_url)
    refused = run_cli("restore", str(dump), env=child_env(source_url))
    assert refused.returncode == 2 and "SCREED_RESTORE_TARGET_URL" in refused.stderr


def test_truncated_dump_restores_nothing(
    pg_session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    ingest(pg_session_factory, "fixture_board_a")
    source_url = pg_session_factory.kw["bind"].url.render_as_string(hide_password=False)
    dump = tmp_path / "screed.dump"
    recovery.backup(source_url, dump)
    damaged = tmp_path / "damaged.dump"
    damaged.write_bytes(dump.read_bytes()[: dump.stat().st_size * 2 // 3])
    with scratch_database("screed_restore") as target_url:
        with pytest.raises(recovery.RecoveryError):
            recovery.restore(damaged, target_url)
        # --single-transaction: a failed restore leaves the target empty, not half-loaded.
        assert recovery.fingerprint(target_url)["tables"] == {}
        recovery.restore(dump, target_url)  # the intact dump still restores
        assert recovery.verify(target_url, recovery.manifest_path(dump))["ok"]


def test_verify_detects_lost_rows_orphans_and_unvalidated_constraints(
    pg_session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    ingest(pg_session_factory, "fixture_board_a")
    env = Env(pg_session_factory)
    env.user("ada@example.com")
    source_url = pg_session_factory.kw["bind"].url.render_as_string(hide_password=False)
    dump = tmp_path / "screed.dump"
    recovery.backup(source_url, dump)
    with scratch_database("screed_restore") as target_url:
        recovery.restore(dump, target_url)
        engine = create_engine(target_url)
        try:
            with engine.begin() as connection:
                connection.execute(text("DELETE FROM auth_sessions"))
                connection.execute(
                    text("ALTER TABLE job_sources DROP CONSTRAINT fk_job_sources_job_id_jobs")
                )
                connection.execute(
                    text(
                        "UPDATE job_sources SET job_id = gen_random_uuid() "
                        "WHERE id = (SELECT min(id::text)::uuid FROM job_sources)"
                    )
                )
                connection.execute(
                    text(
                        "ALTER TABLE job_sources ADD CONSTRAINT fk_job_sources_job_id_jobs "
                        "FOREIGN KEY (job_id) REFERENCES jobs (id) NOT VALID"
                    )
                )
        finally:
            engine.dispose()
        report = recovery.verify(target_url, recovery.manifest_path(dump))
        assert not report["ok"] and not report["matches_backup"]
        assert any("auth_sessions" in d for d in report["differences"])
        problems = "\n".join(report["problems"])
        assert "fk_job_sources_job_id_jobs" in problems
        assert "not validated" in problems and "orphan" in problems
        with session_factory(target_url) as factory, factory() as session:
            assert session.scalar(select(func.count()).select_from(AuthSession)) == 0
            assert session.scalar(select(func.count()).select_from(User)) == 1


def test_mismatched_client_version_is_refused_before_anything_runs(
    pg_session_factory: sessionmaker[Session], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A newer pg_dump writes settings an older server rejects mid-restore (seen in CI)."""
    source_url = pg_session_factory.kw["bind"].url.render_as_string(hide_password=False)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for tool in ("pg_dump", "pg_restore"):
        script = fake_bin / tool
        script.write_text(f'#!/bin/sh\necho "{tool} (PostgreSQL) 99.1"\n')
        script.chmod(0o755)
    monkeypatch.setenv("SCREED_PG_BIN_DIR", str(fake_bin))
    dump = tmp_path / "screed.dump"
    with pytest.raises(recovery.RecoveryError, match="version 99 but the server is version"):
        recovery.backup(source_url, dump)
    assert not dump.exists() and not recovery.manifest_path(dump).exists()
    with scratch_database("screed_restore") as target_url:
        dump.write_bytes(b"not a dump")
        with pytest.raises(recovery.RecoveryError, match="pg_restore is version 99"):
            recovery.restore(dump, target_url)
        assert recovery.fingerprint(target_url)["tables"] == {}

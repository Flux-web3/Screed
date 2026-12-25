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
from typing import Any

import pytest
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
from sqlalchemy.exc import IntegrityError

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
    "0017_application_stages",
    "0018_capture_and_activity",
    "0019_career_lifecycle",
    "0020_application_link_visits",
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


def test_application_stages_migrate_and_never_lose_a_users_history() -> None:
    """0017 accepts every older application as it is, enforces its own rules, and
    refuses to go back while it holds something 0016 has no place for."""
    app = (
        "INSERT INTO applications (user_id, job_id, company_name, job_title, applied_on, status, "
        "status_changed_at, created_at, updated_at, dedupe_key) VALUES ('00000000-0000-4000-8000-000000000004', "
        "'00000000-0000-4000-8000-000000000003', 'Probe Co', 'Engineer', {day}, '{status}', "
        "now(), now(), now(), 'probe co|engineer')"
    )
    with scratch_database("screed_stages") as url:
        alembic(url, "upgrade", "0016_remote_eligibility")
        seed_at(url, "0016_remote_eligibility")
        execute(url, app.format(day="'2026-01-05'", status="rejected"))
        alembic(url, "upgrade", "head")
        assert scalar(url, "SELECT status || applied_on FROM applications") == "rejected2026-01-05"
        # What the previous release writes is still valid, so it can keep running.
        execute(url, app.format(day="'2026-02-01'", status="applied"))
        for day, status in (("'2026-02-02'", "interview"), ("NULL", "preparing")):
            with pytest.raises(IntegrityError):  # a second open attempt at the same job
                execute(url, app.format(day=day, status=status))
        execute(url, "UPDATE applications SET archived_at = now() WHERE status = 'applied'")
        with pytest.raises(IntegrityError):  # sent, but no date
            execute(url, app.format(day="NULL", status="applied"))
        execute(url, app.format(day="NULL", status="preparing"))
        refused = alembic(url, "downgrade", "0016_remote_eligibility", check=False)
        assert refused.returncode != 0 and "cannot hold" in refused.stderr
        assert revision(url) == HEAD
        assert scalar(url, "SELECT count(*) FROM applications") == 3
        execute(url, "DELETE FROM applications WHERE archived_at IS NOT NULL OR applied_on IS NULL")
        alembic(url, "downgrade", "0016_remote_eligibility")
        assert scalar(url, "SELECT status || applied_on FROM applications") == "rejected2026-01-05"
        alembic(url, "upgrade", "head")


def test_contacts_move_and_activity_is_never_lost() -> None:
    """0018 gives an application's contact and recruiter their own rows, leaves the old
    columns for the release before it, and goes back only while nothing would be lost."""
    user, app = "'00000000-0000-4000-8000-000000000004'", "'00000000-0000-4000-8000-000000000005'"
    with scratch_database("screed_activity") as url:
        alembic(url, "upgrade", "0017_application_stages")
        seed_at(url, "0017_application_stages")
        execute(
            url,
            "INSERT INTO applications (id, user_id, company_name, job_title, applied_on, status, "
            "status_changed_at, created_at, updated_at, dedupe_key, contact_name, contact_email, "
            f"recruiter_name) VALUES ({app}, {user}, 'Probe Co', 'Engineer', '2026-01-05', "
            "'applied', now(), now(), now(), 'probe co|engineer', 'Grace (synthetic)', "
            "'grace@example.invalid', 'Alan (synthetic)')",
            "INSERT INTO application_events (application_id, user_id, kind, details, created_at) "
            f"VALUES ({app}, {user}, 'created', '{{}}', now())",
        )
        alembic(url, "upgrade", "head")
        moved = (
            "SELECT string_agg(role || ':' || name || ':' || coalesce(email, '-'), ' ' "
            "ORDER BY role) FROM application_contacts"
        )
        assert scalar(url, moved) == (
            "other:Grace (synthetic):grace@example.invalid recruiter:Alan (synthetic):-"
        )
        assert scalar(url, "SELECT contact_name FROM applications") == "Grace (synthetic)"
        # What the previous release writes is still accepted.
        log = (
            "INSERT INTO application_events (application_id, user_id, kind, details, created_at) "
            f"VALUES ({app}, {user}, '{{kind}}', '{{{{}}}}', now())"
        )
        execute(url, log.format(kind="archived"))
        with pytest.raises(IntegrityError):  # a correction names what it corrects
            execute(url, log.format(kind="correction"))
        # Moved rows alone do not stop a rollback; anything the user added since does.
        alembic(url, "downgrade", "0017_application_stages")
        assert scalar(url, "SELECT recruiter_name FROM applications") == "Alan (synthetic)"
        alembic(url, "upgrade", "head")
        draft = (
            "INSERT INTO captured_vacancies (user_id, method, responsibilities, requirements, "
            "preferred, skills, proposals, provenance, created_at, updated_at{column}) VALUES "
            f"({user}, 'text', '[]', '[]', '[]', '[]', '{{{{}}}}', '{{{{}}}}', now(), now(){{value}})"
        )
        kept = (
            (log.format(kind="call"), "DELETE FROM application_events WHERE kind = 'call'"),
            (
                "UPDATE applications SET deadline_on = '2027-01-01'",
                "UPDATE applications SET deadline_on = NULL",
            ),
            (
                "INSERT INTO application_contacts (application_id, user_id, role, name, "
                f"created_at, updated_at) VALUES ({app}, {user}, 'other', 'New', now(), now())",
                "DELETE FROM application_contacts WHERE name = 'New'",
            ),
            (
                draft.format(column=", application_id", value=f", {app}"),
                "DELETE FROM captured_vacancies",
            ),
        )
        for added, removed in kept:
            execute(url, added)
            refused = alembic(url, "downgrade", "0017_application_stages", check=False)
            assert refused.returncode != 0 and "cannot hold" in refused.stderr, added
            assert revision(url) == HEAD
            execute(url, removed)
        execute(url, draft.format(column="", value=""))  # an unconfirmed draft expires anyway
        alembic(url, "downgrade", "0017_application_stages")
        assert scalar(url, "SELECT count(*) FROM applications") == 1


def test_follow_up_interview_and_offer_details_are_never_lost() -> None:
    """0019 only adds. It goes back while nothing would be lost, and refuses otherwise."""
    user, app = "'00000000-0000-4000-8000-000000000004'", "'00000000-0000-4000-8000-000000000005'"
    before = "0018_capture_and_activity"
    with scratch_database("screed_lifecycle") as url:
        alembic(url, "upgrade", before)
        seed_at(url, before)
        meeting = "'00000000-0000-4000-8000-000000000006'"
        plan = "'00000000-0000-4000-8000-000000000007'"
        reminder = (
            "INSERT INTO application_reminders (application_id, user_id, interview_id, kind, "
            "remind_at, deliver_at, status, created_at, updated_at) VALUES "
            f"({app}, {user}, {{interview}}, '{{kind}}', now(), now(), 'pending', now(), now())"
        )
        execute(
            url,
            "INSERT INTO applications (id, user_id, company_name, job_title, applied_on, status, "
            f"status_changed_at, created_at, updated_at, dedupe_key) VALUES ({app}, {user}, "
            "'Probe Co', 'Engineer', '2026-01-05', 'interview', now(), now(), now(), 'probe|e')",
            "INSERT INTO application_interviews (id, application_id, user_id, scheduled_at, kind, "
            f"status, created_at, updated_at) VALUES ({meeting}, {app}, {user}, now(), 'video', "
            "'scheduled', now(), now())",
            reminder.format(interview=meeting, kind="interview"),
            "INSERT INTO prep_plans (id, user_id, application_id, title, job_title, requirements, "
            f"profile_version, status, created_at, updated_at) VALUES ({plan}, {user}, {app}, "
            "'Plan', 'Engineer', '{}', 1, 'active', now(), now())",
            f"INSERT INTO prep_tasks (plan_id, user_id, position, label, source, created_at, "
            f"updated_at) VALUES ({plan}, {user}, 1, 'Read', 'user', now(), now())",
        )
        alembic(url, "upgrade", "head")
        assert scalar(url, "SELECT priority FROM prep_tasks") == "normal"
        assert scalar(url, "SELECT no_follow_up IS NULL FROM applications") is True
        # What the previous release writes is still accepted.
        execute(url, reminder.format(interview="NULL", kind="follow_up"))
        with pytest.raises(IntegrityError):  # one preparation reminder waits per interview
            for _ in range(2):
                execute(url, reminder.format(interview=meeting, kind="preparation"))
        with pytest.raises(IntegrityError):  # and it always names the interview
            execute(url, reminder.format(interview="NULL", kind="preparation"))
        note = (
            "INSERT INTO prep_notes (plan_id, user_id, kind, text, source, source_name, found_on, "
            f"evidence, created_at, updated_at) VALUES ({plan}, {user}, 'research', 'Fact', "
            "'user', {name}, '2026-01-06', '[]', now(), now())"
        )
        with pytest.raises(IntegrityError):  # research without a source
            execute(url, note.format(name="NULL"))
        kept = (
            (
                "UPDATE applications SET employer_reply_by = '2026-02-01'",
                "UPDATE applications SET employer_reply_by = NULL",
            ),
            (
                "UPDATE application_interviews SET round = 2",
                "UPDATE application_interviews SET round = NULL",
            ),
            (
                "INSERT INTO application_offers (application_id, user_id, status, created_at, "
                f"updated_at) VALUES ({app}, {user}, 'open', now(), now())",
                "DELETE FROM application_offers",
            ),
            (note.format(name="'Their site'"), "DELETE FROM prep_notes"),
            (
                "INSERT INTO application_events (application_id, user_id, kind, details, "
                f"created_at) VALUES ({app}, {user}, 'follow_up_dismissed', '{{}}', now())",
                "DELETE FROM application_events",
            ),
        )
        for added, removed in kept:
            execute(url, added)
            refused = alembic(url, "downgrade", before, check=False)
            assert refused.returncode != 0 and "cannot hold" in refused.stderr, added
            assert revision(url) == HEAD
            execute(url, removed)
        # Reminders SCREED made itself do not stop it; the older kinds stay.
        alembic(url, "downgrade", before)
        kinds = "SELECT string_agg(kind, ' ' ORDER BY kind) FROM application_reminders"
        assert scalar(url, kinds) == "follow_up interview"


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
        assert len(json.loads(ran.stdout)["ran"]) == 10  # includes approved-but-off Jobicy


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

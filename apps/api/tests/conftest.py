"""Shared fixtures.

PostgreSQL integration tests use ``DATABASE_URL`` (CI provides a disposable
PostgreSQL 16 service). They migrate the database to head via Alembic and
truncate catalogue and account tables between tests. When no PostgreSQL URL is configured
they are skipped locally — unless ``SCREED_REQUIRE_POSTGRES_TESTS=1`` (set in
CI), in which case a missing database is a test failure, not a skip.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from screed_api.db.session import build_engine, normalize_postgres_url
from screed_api.ingestion import approvals
from screed_api.observability import response_stats

API_ROOT = Path(__file__).resolve().parents[1]
#: What the code really approves; ``test_source_approvals_postgres.py`` pins it.
SHIPPED_APPROVALS = approvals.APPROVED_SOURCES
SHIPPED_OPEN_PERMISSIONS = dict(approvals.OPEN_PERMISSIONS)
SHIPPED_OWNER_BOARDS = dict(approvals.OWNER_BOARDS)


@pytest.fixture(autouse=True)
def no_source_approvals(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests start with no approved live source, so the authorization-gate tests
    do not depend on which sources the owner has approved."""
    monkeypatch.setattr(approvals, "APPROVED_SOURCES", frozenset())
    for key in SHIPPED_OPEN_PERMISSIONS:
        monkeypatch.delitem(approvals.OPEN_PERMISSIONS, key)
    for family in SHIPPED_OWNER_BOARDS:
        monkeypatch.delitem(approvals.OWNER_BOARDS, family)


@pytest.fixture(autouse=True)
def logging_as_it_was() -> Iterator[None]:
    """The command line sets up logging for the whole process, on the error stream of
    that moment. Under pytest that stream is closed after the test, so put back the
    handler that was there; the ones pytest adds are a different class."""
    root = logging.getLogger()
    before = [h for h in root.handlers if type(h) is logging.StreamHandler]
    level = root.level
    yield
    root.handlers[:] = [h for h in root.handlers if type(h) is not logging.StreamHandler] + before
    root.setLevel(level)


CATALOGUE_TABLES = (
    "application_documents",
    "document_versions",
    "career_documents",
    "document_events",
    "practice_responses",
    "practice_sessions",
    "prep_questions",
    "star_answers",
    "prep_tasks",
    "prep_plans",
    "prep_events",
    "resume_extractions",
    "candidate_skills",
    "profile_experiences",
    "profile_education",
    "profile_certifications",
    "profile_projects",
    "profile_languages",
    "profile_change_events",
    "application_reminders",
    "application_contacts",
    "application_offers",
    "application_interviews",
    "application_events",
    "applications",
    "resume_documents",
    # Notifications (Batch 4) and personal data (Batch 3) first: saved_jobs
    # references jobs with RESTRICT.
    "notification_transitions",
    "notifications",
    "notification_channels",
    "telegram_link_challenges",
    "user_notification_settings",
    "telegram_updates",
    "job_matches",
    "saved_jobs",
    "hidden_jobs",
    "viewed_jobs",
    "not_interested_jobs",
    "job_recruitment_evidence",
    "removed_listings",
    "match_visits",
    "apply_clicks",
    "support_contacts",
    "user_roles",
    "preference_profiles",
    "user_profiles",
    "security_audit_events",
    "auth_tokens",
    "auth_sessions",
    "user_credentials",
    "user_identities",
    "users",
    "source_run_rejections",
    "job_sources",
    "jobs",
    "companies",
    "source_runs",
    "sources",
    "task_runs",
    "scheduled_tasks",
    "worker_heartbeats",
    "rate_limit_counters",
)


def _postgres_url() -> str | None:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        return None
    normalized = normalize_postgres_url(url)
    if make_url(normalized).get_backend_name() != "postgresql":
        return None
    return normalized


@pytest.fixture(scope="session")
def pg_engine() -> Iterator[Engine]:
    url = _postgres_url()
    if url is None:
        message = "PostgreSQL integration tests need DATABASE_URL pointing at PostgreSQL"
        if os.environ.get("SCREED_REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail(message)
        pytest.skip(message)

    from alembic import command
    from alembic.config import Config

    config = Config(str(API_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(API_ROOT / "migrations"))
    command.upgrade(config, "head")

    engine = build_engine(url, pool_size=2, max_overflow=0)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def pg_session_factory(pg_engine: Engine) -> Iterator[sessionmaker[Session]]:
    with pg_engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {', '.join(CATALOGUE_TABLES)} CASCADE"))
    yield sessionmaker(bind=pg_engine, autoflush=False, expire_on_commit=False)


@pytest.fixture(autouse=True)
def _isolated_response_stats() -> Iterator[None]:
    """The API's 5xx counter is process-wide (Batch 10). Start each test from
    zero so one test's server errors never change another's health status."""
    response_stats.reset()
    yield
    response_stats.reset()

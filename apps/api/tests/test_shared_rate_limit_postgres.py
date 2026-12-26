"""Batch 7 PostgreSQL tests: shared rate limiting across instances, expiry and
clean-up, honest email capability, readiness and operational health."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text, update
from sqlalchemy.orm import Session, sessionmaker
from test_search_api_postgres import ADMIN_TOKEN, ingest
from test_start_interval_postgres import SHIPPED_APPROVALS

from screed_api.auth.mailer import MemoryMailer
from screed_api.catalogue import capacity
from screed_api.config import Settings
from screed_api.ingestion import approvals
from screed_api.main import create_app
from screed_api.models import Job, RateLimitCounter, Source, WorkerHeartbeat
from screed_api.ratelimit import PostgresRateLimiter, prune_rate_limits

pytestmark = pytest.mark.postgres

T0 = datetime(2026, 12, 19, 12, 0, 5, tzinfo=UTC)
SECRET = b"test-rate-limit-secret-0123456789abcdef"
HEADERS = {"Authorization": f"Bearer {ADMIN_TOKEN}"}


class Clock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def __call__(self) -> datetime:
        return self.value


def limiter(factory: sessionmaker[Session], clock: Clock) -> PostgresRateLimiter:
    return PostgresRateLimiter(lambda: factory, SECRET, now=clock)


def instance(factory: sessionmaker[Session], clock: Clock, **overrides: Any) -> TestClient:
    values: dict[str, Any] = {
        "environment": "test",
        "api_rate_limit_per_minute": 0,
        "auth_rate_limit_per_minute": 0,
        "admin_api_token": ADMIN_TOKEN,
        "rate_limit_hash_secret": SECRET.decode(),
    }
    values.update(overrides)
    app = create_app(Settings(_env_file=None, **values))
    app.state.session_factory = factory
    app.state.clock = clock
    return TestClient(app)


def rows(factory: sessionmaker[Session]) -> list[RateLimitCounter]:
    with factory() as session:
        return list(session.scalars(select(RateLimitCounter)))


# --- the limiter --------------------------------------------------------------------------------


def test_concurrent_requests_never_exceed_the_limit(pg_session_factory) -> None:
    shared = limiter(pg_session_factory, Clock(T0))
    results: list[float] = []
    lock = threading.Lock()
    barrier = threading.Barrier(24)

    def attempt() -> None:
        barrier.wait()
        wait = shared.hit("auth", "203.0.113.7", 10, 60)
        with lock:
            results.append(wait)

    threads = [threading.Thread(target=attempt) for _ in range(24)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sum(1 for wait in results if wait == 0) == 10
    assert all(wait >= 1 for wait in results if wait > 0)
    [row] = rows(pg_session_factory)
    assert row.current_count == 24  # denied requests are counted too


def test_window_slides_and_expires(pg_session_factory) -> None:
    clock = Clock(T0)
    shared = limiter(pg_session_factory, clock)
    assert [shared.hit("auth", "c", 3, 60) for _ in range(3)] == [0, 0, 0]
    assert shared.hit("auth", "c", 3, 60) > 0
    clock.value = T0 + timedelta(seconds=60)  # next window: 4 of the last minute still weigh
    assert shared.hit("auth", "c", 3, 60) > 0
    clock.value = T0 + timedelta(seconds=180)  # two windows later: nothing carried over
    assert shared.hit("auth", "c", 3, 60) == 0
    assert shared.hit("auth", "other-client", 3, 60) == 0  # clients are independent
    assert shared.hit("telegram_login", "c", 3, 60) == 0  # scopes are independent


def test_counters_store_no_raw_identifiers(pg_session_factory) -> None:
    limiter(pg_session_factory, Clock(T0)).hit("auth", "198.51.100.23", 5, 60)
    with pg_session_factory() as session:
        dump = " ".join(
            str(value) for value in session.execute(text("SELECT * FROM rate_limit_counters")).one()
        )
    assert "198.51.100.23" not in dump
    assert len(rows(pg_session_factory)[0].key_hash) == 64


def test_expired_counters_are_pruned_safely(pg_session_factory) -> None:
    clock = Clock(T0)
    shared = limiter(pg_session_factory, clock)
    shared.hit("auth", "old", 5, 60)
    clock.value = T0 + timedelta(minutes=10)
    shared.hit("auth", "fresh", 5, 60)
    with pg_session_factory() as session, session.begin():
        assert prune_rate_limits(session, now=clock.value, batch=1) == 1
    assert [row.current_count for row in rows(pg_session_factory)] == [1]
    # Pruning a live counter is impossible; pruning everything only resets limits.
    with pg_session_factory() as session, session.begin():
        assert prune_rate_limits(session, now=clock.value) == 0


def test_database_outage_fails_open_with_a_warning(caplog) -> None:
    caplog.set_level(logging.WARNING)
    engine = create_engine(
        "postgresql+psycopg://x:y@127.0.0.1:9/none", connect_args={"connect_timeout": 2}
    )
    broken = PostgresRateLimiter(lambda: sessionmaker(engine), SECRET, now=Clock(T0))
    assert broken.hit("auth", "c", 1, 60) == 0
    assert any("rate limiter unavailable" in r.getMessage() for r in caplog.records)


# --- across API instances -----------------------------------------------------------------------


def test_auth_limit_is_shared_by_every_api_instance(pg_session_factory) -> None:
    clock = Clock(T0)
    first = instance(pg_session_factory, clock, auth_rate_limit_per_minute=3)
    second = instance(pg_session_factory, clock, auth_rate_limit_per_minute=3)
    body = {"email": "nobody@example.com", "password": "whatever password"}
    codes = [
        (first if i % 2 == 0 else second).post("/v1/auth/login", json=body).status_code
        for i in range(5)
    ]
    assert codes == [401, 401, 401, 429, 429]
    clock.value = T0 + timedelta(minutes=3)
    assert first.post("/v1/auth/login", json=body).status_code == 401


def test_visitors_relayed_by_the_web_server_get_their_own_auth_budget(
    pg_session_factory,
) -> None:
    """Every request arrives from the web server's address (as through a public
    API URL); the authenticated relay header keeps visitors apart, and a forged
    relay header without the secret cannot."""
    clock = Clock(T0)
    relay = "relay-secret-for-tests-only-0123456789"
    client = instance(
        pg_session_factory,
        clock,
        auth_rate_limit_per_minute=2,
        api_trust_proxy_headers=True,
        api_client_ip_relay_secret=relay,
    )
    body = {"email": "nobody@example.com", "password": "whatever password"}

    def login(visitor: str, secret: str) -> int:
        headers = {
            "X-Forwarded-For": "10.9.9.9",  # the web server, as seen by the edge proxy
            "X-Screed-Client-IP": visitor,
            "X-Screed-Relay-Secret": secret,
        }
        return client.post("/v1/auth/login", json=body, headers=headers).status_code

    assert [login("198.51.100.1", relay) for _ in range(3)] == [401, 401, 429]
    assert login("198.51.100.2", relay) == 401  # a different visitor is unaffected
    # A forged claim falls back to the proxy address, whose budget is separate
    # from the visitors' and is used up after two attempts as well.
    assert [login(f"203.0.113.{n}", "forged") for n in range(3)] == [401, 401, 429]


def test_public_api_limit_is_shared(pg_session_factory) -> None:
    clock = Clock(T0)
    apps = [instance(pg_session_factory, clock, api_rate_limit_per_minute=4) for _ in range(2)]
    codes = [apps[i % 2].get("/v1/jobs").status_code for i in range(6)]
    assert codes[:4] == [200] * 4 and codes[4:] == [429, 429]
    limited = apps[0].get("/v1/jobs")
    assert int(limited.headers["retry-after"]) >= 1
    assert apps[0].get("/health/live").status_code == 200  # health is never limited


def test_password_reset_is_limited_per_address_across_client_ips(pg_session_factory) -> None:
    clock = Clock(T0)
    client = instance(pg_session_factory, clock, api_trust_proxy_headers=True)
    codes = [
        client.post(
            "/v1/auth/password-reset/request",
            json={"email": "Target@Example.com"},
            headers={"X-Forwarded-For": f"203.0.113.{i}"},
        ).status_code
        for i in range(7)
    ]
    assert codes == [202] * 5 + [429, 429]
    other = client.post("/v1/auth/password-reset/request", json={"email": "other@example.com"})
    assert other.status_code == 202


def test_telegram_sign_in_has_an_hourly_budget(pg_session_factory) -> None:
    client = instance(pg_session_factory, Clock(T0), telegram_rate_limit_per_hour=2)
    codes = [
        client.post("/v1/auth/telegram/miniapp", json={"init_data": "x"}).status_code
        for _ in range(3)
    ]
    assert codes[-1] == 429 and 429 not in codes[:2]


# --- email capability is never overstated -------------------------------------------------------


def test_reset_and_register_report_unavailable_email(pg_session_factory) -> None:
    client = instance(pg_session_factory, Clock(T0))
    reset = client.post("/v1/auth/password-reset/request", json={"email": "ada@example.com"})
    assert reset.json()["email_delivery"] == "unavailable"
    assert "not available" in reset.json()["message"] and "has been sent" not in reset.text
    register = client.post(
        "/v1/auth/register", json={"email": "ada@example.com", "password": "correct horse battery"}
    )
    assert register.status_code == 202 and register.json()["email_delivery"] == "unavailable"
    assert "check your inbox" not in register.text

    configured = instance(pg_session_factory, Clock(T0))
    configured.app.state.mailer = MemoryMailer()
    reset = configured.post("/v1/auth/password-reset/request", json={"email": "ada@example.com"})
    assert reset.json()["email_delivery"] == "development"
    assert [m.kind for m in configured.app.state.mailer.messages] == ["password_reset"]
    assert (
        configured.app.state.mailer.messages[0]
        .data["url"]
        .startswith("http://localhost:3000/auth/reset-password?token=")
    )


# --- readiness and operational health ----------------------------------------------------------


def test_readiness_checks_database_and_migration_head(pg_session_factory) -> None:
    client = instance(pg_session_factory, Clock(T0))
    ready = client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["checks"] == {"database": "ok", "migrations": "ok", "configuration": "ok"}
    with pg_session_factory() as session, session.begin():
        head = session.scalar(text("SELECT version_num FROM alembic_version"))
        session.execute(text("UPDATE alembic_version SET version_num = '0007_source_kill_switch'"))
    try:
        pending = client.get("/health/ready")
        assert pending.status_code == 503 and pending.json()["checks"]["migrations"] == "pending"
    finally:
        with pg_session_factory() as session, session.begin():
            session.execute(text("UPDATE alembic_version SET version_num = :v"), {"v": head})


def test_admin_health_reports_worker_and_delivery_state(pg_session_factory, monkeypatch) -> None:
    monkeypatch.setattr(approvals, "APPROVED_SOURCES", SHIPPED_APPROVALS)
    # The size counts every database of the server; test_release_postgres.py tests that.
    monkeypatch.setattr(capacity, "database_bytes", lambda session: 50 * capacity.MIB)
    clock = Clock(T0)
    client = instance(pg_session_factory, clock)
    assert client.get("/v1/admin/health").status_code == 401
    report = client.get("/v1/admin/health", headers=HEADERS).json()
    assert report["status"] == "failing" and "worker_not_running" in report["reasons"]
    assert report["email_delivery"] == "unavailable"
    assert report["database"] == {
        "database": "ok",
        "migrations": "ok",
        "current_revision": "0016h_not_interested_jobs",
        "expected_revision": "0016h_not_interested_jobs",
    }
    with pg_session_factory() as session, session.begin():
        session.add(WorkerHeartbeat(worker_id="w-1", started_at=T0, last_seen_at=T0))
    report = client.get("/v1/admin/health", headers=HEADERS).json()
    assert (report["status"], report["reasons"]) == ("degraded", ["no_live_source"])
    with pg_session_factory() as session, session.begin():
        session.add(
            Source(
                source_key="jobicy",
                display_name="Jobicy",
                base_url="https://jobicy.example",
                source_kind="live",
                authorization_status="approved",
                is_enabled=True,
                last_success_at=T0,
            )
        )
    report = client.get("/v1/admin/health", headers=HEADERS).json()
    assert report["status"] == "ok" and report["reasons"] == []
    assert report["worker"]["last_seen_seconds_ago"] == 0
    clock.value = T0 + timedelta(minutes=11)
    assert "worker_not_running" in client.get("/v1/admin/health", headers=HEADERS).json()["reasons"]


def test_admin_sources_count_possibly_stale_jobs(pg_session_factory) -> None:
    """Regression (Batch 6 counted a non-existent 'stale' status)."""
    ingest(pg_session_factory, "fixture_board_a")
    with pg_session_factory() as session, session.begin():
        first = session.scalar(select(Job.id).order_by(Job.id).limit(1))
        session.execute(update(Job).where(Job.id == first).values(status="possibly_stale"))
    client = instance(pg_session_factory, Clock(T0))
    rows_by_key = {
        r["source_key"]: r for r in client.get("/v1/admin/sources", headers=HEADERS).json()
    }
    assert rows_by_key["fixture_board_a"]["listings"]["stale_jobs"] == 1
    with pg_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Job)) > 1

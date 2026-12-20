"""G-6: pooled connections recover after the server drops them (as when Neon
suspends a compute or PgBouncer restarts). Simulated locally with
pg_terminate_backend; real Neon suspension is verified only on Neon."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from screed_api.db.session import build_engine

pytestmark = pytest.mark.postgres


def test_runtime_engine_options(pg_engine) -> None:
    engine = build_engine(pg_engine.url.render_as_string(hide_password=False))
    try:
        assert engine.pool._pre_ping is True
        assert engine.pool._recycle == 300
        assert engine.pool.size() == 2
    finally:
        engine.dispose()


def test_a_dropped_pooled_connection_is_replaced_transparently(pg_engine) -> None:
    engine = build_engine(pg_engine.url.render_as_string(hide_password=False))
    try:
        with engine.connect() as conn:
            pid = conn.scalar(text("SELECT pg_backend_pid()"))
        # The connection is back in the pool; the server now drops it.
        with pg_engine.connect() as admin:
            assert admin.scalar(text("SELECT pg_terminate_backend(:pid)"), {"pid": pid})
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT 1")) == 1
            assert conn.scalar(text("SELECT pg_backend_pid()")) != pid
    finally:
        engine.dispose()


def test_statement_timeout_is_enforced(pg_engine) -> None:
    engine = build_engine(pg_engine.url.render_as_string(hide_password=False))
    try:
        with engine.connect() as conn:
            conn.execute(text("SET statement_timeout = 100"))
            with pytest.raises(Exception, match="statement timeout|canceling statement"):
                conn.execute(text("SELECT pg_sleep(2)"))
    finally:
        engine.dispose()

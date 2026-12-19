"""Disposable PostgreSQL databases and real subprocess helpers (Batch 8 tests)."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from screed_api.db.session import normalize_postgres_url

API_ROOT = Path(__file__).resolve().parents[1]


def base_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url or make_url(normalize_postgres_url(url)).get_backend_name() != "postgresql":
        message = "recovery tests need DATABASE_URL pointing at PostgreSQL"
        if os.environ.get("SCREED_REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail(message)
        pytest.skip(message)
    return normalize_postgres_url(url)


def url_for(database: str) -> str:
    return make_url(base_url()).set(database=database).render_as_string(hide_password=False)


@contextmanager
def scratch_database(prefix: str = "screed_scratch") -> Iterator[str]:
    """Create an empty database and drop it afterwards (needs CREATEDB)."""
    name = f"{prefix}_{uuid.uuid4().hex[:10]}"
    admin = create_engine(url_for("postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{name}"'))
        yield url_for(name)
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@contextmanager
def session_factory(url: str) -> Iterator[sessionmaker[Session]]:
    engine = create_engine(url)
    try:
        yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    finally:
        engine.dispose()


def child_env(url: str, **extra: str) -> dict[str, str]:
    env = {**os.environ, "DATABASE_URL": url, "DATABASE_DIRECT_URL": url, **extra}
    env.pop("SCREED_REQUIRE_POSTGRES_TESTS", None)
    return env


def alembic(url: str, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Run the real Alembic CLI against ``url`` in a child process."""
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=API_ROOT,
        env=child_env(url),
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    if check and result.returncode != 0:
        raise AssertionError(f"alembic {' '.join(args)} failed:\n{result.stderr[-2000:]}")
    return result


def popen_alembic(url: str, *args: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-m", "alembic", *args],
        cwd=API_ROOT,
        env=child_env(url),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def revision(url: str) -> str | None:
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            if not connection.execute(
                text("SELECT to_regclass('alembic_version') IS NOT NULL")
            ).scalar():
                return None
            return connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
    finally:
        engine.dispose()

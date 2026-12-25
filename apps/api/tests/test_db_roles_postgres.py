"""G-4: the runtime role can run the application but cannot change the schema."""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import sessionmaker

from screed_api.config import Settings
from screed_api.db.roles import grant_statements, main
from screed_api.db.session import build_engine
from screed_api.main import create_app

pytestmark = pytest.mark.postgres

#: Roles belong to the whole server, so another run on it must not use the same one.
APP_ROLE = f"screed_app_g4_{os.getpid()}"
PASSWORD = "correct horse battery staple"


@pytest.fixture()
def app_engine(pg_engine, pg_session_factory):
    with pg_engine.begin() as conn:
        owner = conn.scalar(text("SELECT current_user"))
        if conn.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": APP_ROLE}):
            conn.execute(text(f"DROP OWNED BY {APP_ROLE}"))
        else:
            conn.execute(text(f"CREATE ROLE {APP_ROLE} LOGIN PASSWORD 'g4-test-only'"))
        for statement in grant_statements(APP_ROLE, owner):
            conn.execute(text(statement))
    url = make_url(str(pg_engine.url.render_as_string(hide_password=False))).set(
        username=APP_ROLE, password="g4-test-only"
    )
    engine = build_engine(url.render_as_string(hide_password=False), pool_size=1, max_overflow=0)
    try:
        yield engine, owner
    finally:
        engine.dispose()
        with pg_engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS g4_future_table"))
            conn.execute(text(f"DROP OWNED BY {APP_ROLE}"))
            conn.execute(text(f"DROP ROLE {APP_ROLE}"))


def test_runtime_role_runs_the_account_flow(app_engine) -> None:
    engine, _ = app_engine
    settings = Settings(
        _env_file=None,
        environment="test",
        api_rate_limit_per_minute=5,
        auth_rate_limit_per_minute=5,
        auth_register_limit_per_hour=5,
        rate_limit_hash_secret="g4-rate-limit-secret-0123456789abcdef",
    )
    app = create_app(settings)
    app.state.session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    client = TestClient(app)
    body = {"email": "ada@example.com", "password": PASSWORD}
    assert client.post("/v1/auth/register", json=body).status_code == 202
    login = client.post("/v1/auth/login", json=body)
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.get("/v1/me", headers=headers).status_code == 200
    assert client.post("/v1/auth/logout", headers=headers).status_code in (200, 204)


@pytest.mark.parametrize(
    "ddl",
    [
        "CREATE TABLE g4_intruder (id int)",
        "ALTER TABLE users ADD COLUMN g4 int",
        "DROP TABLE rate_limit_counters",
        "TRUNCATE users",
        "CREATE INDEX g4_idx ON users (id)",
    ],
)
def test_runtime_role_cannot_change_the_schema(app_engine, ddl: str) -> None:
    engine, _ = app_engine
    with (
        engine.connect() as conn,
        pytest.raises(ProgrammingError, match="permission denied|must be owner"),
    ):
        conn.execute(text(ddl))


def test_tables_from_future_migrations_are_granted(app_engine, pg_engine) -> None:
    engine, _ = app_engine
    with pg_engine.begin() as conn:
        conn.execute(text("CREATE TABLE g4_future_table (id bigserial PRIMARY KEY, v text)"))
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO g4_future_table (v) VALUES ('x')"))
        assert conn.scalar(text("SELECT count(*) FROM g4_future_table")) == 1


def test_cli_prints_a_transaction_and_rejects_bad_names(capsys) -> None:
    assert main(["grants"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("BEGIN;") and out.rstrip().endswith("COMMIT;")
    assert '"screed_app"' in out and "PASSWORD" not in out.upper()
    assert main(["grants", "--app-role", 'x"; DROP TABLE users; --']) == 2

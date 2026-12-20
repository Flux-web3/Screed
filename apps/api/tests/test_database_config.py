import pytest

from screed_api.config import Settings
from screed_api.db.session import build_engine, normalize_postgres_url


@pytest.mark.parametrize(
    ("incoming", "expected"),
    [
        (
            "postgres://user:secret@example.neon.tech/db?sslmode=require",
            "postgresql+psycopg://user:secret@example.neon.tech/db?sslmode=require",
        ),
        (
            "postgresql://user:secret@example.neon.tech/db?sslmode=require",
            "postgresql+psycopg://user:secret@example.neon.tech/db?sslmode=require",
        ),
        (
            "postgresql+psycopg://user:secret@example.neon.tech/db?sslmode=require",
            "postgresql+psycopg://user:secret@example.neon.tech/db?sslmode=require",
        ),
    ],
)
def test_normalize_postgres_url(incoming: str, expected: str) -> None:
    assert normalize_postgres_url(incoming) == expected


def test_database_urls_are_not_required_to_construct_settings() -> None:
    settings = Settings(_env_file=None, database_url=None, database_direct_url=None)

    with pytest.raises(RuntimeError, match="DATABASE_URL is not configured"):
        _ = settings.runtime_database_url


def test_migration_url_prefers_direct_url() -> None:
    settings = Settings(
        _env_file=None,
        database_url="postgresql://runtime:secret@pooler.example/db",
        database_direct_url="postgresql://migration:secret@direct.example/db",
    )

    assert "migration:secret@direct.example" in settings.migration_database_url


def test_engine_build_does_not_connect_immediately() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    try:
        assert "size: 0" in engine.pool.status()
    finally:
        engine.dispose()

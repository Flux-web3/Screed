"""Alembic environment using DATABASE_DIRECT_URL when configured."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool, text

from screed_api import models  # noqa: F401 — register model metadata
from screed_api.config import get_settings
from screed_api.db.base import Base
from screed_api.db.search import include_object
from screed_api.db.session import normalize_postgres_url

config = context.config
if config.config_file_name is not None:
    # Keep loggers created before migrations run (in-process upgrades, tests).
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata

#: Batch 8: serialises concurrent ``alembic upgrade``/``downgrade`` runs (two
#: deploys, or a deploy racing an operator). The lock is transaction-scoped, so
#: it is released on commit, on rollback, and when a killed process's
#: connection closes; a second run waits, then sees the new version and does
#: nothing. Arbitrary constant: "SCREED" in ASCII hex.
MIGRATION_LOCK_KEY = 0x534352454544


def get_migration_url() -> str:
    """Use Neon direct connection for DDL; fall back for local development."""
    return normalize_postgres_url(get_settings().migration_database_url)


def run_migrations_offline() -> None:
    url = get_migration_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section) or {}
    section["sqlalchemy.url"] = get_migration_url()
    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args={"prepare_threshold": None},
    )
    try:
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                compare_server_default=True,
                include_object=include_object,
            )
            with context.begin_transaction():
                # A restored database is read-only by default until it has been
                # reconciled (docs/RECOVERY.md); migrating it is part of that.
                connection.execute(text("SET TRANSACTION READ WRITE"))
                connection.execute(
                    text("SELECT pg_advisory_xact_lock(:key)"), {"key": MIGRATION_LOCK_KEY}
                )
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

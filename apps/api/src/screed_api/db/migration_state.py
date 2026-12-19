"""Compare a database's Alembic revision with the code's migration head.

Shared by ``/health/ready`` and the worker's startup check (Batch 8).

States:
* ``ok``: the database is at the head this code ships.
* ``pending``: the database is at an older, known revision, so migrations
  have not been applied. Code must not run against it.
* ``ahead``: the revision is unknown to this code, normally because a newer
  release migrated the database and this release was rolled back. Migrations
  are additive (docs/DATABASE.md), so this release can still run.
* ``not_migrated``: there is no ``alembic_version`` row or table.
* ``unknown``: the code's own head could not be read.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

#: Source checkout (editable install, tests) first, then the working directory:
#: a non-editable install (``pip install .`` on Render) puts this module in
#: site-packages, while the service still starts from ``apps/api``.
CANDIDATE_DIRS = (
    Path(__file__).resolve().parents[3] / "migrations",
    Path.cwd() / "migrations",
)


def migrations_dir() -> Path | None:
    for candidate in CANDIDATE_DIRS:
        if (candidate / "env.py").is_file() and (candidate / "versions").is_dir():
            return candidate
    return None


@lru_cache(maxsize=1)
def _script():  # noqa: ANN202
    from alembic.script import ScriptDirectory

    directory = migrations_dir()
    if directory is None:
        raise FileNotFoundError("migrations directory not found")
    return ScriptDirectory(str(directory))


def expected_migration_head() -> str | None:
    """The newest Alembic revision shipped with this code (None if unknown)."""
    try:
        return _script().get_current_head()
    except Exception:  # noqa: BLE001 - reported as "unknown"
        return None


def migration_state(current: str | None, expected: str | None) -> str:
    if expected is None:
        return "unknown"
    if current is None:
        return "not_migrated"
    if current == expected:
        return "ok"
    known = {revision.revision for revision in _script().walk_revisions()}
    return "pending" if current in known else "ahead"


def current_revision(session: Session) -> str | None:
    """The database's revision, or None when it has never been migrated."""
    exists = session.execute(text("SELECT to_regclass('alembic_version') IS NOT NULL")).scalar()
    if not exists:
        return None
    return session.execute(text("SELECT version_num FROM alembic_version")).scalar()


def database_migration_state(session: Session) -> tuple[str, str | None, str | None]:
    """(state, current revision, expected head)."""
    current = current_revision(session)
    expected = expected_migration_head()
    return migration_state(current, expected), current, expected

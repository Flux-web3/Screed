"""CI data-preservation probe for migration 0008 (synthetic rows only).

Usage, between Alembic steps against a disposable database:

    alembic downgrade 0007_source_kill_switch
    python scripts/migration_probe_0008.py seed
    alembic upgrade head
    python scripts/migration_probe_0008.py check
    alembic downgrade 0007_source_kill_switch
    python scripts/migration_probe_0008.py after_downgrade

0008 only adds ``rate_limit_counters``; existing data must be untouched, the
new table must enforce its constraints, and a downgrade must drop only it.
"""

from __future__ import annotations

import os
import sys

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from screed_api.db.session import normalize_postgres_url

KEY = "migration_probe_0008"


def _source(connection):  # noqa: ANN001, ANN202
    return connection.execute(
        text("SELECT display_name, is_enabled FROM sources WHERE source_key = :k"), {"k": KEY}
    ).one()


def main(step: str) -> None:
    engine = create_engine(normalize_postgres_url(os.environ["DATABASE_URL"]))
    if step == "seed":
        assert "rate_limit_counters" not in inspect(engine).get_table_names()
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO sources (source_key, display_name, is_enabled, source_kind, "
                    "authorization_status) VALUES (:k, 'Migration probe', false, 'live', "
                    "'pending_review')"
                ),
                {"k": KEY},
            )
        return
    if step == "check":
        with engine.begin() as connection:
            assert tuple(_source(connection)) == ("Migration probe", False)
            connection.execute(
                text(
                    "INSERT INTO rate_limit_counters (key_hash, scope, period_seconds, "
                    "window_start, current_count, previous_count, expires_at) VALUES "
                    "(repeat('a', 64), 'probe', 60, now(), 1, 0, now() + interval '2 minutes')"
                )
            )
        for bad in ("current_count = -1", "period_seconds = 0"):
            try:
                with engine.begin() as connection:
                    connection.execute(text(f"UPDATE rate_limit_counters SET {bad}"))
            except IntegrityError:
                pass
            else:
                raise AssertionError(f"rate_limit_counters accepted {bad}")
        return
    if step == "after_downgrade":
        assert "rate_limit_counters" not in inspect(engine).get_table_names()
        with engine.begin() as connection:
            assert tuple(_source(connection)) == ("Migration probe", False)
            connection.execute(text("DELETE FROM sources WHERE source_key = :k"), {"k": KEY})
        return
    raise SystemExit(f"unknown step {step!r}")


if __name__ == "__main__":
    main(sys.argv[1])

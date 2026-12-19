"""CI data-preservation probe for migration 0004 (synthetic rows only).

Usage, between Alembic steps against a disposable database:

    alembic upgrade 0003_intelligence_search_worker
    python scripts/migration_probe_0004.py seed
    alembic upgrade head
    python scripts/migration_probe_0004.py check
    alembic downgrade 0003_intelligence_search_worker
    python scripts/migration_probe_0004.py after_downgrade
"""

from __future__ import annotations

import os
import sys

from sqlalchemy import create_engine, text

from screed_api.db.session import normalize_postgres_url

PROBE_URL = "https://probe.example/migration-0004"


def main(step: str) -> None:
    engine = create_engine(normalize_postgres_url(os.environ["DATABASE_URL"]))
    with engine.begin() as connection:
        if step == "seed":
            connection.execute(
                text(
                    "INSERT INTO jobs (title, canonical_url, status, is_synthetic, updated_at) "
                    "VALUES ('Migration probe (synthetic)', :url, 'open', true, "
                    "'2026-01-02T03:04:05Z')"
                ),
                {"url": PROBE_URL},
            )
        elif step == "check":
            row = connection.execute(
                text(
                    "SELECT id, updated_at, content_changed_at FROM jobs WHERE canonical_url = :url"
                ),
                {"url": PROBE_URL},
            ).one()
            assert row.content_changed_at == row.updated_at, "content_changed_at not backfilled"
            user_id = connection.execute(
                text("INSERT INTO users (status) VALUES ('active') RETURNING id")
            ).scalar_one()
            connection.execute(
                text("INSERT INTO saved_jobs (user_id, job_id, saved_at) VALUES (:u, :j, now())"),
                {"u": user_id, "j": row.id},
            )
            print("0004 upgrade preserved existing jobs and backfilled content_changed_at")
        elif step == "after_downgrade":
            count = connection.execute(
                text("SELECT count(*) FROM jobs WHERE canonical_url = :url"), {"url": PROBE_URL}
            ).scalar_one()
            assert count == 1, "catalogue job lost on downgrade"
            print("0004 downgrade preserved catalogue data")
        else:
            raise SystemExit(f"unknown step {step!r}")
    engine.dispose()


if __name__ == "__main__":
    main(sys.argv[1])

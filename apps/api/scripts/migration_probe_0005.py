"""CI data-preservation probe for migration 0005 (synthetic rows only).

Usage, between Alembic steps against a disposable database:

    alembic downgrade 0004_accounts_prefs_matching
    python scripts/migration_probe_0005.py seed
    alembic upgrade head
    python scripts/migration_probe_0005.py check
    alembic downgrade 0004_accounts_prefs_matching
    python scripts/migration_probe_0005.py after_downgrade
"""

from __future__ import annotations

import json
import os
import sys

from sqlalchemy import create_engine, text

from screed_api.db.session import normalize_postgres_url

PROBE_NAME = "Migration probe 0005"
BATCH3_DOCUMENT = {
    "enabled": True,
    "frequency": "daily",
    "job_functions": ["engineering"],
    "min_score": 80,
    "max_per_period": 5,
    "quiet_hours_start": "22:00",
    "quiet_hours_end": "07:00",
    "timezone": "Africa/Lagos",
}


def _profile(connection) -> dict:  # noqa: ANN001
    return connection.execute(
        text("SELECT notifications FROM preference_profiles WHERE name = :name"),
        {"name": PROBE_NAME},
    ).scalar_one()


def main(step: str) -> None:
    engine = create_engine(normalize_postgres_url(os.environ["DATABASE_URL"]))
    with engine.begin() as connection:
        if step == "seed":
            user_id = connection.execute(
                text("INSERT INTO users (status) VALUES ('active') RETURNING id")
            ).scalar_one()
            connection.execute(
                text(
                    "INSERT INTO preference_profiles (user_id, name, criteria, notifications, "
                    "fingerprint) VALUES (:u, :name, '{}'::jsonb, CAST(:doc AS jsonb), 'probe')"
                ),
                {"u": user_id, "name": PROBE_NAME, "doc": json.dumps(BATCH3_DOCUMENT)},
            )
        elif step == "check":
            document = _profile(connection)
            assert document == {
                "include_in_alerts": True,
                "min_score": 80,
                "job_functions": ["engineering"],
            }, document
            reopened = connection.execute(
                text("SELECT count(*) FROM jobs WHERE reopened_at IS NOT NULL")
            ).scalar_one()
            assert reopened == 0, "reopened_at must start empty"
            print("0005 upgrade converted profile alert settings and kept the profile")
        elif step == "after_downgrade":
            document = _profile(connection)
            assert document["enabled"] is False and document["min_score"] == 80, document
            assert document["job_functions"] == ["engineering"], document
            assert set(document) == set(BATCH3_DOCUMENT), document
            print("0005 downgrade restored the Batch 3 document shape (alerts off)")
        else:
            raise SystemExit(f"unknown step {step!r}")
    engine.dispose()


if __name__ == "__main__":
    main(sys.argv[1])

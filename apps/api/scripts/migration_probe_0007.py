"""CI data-preservation probe for migration 0007 (synthetic rows only).

Usage, between Alembic steps against a disposable database:

    alembic downgrade 0006_job_update_alerts
    python scripts/migration_probe_0007.py seed
    alembic upgrade head
    python scripts/migration_probe_0007.py check
    alembic downgrade 0006_job_update_alerts
    python scripts/migration_probe_0007.py after_downgrade
"""

from __future__ import annotations

import os
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from screed_api.db.session import normalize_postgres_url

KEY = "migration_probe_0007"


def _row(connection):  # noqa: ANN001, ANN202
    return connection.execute(
        text(
            "SELECT is_enabled, source_kind, authorization_status FROM sources WHERE source_key = :k"
        ),
        {"k": KEY},
    ).one()


def main(step: str) -> None:
    engine = create_engine(normalize_postgres_url(os.environ["DATABASE_URL"]))
    if step == "seed":
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO sources (source_key, display_name, is_enabled, source_kind, "
                    "authorization_status) VALUES (:k, 'Migration probe', false, 'live', 'pending_review')"
                ),
                {"k": KEY},
            )
        return
    if step == "check":
        with engine.begin() as connection:
            assert tuple(_row(connection)) == (False, "live", "pending_review")
            reason, changed = connection.execute(
                text(
                    "SELECT disabled_reason, enabled_changed_at FROM sources WHERE source_key = :k"
                ),
                {"k": KEY},
            ).one()
            assert reason is None and changed is None, "existing sources get no invented reason"
            connection.execute(
                text(
                    "UPDATE sources SET disabled_reason = 'probe', enabled_changed_at = now() "
                    "WHERE source_key = :k"
                ),
                {"k": KEY},
            )
        try:
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "UPDATE sources SET disabled_reason = repeat('x', 501) WHERE source_key = :k"
                    ),
                    {"k": KEY},
                )
        except IntegrityError:
            pass
        else:
            raise AssertionError("disabled_reason longer than 500 characters was accepted")
        return
    if step == "after_downgrade":
        with engine.begin() as connection:
            assert tuple(_row(connection)) == (False, "live", "pending_review")
            connection.execute(text("DELETE FROM sources WHERE source_key = :k"), {"k": KEY})
        return
    raise SystemExit(f"unknown step {step!r}")


if __name__ == "__main__":
    main(sys.argv[1])

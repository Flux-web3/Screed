"""CI data-preservation probe for migration 0006 (synthetic rows only).

Usage, between Alembic steps against a disposable database:

    alembic downgrade 0005_notifications_telegram
    python scripts/migration_probe_0006.py seed
    alembic upgrade head
    python scripts/migration_probe_0006.py check
    alembic downgrade 0005_notifications_telegram
    python scripts/migration_probe_0006.py after_downgrade
"""

from __future__ import annotations

import os
import sys

from sqlalchemy import create_engine, text

from screed_api.db.session import normalize_postgres_url

PROBE_URL = "https://example.invalid/migration-probe-0006"
NOTIFICATION_COLUMNS = (
    "user_id, job_id, channel, kind, episode_key, eligibility, score, template_version, "
    "status, created_at, scheduled_at, expires_at, updated_at, sent_at"
)


def _notifications(connection) -> list[tuple[str, str]]:  # noqa: ANN001
    return [
        tuple(row)
        for row in connection.execute(
            text(
                "SELECT n.kind, n.status FROM notifications n JOIN jobs j ON j.id = n.job_id "
                "WHERE j.canonical_url = :url ORDER BY n.kind"
            ),
            {"url": PROBE_URL},
        )
    ]


def _insert(connection, user_id, job_id, kind: str, episode: str, status: str) -> None:  # noqa: ANN001
    connection.execute(
        text(
            f"INSERT INTO notifications ({NOTIFICATION_COLUMNS}) VALUES (:u, :j, 'telegram', "
            ":kind, :episode, '{}'::jsonb, 80, 'tg-alert-1', :status, now(), now(), "
            "now() + interval '1 day', now(), "
            "CASE WHEN CAST(:status AS varchar) = 'sent' THEN now() END)"
        ),
        {"u": user_id, "j": job_id, "kind": kind, "episode": episode, "status": status},
    )


def main(step: str) -> None:
    engine = create_engine(normalize_postgres_url(os.environ["DATABASE_URL"]))
    with engine.begin() as connection:
        if step == "seed":
            user_id = connection.execute(
                text("INSERT INTO users (status) VALUES ('active') RETURNING id")
            ).scalar_one()
            job_id = connection.execute(
                text(
                    "INSERT INTO jobs (title, canonical_url, is_synthetic) "
                    "VALUES ('Migration probe 0006', :url, true) RETURNING id"
                ),
                {"url": PROBE_URL},
            ).scalar_one()
            _insert(connection, user_id, job_id, "new_match", "first", "sent")
        elif step == "check":
            assert _notifications(connection) == [("new_match", "sent")]
            facts = connection.execute(
                text(
                    "SELECT n.job_facts FROM notifications n JOIN jobs j ON j.id = n.job_id "
                    "WHERE j.canonical_url = :url"
                ),
                {"url": PROBE_URL},
            ).scalar_one()
            assert facts is None, "existing notifications have no facts snapshot"
            user_id, job_id = connection.execute(
                text(
                    "SELECT n.user_id, n.job_id FROM notifications n JOIN jobs j "
                    "ON j.id = n.job_id WHERE j.canonical_url = :url"
                ),
                {"url": PROBE_URL},
            ).one()
            _insert(connection, user_id, job_id, "job_updated", "update:probe-1", "pending")
            # At most one queued update per user and job.
            with connection.begin_nested() as nested:
                try:
                    _insert(connection, user_id, job_id, "job_updated", "update:probe-2", "pending")
                except Exception:  # noqa: BLE001
                    nested.rollback()
                else:
                    raise AssertionError("a second in-flight update alert was accepted")
            assert _notifications(connection) == [("job_updated", "pending"), ("new_match", "sent")]
            print("0006 upgrade kept existing notifications and accepts one in-flight update")
        elif step == "after_downgrade":
            assert _notifications(connection) == [("new_match", "sent")]
            print("0006 downgrade removed only update alerts and kept other notifications")
        else:
            raise SystemExit(f"unknown step {step!r}")
    engine.dispose()


if __name__ == "__main__":
    main(sys.argv[1])

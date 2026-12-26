"""Prepare a disposable database for the web integration suite.

    python scripts/integration_seed.py

Migrates ``DATABASE_URL`` to head and ingests synthetic fixture data through
the real ingestion pipeline: the two bundled fixture boards plus a generated
board of clearly labelled synthetic roles, so search has more than one page.

Refuses to run unless ``ENVIRONMENT`` is ``test`` or ``development``. Nothing
here is real job data; every company carries "(synthetic)" and every URL uses
the reserved ``.example`` domain.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config

from screed_api.config import get_settings
from screed_api.db.session import dispose_engine, get_session_factory
from screed_api.ingestion.connectors.fixture import (
    FixtureConnector,
    fixture_descriptor,
    recent_dataset,
)
from screed_api.ingestion.pipeline import IngestionPipeline

API_ROOT = Path(__file__).resolve().parents[1]
GENERATED_SOURCE = "fixture_integration"
GENERATED_COUNT = 26
TITLES = ("Platform Engineer", "Backend Developer", "Data Engineer", "QA Analyst")
MODES = ("remote", "hybrid", "on_site")


def generated_records(now: datetime) -> list[dict[str, Any]]:
    """Deterministic synthetic roles, published within the last few days."""
    records = []
    for n in range(1, GENERATED_COUNT + 1):
        title = TITLES[n % len(TITLES)]
        records.append(
            {
                "id": f"INT-{n:03d}",
                "title": f"{title} {n:02d}",
                "company": {"name": f"Integration Co {n % 3 + 1} (synthetic)"},
                "location": {"text": "Remote", "country": None, "city": None},
                "work_mode": MODES[n % len(MODES)],
                "employment_type": "full_time",
                "published_at": (now - timedelta(hours=n)).isoformat(),
                "url": f"https://jobs.integration.example/roles/{n:03d}",
                "description": (
                    "Synthetic posting for the integration suite. Not a real job.\n\n"
                    "Requirements:\n- Python\n- PostgreSQL"
                ),
                "department": "Engineering",
            }
        )
    return records


def main() -> int:
    settings = get_settings()
    if settings.environment not in {"test", "development"}:
        print("integration_seed: refusing to run outside test/development", file=sys.stderr)
        return 2

    config = Config(str(API_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(API_ROOT / "migrations"))
    command.upgrade(config, "head")

    now = datetime.now(UTC).replace(microsecond=0)
    pipeline = IngestionPipeline(get_session_factory(), settings)
    connectors = [
        FixtureConnector(fixture_descriptor(key, f"{key} (synthetic)"), recent_dataset(key, now))
        for key in ("fixture_board_a", "fixture_board_b")
    ]
    connectors.append(
        FixtureConnector(
            fixture_descriptor(GENERATED_SOURCE, "Integration Board (synthetic)"),
            generated_records(now),
        )
    )
    reports = {}
    try:
        for connector in connectors:
            report = pipeline.run(connector, trigger="cli")
            reports[connector.descriptor.source_key] = report.status
    finally:
        dispose_engine()
    print(json.dumps({"seeded": reports, "database": "disposable"}, sort_keys=True))
    return 0 if all(status == "succeeded" for status in reports.values()) else 1


if __name__ == "__main__":
    os.environ.setdefault("ENVIRONMENT", "test")
    raise SystemExit(main())

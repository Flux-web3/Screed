"""Command-line entry point for manual ingestion runs.

    screed-ingest list
    screed-ingest run fixture_board_a

The scheduled worker (Batch 2) will call the same pipeline. Uses the runtime
``DATABASE_URL``; the process connects only when a run starts.
"""

from __future__ import annotations

import argparse
import json
import sys

from screed_api.config import get_settings, require_safe_production
from screed_api.db.session import dispose_engine, get_session_factory
from screed_api.ingestion.connectors import build_default_registry
from screed_api.ingestion.pipeline import IngestionPipeline
from screed_api.ingestion.registry import SourceNotRunnable
from screed_api.ingestion.runs import SourceAnswerUnknown, SourceBusy, SourceTooSoon
from screed_api.logging_config import configure_logging


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="screed-ingest", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="list registered connectors")
    run = commands.add_parser("run", help="run one connector now")
    run.add_argument("source_key")
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings)
    require_safe_production(settings, serves_webhook=False)
    registry = build_default_registry()

    if args.command == "list":
        for key in registry.keys():
            descriptor = registry.descriptor(key)
            print(
                f"{key}\tkind={descriptor.kind.value}\t"
                f"authorization={descriptor.authorization_status.value}"
            )
        return 0

    try:
        connector = registry.create(args.source_key)
        pipeline = IngestionPipeline(get_session_factory(), settings)
        report = pipeline.run(connector, trigger="cli")
    except SourceNotRunnable as error:
        print(json.dumps({"error": error.code, "message": str(error)}), file=sys.stderr)
        return 2
    except SourceBusy as error:
        print(json.dumps({"error": "source_busy", "message": str(error)}), file=sys.stderr)
        return 3
    except SourceTooSoon as error:
        earliest = error.earliest_start_at.isoformat()
        print(
            json.dumps({"error": "too_soon", "message": str(error), "earliest_start_at": earliest}),
            file=sys.stderr,
        )
        return 4
    except SourceAnswerUnknown as error:
        print(json.dumps({"error": "answer_unknown", "message": str(error)}), file=sys.stderr)
        return 5
    finally:
        dispose_engine()
    print(json.dumps(report.as_dict(), indent=2, sort_keys=True))
    return 0 if report.status == "succeeded" else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

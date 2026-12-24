"""``screed-worker`` — the independently deployable background worker.

    screed-worker run      # long-running process (always-on host)
    screed-worker once     # sync schedules, run everything due now, exit
    screed-worker status   # print schedules and worker heartbeats as JSON
    screed-worker batch --max-seconds 600   # bounded run for a scheduler (GitHub Actions)

The worker needs only ``DATABASE_URL``; it never calls the API over HTTP.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
from datetime import UTC, datetime

from sqlalchemy import select

from screed_api.config import get_settings, require_safe_production
from screed_api.db.session import dispose_engine, get_session_factory
from screed_api.ingestion.connectors import build_default_registry
from screed_api.logging_config import configure_logging
from screed_api.models import ScheduledTask, WorkerHeartbeat
from screed_api.worker.batch import (
    TELEGRAM_NOT_CONFIGURED,
    UNSAFE_ROLE,
    run_batch,
    write_step_summary,
)
from screed_api.worker.liveness import BATCH_PREFIX, SCHEDULED_PREFIXES
from screed_api.worker.runner import SchemaNotReady, Worker
from screed_api.worker.trigger import trigger_from_env


def _status() -> dict[str, object]:
    with get_session_factory()() as session:
        tasks = session.scalars(select(ScheduledTask).order_by(ScheduledTask.task_key)).all()
        workers = session.scalars(
            select(WorkerHeartbeat).order_by(WorkerHeartbeat.last_seen_at.desc()).limit(20)
        ).all()
        return {
            "now": datetime.now(UTC).isoformat(),
            "schedules": [
                {
                    "task_key": t.task_key,
                    "enabled": t.enabled,
                    "next_run_at": t.next_run_at.isoformat(),
                    "last_status": t.last_status,
                    "consecutive_failures": t.consecutive_failures,
                    "leased_by": t.lease_owner,
                    "last_error": t.last_error,
                }
                for t in tasks
            ],
            "workers": [
                {
                    "worker_id": w.worker_id,
                    "last_seen_at": w.last_seen_at.isoformat(),
                    "stopped_at": w.stopped_at.isoformat() if w.stopped_at else None,
                    "current_task": w.current_task,
                    "succeeded": w.tasks_succeeded,
                    "failed": w.tasks_failed,
                }
                for w in workers
            ],
        }


def _batch(worker: Worker, max_seconds: float, restricted: bool, settings: object) -> int:
    if not restricted and getattr(settings, "is_production", False):
        print(json.dumps({"error": "owner_role_refused_in_production"}), file=sys.stderr)
        return UNSAFE_ROLE
    if not worker.worker_id.startswith(SCHEDULED_PREFIXES):  # health reads the mode from it
        worker.worker_id = BATCH_PREFIX + worker.worker_id

    def handle_signal(signum: int, _frame: object) -> None:
        worker.stop()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)
    result = run_batch(worker, max_seconds=max_seconds, require_restricted=restricted)
    summary = {
        "worker_id": worker.worker_id,
        "trigger": worker.trigger.as_dict() if worker.trigger else None,
        **result.summary(),
    }
    print(json.dumps(summary, indent=2))
    write_step_summary(summary)
    if result.alerts == "not_configured":
        _annotate_missing_token()
    if result.late and os.environ.get("GITHUB_ACTIONS") == "true":
        hours = summary["minutes_since_last_run"] / 60
        print(f"::warning::late: the last finished run was {hours:.1f} hours ago")
    return result.exit_code


def _annotate_missing_token() -> None:
    """Names the setting on the run's page. From here, because the workflow's shell
    stops at a failing command and never reaches its own messages."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(
            "::error title=Alerts cannot be sent::SCREED_ALERTS_ENABLED is true but the "
            "worker has no TELEGRAM_BOT_TOKEN. Tasks that do not send alerts are not affected. "
            "See docs/OPERATIONS.md, exit code 6.",
            file=sys.stderr,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="screed-worker", description=__doc__)
    parser.add_argument("command", choices=("run", "once", "status", "batch"))
    parser.add_argument(
        "--max-seconds",
        type=float,
        default=600.0,
        help="batch: stop claiming new tasks after this many seconds",
    )
    parser.add_argument(
        "--allow-owner-role",
        action="store_true",
        help="batch: local development only; production refuses owner credentials",
    )
    args = parser.parse_args(argv)
    settings = get_settings()
    configure_logging(settings)
    if args.command != "status":
        require_safe_production(settings, serves_webhook=False)

    try:
        if args.command == "status":
            print(json.dumps(_status(), indent=2))
            return 0
        worker = Worker(
            get_session_factory(),
            settings,
            build_default_registry(),
            release_connections=dispose_engine,
            require_current_schema=True,
            trigger=trigger_from_env(os.environ) if args.command == "batch" else None,
        )
        if args.command == "batch":
            return _batch(worker, args.max_seconds, not args.allow_owner_role, settings)
        if args.command == "once":
            worker.start()
            try:
                tick = worker.run_due()
            finally:
                worker.shutdown()
            print(json.dumps({"worker_id": worker.worker_id, "ran": tick.ran}, indent=2))
            if settings.alerts_token_missing:
                return TELEGRAM_NOT_CONFIGURED
            return 0 if all(r["status"] != "failed" for r in tick.ran) else 1

        def handle_signal(signum: int, _frame: object) -> None:
            worker.stop()

        signal.signal(signal.SIGTERM, handle_signal)
        signal.signal(signal.SIGINT, handle_signal)
        worker.run_forever()
        return 0
    except SchemaNotReady as error:
        print(json.dumps({"error": "schema_not_ready", "message": str(error)}), file=sys.stderr)
        return 3
    finally:
        dispose_engine()


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

"""What started a worker batch: GitHub's own schedule, the Vercel schedule or a person.

The workflow passes GitHub's run metadata and, for a run dispatched by the Vercel
schedule, that occurrence's execution ID and times. They are recorded with every
task run (``task_runs.details.trigger``) and in the batch summary, so evidence of
one scheduler is never mistaken for the other's. Recording only: nothing here
decides whether a task runs.

The dispatch inputs are plain text that anyone allowed to run the workflow can
type, so they are validated and never trusted for anything but this record.
GitHub's event name, which a caller cannot choose, separates its own schedule
from every dispatched run.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

GITHUB_SCHEDULE = "github_schedule"
VERCEL_SCHEDULE = "vercel_schedule"
MANUAL = "manual"

#: Same rule as ``EXECUTION_ID`` in apps/web/src/lib/worker-dispatch.ts.
EXECUTION_ID = re.compile(r"[A-Za-z0-9_-]{1,100}")
RUN_ID = re.compile(r"[0-9]{1,20}")
#: The only shape ``worker.yml`` uses: one start a day per line.
DAILY_CRON = re.compile(r"([0-5]?[0-9]) ([01]?[0-9]|2[0-3]) \* \* \*")


def _timestamp(value: str | None) -> str | None:
    """An ISO 8601 time with an offset, normalised to UTC; anything else is dropped."""
    if not value or len(value) > 40:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.astimezone(UTC).isoformat() if parsed.tzinfo else None


def _slot(cron: str | None, now: datetime) -> str | None:
    """The start a late GitHub event was meant for: the last one its cron line asked for.

    GitHub names the line but not the day, so a start over 24 hours late would be counted
    for the next day. The latest seen here was 7.5 hours late.
    """
    match = DAILY_CRON.fullmatch(cron or "")
    if match is None:
        return None
    minute, hour = int(match[1]), int(match[2])
    slot = now.astimezone(UTC).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return (slot if slot <= now else slot - timedelta(days=1)).isoformat()


@dataclass(frozen=True)
class TriggerContext:
    origin: str
    github_event: str
    github_run_id: str
    github_run_attempt: str
    #: Only for ``vercel_schedule``, like ``received_at``.
    execution_id: str | None = None
    #: The start that was asked for, so late and missed ones can be counted.
    scheduled_at: str | None = None
    received_at: str | None = None

    def as_dict(self) -> dict[str, str | None]:
        return asdict(self)

    def worker_id(self) -> str:
        """Ties leases, task runs and heartbeats to the workflow run; unique per process."""
        return f"gha-{self.github_run_id}-{self.github_run_attempt}:{uuid4().hex[:6]}"


def trigger_from_env(env: Mapping[str, str], now: datetime | None = None) -> TriggerContext | None:
    """The trigger of this GitHub Actions run, or None outside GitHub Actions."""
    run_id = env.get("GITHUB_RUN_ID", "")
    if env.get("GITHUB_ACTIONS") != "true" or not RUN_ID.fullmatch(run_id):
        return None
    event = env.get("GITHUB_EVENT_NAME", "")
    attempt = env.get("GITHUB_RUN_ATTEMPT", "")
    run = {
        "github_event": event[:40],
        "github_run_id": run_id,
        "github_run_attempt": attempt if RUN_ID.fullmatch(attempt) else "1",
    }
    if event == "schedule":
        # Someone re-running an old scheduled run is not the schedule keeping a later slot.
        first = run["github_run_attempt"] == "1"
        slot = _slot(env.get("TRIGGER_GITHUB_CRON"), now or datetime.now(UTC)) if first else None
        return TriggerContext(origin=GITHUB_SCHEDULE, scheduled_at=slot, **run)
    execution_id = env.get("TRIGGER_EXECUTION_ID", "")
    if event == "workflow_dispatch" and EXECUTION_ID.fullmatch(execution_id):
        return TriggerContext(
            origin=VERCEL_SCHEDULE,
            execution_id=execution_id,
            scheduled_at=_timestamp(env.get("TRIGGER_SCHEDULED_AT")),
            received_at=_timestamp(env.get("TRIGGER_RECEIVED_AT")),
            **run,
        )
    return TriggerContext(origin=MANUAL, **run)

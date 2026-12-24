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
from datetime import UTC, datetime
from uuid import uuid4

GITHUB_SCHEDULE = "github_schedule"
VERCEL_SCHEDULE = "vercel_schedule"
MANUAL = "manual"

#: Same rule as ``EXECUTION_ID`` in apps/web/src/lib/worker-dispatch.ts.
EXECUTION_ID = re.compile(r"[A-Za-z0-9_-]{1,100}")
RUN_ID = re.compile(r"[0-9]{1,20}")


def _timestamp(value: str | None) -> str | None:
    """An ISO 8601 time with an offset, normalised to UTC; anything else is dropped."""
    if not value or len(value) > 40:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.astimezone(UTC).isoformat() if parsed.tzinfo else None


@dataclass(frozen=True)
class TriggerContext:
    origin: str
    github_event: str
    github_run_id: str
    github_run_attempt: str
    #: Only for ``vercel_schedule``: GitHub does not reveal the slot its own schedule meant.
    execution_id: str | None = None
    scheduled_at: str | None = None
    received_at: str | None = None

    def as_dict(self) -> dict[str, str | None]:
        return asdict(self)

    def worker_id(self) -> str:
        """Ties leases, task runs and heartbeats to the workflow run; unique per process."""
        return f"gha-{self.github_run_id}-{self.github_run_attempt}:{uuid4().hex[:6]}"


def trigger_from_env(env: Mapping[str, str]) -> TriggerContext | None:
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
        return TriggerContext(origin=GITHUB_SCHEDULE, **run)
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

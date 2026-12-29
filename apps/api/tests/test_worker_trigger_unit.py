"""What started a worker batch: recorded from GitHub's metadata, never guessed."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from sqlalchemy.orm import sessionmaker

from screed_api.config import Settings
from screed_api.ingestion.registry import ConnectorRegistry
from screed_api.worker.batch import write_step_summary
from screed_api.worker.runner import Worker
from screed_api.worker.trigger import trigger_from_env

ROOT = Path(__file__).resolve().parents[3]
ACTIONS = {"GITHUB_ACTIONS": "true", "GITHUB_RUN_ID": "51261034469", "GITHUB_RUN_ATTEMPT": "2"}
VERCEL = {
    "TRIGGER_EXECUTION_ID": "schx_def456",
    "TRIGGER_SCHEDULED_AT": "2026-12-23T08:00:00.000Z",
    "TRIGGER_RECEIVED_AT": "2026-12-23T08:07:12.345Z",
}


def test_nothing_is_recorded_outside_github_actions() -> None:
    assert trigger_from_env({}) is None
    assert trigger_from_env(VERCEL) is None
    assert trigger_from_env({**ACTIONS, "GITHUB_RUN_ID": "1; drop"}) is None


def test_github_schedule_is_never_mistaken_for_the_vercel_schedule() -> None:
    # Even with dispatch values present, GitHub's own event name decides.
    trigger = trigger_from_env({**ACTIONS, **VERCEL, "GITHUB_EVENT_NAME": "schedule"})
    assert trigger is not None and trigger.origin == "github_schedule"
    assert trigger.execution_id is trigger.scheduled_at is trigger.received_at is None


@pytest.mark.parametrize(
    ("cron", "slot"),
    [
        ("34 19 * * *", "2026-12-25T19:34:00+00:00"),
        ("34 21 * * *", "2026-12-25T21:34:00+00:00"),  # exactly on time
        ("34 23 * * *", "2026-12-24T23:34:00+00:00"),  # started after midnight
        ("*/30 * * * *", None),
        ("", None),
        ("34 19 * * * | forged |", None),
    ],
)
def test_a_github_start_records_the_slot_it_was_meant_for(cron: str, slot: str | None) -> None:
    now = datetime(2026, 12, 25, 21, 34, tzinfo=UTC)
    env = {
        **ACTIONS,
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_EVENT_NAME": "schedule",
        "TRIGGER_GITHUB_CRON": cron,
    }
    trigger = trigger_from_env(env, now)
    assert trigger is not None and trigger.scheduled_at == slot
    # What someone started by hand never counts as a slot, nor does re-running a scheduled run.
    for by_hand in ({"GITHUB_EVENT_NAME": "workflow_dispatch"}, {"GITHUB_RUN_ATTEMPT": "2"}):
        trigger = trigger_from_env({**env, **by_hand}, now)
        assert trigger is not None and trigger.scheduled_at is None


def test_vercel_dispatch_keeps_its_execution_and_times() -> None:
    trigger = trigger_from_env({**ACTIONS, **VERCEL, "GITHUB_EVENT_NAME": "workflow_dispatch"})
    assert trigger is not None
    assert trigger.as_dict() == {
        "origin": "vercel_schedule",
        "github_event": "workflow_dispatch",
        "github_run_id": "51261034469",
        "github_run_attempt": "2",
        "execution_id": "schx_def456",
        "scheduled_at": "2026-12-23T08:00:00+00:00",
        "received_at": "2026-12-23T08:07:12.345000+00:00",
    }
    assert trigger.worker_id().startswith("gha-51261034469-2:")
    assert trigger.worker_id() != trigger.worker_id()
    settings = Settings(_env_file=None, environment="test")
    worker = Worker(sessionmaker(), settings, ConnectorRegistry(), trigger=trigger)
    assert worker.worker_id.startswith("gha-51261034469-2:")


@pytest.mark.parametrize("execution_id", ["", "a b", "x" * 101, "id\n| forged |", "<b>"])
def test_a_dispatch_without_a_valid_execution_id_is_manual(execution_id: str) -> None:
    trigger = trigger_from_env(
        {
            **ACTIONS,
            **VERCEL,
            "TRIGGER_EXECUTION_ID": execution_id,
            "GITHUB_EVENT_NAME": "workflow_dispatch",
        }
    )
    assert trigger is not None and trigger.origin == "manual"
    assert trigger.execution_id is None


@pytest.mark.parametrize("value", ["", "yesterday", "2026-12-23T08:00:00", "| forged |", "2" * 50])
def test_unusable_times_are_dropped(value: str) -> None:
    trigger = trigger_from_env(
        {
            **ACTIONS,
            **VERCEL,
            "TRIGGER_SCHEDULED_AT": value,
            "GITHUB_EVENT_NAME": "workflow_dispatch",
        }
    )
    assert trigger is not None and trigger.scheduled_at is None and trigger.received_at is not None


def summary(ran: list[dict], trigger: dict | None) -> dict:
    return {
        "outcome": "completed",
        "exit_code": 0,
        "tasks": {},
        "ran": ran,
        "database_outages": 0,
        "duration_s": 1.0,
        "trigger": trigger,
    }


def test_step_summary_shows_the_trigger_and_the_ingestion_result(tmp_path: Path) -> None:
    trigger = trigger_from_env({**ACTIONS, **VERCEL, "GITHUB_EVENT_NAME": "workflow_dispatch"})
    assert trigger is not None
    ran = {"task_key": "ingest:jobicy", "status": "succeeded", "attempt": 1, "duration_s": 9.1}
    counts = {"fetched": 1570, "inserted": 7}
    target = tmp_path / "summary.md"
    write_step_summary(summary([{**ran, "ingestion": counts}], trigger.as_dict()), str(target))
    text = target.read_text()
    assert "| origin | vercel_schedule |" in text and "| github_run_id | 51261034469 |" in text
    assert "- `ingest:jobicy`: succeeded, fetched 1570, inserted 7" in text


def test_a_run_that_imported_nothing_says_so(tmp_path: Path) -> None:
    target = tmp_path / "summary.md"
    write_step_summary(summary([], None), str(target))
    assert "No source was due in this run." in target.read_text()


def test_workflow_passes_trigger_values_and_keeps_its_safeguards() -> None:
    flow = yaml.safe_load((ROOT / ".github/workflows/worker.yml").read_text())
    triggers = flow.get("on", flow.get(True))
    # GitHub's own schedule: every odd hour (Vercel has the even ones), away from minute
    # 00 (Jobicy), each on a line of its own, because GitHub keeps one late event per line.
    starts = []
    for entry in triggers["schedule"]:
        minute, hour, *rest = entry["cron"].split()
        assert rest == ["*", "*", "*"] and 25 < int(minute) < 55
        starts.append(int(hour))
    assert starts == list(range(1, 24, 2))
    inputs = triggers["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"execution_id", "scheduled_at", "received_at"}
    assert not any(spec.get("required") for spec in inputs.values())  # manual runs still work
    # Every origin shares one queue, so no two runs of the worker overlap.
    assert flow["concurrency"] == {"group": "production-worker", "cancel-in-progress": False}
    assert flow["permissions"] == {"contents": "read"}
    (job,) = flow["jobs"].values()
    env = next(s["env"] for s in job["steps"] if "TRIGGER_EXECUTION_ID" in s.get("env", {}))
    for name in inputs:
        assert env[f"TRIGGER_{name.upper()}"] == f"${{{{ inputs.{name} }}}}"
    assert env["TRIGGER_GITHUB_CRON"] == "${{ github.event.schedule }}"
    # The dispatch credential belongs to Vercel; the worker never sees it.
    assert "DISPATCH_TOKEN" not in (ROOT / ".github/workflows/worker.yml").read_text()
    assert "github.event_name == 'schedule'" in flow["run-name"]
    assert "github.event.schedule" in flow["run-name"]
    # A run GitHub killed cannot release its tasks: the lease outlives the job, not more.
    batch = next(s for s in job["steps"] if s.get("id") == "batch")
    limit = job["timeout-minutes"] * 60
    assert limit < int(batch["env"]["WORKER_LEASE_SECONDS"]) <= limit + 600


@pytest.mark.parametrize(
    ("code", "ends_with", "says"),
    [
        (0, 0, ""),
        (1, 1, "::error::one or more tasks failed"),
        (3, 3, "::error::nothing was imported: the database schema is behind"),
        (4, 4, "::error::WORKER_DATABASE_URL has owner-level privileges"),
        (5, 5, "::error::database unavailable"),
        (6, 6, ""),  # a code without its own message still fails the run
    ],
)
def test_the_worker_step_reports_how_the_batch_ended(
    tmp_path: Path, code: int, ends_with: int, says: str
) -> None:
    flow = yaml.safe_load((ROOT / ".github/workflows/worker.yml").read_text())
    (job,) = flow["jobs"].values()
    step = next(s for s in job["steps"] if "worker.cli batch" in s.get("run", ""))
    fake = tmp_path / "python"
    fake.write_text(f"#!/bin/sh\nexit {code}\n")
    fake.chmod(0o755)
    done = subprocess.run(
        ["bash", "-e", "-c", step["run"]],  # the options GitHub uses
        env={
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "DATABASE_URL": "postgresql://placeholder",
            "TELEGRAM_BOT_TOKEN": "",
            "GITHUB_OUTPUT": str(tmp_path / "output"),
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == ends_with
    assert done.stdout.strip().startswith(says) and bool(done.stdout.strip()) == bool(says)
    # The outside heartbeat counts a run as done even if one source failed in it.
    finished = tmp_path / "output"
    assert finished.exists() == (code in (0, 1))


@pytest.mark.parametrize(
    ("url", "finished", "reported"),
    [
        ("", "true", None),
        ("https://check.example/secret", "true", True),
        ("https://check.example/secret", "", False),  # killed, or no database
    ],
)
def test_every_run_reports_to_the_outside_heartbeat(
    tmp_path: Path, url: str, finished: str, reported: bool | None
) -> None:
    flow = yaml.safe_load((ROOT / ".github/workflows/worker.yml").read_text())
    (job,) = flow["jobs"].values()
    step = job["steps"][-1]
    assert step["if"] == "always()"
    package = tmp_path / "screed_api"
    package.mkdir()
    (package / "__init__.py").touch()
    (package / "heartbeat.py").write_text(
        f"def send(url, ok):\n    open({str(tmp_path / 'sent')!r}, 'w').write(str(ok))\n"
        "    return False\n"  # the service is down: a warning, never a failed worker
    )
    done = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        cwd=tmp_path,
        env={
            "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}",
            "PYTHONPATH": str(tmp_path),
            "WORKER_HEARTBEAT_URL": url,
            "FINISHED": finished,
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0 and "secret" not in done.stdout + done.stderr
    sent = tmp_path / "sent"
    assert (sent.read_text() if sent.exists() else None) == (
        None if reported is None else str(reported)
    )
    assert ("::notice::" if reported is None else "::warning::") in done.stdout

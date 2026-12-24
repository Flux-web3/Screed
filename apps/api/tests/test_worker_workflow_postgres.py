"""What the scheduled worker's page on GitHub says for each exit code.

The step's own script runs here, unchanged, the way GitHub starts it: ``bash -e`` on
a file. A line on stdout that starts with ``::error::`` is what GitHub shows as an
error on the run's page, so these tests check exactly that line.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from recovery_support import API_ROOT, alembic, base_url, revision, scratch_database

from screed_api.worker import batch

WORKFLOW = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "worker.yml"
COMMAND = re.compile(r"^::(error|warning|notice)(?: [^:]*)?::(.+)$", re.MULTILINE)
EXPLANATIONS = {
    batch.TASKS_FAILED: "one or more tasks failed and retry on a later run, or the worker "
    "stopped with an error",
    batch.SCHEMA_NOT_READY: "database schema is behind this code, so no task ran",
    batch.UNSAFE_ROLE: "WORKER_DATABASE_URL has owner-level privileges",
    batch.DATABASE_UNAVAILABLE: "database unavailable after bounded retries",
    batch.TELEGRAM_NOT_CONFIGURED: "alerts are switched on but the worker has no "
    "TELEGRAM_BOT_TOKEN, so no alert is sent; tasks that do not send alerts are not held back, "
    "and the run's summary lists any that failed",
}


def worker_step() -> dict[str, Any]:
    (job,) = yaml.safe_load(WORKFLOW.read_text())["jobs"].values()
    (step,) = [s for s in job["steps"] if s.get("name") == "Run due tasks (bounded)"]
    return step


def run_step(
    tmp_path: Path, python: str, *, timeout: int = 30, **env: str
) -> subprocess.CompletedProcess[str]:
    step = worker_step()
    assert "shell" not in step  # GitHub's default: bash -e {0}
    script, binary = tmp_path / "step.sh", tmp_path / "bin" / "python"
    script.write_text(step["run"])
    binary.parent.mkdir()
    binary.write_text(f"#!/bin/sh\n{python}\n")
    binary.chmod(0o755)
    plain = {k: v for k, v in step["env"].items() if "${{" not in str(v)}
    return subprocess.run(
        ["bash", "-e", str(script)],
        cwd=API_ROOT,
        env={
            "PATH": f"{binary.parent}:{os.environ['PATH']}",
            "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
            **plain,
            "DATABASE_URL": "postgresql://placeholder",
            "TELEGRAM_BOT_TOKEN": "",
            **env,
        },
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def shown(done: subprocess.CompletedProcess[str]) -> list[tuple[str, str]]:
    """What GitHub puts on the run's page: level and text."""
    return COMMAND.findall(done.stdout)


# --- the script, for every exit code -------------------------------------------------------


@pytest.mark.parametrize(("code", "explanation"), EXPLANATIONS.items())
def test_a_failing_run_says_why_and_stays_failed(
    tmp_path: Path, code: int, explanation: str
) -> None:
    done = run_step(tmp_path, f"echo '{{}}'\nexit {code}")
    assert done.returncode == code
    ((level, text),) = shown(done)
    assert level == "error" and text.startswith(explanation)


def test_every_exit_code_of_a_batch_is_explained() -> None:
    codes = {
        value
        for name, value in vars(batch).items()
        if name.isupper() and isinstance(value, int) and value != batch.OK
    }
    assert codes == set(EXPLANATIONS)


def test_a_successful_run_shows_nothing(tmp_path: Path) -> None:
    done = run_step(tmp_path, "exit 0")
    assert done.returncode == 0 and shown(done) == []


def test_an_unknown_code_still_fails_the_run(tmp_path: Path) -> None:
    assert run_step(tmp_path, "exit 137").returncode == 137


def test_a_missing_database_address_is_named(tmp_path: Path) -> None:
    done = run_step(tmp_path, "exit 0", DATABASE_URL="")
    assert done.returncode == 1
    assert shown(done) == [("error", "WORKER_DATABASE_URL is not configured")]


# --- the script with the real worker ---------------------------------------------------------


REAL = f'exec "{sys.executable}" "$@"'


@pytest.mark.postgres
@pytest.mark.parametrize("alerts", ["false", "true"])
def test_a_schema_behind_the_code_fails_the_run_and_is_left_alone(
    tmp_path: Path, alerts: str
) -> None:
    """Also with alerts switched on and no token: code 6 must not hide code 3."""
    from sqlalchemy import create_engine, make_url, text

    with scratch_database("screed_behind") as url:
        alembic(url, "upgrade", "0007_source_kill_switch")
        # The worker's own kind of role: production refuses an owner's before anything else.
        role, password = "screed_behind_worker", "synthetic-password"
        owner = create_engine(url, isolation_level="AUTOCOMMIT")
        restricted = make_url(url).set(username=role, password=password)
        try:
            with owner.connect() as connection:
                connection.execute(text(f"CREATE ROLE {role} LOGIN PASSWORD '{password}'"))
                connection.execute(text(f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {role}"))
            done = run_step(
                tmp_path,
                REAL,
                timeout=120,
                ENVIRONMENT="test",
                DATABASE_URL=restricted.render_as_string(hide_password=False),
                SCREED_ALERTS_ENABLED=alerts,
                GITHUB_STEP_SUMMARY=str(tmp_path / "summary.md"),
            )
            with owner.connect() as connection:
                started = connection.scalar(text("SELECT count(*) FROM task_runs"))
        finally:
            with owner.connect() as connection:
                connection.execute(text(f"DROP OWNED BY {role}"))
                connection.execute(text(f"DROP ROLE {role}"))
            owner.dispose()
        assert done.returncode == batch.SCHEMA_NOT_READY, done.stderr[-2000:]
        assert json.loads(done.stdout.split("::error")[0])["outcome"] == "schema_not_ready"
        ((level, text_),) = shown(done)
        assert level == "error" and text_.startswith(EXPLANATIONS[batch.SCHEMA_NOT_READY])
        summary = (tmp_path / "summary.md").read_text()
        assert "Worker batch: schema_not_ready" in summary and "Exit code: 3" in summary
        assert ("`TELEGRAM_BOT_TOKEN` is missing" in summary) is (alerts == "true")
        assert revision(url) == "0007_source_kill_switch" and started == 0
        assert password not in done.stdout + done.stderr


@pytest.mark.postgres
def test_a_missing_token_is_named_once_and_the_other_tasks_run(tmp_path: Path) -> None:
    from sqlalchemy import create_engine, make_url, text

    from screed_api.db.roles import grant_statements

    with scratch_database("screed_no_token") as url:
        alembic(url, "upgrade", "head")
        role, password = "screed_no_token_worker", "synthetic-password"
        owner = create_engine(url, isolation_level="AUTOCOMMIT")
        restricted = make_url(url).set(username=role, password=password)
        try:
            with owner.connect() as connection:
                connection.execute(text(f"CREATE ROLE {role} LOGIN PASSWORD '{password}'"))
                for statement in grant_statements(role, make_url(url).username or ""):
                    connection.execute(text(statement))
            done = run_step(
                tmp_path,
                REAL,
                timeout=120,
                ENVIRONMENT="test",
                DATABASE_URL=restricted.render_as_string(hide_password=False),
                SCREED_ALERTS_ENABLED="true",
                WORKER_SCHEDULE_FIXTURE_SOURCES="false",
            )
        finally:
            with owner.connect() as connection:
                connection.execute(text(f"DROP OWNED BY {role}"))
                connection.execute(text(f"DROP ROLE {role}"))
            owner.dispose()
        assert done.returncode == batch.TELEGRAM_NOT_CONFIGURED, done.stderr[-2000:]
        ((level, text_),) = shown(done)
        assert level == "error" and text_.startswith(EXPLANATIONS[batch.TELEGRAM_NOT_CONFIGURED])
        assert "::error" not in done.stderr
        ran = json.loads(done.stdout.split("::error")[0])["ran"]
        failed = {r["task_key"] for r in ran if r["status"] == "failed"}
        assert failed == {"notifications:deliver"} and len(ran) > 1
        assert password not in done.stdout + done.stderr


@pytest.mark.postgres
def test_an_owners_credentials_are_refused_and_named(tmp_path: Path) -> None:
    url = base_url()
    done = run_step(tmp_path, REAL, timeout=120, ENVIRONMENT="test", DATABASE_URL=url)
    assert done.returncode == batch.UNSAFE_ROLE, done.stderr[-2000:]
    ((level, text),) = shown(done)
    assert level == "error" and text.startswith(EXPLANATIONS[batch.UNSAFE_ROLE])


def test_a_worker_that_cannot_start_is_not_blamed_on_a_task_alone(tmp_path: Path) -> None:
    """Python's own exit code for a crash is 1 as well."""
    done = run_step(tmp_path, REAL, timeout=60, WORKER_LEASE_SECONDS="not a number")
    assert done.returncode == 1 and "Traceback" in done.stderr
    ((_, text),) = shown(done)
    assert "the worker stopped with an error: see the log above" in text


def test_the_workflow_never_migrates() -> None:
    text = WORKFLOW.read_text()
    (job,) = yaml.safe_load(text)["jobs"].values()
    for step in job["steps"]:
        assert not re.search(r"alembic|\brelease\b", step.get("run", "")), step.get("name")
    assert "DATABASE_DIRECT_URL" not in text  # the migration credentials

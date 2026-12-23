"""Operations layer against mocks: alert deduplication, website monitoring,
the heartbeat, backup isolation, limits and retention, and workflow safeguards.
No real Telegram, GitHub or heartbeat endpoint is contacted."""

from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import yaml

from screed_api import backup_drill, heartbeat, ops_alert
from screed_api.release import FAILED, OK, monitor

ROOT = Path(__file__).resolve().parents[3]
T = datetime(2026, 12, 20, 12, tzinfo=UTC)


# -- Telegram operations alerts ----------------------------------------------------------------


def test_alerts_are_sent_once_reminded_and_recovered() -> None:
    d1 = ops_alert.decide(None, "failing", ["worker_runs_missing"], T)
    assert d1.send and d1.kind == "alert" and "worker_runs_missing" in d1.text
    # Same problem an hour later: no duplicate.
    d2 = ops_alert.decide(d1.state, "failing", ["worker_runs_missing"], T + timedelta(hours=1))
    assert not d2.send
    # Still failing after the reminder interval: one reminder.
    d3 = ops_alert.decide(d2.state, "failing", ["worker_runs_missing"], T + timedelta(hours=7))
    assert d3.send and d3.kind == "reminder" and "still" in d3.text
    # A different problem set is a new alert at once.
    d4 = ops_alert.decide(
        d3.state, "failing", ["worker_runs_missing", "notification_backlog"], T + timedelta(hours=8)
    )
    assert d4.send and d4.kind == "alert"
    # Recovery is announced once; healthy runs afterwards stay quiet.
    d5 = ops_alert.decide(d4.state, "ok", [], T + timedelta(hours=9))
    assert d5.send and d5.kind == "recovered"
    assert not ops_alert.decide(d5.state, "ok", [], T + timedelta(hours=10)).send
    assert not ops_alert.decide(None, "ok", [], T).send


def test_alert_text_carries_codes_only_and_escapes_html() -> None:
    text = ops_alert.decide(None, "degraded", ["<b>x</b>"], T).text
    assert "&lt;b&gt;x&lt;/b&gt;" in text and "://" not in text


def test_a_failed_send_is_retried_next_run(tmp_path: Path) -> None:
    state = tmp_path / "state.json"

    def broken(_text: str) -> None:
        raise httpx.ConnectError("down")

    with pytest.raises(httpx.ConnectError):
        ops_alert.notify("failing", ["api_unreachable"], state, send=broken, now=T)
    assert not state.exists()  # not advanced: the next run sends again
    sent: list[str] = []
    ops_alert.notify("failing", ["api_unreachable"], state, send=sent.append, now=T)
    ops_alert.notify("failing", ["api_unreachable"], state, send=sent.append, now=T)
    assert len(sent) == 1


def test_no_telegram_configuration_means_no_sender(monkeypatch) -> None:
    for name in ("TELEGRAM_OPS_BOT_TOKEN", "TELEGRAM_BOT_TOKEN", "TELEGRAM_OPS_CHAT_ID"):
        monkeypatch.delenv(name, raising=False)
    assert ops_alert.telegram_sender() is None


# -- monitor: website availability ---------------------------------------------------------------


def handler(web_status: int):  # noqa: ANN201
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health/live":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/v1/admin/health":
            return httpx.Response(200, json={"status": "ok", "reasons": []})
        if request.url.path == "/v1/admin/telegram/webhook":
            return httpx.Response(
                200, json={"state": "ok", "url": "https://api.example/v1/telegram/webhook"}
            )
        if request.url.path == "/healthz":
            return httpx.Response(web_status)
        return httpx.Response(404)

    return respond


def test_monitor_reports_an_unreachable_website() -> None:
    client = httpx.Client(transport=httpx.MockTransport(handler(503)))
    code, summary = monitor(
        "https://api.example", "t" * 40, web="https://web.example", wait=0, client=client
    )
    assert code == FAILED and "web_unreachable" in summary["reasons"]
    client = httpx.Client(transport=httpx.MockTransport(handler(200)))
    code, summary = monitor(
        "https://api.example", "t" * 40, web="https://web.example", wait=0, client=client
    )
    assert code == OK and summary["reasons"] == []


# -- backups: isolation, limits, privacy, retention -------------------------------------------------


@pytest.mark.parametrize(
    ("target", "refused"),
    [
        ("postgresql://u:p@127.0.0.1:5432/restore_check", None),
        ("postgresql+psycopg://u:p@localhost/restore_check", None),
        ("postgresql://o:p@ep-prod-123.eu-central-1.aws.neon.tech/restore_check", "this machine"),
        ("postgresql://o:p@localhost.evil.example/restore_check", "this machine"),
        ("postgresql://o:p@localhost/restore_check?host=ep-prod-123.neon.tech", "this machine"),
        ("postgresql://o:p@localhost/screed", "named restore_check"),
        ("postgresql:///restore_check", "this machine"),
    ],
)
def test_drills_restore_only_into_the_runners_own_database(
    target: str, refused: str | None
) -> None:
    if refused is None:
        backup_drill.assert_isolated(target)
        return
    with pytest.raises(backup_drill.DrillError, match=refused):
        backup_drill.assert_isolated(target)


def test_a_refused_drill_still_destroys_its_key(tmp_path: Path) -> None:
    key = tmp_path / "drill.key"
    key.write_text("k")
    with pytest.raises(backup_drill.DrillError, match="isolation"):
        backup_drill.drill(tmp_path, key, "postgresql://o:p@db.example/restore_check")
    assert not key.exists()


def test_pooled_addresses_are_refused_before_connecting() -> None:
    with pytest.raises(backup_drill.DrillError, match="direct URL"):
        backup_drill.require_safe_source("postgresql://o:p@ep-prod-123-pooler.neon.tech/screed")


def test_transfer_limits_at_their_exact_boundaries() -> None:
    limits = backup_drill.Limits(transfer_mb=100, monthly_transfer_mb=2500)
    limits.check_transfer(100, 2400)  # both exactly reached
    with pytest.raises(backup_drill.DrillError, match="SCREED_BACKUP_MAX_TRANSFER_MB"):
        limits.check_transfer(101, 0)
    with pytest.raises(backup_drill.DrillError, match="MONTHLY"):
        limits.check_transfer(100, 2401)
    # Rounded up, so a price is never below what it stands for.
    mb = backup_drill.MB
    assert backup_drill.transfer_cost_mb(0) == backup_drill.FIXED_TRANSFER_MB == 5
    assert backup_drill.transfer_cost_mb(1) == 6
    assert backup_drill.transfer_cost_mb(100 * mb) == 105 + 5
    # A daily backup of today's database (about 32 MB of rows) fits with room to grow.
    limits.check_transfer(backup_drill.transfer_cost_mb(35 * mb), 30 * 42)


@pytest.mark.parametrize("value", ["0", "-1", "9999999", "lots", "1.5"])
def test_limits_cannot_be_switched_off_by_a_setting(value: str) -> None:
    with pytest.raises(backup_drill.DrillError, match="must be a number"):
        backup_drill.Limits.from_env({"SCREED_BACKUP_MONTHLY_TRANSFER_MB": value})
    assert backup_drill.Limits.from_env({"SCREED_BACKUP_KEEP": ""}) == backup_drill.Limits()


@pytest.mark.parametrize(
    ("status", "body", "allowed"),
    [
        (200, {"private": True, "visibility": "private"}, True),
        (200, {"private": True}, True),
        (200, {"private": False, "visibility": "public"}, False),
        (200, {"private": True, "visibility": "internal"}, False),  # a whole enterprise
        (200, {}, False),
        (200, [], False),
        (403, {}, False),
        (500, {}, False),
    ],
)
def test_only_a_confirmed_private_repository_is_accepted(status: int, body, allowed: bool) -> None:  # noqa: ANN001
    transport = httpx.MockTransport(lambda _r: httpx.Response(status, json=body))
    repository = backup_drill.Repository("o/backups", "secret-token", transport=transport)
    if allowed:
        repository.require_private()
        return
    with pytest.raises(backup_drill.DrillError) as caught:
        repository.require_private()
    assert "secret-token" not in str(caught.value)


def test_an_unreachable_github_stops_the_backup() -> None:
    def down(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route to api.github.com with secret-token")

    repository = backup_drill.Repository(
        "o/backups", "secret-token", transport=httpx.MockTransport(down)
    )
    with pytest.raises(backup_drill.DrillError) as caught:
        repository.require_private()
    assert str(caught.value) == "github repository check: ConnectError"


def github_with(
    runs: list[dict], artifacts: list[dict], totals: dict[str, int] | None = None
) -> backup_drill.Repository:
    """GitHub's two lists, in pages of 100 as it serves them."""

    def respond(request: httpx.Request) -> httpx.Response:
        key, items = (
            ("workflow_runs", runs)
            if request.url.path.endswith("/runs")
            else ("artifacts", artifacts)
        )
        page = int(request.url.params["page"])
        body = {
            "total_count": (totals or {}).get(key, len(items)),
            key: items[(page - 1) * 100 : page * 100],
        }
        return httpx.Response(200, json=body)

    return backup_drill.Repository("o/r", "t", transport=httpx.MockTransport(respond))


def a_run(run_id: int, days_ago: float = 1, attempts: int = 1, **extra: object) -> dict:
    at = (T - timedelta(days=days_ago)).isoformat()
    return {
        "id": run_id,
        "run_attempt": attempts,
        "updated_at": at,
        "conclusion": "success",
    } | extra


def a_record(run_id: int, attempt: int, mb: int | str) -> dict:
    return {"name": f"screed-transfer-{run_id}-{attempt}-{mb}", "created_at": T.isoformat()}


def spent(runs: list[dict], records: list[dict], totals: dict[str, int] | None = None) -> int:
    return github_with(runs, records, totals).spent_mb(T, (99, 1), 100)


def test_every_attempt_of_31_days_is_counted_at_its_own_price() -> None:
    assert spent([], []) == 0
    assert spent([a_run(99)], []) == 0  # this attempt itself is priced separately
    # Not at today's size: the database may have been larger then.
    assert spent([a_run(1), a_run(2), a_run(99)], [a_record(1, 1, 90), a_record(2, 1, 40)]) == 130
    # Both attempts of a repeated run, and the earlier attempts of this one.
    repeated = [a_run(1, attempts=2), a_run(99, attempts=1)]
    assert spent(repeated, [a_record(1, 1, 30), a_record(1, 2, 31)]) == 61
    assert (
        github_with([a_run(99, attempts=3)], [a_record(99, 1, 7), a_record(99, 2, 8)]).spent_mb(
            T, (99, 3), 100
        )
        == 15
    )
    # A run that failed before it reached the database says so.
    assert spent([a_run(1, conclusion="failure")], [a_record(1, 1, 0)]) == 0
    # Two records of one attempt: the higher.
    assert spent([a_run(1)], [a_record(1, 1, 5), a_record(1, 1, 60)]) == 60


def test_an_attempt_without_a_record_counts_as_the_largest_backup_allowed() -> None:
    assert spent([a_run(1, conclusion="failure")], []) == 100
    assert spent([a_run(1, conclusion=None)], []) == 100  # still running, somewhere
    assert spent([a_run(1)], [a_record(1, 1, "unknown")]) == 100
    # Larger ones happened, for example before the limit was lowered.
    assert spent([a_run(1), a_run(2)], [a_record(1, 1, 400)]) == 800
    assert spent([a_run(1, updated_at=None)], []) == 100


def test_the_window_covers_any_billing_month_and_late_repeats() -> None:
    assert spent([a_run(1, days_ago=30.9)], [a_record(1, 1, 40)]) == 40
    assert spent([a_run(1, days_ago=31.1)], [a_record(1, 1, 40)]) == 0
    seen: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.params.get("created", ""))
        return httpx.Response(200, json={})

    repository = backup_drill.Repository("o/r", "t", transport=httpx.MockTransport(respond))
    repository.spent_mb(T, (99, 1), 100)
    # Asked for by creation date, but a run may be repeated 30 days after that.
    assert seen[-1] == f">={T - timedelta(days=62):%Y-%m-%d}"
    # Switched off is free; switched off only for the repeat is not.
    assert spent([a_run(1, conclusion="skipped")], []) == 0
    assert spent([a_run(1, conclusion="skipped", attempts=2)], []) == 200


def test_an_incomplete_list_stops_the_backup_instead_of_counting_too_little() -> None:
    many = [a_run(i) for i in range(101, 251)]
    assert spent(many, [a_record(i, 1, 1) for i in range(101, 251)]) == 150  # two pages
    for key in ("workflow_runs", "artifacts"):
        with pytest.raises(backup_drill.DrillError, match="incomplete list"):
            spent(many, [], {key: 1200})  # GitHub lists at most 1,000 runs per question


def test_concurrent_attempts_are_never_counted_as_free() -> None:
    """Two runs that start together: neither has a record yet, so each sees the other at
    the full price, and the last 100 MB of the limit cannot be spent twice."""
    limits = backup_drill.Limits()
    before = [a_run(i) for i in range(1, 24)]  # 23 x 100 MB
    records = [a_record(i, 1, 100) for i in range(1, 24)]
    both = [*before, a_run(98, conclusion=None), a_run(99, conclusion=None)]
    for me in ((98, 1), (99, 1)):
        total = github_with(both, records).spent_mb(T, me, limits.transfer_mb)
        assert total == 2400
        limits.check_transfer(100, total)
        with pytest.raises(backup_drill.DrillError, match="MONTHLY"):
            limits.check_transfer(100, total + 1)


def test_a_private_key_in_the_public_setting_is_refused_without_repeating_it() -> None:
    with pytest.raises(backup_drill.DrillError) as caught:
        backup_drill.owner_recipients("age1abc AGE-SECRET-KEY-1VERYSECRET")
    assert "PRIVATE" in str(caught.value) and "VERYSECRET" not in str(caught.value)
    for bad in ("", "not-a-key", "age1ABC", "age1abc;rm"):
        with pytest.raises(backup_drill.DrillError, match="age1"):
            backup_drill.owner_recipients(bad)
    assert backup_drill.owner_recipients(" age1abc\nage1def ") == ["age1abc", "age1def"]


def test_unknown_errors_are_named_but_never_quoted(monkeypatch, capsys, tmp_path: Path) -> None:
    monkeypatch.setenv("RESTORE_CHECK_URL", "postgresql://u:p@localhost/restore_check")

    def explode(*_args: object) -> None:
        raise ValueError("row: ada@example.com")

    monkeypatch.setattr(backup_drill, "drill", explode)
    assert backup_drill.main(["drill", str(tmp_path), "--drill-key", str(tmp_path / "k")]) == 1
    captured = capsys.readouterr()
    assert "unexpected ValueError" in captured.err and "ada@" not in captured.out + captured.err


def backup_artifact(age_days: float, mb: float = 8, **extra: object) -> dict:
    return {
        "id": int(age_days * 10),
        "name": f"screed-backup-{int(age_days * 10)}-1",
        "created_at": (T - timedelta(days=age_days)).isoformat(),
        "size_in_bytes": int(mb * backup_drill.MB),
        **extra,
    }


def proof(artifact: dict) -> dict:
    return {
        "id": 10_000 + artifact["id"],
        "name": artifact["name"].replace("backup", "verified"),
        "created_at": artifact["created_at"],
    }


def kept_ages(verified: list[dict], unverified: list[dict] = ()) -> list[float]:  # type: ignore[assignment]
    artifacts = [*verified, *unverified, *(proof(v) for v in verified)]
    doomed = {a["id"] for a in backup_drill.to_delete(artifacts, backup_drill.Limits(), T)}
    assert all(d < 10_000 for d in doomed)  # backups only
    return sorted(a["id"] / 10 for a in [*verified, *unverified] if a["id"] not in doomed)


def test_retention_by_count_age_and_size_never_removes_the_newest_verified() -> None:
    a = backup_artifact
    assert kept_ages([a(i) for i in range(20)]) == list(range(14))
    assert kept_ages([a(i * 10) for i in range(6)]) == [0, 10, 20, 30]
    assert kept_ages([a(i, mb=90) for i in range(6)]) == [0, 1, 2]  # 270 MB of 300
    assert kept_ages([a(100, mb=400)]) == [100]  # old and too big, but the only one


def test_failed_restores_never_cost_a_verified_backup() -> None:
    a = backup_artifact
    # Two weeks of failures, then a success: all of it stays, the old verified ones too.
    verified = [a(0), *(a(i) for i in range(15, 28))]
    failures = [a(i) for i in range(1, 15)]
    assert kept_ages(verified, failures) == list(range(28))
    # Short of room, the unverified go first, the oldest first.
    assert kept_ages([a(0, mb=90), a(9, mb=90)], [a(i, mb=60) for i in (1, 2, 3)]) == [0, 1, 2, 9]
    # Nothing verified, or no proof of it: nothing is deleted, however old or large.
    assert kept_ages([], [a(i * 10, mb=90) for i in range(9)]) == [i * 10 for i in range(9)]
    # A stored backup newer than the newest verified one is still being looked at.
    assert kept_ages([a(2, mb=290)], [a(1, mb=90)]) == [1, 2]


def test_prune_deletes_only_backups() -> None:
    seen: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.method} {request.url.path}")
        if request.method == "GET":
            artifacts = [
                backup_artifact(0),
                proof(backup_artifact(0)),
                backup_artifact(40),
                proof(backup_artifact(40)),
                a_record(400, 1, 42) | {"id": 7},
                backup_artifact(50, expired=True),
                {**backup_artifact(60), "name": "something-else"},
            ]
            return httpx.Response(200, json={"artifacts": artifacts})
        return httpx.Response(204)

    repository = backup_drill.Repository("o/r", "t", transport=httpx.MockTransport(respond))
    result = backup_drill.prune(repository, backup_drill.Limits(), now=T)
    assert result == {"ok": True, "deleted": 1, "kept": 1}
    assert [c for c in seen if c.startswith("DELETE")] == [
        "DELETE /repos/o/r/actions/artifacts/400"
    ]


# -- heartbeat (dead man's switch) -----------------------------------------------------------------

PING = "https://hc-ping.example/3f1c-secret-uuid"


def test_heartbeat_signals_success_and_failure_and_retries() -> None:
    seen: list[str] = []
    answers = [503, httpx.ConnectError("x"), 200, 200]

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer)

    transport = httpx.MockTransport(respond)
    assert heartbeat.send(PING, True, transport=transport, sleep=lambda _s: None)
    assert heartbeat.send(PING, False, transport=transport, sleep=lambda _s: None)
    assert seen == ["/3f1c-secret-uuid"] * 3 + ["/3f1c-secret-uuid/fail"]


@pytest.mark.parametrize("url", ["", "http://hc-ping.example/x", "nonsense"])
def test_an_unusable_heartbeat_address_is_a_failure(url: str) -> None:
    transport = httpx.MockTransport(lambda _r: httpx.Response(200))
    assert not heartbeat.send(url, True, transport=transport, sleep=lambda _s: None)


def test_a_dead_heartbeat_service_is_a_failure_and_its_address_is_not_printed(capsys) -> None:
    transport = httpx.MockTransport(lambda _r: httpx.Response(404))
    assert not heartbeat.send(PING, True, transport=transport, sleep=lambda _s: None)
    captured = capsys.readouterr()
    assert "secret-uuid" not in captured.out + captured.err


# -- workflow safeguards ---------------------------------------------------------------------------


def workflow(name: str) -> dict:
    data = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text())
    data["on"] = data.pop(True, data.get("on"))
    return data


@pytest.mark.parametrize(
    ("name", "environment", "enable"),
    [
        ("worker.yml", "production-worker", "SCREED_WORKER_ENABLED"),
        ("monitor.yml", "production-monitor", "SCREED_MONITOR_ENABLED"),
    ],
)
def test_scheduled_workflows_are_main_only_opt_in_and_never_on_pull_requests(
    name: str, environment: str, enable: str
) -> None:
    flow = workflow(name)
    assert set(flow["on"]) == {"schedule", "workflow_dispatch"}
    (job,) = flow["jobs"].values()
    assert job["environment"] == environment
    assert (
        f"vars.{enable} == 'true'" in job["if"] and "github.ref == 'refs/heads/main'" in job["if"]
    )
    assert job["timeout-minutes"] <= 45
    assert flow["permissions"]["contents"] == "read"
    for step in job["steps"]:
        assert "${{" not in step.get("run", ""), f"{name}: {step.get('name')}"
    if name != "monitor.yml":
        assert flow["concurrency"]["cancel-in-progress"] is False


def test_worker_uses_the_restricted_role_and_a_bounded_batch() -> None:
    (job,) = workflow("worker.yml")["jobs"].values()
    step = next(s for s in job["steps"] if s.get("name") == "Run due tasks (bounded)")
    assert step["env"]["DATABASE_URL"] == "${{ secrets.WORKER_DATABASE_URL }}"
    assert "DIRECT" not in json.dumps(step["env"])  # never the owner/migration URL
    assert step["env"]["OPS_WORKER_MODE"] == "scheduled"
    assert "screed-worker batch --max-seconds" in step["run"]
    assert "--allow-owner-role" not in step["run"]
    seconds = int(step["run"].split("--max-seconds")[1].split()[0])
    assert seconds < job["timeout-minutes"] * 60


TEMPLATE = ROOT / "ops" / "backup-repository" / ".github" / "workflows" / "backup.yml"


def test_the_public_repository_has_no_backup_workflow() -> None:
    for path in (ROOT / ".github" / "workflows").glob("*.y*ml"):
        text = path.read_text()
        assert "BACKUP_DATABASE_URL: ${{ secrets" not in text, path.name
        if path.name != "ci.yml":  # CI proves the refusal and backs up synthetic data
            assert "backup_drill" not in text and "screed_api.recovery" not in text, path.name


def template() -> dict:
    return yaml.safe_load(TEMPLATE.read_text())


def template_step(name: str) -> dict:
    steps = [s for job in template()["jobs"].values() for s in job["steps"]]
    (step,) = [s for s in steps if s["name"].startswith(name)]
    return step


def run_step(step: dict, tmp_path: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """The step's own script, in the shell GitHub uses."""
    files = {n: str(tmp_path / n) for n in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY")}
    return subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        env={"PATH": os.environ["PATH"], "RUNNER_TEMP": str(tmp_path), **files, **env},
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )


def test_the_backup_job_stores_before_it_checks_and_cannot_delete() -> None:
    flow = template()
    assert set(flow[True]) == {"schedule", "workflow_dispatch"}
    assert flow["concurrency"]["cancel-in-progress"] is False
    assert flow["permissions"] == {}
    backup, retention, report = (flow["jobs"][n] for n in ("backup", "retention", "report"))
    steps = backup["steps"]
    names = [s["name"] for s in steps]

    def position(start: str) -> int:
        (index,) = [i for i, n in enumerate(names) if n.startswith(start)]
        return index

    order = [
        "Settings are complete and the tool is pinned",
        "Get SCREED's backup tool",
        "The pinned commit is part of SCREED's main",
        "Create the encrypted backup",
        "Store it",
        "Download what was stored",
        "Restore it here",
        "Mark the stored backup as verified",
        "Delete this run's key",
        "Record what this attempt transferred",
    ]
    assert [position(n) for n in order] == sorted(position(n) for n in order)
    # Nothing goes on after a failure except cleaning up and the record.
    conditional = {s["name"]: s["if"] for s in steps if "if" in s}
    assert conditional == {
        "Delete this run's key": "always()",
        "Record what this attempt transferred": "always()",
    }
    assert "continue-on-error" not in TEMPLATE.read_text()

    # The job whose restore can fail is not able to delete; the one that can needs its pass.
    assert backup["permissions"] == {"contents": "read", "actions": "read"}
    assert retention["permissions"] == {"contents": "read", "actions": "write"}
    assert retention["needs"] == "backup" and "if" not in retention
    assert "prune" not in json.dumps(backup) and "prune" in json.dumps(retention)
    assert report["needs"] == ["backup", "retention"] and report["if"].startswith("always()")

    stored = steps[position("Store it")]["with"]
    assert stored["path"] == "${{ runner.temp }}/backup/*.age"  # encrypted files only
    for step in steps:
        if "upload-artifact" in step.get("uses", ""):
            assert step["with"]["retention-days"] == backup_drill.Limits().max_age_days
            assert step["with"]["path"].endswith(("/backup/*.age", "/record.txt"))
    # Production's address reaches the one step that reads it, and never the restore.
    holders = [s["name"] for s in steps if "secrets.BACKUP_DATABASE_URL }}" in json.dumps(s)]
    assert holders == ["Create the encrypted backup"]
    assert "BACKUP_DATABASE_URL" not in json.dumps([retention, report])
    drill = steps[position("Restore it here")]
    backup_drill.assert_isolated(drill["env"]["RESTORE_CHECK_URL"])
    assert "secrets." not in json.dumps(drill) and "github.token" not in json.dumps(drill)
    for job in flow["jobs"].values():
        for step in job["steps"]:
            assert "${{" not in step.get("run", ""), step["name"]


def test_everything_the_backup_runs_is_pinned() -> None:
    flow = template()
    for path in (TEMPLATE, ROOT / ".github" / "workflows" / "monitor.yml"):
        for line in path.read_text().splitlines():
            if "uses:" in line:
                assert re.search(r"uses: actions/[\w/-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+$", line), (
                    line
                )
    assert re.search(
        r"@sha256:[0-9a-f]{64}$", flow["jobs"]["backup"]["services"]["postgres"]["image"]
    )
    # The tool: no default, and every checkout uses the value the first step approved.
    text = TEMPLATE.read_text()
    assert "|| 'main'" not in text and text.count("vars.SCREED_TOOL_REF") == 1
    refs = [
        s["with"]["ref"]
        for job in flow["jobs"].values()
        for s in job["steps"]
        if "actions/checkout" in s.get("uses", "")
    ]
    assert refs == ["${{ steps.pin.outputs.tool }}", "${{ needs.backup.outputs.tool }}"]
    # The packages: exact files, in the versions the API is tested with.
    for line in text.splitlines():
        if "pip install" in line:
            assert (
                "--require-hashes --only-binary :all: -r apps/api/requirements.backup.lock" in line
            )
    api = ROOT / "apps" / "api"
    tested = set((api / "requirements.lock").read_text().lower().replace("_", "-").split())
    locked = (api / "requirements.backup.lock").read_text()
    pins = re.findall(r"^([a-z][\w.-]*==\S+) \\$", locked, re.M)
    assert len(pins) >= 15 and set(pins) <= tested
    assert locked.count("--hash=sha256:") >= len(pins)


SHA = "195fa0924b31238f6b00b6309fde32f873479a11"
SETTINGS = {
    "SCREED_TOOL_REF": SHA,
    "BACKUP_AGE_RECIPIENTS": "age1abc",
    "HAS_DATABASE_URL": "true",
    "HAS_HEARTBEAT_URL": "true",
}


@pytest.mark.parametrize(
    ("change", "named"),
    [
        ({}, None),
        *(
            ({"SCREED_TOOL_REF": bad}, "SCREED_TOOL_REF")
            for bad in (
                "",
                "main",
                "v1.2.3",
                "refs/heads/main",
                SHA[:12],
                SHA.upper(),
                SHA + "0",
                f"{SHA}\nmain",
                f" {SHA}",
                "g" * 40,
            )
        ),
        ({"BACKUP_AGE_RECIPIENTS": ""}, "BACKUP_AGE_RECIPIENTS"),
        ({"HAS_DATABASE_URL": "false"}, "BACKUP_DATABASE_URL"),
        ({"HAS_HEARTBEAT_URL": "false"}, "BACKUP_HEARTBEAT_URL"),
    ],
)
def test_a_missing_setting_or_unpinned_tool_stops_the_run_first(
    tmp_path: Path, change: dict, named: str | None
) -> None:
    step = template_step("Settings are complete")
    done = run_step(step, tmp_path, SETTINGS | change)
    output = tmp_path / "GITHUB_OUTPUT"
    if named is None:
        assert done.returncode == 0 and output.read_text() == f"tool={SHA}\n"
        return
    assert done.returncode == 1 and named in done.stdout and "::error::" in done.stdout
    assert not output.exists()  # so there is nothing to check out
    assert template()["jobs"]["backup"]["steps"][0] == step  # before anything else


def test_a_pinned_commit_must_be_on_the_main_branch(tmp_path: Path) -> None:
    """GitHub serves a fork's commits under the original's name too."""
    repo = tmp_path / "repo"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", str(repo)]

    def commit(message: str) -> str:
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", message], check=True)
        return subprocess.run(
            [*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True
        ).stdout.strip()

    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    reviewed, latest = commit("reviewed"), commit("latest")
    subprocess.run([*git, "update-ref", "refs/remotes/origin/main", latest], check=True)
    foreign = commit("only on a fork or another branch")
    step = template_step("The pinned commit is part")

    def check(head: str, pinned: str) -> subprocess.CompletedProcess[str]:
        subprocess.run([*git, "checkout", "-q", head], check=True)
        return run_step(step, repo, {"PINNED": pinned})

    assert check(reviewed, reviewed).returncode == 0
    assert check(latest, latest).returncode == 0
    assert "not on SCREED's main" in check(foreign, foreign).stdout
    assert "not the pinned commit" in check(latest, reviewed).stdout


@pytest.mark.parametrize(
    ("backup", "retention", "accepted", "path", "code"),
    [
        ("success", "success", True, "/secret-uuid", 0),
        ("failure", "skipped", True, "/secret-uuid/fail", 0),
        ("cancelled", "skipped", True, "/secret-uuid/fail", 0),
        ("success", "failure", True, "/secret-uuid/fail", 0),
        ("success", "cancelled", True, "/secret-uuid/fail", 0),
        ("success", "success", False, "/secret-uuid", 1),  # an unheard report fails the run
    ],
)
def test_the_report_says_success_only_when_everything_passed(
    tmp_path: Path, backup: str, retention: str, accepted: bool, path: str, code: int
) -> None:
    curl = tmp_path / "curl"
    curl.write_text(
        '#!/bin/bash\necho "${@: -1}" > "$RUNNER_TEMP/asked"\n'
        f'echo "curl: cannot reach ${{@: -1}}" >&2\nexit {0 if accepted else 22}\n'
    )
    curl.chmod(0o755)
    done = run_step(
        template_step("Report"),
        tmp_path,
        {
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "HEARTBEAT_URL": "https://hc-ping.example/secret-uuid/",
            "BACKUP": backup,
            "RETENTION": retention,
        },
    )
    assert done.returncode == code
    assert (tmp_path / "asked").read_text().strip() == f"https://hc-ping.example{path}"
    summary = (tmp_path / "GITHUB_STEP_SUMMARY").read_text()
    assert "secret-uuid" not in done.stdout + done.stderr + summary


def monitor_step(name: str) -> dict:
    (job,) = workflow("monitor.yml")["jobs"].values()
    return next(s for s in job["steps"] if s.get("name") == name)


@pytest.mark.parametrize(
    "missing",
    [
        None,
        "SCREED_API_URL",
        "SCREED_WEB_URL",
        "TELEGRAM_OPS_CHAT_ID",
        "SCREED_ADMIN_TOKEN",
        "TELEGRAM_OPS_BOT_TOKEN",
        "MONITOR_HEARTBEAT_URL",
    ],
)
def test_the_monitor_refuses_to_run_with_a_setting_missing(missing: str | None) -> None:
    step = monitor_step("Every setting is present")
    env = {name: "https://value.example" for name in step["env"]}
    if missing:
        env[missing] = ""
    done = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        env={"PATH": os.environ["PATH"], **env},
        capture_output=True,
        text=True,
    )
    assert done.returncode == (1 if missing else 0)
    assert ("::error::" in done.stdout) == bool(missing) and (missing or "") in done.stdout
    assert "value.example" not in done.stdout


def test_the_monitor_checks_the_website_alerts_and_reports_to_the_heartbeat() -> None:
    run = monitor_step("Check production health")["run"]
    for option in ("--web", "--fail-on-degraded", "--alert-state", "--heartbeat"):
        assert option in run


def test_deploy_is_main_only_and_checks_schema_compatibility() -> None:
    (job,) = workflow("deploy.yml")["jobs"].values()
    assert job["if"] == "github.ref == 'refs/heads/main'"
    preflight = next(s for s in job["steps"] if s.get("id") == "preflight")["run"]
    assert "unexpected schema state" in preflight

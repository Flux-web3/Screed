"""Operations layer against mocks: alert deduplication, website monitoring,
the heartbeat, backup isolation, limits and retention, and workflow safeguards.
No real Telegram, GitHub or heartbeat endpoint is contacted."""

from __future__ import annotations

import json
import os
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


def test_transfer_limits_count_every_run_of_the_month() -> None:
    limits = backup_drill.Limits(transfer_mb=100, monthly_transfer_mb=2500)
    size = 32 * backup_drill.MB
    limits.check_transfer(size, 31)  # a daily backup fits
    limits.check_transfer(size, 78)
    with pytest.raises(backup_drill.DrillError, match="MONTHLY"):
        limits.check_transfer(size, 79)
    with pytest.raises(backup_drill.DrillError, match="SCREED_BACKUP_MAX_TRANSFER_MB"):
        limits.check_transfer(101 * backup_drill.MB, 1)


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


def test_run_count_includes_retries_but_not_skipped_runs() -> None:
    pages = {
        "1": [{"run_attempt": 1, "conclusion": "success"}] * 98
        + [
            {"run_attempt": 3, "conclusion": "failure"},
            {"run_attempt": 1, "conclusion": "skipped"},
        ],
        "2": [{"run_attempt": 1, "conclusion": None}],
    }

    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"workflow_runs": pages[request.url.params["page"]]})

    repository = backup_drill.Repository("o/r", "t", transport=httpx.MockTransport(respond))
    assert repository.runs_since(T) == 98 + 3 + 1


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
        "name": f"screed-backup-{age_days}",
        "created_at": (T - timedelta(days=age_days)).isoformat(),
        "size_in_bytes": int(mb * backup_drill.MB),
        **extra,
    }


def test_retention_by_count_age_and_size_never_removes_the_newest() -> None:
    limits = backup_drill.Limits()

    def kept(backups: list[dict], limits: backup_drill.Limits = limits) -> int:
        doomed = backup_drill.to_delete(backups, limits, T)
        assert max(backups, key=lambda b: b["created_at"]) not in doomed
        return len(backups) - len(doomed)

    assert kept([backup_artifact(i) for i in range(20)]) == 14
    assert kept([backup_artifact(i * 10) for i in range(6)]) == 4  # 0, 10, 20 and 30 days
    assert kept([backup_artifact(i, mb=90) for i in range(6)]) == 3  # 270 MB of 300
    assert kept([backup_artifact(100, mb=400)]) == 1  # old and too big, but the only one


def test_prune_deletes_only_backups() -> None:
    seen: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.method} {request.url.path}")
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "artifacts": [
                        backup_artifact(0),
                        backup_artifact(40),
                        backup_artifact(50, expired=True),
                        {**backup_artifact(60), "name": "something-else"},
                    ]
                },
            )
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
def test_an_unusable_heartbeat_address_is_a_failure(url: str, monkeypatch, capsys) -> None:
    monkeypatch.setenv("HEARTBEAT_URL", url)
    assert heartbeat.main(["ok"]) == 1
    assert "not delivered" in capsys.readouterr().err


def test_a_dead_heartbeat_service_is_reported_without_its_address(capsys, monkeypatch) -> None:
    transport = httpx.MockTransport(lambda _r: httpx.Response(404))
    assert not heartbeat.send(PING, True, transport=transport, sleep=lambda _s: None)
    monkeypatch.setenv("HEARTBEAT_URL", PING)
    monkeypatch.setattr(heartbeat, "send", lambda *_a: False)
    assert heartbeat.main(["ok"]) == 1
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


def test_the_backup_template_stores_before_it_checks_and_prunes_last() -> None:
    flow = yaml.safe_load(TEMPLATE.read_text())
    assert set(flow[True]) == {"schedule", "workflow_dispatch"}
    assert flow["permissions"] == {"contents": "read", "actions": "write"}
    assert flow["concurrency"]["cancel-in-progress"] is False
    (job,) = flow["jobs"].values()
    steps = job["steps"]

    def position(marker: str) -> int:
        (index,) = [
            i for i, s in enumerate(steps) if marker in s.get("run", "") + s.get("uses", "")
        ]
        return index

    order = [
        "backup_drill create",
        "actions/upload-artifact",
        "actions/download-artifact",
        "backup_drill drill",
        "backup_drill prune",
        "heartbeat ok",
        "/fail",
    ]
    assert [position(m) for m in order] == sorted(position(m) for m in order)
    assert not any("continue-on-error" in s for s in steps)

    upload = steps[position("actions/upload-artifact")]["with"]
    assert upload["path"] == "${{ runner.temp }}/backup/*.age"  # encrypted files only
    assert upload["retention-days"] == backup_drill.Limits().max_age_days
    # Production's address reaches the one step that reads it, and never the restore.
    holders = [i for i, s in enumerate(steps) if "BACKUP_DATABASE_URL" in json.dumps(s)]
    assert holders == [position("backup_drill create")]
    drill = steps[position("backup_drill drill")]
    backup_drill.assert_isolated(drill["env"]["RESTORE_CHECK_URL"])
    assert "secrets." not in json.dumps(drill)
    assert steps[position("/fail")]["if"] == "failure() || cancelled()"
    for step in steps:
        assert "${{" not in step.get("run", ""), step.get("name")
    assert "NEON" not in TEMPLATE.read_text().upper().replace("NEON BRANCH OR NEON API KEY", "")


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

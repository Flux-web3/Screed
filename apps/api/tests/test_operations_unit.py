"""Operations layer against mocks: alert deduplication, website monitoring,
the Neon drill client, restore isolation, retention and workflow safeguards.
No real Telegram, Neon, GitHub or Render endpoint is contacted."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import yaml

from screed_api import backup_drill, ops_alert
from screed_api.release import FAILED, OK, monitor

ROOT = Path(__file__).resolve().parents[3]
T = datetime(2026, 12, 20, 12, tzinfo=UTC)
PROD = "postgresql://owner:secret@ep-prod-123.eu-central-1.aws.neon.tech/neondb"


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


# -- restore drill: Neon client, isolation, cleanup ------------------------------------------------


class Recorder:
    def __init__(self, responses: dict[str, list[int]] | None = None, uri: str = "") -> None:
        self.calls: list[tuple[str, str, dict]] = []
        self.responses = responses or {}
        self.uri = uri

    def __call__(self, request: httpx.Request) -> httpx.Response:
        key = f"{request.method} {request.url.path.rsplit('/', 1)[-1]}"
        self.calls.append((request.method, request.url.path, dict(request.headers)))
        queued = self.responses.get(key)
        if queued:
            return httpx.Response(queued.pop(0), json={})
        if key == "POST branches":
            name = json.loads(request.content)["branch"]["name"]
            return httpx.Response(
                201,
                json={
                    "branch": {"id": "br-1", "name": name},
                    "roles": [{"name": "neondb_owner", "protected": False}],
                },
            )
        if key == "GET connection_uri":
            return httpx.Response(200, json={"uri": self.uri})
        if key == "GET branches":
            return httpx.Response(
                200,
                json={
                    "branches": [
                        {"id": "br-main", "name": "main"},
                        {"id": "br-old", "name": "restore-drill-20261219034100"},
                        {"id": "br-pre", "name": "pre-deploy-abc"},
                    ]
                },
            )
        return httpx.Response(200, json={})


def neon(recorder: Recorder) -> backup_drill.NeonClient:
    return backup_drill.NeonClient(
        "neon-secret-key", "proj", transport=httpx.MockTransport(recorder), sleep=lambda _s: None
    )


DRILL = "postgresql://neondb_owner:pw@ep-drill-9.eu-central-1.aws.neon.tech/restore_check"


def test_drill_restores_into_a_new_branch_and_always_deletes_it(tmp_path: Path) -> None:
    rec = Recorder(uri=DRILL)
    restored: list[str] = []
    report = backup_drill.run_drill(
        neon(rec),
        tmp_path / "x.dump",
        tmp_path / "x.manifest.json",
        PROD,
        restore=lambda _d, url: restored.append(url),
        verify=lambda _u, _m: {"ok": True, "matches_backup": True, "differences": []},
    )
    assert report["ok"] and report["branch_deleted"] and restored == [DRILL]
    assert [c[0] for c in rec.calls] == ["POST", "POST", "GET", "DELETE"]
    # The verification failure path still deletes the branch.
    rec = Recorder(uri=DRILL)
    with pytest.raises(backup_drill.DrillError, match="does not match"):
        backup_drill.run_drill(
            neon(rec),
            tmp_path / "x.dump",
            tmp_path / "m",
            PROD,
            restore=lambda *_: None,
            verify=lambda *_: {"ok": False, "differences": ["jobs: 3 != 2"]},
        )
    assert rec.calls[-1][0] == "DELETE"


@pytest.mark.parametrize(
    "target",
    [
        PROD.replace("/neondb", "/restore_check"),  # production endpoint
        PROD.replace("ep-prod-123", "ep-prod-123-pooler").replace("/neondb", "/restore_check"),
        DRILL.replace("/restore_check", "/neondb"),  # wrong database name
    ],
)
def test_isolation_refuses_production_targets(tmp_path: Path, target: str) -> None:
    rec = Recorder(uri=target)
    restored: list[str] = []
    with pytest.raises(backup_drill.DrillError, match="isolation"):
        backup_drill.run_drill(
            neon(rec),
            tmp_path / "x.dump",
            tmp_path / "m",
            PROD,
            restore=lambda _d, url: restored.append(url),
            verify=lambda *_: {"ok": True},
        )
    assert restored == [] and rec.calls[-1][0] == "DELETE"


def test_neon_retries_busy_and_server_errors_and_hides_the_key() -> None:
    rec = Recorder({"POST branches": [423, 503]}, uri=DRILL)
    branch, owner = neon(rec).create_branch("restore-drill-x")
    assert branch.id == "br-1" and owner == "neondb_owner"
    assert sum(1 for c in rec.calls if c[0] == "POST") == 3
    rec = Recorder({"POST branches": [403]})
    with pytest.raises(backup_drill.DrillError) as caught:
        neon(rec).create_branch("restore-drill-x")
    assert "403" in str(caught.value) and "neon-secret-key" not in str(caught.value)


def test_only_leftover_drill_branches_are_cleaned_up() -> None:
    branches = neon(Recorder()).list_branches()
    assert [b.name for b in backup_drill.stale_drill_branches(branches)] == [
        "restore-drill-20261219034100"
    ]


def test_encryption_requires_age_public_keys(tmp_path: Path) -> None:
    with pytest.raises(backup_drill.DrillError, match="age1"):
        backup_drill.encrypt(tmp_path / "x.dump", ["not-a-key"])


def test_integrity_detects_missing_tables_and_checksum_changes(tmp_path: Path) -> None:
    dump = tmp_path / "x.dump"
    dump.write_bytes(b"data")
    manifest = {"fingerprint": {"tables": {"jobs": {}, "users": {}}}, "sha256": "0" * 64}
    problems = backup_drill.check_integrity(dump, manifest, ["jobs"])
    assert any("users" in p for p in problems) and "checksum mismatch" in problems


# -- retention -----------------------------------------------------------------------------------


def test_retention_keeps_the_newest_and_drops_the_old() -> None:
    artifacts = [
        {"id": i, "name": f"screed-backup-{i}", "created_at": (T - timedelta(days=i)).isoformat()}
        for i in range(20)
    ] + [
        {"id": 99, "name": "playwright-report", "created_at": (T - timedelta(days=90)).isoformat()}
    ]
    doomed = backup_drill.to_delete(artifacts, keep=14, max_age_days=35, now=T)
    assert sorted(a["id"] for a in doomed) == list(range(14, 20))
    doomed = backup_drill.to_delete(artifacts, keep=30, max_age_days=10, now=T)
    assert sorted(a["id"] for a in doomed) == list(range(11, 20))  # older than 10 days


def test_prune_deletes_through_the_github_api() -> None:
    seen: list[str] = []

    def github(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.method} {request.url.path}")
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "artifacts": [
                        {"id": 1, "name": "screed-backup-1", "created_at": T.isoformat()},
                        {
                            "id": 2,
                            "name": "screed-backup-2",
                            "created_at": (T - timedelta(days=1)).isoformat(),
                        },
                    ]
                },
            )
        return httpx.Response(204)

    result = backup_drill.prune(
        "o/r", "tok", keep=1, max_age_days=35, transport=httpx.MockTransport(github), now=T
    )
    assert result == {"deleted": ["screed-backup-2"], "kept": 1}
    assert "DELETE /repos/o/r/actions/artifacts/2" in seen


# -- workflow safeguards ---------------------------------------------------------------------------


def workflow(name: str) -> dict:
    data = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text())
    data["on"] = data.pop(True, data.get("on"))
    return data


@pytest.mark.parametrize(
    ("name", "environment", "enable"),
    [
        ("worker.yml", "production-worker", "SCREED_WORKER_ENABLED"),
        ("backup.yml", "production-backup", "SCREED_BACKUP_ENABLED"),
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


def test_backup_uploads_only_encrypted_files_and_enforces_retention() -> None:
    (job,) = workflow("backup.yml")["jobs"].values()
    upload = next(
        s for s in job["steps"] if s.get("uses", "").startswith("actions/upload-artifact")
    )
    paths = upload["with"]["path"]
    assert "*.age" in paths and "*.manifest.json" in paths and ".dump\n" not in paths + "\n"
    assert upload["with"]["retention-days"] <= 35
    names = [s.get("name") for s in job["steps"]]
    assert names.index("Enforce retention") > names.index("Upload the encrypted backup")
    run = next(s for s in job["steps"] if "backup_drill backup" in s.get("run", ""))["run"]
    assert "--drill" in run and "! ls" in run


def test_deploy_is_main_only_and_checks_schema_compatibility() -> None:
    (job,) = workflow("deploy.yml")["jobs"].values()
    assert job["if"] == "github.ref == 'refs/heads/main'"
    preflight = next(s for s in job["steps"] if s.get("id") == "preflight")["run"]
    assert "unexpected schema state" in preflight

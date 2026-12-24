"""Deployment configuration checks: the Vercel project files and .env.example.

These validate the hosting configuration without contacting Vercel: no secret
is committed, Git pushes never deploy production (only the gated workflow
does), both projects run in Frankfurt next to Neon, every variable the
operator sets is one the code actually reads, and the production values pass
the API's own startup guard once the secret placeholders are filled in.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from screed_api.config import Settings
from screed_api.main import create_app

REPO = Path(__file__).resolve().parents[3]
API_DIR = REPO / "apps" / "api"
WEB_DIR = REPO / "apps" / "web"
API_VERCEL = json.loads((API_DIR / "vercel.json").read_text())
WEB_VERCEL = json.loads((WEB_DIR / "vercel.json").read_text())
WEB_ROOT = WEB_DIR / "src"
SECRET_NAME = re.compile(r"(TOKEN|SECRET|_PASSWORD$|DATABASE_URL|DATABASE_DIRECT_URL|_KEY$)")

#: What the operator sets on the Vercel API project (docs/PRODUCTION_LAUNCH.md).
API_PRODUCTION_VARS = {
    "ENVIRONMENT": "production",
    "LOG_FORMAT": "json",
    "DATABASE_URL": None,
    "APP_BASE_URL": None,
    "CORS_ALLOWED_ORIGINS": "[]",
    "API_TRUST_PROXY_HEADERS": "true",
    "API_CLIENT_IP_RELAY_SECRET": None,
    "RATE_LIMIT_BACKEND": "postgres",
    "RATE_LIMIT_HASH_SECRET": None,
    "ADMIN_API_TOKEN": None,
    "EMAIL_BACKEND": "none",
    "INGESTION_ALLOW_FIXTURE_SOURCES": "false",
    "WORKER_SCHEDULE_FIXTURE_SOURCES": "false",
    "AUTH_REQUIRE_VERIFIED_EMAIL": "false",
}
#: What the operator sets on the Vercel website project.
WEB_PRODUCTION_VARS = {
    "NEXT_PUBLIC_SITE_URL",
    "SCREED_API_URL",
    "SCREED_CLIENT_IP_RELAY_SECRET",
    "SCREED_COOKIE_SECURE",
    "SCREED_TRUST_PROXY_HEADERS",
    "SCREED_PASSWORD_MIN_LENGTH",
}


def env_example_keys() -> set[str]:
    keys = set()
    for line in (REPO / ".env.example").read_text().splitlines():
        match = re.match(r"^#?\s*([A-Z][A-Z0-9_]+)=", line)
        if match:
            keys.add(match.group(1))
    return keys


def web_env_names() -> set[str]:
    names = set()
    for path in WEB_ROOT.rglob("*.ts*"):
        names.update(re.findall(r"\benv\.([A-Z][A-Z0-9_]+)", path.read_text()))
    return names


def test_render_is_gone() -> None:
    assert not (REPO / "render.yaml").exists()


@pytest.mark.parametrize("config", [API_VERCEL, WEB_VERCEL], ids=["api", "web"])
def test_vercel_projects_run_in_frankfurt_and_never_deploy_from_git(config) -> None:
    # Owner-chosen region (G-7), next to the Neon database in eu-central-1.
    assert config["regions"] == ["fra1"]
    # Only the gated deploy workflow ships production (G-1). The API never
    # builds from Git; the website keeps pull-request previews but never
    # deploys main by itself.
    enabled = config["git"]["deploymentEnabled"]
    # Listing a branch may only switch its deployments off, never on.
    assert enabled is False or (enabled["main"] is False and not any(enabled.values()))


def test_no_secret_value_is_committed() -> None:
    for path in (API_DIR / "vercel.json", WEB_DIR / "vercel.json"):
        data = json.loads(path.read_text())
        assert "env" not in data and "build" not in data, f"{path}: set values in Vercel"
        assert not SECRET_NAME.search(path.read_text()), path


def test_api_entrypoint_serves_the_real_app() -> None:
    function = API_VERCEL["functions"]["index.py"]
    assert "tests/**" in function["excludeFiles"]
    # No rewrite: Vercel's FastAPI preset sends every path to the app as-is. A
    # rewrite to /index.py made FastAPI see "/index.py" for every request (404).
    assert "rewrites" not in API_VERCEL and "routes" not in API_VERCEL
    source = (API_DIR / "index.py").read_text()
    assert "from screed_api.main import app" in source
    assert "alembic" not in source, "migrations are a separate reviewed step"
    client = TestClient(create_app(Settings(_env_file=None, database_url=None)))
    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code in (200, 503)  # the route exists


def test_api_variables_exist_in_settings_and_env_example() -> None:
    fields = {name.upper() for name in Settings.model_fields}
    documented = env_example_keys()
    for key in API_PRODUCTION_VARS:
        assert key in fields, f"{key} is not a Settings field"
        assert key in documented, f"{key} is missing from .env.example"


def test_web_variables_are_read_by_the_web_app_and_documented() -> None:
    used = web_env_names()
    documented = env_example_keys()
    for key in WEB_PRODUCTION_VARS:
        assert key in used, f"{key} is not read by apps/web"
        assert key in documented, f"{key} is missing from .env.example"


def test_every_setting_in_env_example_is_read_by_some_service() -> None:
    fields = {name.upper() for name in Settings.model_fields}
    unknown = env_example_keys() - fields - web_env_names() - {"API_BASE_URL"}
    assert unknown == set(), f".env.example names variables nothing reads: {sorted(unknown)}"


def test_declared_production_values_pass_the_startup_guard(monkeypatch) -> None:
    placeholders = {
        "DATABASE_URL": "postgresql+psycopg://user:pass@db.neon.example/screed?sslmode=require",
        "APP_BASE_URL": "https://screed.example",
        "ADMIN_API_TOKEN": "a" * 48,
        "RATE_LIMIT_HASH_SECRET": "h" * 48,
        "API_CLIENT_IP_RELAY_SECRET": "r" * 48,
    }
    values = {key: value or placeholders[key] for key, value in API_PRODUCTION_VARS.items()}
    for key in [k for k in os.environ if k.upper() in values]:
        monkeypatch.delenv(key)
    for key, value in values.items():
        monkeypatch.setenv(key, value)  # parsed exactly as Vercel's environment is
    config = Settings(_env_file=None)
    assert config.environment == "production"
    assert config.production_problems() == []


def test_web_health_check_never_calls_the_api() -> None:
    """The deploy polls /healthz; a page that fetches from the API (such as "/")
    would keep the API and Neon awake and fail whenever the API does."""
    route = (WEB_DIR / "src/app/healthz/route.ts").read_text()
    assert "fetch(" not in route and "@/lib/api" not in route


def test_api_installs_exactly_the_locked_dependencies() -> None:
    def pins(path: Path) -> list[str]:
        lines = path.read_text().splitlines()
        return [line for line in lines if line and not line.startswith("#")]

    lock = pins(API_DIR / "requirements.lock")
    assert lock and all("==" in line for line in lock), "every runtime dependency is pinned"
    # Vercel installs from requirements.txt: it must be the lock, line for line.
    assert pins(API_DIR / "requirements.txt") == lock
    names = {line.split("==")[0].lower().replace("_", "-") for line in lock}
    for required in ("fastapi", "sqlalchemy", "alembic", "psycopg", "uvicorn", "httpx"):
        assert required in names
    assert (API_DIR / ".python-version").read_text().strip() == "3.12"


WORKFLOWS = REPO / ".github" / "workflows"


def workflow(name: str) -> dict[str, Any]:
    data = yaml.safe_load((WORKFLOWS / name).read_text())
    # PyYAML reads the bare key `on` as the boolean True.
    data["on"] = data.pop(True, data.get("on"))
    return data


def ci_job_names() -> list[str]:
    return [job["name"] for job in workflow("ci.yml")["jobs"].values()]


def test_deploy_is_manual_gated_and_ordered() -> None:
    deploy = workflow("deploy.yml")
    assert set(deploy["on"]) == {"workflow_dispatch"}, "deploy must never run on push/schedule"
    assert deploy["permissions"] == {"contents": "read", "checks": "read"}
    assert deploy["concurrency"]["cancel-in-progress"] is False
    (job,) = deploy["jobs"].values()
    assert job["environment"] == "production"
    names = [step["name"] for step in job["steps"]]
    order = [
        "Confirmation and configuration are present",
        "Commit is on main and every required CI job passed on it",
        "Preflight (database reachable, migration state known)",
        "Apply migrations (after the named restore point)",
        "Deploy the API and wait until it serves this commit",
        "Deploy the website and wait until it serves this commit",
        "Post-deploy verification",
    ]
    assert [n for n in names if n in order] == order
    steps = {step["name"]: step for step in job["steps"]}
    # No step may swallow a failure and carry on.
    assert not any(step.get("continue-on-error") for step in job["steps"])
    gate = steps["Commit is on main and every required CI job passed on it"]["run"]
    for ci_job in ci_job_names():
        assert f'"{ci_job}"' in gate, f"deploy does not require CI job {ci_job!r}"
    assert '[ "$conclusion" = "success" ]' in gate
    migrate = steps["Apply migrations (after the named restore point)"]
    assert "--restore-point" in migrate["run"]
    # Only a rollback onto a newer (additive) schema skips the migration step.
    assert migrate["if"] == "steps.preflight.outputs.state != 'ahead'"
    assert all(
        "if" not in step
        for step in job["steps"]
        if step is not migrate and step["name"] != "What to do if this failed"
    )
    verification = steps["Post-deploy verification"]["run"]
    assert "--expect-commit" in verification and "--rollback" in verification
    assert '"deploy production"' in steps["Confirmation and configuration are present"]["run"]


def test_website_deploy_is_gated_and_cannot_touch_the_api_or_the_database() -> None:
    full, website = workflow("deploy.yml"), workflow("deploy-website.yml")
    assert set(website["on"]) == {"workflow_dispatch"}, "deploy must never run on push/schedule"
    assert website["permissions"] == {"contents": "read", "checks": "read"}
    # One group, so a full deploy and a website deploy never overlap.
    assert website["concurrency"] == full["concurrency"]
    (job,), (full_job,) = website["jobs"].values(), full["jobs"].values()
    assert job["environment"] == "production"
    assert job["if"] == full_job["if"] == "github.ref == 'refs/heads/main'"
    names = [step["name"] for step in job["steps"]]
    order = [
        "Confirmation and configuration are present",
        "Commit is on main and every required CI job passed on it",
        "Check out the commit",
        "The running API is healthy and is this commit's API",
        "Deploy the website and wait until it serves this commit",
        "Post-deploy verification",
    ]
    assert [n for n in names if n in order] == order
    steps = {step["name"]: step for step in job["steps"]}
    full_steps = {step["name"]: step for step in full_job["steps"]}
    # The same gate and the same website deploy as the full release.
    for name in (order[1], order[4]):
        assert steps[name] == full_steps[name], name
    assert not any(step.get("continue-on-error") for step in job["steps"])
    assert [step["name"] for step in job["steps"] if "if" in step] == ["What to do if this failed"]
    same_api = steps[order[3]]["run"]
    assert 'git diff --quiet "$serving" "$COMMIT" -- apps/api' in same_api
    assert steps["Check out the commit"]["with"]["fetch-depth"] == 0
    # No database access, no migration and no way to name the API project.
    text = (WORKFLOWS / "deploy-website.yml").read_text()
    for forbidden in ("DATABASE", "release migrate", "VERCEL_PROJECT_ID_API"):
        assert forbidden not in text, forbidden
    assert text.count("vercel deploy") == 1


@pytest.mark.parametrize(
    "name",
    [
        "deploy.yml",
        "deploy-website.yml",
        "monitor.yml",
        "worker.yml",
        "../../ops/backup-repository/.github/workflows/backup.yml",
    ],
)
def test_workflow_inputs_and_secrets_never_reach_a_script_directly(name: str) -> None:
    # Inputs, variables and secrets go through env, so a crafted input cannot
    # inject shell and a secret never appears in a command line.
    for job in workflow(name)["jobs"].values():
        for step in job["steps"]:
            assert "${{" not in step.get("run", ""), f"{name}: {step.get('name')}"


def test_monitor_is_free_and_off_until_the_owner_enables_it() -> None:
    monitor = workflow("monitor.yml")
    assert set(monitor["on"]) == {"schedule", "workflow_dispatch"}
    (job,) = monitor["jobs"].values()
    assert job["if"] == "vars.SCREED_MONITOR_ENABLED == 'true' && github.ref == 'refs/heads/main'"
    run = " ".join(step.get("run", "") for step in job["steps"])
    assert "screed_api.release monitor" in run and "--fail-on-degraded" in run
    check = next(step for step in job["steps"] if step.get("name") == "Check production health")
    assert "SCREED_ADMIN_TOKEN" in str(check["env"]) and "--alert-state" in check["run"]
    # The deploy environment has required reviewers; the hourly monitor must not
    # share it, or every scheduled run waits for a manual approval.
    assert job["environment"] == "production-monitor"
    assert workflow("deploy.yml")["jobs"]["deploy"]["environment"] == "production"


def test_telegram_operator_workflow_is_gated_and_uses_the_existing_tool() -> None:
    path = Path(__file__).resolve().parents[3] / ".github/workflows/telegram.yml"
    text = path.read_text()
    flow = yaml.safe_load(text)
    triggers = flow.get("on", flow.get(True))
    assert list(triggers) == ["workflow_dispatch"]
    job = flow["jobs"]["operate"]
    assert job["environment"] == "production"
    assert job["if"] == "github.ref == 'refs/heads/main'"
    assert "python -m screed_api.telegram.cli" in text and "change production bot" in text
    # Secrets reach the tool only through the environment, never a command line.
    secret_lines = [line.strip() for line in text.splitlines() if "secrets." in line]
    assert secret_lines == 2 * [  # the check of the settings, and the tool; not the installer
        "TELEGRAM_BOT_TOKEN: ${{ secrets.TELEGRAM_BOT_TOKEN }}",
        "TELEGRAM_WEBHOOK_SECRET: ${{ secrets.TELEGRAM_WEBHOOK_SECRET }}",
    ]


def test_worker_sends_no_alerts_and_deletes_no_jobs_until_switched_on() -> None:
    (job,) = workflow("worker.yml")["jobs"].values()
    env = next(step["env"] for step in job["steps"] if "TELEGRAM_BOT_TOKEN" in step.get("env", {}))
    # A token stored in the environment is not enough: the owner's switch passes it on.
    assert env["TELEGRAM_BOT_TOKEN"] == (
        "${{ vars.SCREED_ALERTS_ENABLED == 'true' && secrets.TELEGRAM_BOT_TOKEN || '' }}"
    )
    assert env["JOB_RETENTION_ENABLED"] == "${{ vars.SCREED_JOB_RETENTION_ENABLED == 'true' }}"
    assert "TELEGRAM_WEBHOOK_SECRET" not in env

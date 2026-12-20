"""Deployment configuration checks (Batch 7): render.yaml and .env.example.

These validate the prepared Blueprint without contacting Render: secrets are
never committed, only free instance types are declared, every variable is one
the code actually reads, and the declared production values pass the API's own
startup guard once the secret placeholders are filled in.
"""

from __future__ import annotations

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
BLUEPRINT = yaml.safe_load((REPO / "render.yaml").read_text())
SERVICES = {service["name"]: service for service in BLUEPRINT["services"]}
SECRET_NAME = re.compile(r"(TOKEN|SECRET|_PASSWORD$|DATABASE_URL|DATABASE_DIRECT_URL|_KEY$)")
PLATFORM_VARS = {"PYTHON_VERSION", "NODE_VERSION", "NEXT_TELEMETRY_DISABLED", "PORT"}
WEB_ROOT = REPO / "apps" / "web" / "src"


def env_vars(name: str) -> list[dict[str, Any]]:
    return SERVICES[name]["envVars"]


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


def test_blueprint_declares_only_free_web_services() -> None:
    assert set(SERVICES) == {"screed-api", "screed-web"}
    for service in SERVICES.values():
        assert service["type"] == "web", "workers and cron jobs are paid on Render"
        assert service["plan"] == "free"
        # Only the gated deploy workflow deploys (G-1). Render documents
        # `autoDeploy` as deprecated; `autoDeployTrigger` replaces it, and a new
        # service with neither field auto-deploys on every commit. The value
        # must be the string "off": an unquoted YAML `off` parses as a boolean.
        assert service.get("autoDeployTrigger") == "off", "deploys must be triggered deliberately"
        assert "autoDeploy" not in service, "use autoDeployTrigger, not the deprecated autoDeploy"
        # Region is permanent once a service exists; omitted, Render uses oregon.
        assert service.get("region") == "frankfurt", "owner-chosen region (G-7)"
    assert "databases" not in BLUEPRINT, "PostgreSQL is Neon, not a Render database"


@pytest.mark.parametrize("name", ["screed-api", "screed-web"])
def test_no_secret_value_is_committed(name: str) -> None:
    for var in env_vars(name):
        assert set(var) <= {"key", "value", "sync", "generateValue"}, var
        if SECRET_NAME.search(var["key"]):
            assert "value" not in var, f"{var['key']} must use sync: false or generateValue"
            assert var.get("sync") is False or var.get("generateValue") is True


def test_api_variables_exist_in_settings_and_env_example() -> None:
    fields = {name.upper() for name in Settings.model_fields}
    documented = env_example_keys()
    for var in env_vars("screed-api"):
        key = var["key"]
        if key in PLATFORM_VARS:
            continue
        assert key in fields, f"{key} is not a Settings field"
        assert key in documented, f"{key} is missing from .env.example"


def test_web_variables_are_read_by_the_web_app_and_documented() -> None:
    used = web_env_names()
    documented = env_example_keys()
    for var in env_vars("screed-web"):
        key = var["key"]
        if key in PLATFORM_VARS:
            continue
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
    values: dict[str, Any] = {}
    for var in env_vars("screed-api"):
        key = var["key"]
        if key in PLATFORM_VARS:
            continue
        value = var.get("value", placeholders.get(key))
        assert value is not None, f"no placeholder for {key}"
        values[key] = value
    for key in [k for k in os.environ if k.upper() in values]:
        monkeypatch.delenv(key)
    for key, value in values.items():
        monkeypatch.setenv(key, str(value))  # parsed exactly as Render's environment is
    config = Settings(_env_file=None)
    assert config.environment == "production"
    assert config.production_problems() == []


def test_commands_and_health_paths_point_at_real_code() -> None:
    api = SERVICES["screed-api"]
    assert "screed_api.main:app" in api["startCommand"]
    assert "$PORT" in api["startCommand"]
    assert "alembic" not in api["startCommand"], "migrations are a separate reviewed step"
    assert api["healthCheckPath"] == "/health/live"
    client = TestClient(create_app(Settings(_env_file=None, database_url=None)))
    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code in (200, 503)  # the route exists
    web = SERVICES["screed-web"]
    assert "$PORT" in web["startCommand"] and "next start" in web["startCommand"]


def test_web_health_check_never_calls_the_api() -> None:
    """Render polls the health path continuously; a page that fetches from the API
    (such as "/") would keep the API and Neon awake and fail when the API sleeps."""
    web = SERVICES["screed-web"]
    assert web["healthCheckPath"] == "/healthz"
    route = (REPO / "apps/web/src/app/healthz/route.ts").read_text()
    assert "fetch(" not in route and "@/lib/api" not in route


def test_api_build_installs_exactly_the_locked_dependencies() -> None:
    build = SERVICES["screed-api"]["buildCommand"]
    assert "pip install -r requirements.lock" in build
    assert "--no-deps ." in build and "pip check" in build
    lock = (REPO / "apps/api/requirements.lock").read_text().splitlines()
    pins = [line for line in lock if line and not line.startswith("#")]
    assert pins and all("==" in line for line in pins), "every runtime dependency is pinned"
    names = {line.split("==")[0].lower().replace("_", "-") for line in pins}
    for required in ("fastapi", "sqlalchemy", "alembic", "psycopg", "uvicorn", "httpx"):
        assert required in names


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


@pytest.mark.parametrize("name", ["deploy.yml", "monitor.yml", "worker.yml", "backup.yml"])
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

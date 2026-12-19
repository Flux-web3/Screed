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
        assert service["autoDeploy"] is False, "deploys must be triggered deliberately"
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

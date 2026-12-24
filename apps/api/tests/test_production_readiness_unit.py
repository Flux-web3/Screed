"""Batch 7 unit tests: production configuration guards, secret redaction,
request ids, error responses, email backends and capability reporting."""

from __future__ import annotations

import json
import logging
import smtplib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from starlette.requests import Request

from screed_api.api.ratelimit import client_ip
from screed_api.auth.mailer import (
    EmailDeliveryError,
    FileMailer,
    MemoryMailer,
    NullMailer,
    OutboundEmail,
    SmtpMailer,
    build_mailer,
    delivery_mode,
    dispatch,
    render,
)
from screed_api.config import Settings, UnsafeProductionConfig, require_safe_production
from screed_api.logging_config import JsonFormatter, RedactingTextFormatter, redact
from screed_api.main import create_app
from screed_api.observability import REQUEST_ID_HEADER, RequestIdFilter, accept_request_id
from screed_api.ratelimit import MemoryRateLimiter, estimate, key_hash, wait_seconds, window_start

SECRET_32 = "x" * 40


def settings(**values: Any) -> Settings:
    return Settings(_env_file=None, **values)


def production(**values: Any) -> Settings:
    base: dict[str, Any] = {
        "environment": "production",
        "database_url": "postgresql+psycopg://u:p@db.example/screed",
        "app_base_url": "https://screed.example",
        "rate_limit_hash_secret": SECRET_32,
        "log_format": "json",
    }
    base.update(values)
    return settings(**base)


# --- production configuration ---------------------------------------------------------


def test_safe_production_configuration_passes() -> None:
    assert production().production_problems() == []
    require_safe_production(production())
    assert settings(environment="local").production_problems() == []


def test_only_the_process_that_receives_webhooks_needs_the_webhook_secret() -> None:
    config = production(telegram_bot_token="123:abc")
    assert any("TELEGRAM_WEBHOOK_SECRET" in p for p in config.production_problems())
    with pytest.raises(UnsafeProductionConfig):
        require_safe_production(config)
    require_safe_production(config, serves_webhook=False)  # the worker only sends
    unsafe = production(telegram_bot_token="123:abc", database_url=None)
    with pytest.raises(UnsafeProductionConfig):
        require_safe_production(unsafe, serves_webhook=False)


@pytest.mark.parametrize(
    ("override", "fragment"),
    [
        ({"database_url": None}, "DATABASE_URL"),
        ({"app_base_url": "http://screed.example"}, "APP_BASE_URL"),
        ({"cors_allowed_origins": ["*"]}, "CORS_ALLOWED_ORIGINS"),
        ({"cors_allowed_origins": ["http://screed.example"]}, "CORS_ALLOWED_ORIGINS"),
        ({"admin_api_token": "short"}, "ADMIN_API_TOKEN"),
        ({"telegram_bot_token": "123:abc"}, "TELEGRAM_WEBHOOK_SECRET"),
        (
            {"telegram_bot_token": "123:abc", "telegram_webhook_secret": "short"},
            "TELEGRAM_WEBHOOK_SECRET",
        ),
        ({"ingestion_allow_fixture_sources": True}, "INGESTION_ALLOW_FIXTURE_SOURCES"),
        ({"rate_limit_backend": "memory"}, "RATE_LIMIT_BACKEND"),
        ({"rate_limit_hash_secret": None}, "RATE_LIMIT_HASH_SECRET"),
        ({"api_rate_limit_per_minute": 0}, "API_RATE_LIMIT_PER_MINUTE"),
        ({"auth_rate_limit_per_minute": 0}, "AUTH_RATE_LIMIT_PER_MINUTE"),
        ({"email_backend": "file"}, "EMAIL_BACKEND"),
        ({"email_backend": "memory"}, "EMAIL_BACKEND"),
        ({"email_backend": "smtp"}, "EMAIL_SMTP_HOST"),
        ({"auth_require_verified_email": True}, "AUTH_REQUIRE_VERIFIED_EMAIL"),
        ({"log_format": "text"}, "LOG_FORMAT"),
        ({"api_client_ip_relay_secret": "short"}, "API_CLIENT_IP_RELAY_SECRET"),
    ],
)
def test_unsafe_production_settings_are_named_without_values(
    override: dict[str, Any], fragment: str
) -> None:
    config = production(**override)
    problems = config.production_problems()
    assert any(fragment in problem for problem in problems), problems
    with pytest.raises(UnsafeProductionConfig) as caught:
        require_safe_production(config)
    for secret in ("u:p@", SECRET_32, "123:abc", "short"):
        assert secret not in str(caught.value)


def test_deployed_entry_point_refuses_unsafe_production(monkeypatch) -> None:
    from screed_api import config as config_module

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    config_module.get_settings.cache_clear()
    try:
        with pytest.raises(UnsafeProductionConfig):
            create_app()
    finally:
        config_module.get_settings.cache_clear()


def test_worker_and_ingest_cli_refuse_unsafe_production(monkeypatch) -> None:
    from screed_api import config as config_module
    from screed_api.ingestion import cli as ingest_cli
    from screed_api.worker import cli as worker_cli

    monkeypatch.setenv("ENVIRONMENT", "production")
    config_module.get_settings.cache_clear()
    try:
        with pytest.raises(UnsafeProductionConfig):
            worker_cli.main(["once"])
        with pytest.raises(UnsafeProductionConfig):
            ingest_cli.main(["list"])
    finally:
        config_module.get_settings.cache_clear()


# --- secret redaction ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "secret"),
    [
        (
            "calling https://api.telegram.org/bot123456:AAAbbbCCCdddEEEfffGGG_hhh/sendMessage",
            "AAAbbb",
        ),
        ("session scr_s_abcdefghijklmnopqrstuvwxyz0123", "abcdefghijklmnop"),
        ("reset scr_t_ZYXWVUTSRQPONMLKJIHGFEDCBA9876", "ZYXWVUTS"),
        ("db postgresql://screed:s3cr3t-pass@ep-x.neon.tech/db", "s3cr3t-pass"),
        ("GET /auth/reset-password?token=abc123def456 failed", "abc123def456"),
        ("GET /v1/api/jobs/za/search/1?app_id=1&app_key=k3yk3yk3y", "k3yk3yk3y"),
    ],
)
def test_redaction_removes_secrets(raw: str, secret: str) -> None:
    assert secret not in redact(raw)


def test_formatters_redact_extras_and_tracebacks() -> None:
    try:
        raise RuntimeError("boom scr_s_abcdefghijklmnopqrstuvwxyz0123")
    except RuntimeError:
        import sys

        exc_info = sys.exc_info()
    record = logging.LogRecord("t", logging.ERROR, __file__, 1, "failed", (), exc_info)
    record.url = "postgresql://u:hunter2hunter2@host/db"
    for formatter in (JsonFormatter(), RedactingTextFormatter("%(message)s")):
        RequestIdFilter().filter(record)
        line = formatter.format(record)
        assert "abcdefghijklmnop" not in line
        if isinstance(formatter, JsonFormatter):
            assert "hunter2hunter2" not in line and json.loads(line)["request_id"] is None


# --- request ids and errors -------------------------------------------------------------------


def app_with_failure() -> TestClient:
    app = create_app(settings(environment="test", api_rate_limit_per_minute=0))
    router = APIRouter()

    @router.get("/v1/boom")
    def boom() -> None:
        raise RuntimeError("internal detail: table users column password_hash")

    app.include_router(router)
    return TestClient(app, raise_server_exceptions=False)


def test_request_id_is_generated_or_propagated() -> None:
    client = app_with_failure()
    generated = client.get("/health/live").headers[REQUEST_ID_HEADER]
    assert len(generated) == 32
    echoed = client.get("/health/live", headers={REQUEST_ID_HEADER: "web-req-12345"})
    assert echoed.headers[REQUEST_ID_HEADER] == "web-req-12345"
    hostile = client.get("/health/live", headers={REQUEST_ID_HEADER: "x\r\ninjected: 1" + "a" * 70})
    assert hostile.headers[REQUEST_ID_HEADER] != "x"
    assert accept_request_id("short") != "short"


def test_unhandled_errors_hide_internals_but_carry_request_id(caplog) -> None:
    caplog.set_level(logging.ERROR)
    caplog.handler.addFilter(RequestIdFilter())  # as the application's own log handler has
    response = app_with_failure().get("/v1/boom", headers={REQUEST_ID_HEADER: "trace-abcdef12"})
    assert response.status_code == 500
    body = response.json()
    assert body == {
        "detail": "Internal server error",
        "code": "internal_error",
        "request_id": "trace-abcdef12",
    }
    assert "password_hash" not in response.text
    assert response.headers[REQUEST_ID_HEADER] == "trace-abcdef12"
    logged = [r for r in caplog.records if r.getMessage() == "unhandled error"]
    assert logged and logged[0].request_id == "trace-abcdef12"


def test_readiness_reports_unavailable_database_without_details() -> None:
    app = create_app(settings(environment="test", api_rate_limit_per_minute=0))
    # A database nobody listens on (connection refused), whatever DATABASE_URL says.
    engine = create_engine(
        "postgresql+psycopg://screed:pw@127.0.0.1:9/none", connect_args={"connect_timeout": 2}
    )
    app.state.session_factory = sessionmaker(engine)
    client = TestClient(app)
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"] == {
        "database": "unavailable",
        "migrations": "unknown",
        "configuration": "ok",
    }
    assert client.get("/health/live").status_code == 200  # liveness never needs the DB


# --- email ---------------------------------------------------------------------------------------


MESSAGE = OutboundEmail(
    "password_reset", "ada@example.com", {"url": "https://screed.example/r?token=scr_t_secret"}
)


def test_backends_and_delivery_modes() -> None:
    assert isinstance(build_mailer(settings()), NullMailer)
    assert delivery_mode(build_mailer(settings())) == "unavailable"
    assert delivery_mode(build_mailer(settings(email_backend="memory"))) == "development"
    assert delivery_mode(build_mailer(settings(email_backend="file"))) == "development"
    smtp = settings(email_backend="smtp", email_smtp_host="smtp.example", email_from="a@x.example")
    assert delivery_mode(build_mailer(smtp)) == "available"
    assert smtp.email_delivery_available
    with pytest.raises(ValueError):
        SmtpMailer(settings(email_backend="smtp"))


def test_null_mailer_reports_unavailable_and_never_logs_tokens(caplog) -> None:
    caplog.set_level(logging.DEBUG)
    assert dispatch(NullMailer(), [MESSAGE]) == ["unavailable"]
    logged = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert "scr_t_secret" not in logged and "ada@example.com" not in logged


def test_memory_and_file_mailers(tmp_path: Path) -> None:
    memory = MemoryMailer()
    assert dispatch(memory, [MESSAGE]) == ["sent"]
    assert memory.messages == [MESSAGE]
    files = FileMailer(tmp_path, "screed@localhost")
    dispatch(files, [MESSAGE])
    [eml] = list(tmp_path.glob("*-password_reset.eml"))
    assert "Reset your SCREED password" in eml.read_text()


def test_every_message_kind_renders_plain_text() -> None:
    for kind, data in (
        ("email_verification", {"url": "https://s.example/v?token=t"}),
        ("password_reset", {"url": "https://s.example/r?token=t"}),
        ("account_exists", {"reset_url": "https://s.example/auth/reset-password"}),
        ("password_changed", {}),
    ):
        email = render(OutboundEmail(kind, "a@b.example", data), "SCREED <no-reply@s.example>")
        assert email["Subject"] and email.get_content_type() == "text/plain"
    with pytest.raises(EmailDeliveryError):
        render(OutboundEmail("marketing", "a@b.example"), "x@y.example")


class FakeSmtp:
    instances: list[FakeSmtp] = []

    def __init__(self, host: str, port: int, **kwargs: Any) -> None:
        self.host, self.port, self.kwargs = host, port, kwargs
        self.calls: list[str] = []
        self.fail: Exception | None = None
        FakeSmtp.instances.append(self)

    def __enter__(self) -> FakeSmtp:
        return self

    def __exit__(self, *args: object) -> None:
        self.calls.append("quit")

    def starttls(self, context: Any) -> None:
        assert context is not None
        self.calls.append("starttls")

    def login(self, user: str, password: str) -> None:
        self.calls.append(f"login:{user}")

    def send_message(self, message: Any) -> None:
        if FakeSmtp.fail:
            raise FakeSmtp.fail
        self.calls.append(f"send:{message['To']}")


def smtp_settings(**values: Any) -> Settings:
    return settings(
        email_backend="smtp",
        email_smtp_host="smtp.example",
        email_from="SCREED <no-reply@screed.example>",
        email_smtp_username="mailer",
        email_smtp_password="smtp-password-value",
        **values,
    )


def test_smtp_mailer_requires_tls_and_authenticates() -> None:
    FakeSmtp.instances.clear()
    FakeSmtp.fail = None
    SmtpMailer(smtp_settings(), factory=FakeSmtp).send(MESSAGE)
    [smtp] = FakeSmtp.instances
    assert (smtp.host, smtp.port) == ("smtp.example", 587)
    assert smtp.calls == ["starttls", "login:mailer", "send:ada@example.com", "quit"]
    FakeSmtp.instances.clear()
    SmtpMailer(
        smtp_settings(email_smtp_security="tls", email_smtp_port=465), factory=FakeSmtp
    ).send(MESSAGE)
    assert "starttls" not in FakeSmtp.instances[0].calls
    assert "context" in FakeSmtp.instances[0].kwargs


def test_smtp_failure_is_logged_without_secrets_and_does_not_raise(caplog) -> None:
    caplog.set_level(logging.DEBUG)
    FakeSmtp.fail = smtplib.SMTPRecipientsRefused(
        {"ada@example.com": (550, b"smtp-password-value")}
    )
    try:
        outcomes = dispatch(SmtpMailer(smtp_settings(), factory=FakeSmtp), [MESSAGE])
    finally:
        FakeSmtp.fail = None
    assert outcomes == ["failed"]
    logged = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert "SMTPRecipientsRefused" in logged
    for secret in ("smtp-password-value", "scr_t_secret", "ada@example.com"):
        assert secret not in logged
    assert "example.com" in logged  # recipient domain only


def test_capabilities_and_messages_never_claim_unconfigured_email() -> None:
    client = TestClient(create_app(settings(environment="test", api_rate_limit_per_minute=0)))
    assert client.get("/v1/capabilities").json() == {
        "email_delivery": "unavailable",
        "telegram_bot": False,
        "telegram_bot_username": None,
    }


# --- rate-limit maths --------------------------------------------------------------------------


def test_sliding_window_maths() -> None:
    now = datetime(2026, 12, 19, 12, 0, 30, tzinfo=UTC)
    start = window_start(now, 60)
    assert start == datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    # Half the previous window still counts.
    assert estimate(current=4, previous=10, started=start, now=now, period_seconds=60) == 9
    assert wait_seconds(5, 6, 0, start, now, 60) == 30
    assert wait_seconds(10, 4, 10, start, now, 60) >= 1
    assert key_hash(b"k", "auth", "203.0.113.9") != key_hash(b"k2", "auth", "203.0.113.9")
    assert "203.0.113.9" not in key_hash(b"k", "auth", "203.0.113.9")


def test_memory_limiter_still_available_for_local_development() -> None:
    clock = [0.0]
    limiter = MemoryRateLimiter(clock=lambda: clock[0])
    assert [limiter.hit("auth", "a", 2, 60) for _ in range(3)][:2] == [0.0, 0.0]
    assert limiter.hit("auth", "a", 2, 60) > 0
    clock[0] += timedelta(minutes=1).total_seconds()
    assert limiter.hit("auth", "a", 2, 60) == 0.0


# --- client address relay (web server -> API through another proxy) -------------------


def _request(headers: dict[str, str], client: str = "10.0.0.1") -> Request:
    return Request(
        {
            "type": "http",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
            "client": (client, 1234),
        }
    )


RELAY = "r" * 40


@pytest.mark.parametrize(
    ("headers", "trust_proxy", "expected"),
    [
        # Authenticated relay names the visitor, even behind another proxy.
        (
            {"X-Screed-Relay-Secret": RELAY, "X-Screed-Client-IP": "198.51.100.7"},
            True,
            "198.51.100.7",
        ),
        (
            {"X-Screed-Relay-Secret": RELAY, "X-Screed-Client-IP": "2001:db8::1"},
            False,
            "2001:db8::1",
        ),
        # Wrong or missing secret: the claim is ignored and the normal rules apply.
        (
            {
                "X-Screed-Relay-Secret": "r" * 39 + "x",
                "X-Screed-Client-IP": "198.51.100.7",
                "X-Forwarded-For": "203.0.113.9",
            },
            True,
            "203.0.113.9",
        ),
        ({"X-Screed-Client-IP": "198.51.100.7"}, False, "10.0.0.1"),
        # Not an address: ignored.
        ({"X-Screed-Relay-Secret": RELAY, "X-Screed-Client-IP": "evil; drop"}, False, "10.0.0.1"),
    ],
)
def test_client_ip_relay_requires_the_shared_secret(
    headers: dict[str, str], trust_proxy: bool, expected: str
) -> None:
    assert client_ip(_request(headers), trust_proxy, RELAY) == expected


def test_client_ip_relay_is_off_without_a_configured_secret() -> None:
    headers = {"X-Screed-Relay-Secret": "", "X-Screed-Client-IP": "198.51.100.7"}
    assert client_ip(_request(headers), False, None) == "10.0.0.1"
    assert client_ip(_request(headers), False, "") == "10.0.0.1"

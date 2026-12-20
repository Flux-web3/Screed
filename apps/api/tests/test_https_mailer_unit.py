"""HTTPS email backends (Resend, Brevo): request shape, retries, error hygiene.
No network: httpx.MockTransport stands in for the provider."""

from __future__ import annotations

import json

import httpx
import pytest

from screed_api.auth.mailer import (
    EmailDeliveryError,
    HttpsApiMailer,
    OutboundEmail,
    build_mailer,
    delivery_mode,
)
from screed_api.config import Settings

KEY = "re_test_key_not_real_0123456789"
MESSAGE = OutboundEmail(
    "password_reset", "ada@example.com", {"url": "https://x.test/r?token=SECRET"}
)


def settings(backend: str, **extra) -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        email_backend=backend,
        email_api_key=KEY,
        email_from="SCREED <no-reply@screed.test>",
        **extra,
    )


def mailer(backend: str, handler) -> tuple[HttpsApiMailer, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request, len(seen))

    client = httpx.Client(transport=httpx.MockTransport(record))
    return HttpsApiMailer(settings(backend), client=client), seen


def test_resend_request() -> None:
    m, seen = mailer("resend", lambda r, n: httpx.Response(200, json={"id": "x"}))
    m.send(MESSAGE)
    (request,) = seen
    assert str(request.url) == "https://api.resend.com/emails"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(request.content)
    assert body["to"] == ["ada@example.com"] and body["from"] == "SCREED <no-reply@screed.test>"
    assert body["subject"] == "Reset your SCREED password" and "token=SECRET" in body["text"]


def test_brevo_request() -> None:
    m, seen = mailer("brevo", lambda r, n: httpx.Response(201, json={"messageId": "x"}))
    m.send(MESSAGE)
    (request,) = seen
    assert str(request.url) == "https://api.brevo.com/v3/smtp/email"
    assert request.headers["api-key"] == KEY
    body = json.loads(request.content)
    assert body["sender"] == {"email": "no-reply@screed.test", "name": "SCREED"}
    assert body["to"] == [{"email": "ada@example.com"}] and "textContent" in body


def test_one_retry_on_server_error_then_success() -> None:
    m, seen = mailer("resend", lambda r, n: httpx.Response(503 if n == 1 else 200))
    m.send(MESSAGE)
    assert len(seen) == 2


@pytest.mark.parametrize("status,calls", [(400, 1), (401, 1), (429, 2), (500, 2)])
def test_failures_never_leak_address_key_or_token(status: int, calls: int) -> None:
    m, seen = mailer("brevo", lambda r, n: httpx.Response(status, text="ada@example.com " + KEY))
    with pytest.raises(EmailDeliveryError) as raised:
        m.send(MESSAGE)
    text = str(raised.value)
    assert (
        f"HTTP {status}" in text and "ada@" not in text and KEY not in text and "SECRET" not in text
    )
    assert len(seen) == calls


def test_transport_errors_retry_once() -> None:
    def boom(request, n):
        raise httpx.ConnectError("dns failure for ada@example.com")

    m, seen = mailer("resend", boom)
    with pytest.raises(EmailDeliveryError, match="ConnectError") as raised:
        m.send(MESSAGE)
    assert "ada@" not in str(raised.value) and len(seen) == 2


def test_configuration() -> None:
    assert isinstance(build_mailer(settings("resend")), HttpsApiMailer)
    assert delivery_mode(build_mailer(settings("brevo"))) == "available"
    assert settings("resend").email_delivery_available
    missing = Settings(_env_file=None, environment="test", email_backend="resend")
    assert any("EMAIL_API_KEY" in p for p in missing.email_problems())
    assert not missing.email_delivery_available
    with pytest.raises(ValueError):
        HttpsApiMailer(missing)
    assert KEY not in repr(settings("resend"))

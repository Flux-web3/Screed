"""Outbound account email (verification, password reset, security notices).

Provider-independent (Batch 7). ``EMAIL_BACKEND`` selects the implementation:

* ``none`` (default) — ``NullMailer``: nothing is sent, and the API reports
  email delivery as **unavailable** instead of claiming a link was sent.
* ``memory`` — ``MemoryMailer``: deterministic, keeps messages in memory (tests).
* ``file`` — ``FileMailer``: writes ``.eml`` files to ``EMAIL_FILE_DIR`` for local
  development. Refused in production (``Settings.production_problems``).
* ``smtp`` — ``SmtpMailer``: the production contract. Any SMTP provider works;
  TLS is mandatory (STARTTLS or implicit TLS). No provider has been chosen and
  no credentials exist in the repository.
* ``resend`` / ``brevo`` — ``HttpsApiMailer``: the provider's HTTPS API with
  ``EMAIL_API_KEY`` (works where outbound SMTP is blocked, e.g. free Render).
  Adding a provider means adding one request builder; nothing else changes.

Logging never includes a link, token or full recipient address: only the
message kind, backend, outcome and the recipient's domain. Messages are
dispatched after the database transaction commits, so a rolled-back operation
never sends mail and no database connection is held during delivery. A delivery
failure is logged and never fails the user's request (enumeration safety).
"""

from __future__ import annotations

import logging
import smtplib
import ssl
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
from pathlib import Path
from email.utils import parseaddr
from typing import Any, Protocol

import httpx

from screed_api.config import Settings

logger = logging.getLogger("screed.auth.mail")

MESSAGE_KINDS = (
    "email_verification",
    "password_reset",
    "account_exists",
    "password_changed",
)


@dataclass(frozen=True)
class OutboundEmail:
    kind: str
    to: str
    #: Template variables. May contain a one-time link: never log this.
    data: dict[str, str] = field(default_factory=dict, repr=False)


class EmailDeliveryError(Exception):
    """Delivery failed. The message never contains the token or the address."""


class Mailer(Protocol):
    #: "none", "memory", "file" or "smtp".
    backend: str

    def send(self, message: OutboundEmail) -> None: ...


_TEMPLATES = {
    "email_verification": (
        "Verify your SCREED email address",
        "Confirm this address for your SCREED account by opening the link below.\n\n"
        "{url}\n\nThe link expires soon and works once. If you did not create a SCREED "
        "account, ignore this email.",
    ),
    "password_reset": (
        "Reset your SCREED password",
        "Someone asked to reset the password of the SCREED account for this address.\n\n"
        "{url}\n\nThe link expires soon and works once. If it was not you, ignore this "
        "email; your password is unchanged.",
    ),
    "account_exists": (
        "You already have a SCREED account",
        "Someone tried to create a SCREED account with this address, which already has "
        "one. If it was you, sign in or reset your password:\n\n{reset_url}\n\n"
        "If it was not you, no action is needed.",
    ),
    "password_changed": (
        "Your SCREED password was changed",
        "The password of your SCREED account was changed and every session was signed "
        "out. If this was not you, reset your password immediately.",
    ),
}


def render(message: OutboundEmail, sender: str) -> EmailMessage:
    """Plain-text message for one of ``MESSAGE_KINDS``."""
    if message.kind not in _TEMPLATES:
        raise EmailDeliveryError(f"unknown message kind {message.kind!r}")
    subject, body = _TEMPLATES[message.kind]
    email = EmailMessage()
    email["From"] = sender
    email["To"] = message.to
    email["Subject"] = subject
    email["Date"] = format_datetime(datetime.now(UTC))
    email["Message-ID"] = make_msgid(domain=sender.rpartition("@")[2] or None)
    email.set_content(body.format(**message.data))
    return email


def recipient_domain(address: str) -> str:
    return address.rpartition("@")[2].lower() or "unknown"


class NullMailer:
    """Delivery unavailable: records that no email provider is configured."""

    backend = "none"

    def send(self, message: OutboundEmail) -> None:
        logger.warning(
            "account email not delivered: no email provider configured",
            extra={"mail_kind": message.kind, "mail_outcome": "unavailable"},
        )


class MemoryMailer:
    """Deterministic test implementation."""

    backend = "memory"

    def __init__(self) -> None:
        self.messages: list[OutboundEmail] = []

    def send(self, message: OutboundEmail) -> None:
        if message.kind not in _TEMPLATES:
            raise EmailDeliveryError(f"unknown message kind {message.kind!r}")
        self.messages.append(message)


class FileMailer:
    """Local development: one ``.eml`` file per message (never in production)."""

    backend = "file"

    def __init__(self, directory: str | Path, sender: str) -> None:
        self.directory = Path(directory)
        self.sender = sender

    def send(self, message: OutboundEmail) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
        path = self.directory / f"{stamp}-{message.kind}.eml"
        path.write_bytes(bytes(render(message, self.sender)))


SmtpFactory = Callable[..., smtplib.SMTP]


class SmtpMailer:
    """Any SMTP provider. TLS is required; credentials come from the environment."""

    backend = "smtp"

    def __init__(self, settings: Settings, factory: SmtpFactory | None = None) -> None:
        problems = settings.email_problems()
        if problems:
            raise ValueError("; ".join(problems))
        self.settings = settings
        self.factory = factory

    def send(self, message: OutboundEmail) -> None:
        settings = self.settings
        assert settings.email_smtp_host and settings.email_from
        email = render(message, settings.email_from)
        context = ssl.create_default_context()
        implicit = settings.email_smtp_security == "tls"
        factory = self.factory or (smtplib.SMTP_SSL if implicit else smtplib.SMTP)
        kwargs = {"timeout": settings.email_smtp_timeout_seconds}
        if implicit:
            kwargs["context"] = context
        try:
            with factory(settings.email_smtp_host, settings.email_smtp_port, **kwargs) as smtp:
                if not implicit:
                    smtp.starttls(context=context)
                if settings.email_smtp_username and settings.email_smtp_password:
                    smtp.login(
                        settings.email_smtp_username,
                        settings.email_smtp_password.get_secret_value(),
                    )
                smtp.send_message(email)
        except (OSError, smtplib.SMTPException) as error:
            # The class name only: SMTP errors can echo addresses or credentials.
            raise EmailDeliveryError(f"smtp delivery failed ({type(error).__name__})") from None


def _resend_request(message: EmailMessage, key: str) -> tuple[str, dict[str, str], dict[str, Any]]:
    return (
        "https://api.resend.com/emails",
        {"Authorization": f"Bearer {key}"},
        {
            "from": message["From"],
            "to": [message["To"]],
            "subject": message["Subject"],
            "text": message.get_content(),
        },
    )


def _brevo_request(message: EmailMessage, key: str) -> tuple[str, dict[str, str], dict[str, Any]]:
    name, address = parseaddr(message["From"])
    sender: dict[str, str] = {"email": address}
    if name:
        sender["name"] = name
    return (
        "https://api.brevo.com/v3/smtp/email",
        {"api-key": key},
        {
            "sender": sender,
            "to": [{"email": message["To"]}],
            "subject": message["Subject"],
            "textContent": message.get_content(),
        },
    )


HTTPS_PROVIDERS = {"resend": _resend_request, "brevo": _brevo_request}


class HttpsApiMailer:
    """A transactional-email provider's HTTPS API (``resend`` or ``brevo``).

    One retry on a transport error, 429 or 5xx; any other status fails at once.
    Errors carry only the provider and status, never the address, key or body.
    """

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        problems = settings.email_problems()
        if problems:
            raise ValueError("; ".join(problems))
        self.backend = settings.email_backend
        self.settings = settings
        self.client = client

    def send(self, message: OutboundEmail) -> None:
        settings = self.settings
        assert settings.email_from and settings.email_api_key
        email = render(message, settings.email_from)
        url, headers, body = HTTPS_PROVIDERS[self.backend](
            email, settings.email_api_key.get_secret_value()
        )
        client = self.client or httpx.Client(timeout=settings.email_api_timeout_seconds)
        try:
            for attempt in (1, 2):
                try:
                    response = client.post(url, headers=headers, json=body)
                except httpx.HTTPError as error:
                    if attempt == 2:
                        raise EmailDeliveryError(
                            f"{self.backend} delivery failed ({type(error).__name__})"
                        ) from None
                    continue
                if response.status_code < 300:
                    return
                retryable = response.status_code == 429 or response.status_code >= 500
                if attempt == 2 or not retryable:
                    raise EmailDeliveryError(
                        f"{self.backend} delivery failed (HTTP {response.status_code})"
                    )
        finally:
            if self.client is None:
                client.close()


def build_mailer(settings: Settings) -> Mailer:
    if settings.email_backend in HTTPS_PROVIDERS:
        return HttpsApiMailer(settings)
    if settings.email_backend == "memory":
        return MemoryMailer()
    if settings.email_backend == "file":
        return FileMailer(settings.email_file_dir, settings.email_from or "screed@localhost")
    if settings.email_backend == "smtp":
        return SmtpMailer(settings)
    return NullMailer()


def delivery_mode(mailer: Mailer) -> str:
    """ "available" only when messages can reach a real inbox."""
    backend = getattr(mailer, "backend", "custom")
    if backend == "none":
        return "unavailable"
    if backend in ("memory", "file"):
        return "development"
    return "available"


def dispatch(mailer: Mailer, messages: list[OutboundEmail]) -> list[str]:
    """Send each message; return outcomes ("sent", "failed", "unavailable")."""
    outcomes = []
    backend = getattr(mailer, "backend", "custom")
    for message in messages:
        context = {
            "mail_kind": message.kind,
            "mail_backend": backend,
            "recipient_domain": recipient_domain(message.to),
        }
        if backend == "none":
            mailer.send(message)
            outcomes.append("unavailable")
            continue
        try:
            mailer.send(message)
        except Exception as error:  # noqa: BLE001 - delivery failure must not fail the request
            reason = str(error) if isinstance(error, EmailDeliveryError) else type(error).__name__
            logger.error(
                "account email delivery failed",
                extra=context | {"mail_outcome": "failed", "mail_error": reason},
            )
            outcomes.append("failed")
        else:
            logger.info("account email sent", extra=context | {"mail_outcome": "sent"})
            outcomes.append("sent")
    return outcomes

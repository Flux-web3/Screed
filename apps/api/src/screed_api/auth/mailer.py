"""Outbound account email (verification, password reset, security notices).

No email provider has been selected (owner decision), so the default
``NullMailer`` delivers nothing and logs only the message *kind* — never the
recipient's token or link. A provider adapter implements ``Mailer.send``.
Messages are dispatched after the database transaction commits, so a
rolled-back operation never sends mail and no connection is held during
delivery.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Protocol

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


class Mailer(Protocol):
    def send(self, message: OutboundEmail) -> None: ...


class NullMailer:
    """Discards messages; records that delivery is not configured."""

    def send(self, message: OutboundEmail) -> None:
        logger.warning(
            "account email not delivered: no email provider configured",
            extra={"mail_kind": message.kind},
        )


def dispatch(mailer: Mailer, messages: list[OutboundEmail]) -> None:
    for message in messages:
        try:
            mailer.send(message)
        except Exception:  # noqa: BLE001 - delivery failure must not fail the request
            logger.exception("account email delivery failed", extra={"mail_kind": message.kind})

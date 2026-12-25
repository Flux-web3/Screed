"""What a contact may be, and the link it becomes.

A contact is shown to everyone, so the link is made here from a checked value. What the
owner types never becomes a link as it stands.
"""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import urlsplit

from screed_api.auth.service import InvalidEmail, normalize_email

Kind = Literal["email", "whatsapp", "phone", "telegram", "other"]
MOST_CONTACTS = 20

_PHONE = re.compile(r"\+[1-9][0-9]{6,14}")
_TELEGRAM = re.compile(r"[A-Za-z][A-Za-z0-9_]{3,31}")
_TELEGRAM_LINK = re.compile(r"(?:https?://)?(?:t|telegram)\.me/", re.IGNORECASE)
_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]")


class InvalidContact(ValueError):
    pass


def clean_value(kind: str, raw: str) -> str:
    """The value in the one form that is stored, or ``InvalidContact`` with the reason."""
    value = raw.strip()
    if kind == "email":
        try:
            return normalize_email(value)
        except InvalidEmail:
            raise InvalidContact("Enter an e-mail address, such as help@example.com") from None
    if kind in ("phone", "whatsapp"):
        number = re.sub(r"[ ().-]", "", value)
        if not _PHONE.fullmatch(number):
            raise InvalidContact(
                "Enter the number with its country code, such as +234 801 234 5678"
            )
        return number
    if kind == "telegram":
        name = _TELEGRAM_LINK.sub("", value, count=1).removeprefix("@").rstrip("/")
        if not _TELEGRAM.fullmatch(name):
            raise InvalidContact("Enter a Telegram name, such as @screed_help")
        return f"@{name}"
    return _web_address(value)


def _web_address(value: str) -> str:
    problem = InvalidContact("Enter a web address that starts with https://")
    if len(value) > 500 or not value.isascii() or re.search(r"[\s\\\"'<>`\x00-\x1f\x7f]", value):
        raise problem
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise problem from None
    if (
        parts.scheme != "https"
        or "@" in parts.netloc
        or port is not None
        or not _HOST.fullmatch(parts.netloc.lower())
    ):
        raise problem
    return value


def href(kind: str, value: str) -> str:
    if kind == "email":
        return f"mailto:{value}"
    if kind == "whatsapp":
        return f"https://wa.me/{value.removeprefix('+')}"
    if kind == "phone":
        return f"tel:{value}"
    if kind == "telegram":
        return f"https://t.me/{value.removeprefix('@')}"
    return value

"""Telegram Mini App ``initData`` validation (server side only).

Telegram signs the raw ``Telegram.WebApp.initData`` query string with a key
derived from the bot token:

    secret_key = HMAC_SHA256(key=b"WebAppData", msg=bot_token)
    hash       = hex(HMAC_SHA256(key=secret_key, msg=data_check_string))

where ``data_check_string`` is every received field except ``hash``, as
``key=value`` (URL-decoded), sorted by key and joined with ``\\n``.

Rules enforced here:

* only the raw signed string is trusted — never ``initDataUnsafe`` or a user
  id sent separately by the browser;
* the hash is compared in constant time (``hmac.compare_digest``);
* ``auth_date`` must be present, an integer, not in the future (small clock
  skew allowed) and not older than ``max_age_seconds``;
* duplicate keys, malformed encoding, oversized input and a ``user`` field
  that is not a JSON object with a positive integer ``id`` are rejected;
* errors carry a short machine reason only, never the input or the token.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qsl

MAX_INIT_DATA_LENGTH = 4096
CLOCK_SKEW = timedelta(seconds=60)
_HASH = re.compile(r"^[0-9a-f]{64}$")


class InitDataError(ValueError):
    """Invalid init data. ``reason`` is one of: missing, too_long, malformed,
    missing_hash, bad_signature, missing_auth_date, expired, future, invalid_user."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class MiniAppUser:
    id: int
    username: str | None
    first_name: str | None
    language_code: str | None


@dataclass(frozen=True)
class InitData:
    user: MiniAppUser
    auth_date: datetime
    start_param: str | None
    chat_type: str | None


def secret_key(bot_token: str) -> bytes:
    return hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()


def data_check_string(fields: dict[str, str]) -> str:
    return "\n".join(f"{key}={fields[key]}" for key in sorted(fields) if key != "hash")


def sign(fields: dict[str, str], bot_token: str) -> str:
    """The hash Telegram would compute (used by tests to build synthetic data)."""
    return hmac.new(
        secret_key(bot_token), data_check_string(fields).encode(), hashlib.sha256
    ).hexdigest()


def _parse(raw: str) -> dict[str, str]:
    try:
        pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=True, errors="strict")
    except (ValueError, UnicodeDecodeError):
        raise InitDataError("malformed") from None
    fields: dict[str, str] = {}
    for key, value in pairs:
        if not key or key in fields:
            raise InitDataError("malformed")
        fields[key] = value
    return fields


def _user(value: str | None) -> MiniAppUser:
    if value is None:
        raise InitDataError("invalid_user")
    try:
        data: Any = json.loads(value)
    except ValueError:
        raise InitDataError("invalid_user") from None
    if not isinstance(data, dict):
        raise InitDataError("invalid_user")
    user_id = data.get("id")
    if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id <= 0:
        raise InitDataError("invalid_user")
    if data.get("is_bot") is True:
        raise InitDataError("invalid_user")

    def text(key: str, limit: int) -> str | None:
        item = data.get(key)
        return item[:limit] if isinstance(item, str) and item else None

    return MiniAppUser(
        id=user_id,
        username=text("username", 64),
        first_name=text("first_name", 128),
        language_code=text("language_code", 16),
    )


def validate(raw: str | None, *, bot_token: str, now: datetime, max_age_seconds: int) -> InitData:
    """Verify the signature and freshness of raw Mini App init data."""
    if not raw:
        raise InitDataError("missing")
    if len(raw) > MAX_INIT_DATA_LENGTH:
        raise InitDataError("too_long")
    fields = _parse(raw)
    received = fields.get("hash", "")
    if not _HASH.fullmatch(received):
        raise InitDataError("missing_hash")
    if not hmac.compare_digest(sign(fields, bot_token), received):
        raise InitDataError("bad_signature")
    # Only signed data is interpreted from here on.
    auth_raw = fields.get("auth_date", "")
    if not auth_raw.isdigit() or len(auth_raw) > 12:
        raise InitDataError("missing_auth_date")
    auth_date = datetime.fromtimestamp(int(auth_raw), tz=UTC)
    if auth_date > now + CLOCK_SKEW:
        raise InitDataError("future")
    if now - auth_date > timedelta(seconds=max_age_seconds):
        raise InitDataError("expired")
    return InitData(
        user=_user(fields.get("user")),
        auth_date=auth_date,
        start_param=(fields.get("start_param") or None),
        chat_type=(fields.get("chat_type") or None),
    )

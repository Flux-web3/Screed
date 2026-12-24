"""Minimal Telegram Bot API client (official HTTPS API, no third-party SDK).

* The bot token is part of every request URL, so no exception, log line or
  error message produced here ever includes a URL or the underlying
  transport exception text — only exception class names and Telegram's own
  ``description`` (which never contains the token).
* Every failure is classified (``TelegramError.kind``) so callers can decide
  between retrying and giving up without parsing text. The Bot API has no
  idempotency key, so a request whose answer was lost may have been carried
  out: that is its own kind (``UNKNOWN_OUTCOME``), never ``RETRYABLE``.
* ``SendThrottle`` enforces a per-process global message rate and a minimum
  interval per chat, and honours ``retry_after`` from 429 responses.
"""

from __future__ import annotations

import html
import json
import re
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from screed_api.config import Settings
from screed_api.ingestion.http import requested_wait

MAX_MESSAGE_LENGTH = 4096
MAX_CALLBACK_DATA = 64
#: The longest wait taken from a ``Retry-After`` header (Telegram's own ``retry_after``
#: is always kept in full).
MAX_HEADER_WAIT = 3600.0


def text_length(text: str) -> int:
    """The length Telegram's limit applies to: the visible text of an HTML
    message, without tags and link addresses. Characters outside the basic plane
    (most emoji) count as two, so the result is never too low."""
    visible = html.unescape(re.sub(r"<[^>]*>", "", text))
    return len(visible.encode("utf-16-le")) // 2


# Error kinds.
RETRYABLE = "retryable"  # certainly not carried out: never connected, or refused
#: The request may have been carried out: the answer was lost, late, unreadable or a
#: 5xx (Telegram's gateway also answers 502 for requests that it passed on).
UNKNOWN_OUTCOME = "delivery_unknown"
RATE_LIMITED = "rate_limited"  # 429; retry after ``retry_after`` seconds
BLOCKED = "blocked"  # 403: the user blocked the bot or deactivated their account
INVALID_CHAT = "invalid_chat"  # 400 chat not found / migrated
INVALID_FORMAT = "invalid_format"  # 400 can't parse entities / message too long
BAD_REQUEST = "bad_request"  # any other 400: permanent for this payload
CONFIGURATION = "configuration"  # 401/404: wrong or revoked token
PERMANENT_KINDS = frozenset({BLOCKED, INVALID_CHAT, INVALID_FORMAT, BAD_REQUEST})

#: Transport errors raised before any part of the request reached Telegram. Every
#: other transport error, including one added by a later httpx, is an unknown outcome.
_NEVER_SENT = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.PoolTimeout,
    httpx.ProxyError,
    httpx.UnsupportedProtocol,
)


class TelegramError(Exception):
    def __init__(
        self,
        kind: str,
        description: str,
        *,
        status: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(f"{kind}: {description}")
        self.kind = kind
        self.description = description[:200]
        self.status = status
        self.retry_after = retry_after

    @property
    def permanent(self) -> bool:
        return self.kind in PERMANENT_KINDS


def classify(status: int, description: str) -> str:
    text = description.casefold()
    if status == 429:
        return RATE_LIMITED
    if status in (401, 404):
        return CONFIGURATION
    if status == 403:
        return BLOCKED
    if status == 400:
        if "chat not found" in text or "migrated" in text or "user not found" in text:
            return INVALID_CHAT
        if "parse entities" in text or "message is too long" in text or "text must be" in text:
            return INVALID_FORMAT
        return BAD_REQUEST
    if status >= 500:
        return UNKNOWN_OUTCOME
    return RETRYABLE


def _retry_after(response: httpx.Response) -> float | None:
    """The wait a ``Retry-After`` header asks for, at most ``MAX_HEADER_WAIT``."""
    value = response.headers.get("retry-after")
    wait = requested_wait(value, datetime.now(UTC)) if value else None
    return None if wait is None else min(wait, MAX_HEADER_WAIT)


def _not_telegram(response: httpx.Response, what: str) -> TelegramError:
    """An answer that is not the Bot API's own, such as a proxy's error page. It says
    nothing about the chat, the message or the token, so it is never permanent."""
    status = response.status_code
    if status == 429:
        kind = RATE_LIMITED
    elif status >= 500 or response.is_success:
        kind = UNKNOWN_OUTCOME  # the request may have been passed on
    else:
        kind = RETRYABLE  # turned away on the way
    return TelegramError(
        kind,
        f"{what} (HTTP {status})",
        status=status,
        retry_after=_retry_after(response) if status == 429 else None,
    )


@dataclass(frozen=True)
class SentMessage:
    message_id: int
    chat_id: int | str


class TelegramClient:
    def __init__(
        self,
        token: str,
        *,
        base_url: str = "https://api.telegram.org",
        timeout: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not token:
            raise ValueError("a bot token is required")
        self._token = token
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=httpx.Timeout(timeout),
            transport=transport,
            follow_redirects=False,
        )

    @classmethod
    def from_settings(
        cls, settings: Settings, transport: httpx.BaseTransport | None = None
    ) -> TelegramClient | None:
        if settings.telegram_bot_token is None:
            return None
        return cls(
            settings.telegram_bot_token.get_secret_value(),
            base_url=settings.telegram_api_base_url,
            timeout=settings.telegram_timeout_seconds,
            transport=transport,
        )

    def __repr__(self) -> str:  # never show the token
        return "TelegramClient(token=***)"

    def close(self) -> None:
        self._client.close()

    def call(self, method: str, payload: dict[str, Any] | None = None, *, files: Any = None) -> Any:
        """Call a Bot API method and return its ``result`` (validated envelope)."""
        body_args: dict[str, Any] = (
            {"data": payload or {}, "files": files} if files else {"json": payload or {}}
        )
        try:
            response = self._client.post(f"/bot{self._token}/{method}", **body_args)
        except httpx.HTTPError as error:
            what = "timeout" if isinstance(error, httpx.TimeoutException) else "network error"
            raise TelegramError(
                RETRYABLE if isinstance(error, _NEVER_SENT) else UNKNOWN_OUTCOME,
                f"{what} ({type(error).__name__})",
            ) from None
        try:
            body = response.json()
        except (json.JSONDecodeError, ValueError):
            raise _not_telegram(response, "non-JSON response") from None
        if not isinstance(body, dict) or not isinstance(body.get("ok"), bool):
            raise _not_telegram(response, "malformed response envelope")
        if body["ok"]:
            if "result" not in body:
                raise TelegramError(
                    UNKNOWN_OUTCOME, "response without result", status=response.status_code
                )
            return body["result"]
        status = body.get("error_code")
        if not isinstance(status, int) or isinstance(status, bool):
            raise _not_telegram(response, "error without a code")
        description = str(body.get("description") or "unknown error")
        parameters = body.get("parameters") if isinstance(body.get("parameters"), dict) else {}
        retry_after = parameters.get("retry_after")
        kind = classify(status, description)
        if parameters.get("migrate_to_chat_id") is not None:
            kind = INVALID_CHAT
        raise TelegramError(
            kind,
            description,
            status=status,
            retry_after=(
                float(retry_after)
                if isinstance(retry_after, int | float) and not isinstance(retry_after, bool)
                else _retry_after(response)
            ),
        )

    def send_message(
        self,
        chat_id: int | str,
        text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str | None = "HTML",
        disable_preview: bool = True,
    ) -> SentMessage:
        length = text_length(text) if parse_mode == "HTML" else len(text)
        if not text or length > MAX_MESSAGE_LENGTH:
            raise TelegramError(INVALID_FORMAT, "message text empty or longer than 4096 characters")
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "link_preview_options": {"is_disabled": disable_preview},
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if reply_markup:
            payload["reply_markup"] = reply_markup
        result = self.call("sendMessage", payload)
        if not isinstance(result, dict) or not isinstance(result.get("message_id"), int):
            raise TelegramError(UNKNOWN_OUTCOME, "sendMessage result without message_id")
        return SentMessage(message_id=result["message_id"], chat_id=chat_id)

    def send_document(self, chat_id: int | str, filename: str, content: bytes) -> None:
        self.call(
            "sendDocument",
            {"chat_id": str(chat_id)},
            files={"document": (filename, content, "application/pdf")},
        )

    def edit_message_text(
        self,
        chat_id: int | str,
        message_id: int,
        text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
    ) -> None:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        try:
            self.call("editMessageText", payload)
        except TelegramError as error:
            if "message is not modified" not in error.description:
                raise

    def answer_callback_query(self, callback_query_id: str, text: str | None = None) -> None:
        payload: dict[str, Any] = {"callback_query_id": callback_query_id}
        if text:
            payload["text"] = text[:200]
        self.call("answerCallbackQuery", payload)

    def set_webhook(self, url: str, secret_token: str, *, drop_pending: bool = False) -> Any:
        return self.call(
            "setWebhook",
            {
                "url": url,
                "secret_token": secret_token,
                "allowed_updates": ["message", "callback_query"],
                "drop_pending_updates": drop_pending,
                "max_connections": 10,
            },
        )

    def delete_webhook(self) -> Any:
        return self.call("deleteWebhook", {"drop_pending_updates": False})

    def get_webhook_info(self) -> Any:
        return self.call("getWebhookInfo")

    def set_my_commands(self, commands: list[tuple[str, str]]) -> Any:
        return self.call(
            "setMyCommands",
            {"commands": [{"command": c, "description": d[:256]} for c, d in commands]},
        )

    def set_chat_menu_button(self, web_app_url: str | None, text: str = "Open SCREED") -> Any:
        """The bot's default menu button: the Mini App, or the command list."""
        if web_app_url is None:
            return self.call("setChatMenuButton", {"menu_button": {"type": "commands"}})
        return self.call(
            "setChatMenuButton",
            {"menu_button": {"type": "web_app", "text": text, "web_app": {"url": web_app_url}}},
        )

    def get_me(self) -> Any:
        return self.call("getMe")


class SendThrottle:
    """Per-process pacing: a global messages-per-second budget, a minimum
    interval per chat, and a global pause after a 429 ``retry_after``.

    ``wait(chat_id)`` blocks (via the injected sleep) until a send is allowed.
    The per-chat memory is bounded.
    """

    def __init__(
        self,
        per_second: float,
        per_chat_interval: float,
        *,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        max_chats: int = 10_000,
    ) -> None:
        self.interval = 1.0 / per_second
        self.per_chat_interval = per_chat_interval
        self.monotonic = monotonic
        self.sleep = sleep
        self.max_chats = max_chats
        self._next_global = 0.0
        self._paused_until = 0.0
        self._next_chat: OrderedDict[str, float] = OrderedDict()

    def pause(self, seconds: float) -> None:
        self._paused_until = max(self._paused_until, self.monotonic() + seconds)

    def paused_for(self) -> float:
        return max(0.0, self._paused_until - self.monotonic())

    def wait(self, chat_id: int | str) -> float:
        key = str(chat_id)
        now = self.monotonic()
        ready = max(now, self._next_global, self._paused_until, self._next_chat.get(key, 0.0))
        waited = ready - now
        if waited > 0:
            self.sleep(waited)
        self._next_global = ready + self.interval
        self._next_chat[key] = ready + self.per_chat_interval
        self._next_chat.move_to_end(key)
        while len(self._next_chat) > self.max_chats:
            self._next_chat.popitem(last=False)
        return waited

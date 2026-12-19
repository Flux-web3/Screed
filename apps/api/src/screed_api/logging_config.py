"""Logging configuration: human-readable text locally, JSON lines in production.

Structured ``extra`` fields are included in JSON output. Messages must never
contain secrets; ingestion already redacts URL query strings.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime

from screed_api.config import Settings

_STANDARD = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


#: Telegram Bot API URLs embed the bot token (``/bot<id>:<secret>/``).
_BOT_TOKEN = re.compile(r"bot\d{3,}:[A-Za-z0-9_-]{20,}")
#: HTTP client libraries that log full request URLs at INFO.
_URL_LOGGING_LIBRARIES = ("httpx", "httpcore")


def redact(text: str) -> str:
    return _BOT_TOKEN.sub("bot<redacted>", text)


class RedactSecrets(logging.Filter):
    """Defence in depth: scrub bot tokens from every formatted message."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        cleaned = redact(message)
        if cleaned != message:
            record.msg, record.args = cleaned, None
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _STANDARD and not key.startswith("_"):
                payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(settings: Settings) -> None:
    handler = logging.StreamHandler()
    if settings.log_format == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    handler.addFilter(RedactSecrets())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(settings.log_level.upper())
    for name in _URL_LOGGING_LIBRARIES:
        logging.getLogger(name).setLevel(logging.WARNING)

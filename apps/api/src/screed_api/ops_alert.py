"""Operations alerts over Telegram, deduplicated across scheduled runs.

The monitor runs hourly in GitHub Actions and has no database of its own, so
alert state lives in a small JSON file the workflow carries between runs (the
Actions cache). An alert is sent only when:

* the set of problems changes (a new failure, or a different one);
* the same problems persist past ``renotify_hours`` (a reminder, not a flood);
* everything recovers after an alert was sent (one "recovered" message).

Telegram is SCREED's only notification channel; operations alerts go to the
owner's chat (``TELEGRAM_OPS_CHAT_ID``) with the bot token from the
environment. Messages carry statuses and reason codes only: never URLs,
tokens, counts of personal data or error text from the services.
"""

from __future__ import annotations

import html
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

DEFAULT_RENOTIFY_HOURS = 6.0


@dataclass(frozen=True)
class Decision:
    send: bool
    kind: str  # "alert" | "reminder" | "recovered" | "none"
    text: str
    state: dict[str, Any]


def fingerprint(status: str, reasons: list[str]) -> str:
    return status + ":" + ",".join(sorted(set(reasons)))


def decide(
    previous: dict[str, Any] | None,
    status: str,
    reasons: list[str],
    now: datetime,
    *,
    renotify_hours: float = DEFAULT_RENOTIFY_HOURS,
    label: str = "SCREED production",
) -> Decision:
    previous = previous or {}
    healthy = status == "ok" and not reasons
    current = fingerprint(status, reasons)
    was_alerting = bool(previous.get("alerting"))
    if healthy:
        state = {"alerting": False, "fingerprint": current, "since": now.isoformat()}
        if was_alerting:
            return Decision(True, "recovered", f"✅ {label}: recovered (all checks ok).", state)
        return Decision(False, "none", "", state)
    last_sent = previous.get("last_sent_at")
    same = was_alerting and previous.get("fingerprint") == current
    if same and last_sent:
        if now - datetime.fromisoformat(last_sent) < timedelta(hours=renotify_hours):
            return Decision(False, "none", "", dict(previous))
        kind = "reminder"
    else:
        kind = "alert"
    since = previous.get("since") if same else now.isoformat()
    state = {
        "alerting": True,
        "fingerprint": current,
        "since": since,
        "last_sent_at": now.isoformat(),
    }
    icon = "🔴" if status in ("failing", "down", "unknown") else "🟠"
    codes = ", ".join(f"<code>{html.escape(r)}</code>" for r in sorted(set(reasons))) or "none"
    prefix = "still " if kind == "reminder" else ""
    text = (
        f"{icon} <b>{html.escape(label)}</b>: {prefix}{html.escape(status)}\n"
        f"Reasons: {codes}\n"
        f"Since: {html.escape(str(since))}\n"
        "Runbook: docs/OPERATIONS.md (one entry per reason code)."
    )
    return Decision(True, kind, text, state)


def load_state(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")


def notify(
    status: str,
    reasons: list[str],
    state_file: Path,
    *,
    send: Callable[[str], None] | None = None,
    now: datetime | None = None,
    renotify_hours: float = DEFAULT_RENOTIFY_HOURS,
) -> Decision:
    """Decide, send if needed, and persist the new state.

    If sending fails the state is *not* advanced, so the next run tries again.
    With no Telegram configuration the decision is still recorded and returned
    (the workflow's own failure status remains the fallback signal).
    """
    decision = decide(
        load_state(state_file),
        status,
        reasons,
        now or datetime.now(UTC),
        renotify_hours=renotify_hours,
    )
    sender = send if send is not None else telegram_sender()
    if decision.send and sender is not None:
        sender(decision.text)
    if not decision.send or sender is not None:
        save_state(state_file, decision.state)
    return decision


def telegram_sender() -> Callable[[str], None] | None:
    token = os.environ.get("TELEGRAM_OPS_BOT_TOKEN") or os.environ.get("TELEGRAM_BOT_TOKEN")
    chat = os.environ.get("TELEGRAM_OPS_CHAT_ID")
    if not token or not chat:
        return None
    from screed_api.telegram.client import TelegramClient

    def send(text: str) -> None:
        client = TelegramClient(token)
        try:
            client.send_message(int(chat) if chat.lstrip("-").isdigit() else chat, text)
        finally:
            client.close()

    return send

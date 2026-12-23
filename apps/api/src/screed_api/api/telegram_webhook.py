"""``POST /v1/telegram/webhook`` — receives Telegram updates.

* Responds 404 unless both ``TELEGRAM_BOT_TOKEN`` and ``TELEGRAM_WEBHOOK_SECRET``
  are configured, so the endpoint is not advertised.
* Authenticates every request with ``X-Telegram-Bot-Api-Secret-Token``
  (constant-time comparison); 401 otherwise.
* Bounded body size; malformed JSON → 400.
* Idempotent: ``update_id`` is recorded in ``telegram_updates`` with
  ``ON CONFLICT DO NOTHING``, in the same transaction as the bot's state
  changes; a redelivered update is acknowledged without being handled again.
* Fast: only short database work runs before the 200. Replies are sent after
  the response (background task); a failed reply is logged, never retried, so
  a Telegram outage cannot make Telegram redeliver (and duplicate) updates.
  Matching, ingestion and alert delivery never run here.
"""

from __future__ import annotations

import hmac
import json
import logging
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request, status
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from screed_api.api.deps import DbDep, NowDep, SettingsDep
from screed_api.config import Settings
from screed_api.models import TelegramUpdate
from screed_api.telegram.bot import BotResult, CallbackAnswer, Edit, Reply, handle_update
from screed_api.telegram.client import TelegramClient, TelegramError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/telegram", tags=["telegram"], include_in_schema=False)


def telegram_client(request: Request) -> TelegramClient | None:
    """The app's client (tests inject ``app.state.telegram_client``)."""
    client = getattr(request.app.state, "telegram_client", None)
    if client is None:
        client = TelegramClient.from_settings(request.app.state.settings)
        request.app.state.telegram_client = client
    return client


def send_actions(client: TelegramClient | None, result: BotResult) -> None:
    if client is None:
        return
    for action in result.actions:
        try:
            if isinstance(action, Reply):
                client.send_message(action.chat_id, action.text, reply_markup=action.reply_markup)
            elif isinstance(action, Edit):
                client.edit_message_text(
                    action.chat_id, action.message_id, action.text, reply_markup=action.reply_markup
                )
            elif isinstance(action, CallbackAnswer):
                client.answer_callback_query(action.callback_query_id, action.text)
        except TelegramError as error:
            logger.warning(
                "telegram reply failed",
                extra={"kind": error.kind, "status": error.status, "outcome": result.outcome},
            )


@router.post("/webhook")
async def webhook(
    request: Request,
    background: BackgroundTasks,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
    secret: Annotated[str | None, Header(alias="X-Telegram-Bot-Api-Secret-Token")] = None,
) -> dict[str, Any]:
    if settings.telegram_webhook_secret is None or not settings.telegram_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    expected = settings.telegram_webhook_secret.get_secret_value().encode()
    if secret is None or not hmac.compare_digest(secret.encode(), expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid webhook secret")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > settings.telegram_webhook_max_body_bytes:
        raise HTTPException(413, "Body too large")
    body = await request.body()
    if len(body) > settings.telegram_webhook_max_body_bytes:
        raise HTTPException(413, "Body too large")
    try:
        update = json.loads(body)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Malformed update") from None
    update_id = update.get("update_id") if isinstance(update, dict) else None
    if not isinstance(update_id, int) or isinstance(update_id, bool):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Malformed update")

    result = await run_in_threadpool(_process, db, settings, update, update_id, now)
    if result is None:
        return {"ok": True, "duplicate": True}
    background.add_task(send_actions, telegram_client(request), result)
    return {"ok": True}


def _process(
    db: Session, settings: Settings, update: dict[str, Any], update_id: int, now: datetime
) -> BotResult | None:
    """Record the update and handle it in one transaction (in a worker thread:
    the session is synchronous). ``None`` for an already-processed update."""
    inserted = db.execute(
        pg_insert(TelegramUpdate)
        .values(update_id=update_id, kind="pending", received_at=now)
        .on_conflict_do_nothing(index_elements=["update_id"])
        .returning(TelegramUpdate.update_id)
    ).first()
    if inserted is None:
        return None
    result = handle_update(db, settings, update, now)
    row = db.get(TelegramUpdate, update_id)
    assert row is not None
    row.kind = result.kind
    row.telegram_user_id = (
        str(result.telegram_user_id) if result.telegram_user_id is not None else None
    )
    row.outcome = result.outcome[:48]
    db.commit()
    return result

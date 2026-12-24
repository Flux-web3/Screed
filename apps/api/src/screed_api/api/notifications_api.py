"""Telegram linking, alert settings and notification history for the signed-in user.

* ``GET /v1/me/telegram`` — link status; ``POST /v1/me/telegram/link`` — a
  short-lived single-use deep link; ``DELETE /v1/me/telegram`` — unlink.
* ``GET|PATCH /v1/me/notifications/settings``, ``POST .../pause``, ``POST .../resume``.
* ``GET /v1/me/notifications`` (keyset pagination), ``GET /v1/me/notifications/{id}``,
  ``POST /v1/me/notifications/{id}/read``.

Every query is scoped to the authenticated principal; another user's
notification is indistinguishable from a missing one (404).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, or_, select

from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit, throttle
from screed_api.api.schemas import SourceCredit
from screed_api.api.search import InvalidCursor, decode_cursor, encode_cursor
from screed_api.models import Notification, NotificationTransition
from screed_api.notifications import schedule, service
from screed_api.notifications.cards import load_cards
from screed_api.preferences import AlertSettingsUpdate

router = APIRouter(prefix="/v1/me", tags=["notifications"])

_SORT = "notifications"


class TelegramStatus(BaseModel):
    configured: bool
    linked: bool
    linked_at: datetime | None = None
    username: str | None = None
    channel_status: str | None = None
    channel_status_reason: str | None = None
    pending_link_expires_at: datetime | None = None


class TelegramLink(BaseModel):
    deep_link: str
    code: str = Field(description="Single use; also accepted as `/start <code>` in the bot")
    expires_at: datetime


class AlertSettingsOut(BaseModel):
    enabled: bool
    paused_until: datetime | None
    frequency: str
    min_score: int
    quiet_hours_start: str | None
    quiet_hours_end: str | None
    timezone: str
    digest_time: str
    #: Telegram reminders for application follow-ups and interviews.
    reminders_enabled: bool = False
    #: Which fields use the server default (not set by the user).
    defaults: list[str]


class PauseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    until: datetime


class NotificationOut(BaseModel):
    id: UUID
    job_id: UUID
    job_title: str | None
    company: str | None
    source_credit: SourceCredit | None = None
    kind: Literal["new_match", "job_reopened", "job_updated", "saved_search"]
    saved_search_name: str | None = None
    #: For ``job_updated``: the material facts that changed (D-033).
    changes: list[str] = Field(default_factory=list)
    score: int
    status: str
    status_reason: str | None
    created_at: datetime
    scheduled_at: datetime
    sent_at: datetime | None
    read_at: datetime | None


class NotificationPage(BaseModel):
    items: list[NotificationOut]
    next_cursor: str | None
    limit: int


class TransitionOut(BaseModel):
    from_status: str | None
    to_status: str
    reason: str | None
    attempt: int | None
    at: datetime


class NotificationDetail(NotificationOut):
    eligibility: dict[str, Any]
    template_version: str
    expires_at: datetime
    attempt_count: int
    last_attempt_at: datetime | None
    last_error_code: str | None
    transitions: list[TransitionOut]


def _error(error: service.NotificationError) -> JSONResponse:
    return JSONResponse({"detail": str(error), "code": error.code}, status_code=error.status)


# --- Telegram --------------------------------------------------------------------------


@router.get("/telegram", response_model=TelegramStatus, summary="Telegram link status")
def telegram_status(
    principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> TelegramStatus:
    return TelegramStatus(
        configured=settings.telegram_enabled and settings.telegram_bot_username is not None,
        **service.link_status(db, user_id=principal.user_id, now=now),
    )


@router.post(
    "/telegram/link",
    response_model=TelegramLink,
    status_code=status.HTTP_201_CREATED,
    summary="Start linking a Telegram account",
)
def start_telegram_link(
    request: Request, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Any:
    throttle(request, "telegram_link", str(principal.user_id), 10, 3600.0)
    try:
        issued = service.create_link_challenge(db, settings, user_id=principal.user_id, now=now)
    except service.NotificationError as error:
        return _error(error)
    commit(db, settings)
    return TelegramLink(deep_link=issued.deep_link, code=issued.code, expires_at=issued.expires_at)


@router.delete("/telegram", status_code=204, summary="Unlink Telegram (keeps the account)")
def unlink_telegram(
    principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Response:
    """Refused (409 `only_sign_in_method`) when the account has no password."""
    try:
        unlinked = service.unlink(db, user_id=principal.user_id, now=now, via="api")
    except service.NotificationError as error:
        return _error(error)
    if not unlinked:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No Telegram account is linked")
    commit(db, settings)
    return Response(status_code=204)


# --- settings ---------------------------------------------------------------------------


def _settings_out(
    db: DbDep, settings: SettingsDep, user_id: UUID, now: datetime
) -> AlertSettingsOut:
    row = service.settings_row(db, user_id)
    eff = schedule.effective(row, settings)
    data = eff.as_dict()
    if not eff.is_paused(now):
        data["paused_until"] = None  # over
    defaults = [
        name
        for name in ("frequency", "min_score", "timezone")
        if row is None or getattr(row, name) is None
    ]
    return AlertSettingsOut(
        **data,
        reminders_enabled=user_id in service.wants_reminders(db, [user_id]),
        defaults=defaults,
    )


@router.get("/notifications/settings", response_model=AlertSettingsOut, summary="Alert settings")
def get_alert_settings(
    principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> AlertSettingsOut:
    return _settings_out(db, settings, principal.user_id, now)


@router.patch(
    "/notifications/settings", response_model=AlertSettingsOut, summary="Update alert settings"
)
def update_alert_settings(
    body: AlertSettingsUpdate,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Any:
    if body.enabled and service.active_channel(db, principal.user_id) is None:
        return _error(
            service.NotificationError(
                "Link an active Telegram account before enabling alerts", 409, "no_active_channel"
            )
        )
    service.update_alert_settings(db, settings, user_id=principal.user_id, update_=body, now=now)
    commit(db, settings)
    return _settings_out(db, settings, principal.user_id, now)


@router.post("/notifications/pause", response_model=AlertSettingsOut, summary="Pause alerts")
def pause_alerts(
    body: PauseRequest, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Any:
    if body.until.tzinfo is None:
        raise HTTPException(422, "until must include a time zone")
    try:
        service.pause(db, user_id=principal.user_id, until=body.until, now=now)
    except service.NotificationError as error:
        return _error(error)
    commit(db, settings)
    return _settings_out(db, settings, principal.user_id, now)


@router.post("/notifications/resume", response_model=AlertSettingsOut, summary="Resume alerts")
def resume_alerts(
    principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> AlertSettingsOut:
    service.resume(db, user_id=principal.user_id, now=now)
    commit(db, settings)
    return _settings_out(db, settings, principal.user_id, now)


# --- history ----------------------------------------------------------------------------


def _out(n: Notification, cards: dict[UUID, Any]) -> dict[str, Any]:
    card = cards.get(n.job_id)
    return {
        "id": n.id,
        "job_id": n.job_id,
        "job_title": card.title if card else None,
        "company": card.company if card else None,
        "source_credit": SourceCredit(name=card.source_credit, url=card.source_credit_url)
        if card and card.source_credit
        else None,
        "kind": n.kind,
        "changes": list(n.eligibility.get("changes") or []) if n.kind == "job_updated" else [],
        "saved_search_name": n.eligibility.get("saved_search_name"),
        "score": n.score,
        "status": n.status,
        "status_reason": n.status_reason,
        "created_at": n.created_at,
        "scheduled_at": n.scheduled_at,
        "sent_at": n.sent_at,
        "read_at": n.read_at,
    }


@router.get(
    "/notifications", response_model=NotificationPage, summary="Notification history, newest first"
)
def list_notifications(
    principal: PrincipalDep,
    db: DbDep,
    status_filter: Annotated[
        Literal[
            "pending",
            "scheduled",
            "processing",
            "sent",
            "retrying",
            "failed",
            "cancelled",
            "expired",
        ]
        | None,
        Query(alias="status"),
    ] = None,
    unread: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> NotificationPage:
    statement = select(Notification).where(Notification.user_id == principal.user_id)
    if status_filter:
        statement = statement.where(Notification.status == status_filter)
    if unread is not None:
        statement = statement.where(
            Notification.read_at.is_(None) if unread else Notification.read_at.is_not(None)
        )
    if cursor:
        try:
            payload = decode_cursor(cursor, _SORT)  # type: ignore[arg-type]
            after_at = datetime.fromisoformat(payload["t"])
            after_id = UUID(payload["i"])
            if after_at.tzinfo is None:
                raise ValueError
        except (InvalidCursor, KeyError, TypeError, ValueError):
            raise HTTPException(422, "Invalid cursor") from None
        statement = statement.where(
            or_(
                Notification.created_at < after_at,
                and_(Notification.created_at == after_at, Notification.id < after_id),
            )
        )
    rows = list(
        db.scalars(
            statement.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(
                limit + 1
            )
        )
    )
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = encode_cursor(
            {"s": _SORT, "t": rows[-1].created_at.isoformat(), "i": str(rows[-1].id)}
        )
    cards = load_cards(db, [n.job_id for n in rows])
    return NotificationPage(
        items=[NotificationOut(**_out(n, cards)) for n in rows],
        next_cursor=next_cursor,
        limit=limit,
    )


def _owned(db: DbDep, user_id: UUID, notification_id: UUID, *, lock: bool = False) -> Notification:
    statement = select(Notification).where(
        Notification.id == notification_id, Notification.user_id == user_id
    )
    if lock:
        statement = statement.with_for_update()
    notification = db.scalar(statement)
    if notification is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification not found")
    return notification


@router.get(
    "/notifications/{notification_id}",
    response_model=NotificationDetail,
    summary="One notification",
)
def get_notification(
    notification_id: UUID, principal: PrincipalDep, db: DbDep
) -> NotificationDetail:
    n = _owned(db, principal.user_id, notification_id)
    transitions = db.scalars(
        select(NotificationTransition)
        .where(NotificationTransition.notification_id == n.id)
        .order_by(NotificationTransition.at, NotificationTransition.id)
        .limit(100)
    ).all()
    return NotificationDetail(
        **_out(n, load_cards(db, [n.job_id])),
        eligibility=n.eligibility,
        template_version=n.template_version,
        expires_at=n.expires_at,
        attempt_count=n.attempt_count,
        last_attempt_at=n.last_attempt_at,
        last_error_code=n.last_error_code,
        transitions=[
            TransitionOut(
                from_status=t.from_status,
                to_status=t.to_status,
                reason=t.reason,
                attempt=t.attempt,
                at=t.at,
            )
            for t in transitions
        ],
    )


@router.post(
    "/notifications/{notification_id}/read", status_code=204, summary="Mark as read (idempotent)"
)
def mark_read(
    notification_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Response:
    n = _owned(db, principal.user_id, notification_id, lock=True)
    if n.read_at is None:
        n.read_at = now
        commit(db, settings)
    return Response(status_code=204)

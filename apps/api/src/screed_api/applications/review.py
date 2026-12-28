"""The morning and evening reminder to review tracked applications (D-170).

A user with open applications who did not look at them or change them all day gets one
message in the evening, and one the next morning if the whole day passed that way. It
follows the user's reminder switch, pause, quiet hours and time zone, like the reminders in
``reminders``. The worker task runs only when both settings for it are on.

The send is recorded before the message leaves. A worker that dies in between has sent
nothing, and that reminder is skipped: a missing one is better than two.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from screed_api.config import Settings
from screed_api.models import (
    Application,
    ApplicationEvent,
    NotificationChannel,
    User,
    UserNotificationSettings,
)
from screed_api.models.application import CLOSED_STATUSES
from screed_api.notifications import schedule
from screed_api.notifications.service import mark_channel_unreachable
from screed_api.telegram.client import (
    BLOCKED,
    INVALID_CHAT,
    RATE_LIMITED,
    SendThrottle,
    TelegramClient,
    TelegramError,
)

logger = logging.getLogger(__name__)

#: Local hours in which each reminder may be sent. The worker does not run every minute, so
#: each is a range, and only the first run in it sends.
MORNING = (time(8), time(12))
EVENING = (time(19), time(23))
#: Nobody is reminded more often than this, whatever happens to their time zone.
AT_LEAST_APART = timedelta(hours=6)


@dataclass
class ReviewResult:
    checked: int = 0
    sent: int = 0
    failed: int = 0
    errors: dict[str, int] = field(default_factory=dict)
    stopped: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class _Send:
    user_id: UUID
    channel_id: UUID
    chat_id: str
    before: datetime | None
    text: str


def reviewed(session: Session, user_id: UUID, now: datetime) -> None:
    session.execute(
        update(User)
        .where(User.id == user_id)
        .values(applications_reviewed_at=now, updated_at=User.updated_at)
        .execution_options(synchronize_session=False)
    )


def quiet_since(now: datetime, eff: schedule.EffectiveSettings) -> datetime | None:
    """From when on the user must not have looked, or None outside both ranges: today for the
    evening, and all of yesterday for the morning."""
    local = now.astimezone(eff.tz)
    wall = local.time().replace(tzinfo=None)
    if MORNING[0] <= wall < MORNING[1]:
        return schedule.at_local(local.date() - timedelta(days=1), time(0), eff.tz)
    if EVENING[0] <= wall < EVENING[1]:
        return schedule.at_local(local.date(), time(0), eff.tz)
    return None


def render(open_count: int, to_confirm: int, *, morning: bool = False) -> str:
    noun = "application" if open_count == 1 else "applications"
    lines = [
        "📋 <b>Review your applications</b>",
        f"You are tracking {open_count} open {noun} and "
        + ("did not check yesterday." if morning else "have not checked today."),
    ]
    if to_confirm:
        which = "1 is" if to_confirm == 1 else f"{to_confirm} are"
        lines.append(f"{which} still at “To apply”. Did you apply?")
    lines.append("Update what has changed, so nothing is forgotten.")
    return "\n".join(lines)


def _markup(settings: Settings) -> dict[str, Any] | None:
    base = (settings.public_web_url or "").rstrip("/")
    if not base.startswith("https://"):  # Telegram opens Mini Apps over HTTPS only
        return None
    app = {"url": f"{base}/miniapp?start=applications"}
    return {"inline_keyboard": [[{"text": "Review applications", "web_app": app}]]}


def claim(
    session: Session, settings: Settings, now: datetime, after: UUID | None, limit: int
) -> tuple[list[_Send], UUID | None, int]:
    """The next users to remind, marked as reminded. Returns them, where to go on, and how
    many were looked at."""
    open_ = Application.status.not_in(CLOSED_STATUSES)
    query = (
        select(User, UserNotificationSettings, NotificationChannel)
        .join(NotificationChannel, NotificationChannel.user_id == User.id)
        .outerjoin(UserNotificationSettings, UserNotificationSettings.user_id == User.id)
        .where(
            User.status == "active",
            NotificationChannel.channel == "telegram",
            NotificationChannel.status == "active",
            select(Application.id).where(Application.user_id == User.id, open_).exists(),
            or_(
                User.applications_reminded_at.is_(None),
                User.applications_reminded_at < now - AT_LEAST_APART,
            ),
            # Whoever looked in the last hours is not due in any time zone.
            or_(
                User.applications_reviewed_at.is_(None),
                User.applications_reviewed_at < now - timedelta(hours=8),
            ),
        )
        .order_by(User.id)
        .limit(limit)
        .with_for_update(of=User, skip_locked=True)
    )
    if after is not None:
        query = query.where(User.id > after)
    rows = session.execute(query).all()
    if not rows:
        return [], None, 0
    ids = [user.id for user, _, _ in rows]
    counts = {
        user_id: (total, started)
        for user_id, total, started in session.execute(
            select(
                Application.user_id,
                func.count(),
                func.count().filter(Application.status == "started"),
            )
            .where(Application.user_id.in_(ids), open_)
            .group_by(Application.user_id)
        )
    }
    # What the user did, not what the system did to the record.
    touched = _last_own_change(session, ids)
    sends = []
    for user, row, channel in rows:
        eff = schedule.effective(row, settings)
        since = quiet_since(now, eff)
        if since is None or eff.is_paused(now) or schedule.in_quiet_hours(now, eff):
            continue
        if row is not None and not row.reminders_enabled:
            continue
        last = [d for d in (user.applications_reviewed_at, touched.get(user.id)) if d is not None]
        if last and max(last) >= since:
            continue
        sends.append(
            _Send(
                user.id,
                channel.id,
                channel.address,
                user.applications_reminded_at,
                render(*counts[user.id], morning=now.astimezone(eff.tz).time() < MORNING[1]),
            )
        )
        _mark(session, user.id, now)
    return sends, ids[-1], len(ids)


def _last_own_change(session: Session, user_ids: Sequence[UUID]) -> dict[UUID, datetime]:
    return {
        user_id: at
        for user_id, at in session.execute(
            select(ApplicationEvent.user_id, func.max(ApplicationEvent.created_at))
            .where(
                ApplicationEvent.user_id.in_(user_ids),
                ApplicationEvent.actor_user_id == ApplicationEvent.user_id,
            )
            .group_by(ApplicationEvent.user_id)
        )
    }


def _mark(session: Session, user_id: UUID, at: datetime | None) -> None:
    session.execute(
        update(User)
        .where(User.id == user_id)
        .values(applications_reminded_at=at, updated_at=User.updated_at)
        .execution_options(synchronize_session=False)
    )


def deliver(
    session_factory: Callable[[], Session],
    settings: Settings,
    client: TelegramClient,
    *,
    clock: Callable[[], datetime],
    worker_id: str,  # noqa: ARG001 - the same signature as ``reminders.deliver``
    throttle: SendThrottle,
    remaining: Callable[[], float],
) -> ReviewResult:
    result = ReviewResult()
    markup = _markup(settings)
    after: UUID | None = None
    while result.sent < settings.notify_delivery_max_per_run:
        if remaining() <= 0:
            result.stopped = "time_budget"
            break
        with session_factory() as session:
            batch, after, seen = claim(
                session, settings, clock(), after, settings.notify_claim_batch_size
            )
            session.commit()
        result.checked += seen
        for out in batch:
            chat = int(out.chat_id) if out.chat_id.lstrip("-").isdigit() else out.chat_id
            throttle.wait(out.chat_id)
            try:
                client.send_message(chat, out.text, reply_markup=markup)
                result.sent += 1
            except TelegramError as error:
                logger.warning("application review reminder failed", extra={"kind": error.kind})
                result.failed += 1
                result.errors[error.kind] = result.errors.get(error.kind, 0) + 1
                if error.kind == RATE_LIMITED and error.retry_after:
                    throttle.pause(error.retry_after)
                with session_factory() as session:
                    if error.kind in (BLOCKED, INVALID_CHAT):
                        mark_channel_unreachable(
                            session, channel_id=out.channel_id, reason=error.kind, now=clock()
                        )
                    elif not error.permanent:
                        _mark(session, out.user_id, out.before)  # the next run tries again
                    session.commit()
        if after is None:
            break
    return result

"""Can users who turned alerts on receive them? (D-106)

Read-only, from rows that exist anyway: the two alert tasks' last results and the
notifications' last errors. It never changes a retry, a lease or a notification.

Every problem has a category, because each needs somebody else to act:

* ``configuration``: SCREED cannot use its bot. The owner has to act.
* ``permanent``: Telegram refuses this chat or this message. A retry cannot help.
* ``transient``: a flood limit, an outage or an interrupted run. Retries go on.
* ``unknown``: Telegram did not say whether it took the message. It may have arrived,
  so it is never sent again (D-097).

A problem ends when there is evidence about its own cause: a later delivery to the
same user, a chat that works again, or a run that succeeded. A message Telegram
refused because of its content stays for ``WINDOW``: another message getting through
does not show that it is fixed.

The report holds codes and counts only: no user, job, address or error text.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, not_, or_, select
from sqlalchemy.orm import Session, aliased

from screed_api.models import (
    Notification,
    NotificationChannel,
    ScheduledTask,
    User,
    UserNotificationSettings,
)
from screed_api.telegram.client import (
    BAD_REQUEST,
    BLOCKED,
    CONFIGURATION,
    INVALID_CHAT,
    INVALID_FORMAT,
    PERMANENT_KINDS,
    UNKNOWN_OUTCOME,
)

GENERATE, DELIVER = "notifications:generate", "notifications:deliver"
#: How the delivery task's error starts (``worker.tasks``).
NOT_CONFIGURED = "telegram_not_configured"
ALERTS_OFF = "alerts_off"
TOKEN_REJECTED = "telegram rejected the bot token"
#: A lost alert is reported for this long unless its problem ends earlier.
WINDOW = timedelta(hours=24)

#: Reason codes for admin health and the monitor.
SWITCHED_OFF, MISCONFIGURED, REJECTED, DELAYED, UNCONFIRMED = (
    "alerts_switched_off",
    "alerts_misconfigured",
    "alerts_rejected",
    "alerts_delayed",
    "alerts_unconfirmed",
)
IMPACT = {
    SWITCHED_OFF: "Alerts are switched off for everyone, also for users who turned them on.",
    MISCONFIGURED: "No alert can be sent. Queued alerts wait and expire if this lasts.",
    REJECTED: "Telegram refused these alerts for good. They are not sent again.",
    DELAYED: "Alerts are late. SCREED tries again until they expire or run out of attempts.",
    UNCONFIRMED: "These alerts may have arrived. They are not sent again and stay in the app.",
}
QUEUED = ("pending", "retrying", "processing")
LOST = ("failed", "expired")


@dataclass(frozen=True)
class Problem:
    reason: str
    category: str  # "configuration" | "permanent" | "transient" | "unknown"
    cause: str
    task: str
    affected_users: int
    alerts_waiting: int = 0
    alerts_lost: int = 0
    alerts_unconfirmed: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {**self.__dict__, "impact": IMPACT[self.reason]}


def _wants_alerts() -> Any:
    return and_(User.status == "active", UserNotificationSettings.enabled.is_(True))


def _has_chat(user_id: Any) -> Any:
    return (
        select(NotificationChannel.id)
        .where(
            NotificationChannel.user_id == user_id,
            NotificationChannel.channel == "telegram",
            NotificationChannel.status == "active",
        )
        .exists()
    )


def _reachable_users(session: Session) -> int:
    return session.scalar(
        select(func.count())
        .select_from(UserNotificationSettings)
        .join(User, User.id == UserNotificationSettings.user_id)
        .where(_wants_alerts(), _has_chat(UserNotificationSettings.user_id))
    )


def _alert_tasks(session: Session) -> dict[str, ScheduledTask]:
    rows = session.scalars(
        select(ScheduledTask).where(ScheduledTask.task_key.in_((GENERATE, DELIVER)))
    )
    return {t.task_key: t for t in rows}


def _is_off(task: ScheduledTask | None) -> bool:
    return task is None or not task.enabled or (task.last_error or "").startswith(ALERTS_OFF)


def _delivery_state(task: ScheduledTask | None) -> str:
    """What the last worker run left behind, also while nobody has alerts on."""
    if task is None or _is_off(task):
        return "switched_off"
    error = (task.last_error or "") if task.last_status in ("failed", "skipped") else ""
    if error.startswith(NOT_CONFIGURED):
        return "not_configured"
    if error.startswith(TOKEN_REJECTED):
        return "token_rejected"
    return "failing" if task.last_status == "failed" else "on"


def _task_problems(tasks: dict[str, ScheduledTask], reachable: int) -> list[Problem]:
    problems = []
    for key in (GENERATE, DELIVER):
        task = tasks.get(key)
        if task is None or _is_off(task):
            if reachable:
                problems.append(
                    Problem(SWITCHED_OFF, "configuration", "task_disabled", key, reachable)
                )
        elif task.last_status in ("failed", "skipped"):
            error = task.last_error or ""
            if error.startswith(NOT_CONFIGURED):
                # Reported before it touches anyone: the switch says alerts should work.
                cause = NOT_CONFIGURED
            elif error.startswith(TOKEN_REJECTED):
                cause = "telegram_token_rejected"
            else:
                if reachable:
                    problems.append(Problem(DELAYED, "transient", "task_failed", key, reachable))
                continue
            problems.append(Problem(MISCONFIGURED, "configuration", cause, key, reachable))
    return problems


def _delivery_problems(session: Session, now: datetime) -> list[Problem]:
    n, later = Notification, aliased(Notification)
    code = n.last_error_code
    delivered_since = (
        select(later.id)
        .where(later.user_id == n.user_id, later.status == "sent", later.sent_at > n.updated_at)
        .exists()
    )
    chat_gone, bad_message = (
        code.in_((BLOCKED, INVALID_CHAT)),
        code.in_((INVALID_FORMAT, BAD_REQUEST)),
    )
    ended = or_(
        and_(chat_gone, _has_chat(n.user_id)),
        and_(not_(chat_gone), not_(bad_message), delivered_since),
    )
    rows = session.execute(
        select(
            code,
            func.count(n.user_id.distinct()),
            func.count().filter(n.status.in_(QUEUED)),
            func.count().filter(n.status.in_(LOST)),
        )
        .join(User, User.id == n.user_id)
        .join(UserNotificationSettings, UserNotificationSettings.user_id == n.user_id)
        .where(
            _wants_alerts(),
            code.is_not(None),
            or_(n.status.in_(QUEUED), and_(n.status.in_(LOST), n.updated_at > now - WINDOW)),
            not_(ended),
        )
        .group_by(code)
        .order_by(code)
    ).all()
    problems = []
    for cause, users, waiting, lost in rows:
        if cause == CONFIGURATION:
            reason, category, cause = MISCONFIGURED, "configuration", "telegram_token_rejected"
        elif cause in PERMANENT_KINDS:
            reason, category = REJECTED, "permanent"
        elif cause == UNKNOWN_OUTCOME:
            problems.append(
                Problem(UNCONFIRMED, "unknown", cause, DELIVER, users, alerts_unconfirmed=lost)
            )
            continue
        else:
            reason, category = DELAYED, "transient"
        problems.append(Problem(reason, category, cause, DELIVER, users, waiting, lost))
    return problems


def alert_health(session: Session, now: datetime) -> tuple[list[str], dict[str, Any]]:
    """Reason codes (each once) and the report for the admin health response."""
    reachable = _reachable_users(session)
    tasks = _alert_tasks(session)
    problems = _task_problems(tasks, reachable) + _delivery_problems(session, now)
    return list(dict.fromkeys(p.reason for p in problems)), {
        "status": "degraded" if problems else "ok",
        "delivery": _delivery_state(tasks.get(DELIVER)),
        "users_with_alerts": reachable,
        "problems": [p.as_dict() for p in problems],
    }

"""Hourly notification housekeeping (``notifications:maintenance``): expire
overdue rows, recover abandoned leases, prune bounded logs and report queue
health. Runs whether or not Telegram is configured."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from screed_api.config import Settings
from screed_api.models import (
    ApplicationReminder,
    Notification,
    NotificationChannel,
    NotificationTransition,
    TelegramLinkChallenge,
    TelegramUpdate,
)
from screed_api.models.notification import TERMINAL_STATUSES
from screed_api.notifications.delivery import expire_due, recover_leases
from screed_api.notifications.outcomes import SENDING
from screed_api.telegram.client import UNKNOWN_OUTCOME

TELEGRAM_UPDATE_RETENTION = timedelta(days=7)
LINK_CHALLENGE_RETENTION = timedelta(days=30)
TRANSITION_RETENTION = timedelta(days=90)


def queue_health(session: Session, now: datetime) -> dict[str, Any]:
    counts = dict(
        session.execute(
            select(Notification.status, func.count()).group_by(Notification.status)
        ).all()
    )
    oldest_due = session.scalar(
        select(func.min(Notification.scheduled_at)).where(
            Notification.status.in_(("pending", "retrying")), Notification.scheduled_at <= now
        )
    )
    stale_leases = session.scalar(
        select(func.count()).where(
            Notification.status == "processing", Notification.lease_expires_at < now
        )
    )
    day_ago = now - timedelta(hours=24)
    sent_24h = session.scalar(
        select(func.count()).where(Notification.status == "sent", Notification.sent_at > day_ago)
    )
    failed_24h = dict(
        session.execute(
            select(Notification.last_error_code, func.count())
            .where(Notification.status == "failed", Notification.updated_at > day_ago)
            .group_by(Notification.last_error_code)
        ).all()
    )
    channels = dict(
        session.execute(
            select(NotificationChannel.status, func.count()).group_by(NotificationChannel.status)
        ).all()
    )
    return {
        "by_status": counts,
        "due_backlog_oldest_seconds": int((now - oldest_due).total_seconds()) if oldest_due else 0,
        "stale_leases": stale_leases,
        "sent_last_24h": sent_24h,
        "failed_last_24h_by_error": {str(k): v for k, v in failed_24h.items()},
        "channels_by_status": channels,
    }


def reminder_health(session: Session, now: datetime) -> dict[str, Any]:
    """Application reminders for operators: counts, ages and reason codes only,
    nothing about whom or what they concern."""
    r = ApplicationReminder
    day_ago = now - timedelta(hours=24)
    queued = r.status.in_(("pending", "retrying"))
    unknown = r.last_error_code == UNKNOWN_OUTCOME

    def by_reason(status: str) -> dict[str, int]:
        rows = session.execute(
            select(r.status_reason, func.count())
            .where(r.status == status, r.updated_at > day_ago)
            .group_by(r.status_reason)
        )
        return {str(reason): count for reason, count in rows}

    counts = session.execute(
        select(
            func.min(r.deliver_at).filter(queued, r.deliver_at <= now).label("oldest_due"),
            func.count().filter(queued, r.deliver_at <= now).label("due"),
            func.count()
            .filter(r.status == "processing", r.lease_expires_at < now)
            .label("stale_leases"),
            func.count()
            .filter(r.status == "processing", r.status_reason == SENDING)
            .label("being_sent"),
            func.count().filter(queued, unknown).label("repeats_queued"),
            func.count().filter(r.created_at > day_ago).label("created"),
            func.count().filter(r.status == "sent", r.sent_at > day_ago).label("sent"),
            func.count().filter(unknown, r.updated_at > day_ago).label("unknown"),
            func.coalesce(
                func.sum(r.attempt_count - 1).filter(r.attempt_count > 1, r.updated_at > day_ago), 0
            ).label("retries"),
        )
    ).one()
    return {
        "by_status": dict(session.execute(select(r.status, func.count()).group_by(r.status)).all()),
        "due": counts.due,
        "due_backlog_oldest_seconds": (
            int((now - counts.oldest_due).total_seconds()) if counts.oldest_due else 0
        ),
        "stale_leases": counts.stale_leases,
        "being_sent": counts.being_sent,
        "possible_repeats_queued": counts.repeats_queued,
        "created_last_24h": counts.created,
        "sent_last_24h": counts.sent,
        "retries_last_24h": int(counts.retries),
        "delivery_unknown_last_24h": counts.unknown,
        "failed_last_24h_by_reason": by_reason("failed"),
        "cancelled_last_24h_by_reason": by_reason("cancelled"),
        "expired_last_24h": sum(by_reason("expired").values()),
    }


def run_maintenance(session: Session, settings: Settings, now: datetime) -> dict[str, Any]:
    details: dict[str, Any] = {
        "recovered_leases": recover_leases(session, settings, now),
        "expired": expire_due(session, now),
    }
    details["pruned_telegram_updates"] = session.execute(
        delete(TelegramUpdate).where(TelegramUpdate.received_at < now - TELEGRAM_UPDATE_RETENTION)
    ).rowcount
    details["pruned_link_challenges"] = session.execute(
        delete(TelegramLinkChallenge).where(
            TelegramLinkChallenge.expires_at < now - LINK_CHALLENGE_RETENTION
        )
    ).rowcount
    details["pruned_transitions"] = session.execute(
        delete(NotificationTransition).where(NotificationTransition.at < now - TRANSITION_RETENTION)
    ).rowcount
    details["pruned_notifications"] = session.execute(
        delete(Notification).where(
            Notification.status.in_(TERMINAL_STATUSES),
            Notification.updated_at < now - timedelta(days=settings.notify_history_retention_days),
        )
    ).rowcount
    details["health"] = queue_health(session, now)
    details["reminder_health"] = reminder_health(session, now)
    return details

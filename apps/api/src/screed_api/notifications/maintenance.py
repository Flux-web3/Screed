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
    Notification,
    NotificationChannel,
    NotificationTransition,
    TelegramLinkChallenge,
    TelegramUpdate,
)
from screed_api.models.notification import TERMINAL_STATUSES
from screed_api.notifications.delivery import expire_due, recover_leases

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
    return details

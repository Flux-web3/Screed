"""Notification delivery: claim → re-check → send (outside any transaction) →
record the outcome.

Guarantees and limits
---------------------
* A notification is marked ``sent`` only after Telegram returned a message id.
* Claims use ``FOR UPDATE SKIP LOCKED`` and a lease (``lease_owner``,
  ``lease_expires_at``), so several workers never send the same row
  concurrently. Every outcome update is guarded by
  ``status = 'processing' AND lease_owner = <this worker>``.
* No database transaction is open while Telegram is called.
* Delivery is **at-least-once**, not exactly-once: if a worker crashes after
  Telegram accepted a message but before the outcome was committed, the lease
  expires and the row is retried (``lease_expired``), which can duplicate that
  one message. The window is one HTTP round trip plus one short commit.
* Everything is re-checked at claim time (account active, alerts enabled and
  not paused, an active channel, the job still open, quiet hours, the rolling
  24-hour cap) and the channel is re-checked again just before each send, so
  unlinking stops deliveries that are queued or already claimed.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from screed_api.config import Settings
from screed_api.models import Job, Notification, NotificationChannel, User, UserNotificationSettings
from screed_api.models.notification import QUEUED_STATUSES
from screed_api.notifications import schedule
from screed_api.notifications.cards import load_cards
from screed_api.notifications.render import (
    MAX_DIGEST_ITEMS,
    AlertItem,
    OutboundMessage,
    render_alert,
    render_digest,
)
from screed_api.notifications.service import log_transitions, mark_channel_unreachable
from screed_api.telegram.client import (
    BLOCKED,
    CONFIGURATION,
    INVALID_CHAT,
    RATE_LIMITED,
    SendThrottle,
    TelegramClient,
    TelegramError,
)

logger = logging.getLogger(__name__)

CAP_RECHECK = timedelta(hours=1)


@dataclass
class DeliveryResult:
    claimed: int = 0
    messages: int = 0
    sent: int = 0
    retrying: int = 0
    failed: int = 0
    cancelled: int = 0
    expired: int = 0
    rescheduled: int = 0
    released: int = 0
    lost_leases: int = 0
    recovered_leases: int = 0
    stopped: str | None = None
    errors: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items()}


@dataclass
class Outbound:
    chat_id: str
    channel_id: UUID
    user_id: UUID
    message: OutboundMessage
    attempts: dict[UUID, int]


def _chat(address: str) -> int | str:
    return int(address) if address.lstrip("-").isdigit() else address


def _transition(
    n: Notification, to: str, reason: str, now: datetime, out: list[dict[str, Any]], **details: Any
) -> None:
    out.append(
        {
            "notification_id": n.id,
            "from_status": n.status,
            "to_status": to,
            "reason": reason,
            "attempt": n.attempt_count,
            "at": now,
            "details": details,
        }
    )
    n.status, n.status_reason, n.updated_at = to, reason, now


# --- recovery and expiry --------------------------------------------------------------


def recover_leases(session: Session, settings: Settings, now: datetime) -> int:
    """Processing rows whose lease ran out (worker crash or timeout) become
    retryable again; possibly a duplicate send, see module docstring."""
    rows = session.scalars(
        select(Notification)
        .where(Notification.status == "processing", Notification.lease_expires_at < now)
        .with_for_update(skip_locked=True)
        .limit(1000)
    ).all()
    transitions: list[dict[str, Any]] = []
    for n in rows:
        exhausted = n.attempt_count >= settings.notify_max_attempts
        expired = n.expires_at <= now
        to = "failed" if exhausted else "expired" if expired else "retrying"
        reason = "attempts_exhausted" if exhausted else "expired" if expired else "lease_expired"
        _transition(n, to, reason, now, transitions, lease_owner=n.lease_owner)
        n.lease_owner = n.lease_expires_at = None
        if to == "retrying":
            n.scheduled_at = now
        if to == "failed":
            n.last_error_code = "lease_expired"
    log_transitions(session, transitions)
    return len(rows)


def expire_due(session: Session, now: datetime, limit: int = 5000) -> int:
    rows = session.scalars(
        select(Notification)
        .where(Notification.status.in_(QUEUED_STATUSES), Notification.expires_at <= now)
        .with_for_update(skip_locked=True)
        .limit(limit)
    ).all()
    transitions: list[dict[str, Any]] = []
    for n in rows:
        _transition(n, "expired", "expired", now, transitions)
    log_transitions(session, transitions)
    return len(rows)


# --- claim -------------------------------------------------------------------------------


def claim(
    session: Session,
    settings: Settings,
    now: datetime,
    worker_id: str,
    limit: int,
    result: DeliveryResult,
) -> list[Outbound]:
    """Lock due rows, re-check them, lease the deliverable ones and render
    their messages. Runs in the caller's (short) transaction."""
    due = session.scalars(
        select(Notification)
        .where(Notification.status.in_(QUEUED_STATUSES), Notification.scheduled_at <= now)
        .order_by(Notification.scheduled_at, Notification.id)
        .with_for_update(skip_locked=True)
        .limit(limit)
    ).all()
    if not due:
        return []
    user_ids = {n.user_id for n in due}
    job_ids = {n.job_id for n in due}
    users = dict(session.execute(select(User.id, User.status).where(User.id.in_(user_ids))).all())
    prefs = {
        row.user_id: row
        for row in session.scalars(
            select(UserNotificationSettings).where(UserNotificationSettings.user_id.in_(user_ids))
        )
    }
    channels = {
        c.user_id: c
        for c in session.scalars(
            select(NotificationChannel).where(
                NotificationChannel.user_id.in_(user_ids),
                NotificationChannel.channel == "telegram",
                NotificationChannel.status == "active",
            )
        )
    }
    jobs = {
        row.id: row
        for row in session.execute(
            select(Job.id, Job.status, Job.closes_at).where(Job.id.in_(job_ids))
        ).all()
    }
    window_start = now - timedelta(hours=24)
    used = defaultdict(
        int,
        session.execute(
            select(Notification.user_id, func.count())
            .where(
                Notification.user_id.in_(user_ids),
                ((Notification.status == "sent") & (Notification.sent_at > window_start))
                | (Notification.status == "processing"),
            )
            .group_by(Notification.user_id)
        ).all(),
    )

    transitions: list[dict[str, Any]] = []
    leased: list[tuple[Notification, schedule.EffectiveSettings, NotificationChannel]] = []

    def reschedule(n: Notification, when: datetime, reason: str) -> None:
        if when >= n.expires_at:
            _transition(n, "expired", reason, now, transitions)
            result.expired += 1
            return
        _transition(n, "scheduled", reason, now, transitions)
        n.scheduled_at = when
        result.rescheduled += 1

    def cancel(n: Notification, reason: str) -> None:
        _transition(n, "cancelled", reason, now, transitions)
        result.cancelled += 1

    for n in due:
        eff = schedule.effective(prefs.get(n.user_id), settings)
        job = jobs.get(n.job_id)
        channel = channels.get(n.user_id)
        if n.expires_at <= now:
            _transition(n, "expired", "expired", now, transitions)
            result.expired += 1
        elif users.get(n.user_id) != "active":
            cancel(n, "account_inactive")
        elif channel is None:
            cancel(n, "no_active_channel")
        elif not eff.enabled:
            cancel(n, "alerts_disabled")
        elif (
            job is None
            or job.status != "open"
            or (job.closes_at is not None and job.closes_at <= now)
        ):
            cancel(n, "job_closed")
        elif eff.is_paused(now):
            assert eff.paused_until is not None
            reschedule(n, eff.paused_until, "paused")
        elif schedule.in_quiet_hours(now, eff):
            reschedule(n, schedule.quiet_hours_end(now, eff), "quiet_hours")
        elif used[n.user_id] >= eff.max_per_day:
            when = (
                now + CAP_RECHECK
                if eff.frequency == "immediate"
                else schedule.next_digest(now, eff)
            )
            reschedule(n, when, "daily_cap")
        else:
            used[n.user_id] += 1
            _transition(n, "processing", "claimed", now, transitions, worker=worker_id)
            n.attempt_count += 1
            n.last_attempt_at = now
            n.lease_owner = worker_id
            n.lease_expires_at = now + timedelta(seconds=settings.notify_lease_seconds)
            n.channel_id = channel.id
            leased.append((n, eff, channel))
            result.claimed += 1
    log_transitions(session, transitions)
    session.flush()

    cards = load_cards(session, {n.job_id for n, _, _ in leased})
    outbound: list[Outbound] = []
    digests: dict[UUID, list[tuple[Notification, AlertItem]]] = defaultdict(list)
    for n, eff, channel in leased:
        item = AlertItem(
            job=cards[n.job_id],
            score=n.score,
            category=str(n.eligibility.get("category", "")),
            matched=tuple(n.eligibility.get("reasons") or ()),
            kind=n.kind,
        )
        if eff.frequency == "immediate":
            message = render_alert(item, web_url=settings.public_web_url)
            message.notification_ids = [n.id]
            outbound.append(
                Outbound(channel.address, channel.id, n.user_id, message, {n.id: n.attempt_count})
            )
        else:
            digests[n.user_id].append((n, item))
    for user_id, entries in digests.items():
        channel = channels[user_id]
        frequency = schedule.effective(prefs.get(user_id), settings).frequency
        for start in range(0, len(entries), MAX_DIGEST_ITEMS):
            part = entries[start : start + MAX_DIGEST_ITEMS]
            message = render_digest([item for _, item in part], frequency=frequency)
            message.notification_ids = [n.id for n, _ in part]
            outbound.append(
                Outbound(
                    channel.address,
                    channel.id,
                    user_id,
                    message,
                    {n.id: n.attempt_count for n, _ in part},
                )
            )
    return outbound


# --- outcome recording ---------------------------------------------------------------------


def _leased(session: Session, ids: list[UUID], worker_id: str) -> list[Notification]:
    return list(
        session.scalars(
            select(Notification)
            .where(
                Notification.id.in_(ids),
                Notification.status == "processing",
                Notification.lease_owner == worker_id,
            )
            .with_for_update()
        )
    )


def record_sent(
    session: Session,
    out: Outbound,
    worker_id: str,
    message_id: int,
    now: datetime,
    result: DeliveryResult,
) -> None:
    rows = _leased(session, out.message.notification_ids, worker_id)
    result.lost_leases += len(out.message.notification_ids) - len(rows)
    transitions: list[dict[str, Any]] = []
    for n in rows:
        _transition(n, "sent", "delivered", now, transitions, message_id=message_id)
        n.sent_at = now
        n.provider_message_id = str(message_id)
        n.lease_owner = n.lease_expires_at = None
        n.last_error_code = n.last_error = None
        result.sent += 1
    log_transitions(session, transitions)
    session.execute(
        update(NotificationChannel)
        .where(NotificationChannel.id == out.channel_id)
        .values(last_delivered_at=now)
    )


def record_failure(
    session: Session,
    settings: Settings,
    out: Outbound,
    worker_id: str,
    error: TelegramError,
    now: datetime,
    result: DeliveryResult,
) -> None:
    rows = _leased(session, out.message.notification_ids, worker_id)
    result.lost_leases += len(out.message.notification_ids) - len(rows)
    result.errors[error.kind] = result.errors.get(error.kind, 0) + 1
    transitions: list[dict[str, Any]] = []
    for n in rows:
        n.last_error_code = error.kind
        n.last_error = error.description[:300]
        n.lease_owner = n.lease_expires_at = None
        if error.kind == RATE_LIMITED:
            # Telegram's flood control is not a failure of this notification.
            n.attempt_count = max(0, n.attempt_count - 1)
        if error.permanent:
            _transition(n, "failed", error.kind, now, transitions, status=error.status)
            result.failed += 1
        elif n.attempt_count >= settings.notify_max_attempts:
            _transition(n, "failed", "attempts_exhausted", now, transitions, last=error.kind)
            result.failed += 1
        else:
            when = now + schedule.retry_delay(n.attempt_count, settings, error.retry_after)
            if when >= n.expires_at:
                _transition(n, "expired", f"expired_after_{error.kind}", now, transitions)
                result.expired += 1
            else:
                _transition(n, "retrying", error.kind, now, transitions, retry_at=when.isoformat())
                n.scheduled_at = when
                result.retrying += 1
    log_transitions(session, transitions)
    if error.kind in (BLOCKED, INVALID_CHAT):
        mark_channel_unreachable(session, channel_id=out.channel_id, reason=error.kind, now=now)


def release(
    session: Session,
    out: Outbound,
    worker_id: str,
    now: datetime,
    reason: str,
    result: DeliveryResult,
    *,
    when: datetime | None = None,
    cancel: bool = False,
) -> None:
    """Hand claimed but unsent rows back (backpressure, shutdown) or cancel
    them (channel gone). The attempt is not counted."""
    rows = _leased(session, out.message.notification_ids, worker_id)
    transitions: list[dict[str, Any]] = []
    for n in rows:
        n.lease_owner = n.lease_expires_at = None
        n.attempt_count = max(0, n.attempt_count - 1)
        if cancel:
            _transition(n, "cancelled", reason, now, transitions)
            result.cancelled += 1
        else:
            _transition(n, "pending", reason, now, transitions)
            n.scheduled_at = when or now
            result.released += 1
    log_transitions(session, transitions)


def _channel_still_active(session: Session, out: Outbound) -> bool:
    return (
        session.scalar(
            select(NotificationChannel.id).where(
                NotificationChannel.id == out.channel_id,
                NotificationChannel.status == "active",
                NotificationChannel.address == out.chat_id,
            )
        )
        is not None
    )


# --- run ------------------------------------------------------------------------------------


def deliver(
    session_factory: Callable[[], Session],
    settings: Settings,
    client: TelegramClient,
    *,
    clock: Callable[[], datetime],
    worker_id: str,
    throttle: SendThrottle,
    remaining: Callable[[], float],
) -> DeliveryResult:
    """Deliver due notifications until none are due, ``NOTIFY_DELIVERY_MAX_PER_RUN``
    is reached or the time budget (``remaining()`` seconds) runs out."""
    result = DeliveryResult()
    with session_factory() as session:
        result.recovered_leases = recover_leases(session, settings, clock())
        session.commit()
    while result.claimed < settings.notify_delivery_max_per_run:
        if remaining() <= 0:
            result.stopped = "time_budget"
            break
        with session_factory() as session:
            batch = claim(
                session,
                settings,
                clock(),
                worker_id,
                min(
                    settings.notify_claim_batch_size,
                    settings.notify_delivery_max_per_run - result.claimed,
                ),
                result,
            )
            session.commit()
        if not batch:
            break
        if not _send_batch(
            session_factory, settings, client, batch, clock, worker_id, throttle, remaining, result
        ):
            break
    return result


def _send_batch(
    session_factory: Callable[[], Session],
    settings: Settings,
    client: TelegramClient,
    batch: list[Outbound],
    clock: Callable[[], datetime],
    worker_id: str,
    throttle: SendThrottle,
    remaining: Callable[[], float],
    result: DeliveryResult,
) -> bool:
    """Send one claimed batch; False when the run must stop."""
    unreachable: set[str] = set()
    for index, out in enumerate(batch):
        stop = None
        if remaining() <= throttle.paused_for() + 1:
            stop = "backpressure"
        if stop:
            result.stopped = stop
            with session_factory() as session:
                when = clock() + timedelta(seconds=throttle.paused_for())
                for rest in batch[index:]:
                    release(session, rest, worker_id, clock(), stop, result, when=when)
                session.commit()
            return False
        with session_factory() as session:
            if out.chat_id in unreachable or not _channel_still_active(session, out):
                release(session, out, worker_id, clock(), "channel_inactive", result, cancel=True)
                session.commit()
                continue
        throttle.wait(out.chat_id)
        result.messages += 1
        try:
            sent = client.send_message(
                _chat(out.chat_id), out.message.text, reply_markup=out.message.reply_markup
            )
        except TelegramError as error:
            logger.warning(
                "telegram delivery failed",
                extra={
                    "kind": error.kind,
                    "status": error.status,
                    "notifications": len(out.message.notification_ids),
                },
            )
            if error.kind == RATE_LIMITED and error.retry_after:
                throttle.pause(error.retry_after)
            with session_factory() as session:
                record_failure(session, settings, out, worker_id, error, clock(), result)
                session.commit()
            if error.kind in (BLOCKED, INVALID_CHAT):
                unreachable.add(out.chat_id)
            if error.kind == CONFIGURATION:
                # A wrong or revoked token affects every message: stop and hand back.
                result.stopped = "configuration_error"
                with session_factory() as session:
                    for rest in batch[index + 1 :]:
                        release(
                            session,
                            rest,
                            worker_id,
                            clock(),
                            "configuration_error",
                            result,
                            when=clock() + timedelta(seconds=settings.notify_retry_max_seconds),
                        )
                    session.commit()
                return False
            continue
        with session_factory() as session:
            record_sent(session, out, worker_id, sent.message_id, clock(), result)
            session.commit()
    return True

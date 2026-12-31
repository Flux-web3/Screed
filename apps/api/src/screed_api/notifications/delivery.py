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
  not paused, an active channel, the job still offered (``catalogue.freshness``) and not hidden by
  the user, quiet hours) and the channel is re-checked again just before each send, so
  unlinking stops deliveries that are queued or already claimed.
* Update alerts (``job_updated``) are re-checked further: the material
  changes are recomputed against the last delivered snapshot (cancelled as
  ``change_reverted`` when nothing differs any more, otherwise the latest
  changes are shown), and the match must be *current* — recalculated for the
  job's present content — and still above the threshold. A stale match waits
  for the matching worker (``awaiting_rescore``); a match that no longer
  qualifies cancels the alert (``no_longer_matching``).
* Every claimed notification stores the job's material facts as rendered
  (``job_facts``), the baseline for later update alerts.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import bindparam, func, select, text, update
from sqlalchemy.dialects.postgresql import ARRAY, distinct_on
from sqlalchemy.orm import Session, aliased
from sqlalchemy.types import Uuid

from screed_api.catalogue.evidence import withdrawn_episodes
from screed_api.catalogue.freshness import availability
from screed_api.catalogue.not_interested import SILENCING
from screed_api.config import Settings
from screed_api.matching.engine import DEFAULT_CONFIG
from screed_api.models import Job, Notification, NotificationChannel, User, UserNotificationSettings
from screed_api.models.notification import QUEUED_STATUSES
from screed_api.notifications import facts, schedule
from screed_api.notifications.cards import load_cards
from screed_api.notifications.render import (
    AlertItem,
    OutboundMessage,
    digest_parts,
    render_alert,
    render_digest,
)
from screed_api.notifications.saved_searches import NEVER_TOLD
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

#: Every stored match of the users' active profiles for the given jobs, with
#: whether it is current (recalculated for the job's present content and the
#: profile's present criteria) and whether it qualifies for an alert.
MATCH_STATE = text(
    """
    SELECT m.user_id, m.job_id, m.id AS match_id, m.preference_id, m.score, m.category,
        m.explanation -> 'matched' AS matched, m.computed_at,
        (m.model_version = :model_version
         AND m.preference_fingerprint = p.fingerprint
         AND m.job_version = j.content_changed_at) AS is_current,
        (m.category IN ('strong', 'partial')
         AND m.score >= coalesce((p.notifications ->> 'min_score')::int, s.min_score,
                                 :default_min)
         AND coalesce((p.notifications ->> 'include_in_alerts')::boolean, true)
         AND (coalesce(jsonb_array_length(p.notifications -> 'job_functions'), 0) = 0
              OR j.job_function IN (
                  SELECT jsonb_array_elements_text(p.notifications -> 'job_functions'))))
            AS qualifies
    FROM job_matches m
    JOIN preference_profiles p ON p.id = m.preference_id AND p.user_id = m.user_id
    JOIN jobs j ON j.id = m.job_id
    LEFT JOIN user_notification_settings s ON s.user_id = m.user_id
    WHERE m.user_id = ANY(:user_ids) AND m.job_id = ANY(:job_ids) AND p.is_active
    """
).bindparams(
    bindparam("user_ids", type_=ARRAY(Uuid(as_uuid=True))),
    bindparam("job_ids", type_=ARRAY(Uuid(as_uuid=True))),
)


def _baselines(
    session: Session, pairs: set[tuple[UUID, UUID]]
) -> dict[tuple[UUID, UUID], dict[str, Any]]:
    """The facts snapshot of the latest delivered alert per (user, job)."""
    if not pairs:
        return {}
    rows = session.execute(
        select(Notification.user_id, Notification.job_id, Notification.job_facts)
        .where(
            Notification.user_id.in_({u for u, _ in pairs}),
            Notification.job_id.in_({j for _, j in pairs}),
            Notification.status == "sent",
            Notification.job_facts.is_not(None),
        )
        .order_by(Notification.user_id, Notification.job_id, Notification.sent_at.desc())
        .ext(distinct_on(Notification.user_id, Notification.job_id))
    ).all()
    return {(r.user_id, r.job_id): r.job_facts for r in rows if (r.user_id, r.job_id) in pairs}


def _match_states(
    session: Session, settings: Settings, pairs: set[tuple[UUID, UUID]]
) -> dict[tuple[UUID, UUID], list[Any]]:
    if not pairs:
        return {}
    rows = session.execute(
        MATCH_STATE,
        {
            "user_ids": list({u for u, _ in pairs}),
            "job_ids": list({j for _, j in pairs}),
            "model_version": DEFAULT_CONFIG.version,
            "default_min": settings.notify_default_min_score,
        },
    ).all()
    states: dict[tuple[UUID, UUID], list[Any]] = defaultdict(list)
    for row in rows:
        if (row.user_id, row.job_id) in pairs:
            states[(row.user_id, row.job_id)].append(row)
    return states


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
    waiting = aliased(Notification)
    waiting_since = (
        select(func.min(waiting.scheduled_at))
        .where(
            waiting.user_id == Notification.user_id,
            waiting.status.in_(QUEUED_STATUSES),
            waiting.scheduled_at <= now,
        )
        .correlate(Notification)
        .scalar_subquery()
    )
    due = session.scalars(
        select(Notification)
        .where(Notification.status.in_(QUEUED_STATUSES), Notification.scheduled_at <= now)
        # The user who has waited longest first, with their alerts together so they
        # fit in as few messages as possible, best match on top.
        .order_by(waiting_since, Notification.user_id, Notification.score.desc(), Notification.id)
        .with_for_update(skip_locked=True)
        .limit(limit)
    ).all()
    if not due:
        return []
    if len(due) == limit:
        # The batch may end in the middle of a user's alerts. Take the rest of
        # them too, so that the batch size never splits a consolidated message.
        due = [
            *due,
            *session.scalars(
                select(Notification)
                .where(
                    Notification.status.in_(QUEUED_STATUSES),
                    Notification.scheduled_at <= now,
                    Notification.user_id == due[-1].user_id,
                    Notification.id.not_in([n.id for n in due]),
                )
                .order_by(Notification.score.desc(), Notification.id)
                .with_for_update(skip_locked=True)
            ),
        ]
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
    jobs = {job.id: job for job in session.scalars(select(Job).where(Job.id.in_(job_ids)))}
    silenced = [(mark.pairs(session, user_ids), reason) for mark, reason in SILENCING]
    withdrawn = withdrawn_episodes(session, job_ids)
    update_pairs = {(n.user_id, n.job_id) for n in due if n.kind == "job_updated"}
    baselines = _baselines(session, update_pairs)
    match_states = _match_states(session, settings, update_pairs)

    transitions: list[dict[str, Any]] = []
    leased: list[Notification] = []

    def reschedule(n: Notification, when: datetime, reason: str) -> None:
        if when >= n.expires_at:
            _transition(n, "expired", reason, now, transitions)
            result.expired += 1
            return
        if n.status == "scheduled" and n.status_reason == reason:
            n.updated_at = now  # still waiting for the same thing: nothing new to log
        else:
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
        elif (n.job_id, n.episode_key) in withdrawn:
            cancel(n, NEVER_TOLD)
        elif availability(job, now) != "active":
            cancel(n, "job_aged_out")
        elif reason := next((r for pairs, r in silenced if (n.user_id, n.job_id) in pairs), None):
            cancel(n, reason)
        elif eff.is_paused(now):
            assert eff.paused_until is not None
            reschedule(n, eff.paused_until, "paused")
        elif n.kind == "job_updated" and not _refresh_update(
            n, jobs[n.job_id], baselines, match_states, settings, now, cancel, reschedule
        ):
            pass
        elif schedule.in_quiet_hours(now, eff):
            reschedule(n, schedule.quiet_hours_end(now, eff), "quiet_hours")
        else:
            _transition(n, "processing", "claimed", now, transitions, worker=worker_id)
            n.attempt_count += 1
            n.last_attempt_at = now
            n.lease_owner = worker_id
            n.lease_expires_at = now + timedelta(seconds=settings.notify_lease_seconds)
            n.channel_id = channel.id
            n.job_facts = facts.material_facts(jobs[n.job_id])
            leased.append(n)
            result.claimed += 1
    log_transitions(session, transitions)
    session.flush()

    cards = load_cards(session, {n.job_id for n in leased}, now)
    outbound: list[Outbound] = []
    # One message per user: everything due now goes out together, whatever the
    # frequency. There is no limit on how many jobs a user may hear about.
    due_by_user: dict[UUID, list[tuple[Notification, AlertItem]]] = defaultdict(list)
    for n in leased:
        item = AlertItem(
            job=cards[n.job_id],
            score=n.score,
            category=str(n.eligibility.get("category", "")),
            matched=tuple(n.eligibility.get("reasons") or ()),
            kind=n.kind,
            changes=tuple(n.eligibility.get("changes") or ()) if n.kind == "job_updated" else (),
        )
        due_by_user[n.user_id].append((n, item))
    for user_id, entries in due_by_user.items():
        channel = channels[user_id]
        frequency = schedule.effective(prefs.get(user_id), settings).frequency
        start = 0
        for size in digest_parts([item for _, item in entries], web_url=settings.public_web_url):
            part = entries[start : start + size]
            first, start = start + 1, start + size
            if len(entries) == 1 and frequency == "immediate":
                message = render_alert(part[0][1], web_url=settings.public_web_url)
            else:
                message = render_digest(
                    [item for _, item in part],
                    frequency=frequency,
                    web_url=settings.public_web_url,
                    first=first,
                    total=len(entries),
                )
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


def _refresh_update(
    n: Notification,
    job: Job,
    baselines: dict[tuple[UUID, UUID], dict[str, Any]],
    match_states: dict[tuple[UUID, UUID], list[Any]],
    settings: Settings,
    now: datetime,
    cancel: Callable[[Notification, str], None],
    reschedule: Callable[[Notification, datetime, str], None],
) -> bool:
    """Re-check a queued update alert; False when it was cancelled or rescheduled."""
    key = (n.user_id, n.job_id)
    changed = facts.changes(baselines.get(key), facts.material_facts(job))
    if not changed:
        cancel(n, "change_reverted")
        return False
    states = match_states.get(key, [])
    qualifying = [row for row in states if row.is_current and row.qualifies]
    if not qualifying:
        if any(not row.is_current for row in states):
            wait = timedelta(minutes=settings.notify_update_rescore_wait_minutes)
            reschedule(n, now + wait, "awaiting_rescore")
        else:
            cancel(n, "no_longer_matching")
        return False
    best = max(qualifying, key=lambda row: (row.score, row.computed_at))
    n.score = best.score
    n.match_id = best.match_id
    n.preference_id = best.preference_id
    n.eligibility = {
        **n.eligibility,
        "changes": changed,
        "score": best.score,
        "category": best.category,
        "preference_id": str(best.preference_id),
        "match_computed_at": best.computed_at.isoformat(),
        "reasons": list(best.matched or [])[:3],
    }
    return True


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

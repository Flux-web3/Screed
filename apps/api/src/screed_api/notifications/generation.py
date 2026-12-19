"""Notification generation: stored matches → queued notifications.

Runs in the worker (``notifications:generate``), never in a request. Users are
processed in keyset batches; each batch is one short database transaction with
no network I/O. Eligibility is decided in SQL (see ``CANDIDATES``) so a large
catalogue never has to be loaded into memory:

* the user is active, alerts are enabled and not paused, and an *active*
  Telegram channel exists;
* the profile is active, included in alerts, and its optional job-function
  filter accepts the job;
* the stored match is *current* (scoring model, preference fingerprint and job
  content version all match), its category is ``strong`` or ``partial`` (never
  ``insufficient_information``) and its score reaches the profile's minimum,
  else the account minimum, else ``NOTIFY_DEFAULT_MIN_SCORE``;
* the job is genuine (``is_synthetic = false``), ``open``, not past
  ``closes_at``, listed within ``NOTIFY_MAX_JOB_AGE_DAYS``, and has at least
  one listing still present at its source (so an apply link exists);
* no notification exists yet for the same (user, job, episode).

Episodes: ``first`` for a job's first listing period, ``reopen:<time>`` after
a closed job was listed again. A material content change does *not* start a
new episode (no re-alert for edits); the match is simply re-scored. Several
profiles matching one job yield one notification with the best score.

Only matches computed (or jobs reopened) since the user's watermark
``generated_through`` (minus one hour of overlap) are considered; changing
alert settings resets the watermark, so newly eligible matches are found.
Duplicates are impossible: ``uq_notifications_user_job_episode`` plus
``ON CONFLICT DO NOTHING``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import bindparam, select, text, update
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session
from sqlalchemy.types import Uuid

from screed_api.config import Settings
from screed_api.matching.engine import DEFAULT_CONFIG
from screed_api.models import Notification, NotificationChannel, User, UserNotificationSettings
from screed_api.notifications import schedule
from screed_api.notifications.render import TEMPLATE_VERSION
from screed_api.notifications.service import log_transitions

WATERMARK_OVERLAP = timedelta(hours=1)

CANDIDATES = text(
    """
    SELECT DISTINCT ON (m.user_id, m.job_id)
        m.id AS match_id, m.user_id, m.job_id, m.preference_id, m.score, m.category,
        m.explanation -> 'matched' AS matched, m.computed_at,
        j.reopened_at,
        coalesce((p.notifications ->> 'min_score')::int, s.min_score, :default_min) AS threshold,
        (p.notifications ->> 'min_score') IS NOT NULL AS profile_threshold,
        CASE WHEN j.reopened_at IS NULL THEN 'first'
             ELSE 'reopen:' || to_char(j.reopened_at AT TIME ZONE 'UTC',
                                       'YYYYMMDD"T"HH24MISS.US') END AS episode_key,
        EXISTS (SELECT 1 FROM notifications prior
                WHERE prior.user_id = m.user_id AND prior.job_id = m.job_id) AS has_prior
    FROM job_matches m
    JOIN user_notification_settings s ON s.user_id = m.user_id
    JOIN preference_profiles p ON p.id = m.preference_id AND p.user_id = m.user_id
    JOIN jobs j ON j.id = m.job_id
    WHERE m.user_id = ANY(:user_ids)
      AND p.is_active
      AND coalesce((p.notifications ->> 'include_in_alerts')::boolean, true)
      AND (coalesce(jsonb_array_length(p.notifications -> 'job_functions'), 0) = 0
           OR j.job_function IN (
               SELECT jsonb_array_elements_text(p.notifications -> 'job_functions')))
      AND m.model_version = :model_version
      AND m.preference_fingerprint = p.fingerprint
      AND m.job_version = j.content_changed_at
      AND m.category IN ('strong', 'partial')
      AND m.score >= coalesce((p.notifications ->> 'min_score')::int, s.min_score, :default_min)
      AND j.status = 'open'
      AND NOT j.is_synthetic
      AND (j.closes_at IS NULL OR j.closes_at > :now)
      AND j.listed_at >= :oldest_listing
      AND EXISTS (SELECT 1 FROM job_sources js
                  WHERE js.job_id = j.id AND js.missing_since IS NULL)
      AND (s.generated_through IS NULL
           OR m.computed_at > s.generated_through - :overlap
           OR j.reopened_at > s.generated_through - :overlap)
      AND NOT EXISTS (
          SELECT 1 FROM notifications n
          WHERE n.user_id = m.user_id AND n.job_id = m.job_id
            AND n.episode_key = CASE WHEN j.reopened_at IS NULL THEN 'first'
                 ELSE 'reopen:' || to_char(j.reopened_at AT TIME ZONE 'UTC',
                                           'YYYYMMDD"T"HH24MISS.US') END)
    ORDER BY m.user_id, m.job_id, m.score DESC, m.computed_at DESC
    LIMIT :limit
    """
).bindparams(bindparam("user_ids", type_=ARRAY(Uuid(as_uuid=True))))


@dataclass
class GenerationResult:
    users_scanned: int = 0
    candidates: int = 0
    created: int = 0
    duplicates: int = 0
    batches: int = 0
    truncated: bool = False
    by_kind: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "users_scanned": self.users_scanned,
            "candidates": self.candidates,
            "created": self.created,
            "duplicates": self.duplicates,
            "batches": self.batches,
            "truncated": self.truncated,
            "by_kind": self.by_kind,
        }


def _eligible_users(
    session: Session, now: datetime, after: UUID | None, limit: int
) -> list[UserNotificationSettings]:
    statement = (
        select(UserNotificationSettings)
        .join(User, User.id == UserNotificationSettings.user_id)
        .where(
            User.status == "active",
            UserNotificationSettings.enabled.is_(True),
            (UserNotificationSettings.paused_until.is_(None))
            | (UserNotificationSettings.paused_until <= now),
            select(NotificationChannel.id)
            .where(
                NotificationChannel.user_id == UserNotificationSettings.user_id,
                NotificationChannel.channel == "telegram",
                NotificationChannel.status == "active",
            )
            .exists(),
        )
        .order_by(UserNotificationSettings.user_id)
        .limit(limit)
    )
    if after is not None:
        statement = statement.where(UserNotificationSettings.user_id > after)
    return list(session.scalars(statement))


def generate_batch(
    session: Session,
    settings: Settings,
    users: list[UserNotificationSettings],
    now: datetime,
    limit: int,
) -> GenerationResult:
    """Create notifications for one batch of users inside the caller's transaction."""
    result = GenerationResult(users_scanned=len(users), batches=1)
    if not users:
        return result
    by_user = {row.user_id: row for row in users}
    rows = session.execute(
        CANDIDATES,
        {
            "user_ids": list(by_user),
            "default_min": settings.notify_default_min_score,
            "model_version": DEFAULT_CONFIG.version,
            "now": now,
            "oldest_listing": now - timedelta(days=settings.notify_max_job_age_days),
            "overlap": WATERMARK_OVERLAP,
            "limit": limit,
        },
    ).all()
    result.candidates = len(rows)
    result.truncated = len(rows) >= limit
    values = []
    for row in rows:
        eff = schedule.effective(by_user[row.user_id], settings)
        scheduled_at = schedule.delivery_time(now, eff)
        kind = "job_reopened" if row.has_prior else "new_match"
        values.append(
            {
                "user_id": row.user_id,
                "job_id": row.job_id,
                "preference_id": row.preference_id,
                "match_id": row.match_id,
                "channel": "telegram",
                "kind": kind,
                "episode_key": row.episode_key,
                "eligibility": {
                    "preference_id": str(row.preference_id),
                    "score": row.score,
                    "category": row.category,
                    "threshold": row.threshold,
                    "threshold_source": "profile" if row.profile_threshold else "account",
                    "model_version": DEFAULT_CONFIG.version,
                    "match_computed_at": row.computed_at.isoformat(),
                    "reasons": list(row.matched or [])[:3],
                    "frequency": eff.frequency,
                    "settings_version": by_user[row.user_id].version,
                },
                "score": row.score,
                "template_version": TEMPLATE_VERSION,
                "status": "scheduled" if scheduled_at > now else "pending",
                "status_reason": kind,
                "created_at": now,
                "scheduled_at": scheduled_at,
                "expires_at": schedule.expiry_time(scheduled_at, now, eff, settings),
                "attempt_count": 0,
                "updated_at": now,
            }
        )
    if values:
        inserted = session.execute(
            pg_insert(Notification)
            .values(values)
            .on_conflict_do_nothing(constraint="uq_notifications_user_job_episode")
            .returning(Notification.id, Notification.status, Notification.kind)
        ).all()
        result.created = len(inserted)
        result.duplicates = len(values) - len(inserted)
        for row in inserted:
            result.by_kind[row.kind] = result.by_kind.get(row.kind, 0) + 1
        log_transitions(
            session,
            [
                {
                    "notification_id": row.id,
                    "from_status": None,
                    "to_status": row.status,
                    "reason": f"created:{row.kind}",
                    "attempt": 0,
                    "at": now,
                }
                for row in inserted
            ],
        )
    if not result.truncated:
        # Advance watermarks; a concurrent settings change (version bump) wins.
        for row in users:
            session.execute(
                update(UserNotificationSettings)
                .where(
                    UserNotificationSettings.user_id == row.user_id,
                    UserNotificationSettings.version == row.version,
                )
                .values(generated_through=now)
                .execution_options(synchronize_session=False)
            )
    return result


def generate(
    session_factory: Callable[[], Session],
    settings: Settings,
    now: datetime,
    *,
    deadline: Callable[[], bool] = lambda: False,
) -> GenerationResult:
    """Generate notifications for every eligible user, batch by batch.

    Stops after ``NOTIFY_GENERATE_MAX_PER_RUN`` candidates or when ``deadline``
    says so; the next run continues (idempotently) where this one stopped.
    """
    total = GenerationResult()
    budget = settings.notify_generate_max_per_run
    after: UUID | None = None
    while budget > 0 and not deadline():
        with session_factory() as session:
            users = _eligible_users(session, now, after, settings.notify_generate_user_batch)
            if not users:
                break
            batch = generate_batch(session, settings, users, now, budget)
            session.commit()
        total.users_scanned += batch.users_scanned
        total.candidates += batch.candidates
        total.created += batch.created
        total.duplicates += batch.duplicates
        total.batches += 1
        for kind, count in batch.by_kind.items():
            total.by_kind[kind] = total.by_kind.get(kind, 0) + count
        budget -= batch.candidates
        if batch.truncated:
            total.truncated = True
            break
        after = users[-1].user_id
    return total

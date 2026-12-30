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
* the job is recent enough to be offered (``catalogue.freshness``);
* the user did not hide the job or a copy of it, nor mark it "Not interested"
  (``catalogue.not_interested``);
* no notification exists yet for the same (user, job, episode).

Episodes: ``first`` for a job's first listing period, ``reopen:<time>`` after
a closed job was listed again or a new recruitment round was recorded,
``update:<time>`` for a material change (see below). A round that is recorded
again is no new episode for a user who was told about it, and neither is a job
whose round was withdrawn (D-175, ``catalogue.evidence``). Several profiles matching one job yield one notification with the best
score.

Update alerts (D-033, ``UPDATE_CANDIDATES``): a user who already *received* an
alert for a job (a ``sent`` notification with a facts snapshot, within
``NOTIFY_UPDATE_LOOKBACK_DAYS``) gets one ``job_updated`` notification when the
job's material facts (``notifications.facts``) differ from that snapshot. The
same eligibility applies (current, recalculated match above the threshold;
genuine, open job with an apply link, still recent enough to be offered), except
``NOTIFY_MAX_JOB_AGE_DAYS``. Nothing is
created while any notification for the same user and job is queued or
processing, or within ``NOTIFY_UPDATE_COOLDOWN_HOURS`` of the last sent update
alert; changes made meanwhile are coalesced, because the comparison is always
against the last delivered snapshot. Cosmetic edits (description wording,
formatting, URLs) change no fact and create nothing.

No backlog, ever (D-089). Alerts are opt-in, and a job counts as new only if
SCREED found it (or it reopened) both

* after the user last turned alerts on (``created_at`` of the settings row), and
* within the last ``NOTIFY_NEW_JOB_HOURS``, whatever happened since: a pause
  that ended, a lower minimum, edited preferences, a bot that was unblocked, or
  delivery that was switched on or came back late.

Everything older stays in the app. An update alert needs a change made after
alerts were turned on.

Only matches computed (or jobs reopened) since the user's watermark
``generated_through`` (minus one hour of overlap) are considered; changing
alert settings resets the watermark, so newly eligible matches are found.
Duplicates are impossible: ``uq_notifications_user_job_episode`` and
``uq_notifications_one_inflight_update`` plus ``ON CONFLICT DO NOTHING``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import bindparam, select, text, update
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session
from sqlalchemy.types import Uuid

from screed_api.catalogue.evidence import episode_key, episode_key_sql, episode_since_sql
from screed_api.catalogue.freshness import is_fresh_sql, oldest, worth_an_alert_sql
from screed_api.catalogue.not_interested import SILENCED_JOBS
from screed_api.config import Settings
from screed_api.matching.engine import DEFAULT_CONFIG
from screed_api.models import Job, Notification, NotificationChannel, User, UserNotificationSettings
from screed_api.notifications import facts, schedule
from screed_api.notifications import saved_searches as searches
from screed_api.notifications.render import TEMPLATE_VERSION
from screed_api.notifications.service import log_transitions

WATERMARK_OVERLAP = timedelta(hours=1)

CANDIDATES = text(
    f"""
    WITH silenced AS ({SILENCED_JOBS})
    SELECT DISTINCT ON (m.user_id, m.job_id)
        m.id AS match_id, m.user_id, m.job_id, m.preference_id, m.score, m.category,
        m.explanation -> 'matched' AS matched, m.computed_at,
        j.reopened_at,
        coalesce((p.notifications ->> 'min_score')::int, s.min_score, :default_min) AS threshold,
        (p.notifications ->> 'min_score') IS NOT NULL AS profile_threshold,
        {episode_key_sql("j")} AS episode_key,
        EXISTS (SELECT 1 FROM notifications prior
                WHERE prior.user_id = m.user_id AND prior.job_id = m.job_id
                  AND {searches.told_sql("prior")}) AS has_prior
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
      AND {is_fresh_sql("j")}
      AND (m.user_id, m.job_id) NOT IN (SELECT user_id, job_id FROM silenced)
      AND (j.closes_at IS NULL OR j.closes_at > :now)
      AND {worth_an_alert_sql("j")}
      -- Never the backlog (greatest() ignores a NULL reopened_at).
      AND greatest(j.first_seen_at, j.reopened_at) >= greatest(s.created_at, :new_since)
      AND EXISTS (SELECT 1 FROM job_sources js
                  WHERE js.job_id = j.id AND js.missing_since IS NULL)
      AND (s.generated_through IS NULL
           OR m.computed_at > s.generated_through - :overlap
           OR j.reopened_at > s.generated_through - :overlap)
      AND NOT EXISTS (
          SELECT 1 FROM notifications n
          WHERE n.user_id = m.user_id AND n.job_id = m.job_id
            AND n.episode_key = {episode_key_sql("j")})
      -- Nor one about the same news: its round was recorded before, or withdrawn since.
      -- An alert about a merged duplicate was about the same vacancy.
      AND NOT EXISTS (
          SELECT 1 FROM notifications d JOIN jobs dj ON dj.id = d.job_id
          WHERE d.user_id = m.user_id
            AND (dj.id = m.job_id OR dj.duplicate_of_job_id = m.job_id)
            AND {searches.told_sql("d")}
            AND (j.reopened_at IS NULL OR d.created_at >= {episode_since_sql("j")}))
    ORDER BY m.user_id, m.job_id, m.score DESC, m.computed_at DESC
    LIMIT :limit
    """
).bindparams(bindparam("user_ids", type_=ARRAY(Uuid(as_uuid=True))))


UPDATE_CANDIDATES = text(
    f"""
    WITH silenced AS ({SILENCED_JOBS}), baseline AS (
        SELECT DISTINCT ON (n.user_id, n.job_id)
            n.user_id, n.job_id, n.sent_at, n.job_facts
        FROM notifications n
        WHERE n.user_id = ANY(:user_ids)
          AND n.status = 'sent'
          AND n.sent_at > :lookback
        ORDER BY n.user_id, n.job_id, n.sent_at DESC
    )
    SELECT DISTINCT ON (m.user_id, m.job_id)
        m.id AS match_id, m.user_id, m.job_id, m.preference_id, m.score, m.category,
        m.explanation -> 'matched' AS matched, m.computed_at,
        coalesce((p.notifications ->> 'min_score')::int, s.min_score, :default_min) AS threshold,
        (p.notifications ->> 'min_score') IS NOT NULL AS profile_threshold,
        b.job_facts AS baseline_facts, b.sent_at AS baseline_sent_at
    FROM baseline b
    JOIN jobs j ON j.id = b.job_id
    JOIN user_notification_settings s ON s.user_id = b.user_id
    JOIN job_matches m ON m.user_id = b.user_id AND m.job_id = b.job_id
    JOIN preference_profiles p ON p.id = m.preference_id AND p.user_id = m.user_id
    WHERE b.job_facts IS NOT NULL
      AND j.content_changed_at > b.sent_at
      AND j.content_changed_at >= s.created_at
      AND (j.reopened_at IS NULL OR {episode_since_sql("j")} <= b.sent_at)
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
      AND {is_fresh_sql("j")}
      AND (m.user_id, m.job_id) NOT IN (SELECT user_id, job_id FROM silenced)
      AND (j.closes_at IS NULL OR j.closes_at > :now)
      AND EXISTS (SELECT 1 FROM job_sources js
                  WHERE js.job_id = j.id AND js.missing_since IS NULL)
      AND NOT EXISTS (
          SELECT 1 FROM notifications q
          WHERE q.user_id = b.user_id AND q.job_id = b.job_id
            AND q.status IN ('pending', 'scheduled', 'retrying', 'processing'))
      AND NOT EXISTS (
          SELECT 1 FROM notifications u
          WHERE u.user_id = b.user_id AND u.job_id = b.job_id
            AND u.kind = 'job_updated' AND u.status = 'sent'
            AND u.sent_at > :cooldown_start)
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
    #: Update candidates whose material facts match the last delivered snapshot.
    unchanged_facts: int = 0
    by_kind: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "users_scanned": self.users_scanned,
            "candidates": self.candidates,
            "created": self.created,
            "duplicates": self.duplicates,
            "batches": self.batches,
            "truncated": self.truncated,
            "unchanged_facts": self.unchanged_facts,
            "by_kind": self.by_kind,
        }


def _new_since(settings: Settings, now: datetime) -> datetime:
    return now - timedelta(hours=settings.notify_new_job_hours)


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
            "oldest_offered": oldest(now),
            "new_since": _new_since(settings, now),
            "oldest_listing": now - timedelta(days=settings.notify_max_job_age_days),
            "overlap": WATERMARK_OVERLAP,
            "limit": limit,
        },
    ).all()
    result.candidates = len(rows)
    result.truncated = len(rows) >= limit

    def row_values(row: Any, kind: str, episode_key: str, **extra: Any) -> dict[str, Any]:
        eff = schedule.effective(by_user[row.user_id], settings)
        scheduled_at = schedule.delivery_time(now, eff)
        return {
            "user_id": row.user_id,
            "job_id": row.job_id,
            "preference_id": row.preference_id,
            "match_id": row.match_id,
            "channel": "telegram",
            "kind": kind,
            "episode_key": episode_key,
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
                **extra,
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

    values = [
        row_values(row, "job_reopened" if row.has_prior else "new_match", row.episode_key)
        for row in rows
    ]
    if not result.truncated:
        values += _update_values(
            session, settings, list(by_user), now, limit - len(rows), result, row_values
        )

    def search_row(search: Any, job: Any) -> dict[str, Any]:
        eff = schedule.effective(by_user[search.user_id], settings)
        scheduled_at = schedule.delivery_time(now, eff)
        return {
            "user_id": search.user_id,
            "job_id": job.id,
            "preference_id": None,
            "match_id": None,
            "channel": "telegram",
            "kind": "saved_search",
            "episode_key": episode_key(job.reopened_at),
            "eligibility": {
                "saved_search_id": str(search.id),
                "saved_search_name": search.name,
                "reasons": [f"Matches your saved search “{search.name}”"],
                "frequency": eff.frequency,
                "settings_version": by_user[search.user_id].version,
            },
            "score": 0,
            "template_version": TEMPLATE_VERSION,
            "status": "scheduled" if scheduled_at > now else "pending",
            "status_reason": "saved_search",
            "created_at": now,
            "scheduled_at": scheduled_at,
            "expires_at": schedule.expiry_time(scheduled_at, now, eff, settings),
            "attempt_count": 0,
            "updated_at": now,
        }

    checked_searches: list[UUID] = []
    if not result.truncated:
        search_values, checked_searches, truncated = searches.saved_search_values(
            session,
            settings,
            {
                user_id: max(row.created_at, _new_since(settings, now))
                for user_id, row in by_user.items()
            },
            now,
            limit - len(values),
            search_row,
        )
        result.candidates += len(search_values)
        values += search_values
        if truncated:
            result.truncated = True
    if values:
        # Untargeted: both the episode constraint and the one-in-flight-update
        # index make a concurrent duplicate a no-op.
        inserted = session.execute(
            pg_insert(Notification)
            .values(values)
            .on_conflict_do_nothing()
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
    searches.advance(session, checked_searches, now)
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


def _update_values(
    session: Session,
    settings: Settings,
    user_ids: list[UUID],
    now: datetime,
    limit: int,
    result: GenerationResult,
    row_values: Callable[..., dict[str, Any]],
) -> list[dict[str, Any]]:
    """``job_updated`` rows for material changes since the last delivered alert."""
    if limit <= 0:
        result.truncated = True
        return []
    rows = session.execute(
        UPDATE_CANDIDATES,
        {
            "user_ids": user_ids,
            "default_min": settings.notify_default_min_score,
            "model_version": DEFAULT_CONFIG.version,
            "now": now,
            "oldest_offered": oldest(now),
            "lookback": now - timedelta(days=settings.notify_update_lookback_days),
            "cooldown_start": now - timedelta(hours=settings.notify_update_cooldown_hours),
            "limit": limit,
        },
    ).all()
    result.candidates += len(rows)
    if len(rows) >= limit:
        result.truncated = True
    if not rows:
        return []
    jobs = {
        job.id: job
        for job in session.scalars(select(Job).where(Job.id.in_({row.job_id for row in rows})))
    }
    episode = "update:" + now.astimezone(UTC).strftime("%Y%m%dT%H%M%S.%f")
    values = []
    for row in rows:
        current = facts.material_facts(jobs[row.job_id])
        changed = facts.changes(row.baseline_facts, current)
        if not changed:
            result.unchanged_facts += 1
            continue
        values.append(
            row_values(
                row,
                "job_updated",
                episode,
                changes=changed,
                baseline_sent_at=row.baseline_sent_at.isoformat(),
            )
        )
    return values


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
        total.unchanged_facts += batch.unchanged_facts
        total.batches += 1
        for kind, count in batch.by_kind.items():
            total.by_kind[kind] = total.by_kind.get(kind, 0) + count
        budget -= batch.candidates
        if batch.truncated:
            total.truncated = True
            break
        after = users[-1].user_id
    return total

"""Task handlers and the schedule plan.

Each handler opens its own short sessions; none holds a transaction across
network I/O (ingestion fetches happen inside the pipeline, outside transactions).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from screed_api.applications import details as application_details
from screed_api.applications import reminders as application_reminders
from screed_api.applications import review as application_review
from screed_api.auth.service import prune_auth_records
from screed_api.catalogue import capacity, duplicates, freshness, retention
from screed_api.catalogue.lifecycle import refresh_lifecycle
from screed_api.catalogue.reclassify import reclassify_batch
from screed_api.config import Settings
from screed_api.ingestion.approvals import may_run
from screed_api.ingestion.contracts import AuthorizationStatus, SourceKind
from screed_api.ingestion.pipeline import IngestionPipeline
from screed_api.ingestion.registry import ConnectorRegistry, SourceNotRunnable
from screed_api.ingestion.runs import SourceAnswerUnknown, SourceBusy, SourceTooSoon
from screed_api.matching.service import profiles_due, recalculate
from screed_api.models import SourceRun, SourceRunRejection
from screed_api.notifications.delivery import deliver
from screed_api.notifications.generation import generate
from screed_api.notifications.maintenance import run_maintenance
from screed_api.ratelimit import prune_rate_limits
from screed_api.telegram.client import SendThrottle, TelegramClient
from screed_api.worker.scheduler import (
    MIN_RETRY_SECONDS,
    TaskSpec,
    prune_heartbeats,
    prune_history,
)


class TaskSkipped(Exception):
    """The task had nothing it was allowed to do (not a failure). ``retry_at``: the
    work is still due and may run from then on."""

    def __init__(self, message: str, retry_at: datetime | None = None) -> None:
        super().__init__(message)
        self.retry_at = retry_at


class TaskFailed(Exception):
    """The task ran but its outcome is a failure (triggers retry backoff)."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.details = details or {}


@dataclass
class TaskContext:
    session_factory: sessionmaker[Session]
    settings: Settings
    registry: ConnectorRegistry
    now: Callable[[], datetime]
    pipeline_factory: Callable[[], IngestionPipeline]
    worker_id: str = "worker"
    #: Returns the Telegram client (None when no bot token is configured).
    telegram_factory: Callable[[], TelegramClient | None] | None = None
    monotonic: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep


Handler = Callable[[TaskContext, dict[str, Any]], dict[str, Any]]


def ingest(ctx: TaskContext, params: dict[str, Any]) -> dict[str, Any]:
    source_key = params["source_key"]
    limit = ctx.settings.ingestion_storage_stop_mb * capacity.MIB
    with ctx.session_factory() as session:
        used = capacity.database_bytes(session)
    if used >= limit:
        # Failed, not skipped: listings stop being refreshed, so an operator must act.
        raise TaskFailed(
            f"storage_limit: the databases hold {used // capacity.MIB} MB and imports stop at "
            f"{ctx.settings.ingestion_storage_stop_mb} MB"
        )
    try:
        connector = ctx.registry.create(source_key)
        report = ctx.pipeline_factory().run(connector, trigger="schedule")
    except SourceNotRunnable as error:
        raise TaskSkipped(f"{error.code}: {error}") from None
    except SourceBusy as error:
        raise TaskSkipped(f"source_busy: {error}") from None
    except SourceTooSoon as error:
        raise TaskSkipped(f"too_soon: {error}", retry_at=error.earliest_start_at) from None
    except SourceAnswerUnknown as error:
        # Failed, not skipped: it needs an operator, so the run must show it.
        raise TaskFailed(f"answer_unknown: {error}") from None
    details = report.as_dict()
    if report.status == "failed":
        raise TaskFailed(f"ingestion failed: {report.error_code}", details)
    return details


def lifecycle(ctx: TaskContext, params: dict[str, Any]) -> dict[str, Any]:
    with ctx.session_factory() as session, session.begin():
        result = refresh_lifecycle(
            session,
            now=ctx.now(),
            stale_after=timedelta(hours=ctx.settings.lifecycle_stale_after_hours),
            close_after=timedelta(days=ctx.settings.lifecycle_close_after_days),
        )
    with ctx.session_factory() as session, session.begin():
        discarded = freshness.discard_unverified_dates(session, ctx.now())
        dated = freshness.inherit_original_dates(session, ctx.now())
        archived = application_details.archive_untouched(session, ctx.now())
    return result.as_dict() | {
        "unverified_dates_discarded": discarded,
        "reposts_dated": dated,
        "applications_archived": archived,
    }


def reclassify(ctx: TaskContext, params: dict[str, Any]) -> dict[str, Any]:
    total = 0
    batches = 0
    while batches < int(params.get("max_batches", 20)):
        with ctx.session_factory() as session, session.begin():
            updated = reclassify_batch(session, limit=int(params.get("batch_size", 500)))
        batches += 1
        total += updated
        if updated == 0:
            break
    return {"reclassified": total, "batches": batches}


def detect_duplicates(ctx: TaskContext, params: dict[str, Any]) -> dict[str, Any]:
    """Merge near-certain cross-provider duplicates; queue the rest for review."""
    now = ctx.now()
    lookback = params.get("lookback_minutes")
    since = None if lookback is None else now - timedelta(minutes=int(lookback))
    return duplicates.sweep(ctx.session_factory, now=now, changed_since=since)


def recover_runs(ctx: TaskContext, params: dict[str, Any]) -> dict[str, Any]:
    """Reclaim ingestion runs that stopped heart-beating (any source)."""
    now = ctx.now()
    cutoff = now - timedelta(seconds=ctx.settings.ingestion_stale_run_after_seconds)
    with ctx.session_factory() as session, session.begin():
        reclaimed = (
            session.execute(
                update(SourceRun)
                .where(
                    SourceRun.status == "running",
                    func.coalesce(SourceRun.heartbeat_at, SourceRun.started_at) < cutoff,
                )
                .values(
                    status="failed",
                    error_code="abandoned",
                    error_summary="run stopped reporting progress and was reclaimed",
                    finished_at=now,
                )
                .execution_options(synchronize_session=False)
            ).rowcount
            or 0
        )
    return {"reclaimed_runs": reclaimed}


def prune(ctx: TaskContext, params: dict[str, Any]) -> dict[str, Any]:
    """Apply the documented retention policy to operational history and, when
    enabled, to jobs past retention that nobody refers to."""
    now = ctx.now()
    keep = timedelta(days=ctx.settings.worker_history_retention_days)
    with ctx.session_factory() as session, session.begin():
        task_runs = prune_history(session, now=now, keep=keep)
        heartbeats = prune_heartbeats(session, now=now, keep=keep)
        old_runs = select(SourceRun.id).where(SourceRun.started_at < now - keep)
        rejections = (
            session.execute(
                delete(SourceRunRejection)
                .where(SourceRunRejection.source_run_id.in_(old_runs))
                .execution_options(synchronize_session=False)
            ).rowcount
            or 0
        )
    with ctx.session_factory() as session, session.begin():
        auth = prune_auth_records(
            session,
            now=now,
            audit_retention=timedelta(days=ctx.settings.security_audit_retention_days),
        )
    with ctx.session_factory() as session, session.begin():
        counters = prune_rate_limits(session, now=now)
    return {
        "job_retention": _retain_jobs(ctx, now),
        "task_runs_deleted": task_runs,
        "worker_heartbeats_deleted": heartbeats,
        "rejections_deleted": rejections,
        "rate_limit_counters_deleted": counters,
        **auth,
    }


def _retain_jobs(ctx: TaskContext, now: datetime, max_batches: int = 20) -> dict[str, Any]:
    keep = retention.Periods(
        dated=timedelta(days=ctx.settings.job_retention_days),
        undated=timedelta(days=ctx.settings.job_retention_undated_days),
    )
    result = retention.RetentionResult(enabled=ctx.settings.job_retention_enabled)
    with ctx.session_factory() as session:
        result.eligible = retention.count_removable(session, now=now, keep=keep)
    if result.enabled:
        for _ in range(max_batches):
            with ctx.session_factory() as session, session.begin():
                removed = retention.remove_batch(session, now=now, keep=keep)
            result.removed += removed
            if removed == 0:
                break
        with ctx.session_factory() as session, session.begin():
            retention.forget(session, now=now)
    return result.as_dict()


def matching(ctx: TaskContext, params: dict[str, Any]) -> dict[str, Any]:
    """Refresh stored matches for due preference profiles, one short
    transaction per profile (incremental unless inputs or the model changed)."""
    limit = int(params.get("max_profiles", ctx.settings.match_max_profiles_per_run))
    attempted: list[Any] = []
    modes: dict[str, int] = {}
    failures = 0
    stored = removed = 0
    while len(attempted) < limit:
        claimed = False
        with ctx.session_factory() as session:
            try:
                with session.begin():
                    due = profiles_due(session, ctx.settings, ctx.now(), 1, exclude=attempted)
                    if not due:
                        break
                    attempted.append(due[0].id)
                    claimed = True
                    result = recalculate(session, ctx.settings, due[0], ctx.now())
            except Exception:
                if not claimed:
                    raise  # selecting work failed: a real outage, not one bad profile
                failures += 1  # one profile must not stop the run; retried next run
                continue
        modes[result.mode] = modes.get(result.mode, 0) + 1
        stored += result.stored
        removed += result.removed
    details = {
        "profiles": len(attempted),
        "modes": modes,
        "matches_stored": stored,
        "matches_removed": removed,
        "failures": failures,
    }
    if failures and failures == len(attempted):
        raise TaskFailed("every due profile failed to recalculate", details)
    return details


def notifications_generate(ctx: TaskContext, params: dict[str, Any]) -> dict[str, Any]:
    """Queue notifications for new eligible matches (database only)."""
    started = ctx.monotonic()
    # Copies of one vacancy that arrived together must be one job before anyone
    # is alerted, whatever order the due tasks run in.
    detect_duplicates(ctx, {"lookback_minutes": DUPLICATE_LOOKBACK_MINUTES})
    budget = float(
        params.get("time_budget_seconds", ctx.settings.notify_delivery_time_budget_seconds)
    )
    result = generate(
        ctx.session_factory,
        ctx.settings,
        ctx.now(),
        deadline=lambda: ctx.monotonic() - started >= budget,
    )
    return result.as_dict()


def notifications_deliver(ctx: TaskContext, params: dict[str, Any]) -> dict[str, Any]:
    """Send due notifications through Telegram (rate limited, time bounded)."""
    client = (
        ctx.telegram_factory()
        if ctx.telegram_factory
        else TelegramClient.from_settings(ctx.settings)
    )
    if client is None:
        raise TaskSkipped("telegram_not_configured: TELEGRAM_BOT_TOKEN is not set")
    throttle = SendThrottle(
        ctx.settings.telegram_global_messages_per_second,
        ctx.settings.telegram_per_chat_interval_seconds,
        monotonic=ctx.monotonic,
        sleep=ctx.sleep,
    )
    started = ctx.monotonic()
    budget = float(
        params.get("time_budget_seconds", ctx.settings.notify_delivery_time_budget_seconds)
    )
    try:
        result = deliver(
            ctx.session_factory,
            ctx.settings,
            client,
            clock=ctx.now,
            worker_id=ctx.worker_id,
            throttle=throttle,
            remaining=lambda: budget - (ctx.monotonic() - started),
        )
    finally:
        if ctx.telegram_factory is None:
            client.close()  # created for this run only
    details = result.as_dict()
    if result.stopped == "configuration_error":
        raise TaskFailed("telegram rejected the bot token (check TELEGRAM_BOT_TOKEN)", details)
    return details


def notifications_maintenance(ctx: TaskContext, params: dict[str, Any]) -> dict[str, Any]:
    """Expire overdue notifications, recover leases, prune logs, report health."""
    with ctx.session_factory() as session, session.begin():
        return run_maintenance(session, ctx.settings, ctx.now())


def application_reminders_deliver(ctx: TaskContext, params: dict[str, Any]) -> dict[str, Any]:
    """Send due application reminders (follow-ups, interviews) through Telegram."""
    return _send_reminders(ctx, params, application_reminders.deliver)


def application_review_deliver(ctx: TaskContext, params: dict[str, Any]) -> dict[str, Any]:
    """Ask users who did not look at their applications today to review them."""
    return _send_reminders(ctx, params, application_review.deliver)


def _send_reminders(
    ctx: TaskContext, params: dict[str, Any], deliver: Callable[..., Any]
) -> dict[str, Any]:
    client = (
        ctx.telegram_factory()
        if ctx.telegram_factory
        else TelegramClient.from_settings(ctx.settings)
    )
    if client is None:
        raise TaskSkipped("telegram_not_configured: TELEGRAM_BOT_TOKEN is not set")
    throttle = SendThrottle(
        ctx.settings.telegram_global_messages_per_second,
        ctx.settings.telegram_per_chat_interval_seconds,
        monotonic=ctx.monotonic,
        sleep=ctx.sleep,
    )
    started = ctx.monotonic()
    budget = float(
        params.get("time_budget_seconds", ctx.settings.notify_delivery_time_budget_seconds)
    )
    try:
        result = deliver(
            ctx.session_factory,
            ctx.settings,
            client,
            clock=ctx.now,
            worker_id=ctx.worker_id,
            throttle=throttle,
            remaining=lambda: budget - (ctx.monotonic() - started),
        )
    finally:
        if ctx.telegram_factory is None:
            client.close()
    return result.as_dict()


#: Scheduled worker runs can be many hours apart, so look back well past that.
DUPLICATE_LOOKBACK_MINUTES = 48 * 60

HANDLERS: dict[str, Handler] = {
    "ingest": ingest,
    "lifecycle": lifecycle,
    "reclassify": reclassify,
    "detect_duplicates": detect_duplicates,
    "recover_runs": recover_runs,
    "prune": prune,
    "matching": matching,
    "notifications_generate": notifications_generate,
    "notifications_deliver": notifications_deliver,
    "notifications_maintenance": notifications_maintenance,
    "application_reminders": application_reminders_deliver,
    "application_review": application_review_deliver,
}


#: Imports that go before the others when several are due: the Nigerian sources.
IMPORT_FIRST = tuple(
    f"ingest:{key}"
    for key in (
        "greenhouse-moniepoint",
        "workable-kuda",
        "bamboohr-flutterwavego",
        "myjobmag-ng",
        "nelex",
        "hotnigerianjobs",
        "jobzilla",
        "myjobnigeria",
    )
)


def plan_schedules(
    registry: ConnectorRegistry, settings: Settings, *, enabled: frozenset[str] = frozenset()
) -> list[TaskSpec]:
    """Schedules the worker should have. Live sources are scheduled only when
    approved in code (they still need ``sources.is_enabled`` to actually run); one
    with an open permission only while it is in ``enabled``, so that the many that
    wait for an answer leave no trace of skipped runs. Fixture sources only where
    fixtures are allowed."""
    specs: list[TaskSpec] = []
    ingest_interval = settings.worker_ingestion_interval_minutes * 60
    for key in registry.keys():
        descriptor = registry.descriptor(key)
        if descriptor.kind is SourceKind.FIXTURE:
            if not (settings.fixture_sources_allowed and settings.worker_schedule_fixture_sources):
                continue
        elif not may_run(key, descriptor.authorization_status) or (
            descriptor.authorization_status is not AuthorizationStatus.APPROVED
            and key not in enabled
        ):
            continue
        interval = max(ingest_interval, descriptor.min_run_interval_seconds)
        params: dict[str, Any] = {"source_key": key}
        if descriptor.min_start_interval_seconds:
            params[MIN_RETRY_SECONDS] = descriptor.min_start_interval_seconds
        specs.append(TaskSpec(f"ingest:{key}", "ingest", interval, params))
    specs += [
        TaskSpec(
            "maintenance:lifecycle",
            "lifecycle",
            settings.worker_lifecycle_interval_minutes * 60,
            {},
        ),
        TaskSpec(
            "maintenance:reclassify",
            "reclassify",
            settings.worker_reclassify_interval_minutes * 60,
            {"batch_size": 500, "max_batches": 20},
        ),
        TaskSpec(
            "maintenance:duplicates",
            "detect_duplicates",
            settings.worker_duplicates_interval_minutes * 60,
            {"lookback_minutes": DUPLICATE_LOOKBACK_MINUTES},
        ),
        TaskSpec(
            "maintenance:recover_runs",
            "recover_runs",
            max(3600, settings.ingestion_stale_run_after_seconds),
            {},
        ),
        TaskSpec("maintenance:prune", "prune", 24 * 3600, {}),
        TaskSpec(
            "maintenance:matching",
            "matching",
            settings.match_refresh_interval_minutes * 60,
            {},
        ),
        TaskSpec("notifications:maintenance", "notifications_maintenance", 3600, {}),
    ]
    if settings.telegram_enabled:
        # Without a bot token nothing can be delivered, so neither task is
        # scheduled (no idle polling of the database).
        specs += [
            TaskSpec(
                "notifications:generate",
                "notifications_generate",
                settings.notify_generate_interval_minutes * 60,
                {},
            ),
            TaskSpec(
                "notifications:deliver",
                "notifications_deliver",
                settings.notify_delivery_interval_minutes * 60,
                {},
            ),
        ]
        if settings.application_reminders_enabled:
            # Off by default: switched on once production Telegram delivery is live.
            specs.append(
                TaskSpec(
                    "applications:reminders",
                    "application_reminders",
                    settings.notify_delivery_interval_minutes * 60,
                    {},
                )
            )
            if settings.application_review_reminders_enabled:
                specs.append(TaskSpec("applications:review", "application_review", 900, {}))
    return specs

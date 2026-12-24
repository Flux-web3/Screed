"""Task handlers and the schedule plan.

Each handler opens its own short sessions; none holds a transaction across
network I/O (ingestion fetches happen inside the pipeline, outside transactions).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from screed_api.applications import links
from screed_api.applications import reminders as application_reminders
from screed_api.auth.service import prune_auth_records
from screed_api.captures.service import prune_drafts
from screed_api.catalogue import duplicates, retention
from screed_api.catalogue.lifecycle import refresh_lifecycle
from screed_api.catalogue.reclassify import reclassify_batch
from screed_api.config import Settings
from screed_api.ingestion.contracts import AuthorizationStatus, SourceKind
from screed_api.ingestion.pipeline import IngestionPipeline
from screed_api.ingestion.registry import ConnectorRegistry, SourceNotRunnable
from screed_api.ingestion.runs import SourceAnswerUnknown, SourceBusy, SourceTooSoon
from screed_api.matching.service import profiles_due, recalculate
from screed_api.models import SourceRun, SourceRunRejection, TaskRun
from screed_api.notifications.delivery import deliver
from screed_api.notifications.generation import generate
from screed_api.notifications.maintenance import run_maintenance
from screed_api.notifications.outcomes import Breaker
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
    #: Stops alerts and reminders alike when Telegram's answers keep getting lost: see
    #: ``delivery_breaker``.
    breaker: Breaker = field(init=False)
    breaker_resumed: bool = field(init=False, default=False)

    def __post_init__(self) -> None:
        self.breaker = Breaker(self.settings.notify_retry_max_seconds, self.monotonic)


#: How long unknown outcomes of earlier runs count towards the breaker.
BREAKER_MEMORY = timedelta(hours=24)

Handler = Callable[[TaskContext, dict[str, Any]], dict[str, Any]]


def ingest(ctx: TaskContext, params: dict[str, Any]) -> dict[str, Any]:
    source_key = params["source_key"]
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
    return result.as_dict()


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
    """Queue suspected cross-provider duplicates for review (never merges)."""
    now = ctx.now()
    lookback = params.get("lookback_minutes")
    since = None if lookback is None else now - timedelta(minutes=int(lookback))
    with ctx.session_factory() as session, session.begin():
        result = duplicates.detect(
            session,
            now=now,
            changed_since=since,
            company_limit=int(params.get("company_limit", 200)),
        )
        superseded = duplicates.supersede_stale(session, now)
    return result.as_dict() | {"superseded": superseded}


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
    """Apply the documented retention policy to operational history, to opened
    application links and, when enabled, to closed jobs no user ever touched."""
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
        drafts = prune_drafts(session, now=now)
    return {
        "job_retention": _retain_jobs(ctx, now),
        "task_runs_deleted": task_runs,
        "worker_heartbeats_deleted": heartbeats,
        "rejections_deleted": rejections,
        "rate_limit_counters_deleted": counters,
        "capture_drafts_deleted": drafts,
        "application_links_deleted": _prune_links(ctx, now),
        **auth,
    }


def _prune_links(ctx: TaskContext, now: datetime, max_batches: int = 20) -> int:
    total = 0
    for _ in range(max_batches):
        with ctx.session_factory() as session, session.begin():
            deleted = links.prune(session, now=now)
        total += deleted
        if deleted == 0:
            break
    return total


def _retain_jobs(ctx: TaskContext, now: datetime, max_batches: int = 20) -> dict[str, Any]:
    keep = timedelta(days=ctx.settings.job_retention_days)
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


def _stop_if_switched_off(ctx: TaskContext) -> None:
    """The switch also holds for a task that is still scheduled, for example by a worker
    with older settings, and with a token present (D-106)."""
    if not ctx.settings.alerts_scheduled:
        raise TaskSkipped("alerts_off: SCREED_ALERTS_ENABLED is not true")


def notifications_generate(ctx: TaskContext, params: dict[str, Any]) -> dict[str, Any]:
    """Queue notifications for new eligible matches (database only)."""
    _stop_if_switched_off(ctx)
    started = ctx.monotonic()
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


def delivery_breaker(ctx: TaskContext) -> Breaker:
    """The worker's breaker. In a new process it first continues from what the last
    delivery run of any worker left in its run record."""
    if not ctx.breaker_resumed:
        now = ctx.now()
        with ctx.session_factory() as session:
            recent = session.scalars(
                select(TaskRun.details)
                .where(
                    TaskRun.task_type.in_(("notifications_deliver", "application_reminders")),
                    TaskRun.started_at > now - BREAKER_MEMORY,
                    TaskRun.details["breaker"].as_string().is_not(None),
                )
                .order_by(TaskRun.finished_at.desc())
                .limit(1)
            ).first()
        if recent is not None:
            ctx.breaker.resume(recent["breaker"], now)
        ctx.breaker_resumed = True
    return ctx.breaker


def _no_token() -> TaskFailed:
    """A failure: these tasks get this far only where sending is switched on."""
    return TaskFailed("telegram_not_configured: TELEGRAM_BOT_TOKEN is not set")


def notifications_deliver(ctx: TaskContext, params: dict[str, Any]) -> dict[str, Any]:
    """Send due notifications through Telegram (rate limited, time bounded)."""
    _stop_if_switched_off(ctx)
    client = (
        ctx.telegram_factory()
        if ctx.telegram_factory
        else TelegramClient.from_settings(ctx.settings)
    )
    if client is None:
        raise _no_token()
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
            breaker=delivery_breaker(ctx),
        )
    finally:
        if ctx.telegram_factory is None:
            client.close()  # created for this run only
    details = {**result.as_dict(), "breaker": ctx.breaker.state(ctx.now())}
    if result.stopped == "configuration_error":
        raise TaskFailed("telegram rejected the bot token (check TELEGRAM_BOT_TOKEN)", details)
    return details


def notifications_maintenance(ctx: TaskContext, params: dict[str, Any]) -> dict[str, Any]:
    """Expire overdue notifications, recover leases, prune logs, report health."""
    with ctx.session_factory() as session, session.begin():
        return run_maintenance(session, ctx.settings, ctx.now())


def application_reminders_deliver(ctx: TaskContext, params: dict[str, Any]) -> dict[str, Any]:
    """Send due application reminders (follow-ups, interviews) through Telegram."""
    _stop_if_switched_off(ctx)
    if not ctx.settings.application_reminders_enabled:
        raise TaskSkipped("reminders_off: APPLICATION_REMINDERS_ENABLED is not set")
    client = (
        ctx.telegram_factory()
        if ctx.telegram_factory
        else TelegramClient.from_settings(ctx.settings)
    )
    if client is None:
        raise _no_token()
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
        result = application_reminders.deliver(
            ctx.session_factory,
            ctx.settings,
            client,
            clock=ctx.now,
            worker_id=ctx.worker_id,
            throttle=throttle,
            remaining=lambda: budget - (ctx.monotonic() - started),
            breaker=delivery_breaker(ctx),
        )
    finally:
        if ctx.telegram_factory is None:
            client.close()
    details = {**result.as_dict(), "breaker": ctx.breaker.state(ctx.now())}
    if result.stopped == "configuration_error":
        raise TaskFailed("telegram rejected the bot token (check TELEGRAM_BOT_TOKEN)", details)
    return details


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
}


def plan_schedules(registry: ConnectorRegistry, settings: Settings) -> list[TaskSpec]:
    """Schedules the worker should have. Live sources are scheduled only when
    approved in code (they still need ``sources.is_enabled`` to actually run);
    fixture sources only where fixtures are allowed."""
    specs: list[TaskSpec] = []
    ingest_interval = settings.worker_ingestion_interval_minutes * 60
    for key in registry.keys():
        descriptor = registry.descriptor(key)
        if descriptor.kind is SourceKind.FIXTURE:
            if not (settings.fixture_sources_allowed and settings.worker_schedule_fixture_sources):
                continue
        elif descriptor.authorization_status is not AuthorizationStatus.APPROVED:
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
            {"lookback_minutes": settings.worker_duplicates_interval_minutes * 2},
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
    if settings.alerts_scheduled:
        # Switched off, neither task is scheduled (no idle polling of the database).
        # Switched on without a token, both stay and delivery fails visibly: alerts
        # wait in the queue, as they do when Telegram rejects the token.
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
    return specs

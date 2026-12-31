"""/v1/admin — operational visibility (bearer-token protected, never public)."""

from __future__ import annotations

import logging
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text, update

from screed_api.api.deps import AdminDep, DbDep, NowDep, SettingsDep, commit, get_mailer
from screed_api.api.health import database_checks
from screed_api.api.telegram_webhook import telegram_client
from screed_api.auth import service as auth_service
from screed_api.auth.mailer import delivery_mode
from screed_api.catalogue import capacity, evidence, retention, takedown
from screed_api.catalogue import duplicates as dup
from screed_api.catalogue.coverage import coverage_report, quality_report
from screed_api.catalogue.freshness import availability, original_date_of
from screed_api.catalogue.lifecycle import freshness_snapshot
from screed_api.config import Settings
from screed_api.db.migration_state import database_migration_state
from screed_api.ingestion.approvals import (
    OPEN_PERMISSIONS,
    WITHHELD_SOURCES,
    authorization_for,
    may_run,
)
from screed_api.ingestion.attention import sources_needing_attention
from screed_api.ingestion.connectors import build_default_registry
from screed_api.ingestion.contracts import AuthorizationStatus, SourceKind
from screed_api.ingestion.readiness import ReadinessState, source_readiness, unsynced_source
from screed_api.ingestion.registry import not_runnable_reason
from screed_api.ingestion.runs import SourceAnswerUnknown, answer_unknown, earliest_start
from screed_api.ingestion.source_catalogue import (
    CATALOGUE,
    STAGE_LABELS,
    Category,
    Permission,
    approved_in_code,
    current_stage,
)
from screed_api.models import (
    Company,
    Job,
    JobDuplicateCandidate,
    JobRecruitmentEvidence,
    JobReport,
    JobSource,
    Notification,
    RateLimitCounter,
    ScheduledTask,
    SecurityAuditEvent,
    Source,
    SourceRun,
    SourceRunRejection,
    TaskRun,
    User,
    WorkerHeartbeat,
)
from screed_api.notifications.maintenance import queue_health
from screed_api.notifications.service import log_transitions
from screed_api.observability import response_stats
from screed_api.telegram.client import CONFIGURATION, TelegramError
from screed_api.worker.liveness import SILENT_AFTER, worker_liveness

logger = logging.getLogger("screed.admin")

router = APIRouter(prefix="/v1/admin", tags=["admin"], dependencies=[AdminDep])


def _row(obj: Any, fields: tuple[str, ...]) -> dict[str, Any]:
    return {name: getattr(obj, name) for name in fields}


SOURCE_FIELDS = (
    "source_key",
    "display_name",
    "source_kind",
    "authorization_status",
    "is_enabled",
    "rate_limit_per_minute",
    "health_status",
    "consecutive_failures",
    "last_run_started_at",
    "last_success_at",
    "last_failure_at",
    "last_error_summary",
    "disabled_reason",
    "enabled_changed_at",
)
RUN_FIELDS = (
    "id",
    "status",
    "trigger",
    "started_at",
    "finished_at",
    "heartbeat_at",
    "error_code",
    "error_summary",
    "fetched_count",
    "accepted_count",
    "rejected_count",
    "inserted_count",
    "updated_count",
    "unchanged_count",
    "merged_count",
    "duplicate_count",
    "missing_count",
    "pages_fetched",
    "retry_count",
    "rate_limit_wait_ms",
)
TASK_FIELDS = (
    "task_key",
    "task_type",
    "enabled",
    "interval_seconds",
    "next_run_at",
    "lease_owner",
    "lease_expires_at",
    "last_started_at",
    "last_finished_at",
    "last_status",
    "last_error",
    "consecutive_failures",
)


@router.get("/overview", summary="Catalogue, ingestion and worker health at a glance")
def overview(db: DbDep) -> dict[str, Any]:
    now = datetime.now(UTC)
    sources = db.scalars(select(Source).order_by(Source.source_key)).all()
    running = db.scalar(select(func.count()).where(SourceRun.status == "running"))
    failed_24h = db.scalar(
        select(func.count()).where(
            SourceRun.status.in_(("failed", "partial")),
            SourceRun.started_at > func.now() - func.make_interval(0, 0, 0, 1),
        )
    )
    overdue = db.scalar(
        select(func.count()).where(
            ScheduledTask.enabled.is_(True),
            ScheduledTask.next_run_at < now,
            ScheduledTask.lease_owner.is_(None),
        )
    )
    failing_tasks = db.scalar(
        select(func.count()).where(
            ScheduledTask.enabled.is_(True), ScheduledTask.consecutive_failures > 0
        )
    )
    last_worker = db.scalar(select(func.max(WorkerHeartbeat.last_seen_at)))
    return {
        "generated_at": now,
        "catalogue": {
            **freshness_snapshot(db, now),
            "companies": db.scalar(select(func.count()).select_from(Company)),
            "listings": db.scalar(select(func.count()).select_from(JobSource)),
        },
        "ingestion": {
            "sources": [_row(s, ("source_key", "health_status", "is_enabled")) for s in sources],
            "running_runs": running,
            "failed_or_partial_runs_24h": failed_24h,
        },
        "worker": {
            "overdue_tasks": overdue,
            "failing_tasks": failing_tasks,
            "last_worker_activity_at": last_worker,
        },
    }


def _source_listing_counts(db: Any) -> dict[Any, dict[str, int]]:
    rows = db.execute(
        select(
            JobSource.source_id,
            func.count().filter(JobSource.missing_since.is_(None)).label("present"),
            func.count().filter(JobSource.missing_since.is_not(None)).label("missing"),
            func.count().filter(Job.status == "possibly_stale").label("stale"),
            func.count().filter(Job.status == "closed").label("closed"),
        )
        .join(Job, Job.id == JobSource.job_id)
        .group_by(JobSource.source_id)
    ).all()
    return {
        r.source_id: {
            "present": r.present,
            "missing": r.missing,
            "stale_jobs": r.stale,
            "closed_jobs": r.closed,
        }
        for r in rows
    }


def _latest_runs(db: Any) -> dict[Any, SourceRun]:
    latest = (
        select(SourceRun.source_id, func.max(SourceRun.started_at).label("started_at"))
        .group_by(SourceRun.source_id)
        .subquery()
    )
    runs = db.scalars(
        select(SourceRun).join(
            latest,
            (SourceRun.source_id == latest.c.source_id)
            & (SourceRun.started_at == latest.c.started_at),
        )
    ).all()
    return {run.source_id: run for run in runs}


def _rejection_reasons(db: Any, run_ids: list[Any]) -> dict[Any, dict[str, int]]:
    if not run_ids:
        return {}
    reasons: dict[Any, dict[str, int]] = {}
    for run_id, code, count in db.execute(
        select(SourceRunRejection.source_run_id, SourceRunRejection.reason_code, func.count())
        .where(SourceRunRejection.source_run_id.in_(run_ids))
        .group_by(SourceRunRejection.source_run_id, SourceRunRejection.reason_code)
    ):
        reasons.setdefault(run_id, {})[code] = count
    return reasons


@router.get("/sources", summary="Registered sources with authorization, health and freshness")
def admin_sources(db: DbDep, settings: SettingsDep) -> list[dict[str, Any]]:
    """Every source with why it would not run now, credentials presence (never
    values), listing freshness and its latest run's counters and rejection
    reasons."""
    registry = build_default_registry(settings)
    known = set(registry.keys())
    counts = _source_listing_counts(db)
    latest = _latest_runs(db)
    reasons = _rejection_reasons(db, [run.id for run in latest.values()])
    result = []
    for source in db.scalars(select(Source).order_by(Source.source_key)):
        descriptor = registry.descriptor(source.source_key) if source.source_key in known else None
        run = latest.get(source.id)
        result.append(
            _row(source, SOURCE_FIELDS)
            | {
                "policy": source.policy,
                "registered": descriptor is not None,
                "runnable": not_runnable_reason(source, descriptor, settings) is None,
                "not_runnable_reason": not_runnable_reason(source, descriptor, settings),
                "credentials_configured": descriptor.credentials_configured if descriptor else None,
                "full_snapshot": descriptor.full_snapshot if descriptor else None,
                "min_run_interval_seconds": descriptor.min_run_interval_seconds
                if descriptor
                else None,
                "listings": counts.get(
                    source.id, {"present": 0, "missing": 0, "stale_jobs": 0, "closed_jobs": 0}
                ),
                "latest_run": (
                    _row(run, RUN_FIELDS) | {"rejection_reasons": reasons.get(run.id, {})}
                    if run
                    else None
                ),
            }
        )
    return result


@router.get(
    "/sources/readiness",
    summary="Source readiness matrix: authorization, requirements, blockers, evidence",
)
def admin_source_readiness(
    db: DbDep,
    settings: SettingsDep,
    state: ReadinessState | None = None,
    family: str | None = None,
    kind: Literal["fixture", "live"] | None = None,
    enabled: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    """What each source needs before it could be approved or run. A view only:
    it approves and enables nothing. Unknown or undocumented facts are reported
    as ``unknown``, never as permission."""
    registry = build_default_registry(settings)
    stored = {source.source_key: source for source in db.scalars(select(Source))}
    keys = sorted(set(stored) | set(registry.keys()))
    rows = []
    for key in keys:
        descriptor = registry.descriptor(key) if key in registry.keys() else None
        source = stored.get(key) or unsynced_source(descriptor)
        row = source_readiness(source, descriptor, settings) | {"synced": key in stored}
        if state is not None and row["readiness_state"] != state.value:
            continue
        if family is not None and row["provider_family"] != family:
            continue
        if kind is not None and row["source_kind"] != kind:
            continue
        if enabled is not None and row["is_enabled"] != enabled:
            continue
        rows.append(row)
    summary: dict[str, int] = {}
    for row in rows:
        summary[row["readiness_state"]] = summary.get(row["readiness_state"], 0) + 1
    return {
        "total": len(rows),
        "limit": limit,
        "offset": offset,
        "by_state": summary,
        "items": rows[offset : offset + limit],
    }


#: Run counters shown per source in the catalogue.
COUNTERS = ("fetched", "inserted", "updated", "rejected")


def _run_totals(db: Any) -> dict[Any, dict[str, int]]:
    """What each source's kept runs did together (``worker_history_retention_days``)."""
    rows = db.execute(
        select(
            SourceRun.source_id,
            func.count().label("runs"),
            *[
                func.coalesce(func.sum(getattr(SourceRun, f"{name}_count")), 0).label(name)
                for name in COUNTERS
            ],
        ).group_by(SourceRun.source_id)
    ).all()
    return {r.source_id: {name: getattr(r, name) for name in ("runs", *COUNTERS)} for r in rows}


@router.get(
    "/sources/catalogue",
    summary="Every researched source: permission, progress and what it has imported",
)
def admin_source_catalogue(
    db: DbDep,
    settings: SettingsDep,
    category: Category | None = None,
    permission: Permission | None = None,
    stage: Annotated[int | None, Query(ge=1, le=8)] = None,
) -> dict[str, Any]:
    registry = build_default_registry(settings)
    family_of = {key: registry.descriptor(key).provider_family for key in registry.keys()}
    totals, listings = _run_totals(db), _source_listing_counts(db)
    imports: dict[str, list[dict[str, Any]]] = {}
    for source in db.scalars(select(Source).order_by(Source.source_key)):
        family = family_of.get(source.source_key)
        if family is None:
            continue
        kept = totals.get(source.id, {})
        imports.setdefault(family, []).append(
            _row(
                source,
                (
                    "source_key",
                    "is_enabled",
                    "disabled_reason",
                    "last_success_at",
                    "last_failure_at",
                    "last_error_summary",
                ),
            )
            | {name: kept.get(name, 0) for name in ("runs", *COUNTERS)}
            | {"expired": listings.get(source.id, {}).get("closed_jobs", 0)}
        )
    items = []
    by_stage: Counter[int] = Counter()
    for entry in CATALOGUE:
        sources = imports.get(entry.family, []) if entry.family else []
        reached = current_stage(
            entry,
            enabled=any(s["is_enabled"] for s in sources),
            # Only a production database can show that production works.
            verified=settings.environment.strip().lower() == "production"
            and any(s["is_enabled"] and s["last_success_at"] for s in sources),
        )
        if category not in (None, entry.category) or permission not in (None, entry.permission):
            continue
        if stage not in (None, reached.value):
            continue
        by_stage[reached.value] += 1
        items.append(
            _row(
                entry,
                (
                    "key", "name", "url", "coverage", "access", "cost", "authentication",
                    "attribution", "apply_link", "retention", "finding", "alternative",
                    "evidence", "reviewed_on",
                ),
            )
            | {
                "category": entry.category.value,
                "permission": entry.permission.value,
                "stage": reached.value,
                "stage_label": STAGE_LABELS[reached],
                "approved": approved_in_code(entry),
                "sources": sources,
            }
        )  # fmt: skip
    return {"total": len(items), "by_stage": dict(sorted(by_stage.items())), "items": items}


@router.get("/coverage", summary="Coverage of real (live, non-synthetic) persisted listings")
def admin_coverage(
    db: DbDep,
    now: NowDep,
    source_key: Annotated[str | None, Query(max_length=80)] = None,
    include_closed: bool = False,
) -> dict[str, Any]:
    return coverage_report(db, now=now, source_key=source_key, include_closed=include_closed)


@router.get("/coverage/quality", summary="Run outcomes, rejections and duplicates per source")
def admin_coverage_quality(
    db: DbDep,
    now: NowDep,
    days: Annotated[int, Query(ge=1, le=365)] = 30,
    source_key: Annotated[str | None, Query(max_length=80)] = None,
    include_synthetic: bool = False,
) -> dict[str, Any]:
    return quality_report(
        db, now=now, days=days, source_key=source_key, include_synthetic=include_synthetic
    )


class SourceStatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    #: Required when disabling: why (shown to other operators).
    reason: str | None = Field(default=None, min_length=3, max_length=500)
    #: Needed to enable a source whose publisher has not confirmed the use.
    acknowledge_open_permission: bool = False
    #: When disabling: also take down everything the source has listed, at once.
    take_down: bool = False


def _import_now(db: DbDep, source: Source, settings: SettingsDep, now: datetime) -> None:
    """Make the import of a source that is being switched on due, as early as its provider
    allows. Without a task yet, the worker's next start creates one that is due."""
    registry = build_default_registry(settings)
    if source.source_key not in registry.keys():
        return
    descriptor = registry.descriptor(source.source_key)
    earliest = earliest_start(source, descriptor.min_start_interval_seconds)
    due = max(now, earliest) if earliest else now
    db.execute(
        update(ScheduledTask)
        .where(
            ScheduledTask.task_key == f"ingest:{source.source_key}",
            ScheduledTask.next_run_at > due,
            ScheduledTask.lease_owner.is_(None),
        )
        .values(next_run_at=due, updated_at=now)
    )


@router.post(
    "/sources/{source_key}/status",
    summary="Kill switch: enable or disable a source (enabling needs an approved source)",
)
def admin_set_source_status(
    source_key: str, body: SourceStatusChange, db: DbDep, settings: SettingsDep, now: NowDep
) -> dict[str, Any]:
    source = db.scalar(select(Source).where(Source.source_key == source_key).with_for_update())
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source not found")
    taken: dict[str, int] = {}
    if body.enabled and body.take_down:
        raise HTTPException(422, "Listings are taken down only when the source is switched off")
    if body.enabled:
        current = authorization_for(source_key)

        def refuse(code: str, detail: str) -> HTTPException:
            logger.warning(
                "source enable refused",
                extra={
                    "source_key": source_key,
                    "reason": code,
                    "acknowledged": body.acknowledge_open_permission,
                },
            )
            return HTTPException(status.HTTP_409_CONFLICT, detail)

        if source.source_kind == "live" and not may_run(source_key, current):
            withheld = WITHHELD_SOURCES.get(source_key)
            raise refuse(
                "source_not_approved",
                "Only approved live sources can be enabled; approval is a reviewed code change "
                "(docs/SOURCES.md)"
                + (f". Withheld: {withheld} No acknowledgement changes this." if withheld else ""),
            )
        question = OPEN_PERMISSIONS.get(source_key)
        if question and current is not AuthorizationStatus.APPROVED:
            if not body.acknowledge_open_permission:
                raise refuse(
                    "permission_open",
                    f"The publisher has not confirmed this use: {question} To run it anyway, "
                    "the owner's decision must be stated with acknowledge_open_permission=true",
                )
            logger.warning("source enabled with open permission", extra={"source_key": source_key})
        if not source.is_enabled:
            _import_now(db, source, settings, now)
        source.is_enabled = True
        source.disabled_reason = None
    else:
        if not body.reason or not body.reason.strip():
            raise HTTPException(422, "A reason is required to disable a source")
        source.is_enabled = False
        source.disabled_reason = " ".join(body.reason.split())
        if body.take_down:
            taken = takedown.take_down_source(db, source.id, now=now)
    source.enabled_changed_at = now
    source.updated_at = now
    commit(db, settings)
    logger.warning(
        "source status changed",
        extra={"source_key": source_key, "enabled": body.enabled, **taken},
    )
    return _row(source, SOURCE_FIELDS) | taken


@router.get("/runs", summary="Recent source runs")
def admin_runs(
    db: DbDep,
    source_key: str | None = None,
    run_status: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> list[dict[str, Any]]:
    statement = (
        select(SourceRun, Source.source_key)
        .join(Source, Source.id == SourceRun.source_id)
        .order_by(SourceRun.started_at.desc(), SourceRun.id)
        .limit(limit)
        .offset(offset)
    )
    if source_key:
        statement = statement.where(Source.source_key == source_key)
    if run_status:
        statement = statement.where(SourceRun.status == run_status)
    return [_row(run, RUN_FIELDS) | {"source_key": key} for run, key in db.execute(statement)]


@router.get("/runs/{run_id}/rejections", summary="Rejected records for a run")
def admin_run_rejections(run_id: UUID, db: DbDep) -> dict[str, Any]:
    run = db.get(SourceRun, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")
    rows = db.scalars(
        select(SourceRunRejection)
        .where(SourceRunRejection.source_run_id == run_id)
        .order_by(SourceRunRejection.created_at)
    ).all()
    return {
        "rejected_count": run.rejected_count,
        "recorded": [_row(r, ("external_job_id", "reason_code", "detail")) for r in rows],
    }


@router.get("/worker", summary="Schedules, recent task runs and worker heartbeats")
def admin_worker(db: DbDep, limit: Annotated[int, Query(ge=1, le=200)] = 50) -> dict[str, Any]:
    tasks = db.scalars(select(ScheduledTask).order_by(ScheduledTask.task_key)).all()
    runs = db.scalars(select(TaskRun).order_by(TaskRun.started_at.desc()).limit(limit)).all()
    workers = db.scalars(
        select(WorkerHeartbeat).order_by(WorkerHeartbeat.last_seen_at.desc()).limit(20)
    ).all()
    return {
        "schedules": [_row(t, TASK_FIELDS) for t in tasks],
        "recent_task_runs": [
            _row(
                r,
                (
                    "task_key",
                    "worker_id",
                    "attempt",
                    "status",
                    "started_at",
                    "finished_at",
                    "duration_ms",
                    "error",
                    "details",
                ),
            )
            for r in runs
        ],
        "workers": [
            _row(
                w,
                (
                    "worker_id",
                    "hostname",
                    "version",
                    "started_at",
                    "last_seen_at",
                    "stopped_at",
                    "current_task",
                    "tasks_succeeded",
                    "tasks_failed",
                ),
            )
            for w in workers
        ],
    }


@router.get("/jobs/quality", summary="Metadata quality distribution")
def admin_quality(db: DbDep) -> dict[str, Any]:
    buckets = func.width_bucket(Job.quality_score, 0, 101, 5)
    distribution = db.execute(
        select(buckets.label("bucket"), func.count())
        .where(Job.quality_score.is_not(None))
        .group_by("bucket")
        .order_by("bucket")
    ).all()
    flags = db.execute(
        select(func.jsonb_array_elements_text(Job.quality_flags).label("flag"), func.count())
        .group_by("flag")
        .order_by(func.count().desc())
    ).all()
    return {
        "score_buckets": [{"bucket": b, "jobs": n} for b, n in distribution],
        "flags": {flag: n for flag, n in flags},
        "unclassified": db.scalar(select(func.count()).where(Job.classifier_version.is_(None))),
    }


class AccountStatusChange(BaseModel):
    status: Literal["active", "disabled"]


@router.post(
    "/users/{user_id}/status",
    summary="Disable or re-enable an account (revokes sessions on disable)",
)
def admin_set_account_status(
    user_id: UUID, body: AccountStatusChange, db: DbDep, settings: SettingsDep, now: NowDep
) -> dict[str, Any]:
    if not auth_service.set_account_status(db, user_id=user_id, status=body.status, now=now):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    commit(db, settings)
    return {"user_id": str(user_id), "status": body.status}


# --- abuse signals and job reports -------------------------------------------------------


@router.get("/abuse", summary="Registration volume, rate-limit pressure and open job reports")
def admin_abuse(db: DbDep, settings: SettingsDep, now: NowDep) -> dict[str, Any]:
    """Counts only: no addresses, emails or client identifiers (rate-limit keys
    are HMACs). A registration spike from many addresses shows here even though
    no per-IP limit is hit (A-2 alerting is deferred; this is the read-only view)."""

    def registrations(since: timedelta) -> int:
        return int(
            db.scalar(select(func.count()).select_from(User).where(User.created_at >= now - since))
            or 0
        )

    pressure = db.execute(
        select(RateLimitCounter.scope, func.count(), func.max(RateLimitCounter.current_count))
        .where(RateLimitCounter.expires_at > now)
        .group_by(RateLimitCounter.scope)
        .order_by(RateLimitCounter.scope)
    ).all()
    reports = db.execute(
        select(JobReport.reason, func.count())
        .where(JobReport.status == "open")
        .group_by(JobReport.reason)
        .order_by(JobReport.reason)
    ).all()

    def failed_sign_ins(since: timedelta) -> int:
        # Bounded by the index on created_at; which account it was is not shown.
        return int(
            db.scalar(
                select(func.count())
                .select_from(SecurityAuditEvent)
                .where(
                    SecurityAuditEvent.event_type.in_(("login_failed", "miniapp_login_failed")),
                    SecurityAuditEvent.created_at >= now - since,
                )
            )
            or 0
        )

    return {
        "failed_sign_ins": {
            "last_hour": failed_sign_ins(timedelta(hours=1)),
            "last_24h": failed_sign_ins(timedelta(hours=24)),
            "last_7d": failed_sign_ins(timedelta(days=7)),
        },
        "registrations": {
            "last_hour": registrations(timedelta(hours=1)),
            "last_24h": registrations(timedelta(hours=24)),
            "last_7d": registrations(timedelta(days=7)),
        },
        "accounts": dict(db.execute(select(User.status, func.count()).group_by(User.status)).all()),
        "registration_limit_per_hour": settings.auth_register_limit_per_hour,
        "rate_limit_scopes": [
            {"scope": scope, "active_clients": count, "max_count": top}
            for scope, count, top in pressure
        ],
        "open_job_reports": dict(reports),
    }


@router.get("/reports", summary="Open job reports, most-reported jobs first")
def admin_reports(
    db: DbDep, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[dict[str, Any]]:
    rows = db.execute(
        select(
            Job.id,
            Job.title,
            Job.status,
            func.count(JobReport.id).label("reports"),
            func.array_agg(func.distinct(JobReport.reason)).label("reasons"),
            func.max(JobReport.created_at).label("last_reported_at"),
        )
        .join(JobReport, JobReport.job_id == Job.id)
        .where(JobReport.status == "open")
        .group_by(Job.id)
        .order_by(func.count(JobReport.id).desc(), func.max(JobReport.created_at).desc())
        .limit(limit)
    ).all()
    return [
        {
            "job_id": str(row.id),
            "title": row.title,
            "job_status": row.status,
            "reports": row.reports,
            "reasons": sorted(row.reasons),
            "last_reported_at": row.last_reported_at.isoformat(),
        }
        for row in rows
    ]


class ReportResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["resolved", "dismissed"]


@router.post("/reports/{job_id}/resolve", summary="Resolve or dismiss every open report on a job")
def admin_resolve_reports(
    job_id: UUID, body: ReportResolution, db: DbDep, settings: SettingsDep, now: NowDep
) -> dict[str, Any]:
    reports = list(
        db.scalars(select(JobReport).where(JobReport.job_id == job_id, JobReport.status == "open"))
    )
    if not reports:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No open reports for this job")
    for report in reports:
        report.status = body.status
        report.resolved_at = now
    commit(db, settings)
    return {"job_id": str(job_id), "status": body.status, "reports": len(reports)}


class Withdrawal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Who decided (free text; the admin token carries no identity).
    operator: str = Field(min_length=1, max_length=120)
    note: str | None = Field(default=None, max_length=500)


@router.post("/jobs/{job_id}/withdraw", summary="Take a listing down; no import reopens it")
def admin_withdraw_job(
    job_id: UUID, body: Withdrawal, db: DbDep, settings: SettingsDep, now: NowDep
) -> dict[str, Any]:
    if not takedown.take_down_job(db, job_id, now=now):
        raise HTTPException(status.HTTP_409_CONFLICT, "Nothing to take down")
    commit(db, settings)
    logger.warning(
        "listing taken down",
        extra={"job_id": str(job_id), "operator": body.operator, "note": body.note},
    )
    return {"job_id": job_id, "status": "withdrawn"}


# --- notifications (Batch 4) --------------------------------------------------------------


#: Operational thresholds for ``/v1/admin/health`` (engineering defaults).
FAILING_STREAK = 3
#: Tables reported in the storage section (largest first).
STORAGE_TOP_TABLES = 8
STORAGE = text(
    """
    SELECT c.relname, pg_total_relation_size(c.oid) AS bytes, greatest(c.reltuples, 0)::bigint
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relkind = 'r'
    ORDER BY bytes DESC, c.relname LIMIT :limit
    """
)
#: SCREED stores none, but no login role can be kept from creating them
#: (docs/SECURITY.md, "The backup role"). Owners are recorded for every database at once.
LARGE_OBJECTS = text(
    """
    SELECT EXISTS (SELECT 1 FROM pg_largeobject_metadata) OR EXISTS (
        SELECT 1 FROM pg_shdepend WHERE classid = 'pg_largeobject'::regclass AND deptype = 'o')
    """
)


def storage_snapshot(db: Any, settings: Settings, now: datetime) -> dict[str, Any]:
    """Database and largest-table sizes (catalogue statistics; no row data).

    Row counts are the planner's estimates (``reltuples``), so this stays cheap
    enough for a health endpoint. ``source_runs`` is never pruned (see
    docs/RECOVERY.md, retention), so its exact count is reported separately.
    """
    return {
        "database_bytes": capacity.database_bytes(db),
        "large_objects": db.scalar(LARGE_OBJECTS),
        "largest_tables": [
            {"table": name, "bytes": size, "rows_estimate": rows}
            for name, size, rows in db.execute(STORAGE, {"limit": STORAGE_TOP_TABLES})
        ],
        "source_runs": db.scalar(select(func.count()).select_from(SourceRun)),
        "forecast": capacity.forecast(
            db,
            now=now,
            retention_enabled=settings.job_retention_enabled,
            retention_days=settings.job_retention_days,
            undated_days=settings.job_retention_undated_days,
            limit_mb=settings.ops_database_limit_mb,
        ),
    }


@router.get("/job-retention", summary="What job retention would remove now (changes nothing)")
def admin_job_retention(
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
    days: Annotated[int | None, Query(ge=7)] = None,
    undated_days: Annotated[int | None, Query(ge=7)] = None,
) -> dict[str, Any]:
    keep = retention.Periods(
        dated=timedelta(days=days or settings.job_retention_days),
        undated=timedelta(days=undated_days or settings.job_retention_undated_days),
    )
    return {
        "enabled": settings.job_retention_enabled,
        **retention.report(db, now=now, keep=keep),
    }


@router.get("/health", summary="Operational health: worker, tasks, sources, delivery, email")
def admin_health(db: DbDep, request: Request, settings: SettingsDep, now: NowDep) -> dict[str, Any]:
    """``ok`` / ``degraded`` / ``failing`` with machine-readable reasons.

    Counts and ages only: no user data, tokens, URLs or error messages.
    """
    reasons: list[str] = []
    failing: list[str] = []
    worker = worker_liveness(
        db,
        now,
        configured=settings.ops_worker_mode,
        max_gap=timedelta(minutes=settings.ops_worker_max_gap_minutes),
    )
    failing += worker.reasons
    overdue = db.scalar(
        select(func.count()).where(
            ScheduledTask.enabled.is_(True),
            ScheduledTask.next_run_at < worker.tasks_due_by,
            ScheduledTask.lease_owner.is_(None),
        )
    )
    expired_leases = db.scalar(
        select(func.count()).where(
            ScheduledTask.lease_owner.is_not(None), ScheduledTask.lease_expires_at < now
        )
    )
    failing_tasks = list(
        db.scalars(
            select(ScheduledTask.task_key).where(
                ScheduledTask.enabled.is_(True),
                ScheduledTask.consecutive_failures >= FAILING_STREAK,
            )
        )
    )
    oldest_lease = db.scalar(
        select(func.min(ScheduledTask.last_started_at)).where(
            ScheduledTask.lease_owner.is_not(None)
        )
    )
    # Workers that went silent in the last week without recording a stop
    # (killed, crashed, host lost). Informational: a restart is the remedy, and
    # their leases are reported above once expired.
    unclean = db.scalar(
        select(func.count()).where(
            WorkerHeartbeat.stopped_at.is_(None),
            WorkerHeartbeat.last_seen_at < now - SILENT_AFTER,
            WorkerHeartbeat.last_seen_at > now - timedelta(days=7),
        )
    )
    if overdue:
        reasons.append("tasks_overdue")
    if expired_leases:
        reasons.append("task_leases_expired")
    if failing_tasks:
        reasons.append("tasks_failing")
    failing_sources = list(
        db.scalars(
            select(Source.source_key).where(
                Source.is_enabled.is_(True), Source.health_status == "failing"
            )
        )
    )
    if failing_sources:
        reasons.append("sources_failing")
    # Some problems do not end by themselves: reported at once, not after a streak.
    attention = sources_needing_attention(db, now)
    if attention.blocked:
        reasons.append("source_blocked")
    if attention.waiting:
        reasons.append("source_waiting")
    if attention.import_failed:
        reasons.append("source_import_failed")
    # Freshness: an enabled live source that has not ingested successfully for
    # too long (or never) is stale even if no run reported a failure.
    stale_sources = list(
        db.scalars(
            select(Source.source_key).where(
                Source.is_enabled.is_(True),
                Source.source_kind == "live",
                (Source.last_success_at.is_(None))
                | (
                    Source.last_success_at
                    < now - timedelta(hours=settings.ops_ingestion_stale_hours)
                ),
            )
        )
    )
    if stale_sources:
        reasons.append("ingestion_stale")
    disabled_sources = list(
        db.scalars(
            select(Source.source_key)
            .where(Source.is_enabled.is_(False))
            .order_by(Source.source_key)
        )
    )

    # Defence in depth for the authorization gate (Batch 10): the pipeline refuses
    # these, so any hit means the gate or the data was bypassed (e.g. by SQL).
    def unapproved(key: str) -> bool:
        return not may_run(key, authorization_for(key))

    enabled_live = db.scalars(
        select(Source.source_key).where(Source.source_kind == "live", Source.is_enabled.is_(True))
    ).all()
    enabled_unapproved = sorted(filter(unapproved, enabled_live))
    # The checks above look at sources that are on. With none, nothing would ever be
    # imported and every one of them would pass. An unapproved source cannot run either.
    if not set(enabled_live) - set(enabled_unapproved):
        reasons.append("no_live_source")
    recent_runs = db.execute(
        select(Source.source_key, Source.source_kind)
        .join(SourceRun, SourceRun.source_id == Source.id)
        .where(SourceRun.started_at >= now - timedelta(hours=24))
        .distinct()
    ).all()
    unapproved_ran = sorted(k for k, kind in recent_runs if kind == "live" and unapproved(k))
    fixture_ran = sorted(k for k, kind in recent_runs if kind != "live")
    if enabled_unapproved:
        failing.append("source_enabled_without_approval")
    if unapproved_ran:
        failing.append("unapproved_source_ran")
    if settings.is_production and fixture_ran:
        failing.append("fixture_source_ran_in_production")
    api_stats = response_stats.snapshot()
    if api_stats["server_errors"] >= settings.ops_api_error_threshold:
        reasons.append("api_server_errors")
    queue = queue_health(db, now)
    if now - timedelta(seconds=queue["due_backlog_oldest_seconds"]) < worker.notifications_due_by:
        reasons.append("notification_backlog")
    if queue["stale_leases"]:
        reasons.append("notification_leases_expired")
    if sum(queue["failed_last_24h_by_error"].values()):
        reasons.append("notifications_failed_24h")
    email = delivery_mode(get_mailer(request))
    readiness = database_checks(request)
    if readiness["migrations"] != "ok":
        failing.append(f"migrations_{readiness['migrations']}")
    revisions: dict[str, Any] = {}
    storage: dict[str, Any] | None = None
    if readiness["database"] == "ok":
        _, current, expected = database_migration_state(db)
        revisions = {"current_revision": current, "expected_revision": expected}
        storage = storage_snapshot(db, settings, now)
        if storage["database_bytes"] > settings.ops_database_size_warn_mb * 1024 * 1024:
            reasons.append("database_size_high")
        if storage["large_objects"]:
            reasons.append("large_objects_found")
        if capacity.is_low(storage["forecast"]):
            reasons.append("database_capacity_low")
    status_value = "failing" if failing else "degraded" if reasons else "ok"
    return {
        "status": status_value,
        "reasons": failing + reasons,
        "generated_at": now,
        "worker": {
            "mode": worker.mode,
            "last_seen_seconds_ago": (
                int(worker.age.total_seconds()) if worker.age is not None else None
            ),
            "overdue_tasks": overdue,
            "expired_task_leases": expired_leases,
            "oldest_task_lease_seconds": (
                int((now - oldest_lease).total_seconds()) if oldest_lease else None
            ),
            "unclean_stops_7d": unclean,
            "failing_tasks": failing_tasks,
        },
        "ingestion": {
            "failing_enabled_sources": failing_sources,
            "blocked_sources": attention.blocked,
            "waiting_sources": attention.waiting,
            "import_failed_sources": attention.import_failed,
            "stale_enabled_sources": stale_sources,
            "disabled_sources": disabled_sources,
            "enabled_without_approval": enabled_unapproved,
            "enabled_with_open_permission": sorted(
                k
                for k in enabled_live
                if k in OPEN_PERMISSIONS
                and authorization_for(k) is not AuthorizationStatus.APPROVED
            ),
            "unapproved_runs_24h": unapproved_ran,
            "fixture_runs_24h": fixture_ran,
        },
        "api": api_stats,
        "notifications": {
            "telegram_configured": settings.telegram_enabled,
            **queue,
        },
        "email_delivery": email,
        "database": {**readiness, **revisions},
        "storage": storage,
        "storage_warn_bytes": settings.ops_database_size_warn_mb * 1024 * 1024,
        "configuration_problems": len(settings.production_problems()),
    }


@router.get("/notifications/health", summary="Notification queue and delivery health")
def admin_notification_health(db: DbDep, settings: SettingsDep, now: NowDep) -> dict[str, Any]:
    return {
        "telegram_configured": settings.telegram_enabled,
        "webhook_secret_configured": settings.telegram_webhook_secret is not None,
        **queue_health(db, now),
    }


def _count(value: Any) -> int:
    return value if isinstance(value, int) and value >= 0 else 0


@router.get("/telegram/webhook", summary="Webhook registration, as Telegram reports it")
def admin_telegram_webhook(request: Request, now: NowDep) -> dict[str, Any]:
    """Asks Telegram (read-only ``getWebhookInfo``). The registered address holds no
    secret: Telegram sends that in a header and never returns it."""
    client = telegram_client(request)
    if client is None:
        return {"state": "not_configured"}
    try:
        info = client.get_webhook_info()
    except TelegramError as error:
        return {"state": "token_rejected" if error.kind == CONFIGURATION else "unreachable"}
    if not isinstance(info, dict):
        return {"state": "unreachable"}
    last_error = _count(info.get("last_error_date"))
    updates = info.get("allowed_updates")
    return {
        "state": "ok",
        "url": str(info.get("url") or ""),
        "pending_updates": _count(info.get("pending_update_count")),
        "last_error_seconds_ago": (
            max(0, int(now.timestamp()) - last_error) if last_error else None
        ),
        # Empty means Telegram's default set, which includes both kinds the bot needs.
        "allowed_updates": [str(u) for u in updates] if isinstance(updates, list) else [],
    }


@router.get("/notifications/failed", summary="Recent permanently failed notifications")
def admin_failed_notifications(
    db: DbDep, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(Notification)
        .where(Notification.status == "failed")
        .order_by(Notification.updated_at.desc(), Notification.id.desc())
        .limit(limit)
    ).all()
    # No message text, chat ids or personal data: identifiers and sanitized errors only.
    return [
        _row(
            n,
            (
                "id",
                "user_id",
                "job_id",
                "kind",
                "status_reason",
                "attempt_count",
                "last_attempt_at",
                "last_error_code",
                "last_error",
                "created_at",
                "updated_at",
            ),
        )
        for n in rows
    ]


@router.post("/notifications/{notification_id}/retry", summary="Requeue a failed notification")
def admin_retry_notification(
    notification_id: UUID, db: DbDep, settings: SettingsDep, now: NowDep
) -> dict[str, Any]:
    n = db.scalar(select(Notification).where(Notification.id == notification_id).with_for_update())
    if n is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification not found")
    if n.status != "failed":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Only failed notifications can be retried (status: {n.status})",
        )
    log_transitions(
        db,
        [
            {
                "notification_id": n.id,
                "from_status": n.status,
                "to_status": "pending",
                "reason": "admin_retry",
                "attempt": n.attempt_count,
                "at": now,
                "details": {"previous_error": n.last_error_code},
            }
        ],
    )
    n.status, n.status_reason, n.scheduled_at, n.updated_at = "pending", "admin_retry", now, now
    n.attempt_count = 0
    # A fresh delivery window; the worker still re-checks channel and job state.
    n.expires_at = max(n.expires_at, now + timedelta(hours=settings.notify_expiry_hours))
    commit(db, settings)
    return {"id": str(n.id), "status": n.status}


# --- cross-provider duplicate review ------------------------------------------------------

_DUP_JOB_FIELDS = (
    "id",
    "title",
    "company_id",
    "country_code",
    "city",
    "work_mode",
    "employment_type",
    "seniority",
    "status",
    "closed_reason",
    "quality_score",
    "published_at",
    "first_seen_at",
    "is_synthetic",
)


@router.get("/duplicates", summary="Suspected cross-provider duplicates with evidence")
def admin_duplicates(
    db: DbDep,
    status_filter: Annotated[
        Literal["pending", "merged", "distinct", "superseded"], Query(alias="status")
    ] = "pending",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    candidates = list(
        db.scalars(
            select(JobDuplicateCandidate)
            .where(JobDuplicateCandidate.status == status_filter)
            .order_by(
                JobDuplicateCandidate.confidence.desc(),
                JobDuplicateCandidate.detected_at,
                JobDuplicateCandidate.id,
            )
            .limit(limit)
        )
    )
    ids = {c.job_a_id for c in candidates} | {c.job_b_id for c in candidates}
    jobs = {j.id: j for j in db.scalars(select(Job).where(Job.id.in_(ids)))} if ids else {}
    sources: dict[UUID, list[str]] = {}
    company_names: dict[UUID, str] = {}
    if ids:
        for job_id, key in db.execute(
            select(JobSource.job_id, Source.source_key)
            .join(Source, Source.id == JobSource.source_id)
            .where(JobSource.job_id.in_(ids))
            .order_by(Source.source_key)
        ):
            sources.setdefault(job_id, []).append(key)
        company_ids = {j.company_id for j in jobs.values() if j.company_id}
        company_names = dict(
            db.execute(select(Company.id, Company.name).where(Company.id.in_(company_ids))).all()
        )

    def job_view(job_id: UUID) -> dict[str, Any] | None:
        job = jobs.get(job_id)
        if job is None:
            return None
        return _row(job, _DUP_JOB_FIELDS) | {
            "company_name": company_names.get(job.company_id) if job.company_id else None,
            "sources": sources.get(job_id, []),
        }

    return {
        "status": status_filter,
        "pending_total": db.scalar(
            select(func.count()).where(JobDuplicateCandidate.status == "pending")
        ),
        "items": [
            {
                "id": c.id,
                "confidence": c.confidence,
                "evidence": c.evidence,
                "detector_version": c.detector_version,
                "status": c.status,
                "detected_at": c.detected_at,
                "canonical_job_id": c.canonical_job_id,
                "decided_by": c.decided_by,
                "decided_at": c.decided_at,
                "decision_note": c.decision_note,
                "job_a": job_view(c.job_a_id),
                "job_b": job_view(c.job_b_id),
            }
            for c in candidates
        ],
    }


class DuplicateDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["merge", "distinct"]
    #: For ``merge``: which job survives; defaults to the detector's suggestion.
    canonical_job_id: UUID | None = None
    #: Who decided (free text; the admin token carries no identity).
    operator: str = Field(min_length=1, max_length=120)
    note: str | None = Field(default=None, max_length=500)


@router.post(
    "/duplicates/{candidate_id}/decision",
    summary="Merge a suspected duplicate into its canonical job, or mark the pair distinct",
)
def admin_decide_duplicate(
    candidate_id: UUID, body: DuplicateDecision, db: DbDep, settings: SettingsDep, now: NowDep
) -> dict[str, Any]:
    try:
        candidate = dup.decide(
            db,
            candidate_id,
            decision=body.decision,
            actor=f"admin:{' '.join(body.operator.split())}",
            now=now,
            canonical_job_id=body.canonical_job_id,
            note=" ".join(body.note.split()) if body.note else None,
        )
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Candidate not found") from None
    except dup.ReviewError as error:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None
    result = {
        "id": candidate.id,
        "status": candidate.status,
        "canonical_job_id": candidate.canonical_job_id,
        "decided_by": candidate.decided_by,
        "decided_at": candidate.decided_at,
    }
    commit(db, settings)
    logger.warning(
        "duplicate decision",
        extra={"candidate_id": str(candidate_id), "decision": body.decision},
    )
    return result


# --- evidence that an older vacancy is still open -------------------------------------------

_EVIDENCE_FIELDS = tuple(JobRecruitmentEvidence.__table__.c.keys())


class RecruitmentEvidence(BaseModel):
    """What the employer said, where, and when that was checked (``catalogue.evidence``)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: Literal["applications_open", "new_round"]
    basis: Literal["employer_statement", "employer_careers_page", "employer_announcement"]
    source: str = Field(min_length=3, max_length=200)
    reference: str = Field(min_length=3, max_length=2048)
    statement: str = Field(min_length=10, max_length=2000)
    verified_at: AwareDatetime
    round_label: str | None = Field(default=None, min_length=1, max_length=120)
    round_started_at: AwareDatetime | None = None
    operator: str = Field(min_length=1, max_length=120)


class EvidenceWithdrawal(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    operator: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=3, max_length=500)


def _operator(name: str) -> str:
    return f"admin:{' '.join(name.split())}"


@router.get(
    "/jobs/{job_id}/recruitment-evidence",
    summary="A job's dates and the evidence that it is still open",
)
def admin_recruitment_evidence(job_id: UUID, db: DbDep, now: NowDep) -> dict[str, Any]:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return {
        "job_id": job_id,
        "availability": availability(job, now),
        "original_published_at": original_date_of(job),
        "recruited_at": job.recruited_at,
        "open_confirmed_at": job.open_confirmed_at,
        "items": [_row(entry, _EVIDENCE_FIELDS) for entry in evidence.of_job(db, job_id)],
    }


@router.post(
    "/jobs/{job_id}/recruitment-evidence",
    status_code=status.HTTP_201_CREATED,
    summary="Record that the employer confirmed an opening or started a new round",
)
def admin_record_evidence(
    job_id: UUID, body: RecruitmentEvidence, db: DbDep, settings: SettingsDep, now: NowDep
) -> dict[str, Any]:
    fields = body.model_dump(exclude={"operator"})
    try:
        entry = evidence.record(db, job_id, **fields, recorded_by=_operator(body.operator), now=now)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found") from None
    except evidence.EvidenceRefused as error:
        db.rollback()
        raise HTTPException(422, str(error)) from None
    result = _row(entry, _EVIDENCE_FIELDS)
    commit(db, settings)
    logger.warning(
        "recruitment evidence recorded", extra={"job_id": str(job_id), "kind": body.kind}
    )
    return result


@router.post(
    "/recruitment-evidence/{evidence_id}/withdraw",
    summary="Withdraw a record; the job follows the ones that remain",
)
def admin_withdraw_evidence(
    evidence_id: UUID, body: EvidenceWithdrawal, db: DbDep, settings: SettingsDep, now: NowDep
) -> dict[str, Any]:
    try:
        entry = evidence.withdraw(
            db, evidence_id, by=_operator(body.operator), reason=body.reason, now=now
        )
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Evidence not found") from None
    except evidence.EvidenceRefused as error:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None
    result = _row(entry, _EVIDENCE_FIELDS)
    commit(db, settings)
    logger.warning("recruitment evidence withdrawn", extra={"evidence_id": str(evidence_id)})
    return result


# --- safe reprocessing --------------------------------------------------------------------

#: Scheduled tasks an operator may bring forward. Every one is idempotent;
#: ingestion still checks approval and the kill switch when it runs.
_RUNNABLE_PREFIXES = (
    "ingest:",
    "maintenance:reclassify",
    "maintenance:duplicates",
    "maintenance:lifecycle",
    "maintenance:matching",
)


@router.post(
    "/tasks/{task_key}/run-now",
    summary="Bring an idempotent scheduled task forward (reprocess, dedupe, ingest)",
)
def admin_run_task_now(
    task_key: str, db: DbDep, settings: SettingsDep, now: NowDep
) -> dict[str, Any]:
    if not task_key.startswith(_RUNNABLE_PREFIXES):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This task cannot be run on demand")
    task = db.scalar(
        select(ScheduledTask).where(ScheduledTask.task_key == task_key).with_for_update()
    )
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not scheduled")
    if not task.enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "Task is disabled")
    earliest: datetime | None = None
    if task.task_key.startswith("ingest:"):
        source = db.scalar(select(Source).where(Source.source_key == task.task_key[7:]))
        if source is None or not source.is_enabled:
            raise HTTPException(status.HTTP_409_CONFLICT, "Source is not enabled")
        if answer_unknown(db, source):
            raise HTTPException(
                status.HTTP_409_CONFLICT, str(SourceAnswerUnknown(source.source_key))
            )
        registry = build_default_registry(settings)
        if source.source_key in registry.keys():
            descriptor = registry.descriptor(source.source_key)
            if descriptor.kind is SourceKind.LIVE and not may_run(
                descriptor.source_key, descriptor.authorization_status
            ):  # switched on in the data, e.g. by a restore: the worker would refuse it
                raise HTTPException(status.HTTP_409_CONFLICT, "Source is not approved")
            earliest = earliest_start(source, descriptor.min_start_interval_seconds)
            if earliest is not None and earliest <= now:
                earliest = None
    # Never promise a start the provider's minimum interval would refuse.
    task.next_run_at = earliest or min(task.next_run_at, now)
    task.updated_at = now
    commit(db, settings)
    return {
        "task_key": task.task_key,
        "next_run_at": task.next_run_at,
        "earliest_start_at": earliest,  # null when it may start now
    }

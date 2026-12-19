"""/v1/admin — operational visibility (bearer-token protected, never public)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select

from screed_api.api.deps import AdminDep, DbDep, NowDep, SettingsDep, commit
from screed_api.auth import service as auth_service
from screed_api.catalogue.lifecycle import freshness_snapshot
from screed_api.models import (
    Company,
    Job,
    JobSource,
    Notification,
    ScheduledTask,
    Source,
    SourceRun,
    SourceRunRejection,
    TaskRun,
    WorkerHeartbeat,
)
from screed_api.notifications.maintenance import queue_health
from screed_api.notifications.service import log_transitions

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


@router.get("/sources", summary="Registered sources with health and authorization")
def admin_sources(db: DbDep) -> list[dict[str, Any]]:
    return [
        _row(s, SOURCE_FIELDS) | {"policy": s.policy}
        for s in db.scalars(select(Source).order_by(Source.source_key))
    ]


@router.get("/runs", summary="Recent source runs")
def admin_runs(
    db: DbDep,
    source_key: str | None = None,
    run_status: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[dict[str, Any]]:
    statement = (
        select(SourceRun, Source.source_key)
        .join(Source, Source.id == SourceRun.source_id)
        .order_by(SourceRun.started_at.desc())
        .limit(limit)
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


# --- notifications (Batch 4) --------------------------------------------------------------


@router.get("/notifications/health", summary="Notification queue and delivery health")
def admin_notification_health(db: DbDep, settings: SettingsDep, now: NowDep) -> dict[str, Any]:
    return {
        "telegram_configured": settings.telegram_enabled,
        "webhook_secret_configured": settings.telegram_webhook_secret is not None,
        **queue_health(db, now),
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

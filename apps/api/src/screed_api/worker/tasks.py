"""Task handlers and the schedule plan.

Each handler opens its own short sessions; none holds a transaction across
network I/O (ingestion fetches happen inside the pipeline, outside transactions).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from screed_api.catalogue.lifecycle import refresh_lifecycle
from screed_api.catalogue.reclassify import reclassify_batch
from screed_api.config import Settings
from screed_api.ingestion.contracts import AuthorizationStatus, SourceKind
from screed_api.ingestion.pipeline import IngestionPipeline
from screed_api.ingestion.registry import ConnectorRegistry, SourceNotRunnable
from screed_api.ingestion.runs import SourceBusy
from screed_api.models import SourceRun, SourceRunRejection
from screed_api.worker.scheduler import TaskSpec, prune_history


class TaskSkipped(Exception):
    """The task had nothing it was allowed to do (not a failure)."""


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
    """Apply the documented retention policy to operational history only."""
    now = ctx.now()
    keep = timedelta(days=ctx.settings.worker_history_retention_days)
    with ctx.session_factory() as session, session.begin():
        task_runs = prune_history(session, now=now, keep=keep)
        old_runs = select(SourceRun.id).where(SourceRun.started_at < now - keep)
        rejections = (
            session.execute(
                delete(SourceRunRejection)
                .where(SourceRunRejection.source_run_id.in_(old_runs))
                .execution_options(synchronize_session=False)
            ).rowcount
            or 0
        )
    return {"task_runs_deleted": task_runs, "rejections_deleted": rejections}


HANDLERS: dict[str, Handler] = {
    "ingest": ingest,
    "lifecycle": lifecycle,
    "reclassify": reclassify,
    "recover_runs": recover_runs,
    "prune": prune,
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
        specs.append(TaskSpec(f"ingest:{key}", "ingest", ingest_interval, {"source_key": key}))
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
            "maintenance:recover_runs",
            "recover_runs",
            max(3600, settings.ingestion_stale_run_after_seconds),
            {},
        ),
        TaskSpec("maintenance:prune", "prune", 24 * 3600, {}),
    ]
    return specs

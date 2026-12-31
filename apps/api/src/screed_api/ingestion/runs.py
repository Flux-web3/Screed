"""Source-run lifecycle: start, progress, finish and stale-run recovery.

Exclusivity comes from the partial unique index
``uq_source_runs_one_running_per_source``. A run that dies without finishing
(process crash, lost database connection) is reclaimed by the next start once
its heartbeat is older than ``stale_after``, so no run stays ``running``
forever.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import case, func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from screed_api.ingestion.contracts import ConnectorError
from screed_api.ingestion.persistence import BatchResult, Rejection
from screed_api.models import JobSource, Source, SourceRun, SourceRunRejection

logger = logging.getLogger("screed.ingestion")

MAX_SUMMARY_LENGTH = 1000
FAILING_AFTER_CONSECUTIVE_FAILURES = 3
#: ``sources.sync_state`` key: no request to the provider before this time (UTC, ISO
#: 8601), because the provider said so. Written only by :func:`settle_answer`.
NOT_BEFORE = "not_before"
#: ``sources.sync_state`` key: the run that sent a request whose answer is not recorded
#: yet. Set before the request, removed with the answer. Left behind by a run that is
#: over, it means the provider may have asked for a wait nobody saved: no import starts
#: until an operator settles it (docs/OPERATIONS.md, "Jobicy's answer was not recorded").
UNANSWERED_RUN = "unanswered_run"


class SourceBusy(Exception):
    """Another run for this source is already in progress."""


class SourceTooSoon(Exception):
    """The source may not start another import before ``earliest_start_at``."""

    def __init__(self, source_key: str, earliest_start_at: datetime) -> None:
        super().__init__(
            f"source {source_key!r} may not start another import before "
            f"{earliest_start_at.isoformat(timespec='seconds')}"
        )
        self.earliest_start_at = earliest_start_at


class SourceAnswerUnknown(Exception):
    """An import ended before the provider's last answer was recorded."""

    def __init__(self, source_key: str) -> None:
        super().__init__(
            f"source {source_key!r}: an import ended before the provider's answer was recorded; "
            "it may have asked for a wait, so no import starts until an operator settles it "
            "(docs/OPERATIONS.md)"
        )


def answer_unknown(session: Session, source: Source) -> bool:
    """Whether a request's answer was lost: marked, and its import no longer running."""
    if UNANSWERED_RUN not in (source.sync_state or {}):
        return False
    running = select(SourceRun.id).where(
        SourceRun.source_id == source.id, SourceRun.status == "running"
    )
    return session.scalar(running.limit(1)) is None


def earliest_start(source: Source, min_start_interval_seconds: int) -> datetime | None:
    """When the source may next start an import; ``None`` when nothing limits it.

    The later of two limits: the minimum interval, counted from the last start
    whatever its outcome (a failed or crashed import reached the provider too), and
    the wait the provider last asked for."""
    limits = []
    if min_start_interval_seconds > 0 and source.last_run_started_at is not None:
        limits.append(source.last_run_started_at + timedelta(seconds=min_start_interval_seconds))
    not_before = (source.sync_state or {}).get(NOT_BEFORE)
    if not_before is not None:
        limits.append(datetime.fromisoformat(not_before))
    return max(limits, default=None)


def mark_request(session: Session, source_id: UUID, run_id: UUID) -> None:
    """Record, before it is sent, that ``run_id`` has a request without an answer."""
    source = session.scalars(select(Source).where(Source.id == source_id).with_for_update()).one()
    status = session.scalar(select(SourceRun.status).where(SourceRun.id == run_id))
    if status != "running":
        raise ConnectorError(
            "run_reclaimed", "this run was given up; it sends no more requests", retryable=False
        )
    source.sync_state = {**(source.sync_state or {}), UNANSWERED_RUN: str(run_id)}


def settle_answer(
    session: Session, source_id: UUID, run_id: UUID, until: datetime | None = None
) -> None:
    """Record the answer to ``run_id``'s last request. ``until``: the provider wants no
    request before then; a longer wait already saved is kept."""
    source = session.scalars(select(Source).where(Source.id == source_id).with_for_update()).one()
    state = dict(source.sync_state or {})
    if state.get(UNANSWERED_RUN) == str(run_id):
        del state[UNANSWERED_RUN]
    saved = state.get(NOT_BEFORE)
    if until is not None and (saved is None or datetime.fromisoformat(saved) < until):
        state[NOT_BEFORE] = until.isoformat()
    source.sync_state = state
    session.flush()


def truncate(text: str | None, limit: int = MAX_SUMMARY_LENGTH) -> str | None:
    if text is None:
        return None
    return text if len(text) <= limit else text[: limit - 3] + "..."


def recover_stale_runs(
    session: Session, source_id: UUID, now: datetime, stale_after: timedelta
) -> int:
    cutoff = now - stale_after
    result = session.execute(
        update(SourceRun)
        .where(
            SourceRun.source_id == source_id,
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
    )
    return result.rowcount or 0


def start_run(
    session: Session,
    source: Source,
    now: datetime,
    trigger: str,
    *,
    min_start_interval_seconds: int,
) -> UUID:
    """Insert a running run inside a savepoint; raise :class:`SourceBusy` on conflict.

    Every import starts here, so this is where the provider's minimum time
    between starts and any wait it asked for are enforced (:class:`SourceTooSoon`). The caller holds the
    ``sources`` row lock (``registry.sync_source``) and reads ``now`` after taking
    it, so of several simultaneous starts only the first passes. While an earlier
    answer is unknown, no start passes at all (:class:`SourceAnswerUnknown`).
    """
    if answer_unknown(session, source):
        raise SourceAnswerUnknown(source.source_key)
    earliest = earliest_start(source, min_start_interval_seconds)
    if earliest is not None and now < earliest:
        raise SourceTooSoon(source.source_key, earliest)
    try:
        with session.begin_nested():
            run_id = session.execute(
                insert(SourceRun)
                .values(
                    source_id=source.id,
                    status="running",
                    started_at=now,
                    heartbeat_at=now,
                    trigger=trigger[:32],
                )
                .returning(SourceRun.id)
            ).scalar_one()
    except IntegrityError:
        raise SourceBusy(f"source {source.source_key!r} already has a running run") from None
    source.last_run_started_at = now
    return run_id


def record_page(
    session: Session,
    run_id: UUID,
    *,
    fetched: int,
    batch: BatchResult,
    rejections: list[Rejection],
    cursor: str | None,
    retries: int,
    rate_limit_wait_ms: int,
    now: datetime,
    rejection_budget: int,
) -> int:
    """Add one committed page's counters to the run; returns rejections stored."""
    rejected = len(rejections)
    session.execute(
        update(SourceRun)
        .where(SourceRun.id == run_id)
        .values(
            fetched_count=SourceRun.fetched_count + fetched,
            accepted_count=SourceRun.accepted_count + batch.accepted,
            rejected_count=SourceRun.rejected_count + rejected,
            inserted_count=SourceRun.inserted_count + batch.inserted,
            updated_count=SourceRun.updated_count + batch.updated,
            unchanged_count=SourceRun.unchanged_count + batch.unchanged,
            merged_count=SourceRun.merged_count + batch.merged,
            duplicate_count=SourceRun.duplicate_count + batch.duplicates,
            pages_fetched=SourceRun.pages_fetched + 1,
            retry_count=SourceRun.retry_count + retries,
            rate_limit_wait_ms=SourceRun.rate_limit_wait_ms + rate_limit_wait_ms,
            last_cursor=cursor,
            heartbeat_at=now,
        )
        .execution_options(synchronize_session=False)
    )
    stored = rejections[: max(0, rejection_budget)]
    if stored:
        session.execute(
            insert(SourceRunRejection),
            [
                {
                    "source_run_id": run_id,
                    "external_job_id": truncate(r.external_id, 300),
                    "reason_code": r.reason.value,
                    "detail": truncate(r.detail),
                }
                for r in stored
            ],
        )
    return len(stored)


def record_failed_attempts(
    session: Session, run_id: UUID, *, retries: int, rate_limit_wait_ms: int, now: datetime
) -> None:
    session.execute(
        update(SourceRun)
        .where(SourceRun.id == run_id)
        .values(
            retry_count=SourceRun.retry_count + retries,
            rate_limit_wait_ms=SourceRun.rate_limit_wait_ms + rate_limit_wait_ms,
            heartbeat_at=now,
        )
        .execution_options(synchronize_session=False)
    )


def active_listings(session: Session, source_id: UUID) -> int:
    """How many listings the source still shows, as far as the last imports know."""
    return (
        session.scalar(
            select(func.count())
            .select_from(JobSource)
            .where(JobSource.source_id == source_id, JobSource.missing_since.is_(None))
        )
        or 0
    )


def finish_run(
    session: Session,
    *,
    source_id: UUID,
    run_id: UUID,
    status: str,
    now: datetime,
    error_code: str | None = None,
    error_summary: str | None = None,
    new_sync_state: dict[str, Any] | None = None,
    mark_missing: bool = False,
) -> int:
    """Finish a run; returns how many listings were newly marked missing.

    ``mark_missing`` is only valid for a fully successful run of a
    full-snapshot source: listings that run did not return are marked
    ``missing_since`` (they are never deleted; lifecycle decides what follows).
    """
    if mark_missing and status != "succeeded":
        raise ValueError("listings can only be marked missing after a successful run")
    if status not in ("succeeded", "partial", "failed"):
        raise ValueError(f"invalid terminal status {status!r}")
    missing = 0
    if mark_missing:
        missing = (
            session.execute(
                update(JobSource)
                .where(
                    JobSource.source_id == source_id,
                    JobSource.missing_since.is_(None),
                    JobSource.last_source_run_id.is_distinct_from(run_id),
                )
                .values(missing_since=now, updated_at=now)
                .execution_options(synchronize_session=False)
            ).rowcount
            or 0
        )
    session.execute(
        update(SourceRun)
        .where(SourceRun.id == run_id, SourceRun.status == "running")
        .values(
            missing_count=missing,
            status=status,
            finished_at=now,
            heartbeat_at=now,
            error_code=error_code,
            error_summary=truncate(error_summary),
        )
        .execution_options(synchronize_session=False)
    )
    source_values: dict[str, Any]
    if status == "succeeded":
        source_values = {
            "health_status": "healthy",
            "consecutive_failures": 0,
            "last_success_at": now,
            "last_error_summary": None,
        }
        if new_sync_state is not None:
            # What was recorded about requests since this run read the state must
            # survive its success.
            saved = session.scalar(
                select(Source.sync_state).where(Source.id == source_id).with_for_update()
            )
            kept = {k: v for k, v in (saved or {}).items() if k in (NOT_BEFORE, UNANSWERED_RUN)}
            source_values["sync_state"] = {**new_sync_state, **kept}
    else:
        failures = Source.consecutive_failures + 1
        source_values = {
            "consecutive_failures": failures,
            "last_failure_at": now,
            "last_error_summary": truncate(error_summary),
            "health_status": _failure_health(failures),
        }
    source_values["updated_at"] = now
    updated = session.execute(
        update(Source)
        .where(Source.id == source_id)
        .values(**source_values)
        .returning(Source.source_key, Source.consecutive_failures)
        .execution_options(synchronize_session=False)
    ).one_or_none()
    if updated is not None and updated.consecutive_failures == FAILING_AFTER_CONSECUTIVE_FAILURES:
        # Logged once, on the transition to "failing", for log-based alerting.
        logger.error(
            "source is failing",
            extra={
                "source_key": updated.source_key,
                "consecutive_failures": updated.consecutive_failures,
                "error_code": error_code,
                "alert": "source_failing",
            },
        )
    return missing


def _failure_health(failures: Any) -> Any:
    return case(
        (failures >= FAILING_AFTER_CONSECUTIVE_FAILURES, "failing"),
        else_="degraded",
    )

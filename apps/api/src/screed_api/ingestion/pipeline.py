"""Ingestion pipeline: run one connector end to end.

Per page the order is always:

1. wait for the source's rate limit, then fetch (retrying transient errors)
   — no database connection is held;
2. normalize and validate in memory;
3. one short transaction: batch upsert + run counters + cursor checkpoint.

Pages committed before a failure are kept, and the run ends ``partial``.
A failure before any page was committed ends ``failed``. Sync state (e.g. an
incremental watermark) advances only after a fully successful run.
"""

from __future__ import annotations

import logging
import random
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.orm import Session, sessionmaker

from screed_api.config import Settings
from screed_api.ingestion.contracts import (
    CandidateRejected,
    ConnectorDescriptor,
    ConnectorError,
    FetchContext,
    RejectionReason,
    SourceConnector,
    SourceKind,
    SourcePage,
    rejection_from_validation_error,
)
from screed_api.ingestion.http import requested_wait
from screed_api.ingestion.persistence import (
    PreparedCandidate,
    Rejection,
    SourceContext,
    write_batch,
)
from screed_api.ingestion.registry import SourceNotRunnable, ensure_runnable, sync_source
from screed_api.ingestion.resilience import (
    Clock,
    RateLimiter,
    RetryPolicy,
    RetryStats,
    call_with_retry,
)
from screed_api.ingestion.runs import (
    SourceTooSoon,
    finish_run,
    record_failed_attempts,
    record_page,
    recover_stale_runs,
    save_required_wait,
    start_run,
)

logger = logging.getLogger("screed.ingestion")

#: Published timestamps further in the future than this are treated as bad data.
FUTURE_PUBLICATION_TOLERANCE = timedelta(days=1)
#: Bounds for a wait a provider asks for: "0" still means a pause, and an absurdly
#: large number must stay a valid date.
MIN_REQUIRED_WAIT_SECONDS = 1.0
MAX_REQUIRED_WAIT_SECONDS = 10 * 365 * 86400.0


@dataclass
class RunReport:
    source_key: str
    run_id: UUID
    status: str
    pages: int = 0
    fetched: int = 0
    accepted: int = 0
    rejected: int = 0
    inserted: int = 0
    merged: int = 0
    updated: int = 0
    unchanged: int = 0
    duplicates: int = 0
    retries: int = 0
    requests: int = 0
    rate_limit_wait_seconds: float = 0.0
    recovered_stale_runs: int = 0
    missing_marked: int = 0
    error_code: str | None = None
    error_summary: str | None = None
    rejection_reasons: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["run_id"] = str(self.run_id)
        return data


class IngestionPipeline:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        settings: Settings,
        *,
        clock: Clock | None = None,
        rng: random.Random | None = None,
        now: Callable[[], datetime] | None = None,
        retry_policy: RetryPolicy | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.clock = clock or Clock()
        self.rng = rng or random.Random()
        self.now = now or (lambda: datetime.now(UTC))
        self.retry_policy = retry_policy or RetryPolicy(
            max_attempts=settings.ingestion_retry_max_attempts,
            base_delay_seconds=settings.ingestion_retry_base_delay_seconds,
            max_delay_seconds=settings.ingestion_retry_max_delay_seconds,
        )

    # -- helpers -----------------------------------------------------------
    def _prepare(
        self, connector: SourceConnector, page: SourcePage, observed_at: datetime
    ) -> tuple[list[PreparedCandidate], list[Rejection]]:
        prepared: list[PreparedCandidate] = []
        rejections: list[Rejection] = []
        store_raw = connector.descriptor.policy.store_raw_payload
        for listing in page.listings:
            try:
                try:
                    candidate = connector.normalize(listing)
                except ValidationError as error:
                    raise rejection_from_validation_error(error) from None
                if (
                    candidate.published_at is not None
                    and candidate.published_at > observed_at + FUTURE_PUBLICATION_TOLERANCE
                ):
                    raise CandidateRejected(
                        RejectionReason.PUBLISHED_IN_FUTURE,
                        f"published_at {candidate.published_at.isoformat()} is in the future",
                    )
            except CandidateRejected as rejected:
                rejections.append(Rejection(listing.external_id, rejected.reason, rejected.detail))
                continue
            except Exception as error:  # noqa: BLE001 - a bad record must not kill the run
                rejections.append(
                    Rejection(
                        listing.external_id,
                        RejectionReason.INVALID_RECORD,
                        f"normalizer raised {type(error).__name__}",
                    )
                )
                continue
            prepared.append(
                PreparedCandidate(candidate, dict(listing.payload) if store_raw else None)
            )
        return prepared, rejections

    def _keep_wait(
        self, error: ConnectorError, descriptor: ConnectorDescriptor, source_id: UUID
    ) -> ConnectorError:
        """The error to raise once the wait the provider asked for is saved.

        A wait within the retry policy's longest delay is slept in full and the
        request is tried again; a longer one ends the import."""
        now = self.now()
        wait: float | None = None
        if error.retry_after is not None:
            wait = requested_wait(error.retry_after, now)
        elif error.code != "rate_limited":
            return error  # no wait asked for: the shared backoff applies
        if wait is None:
            wait = float(descriptor.unspecified_wait_seconds)
        wait = min(max(wait, MIN_REQUIRED_WAIT_SECONDS), MAX_REQUIRED_WAIT_SECONDS)
        until = now + timedelta(seconds=wait)
        with self.session_factory() as session, session.begin():
            save_required_wait(session, source_id, until)
        short = wait <= self.retry_policy.max_delay_seconds
        return ConnectorError(
            error.code,
            f"{error.message}; no request before {until.isoformat(timespec='seconds')}",
            retryable=error.retryable and short,
            retry_after_seconds=wait,
        )

    # -- main entry point --------------------------------------------------
    def run(self, connector: SourceConnector, *, trigger: str = "manual") -> RunReport:
        descriptor = connector.descriptor
        refused: SourceNotRunnable | SourceTooSoon | None = None
        with self.session_factory() as session, session.begin():
            # Registration is committed even when the source may not run, so
            # operators can see every connector and its authorization state.
            source = sync_source(session, descriptor)
            started = self.now()  # after the row lock, which another start may have held
            try:
                ensure_runnable(source, descriptor, self.settings)
                recovered = recover_stale_runs(
                    session,
                    source.id,
                    started,
                    timedelta(seconds=self.settings.ingestion_stale_run_after_seconds),
                )
                run_id = start_run(
                    session,
                    source,
                    started,
                    trigger,
                    min_start_interval_seconds=descriptor.min_start_interval_seconds,
                )
                source_id = source.id
                sync_state = dict(source.sync_state or {})
                rate_limit = min(source.rate_limit_per_minute, descriptor.rate_limit_per_minute)
            except (SourceNotRunnable, SourceTooSoon) as error:
                refused = error
        if refused is not None:
            raise refused

        report = RunReport(descriptor.source_key, run_id, "running", recovered_stale_runs=recovered)
        context = SourceContext(
            source_id=source_id,
            urls_identify_jobs=descriptor.urls_identify_jobs,
            store_raw_payload=descriptor.policy.store_raw_payload,
            is_synthetic=descriptor.kind is SourceKind.FIXTURE,
        )
        fetch_context = FetchContext(
            source_key=descriptor.source_key,
            sync_state=sync_state,
            max_items_per_page=self.settings.ingestion_max_items_per_page,
        )
        limiter = RateLimiter(rate_limit, self.clock)
        request_budget = min(
            self.settings.ingestion_max_requests_per_run,
            descriptor.max_requests_per_run or self.settings.ingestion_max_requests_per_run,
        )
        rejection_budget = self.settings.ingestion_max_rejections_recorded
        cursor: str | None = None
        seen_cursors: set[str] = set()
        status = "succeeded"
        error_code: str | None = None
        error_summary: str | None = None

        try:
            while True:
                if report.pages >= self.settings.ingestion_max_pages_per_run:
                    status, error_code = "partial", "page_limit_reached"
                    error_summary = (
                        f"stopped after {report.pages} pages; more pages remain at the source"
                    )
                    break

                stats = RetryStats()
                wait_before = limiter.total_wait_seconds
                page_cursor = cursor

                def fetch(page_cursor: str | None = page_cursor) -> SourcePage:
                    try:
                        return connector.fetch_page(page_cursor, fetch_context)
                    except ConnectorError as error:
                        if not descriptor.unspecified_wait_seconds:
                            raise
                        raise self._keep_wait(error, descriptor, source_id) from None

                def before_attempt() -> None:
                    if report.requests >= request_budget:
                        raise ConnectorError(
                            "request_budget_exhausted",
                            f"stopped after {report.requests} fetch attempts "
                            f"(budget {request_budget}); more pages may remain at the source",
                            retryable=False,
                        )
                    report.requests += 1
                    limiter.acquire()

                try:
                    page = call_with_retry(
                        fetch,
                        self.retry_policy,
                        clock=self.clock,
                        rng=self.rng,
                        stats=stats,
                        before_attempt=before_attempt,
                    )
                    if len(page.listings) > self.settings.ingestion_max_items_per_page:
                        raise ConnectorError(
                            "page_too_large",
                            f"page returned {len(page.listings)} items; limit is "
                            f"{self.settings.ingestion_max_items_per_page}",
                            retryable=False,
                        )
                except ConnectorError as error:
                    wait_ms = int((limiter.total_wait_seconds - wait_before) * 1000)
                    report.retries += stats.retries
                    with self.session_factory() as session, session.begin():
                        record_failed_attempts(
                            session,
                            run_id,
                            retries=stats.retries,
                            rate_limit_wait_ms=wait_ms,
                            now=self.now(),
                        )
                    status = "partial" if report.pages > 0 else "failed"
                    error_code = error.code
                    error_summary = error.message
                    break

                observed_at = self.now()
                prepared, rejections = self._prepare(connector, page, observed_at)
                wait_ms = int((limiter.total_wait_seconds - wait_before) * 1000)

                with self.session_factory() as session, session.begin():
                    batch = write_batch(
                        session,
                        source=context,
                        run_id=run_id,
                        observed_at=observed_at,
                        prepared=prepared,
                    )
                    all_rejections = rejections + batch.rejections
                    stored = record_page(
                        session,
                        run_id,
                        fetched=len(page.listings),
                        batch=batch,
                        rejections=all_rejections,
                        cursor=page.next_cursor,
                        retries=stats.retries,
                        rate_limit_wait_ms=wait_ms,
                        now=observed_at,
                        rejection_budget=rejection_budget,
                    )
                rejection_budget -= stored

                report.pages += 1
                report.fetched += len(page.listings)
                report.accepted += batch.accepted
                report.rejected += len(all_rejections)
                report.inserted += batch.inserted
                report.merged += batch.merged
                report.updated += batch.updated
                report.unchanged += batch.unchanged
                report.duplicates += batch.duplicates
                report.retries += stats.retries
                for rejection in all_rejections:
                    key = rejection.reason.value
                    report.rejection_reasons[key] = report.rejection_reasons.get(key, 0) + 1

                cursor = page.next_cursor
                if cursor is None:
                    break
                if cursor in seen_cursors:
                    # A connector bug would otherwise loop until the page limit.
                    status, error_code = "partial", "cursor_loop"
                    error_summary = "connector returned a cursor it had already returned"
                    break
                seen_cursors.add(cursor)
        except BaseException as error:
            # Database failure, programming error or interruption mid-run.
            status = "partial" if report.pages > 0 else "failed"
            error_code = "internal_error" if isinstance(error, Exception) else "interrupted"
            error_summary = f"{type(error).__name__} during ingestion"
            try:
                self._finish(report, source_id, status, error_code, error_summary, None, limiter)
            except Exception:  # noqa: BLE001 - already logged; keep the original error
                pass
            raise

        new_state = None
        if status == "succeeded":
            new_state = connector.next_sync_state(sync_state, self.now())
        self._finish(
            report,
            source_id,
            status,
            error_code,
            error_summary,
            new_state,
            limiter,
            mark_missing=status == "succeeded" and descriptor.full_snapshot,
        )
        return report

    def _finish(
        self,
        report: RunReport,
        source_id: UUID,
        status: str,
        error_code: str | None,
        error_summary: str | None,
        new_state: dict[str, Any] | None,
        limiter: RateLimiter,
        *,
        mark_missing: bool = False,
    ) -> None:
        report.status = status
        report.error_code = error_code
        report.error_summary = error_summary
        report.rate_limit_wait_seconds = round(limiter.total_wait_seconds, 3)
        try:
            with self.session_factory() as session, session.begin():
                report.missing_marked = finish_run(
                    session,
                    source_id=source_id,
                    run_id=report.run_id,
                    status=status,
                    now=self.now(),
                    error_code=error_code,
                    error_summary=error_summary,
                    new_sync_state=new_state,
                    mark_missing=mark_missing,
                )
        except Exception:
            # The run stays "running" until stale-run recovery reclaims it.
            logger.exception("could not finalize source run %s", report.run_id)
            raise
        log = logger.info if status == "succeeded" else logger.warning
        log(
            "source run finished",
            extra={"source_key": report.source_key, "run_id": str(report.run_id), "status": status},
        )

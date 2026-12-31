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
from sqlalchemy.exc import DBAPIError, DisconnectionError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.orm import Session, sessionmaker

from screed_api.config import Settings
from screed_api.ingestion.approvals import as_search_result
from screed_api.ingestion.contacts import protect_contacts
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
from screed_api.ingestion.pay import plausible_pay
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
    SourceAnswerUnknown,
    SourceTooSoon,
    active_listings,
    finish_run,
    mark_request,
    record_failed_attempts,
    record_page,
    recover_stale_runs,
    settle_answer,
    start_run,
)

logger = logging.getLogger("screed.ingestion")

#: Published timestamps further in the future than this are treated as bad data.
FUTURE_PUBLICATION_TOLERANCE = timedelta(days=1)
#: A small employer can really close its last jobs. A source that listed at least this
#: many and suddenly has none that can be used is taken for broken.
EMPTY_SNAPSHOT_FLOOR = 10
#: Bounds for a wait a provider asks for: "0" still means a pause, and an absurdly
#: large number must stay a valid date.
MIN_REQUIRED_WAIT_SECONDS = 1.0
MAX_REQUIRED_WAIT_SECONDS = 10 * 365 * 86400.0
#: Pauses between attempts to record a provider's answer while the database is
#: unavailable: about five minutes, well inside the worker job's 20-minute limit.
RECORD_RETRY_DELAYS = (1.0, 2.0, 4.0, 8.0, 15.0, 30.0, 60.0, 60.0, 60.0, 60.0)
DATABASE_OUTAGE = (DBAPIError, DisconnectionError, PoolTimeout)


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
    past_retention: int = 0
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


class AnswerKeeper:
    """Makes sure no answer of a provider whose waits are kept in full gets lost.

    Every request is marked in the database before it is sent, and the mark is removed
    in the transaction that records the answer. If the process or the database fails in
    between, the mark stays and ``runs.start_run`` refuses every later import."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        clock: Clock,
        descriptor: ConnectorDescriptor,
        source_id: UUID,
        run_id: UUID,
        longest_pause: float,
    ) -> None:
        self.session_factory = session_factory
        self.clock = clock
        self.descriptor = descriptor
        self.source_id = source_id
        self.run_id = run_id
        self.longest_pause = longest_pause
        #: A request was sent and what came back is not known.
        self.open = False
        #: A wait the provider asked for that is not saved yet.
        self.unsaved: datetime | None = None
        self._delays = list(RECORD_RETRY_DELAYS)  # shared by the whole import

    def before_request(self) -> None:
        with self.session_factory() as session, session.begin():
            mark_request(session, self.source_id, self.run_id)
        self.open = True

    def settle(self, session: Session) -> None:
        """Record the last answer inside the caller's transaction, if it is known.

        Call it first there: it locks the source row, which a starting import locks
        before anything else, and writing jobs takes a weaker lock on the same row."""
        if not self.open:
            settle_answer(session, self.source_id, self.run_id, self.unsaved)

    def through_outage(self, record: Callable[[], None]) -> None:
        """Run ``record`` until the database accepts it or the time for that is up."""
        while True:
            try:
                return record()
            except DATABASE_OUTAGE as error:
                if not self._delays:
                    raise
                delay = self._delays.pop(0)
                logger.warning(
                    "database unavailable; recording the provider's answer again in %s s",
                    delay,
                    extra={"source_key": self.descriptor.source_key, "error": type(error).__name__},
                )
                self.clock.sleep(delay)

    def failed(self, error: ConnectorError, now: datetime) -> ConnectorError:
        """The error to raise for a failed request, once any wait it asks for is saved.

        A wait within the retry policy's longest delay is slept in full and the
        request is tried again; a longer one ends the import."""
        wait: float | None = None
        if error.retry_after is not None:
            wait = requested_wait(error.retry_after, now)
        elif error.code not in ("rate_limited", "connector_bug"):
            self.open = False
            return error  # no wait asked for: the shared backoff applies
        if wait is None:
            wait = float(self.descriptor.unspecified_wait_seconds)
        wait = min(max(wait, MIN_REQUIRED_WAIT_SECONDS), MAX_REQUIRED_WAIT_SECONDS)
        until = now + timedelta(seconds=wait)
        # Logged first: if nothing can be saved, this line is the only record.
        logger.warning(
            "%s wants no request before %s",
            self.descriptor.source_key,
            until.isoformat(),
            extra={"source_key": self.descriptor.source_key, "run_id": str(self.run_id)},
        )
        self.unsaved, self.open = until, False
        message = f"{error.message}; no request before {until.isoformat(timespec='seconds')}"

        def save() -> None:
            with self.session_factory() as session, session.begin():
                self.settle(session)

        try:
            self.through_outage(save)
        except DATABASE_OUTAGE:
            logger.critical(
                "%s wants no request before %s and this could not be saved; imports stay "
                "blocked until an operator records it (docs/OPERATIONS.md)",
                self.descriptor.source_key,
                until.isoformat(),
                extra={"source_key": self.descriptor.source_key, "alert": "wait_not_saved"},
            )
            return ConnectorError(error.code, f"{message} (not saved)", retryable=False)
        self.unsaved = None
        return ConnectorError(
            error.code,
            message,
            retryable=error.retryable and wait <= self.longest_pause,
            retry_after_seconds=wait,
        )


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
                    candidate = plausible_pay(protect_contacts(connector.normalize(listing)))
                    whole = candidate
                    candidate = as_search_result(connector.descriptor.source_key, candidate)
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
                PreparedCandidate(
                    candidate,
                    dict(listing.payload) if store_raw else None,
                    full_text=(whole.description or None) if whole is not candidate else None,
                )
            )
        return prepared, rejections

    # -- main entry point --------------------------------------------------
    def run(self, connector: SourceConnector, *, trigger: str = "manual") -> RunReport:
        descriptor = connector.descriptor
        refused: SourceNotRunnable | SourceTooSoon | SourceAnswerUnknown | None = None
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
            except (SourceNotRunnable, SourceTooSoon, SourceAnswerUnknown) as error:
                refused = error
        if refused is not None:
            raise refused

        report = RunReport(descriptor.source_key, run_id, "running", recovered_stale_runs=recovered)
        context = SourceContext(
            source_id=source_id,
            urls_identify_jobs=descriptor.urls_identify_jobs,
            store_raw_payload=descriptor.policy.store_raw_payload,
            is_synthetic=descriptor.kind is SourceKind.FIXTURE,
            oldest=(
                started - timedelta(days=self.settings.job_retention_days)
                if self.settings.job_retention_enabled
                else None
            ),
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
        keeper: AnswerKeeper | None = None
        if descriptor.unspecified_wait_seconds:
            keeper = AnswerKeeper(
                self.session_factory,
                self.clock,
                descriptor,
                source_id,
                run_id,
                self.retry_policy.max_delay_seconds,
            )
        cursor: str | None = None
        seen_cursors: set[str] = set()
        status = "succeeded"
        error_code: str | None = None
        error_summary: str | None = None

        deadline = self.clock.monotonic() + self.settings.ingestion_max_seconds_per_run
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
                    if keeper is None:
                        return connector.fetch_page(page_cursor, fetch_context)
                    try:
                        page = connector.fetch_page(page_cursor, fetch_context)
                    except ConnectorError as error:
                        raise keeper.failed(error, self.now()) from None
                    except Exception as error:  # noqa: BLE001 - an answer nobody could read
                        unreadable = ConnectorError(
                            "connector_bug",
                            f"unexpected {type(error).__name__} in connector",
                            retryable=False,
                        )
                        raise keeper.failed(unreadable, self.now()) from error
                    keeper.open = False
                    return page

                def before_attempt() -> None:
                    if self.clock.monotonic() >= deadline:
                        raise ConnectorError(
                            "time_limit_reached",
                            f"stopped after {self.settings.ingestion_max_seconds_per_run} s and "
                            f"{report.pages} pages; more pages may remain at the source",
                            retryable=False,
                        )
                    if report.requests >= request_budget:
                        raise ConnectorError(
                            "request_budget_exhausted",
                            f"stopped after {report.requests} fetch attempts "
                            f"(budget {request_budget}); more pages may remain at the source",
                            retryable=False,
                        )
                    report.requests += 1
                    limiter.acquire()
                    if keeper is not None:
                        keeper.before_request()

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
                    if keeper is not None:
                        keeper.settle(session)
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
                report.past_retention += batch.past_retention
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
                self._finish(
                    report, source_id, status, error_code, error_summary, None, limiter, keeper
                )
            except Exception:  # noqa: BLE001 - already logged; keep the original error
                pass
            raise

        if (
            status == "succeeded"
            and descriptor.full_snapshot
            and report.accepted == 0
            and report.past_retention == 0
        ):
            with self.session_factory() as session:
                listed = active_listings(session, source_id)
            if listed >= EMPTY_SNAPSHOT_FLOOR:
                # Believing it would take every job of the source out of the lists.
                status, error_code = "partial", "empty_snapshot"
                error_summary = f"no usable listing, although {listed} were listed before"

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
            keeper,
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
        keeper: AnswerKeeper | None = None,
        *,
        mark_missing: bool = False,
    ) -> None:
        report.status = status
        report.error_code = error_code
        report.error_summary = error_summary
        report.rate_limit_wait_seconds = round(limiter.total_wait_seconds, 3)

        def finish() -> None:
            with self.session_factory() as session, session.begin():
                if keeper is not None:
                    keeper.settle(session)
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

        try:
            if keeper is None:
                finish()
            else:
                keeper.through_outage(finish)
                if keeper.unsaved is not None:
                    logger.warning(
                        "%s: the wait until %s is saved after all",
                        report.source_key,
                        keeper.unsaved.isoformat(),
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

"""Deterministic fixture connector backed by synthetic JSON datasets.

Fixture sources exist to exercise the pipeline end to end. Their data is
synthetic, uses reserved ``.example`` domains and is labelled "(synthetic)".
They are registered with ``source_kind='fixture'`` and refused in production
unless ``INGESTION_ALLOW_FIXTURE_SOURCES`` is set explicitly.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from importlib import resources
from typing import Any

from screed_api.ingestion.contracts import (
    AuthorizationStatus,
    CandidateRejected,
    ConnectorDescriptor,
    ConnectorError,
    FetchContext,
    JobCandidate,
    RawListing,
    RejectionReason,
    SourceConnector,
    SourceKind,
    SourcePage,
    SourcePolicy,
    WorkMode,
)

FIXTURE_POLICY = SourcePolicy(
    provider="SCREED synthetic fixtures",
    access_method="Bundled JSON file (no network access)",
    retention_policy="Synthetic data; no retention restrictions",
    commercial_use="Not applicable: not real job data and never shown as real listings",
    geographic_coverage="Synthetic",
    rate_limit_notes="Not applicable",
    store_raw_payload=True,
    review_reference="docs/SOURCES.md#fixture-sources",
)

_CURSOR_PREFIX = "offset:"


@lru_cache(maxsize=8)
def load_dataset(name: str) -> tuple[dict[str, Any], ...]:
    path = resources.files("screed_api.ingestion.fixtures").joinpath(f"{name}.json")
    document = json.loads(path.read_text(encoding="utf-8"))
    return tuple(document["records"])


def recent_dataset(name: str, now: datetime) -> list[dict[str, Any]]:
    """The dataset as if its newest record was published in the last two days: jobs older than 30 days
    are not offered, and the bundled dates never change. Dates that are wrong on purpose stay."""
    records = load_dataset(name)
    dates = [date for r in records if (date := _published(r)) is not None]
    # Whole days only, so that a second import finds the same dates.
    moved = timedelta(days=(now - max(dates)).days - 1)
    return [
        {**r, "published_at": (date + moved).isoformat()}
        if (date := _published(r)) is not None
        else r
        for r in records
    ]


def _published(record: dict[str, Any]) -> datetime | None:
    try:
        date = datetime.fromisoformat(record["published_at"])
    except (KeyError, TypeError, ValueError):
        return None
    return date if date.tzinfo is not None and date.year < 2090 else None


def fixture_descriptor(source_key: str, display_name: str) -> ConnectorDescriptor:
    return ConnectorDescriptor(
        provider_family="fixture",
        source_key=source_key,
        display_name=display_name,
        kind=SourceKind.FIXTURE,
        authorization_status=AuthorizationStatus.FIXTURE,
        policy=FIXTURE_POLICY,
        base_url=None,
        rate_limit_per_minute=600,
        urls_identify_jobs=True,
        full_snapshot=True,
    )


class FixtureConnector(SourceConnector):
    def __init__(
        self,
        descriptor: ConnectorDescriptor,
        records: Sequence[dict[str, Any]],
        *,
        page_size: int = 5,
        failures: dict[int, list[ConnectorError]] | None = None,
        on_fetch: Callable[[str | None], None] | None = None,
    ) -> None:
        if page_size <= 0:
            raise ValueError("page_size must be positive")
        self.descriptor = descriptor
        self.records = [dict(record) for record in records]
        self.page_size = page_size
        # page index -> errors raised on successive attempts for that page
        self.failures = {page: list(errors) for page, errors in (failures or {}).items()}
        self.on_fetch = on_fetch
        self.fetch_calls: list[str | None] = []

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        self.fetch_calls.append(cursor)
        if self.on_fetch is not None:
            self.on_fetch(cursor)
        offset = self._decode_cursor(cursor)
        page_index = offset // self.page_size
        pending = self.failures.get(page_index)
        if pending:
            raise pending.pop(0)
        size = min(self.page_size, context.max_items_per_page)
        chunk = self.records[offset : offset + size]
        next_offset = offset + len(chunk)
        next_cursor = f"{_CURSOR_PREFIX}{next_offset}" if next_offset < len(self.records) else None
        return SourcePage(
            listings=[RawListing(payload=record, external_id=record.get("id")) for record in chunk],
            next_cursor=next_cursor,
        )

    @staticmethod
    def _decode_cursor(cursor: str | None) -> int:
        if cursor is None:
            return 0
        if not cursor.startswith(_CURSOR_PREFIX) or not cursor[len(_CURSOR_PREFIX) :].isdigit():
            raise ConnectorError("invalid_cursor", "unrecognised fixture cursor", retryable=False)
        return int(cursor[len(_CURSOR_PREFIX) :])

    def normalize(self, listing: RawListing) -> JobCandidate:
        record = listing.payload
        if not isinstance(record.get("url"), str):
            raise CandidateRejected(RejectionReason.INVALID_URL, "url is missing")
        company = record.get("company") or {}
        location = record.get("location") or {}
        salary = record.get("salary") or {}
        published = record.get("published_at")
        work_mode = record.get("work_mode")
        try:
            published_at = datetime.fromisoformat(published) if published else None
        except ValueError:
            raise CandidateRejected(
                RejectionReason.INVALID_DATE, "unparseable published_at"
            ) from None
        try:
            salary_min = _decimal(salary.get("min"))
            salary_max = _decimal(salary.get("max"))
        except InvalidOperation:
            raise CandidateRejected(RejectionReason.INVALID_SALARY, "non-numeric salary") from None
        return JobCandidate(
            external_id=record.get("id"),
            title=record.get("title") or "",
            company_name=company.get("name"),
            company_website_url=company.get("website"),
            description=record.get("description"),
            location_text=location.get("text"),
            country_code=location.get("country"),
            city=location.get("city"),
            work_mode=WorkMode(work_mode) if work_mode else None,
            employment_type=record.get("employment_type"),
            seniority=record.get("seniority"),
            salary_min=salary_min,
            salary_max=salary_max,
            salary_currency=salary.get("currency"),
            salary_period=salary.get("period"),
            published_at=published_at,
            closes_at=_datetime(record.get("closes_at")),
            skills=record.get("skills") or (),
            original_url=record["url"],
            source_metadata={"department": record.get("department"), "synthetic": True},
        )


def _datetime(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise CandidateRejected(RejectionReason.INVALID_DATE, "unparseable date") from None


def _decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    return Decimal(str(value))


def default_fixture_connectors() -> list[tuple[ConnectorDescriptor, Callable[[], SourceConnector]]]:
    """Connectors registered by default (synthetic, for development and CI)."""
    board_a = fixture_descriptor("fixture_board_a", "Fixture Board A (synthetic)")
    board_b = fixture_descriptor("fixture_board_b", "Fixture Board B (synthetic)")
    return [
        (
            board_a,
            lambda: FixtureConnector(board_a, recent_dataset("fixture_board_a", datetime.now(UTC))),
        ),
        (
            board_b,
            lambda: FixtureConnector(board_b, recent_dataset("fixture_board_b", datetime.now(UTC))),
        ),
    ]

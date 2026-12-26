"""Typed, source-agnostic connector contract.

A connector owns retrieval from exactly one source and mapping of that source's
records into :class:`JobCandidate`. Everything else — rate limiting, retries,
run lifecycle, company resolution, deduplication and persistence — is shared
pipeline code, so connectors stay small and cannot bypass the safety rules.

Connectors never receive a database session: network I/O can therefore never
happen inside a database transaction.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from screed_api.ingestion.normalization import canonicalize_url, clean_text


class SourceKind(StrEnum):
    FIXTURE = "fixture"
    LIVE = "live"


class AuthorizationStatus(StrEnum):
    """Review state of a source's access rights. Only ``approved`` live sources run."""

    FIXTURE = "fixture"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUSPENDED = "suspended"


class WorkMode(StrEnum):
    REMOTE = "remote"
    HYBRID = "hybrid"
    ON_SITE = "on_site"
    UNKNOWN = "unknown"


class RejectionReason(StrEnum):
    """Stable reason codes recorded for refused candidates."""

    INVALID_RECORD = "invalid_record"
    MISSING_TITLE = "missing_title"
    INVALID_URL = "invalid_url"
    INVALID_EXTERNAL_ID = "invalid_external_id"
    INVALID_LOCATION = "invalid_location"
    INVALID_SALARY = "invalid_salary"
    INVALID_DATE = "invalid_date"
    PUBLISHED_IN_FUTURE = "published_in_future"
    DUPLICATE_IN_PAGE = "duplicate_in_page"
    CANONICAL_URL_CONFLICT = "canonical_url_conflict"


@dataclass(frozen=True)
class SourcePolicy:
    """Access-rights and data-handling metadata recorded for every source.

    The values are documentation evidence for the source review in
    ``docs/SOURCES.md``. ``store_raw_payload`` must be ``False`` unless the
    source's terms permit retaining raw records.
    """

    provider: str
    access_method: str
    terms_url: str | None = None
    attribution_required: bool = False
    attribution_text: str | None = None
    retention_policy: str = "not reviewed"
    commercial_use: str = "not reviewed"
    geographic_coverage: str = "not reviewed"
    rate_limit_notes: str = "not reviewed"
    store_raw_payload: bool = False
    review_reference: str | None = None
    #: Link the attribution text must point to, when the provider requires one.
    attribution_url: str | None = None
    #: The provider requires a followed credit link (no ``rel="nofollow"``).
    attribution_follow: bool = False
    #: Whether the provider's terms allow republishing listings as schema.org
    #: structured data for search engines (JobPosting JSON-LD). Default: no.
    structured_data_allowed: bool = False
    #: Set when the feed only covers listings published in the last N days, so a
    #: listing leaving it says nothing about the job. While the source's own
    #: closing date is ahead, such a job stays open (``catalogue.lifecycle``).
    feed_window_days: int | None = None
    #: ``False`` for a feed that returns only part of the source's jobs: a job it
    #: stops returning leaves the search as ``possibly_stale`` but is closed only
    #: at its own closing date, never for its absence.
    close_when_unseen: bool = True
    #: Date the provider's terms were last reviewed (YYYY-MM-DD).
    terms_reviewed_on: str | None = None

    def as_json(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "access_method": self.access_method,
            "terms_url": self.terms_url,
            "attribution_required": self.attribution_required,
            "attribution_text": self.attribution_text,
            "retention_policy": self.retention_policy,
            "commercial_use": self.commercial_use,
            "geographic_coverage": self.geographic_coverage,
            "rate_limit_notes": self.rate_limit_notes,
            "store_raw_payload": self.store_raw_payload,
            "review_reference": self.review_reference,
            "attribution_url": self.attribution_url,
            "attribution_follow": self.attribution_follow,
            "structured_data_allowed": self.structured_data_allowed,
            "terms_reviewed_on": self.terms_reviewed_on,
            "feed_window_days": self.feed_window_days,
            "close_when_unseen": self.close_when_unseen,
        }


@dataclass(frozen=True)
class ConnectorDescriptor:
    """Static identity and behaviour of a connector."""

    source_key: str
    display_name: str
    kind: SourceKind
    authorization_status: AuthorizationStatus
    policy: SourcePolicy
    base_url: str | None = None
    rate_limit_per_minute: int = 30
    #: True when every listing URL from this source identifies exactly one job
    #: (not a generic careers page). Only such URLs are used for cross-source
    #: deduplication.
    urls_identify_jobs: bool = False
    #: True when each successful run returns the source's complete current set
    #: of listings. Only then may listings absent from a successful run be marked
    #: missing (the first step of the stale/closed lifecycle).
    full_snapshot: bool = False
    #: Shortest interval between scheduled runs the provider's guidance allows.
    min_run_interval_seconds: int = 0
    #: Shortest time between two import starts, whatever starts them (schedule,
    #: retry, CLI, operator). ``runs.start_run`` refuses an earlier one. 0: no limit.
    min_start_interval_seconds: int = 0
    #: When set, every wait the provider asks for (``Retry-After``) is kept in full and
    #: saved, so no retry, restart or other trigger sends a request before it ends. An
    #: import that could not record the provider's answer blocks every later one.
    #: The value is the wait assumed after a 429 that names none, or a ``Retry-After``
    #: that cannot be read. 0: the shared retry policy, which caps ``Retry-After``.
    unspecified_wait_seconds: int = 0
    #: Fetch attempts (retries included) one run may make; ``None`` uses
    #: ``INGESTION_MAX_REQUESTS_PER_RUN``. The lower of the two applies.
    max_requests_per_run: int | None = None
    #: Whether the connector has the credentials it needs (never the values).
    credentials_configured: bool = True
    #: Provider family ("fixture", "greenhouse", "lever", "adzuna", "jobicy"): selects
    #: the documented readiness requirements in ``ingestion/readiness.py``.
    provider_family: str = "unknown"

    def __post_init__(self) -> None:
        if not self.source_key or len(self.source_key) > 80:
            raise ValueError("source_key must be 1-80 characters")
        if self.rate_limit_per_minute <= 0:
            raise ValueError("rate_limit_per_minute must be positive")
        is_fixture = self.kind is SourceKind.FIXTURE
        if is_fixture != (self.authorization_status is AuthorizationStatus.FIXTURE):
            raise ValueError("fixture connectors (and only they) use the 'fixture' status")


@dataclass(frozen=True)
class RawListing:
    """One untrusted record exactly as the source returned it."""

    payload: dict[str, Any]
    external_id: str | None = None


@dataclass(frozen=True)
class SourcePage:
    """One bounded page of raw listings plus the cursor for the next page."""

    listings: list[RawListing]
    next_cursor: str | None = None


@dataclass(frozen=True)
class FetchContext:
    """Information a connector may use when fetching; never a DB handle."""

    source_key: str
    sync_state: dict[str, Any] = field(default_factory=dict)
    max_items_per_page: int = 500


class ConnectorError(Exception):
    """Structured connector failure.

    ``retryable`` failures (timeouts, 429, 5xx, transient network faults) are
    retried with backoff; anything else fails the page immediately.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool,
        retry_after_seconds: float | None = None,
        retry_after: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.retry_after_seconds = retry_after_seconds
        #: The ``Retry-After`` header as sent, whatever the HTTP status.
        self.retry_after = retry_after


class CandidateRejected(Exception):
    """Raised by ``normalize`` when a raw listing cannot become a candidate."""

    def __init__(self, reason: RejectionReason, detail: str | None = None) -> None:
        super().__init__(detail or reason.value)
        self.reason = reason
        self.detail = detail


class JobCandidate(BaseModel):
    """A validated, normalized job listing ready for deduplication and storage.

    Only information explicitly supplied by the source belongs here. Missing
    values stay ``None``; connectors must not guess salary, location,
    seniority or dates.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    external_id: str | None = Field(default=None, max_length=300)
    title: str = Field(min_length=1, max_length=300)
    company_name: str | None = Field(default=None, max_length=240)
    company_website_url: str | None = Field(default=None, max_length=2048)
    description: str | None = Field(default=None, max_length=100_000)
    location_text: str | None = Field(default=None, max_length=500)
    country_code: str | None = None
    city: str | None = Field(default=None, max_length=160)
    work_mode: WorkMode | None = None
    #: Who may apply to a remote job, only when the source states it.
    remote_scope: Literal["worldwide", "countries", "regions", "unspecified"] | None = None
    eligible_countries: tuple[str, ...] = ()
    eligible_regions: tuple[str, ...] = ()
    employment_type: str | None = Field(default=None, max_length=40)
    seniority: str | None = Field(default=None, max_length=40)
    salary_min: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    salary_max: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    salary_currency: str | None = None
    salary_period: str | None = Field(default=None, max_length=20)
    published_at: datetime | None = None
    #: The source's date is not one of publication (it moves when the advert is edited). It
    #: is kept on the listing and never counts as the job's publication date (D-165).
    published_at_unverified: bool = False
    #: Application closing date, only when the source states one.
    closes_at: datetime | None = None
    #: Skills explicitly listed by the source (not extracted from text).
    skills: tuple[str, ...] = ()
    original_url: str = Field(max_length=2048)
    canonical_url: str = Field(default="", max_length=2048)
    source_metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator(
        "title",
        "company_name",
        "location_text",
        "city",
        "employment_type",
        "seniority",
        "salary_period",
        mode="before",
    )
    @classmethod
    def _clean_single_line(cls, value: Any) -> Any:
        return clean_text(value) if isinstance(value, str) else value

    @field_validator("external_id", mode="before")
    @classmethod
    def _clean_external_id(cls, value: Any) -> Any:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @field_validator("description", mode="before")
    @classmethod
    def _clean_description(cls, value: Any) -> Any:
        if isinstance(value, str):
            text = value.strip()
            return text or None
        return value

    @field_validator("country_code", mode="before")
    @classmethod
    def _country_code(cls, value: Any) -> Any:
        if value is None:
            return None
        code = str(value).strip().upper()
        if not code:
            return None
        if len(code) != 2 or not code.isascii() or not code.isalpha():
            raise ValueError("country_code must be an ISO 3166-1 alpha-2 code")
        return code

    @field_validator("salary_currency", mode="before")
    @classmethod
    def _currency(cls, value: Any) -> Any:
        if value is None:
            return None
        code = str(value).strip().upper()
        if not code:
            return None
        if len(code) != 3 or not code.isascii() or not code.isalpha():
            raise ValueError("salary_currency must be an ISO 4217 code")
        return code

    @field_validator("skills", mode="before")
    @classmethod
    def _skills(cls, value: Any) -> Any:
        if value is None:
            return ()
        if isinstance(value, str) or not isinstance(value, list | tuple):
            raise ValueError("skills must be a list of strings")
        cleaned = []
        for item in value:
            text = clean_text(str(item)) if item is not None else None
            if text and len(text) <= 80 and text.casefold() not in {c.casefold() for c in cleaned}:
                cleaned.append(text)
        return tuple(cleaned[:50])

    @field_validator("published_at", "closes_at")
    @classmethod
    def _utc(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("dates must be timezone-aware")
        return value.astimezone(UTC)

    @field_validator("company_website_url")
    @classmethod
    def _website(cls, value: str | None) -> str | None:
        return canonicalize_url(value) if value else None

    @model_validator(mode="after")
    def _derived_and_cross_field(self) -> JobCandidate:
        canonical = canonicalize_url(self.original_url)
        object.__setattr__(self, "canonical_url", canonical)
        has_amount = self.salary_min is not None or self.salary_max is not None
        if has_amount and self.salary_currency is None:
            raise ValueError("salary amounts require salary_currency")
        if (
            self.salary_min is not None
            and self.salary_max is not None
            and self.salary_max < self.salary_min
        ):
            raise ValueError("salary_max must be greater than or equal to salary_min")
        if (self.eligible_countries and self.remote_scope not in ("countries", "regions")) or (
            bool(self.eligible_regions) != (self.remote_scope == "regions")
        ):
            raise ValueError("eligible places must agree with remote_scope")
        if self.remote_scope == "countries" and not self.eligible_countries:
            raise ValueError("remote_scope 'countries' needs eligible_countries")
        return self


_FIELD_REASONS: dict[str, RejectionReason] = {
    "title": RejectionReason.MISSING_TITLE,
    "original_url": RejectionReason.INVALID_URL,
    "canonical_url": RejectionReason.INVALID_URL,
    "company_website_url": RejectionReason.INVALID_URL,
    "external_id": RejectionReason.INVALID_EXTERNAL_ID,
    "country_code": RejectionReason.INVALID_LOCATION,
    "city": RejectionReason.INVALID_LOCATION,
    "location_text": RejectionReason.INVALID_LOCATION,
    "salary_min": RejectionReason.INVALID_SALARY,
    "salary_max": RejectionReason.INVALID_SALARY,
    "salary_currency": RejectionReason.INVALID_SALARY,
    "published_at": RejectionReason.INVALID_DATE,
    "closes_at": RejectionReason.INVALID_DATE,
}


def rejection_from_validation_error(error: ValidationError) -> CandidateRejected:
    """Map the first pydantic error to a stable reason code and a safe detail."""
    first = error.errors()[0]
    location = first.get("loc") or ()
    field_name = str(location[0]) if location else ""
    reason = _FIELD_REASONS.get(field_name)
    message = str(first.get("msg", "invalid"))
    if reason is None:
        lowered = message.lower()
        if "salary" in lowered:
            reason = RejectionReason.INVALID_SALARY
        elif "url" in lowered:
            reason = RejectionReason.INVALID_URL
        else:
            reason = RejectionReason.INVALID_RECORD
    detail = f"{field_name}: {message}" if field_name else message
    return CandidateRejected(reason, detail[:500])


class SourceConnector(abc.ABC):
    """Base class every connector implements."""

    descriptor: ConnectorDescriptor

    @abc.abstractmethod
    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        """Fetch one bounded page. Raise :class:`ConnectorError` on failure."""

    @abc.abstractmethod
    def normalize(self, listing: RawListing) -> JobCandidate:
        """Map one raw listing to a candidate or raise :class:`CandidateRejected`.

        Implementations normally build a :class:`JobCandidate`; pydantic
        validation errors are converted to rejection reasons by the pipeline.
        """

    def next_sync_state(self, previous: dict[str, Any], completed_at: datetime) -> dict[str, Any]:
        """Sync state persisted after a fully successful run (e.g. a watermark)."""
        return dict(previous)

"""Jobicy remote-jobs API connector.

Official reference: https://jobicy.com/jobs-rss-feed (reviewed 2026-12-19).
``GET https://jobicy.com/api/jobs?count=100[&geo=...][&cursor=...]`` needs no
key. Terms on that page: commercial use, storage, caching and redistribution
are allowed "keeping Jobicy credited as the source"; apply links from the free
API must point "to the original job pages on Jobicy"; "Start a new automated
pass no more than once per hour"; 30 requests/second per IP.

The feed covers only listings published in the last seven days (after a
three-hour delay) and Jobicy states that "its absence from the feed does not
mean it has closed", so this is not a full snapshot: absence never closes a
listing. ``expiryDate`` (the end of the Jobicy listing that SCREED links to)
becomes the closing date, and the job stays open until then even after it has
left the seven-day feed.

Every listing in the feed is a remote job: Jobicy is a remote-jobs board and
``jobGeo`` names where remote candidates may be based: kept as location text and
read into a structured eligibility scope (``screed_api.geo``).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx

from screed_api import geo
from screed_api.config import Settings
from screed_api.ingestion.approvals import authorization_for
from screed_api.ingestion.connectors.common import (
    ClientFactory,
    amount,
    default_client_factory,
    employment_type,
    html_to_text,
    parse_timestamp,
    provenance,
    require_dict,
    require_list,
    single_line,
)
from screed_api.ingestion.contracts import (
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

API_HOST = "jobicy.com"
API_URL = f"https://{API_HOST}/api/jobs"
PAGE_SIZE = 100
#: Jobicy: "Start a new automated pass no more than once per hour". The extra
#: minute covers the time between recording a start and sending its first request.
MIN_START_INTERVAL_SECONDS = 61 * 60
#: Jobicy: "On HTTP 429, follow Retry-After when provided and wait before retrying".
#: It names no wait for a 429 without one, so SCREED leaves it a full interval.
UNSPECIFIED_WAIT_SECONDS = MIN_START_INTERVAL_SECONDS
_PERIODS = {"year": "year", "yearly": "year", "annual": "year", "month": "month",
            "monthly": "month", "week": "week", "weekly": "week", "day": "day",
            "daily": "day", "hour": "hour", "hourly": "hour"}  # fmt: skip

JOBICY_POLICY = SourcePolicy(
    provider="Jobicy Jobs API (free public tier)",
    access_method="Public JSON API, GET /api/jobs?count=100&cursor=..., no key",
    terms_url="https://jobicy.com/jobs-rss-feed",
    attribution_required=True,
    attribution_text="Jobicy",
    attribution_url="https://jobicy.com",
    retention_policy="'We don't impose specific data retention limits'; closed jobs must be marked.",
    commercial_use="Permitted by the published terms, with credit to Jobicy",
    geographic_coverage="Remote jobs worldwide; jobGeo gives the eligible region",
    rate_limit_notes="30 req/s per IP; at most one automated pass per hour (SCREED: every 2 h)",
    store_raw_payload=False,
    review_reference="docs/SOURCES.md#jobicy-jobs-api",
    structured_data_allowed=False,
    terms_reviewed_on="2026-12-19",
    feed_window_days=7,
)


def source_key(region: str | None) -> str:
    return f"jobicy-{region}" if region else "jobicy"


def descriptor_for(geo: str | None) -> ConnectorDescriptor:
    key = source_key(geo)
    return ConnectorDescriptor(
        provider_family="jobicy",
        source_key=key,
        display_name=f"Jobicy remote jobs ({geo})" if geo else "Jobicy remote jobs",
        kind=SourceKind.LIVE,
        authorization_status=authorization_for(key),
        policy=JOBICY_POLICY,
        base_url=API_URL,
        rate_limit_per_minute=30,
        urls_identify_jobs=True,
        full_snapshot=False,
        min_run_interval_seconds=2 * 3600,
        min_start_interval_seconds=MIN_START_INTERVAL_SECONDS,
        unspecified_wait_seconds=UNSPECIFIED_WAIT_SECONDS,
    )


class JobicyConnector(SourceConnector):
    def __init__(
        self, descriptor: ConnectorDescriptor, geo: str | None, client: ClientFactory
    ) -> None:
        self.descriptor = descriptor
        self.geo = geo
        self._client = client

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        params: dict[str, Any] = {"count": min(PAGE_SIZE, context.max_items_per_page)}
        if self.geo:
            params["geo"] = self.geo
        if cursor:
            if len(cursor) > 2000:
                raise ConnectorError("invalid_cursor", "Jobicy cursor too long", retryable=False)
            params["cursor"] = cursor
        with self._client() as client:
            body = require_dict(client.get_json(API_URL, params), "jobs response")
        if body.get("success") is False:
            raise ConnectorError("upstream_error", "Jobicy reported success=false", retryable=True)
        jobs = require_list(body.get("jobs"), "jobs")
        listings = [
            RawListing(payload=j, external_id=_id(j.get("id")))
            if isinstance(j, dict)
            else RawListing(payload={"_invalid": repr(j)[:200]})
            for j in jobs
        ]
        next_cursor = body.get("nextCursor")
        more = body.get("hasMore") is True and isinstance(next_cursor, str) and next_cursor
        return SourcePage(listings=listings, next_cursor=next_cursor if more else None)

    def normalize(self, listing: RawListing) -> JobCandidate:
        job = listing.payload
        url = job.get("url")
        if not isinstance(url, str):
            raise CandidateRejected(RejectionReason.INVALID_URL, "url is missing")
        if listing.external_id is None:
            raise CandidateRejected(RejectionReason.INVALID_EXTERNAL_ID, "id is missing")
        types = [t for t in job.get("jobType") or [] if isinstance(t, str)]
        mapped = {employment_type(t) for t in types} - {None}
        etype = mapped.pop() if len(mapped) == 1 else None  # ambiguous lists stay unknown
        salary_min = amount(job.get("salaryMin"), field_name="salaryMin")
        salary_max = amount(job.get("salaryMax"), field_name="salaryMax")
        currency = job.get("salaryCurrency") if (salary_min or salary_max) else None
        period = job.get("salaryPeriod")
        period = _PERIODS.get(period.casefold()) if isinstance(period, str) and currency else None
        place = single_line(job.get("jobGeo"), 500)
        eligibility = geo.parse_label(place)
        # A single country is also the job's country; regions and lists are not.
        country = (
            eligibility.countries[0]
            if eligibility.scope == geo.COUNTRIES and len(eligibility.countries) == 1
            else None
        )
        fields = {
            "external_id": "id",
            "title": "jobTitle",
            "original_url": "url (Jobicy listing page, required by Jobicy's terms)",
            "work_mode": "Jobicy is a remote-jobs board",
            "published_at": "pubDate",
            "closes_at": "expiryDate (end of the Jobicy listing)",
        }
        if job.get("companyName"):
            fields["company_name"] = "companyName"
        if job.get("jobDescription"):
            fields["description"] = "jobDescription (HTML converted to text)"
        if place:
            fields["location_text"] = "jobGeo (eligible region for remote candidates)"
        if eligibility.scope != geo.UNSPECIFIED:
            fields["remote_eligibility"] = "jobGeo (countries and regions it names)"
        if country:
            fields["country_code"] = "jobGeo (only when it names exactly one country)"
        if etype:
            fields["employment_type"] = "jobType"
        if currency:
            fields["salary"] = "salaryMin/salaryMax/salaryCurrency/salaryPeriod"
        return JobCandidate(
            external_id=listing.external_id,
            title=single_line(job.get("jobTitle")) or "",
            company_name=single_line(job.get("companyName"), 240),
            description=html_to_text(job.get("jobDescription")),
            location_text=place,
            country_code=country,
            work_mode=WorkMode.REMOTE,
            remote_scope=eligibility.scope,
            eligible_countries=eligibility.countries,
            eligible_regions=eligibility.regions,
            employment_type=etype,
            salary_min=salary_min if currency else None,
            salary_max=salary_max if currency else None,
            salary_currency=currency,
            salary_period=period,
            published_at=parse_timestamp(job.get("pubDate"), field_name="pubDate"),
            closes_at=parse_timestamp(job.get("expiryDate"), field_name="expiryDate"),
            original_url=url,
            source_metadata={
                "provider": "jobicy",
                "industry": [i for i in job.get("jobIndustry") or [] if isinstance(i, str)][:10],
                "level": job.get("jobLevel") if isinstance(job.get("jobLevel"), str) else None,
                "job_types": types[:10],
                "company_slug": job.get("companySlug")
                if isinstance(job.get("companySlug"), str)
                else None,
                "provenance": provenance(**fields),
            },
        )


def _id(value: Any) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip()
    return text[:300] or None


def jobicy_connectors(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> list[tuple[ConnectorDescriptor, Callable[[], SourceConnector]]]:
    client = default_client_factory(settings, frozenset({API_HOST}), transport=transport)
    geos: list[str | None] = list(settings.jobicy_geo) or [None]
    result: list[tuple[ConnectorDescriptor, Callable[[], SourceConnector]]] = []
    for region in geos:
        descriptor = descriptor_for(region)
        result.append((descriptor, lambda d=descriptor, g=region: JobicyConnector(d, g, client)))
    return result

"""National job boards with open data: jobs.ly (Libya) and Platsbanken (Sweden).

* **jobs.ly** — ``GET https://jobs.ly/feeds/aggregators.xml?lang=en``: the feed
  the board publishes for job aggregators, up to 5,000 open jobs in one
  document. Below that limit it is the complete list (checked against the total of
  the board's own API on 2026-12-24: 53 and 53), except for employers who opted out.
* **Platsbanken** — the Swedish public employment service's JobSearch API,
  ``GET https://jobsearch.api.jobtechdev.se/search``. Adverts are CC0. SCREED
  reads the adverts the service marks as possibly remote. The contact fields are
  never read, and e-mail addresses and phone numbers inside the text are removed.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from screed_api import geo
from screed_api.config import Settings
from screed_api.ingestion.connectors.common import (
    CONTACT_REMOVED,
    ClientFactory,
    amount,
    default_client_factory,
    employment_type,
    html_to_text,
    parse_http_date,
    provenance,
    register,
    require_dict,
    require_list,
    single_line,
    text_id,
    without_contacts,
    xml_items,
)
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

# -- jobs.ly -----------------------------------------------------------------

JOBSLY_HOST = "jobs.ly"
JOBSLY_URL = f"https://{JOBSLY_HOST}/feeds/aggregators.xml"
JOBSLY_FEED_LIMIT = 5000
_SALARY = re.compile(r"^([\d,]+)(?:\s*[–-]\s*([\d,]+))?\s+([A-Z]{3})$")

JOBSLY_POLICY = SourcePolicy(
    provider="jobs.ly job-board XML feed",
    access_method="Public XML feed for aggregators, GET /feeds/aggregators.xml, no key",
    terms_url="https://jobs.ly/en/developers/terms",
    attribution_required=True,
    attribution_text="jobs.ly",
    attribution_url="https://jobs.ly",
    retention_policy="Not stated; each job states its expiry and the feed lists open jobs only",
    commercial_use="Published for job aggregators; link every job to its jobs.ly page",
    geographic_coverage="Libya",
    rate_limit_notes="120 requests/minute; feed cached 15 minutes; SCREED: one request per run",
    store_raw_payload=False,
    review_reference="docs/SOURCES.md#jobsly-feeds",
    structured_data_allowed=False,
    terms_reviewed_on="2026-12-24",
)

JOBSLY = ConnectorDescriptor(
    provider_family="jobsly",
    source_key="jobsly",
    display_name="jobs.ly (Libya)",
    kind=SourceKind.LIVE,
    authorization_status=AuthorizationStatus.PENDING_REVIEW,
    policy=JOBSLY_POLICY,
    base_url=JOBSLY_URL,
    rate_limit_per_minute=10,
    urls_identify_jobs=True,
    full_snapshot=True,
    min_run_interval_seconds=2 * 3600,
    max_requests_per_run=5,
)


class JobsLyConnector(SourceConnector):
    def __init__(self, descriptor: ConnectorDescriptor, client: ClientFactory) -> None:
        self.descriptor = descriptor
        self._client = client
        self._items: list[dict[str, str]] | None = None

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        # The feed is one document, read once per run and cut into pages of the
        # size the pipeline accepts, so that all pages come from the same moment.
        start = int(cursor) if cursor and cursor.isdecimal() else 0
        if start == 0 or self._items is None:
            with self._client() as client:
                self._items = xml_items(client.get_xml(JOBSLY_URL, {"lang": "en"}), "job")
        items = self._items
        if not items:
            # A whole country without one open job is a fault, not news: believing
            # it would mark every job as gone.
            raise ConnectorError("empty_snapshot", "jobs.ly feed holds no jobs", retryable=False)
        if len(items) >= JOBSLY_FEED_LIMIT:
            # Capped at the provider's limit: treating it as complete would close jobs.
            raise ConnectorError(
                "snapshot_truncated", "jobs.ly feed reached its size limit", retryable=False
            )
        size = context.max_items_per_page
        page = items[start : start + size]
        return SourcePage(
            listings=[
                RawListing(payload=i, external_id=text_id(i.get("referencenumber"))) for i in page
            ],
            next_cursor=str(start + size) if start + size < len(items) else None,
        )

    def normalize(self, listing: RawListing) -> JobCandidate:
        item = listing.payload
        if listing.external_id is None:
            raise CandidateRejected(RejectionReason.INVALID_EXTERNAL_ID, "no reference number")
        url = item.get("url") or ""
        if not url.startswith(f"https://{JOBSLY_HOST}/"):
            raise CandidateRejected(RejectionReason.INVALID_URL, "not a page on jobs.ly")
        company = single_line(item.get("company"), 240)
        if company and company.casefold() == "undisclosed employer":
            company = None
        remote = (item.get("remote") or "").strip().casefold()
        city = single_line(item.get("city"), 160)
        if city and city.casefold() == "remote":
            city = None
        country = geo_code(item.get("country"))
        salary = _SALARY.match((item.get("salary") or "").strip())
        low = amount(salary[1], field_name="salary") if salary else None
        high = amount(salary[2], field_name="salary") if salary else None
        # "no" also covers hybrid and unstated jobs, so it is not read as on-site.
        is_remote = remote == "yes"
        return JobCandidate(
            external_id=listing.external_id,
            title=single_line(item.get("title")) or "",
            company_name=company,
            description=without_contacts(
                html_to_text(item.get("description")), note=CONTACT_REMOVED
            ),
            location_text=", ".join(
                filter(None, [city, geo.country_name(country) if country else None])
            )
            or None,
            country_code=country,
            city=city,
            work_mode=WorkMode.REMOTE if is_remote else None,
            remote_scope=geo.UNSPECIFIED if is_remote else None,
            employment_type=employment_type(item.get("jobtype")),
            salary_min=low,
            salary_max=high if high else (low if salary else None),
            salary_currency=salary[3] if salary and low else None,
            published_at=parse_http_date(item.get("date"), field_name="date"),
            closes_at=parse_http_date(item.get("expirationdate"), field_name="expirationdate"),
            original_url=url,
            source_metadata={
                "provider": "jobsly",
                "category": single_line(item.get("category"), 120),
                "isco08": text_id(item.get("occupationcode")),
                "provenance": provenance(
                    external_id="referencenumber",
                    title="title",
                    company_name="company",
                    description="description",
                    country_code="country",
                    city="city",
                    work_mode="remote (only when 'yes')",
                    salary="salary (amounts and currency; the period is not stated)",
                    employment_type="jobtype",
                    published_at="date",
                    closes_at="expirationdate",
                    original_url="url (jobs.ly page, required by its terms)",
                ),
            },
        )


def geo_code(value: Any) -> str | None:
    code = value.strip().upper() if isinstance(value, str) else ""
    return code if len(code) == 2 and code.isascii() and code.isalpha() else None


# -- Platsbanken (Arbetsförmedlingen) ----------------------------------------

PLATSBANKEN_HOST = "jobsearch.api.jobtechdev.se"
PLATSBANKEN_URL = f"https://{PLATSBANKEN_HOST}/search"
PLATSBANKEN_PAGE_SIZE = 100
#: The API refuses offsets above 2,000.
PLATSBANKEN_MAX_OFFSET = 2000
_STOCKHOLM = ZoneInfo("Europe/Stockholm")
_CONTACT_REMOVED = "[kontaktuppgift: se annonsen]"
_HOURS = {"heltid": "full_time", "deltid": "part_time"}

PLATSBANKEN_POLICY = SourcePolicy(
    provider="Arbetsförmedlingen JobSearch API (Platsbanken)",
    access_method="Public JSON API, GET /search?remote=true, no key",
    terms_url="https://jobsearch.api.jobtechdev.se/",
    attribution_required=True,
    attribution_text="Platsbanken (Arbetsförmedlingen)",
    attribution_url="https://arbetsformedlingen.se/platsbanken/",
    retention_policy="CC0; closed at the stated deadline, never for leaving the search",
    commercial_use="'Ads are licensed under CC0'",
    geographic_coverage="Sweden",
    rate_limit_notes="No published limit; at most 21 requests per run, every 6 hours",
    store_raw_payload=False,
    review_reference="docs/SOURCES.md#platsbanken-jobsearch-api",
    structured_data_allowed=True,
    terms_reviewed_on="2026-12-24",
    # A phrase search, read up to 2,000 adverts: not a complete list.
    close_when_unseen=False,
)

PLATSBANKEN = ConnectorDescriptor(
    provider_family="platsbanken",
    source_key="platsbanken",
    display_name="Platsbanken (Sweden)",
    kind=SourceKind.LIVE,
    authorization_status=AuthorizationStatus.PENDING_REVIEW,
    policy=PLATSBANKEN_POLICY,
    base_url=PLATSBANKEN_URL,
    rate_limit_per_minute=30,
    urls_identify_jobs=True,
    min_run_interval_seconds=6 * 3600,
)


def _swedish_time(value: Any, field_name: str) -> datetime | None:
    """Timestamps are documented Swedish local time without an offset."""
    if value in (None, ""):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise CandidateRejected(
            RejectionReason.INVALID_DATE, f"{field_name} is not ISO-8601"
        ) from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_STOCKHOLM)
    return moment.astimezone(UTC)


def _part(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


class PlatsbankenConnector(SourceConnector):
    def __init__(self, descriptor: ConnectorDescriptor, client: ClientFactory) -> None:
        self.descriptor = descriptor
        self._client = client

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        offset = int(cursor) if cursor and cursor.isdecimal() else 0
        limit = min(PLATSBANKEN_PAGE_SIZE, context.max_items_per_page)
        params = {"remote": "true", "sort": "pubdate-desc", "limit": limit, "offset": offset}
        with self._client() as client:
            body = require_dict(client.get_json(PLATSBANKEN_URL, params), "search response")
        hits = require_list(body.get("hits"), "hits")
        more = len(hits) == limit and offset + limit <= PLATSBANKEN_MAX_OFFSET
        return SourcePage(
            listings=[
                RawListing(payload=h, external_id=text_id(h.get("id")))
                if isinstance(h, dict)
                else RawListing(payload={"_invalid": repr(h)[:200]})
                for h in hits
            ],
            next_cursor=str(offset + limit) if more else None,
        )

    def normalize(self, listing: RawListing) -> JobCandidate:
        ad = listing.payload
        if listing.external_id is None:
            raise CandidateRejected(RejectionReason.INVALID_EXTERNAL_ID, "id is missing")
        if ad.get("removed") is True:
            raise CandidateRejected(RejectionReason.INVALID_RECORD, "advert was withdrawn")
        address = _part(ad.get("workplace_address"))
        country = geo.country_code(address["country"]) if address.get("country") else None
        if country is None and str(address.get("country")).casefold() == "sverige":
            country = "SE"
        city = single_line(address.get("city") or address.get("municipality"), 160)
        description = without_contacts(
            html_to_text(_part(ad.get("description")).get("text")),
            note=_CONTACT_REMOVED,
            phones=True,
        )
        hours = str(_part(ad.get("working_hours_type")).get("label")).casefold()
        return JobCandidate(
            external_id=listing.external_id,
            title=single_line(ad.get("headline")) or "",
            company_name=single_line(_part(ad.get("employer")).get("name"), 240),
            description=description,
            location_text=", ".join(
                filter(None, [city, geo.country_name(country) if country else None])
            )
            or None,
            country_code=country,
            city=city,
            # The remote filter is the service's own text match, not the employer's
            # statement, so the work arrangement stays unknown.
            employment_type=_HOURS.get(hours),
            published_at=_swedish_time(ad.get("publication_date"), "publication_date"),
            closes_at=_swedish_time(ad.get("application_deadline"), "application_deadline"),
            original_url=ad.get("webpage_url") or "",
            source_metadata={
                "provider": "platsbanken",
                "occupation": single_line(_part(ad.get("occupation")).get("label"), 160),
                "occupation_field": single_line(
                    _part(ad.get("occupation_field")).get("label"), 160
                ),
                "language": "sv",
                "provenance": provenance(
                    external_id="id",
                    title="headline",
                    company_name="employer.name",
                    description="description.text (e-mail addresses and phone numbers removed)",
                    country_code="workplace_address.country",
                    city="workplace_address.city or municipality",
                    employment_type="working_hours_type",
                    published_at="publication_date (Swedish time)",
                    closes_at="application_deadline (Swedish time)",
                    original_url="webpage_url (Platsbanken advert)",
                ),
            },
        )


def national_board_connectors(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> list[tuple[ConnectorDescriptor, Callable[[], SourceConnector]]]:
    jobsly = default_client_factory(settings, frozenset({JOBSLY_HOST}), transport=transport)
    platsbanken = default_client_factory(
        settings, frozenset({PLATSBANKEN_HOST}), transport=transport
    )
    return [
        register(JOBSLY, lambda d: JobsLyConnector(d, jobsly)),
        register(PLATSBANKEN, lambda d: PlatsbankenConnector(d, platsbanken)),
    ]

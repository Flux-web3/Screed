"""Remote-job boards with public feeds: Himalayas, Remote OK and We Work Remotely.

All three host the application page themselves, so SCREED links to the board's
own page, credits the board, and never republishes the listings as structured
data. Terms, limits and evidence: ``docs/SOURCES.md``.

* **Himalayas** — ``GET https://himalayas.app/jobs/api/search`` (reviewed
  2026-12-23), 20 jobs per page, no key. The full feed holds over 100,000 jobs,
  so SCREED reads only jobs open worldwide or to the configured countries. Each
  run reads the newest page of every slice, then continues a rolling walk
  through all pages from where the previous run stopped.
* **Remote OK** — ``GET https://remoteok.com/api``: the 100 newest jobs in one
  response, whose first element is the terms notice.
* **We Work Remotely** — ``GET https://weworkremotely.com/remote-jobs.rss``: the
  newest jobs of each category in one RSS document.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

from screed_api import geo
from screed_api.config import Settings
from screed_api.ingestion.connectors.common import (
    ClientFactory,
    amount,
    default_client_factory,
    employment_type,
    html_to_text,
    parse_http_date,
    parse_timestamp,
    provenance,
    register,
    require_dict,
    require_list,
    single_line,
    text_id,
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

Registration = tuple[ConnectorDescriptor, Callable[[], SourceConnector]]


def _single_country(eligibility: geo.Eligibility) -> str | None:
    """A single eligible country is also the job's country; lists are not."""
    if eligibility.scope == geo.COUNTRIES and len(eligibility.countries) == 1:
        return eligibility.countries[0]
    return None


def _own_page(value: Any, host: str) -> str:
    """The listing's page on the board itself; anything else is refused."""
    url = value if isinstance(value, str) else ""
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL:
        parsed = httpx.URL("")
    if parsed.scheme != "https" or parsed.host.lower() != host:
        raise CandidateRejected(RejectionReason.INVALID_URL, f"not a page on {host}")
    return url


# -- Himalayas ---------------------------------------------------------------

HIMALAYAS_HOST = "himalayas.app"
HIMALAYAS_URL = f"https://{HIMALAYAS_HOST}/jobs/api/search"
HIMALAYAS_PAGE_SIZE = 20
#: Pages of the rolling walk per run, on top of one newest page per slice.
HIMALAYAS_WALK_PAGES = 30
_WORLDWIDE = "worldwide"
_HIMALAYAS_PERIODS = {
    "annual": "year", "monthly": "month", "weekly": "week", "hourly": "hour", "daily": "day",
}  # fmt: skip

HIMALAYAS_POLICY = SourcePolicy(
    provider="Himalayas Remote Jobs API",
    access_method="Public JSON API, GET /jobs/api/search (worldwide or per country), no key",
    terms_url="https://himalayas.app/terms#api",
    attribution_required=True,
    attribution_text="Himalayas",
    attribution_url="https://himalayas.app",
    retention_policy="'remove jobs once they expire'; each job states its expiry",
    commercial_use="Permitted on sites and apps SCREED operates, with visible credit",
    geographic_coverage="Remote jobs worldwide; eligible countries listed per job",
    rate_limit_notes="Shared public allowance without a key; responses cached for 4 hours",
    store_raw_payload=False,
    review_reference="docs/SOURCES.md#himalayas-remote-jobs-api",
    structured_data_allowed=False,
    terms_reviewed_on="2026-12-23",
    # Each run sees only part of the feed, so absence says nothing.
    feed_window_days=30,
)

HIMALAYAS = ConnectorDescriptor(
    provider_family="himalayas",
    source_key="himalayas",
    display_name="Himalayas remote jobs",
    kind=SourceKind.LIVE,
    authorization_status=AuthorizationStatus.PENDING_REVIEW,
    policy=HIMALAYAS_POLICY,
    base_url=HIMALAYAS_URL,
    rate_limit_per_minute=30,
    urls_identify_jobs=True,
    min_run_interval_seconds=4 * 3600,
)


class HimalayasConnector(SourceConnector):
    def __init__(
        self, descriptor: ConnectorDescriptor, countries: tuple[str, ...], client: ClientFactory
    ) -> None:
        self.descriptor = descriptor
        self.slices = (_WORLDWIDE, *countries)
        self._client = client
        self._resume: dict[str, Any] | None = None

    # Cursors: "new|<slice>|1|0" for newest pages, then "walk|<slice>|<page>|<left>".
    def _parse(self, cursor: str) -> tuple[str, str, int, int]:
        parts = cursor.split("|")
        if len(parts) == 4 and parts[0] in ("new", "walk") and parts[1] in self.slices:
            if parts[2].isdecimal() and parts[3].isdecimal() and int(parts[2]) >= 1:
                return parts[0], parts[1], int(parts[2]), int(parts[3])
        raise ConnectorError("invalid_cursor", "malformed Himalayas cursor", retryable=False)

    def _walk_start(self, state: dict[str, Any]) -> str:
        saved = state.get("walk") if isinstance(state.get("walk"), dict) else {}
        where, page = saved.get("slice"), saved.get("page")
        if where not in self.slices or not isinstance(page, int) or page < 1:
            where, page = self.slices[0], 1
        return f"walk|{where}|{page}|{HIMALAYAS_WALK_PAGES}"

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        kind, where, page, left = self._parse(cursor or f"new|{self.slices[0]}|1|0")
        params: dict[str, Any] = {"sort": "recent", "page": page}
        if where == _WORLDWIDE:
            params["worldwide"] = "true"
        else:
            params |= {"country": where, "exclude_worldwide": "true"}
        with self._client() as client:
            body = require_dict(client.get_json(HIMALAYAS_URL, params), "jobs response")
        jobs = require_list(body.get("jobs"), "jobs")
        index = self.slices.index(where)
        if kind == "new":
            following = (
                f"new|{self.slices[index + 1]}|1|0"
                if index + 1 < len(self.slices)
                else self._walk_start(context.sync_state)
            )
        else:
            total = body.get("totalCount")
            total = total if isinstance(total, int) and not isinstance(total, bool) else 0
            if jobs and page * HIMALAYAS_PAGE_SIZE < total:
                where, page = where, page + 1
            else:
                where, page = self.slices[(index + 1) % len(self.slices)], 1
            self._resume = {"slice": where, "page": page}
            following = f"walk|{where}|{page}|{left - 1}" if left > 1 else None
        listings = [
            RawListing(payload=job, external_id=text_id(job.get("guid")))
            if isinstance(job, dict)
            else RawListing(payload={"_invalid": repr(job)[:200]})
            for job in jobs
        ]
        return SourcePage(listings=listings, next_cursor=following)

    def next_sync_state(self, previous: dict[str, Any], completed_at: datetime) -> dict[str, Any]:
        return {**previous, "walk": self._resume} if self._resume else dict(previous)

    def normalize(self, listing: RawListing) -> JobCandidate:
        job = listing.payload
        url = _own_page(job.get("applicationLink"), HIMALAYAS_HOST)
        if listing.external_id is None:
            raise CandidateRejected(RejectionReason.INVALID_EXTERNAL_ID, "guid is missing")
        places = job.get("locationRestrictions")
        if not isinstance(places, list) or not all(isinstance(p, str) for p in places):
            eligibility = geo.Eligibility(geo.UNSPECIFIED)
            places = []
        elif not places:  # documented: "empty array means worldwide"
            eligibility = geo.Eligibility(geo.WORLDWIDE)
        else:
            eligibility = geo.country_list(places)
        low = amount(job.get("minSalary"), field_name="minSalary")
        high = amount(job.get("maxSalary"), field_name="maxSalary")
        currency = job.get("currency") if (low or high) else None
        period = _HIMALAYAS_PERIODS.get(str(job.get("salaryPeriod"))) if currency else None
        seniority = [s for s in job.get("seniority") or [] if isinstance(s, str)]
        zones = [z for z in job.get("timezoneRestrictions") or [] if isinstance(z, int | float)]
        location = "Worldwide" if eligibility.scope == geo.WORLDWIDE else ", ".join(places[:12])
        if len(places) > 12:
            location += f" and {len(places) - 12} more"
        return JobCandidate(
            external_id=listing.external_id,
            title=single_line(job.get("title")) or "",
            company_name=single_line(job.get("companyName"), 240),
            description=html_to_text(job.get("description")),
            location_text=location[:500] or None,
            country_code=_single_country(eligibility),
            work_mode=WorkMode.REMOTE,
            remote_scope=eligibility.scope,
            eligible_countries=eligibility.countries,
            employment_type=employment_type(job.get("employmentType")),
            seniority=seniority[0] if len(seniority) == 1 else None,
            salary_min=low if currency else None,
            salary_max=high if currency else None,
            salary_currency=currency,
            salary_period=period,
            published_at=_epoch(job.get("pubDate"), "pubDate"),
            closes_at=_epoch(job.get("expiryDate"), "expiryDate"),
            original_url=url,
            source_metadata={
                "provider": "himalayas",
                "company_slug": text_id(job.get("companySlug")),
                "categories": [c for c in job.get("categories") or [] if isinstance(c, str)][:10],
                # 24 or more offsets is the provider's "no time-zone requirement".
                "timezone_offsets": sorted(set(zones)) if 0 < len(set(zones)) < 24 else [],
                "provenance": provenance(
                    external_id="guid",
                    title="title",
                    company_name="companyName",
                    description="description (HTML converted to text)",
                    remote_eligibility="locationRestrictions (empty means worldwide)",
                    salary="minSalary/maxSalary/currency/salaryPeriod",
                    published_at="pubDate (when last updated)",
                    closes_at="expiryDate",
                    original_url="applicationLink (required by Himalayas' terms)",
                ),
            },
        )


def _epoch(value: Any, field_name: str) -> datetime | None:
    if value in (None, 0):
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise CandidateRejected(RejectionReason.INVALID_DATE, f"{field_name} is not a timestamp")
    try:
        return datetime.fromtimestamp(value, UTC)
    except (OverflowError, OSError, ValueError):
        raise CandidateRejected(
            RejectionReason.INVALID_DATE, f"{field_name} is out of range"
        ) from None


# -- Remote OK ---------------------------------------------------------------

REMOTEOK_HOST = "remoteok.com"
REMOTEOK_URL = f"https://{REMOTEOK_HOST}/api"
#: Remote OK appends an anti-spam note holding the requester's encoded IP address.
#: It is about SCREED's server, not the job, and must never be stored or shown.
_REMOTEOK_NOTE = re.compile(r"\s*Please mention the word \*\*.*\Z", re.DOTALL)
_ONLY = re.compile(r"\s+only$", re.IGNORECASE)

REMOTEOK_POLICY = SourcePolicy(
    provider="Remote OK API",
    access_method="Public JSON API, GET /api (100 newest jobs), no key",
    terms_url="https://remoteok.com/legal",
    attribution_required=True,
    attribution_text="Remote OK",
    attribution_url="https://remoteok.com",
    attribution_follow=True,
    retention_policy="Not stated. SCREED closes jobs it can no longer verify.",
    commercial_use="Not restricted by the API notice; requires a followed link and a mention",
    geographic_coverage="Remote jobs, mostly United States; location label per job",
    rate_limit_notes="No published limit; one request per run, at most every 2 hours",
    store_raw_payload=False,
    review_reference="docs/SOURCES.md#remote-ok-api",
    structured_data_allowed=False,
    terms_reviewed_on="2026-12-23",
)

REMOTEOK = ConnectorDescriptor(
    provider_family="remoteok",
    source_key="remoteok",
    display_name="Remote OK",
    kind=SourceKind.LIVE,
    authorization_status=AuthorizationStatus.PENDING_REVIEW,
    policy=REMOTEOK_POLICY,
    base_url=REMOTEOK_URL,
    rate_limit_per_minute=10,
    urls_identify_jobs=True,
    min_run_interval_seconds=2 * 3600,
    max_requests_per_run=5,
)


class RemoteOkConnector(SourceConnector):
    def __init__(self, descriptor: ConnectorDescriptor, client: ClientFactory) -> None:
        self.descriptor = descriptor
        self._client = client

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        with self._client() as client:
            body = require_list(client.get_json(REMOTEOK_URL), "jobs response")
        # The first element is the terms notice, not a job.
        jobs = [j for j in body if not (isinstance(j, dict) and "legal" in j and "id" not in j)]
        return SourcePage(
            listings=[
                RawListing(payload=job, external_id=text_id(job.get("id")))
                if isinstance(job, dict)
                else RawListing(payload={"_invalid": repr(job)[:200]})
                for job in jobs
            ]
        )

    def normalize(self, listing: RawListing) -> JobCandidate:
        job = listing.payload
        url = _own_page(job.get("url"), REMOTEOK_HOST)
        if listing.external_id is None:
            raise CandidateRejected(RejectionReason.INVALID_EXTERNAL_ID, "id is missing")
        place = single_line(job.get("location"), 500)
        eligibility = geo.parse_label(_ONLY.sub("", place) if place else None)
        description = html_to_text(job.get("description"))
        if description:
            description = _REMOTEOK_NOTE.sub("", description).strip() or None
        return JobCandidate(
            external_id=listing.external_id,
            title=single_line(job.get("position")) or "",
            company_name=single_line(job.get("company"), 240),
            description=description,
            location_text=place,
            country_code=_single_country(eligibility),
            work_mode=WorkMode.REMOTE,
            remote_scope=eligibility.scope,
            eligible_countries=eligibility.countries,
            eligible_regions=eligibility.regions,
            published_at=parse_timestamp(job.get("date"), field_name="date"),
            original_url=url,
            source_metadata={
                "provider": "remoteok",
                "tags": [t for t in job.get("tags") or [] if isinstance(t, str)][:15],
                # Amounts carry no currency or period, so they are not a salary claim.
                "unlabelled_salary": [
                    job.get(k) for k in ("salary_min", "salary_max") if isinstance(job.get(k), int)
                ],
                "provenance": provenance(
                    external_id="id",
                    title="position",
                    company_name="company",
                    description="description (HTML to text, anti-spam note removed)",
                    remote_eligibility="location (only when it names countries or regions)",
                    published_at="date",
                    original_url="url (Remote OK page, required by its API terms)",
                ),
            },
        )


# -- We Work Remotely --------------------------------------------------------

WWR_HOST = "weworkremotely.com"
WWR_URL = f"https://{WWR_HOST}/remote-jobs.rss"
_FLAGS = re.compile(r"[\U0001F1E6-\U0001F1FF]{2}\s*")

WWR_POLICY = SourcePolicy(
    provider="We Work Remotely RSS feed",
    access_method="Public RSS feed, GET /remote-jobs.rss, no key",
    terms_url="https://weworkremotely.com/remote-job-rss-feed",
    attribution_required=True,
    attribution_text="We Work Remotely",
    attribution_url="https://weworkremotely.com",
    retention_policy="Not stated; each item states when it expires",
    commercial_use="Feed page: 'Anyone can use the feed'; use by job boards needs confirming",
    geographic_coverage="Remote jobs worldwide; region and countries per job",
    rate_limit_notes="Feed declares ttl 60 minutes; one request per run, at most every 2 hours",
    store_raw_payload=False,
    review_reference="docs/SOURCES.md#we-work-remotely-rss",
    structured_data_allowed=False,
    terms_reviewed_on="2026-12-23",
    feed_window_days=7,
)

WWR = ConnectorDescriptor(
    provider_family="weworkremotely",
    source_key="weworkremotely",
    display_name="We Work Remotely",
    kind=SourceKind.LIVE,
    authorization_status=AuthorizationStatus.PENDING_REVIEW,
    policy=WWR_POLICY,
    base_url=WWR_URL,
    rate_limit_per_minute=10,
    urls_identify_jobs=True,
    min_run_interval_seconds=2 * 3600,
    max_requests_per_run=5,
)


def wwr_eligibility(region: str | None, countries: str | None) -> geo.Eligibility:
    """The feed says "Anywhere in the World" even for jobs limited to the listed
    countries, so an explicit country list always wins over the region."""
    named = _FLAGS.sub("", countries or "").strip()
    if named:
        # "A, B, and C" / "A and B"; country names that contain "and" stay whole.
        parts = [p.strip() for p in re.split(r",\s*", re.sub(r",\s+and\s+", ", ", named))]
        names: list[str] = []
        for part in parts:
            if geo.country_code(part) is None and " and " in part:
                left, _, right = part.rpartition(" and ")
                names += [left.strip(), right.strip()]
            else:
                names.append(part)
        return geo.country_list(n for n in names if n)
    label = _ONLY.sub("", (region or "").strip())
    if label.casefold() == "anywhere in the world":
        return geo.Eligibility(geo.WORLDWIDE)
    return geo.parse_label(label)


class WeWorkRemotelyConnector(SourceConnector):
    def __init__(self, descriptor: ConnectorDescriptor, client: ClientFactory) -> None:
        self.descriptor = descriptor
        self._client = client

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        with self._client() as client:
            items = xml_items(client.get_xml(WWR_URL), "item")
        return SourcePage(
            listings=[RawListing(payload=i, external_id=text_id(i.get("guid"))) for i in items]
        )

    def normalize(self, listing: RawListing) -> JobCandidate:
        item = listing.payload
        url = _own_page(item.get("link"), WWR_HOST)
        if listing.external_id is None:
            raise CandidateRejected(RejectionReason.INVALID_EXTERNAL_ID, "guid is missing")
        company, separator, title = (item.get("title") or "").partition(": ")
        if not separator:
            company, title = "", item.get("title") or ""
        countries = _FLAGS.sub("", item.get("country") or "").strip() or None
        eligibility = wwr_eligibility(item.get("region"), item.get("country"))
        return JobCandidate(
            external_id=listing.external_id,
            title=single_line(title) or "",
            company_name=single_line(company, 240),
            description=html_to_text(item.get("description")),
            location_text=single_line(countries or item.get("region"), 500),
            country_code=_single_country(eligibility),
            work_mode=WorkMode.REMOTE,
            remote_scope=eligibility.scope,
            eligible_countries=eligibility.countries,
            eligible_regions=eligibility.regions,
            employment_type=employment_type(item.get("type")),
            published_at=parse_http_date(item.get("pubDate"), field_name="pubDate"),
            closes_at=parse_http_date(item.get("expires_at"), field_name="expires_at"),
            original_url=url,
            source_metadata={
                "provider": "weworkremotely",
                "category": single_line(item.get("category"), 120),
                "region": single_line(item.get("region"), 120),
                "provenance": provenance(
                    external_id="guid",
                    title="title (after the company name)",
                    company_name="title (before the first ': ')",
                    description="description (HTML converted to text)",
                    remote_eligibility="country when present, otherwise region",
                    employment_type="type",
                    published_at="pubDate",
                    closes_at="expires_at",
                    original_url="link (We Work Remotely page)",
                ),
            },
        )


def remote_board_connectors(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> list[Registration]:
    def client(host: str) -> ClientFactory:
        return default_client_factory(settings, frozenset({host}), transport=transport)

    himalayas, remoteok, wwr = client(HIMALAYAS_HOST), client(REMOTEOK_HOST), client(WWR_HOST)
    countries = tuple(code.upper() for code in settings.himalayas_countries)
    return [
        register(HIMALAYAS, lambda d: HimalayasConnector(d, countries, himalayas)),
        register(REMOTEOK, lambda d: RemoteOkConnector(d, remoteok)),
        register(WWR, lambda d: WeWorkRemotelyConnector(d, wwr)),
    ]

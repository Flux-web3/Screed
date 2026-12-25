"""Boards whose published terms let another job board show their jobs.

* **Remote First Jobs** — ``GET https://remotefirstjobs.com/api/search-jobs``,
  no key, 100 jobs a page, at most five pages for each search. It adds about 800
  jobs a day, 44% of them for the United States only, so SCREED keeps those that
  state no country or name an African or configured one.
* **Real Work From Anywhere** — RSS feed of about 140 jobs from the last 30 days.
* **web3.career** — ``GET https://web3.career/api/v1``, free personal token, the
  100 newest jobs for each search.
* **USAJOBS** — ``GET https://data.usajobs.gov/api/Search``, free key. SCREED reads
  remote jobs only and shows them as open to the United States.

The last two are written from the publishers' documentation: no real response
could be read without a key.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

import httpx

from screed_api import geo
from screed_api.config import Settings
from screed_api.ingestion.connectors.common import (
    ClientFactory,
    Registration,
    amount,
    default_client_factory,
    employment_type,
    html_to_text,
    own_page,
    parse_http_date,
    parse_timestamp,
    provenance,
    raw_listings,
    register,
    require_dict,
    require_list,
    single_country,
    single_line,
    work_mode_from_label,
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
from screed_api.ingestion.http import HttpJsonClient

_PENDING = AuthorizationStatus.PENDING_REVIEW  # ``register`` applies the approvals


def _external_id(listing: RawListing) -> str:
    if listing.external_id is None:
        raise CandidateRejected(RejectionReason.INVALID_EXTERNAL_ID, "id is missing")
    return listing.external_id


# -- Remote First Jobs -------------------------------------------------------

RFJ_HOST = "remotefirstjobs.com"
RFJ_URL = f"https://{RFJ_HOST}/api/search-jobs"
RFJ_PAGES = 5  # the API serves no more for one search
RFJ_PAGE_SIZE = 100
RFJ_COUNTRY_LIMIT = 3  # a job lists at most three countries

RFJ = ConnectorDescriptor(
    provider_family="remotefirstjobs",
    source_key="remotefirstjobs",
    display_name="Remote First Jobs",
    kind=SourceKind.LIVE,
    authorization_status=_PENDING,
    policy=SourcePolicy(
        provider="Remote First Jobs public API",
        access_method="Public JSON API, GET /api/search-jobs, no key",
        terms_url="https://remotefirstjobs.com/jobs-api",
        attribution_required=True,
        attribution_text="Remote First Jobs",
        attribution_url="https://remotefirstjobs.com",
        retention_policy="Not stated",
        commercial_use="The API rules are the publisher's written permission to show the jobs",
        geographic_coverage="Remote jobs; up to three countries for each job",
        rate_limit_notes="No limit published; jobs appear 24 hours late; at most 25 requests a run",
        review_reference="docs/SOURCES.md#remote-first-jobs",
        terms_reviewed_on="2026-12-24",
        # Not a complete list, so absence never closes a job.
        close_when_unseen=False,
    ),
    base_url=RFJ_URL,
    rate_limit_per_minute=20,
    urls_identify_jobs=True,
    min_run_interval_seconds=6 * 3600,
    max_requests_per_run=30,
)


class RemoteFirstJobsConnector(SourceConnector):
    def __init__(
        self, descriptor: ConnectorDescriptor, countries: tuple[str, ...], client: ClientFactory
    ) -> None:
        self.descriptor = descriptor
        self._kept = geo.REGION_COUNTRIES["africa"][1] | set(countries)
        # First the newest jobs of all, then a search for each country's name.
        self._searches = ("", *(geo.country_name(code).lower() for code in countries))
        self._client = client

    def _cursor(self, cursor: str) -> tuple[int, int]:
        search, _, page = cursor.partition("|")
        if search.isdecimal() and page.isdecimal() and int(search) < len(self._searches):
            return int(search), int(page)
        raise ConnectorError(
            "invalid_cursor", "malformed Remote First Jobs cursor", retryable=False
        )

    def _wanted(self, job: Any) -> bool:
        """False for a job limited to countries SCREED does not collect from this board."""
        if not isinstance(job, dict) or not isinstance(job.get("locations"), list):
            return True  # let ``normalize`` judge it
        places = _places(job)
        if not places:
            return True
        scope = _names(places)
        return scope.scope != geo.COUNTRIES or bool(self._kept & set(scope.countries))

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        search, page = self._cursor(cursor or "0|0")
        params = {"page": page, "category": "", "query": self._searches[search]}
        with self._client() as client:
            body = require_dict(client.get_json(RFJ_URL, params), "jobs response")
        jobs = require_list(body.get("jobs"), "jobs")
        following = None
        if len(jobs) >= RFJ_PAGE_SIZE and page + 1 < RFJ_PAGES:
            following = f"{search}|{page + 1}"
        elif search + 1 < len(self._searches):
            following = f"{search + 1}|0"
        return SourcePage(
            listings=raw_listings([j for j in jobs if self._wanted(j)], "id"),
            next_cursor=following,
        )

    def normalize(self, listing: RawListing) -> JobCandidate:
        job = listing.payload
        url = own_page(job.get("url"), RFJ_HOST)
        places = _places(job)
        # A full list may be cut short, so it is shown but excludes nobody.
        cut = len(places) >= RFJ_COUNTRY_LIMIT
        scope = geo.Eligibility(geo.UNSPECIFIED) if cut or not places else _names(places)
        pay = {
            key: job[key]
            for key in ("salary_min", "salary_max")
            if isinstance(job.get(key), int | float) and job[key]
        }
        return JobCandidate(
            external_id=_external_id(listing),
            title=single_line(job.get("title")) or "",
            company_name=single_line(job.get("company_name"), 240),
            description=html_to_text(job.get("description")),
            location_text=", ".join(places)[:500] or None,
            country_code=single_country(scope),
            work_mode=WorkMode.REMOTE,
            remote_scope=scope.scope,
            eligible_countries=scope.countries,
            eligible_regions=scope.regions,
            seniority=single_line(job.get("seniority"), 40),
            published_at=_utc(job.get("published_at"), "published_at"),
            original_url=url,
            source_metadata={
                "provider": "remotefirstjobs",
                "category": single_line(job.get("category"), 80),
                # No currency or period is given, so this is not a salary claim.
                "unlabelled_salary": pay,
                "provenance": provenance(
                    external_id="id",
                    title="title",
                    company_name="company_name",
                    description="description (HTML converted to text)",
                    remote_eligibility="locations, when fewer than three are listed",
                    published_at="published_at (UTC)",
                    original_url="url (Remote First Jobs page, required by its API rules)",
                ),
            },
        )


def _places(job: dict[str, Any]) -> list[str]:
    values = job.get("locations")
    return [p.strip() for p in values or [] if isinstance(p, str) and p.strip()]


def _names(places: list[str]) -> geo.Eligibility:
    """Countries, or the regions and "worldwide" that ``parse_label`` knows."""
    named = geo.country_list(places)
    return named if named.scope == geo.COUNTRIES else geo.parse_label(", ".join(places))


def _utc(value: Any, field_name: str) -> datetime | None:
    """A timestamp without an offset that the publisher means as UTC."""
    if value in (None, ""):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise CandidateRejected(
            RejectionReason.INVALID_DATE, f"{field_name} is not a timestamp"
        ) from None
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


# -- Real Work From Anywhere -------------------------------------------------

RWFA_HOST = "www.realworkfromanywhere.com"
RWFA_URL = f"https://{RWFA_HOST}/rss.xml"
#: The board lists only jobs open to the whole world, but about 3 in 100 adverts
#: say otherwise in their text. Those are not presented as worldwide.
_RESIDENCE = re.compile(
    r"\b(?:based|located|living|live|reside|residing) in the "
    r"(?:US|U\.S\.|USA|United States|UK|United Kingdom|EU|European Union)\b"
    r"|\b(?:US|USA|UK|EU|Canada)[- ]only\b"
    r"|\bauthori[sz]ed to work in\b",
    re.IGNORECASE,
)

RWFA = ConnectorDescriptor(
    provider_family="realworkfromanywhere",
    source_key="realworkfromanywhere",
    display_name="Real Work From Anywhere",
    kind=SourceKind.LIVE,
    authorization_status=_PENDING,
    policy=SourcePolicy(
        provider="Real Work From Anywhere RSS feed",
        access_method="Public RSS feed, GET /rss.xml, no key",
        terms_url="https://www.realworkfromanywhere.com/rss-feeds",
        attribution_required=True,
        attribution_text="Real Work From Anywhere",
        attribution_url="https://www.realworkfromanywhere.com",
        retention_policy="Not stated; the feed covers 30 days",
        commercial_use="Showing the jobs on another site is allowed without asking",
        geographic_coverage="Remote jobs the board lists as open worldwide",
        rate_limit_notes="No limit published; one request a run, at most every 6 hours",
        review_reference="docs/SOURCES.md#real-work-from-anywhere",
        terms_reviewed_on="2026-12-24",
        # Not a complete list, so absence never closes a job.
        close_when_unseen=False,
    ),
    base_url=RWFA_URL,
    rate_limit_per_minute=5,
    urls_identify_jobs=True,
    min_run_interval_seconds=6 * 3600,
    max_requests_per_run=4,
)


class RealWorkFromAnywhereConnector(SourceConnector):
    def __init__(self, descriptor: ConnectorDescriptor, client: ClientFactory) -> None:
        self.descriptor = descriptor
        self._client = client

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        with self._client() as client:
            # Image links in the feed contain bare "&", which is not valid XML.
            root = client.get_xml(RWFA_URL, repair_ampersands=True)
        return SourcePage(listings=raw_listings(xml_items(root, "item"), "guid"))

    def normalize(self, listing: RawListing) -> JobCandidate:
        item = listing.payload
        url = own_page(item.get("link"), RWFA_HOST)
        company = single_line(item.get("author"), 240)
        title = single_line(item.get("title")) or ""
        if company:
            title = title.removesuffix(f" at {company}")
        description = html_to_text(item.get("description"))
        restricted = _RESIDENCE.search(description or "") is not None
        return JobCandidate(
            external_id=_external_id(listing),
            title=title,
            company_name=company,
            description=description,
            location_text=None if restricted else "Worldwide",
            work_mode=WorkMode.REMOTE,
            remote_scope=geo.UNSPECIFIED if restricted else geo.WORLDWIDE,
            published_at=parse_http_date(item.get("pubDate"), field_name="pubDate"),
            original_url=url,
            source_metadata={
                "provider": "realworkfromanywhere",
                "provenance": provenance(
                    external_id="guid",
                    title="title (without the company)",
                    company_name="author",
                    description="description (HTML converted to text)",
                    remote_eligibility="the board lists only worldwide jobs; unspecified when "
                    "the advert's own text names a place of residence",
                    published_at="pubDate",
                    original_url="link, unchanged",
                ),
            },
        )


# -- web3.career -------------------------------------------------------------

WEB3_HOST = "web3.career"
WEB3_URL = f"https://{WEB3_HOST}/api/v1"
WEB3_SEARCHES: tuple[dict[str, str], ...] = ({"remote": "true"}, {})

WEB3 = ConnectorDescriptor(
    provider_family="web3career",
    source_key="web3career",
    display_name="web3.career",
    kind=SourceKind.LIVE,
    authorization_status=_PENDING,
    policy=SourcePolicy(
        provider="web3.career Jobs API (Bondex)",
        access_method="JSON API, GET /api/v1, free personal token",
        terms_url="https://docs.bondex.app/api-reference/web3-career-jobs-api/api-overview",
        attribution_required=True,
        attribution_text="web3.career",
        attribution_url="https://web3.career",
        attribution_follow=True,
        retention_policy="Not stated",
        commercial_use="Displaying the jobs is allowed with a followed, unchanged apply_url",
        geographic_coverage="Web3 jobs worldwide; free-text location",
        rate_limit_notes="Limit not published (429 when exceeded); 2 requests a run, every 3 hours",
        review_reference="docs/SOURCES.md#web3career",
        terms_reviewed_on="2026-12-24",
        # Not a complete list, so absence never closes a job.
        close_when_unseen=False,
    ),
    base_url=WEB3_URL,
    rate_limit_per_minute=5,
    urls_identify_jobs=True,
    min_run_interval_seconds=3 * 3600,
    max_requests_per_run=6,
)


class Web3CareerConnector(SourceConnector):
    def __init__(self, descriptor: ConnectorDescriptor, token: str, client: ClientFactory) -> None:
        self.descriptor = descriptor
        self._token = token
        self._client = client

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        index = int(cursor) if cursor and cursor.isdecimal() else 0
        if index >= len(WEB3_SEARCHES):
            raise ConnectorError("invalid_cursor", "malformed web3.career cursor", retryable=False)
        params = {"token": self._token, "limit": 100, **WEB3_SEARCHES[index]}
        with self._client() as client:
            body = require_list(client.get_json(WEB3_URL, params), "jobs response")
        # Documented as [text, text, [jobs]]; a plain list of jobs is possible too.
        jobs = next((part for part in body if isinstance(part, list)), None)
        if jobs is None:
            jobs = body if all(isinstance(part, dict) for part in body) else None
        if jobs is None:
            raise ConnectorError("invalid_response", "no list of jobs was found", retryable=False)
        following = str(index + 1) if index + 1 < len(WEB3_SEARCHES) else None
        return SourcePage(listings=raw_listings(jobs, "id"), next_cursor=following)

    def normalize(self, listing: RawListing) -> JobCandidate:
        job = listing.payload
        url = own_page(job.get("apply_url"), WEB3_HOST)
        place = single_line(job.get("location"), 500)
        remote = job.get("remote") is True
        mode = WorkMode.REMOTE if remote else work_mode_from_label(place)
        scope = geo.parse_label(place) if mode is WorkMode.REMOTE else None
        tags = [t for t in job.get("tags") or [] if isinstance(t, str)]
        # Free text: "Atlanta, Georgia" must not become the country Georgia.
        country = single_country(geo.parse_label(place.rpartition(",")[2])) if place else None
        return JobCandidate(
            external_id=_external_id(listing),
            title=single_line(job.get("title")) or "",
            company_name=single_line(job.get("company"), 240),
            description=html_to_text(job.get("description")),
            location_text=place,
            country_code=country,
            work_mode=mode,
            remote_scope=scope.scope if scope else None,
            eligible_countries=scope.countries if scope else (),
            eligible_regions=scope.regions if scope else (),
            published_at=_any_date(job.get("postedAt")),
            original_url=url,
            source_metadata={
                "provider": "web3career",
                "tags": tags[:15],
                # Free text without a fixed currency or period.
                "stated_salary": single_line(job.get("salary"), 120),
                "provenance": provenance(
                    external_id="id",
                    title="title",
                    company_name="company",
                    description="description (HTML converted to text)",
                    location_text="location",
                    country_code="last part of location, when it is a country",
                    work_mode="remote, or the location's own wording",
                    remote_eligibility="location, only when it names countries or regions",
                    published_at="postedAt, when it carries a time zone",
                    original_url="apply_url, unchanged (required by the API terms)",
                ),
            },
        )


def _any_date(value: Any) -> datetime | None:
    """The API says its date format varies; an unreadable date is left out."""
    for parse in (parse_timestamp, parse_http_date):
        try:
            return parse(value, field_name="postedAt")
        except CandidateRejected:
            continue
    return None


# -- USAJOBS -----------------------------------------------------------------

USAJOBS_HOST = "data.usajobs.gov"
USAJOBS_PAGE_HOST = "www.usajobs.gov"
USAJOBS_URL = f"https://{USAJOBS_HOST}/api/Search"
USAJOBS_PAGE_SIZE = 100
USAJOBS_PAGES = 5
_USAJOBS_PERIODS = {"PA": "year", "PH": "hour", "PD": "day", "PM": "month", "PW": "week"}

USAJOBS = ConnectorDescriptor(
    provider_family="usajobs",
    source_key="usajobs",
    display_name="USAJOBS",
    kind=SourceKind.LIVE,
    authorization_status=_PENDING,
    policy=SourcePolicy(
        provider="USAJOBS Search API (US Office of Personnel Management)",
        access_method="JSON API, GET /api/Search, free key and registered e-mail address",
        terms_url="https://developer.usajobs.gov/guides/terms-of-service",
        attribution_required=True,
        attribution_text="USAJOBS",
        attribution_url="https://www.usajobs.gov",
        retention_policy="Each announcement states its closing date",
        commercial_use="Public data under an open licence; no seal, no implied affiliation",
        geographic_coverage="United States federal jobs; SCREED reads remote ones",
        rate_limit_notes="At most 5 requests a run, every 12 hours",
        review_reference="docs/SOURCES.md#usajobs",
        terms_reviewed_on="2026-12-24",
        # Not a complete list, so absence never closes a job.
        close_when_unseen=False,
        feed_window_days=60,
    ),
    base_url=USAJOBS_URL,
    rate_limit_per_minute=10,
    urls_identify_jobs=True,
    min_run_interval_seconds=12 * 3600,
    max_requests_per_run=12,
)


class UsaJobsConnector(SourceConnector):
    def __init__(self, descriptor: ConnectorDescriptor, client: ClientFactory) -> None:
        self.descriptor = descriptor
        self._client = client

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        page = int(cursor) if cursor and cursor.isdecimal() else 1
        params = {
            "RemoteIndicator": "True",
            "WhoMayApply": "public",
            "Fields": "Full",
            "ResultsPerPage": USAJOBS_PAGE_SIZE,
            "Page": page,
        }
        with self._client() as client:
            body = require_dict(client.get_json(USAJOBS_URL, params), "search response")
        items = require_list(
            require_dict(body.get("SearchResult"), "SearchResult").get("SearchResultItems"),
            "SearchResultItems",
        )
        more = len(items) >= USAJOBS_PAGE_SIZE and page < USAJOBS_PAGES
        return SourcePage(
            listings=raw_listings(items, "MatchedObjectId"),
            next_cursor=str(page + 1) if more else None,
        )

    def normalize(self, listing: RawListing) -> JobCandidate:
        job = _part(listing.payload.get("MatchedObjectDescriptor"))
        details = _part(_part(job.get("UserArea")).get("Details"))
        apply = job.get("ApplyURI")
        url = own_page(
            apply[0] if isinstance(apply, list) and apply else job.get("PositionURI"),
            USAJOBS_PAGE_HOST,
        )
        pay = _part(next(iter(job.get("PositionRemuneration") or []), None))
        period = _USAJOBS_PERIODS.get(str(pay.get("RateIntervalCode")))
        low = amount(pay.get("MinimumRange"), field_name="MinimumRange") if period else None
        high = amount(pay.get("MaximumRange"), field_name="MaximumRange") if period else None
        schedule = _part(next(iter(job.get("PositionSchedule") or []), None))
        return JobCandidate(
            external_id=_external_id(listing),
            title=single_line(job.get("PositionTitle")) or "",
            company_name=single_line(job.get("OrganizationName"), 240),
            description="\n\n".join(
                text
                for text in (
                    _joined(details.get("JobSummary")),
                    _joined(details.get("MajorDuties")),
                    _joined(job.get("QualificationSummary")),
                )
                if text
            )
            or None,
            location_text="Remote, United States",
            country_code="US",
            work_mode=WorkMode.REMOTE,
            remote_scope=geo.COUNTRIES,
            eligible_countries=("US",),
            employment_type=employment_type(schedule.get("Name")),
            salary_min=low,
            salary_max=high,
            salary_currency="USD" if low or high else None,
            salary_period=period if low or high else None,
            published_at=_utc(job.get("PublicationStartDate"), "PublicationStartDate"),
            closes_at=_utc(job.get("ApplicationCloseDate"), "ApplicationCloseDate"),
            original_url=url,
            source_metadata={
                "provider": "usajobs",
                "who_may_apply": single_line(_part(details.get("WhoMayApply")).get("Name"), 160),
                "department": single_line(job.get("DepartmentName"), 160),
                "provenance": provenance(
                    external_id="MatchedObjectId",
                    title="PositionTitle",
                    company_name="OrganizationName",
                    description="JobSummary, MajorDuties and QualificationSummary",
                    remote_eligibility="search for remote jobs open to the US public",
                    salary="PositionRemuneration (US dollars)",
                    published_at="PublicationStartDate",
                    closes_at="ApplicationCloseDate",
                    original_url="ApplyURI (the official announcement)",
                ),
            },
        )


def _part(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _joined(value: Any) -> str | None:
    """A text field that the API sends as one text or as a list of texts."""
    parts = value if isinstance(value, list) else [value]
    return "\n".join(filter(None, (html_to_text(p) for p in parts))) or None


def open_board_connectors(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> list[Registration]:
    def client(host: str) -> ClientFactory:
        return default_client_factory(settings, frozenset({host}), transport=transport)

    countries = tuple(code.upper() for code in settings.himalayas_countries)
    token = settings.web3career_api_token
    key, email = settings.usajobs_api_key, settings.usajobs_email

    def usajobs_client() -> HttpJsonClient:
        assert key is not None and email is not None
        return HttpJsonClient(
            timeout_seconds=settings.ingestion_http_timeout_seconds,
            max_response_bytes=settings.ingestion_http_max_response_bytes,
            transport=transport,
            allowed_hosts=frozenset({USAJOBS_HOST}),
            # The API identifies its user by the registered address in User-Agent.
            headers={
                "User-Agent": email.get_secret_value(),
                "Authorization-Key": key.get_secret_value(),
            },
        )

    return [
        register(RFJ, lambda d: RemoteFirstJobsConnector(d, countries, client(RFJ_HOST))),
        register(RWFA, lambda d: RealWorkFromAnywhereConnector(d, client(RWFA_HOST))),
        register(
            WEB3,
            lambda d: Web3CareerConnector(
                d, token.get_secret_value() if token else "", client(WEB3_HOST)
            ),
            credentials=token is not None,
        ),
        register(
            USAJOBS,
            lambda d: UsaJobsConnector(d, usajobs_client),
            credentials=key is not None and email is not None,
        ),
    ]

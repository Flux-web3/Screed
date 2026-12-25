"""African job boards that publish feeds: MyJobMag and Hot Nigerian Jobs.

* **MyJobMag** — ``GET /aggregate_feed.xml`` on each country's site (Nigeria,
  Kenya, Ghana, South Africa): the 100 newest jobs with full text.
* **Hot Nigerian Jobs** — ``GET /feed/rss.xml``: about 280 recent posts with a
  short summary each.

Both stay ``pending_review``. Neither publisher has said that another job board
may store and show the jobs (docs/SOURCE_PERMISSIONS.md), so the connectors are
ready but do not run.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import httpx

from screed_api import geo
from screed_api.config import Settings
from screed_api.ingestion.connectors.common import (
    ClientFactory,
    Registration,
    default_client_factory,
    employment_type,
    html_to_text,
    own_page,
    parse_http_date,
    provenance,
    raw_listings,
    register,
    single_line,
    xml_items,
)
from screed_api.ingestion.contracts import (
    AuthorizationStatus,
    CandidateRejected,
    ConnectorDescriptor,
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

#: Country → site. Each was checked to serve the same feed on 2026-12-24.
MYJOBMAG_SITES = {
    "NG": "www.myjobmag.com",
    "KE": "www.myjobmag.co.ke",
    "GH": "www.myjobmagghana.com",
    "ZA": "www.myjobmag.co.za",
}
_MODES = {"onsite": WorkMode.ON_SITE, "hybrid": WorkMode.HYBRID, "remote": WorkMode.REMOTE}

#: The Ghana feed still carries adverts from 2023 without a closing date, which the site
#: itself shows as expired (49 of 54 on 2026-12-25; the two still open were 8 weeks old).
MYJOBMAG_UNDATED_DAYS = 90


def _myjobmag(country: str, host: str) -> ConnectorDescriptor:
    return ConnectorDescriptor(
        provider_family="myjobmag",
        source_key=f"myjobmag-{country.lower()}",
        display_name=f"MyJobMag ({geo.country_name(country)})",
        kind=SourceKind.LIVE,
        authorization_status=AuthorizationStatus.PENDING_REVIEW,
        policy=SourcePolicy(
            provider="MyJobMag aggregate feed",
            access_method="Public XML feed, GET /aggregate_feed.xml, no key",
            terms_url="https://www.myjobmag.com/terms-of-use",
            attribution_required=True,
            attribution_text="MyJobMag",
            attribution_url=f"https://{host}",
            retention_policy="Not stated; some jobs state a closing date",
            commercial_use="Not confirmed: the terms only mention passing on job alerts",
            geographic_coverage=geo.country_name(country),
            rate_limit_notes="No limit published; one request a run, at most every 3 hours",
            review_reference="docs/SOURCES.md#myjobmag",
            terms_reviewed_on="2026-12-24",
            # Not a complete list, so absence never closes a job.
            close_when_unseen=False,
            # The newest 100: a job that says when it ends stays in the search until then.
            feed_window_days=7,
        ),
        base_url=f"https://{host}/aggregate_feed.xml",
        rate_limit_per_minute=5,
        urls_identify_jobs=True,
        min_run_interval_seconds=3 * 3600,
        max_requests_per_run=4,
    )


class MyJobMagConnector(SourceConnector):
    def __init__(
        self, descriptor: ConnectorDescriptor, country: str, host: str, client: ClientFactory
    ) -> None:
        self.descriptor = descriptor
        self._country = country
        self._host = host
        self._client = client

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        with self._client() as client:
            root = client.get_xml(str(self.descriptor.base_url))
        items = xml_items(root, "item")
        for item in items:  # contact persons are never read
            for name in [n for n in item if n.startswith("contact_")]:
                del item[name]
        return SourcePage(listings=raw_listings(items, "id"))

    def normalize(self, listing: RawListing) -> JobCandidate:
        item = listing.payload
        if listing.external_id is None:
            raise CandidateRejected(RejectionReason.INVALID_EXTERNAL_ID, "id is missing")
        url = own_page(item.get("link"), self._host)
        # "Full Time , Remote"
        labels = [p.strip().casefold() for p in str(item.get("working_hours") or "").split(",")]
        modes = [_MODES[p] for p in labels if p in _MODES]
        mode = modes[0] if len(modes) == 1 else None
        kinds = {k for k in (employment_type(p) for p in labels) if k}
        place = single_line(item.get("location"), 160)
        country = geo.country_name(self._country)
        if place is None or place.casefold() in ("all", country.casefold()):
            place = country
        else:
            place = f"{place}, {country}"
        # No zone is given; the site's other feed labels the same times GMT.
        closes = parse_http_date(_gmt(item.get("expiryDate")), field_name="expiryDate")
        published = parse_http_date(_gmt(item.get("pubDate")), field_name="pubDate")
        oldest = datetime.now(UTC) - timedelta(days=MYJOBMAG_UNDATED_DAYS)
        if closes is None and published is not None and published < oldest:
            raise CandidateRejected(
                RejectionReason.INVALID_RECORD, "old advert without a closing date"
            )
        return JobCandidate(
            external_id=listing.external_id,
            title=single_line(item.get("position") or item.get("title")) or "",
            company_name=single_line(item.get("company"), 240),
            description="\n\n".join(
                filter(
                    None,
                    (html_to_text(item.get("introduction")), html_to_text(item.get("description"))),
                )
            )
            or None,
            location_text=place,
            country_code=self._country,
            work_mode=mode,
            # The feed does not say whether a remote job is open outside the country.
            remote_scope=geo.UNSPECIFIED if mode is WorkMode.REMOTE else None,
            employment_type=kinds.pop() if len(kinds) == 1 else None,
            published_at=published,
            # Midnight at the start of the last day: the job is open until that day ends.
            closes_at=closes + timedelta(days=1) if closes else None,
            original_url=url,
            source_metadata={
                "provider": "myjobmag",
                "experience": single_line(item.get("experience"), 80),
                "education": single_line(item.get("studies"), 160),
                "industry": single_line(item.get("industry"), 160),
                "stated_salary": single_line(item.get("salary"), 160),
                "provenance": provenance(
                    external_id="id",
                    title="position",
                    company_name="company",
                    description="introduction and description",
                    location_text="location and the site's country",
                    country_code="the MyJobMag site the feed belongs to",
                    work_mode="working_hours",
                    employment_type="working_hours",
                    published_at="pubDate (GMT)",
                    closes_at="end of expiryDate (GMT)",
                    original_url="link, unchanged",
                ),
            },
        )


def _gmt(value: str | None) -> str | None:
    return f"{value.strip()} GMT" if value and value.strip() else None


HNJ_HOST = "www.hotnigerianjobs.com"
HNJ_URL = f"https://{HNJ_HOST}/feed/rss.xml"
_SEVERAL = re.compile(r"\(\s*\d+\s+(?:positions|openings|vacancies)\s*\)", re.IGNORECASE)

HNJ = ConnectorDescriptor(
    provider_family="hotnigerianjobs",
    source_key="hotnigerianjobs",
    display_name="Hot Nigerian Jobs",
    kind=SourceKind.LIVE,
    authorization_status=AuthorizationStatus.PENDING_REVIEW,
    policy=SourcePolicy(
        provider="Hot Nigerian Jobs RSS feed",
        access_method="Public RSS feed, GET /feed/rss.xml, no key",
        terms_url=None,
        attribution_required=True,
        attribution_text="Hot Nigerian Jobs",
        attribution_url=f"https://{HNJ_HOST}",
        retention_policy="Not stated",
        commercial_use="Not confirmed: no terms page was found",
        geographic_coverage="Nigeria",
        rate_limit_notes="No limit published; one request a run, at most every 3 hours",
        review_reference="docs/SOURCES.md#hot-nigerian-jobs",
        terms_reviewed_on="2026-12-24",
        # Not a complete list, so absence never closes a job.
        close_when_unseen=False,
    ),
    base_url=HNJ_URL,
    rate_limit_per_minute=5,
    urls_identify_jobs=True,
    min_run_interval_seconds=3 * 3600,
    max_requests_per_run=4,
)


class HotNigerianJobsConnector(SourceConnector):
    def __init__(self, descriptor: ConnectorDescriptor, client: ClientFactory) -> None:
        self.descriptor = descriptor
        self._client = client

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        with self._client() as client:
            root = client.get_xml(HNJ_URL)
        return SourcePage(listings=raw_listings(xml_items(root, "item"), "guid"))

    def normalize(self, listing: RawListing) -> JobCandidate:
        item = listing.payload
        if listing.external_id is None:
            raise CandidateRejected(RejectionReason.INVALID_EXTERNAL_ID, "guid is missing")
        url = own_page(item.get("link"), HNJ_HOST)
        headline = single_line(item.get("title")) or ""
        title, _, company = headline.rpartition(" at ")
        # An announcement of several jobs, or one whose employer is not named, is not
        # one vacancy that a candidate could be matched with.
        if _SEVERAL.search(headline) or not title:
            raise CandidateRejected(
                RejectionReason.INVALID_RECORD, "announcement, not a single vacancy"
            )
        return JobCandidate(
            external_id=listing.external_id,
            title=title,
            company_name=company,
            description=html_to_text(item.get("description")),
            location_text="Nigeria",
            country_code="NG",
            published_at=parse_http_date(item.get("pubDate"), field_name="pubDate"),
            original_url=url,
            source_metadata={
                "provider": "hotnigerianjobs",
                "summary_only": True,
                "provenance": provenance(
                    external_id="guid",
                    title="title (before the last ' at ')",
                    company_name="title (after the last ' at ')",
                    description="description (a summary)",
                    country_code="the board lists jobs in Nigeria",
                    published_at="pubDate",
                    original_url="link, unchanged",
                ),
            },
        )


def african_board_connectors(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> list[Registration]:
    def client(host: str) -> ClientFactory:
        return default_client_factory(settings, frozenset({host}), transport=transport)

    return [
        register(
            _myjobmag(country, host),
            lambda d, c=country, h=host: MyJobMagConnector(d, c, h, client(h)),
        )
        for country, host in MYJOBMAG_SITES.items()
    ] + [register(HNJ, lambda d: HotNigerianJobsConnector(d, client(HNJ_HOST)))]

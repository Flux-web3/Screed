"""We Work Remotely: ``GET https://weworkremotely.com/remote-jobs.rss``.

The feed holds the newest jobs of each category in one RSS document. SCREED links to
the board's own page and credits the board. The source stays ``pending_review`` until
the board confirms that a job board may show the feed (``docs/SOURCES.md``).
"""

from __future__ import annotations

import re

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
    single_country,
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

WWR_HOST = "weworkremotely.com"
WWR_URL = f"https://{WWR_HOST}/remote-jobs.rss"
_ONLY = re.compile(r"\s+only$", re.IGNORECASE)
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
    # Only the newest jobs of each category.
    close_when_unseen=False,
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
        return SourcePage(listings=raw_listings(items, "guid"))

    def normalize(self, listing: RawListing) -> JobCandidate:
        item = listing.payload
        url = own_page(item.get("link"), WWR_HOST)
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
            country_code=single_country(eligibility),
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


def weworkremotely_connectors(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> list[Registration]:
    client = default_client_factory(settings, frozenset({WWR_HOST}), transport=transport)
    return [register(WWR, lambda d: WeWorkRemotelyConnector(d, client))]

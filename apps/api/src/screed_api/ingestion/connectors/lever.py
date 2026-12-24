"""Lever Postings API connector (one source per employer site).

Official reference: https://github.com/lever/postings-api (reviewed
2026-12-19). ``GET https://api.lever.co/v0/postings/{site}?mode=json&skip=N
&limit=M`` (EU accounts: ``api.eu.lever.co``) lists an employer's published
postings; no key is needed to read. Pages are requested until one returns
fewer than ``limit`` postings, so a run that succeeds has seen the complete
set (full snapshot). The README states that the API "is designed to help you
create a job site" and does not address third-party use, so each site needs
the employer's permission before approval (docs/SOURCES.md).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx

from screed_api.config import EmployerBoard, Settings
from screed_api.ingestion.approvals import authorization_for, employer_boards
from screed_api.ingestion.connectors.common import (
    ClientFactory,
    amount,
    default_client_factory,
    employment_type,
    html_to_text,
    provenance,
    require_list,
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

HOSTS = {"global": "api.lever.co", "eu": "api.eu.lever.co"}
PAGE_SIZE = 100
_CURSOR = "skip:"

LEVER_POLICY = SourcePolicy(
    provider="Lever Postings API (employer-published job site)",
    access_method="Public JSON API, GET /v0/postings/{site}?mode=json&skip&limit, no key",
    terms_url="https://github.com/lever/postings-api",
    attribution_required=False,
    retention_policy=(
        "Not stated by Lever. SCREED keeps listings while the site publishes them and closes "
        "them after they disappear from complete snapshots."
    ),
    commercial_use=(
        "Not addressed for third parties ('designed to help you create a job site'); requires "
        "the employer's permission per site (owner decision)."
    ),
    geographic_coverage="Whatever the employer posts; determined per site",
    rate_limit_notes="No published limit for reads; SCREED caps at 30 requests/min per site.",
    store_raw_payload=False,
    review_reference="docs/SOURCES.md#lever-postings-api",
    structured_data_allowed=False,
    terms_reviewed_on="2026-12-19",
)

_WORKPLACE = {"remote": WorkMode.REMOTE, "hybrid": WorkMode.HYBRID, "on-site": WorkMode.ON_SITE}
_INTERVAL = {
    "per-year-salary": "year",
    "per-month-salary": "month",
    "per-week-salary": "week",
    "per-day-wage": "day",
    "per-hour-wage": "hour",
}


def source_key(site: EmployerBoard) -> str:
    return f"lever-{site.token}"


def descriptor_for(site: EmployerBoard) -> ConnectorDescriptor:
    key = source_key(site)
    return ConnectorDescriptor(
        provider_family="lever",
        source_key=key,
        display_name=f"{site.company} (Lever)",
        kind=SourceKind.LIVE,
        authorization_status=authorization_for(key),
        policy=LEVER_POLICY,
        base_url=f"https://{HOSTS[site.region]}/v0/postings/{site.token}",
        rate_limit_per_minute=30,
        urls_identify_jobs=True,
        full_snapshot=True,
    )


class LeverConnector(SourceConnector):
    def __init__(
        self,
        descriptor: ConnectorDescriptor,
        site: EmployerBoard,
        client: ClientFactory,
        *,
        page_size: int = PAGE_SIZE,
    ) -> None:
        self.descriptor = descriptor
        self.site = site
        self._client = client
        self.page_size = page_size

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        skip = _decode(cursor)
        limit = min(self.page_size, context.max_items_per_page)
        url = f"https://{HOSTS[self.site.region]}/v0/postings/{self.site.token}"
        with self._client() as client:
            postings = require_list(
                client.get_json(url, {"mode": "json", "skip": skip, "limit": limit}), "postings"
            )
        listings = [
            RawListing(payload=p, external_id=_id(p.get("id")))
            if isinstance(p, dict)
            else RawListing(payload={"_invalid": repr(p)[:200]})
            for p in postings
        ]
        # Fewer than a full page means the end of the list.
        next_cursor = f"{_CURSOR}{skip + len(postings)}" if len(postings) >= limit else None
        return SourcePage(listings=listings, next_cursor=next_cursor)

    def normalize(self, listing: RawListing) -> JobCandidate:
        posting = listing.payload
        url = posting.get("hostedUrl")
        if not isinstance(url, str):
            raise CandidateRejected(RejectionReason.INVALID_URL, "hostedUrl is missing")
        if listing.external_id is None:
            raise CandidateRejected(RejectionReason.INVALID_EXTERNAL_ID, "id is missing")
        categories = (
            posting.get("categories") if isinstance(posting.get("categories"), dict) else {}
        )
        location = (
            categories.get("location") if isinstance(categories.get("location"), str) else None
        )
        commitment = categories.get("commitment")
        work_mode = _WORKPLACE.get(posting.get("workplaceType"))  # "unspecified" -> unknown
        salary = posting.get("salaryRange") if isinstance(posting.get("salaryRange"), dict) else {}
        salary_min = amount(salary.get("min"), field_name="salaryRange.min")
        salary_max = amount(salary.get("max"), field_name="salaryRange.max")
        currency = salary.get("currency") if (salary_min or salary_max) else None
        period = _INTERVAL.get(salary.get("interval")) if currency else None
        fields = {
            "external_id": "id",
            "title": "text",
            "company_name": "site configuration (employer)",
            "original_url": "hostedUrl",
            "description": "descriptionPlain + lists + additionalPlain",
        }
        if location:
            fields["location_text"] = "categories.location"
        if posting.get("country"):
            fields["country_code"] = "country"
        if work_mode is not None:
            fields["work_mode"] = "workplaceType"
        etype = employment_type(commitment)
        if etype:
            fields["employment_type"] = "categories.commitment"
        if currency:
            fields["salary"] = "salaryRange"
        return JobCandidate(
            external_id=listing.external_id,
            title=posting.get("text") or "",
            company_name=self.site.company,
            description=_description(posting),
            location_text=location,
            country_code=posting.get("country") or None,
            work_mode=work_mode,
            employment_type=etype,
            salary_min=salary_min if currency else None,
            salary_max=salary_max if currency else None,
            salary_currency=currency,
            salary_period=period,
            original_url=url,
            source_metadata={
                "provider": "lever",
                "site": self.site.token,
                "apply_url": posting.get("applyUrl")
                if isinstance(posting.get("applyUrl"), str)
                else None,
                "commitment": commitment if isinstance(commitment, str) else None,
                "team": categories.get("team") if isinstance(categories.get("team"), str) else None,
                "department": categories.get("department")
                if isinstance(categories.get("department"), str)
                else None,
                "all_locations": [
                    loc for loc in categories.get("allLocations") or [] if isinstance(loc, str)
                ][:20],
                "workplace_type": posting.get("workplaceType")
                if isinstance(posting.get("workplaceType"), str)
                else None,
                "created_at_ms": posting.get("createdAt")
                if isinstance(posting.get("createdAt"), int)
                else None,
                "provenance": provenance(**fields),
            },
        )


def _description(posting: dict[str, Any]) -> str | None:
    parts: list[str] = []
    for key in ("descriptionPlain", "openingPlain"):
        if isinstance(posting.get(key), str) and posting[key].strip():
            parts.append(posting[key].strip())
            break
    for section in posting.get("lists") or []:
        if not isinstance(section, dict):
            continue
        heading = html_to_text(section.get("text"))
        body = html_to_text(section.get("content"))
        if heading or body:
            parts.append("\n".join(p for p in (heading, body) if p))
    if isinstance(posting.get("additionalPlain"), str) and posting["additionalPlain"].strip():
        parts.append(posting["additionalPlain"].strip())
    return "\n\n".join(parts)[:100_000] or None


def _id(value: Any) -> str | None:
    return value.strip()[:300] if isinstance(value, str) and value.strip() else None


def _decode(cursor: str | None) -> int:
    if cursor is None:
        return 0
    if not cursor.startswith(_CURSOR) or not cursor[len(_CURSOR) :].isdigit():
        raise ConnectorError("invalid_cursor", "unrecognised Lever cursor", retryable=False)
    return int(cursor[len(_CURSOR) :])


def lever_connectors(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> list[tuple[ConnectorDescriptor, Callable[[], SourceConnector]]]:
    result: list[tuple[ConnectorDescriptor, Callable[[], SourceConnector]]] = []
    for site in employer_boards("lever", settings.ingestion_lever_sites):
        client = default_client_factory(
            settings, frozenset({HOSTS[site.region]}), transport=transport
        )
        descriptor = descriptor_for(site)
        result.append((descriptor, lambda d=descriptor, s=site, c=client: LeverConnector(d, s, c)))
    return result

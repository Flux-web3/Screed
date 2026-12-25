"""Greenhouse Job Board API connector (one source per employer board).

Official reference: https://docs.greenhouse.io/job-board.html (reviewed
2026-12-19). ``GET https://boards-api.greenhouse.io/v1/boards/{token}/jobs
?content=true`` returns *all* of a board's published job posts in one
response (no pagination, no authentication). Because every successful
response is the complete board, the source is a full snapshot: listings
absent from a successful run start the stale/closed lifecycle. A failed or
partial run never does.

Terms: the API page states no usage terms for third parties; Greenhouse's
Master Subscription Agreement binds its customers (the employers). Each board
therefore needs the employer's permission before approval (docs/SOURCES.md).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import httpx

from screed_api import geo
from screed_api.config import EmployerBoard, Settings
from screed_api.ingestion.approvals import authorization_for, employer_boards
from screed_api.ingestion.connectors.common import (
    ClientFactory,
    default_client_factory,
    html_to_text,
    parse_timestamp,
    provenance,
    require_dict,
    require_list,
    single_country,
    single_line,
    work_mode_from_label,
)
from screed_api.ingestion.contracts import (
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

API_HOST = "boards-api.greenhouse.io"
BASE_URL = f"https://{API_HOST}/v1/boards"

GREENHOUSE_POLICY = SourcePolicy(
    provider="Greenhouse Job Board API (employer-published board)",
    access_method="Public JSON API, GET /v1/boards/{token}/jobs?content=true, no key",
    terms_url="https://docs.greenhouse.io/job-board.html",
    attribution_required=False,
    retention_policy=(
        "Not stated by Greenhouse. SCREED keeps listings while the board publishes them and "
        "closes them after they disappear from complete snapshots."
    ),
    commercial_use=(
        "Not addressed for third parties; requires the employer's permission per board "
        "(owner decision)."
    ),
    geographic_coverage="Whatever the employer posts; determined per board",
    rate_limit_notes=(
        "No published numeric limit ('Requests may be rate limited'). One request per board "
        "per run; SCREED caps at 30/min."
    ),
    store_raw_payload=False,
    review_reference="docs/SOURCES.md#greenhouse-job-board-api",
    structured_data_allowed=False,
    terms_reviewed_on="2026-12-19",
)


def source_key(board: EmployerBoard) -> str:
    return f"greenhouse-{board.token}"


def descriptor_for(board: EmployerBoard) -> ConnectorDescriptor:
    key = source_key(board)
    return ConnectorDescriptor(
        provider_family="greenhouse",
        source_key=key,
        display_name=f"{board.company} (Greenhouse)",
        kind=SourceKind.LIVE,
        authorization_status=authorization_for(key),
        policy=GREENHOUSE_POLICY,
        base_url=f"{BASE_URL}/{board.token}",
        rate_limit_per_minute=30,
        urls_identify_jobs=True,
        full_snapshot=True,
    )


#: Employers' words for working from home, in the location's own label.
_AT_HOME = re.compile(
    r"\bremote(?:\s+locations?)?\b|\bhome[ -]based\b|^\s*distributed\s*$", re.IGNORECASE
)
#: "Hybrid", "In-Office": how people work, not where.
_ONLY_MODE = re.compile(
    r"\s*(?:(?:hybrid|remote|distributed|in-office|on-?site)\s*(?:;\s*|$))+", re.IGNORECASE
)


def _who_may_apply(label: str) -> geo.Eligibility | None:
    """Who a remote label is open to: "Home based - EMEA", "Remote Sweden", "Canada (Remote)".

    ``None`` when no part says remote. Office parts beside a remote one add nothing. One
    remote part that is not understood leaves the whole label unspecified."""
    homes = [part for part in label.split(";") if _AT_HOME.search(part)]
    if not homes:
        return None
    countries: set[str] = set()
    regions: set[str] = set()
    for home in homes:
        rest = _AT_HOME.sub(" ", home).replace("(", " ").replace(")", " ").strip(" ,:.-–—")
        if rest.casefold() in ("global", "worldwide", "anywhere"):
            return geo.Eligibility(geo.WORLDWIDE)
        if rest.casefold() == "americas":
            regions |= {"latam", "north_america"}
            continue
        names = [n.strip() for n in re.split(r",|\band\b", rest) if n.strip()]
        found = geo.country_list(names)
        if found.scope == geo.UNSPECIFIED:
            found = geo.parse_label(rest)
        if found.scope == geo.UNSPECIFIED and (country := geo.country_of_place(rest)):
            found = geo.Eligibility(geo.COUNTRIES, (country,))
        if found.scope == geo.UNSPECIFIED:
            return found
        countries |= set(found.countries)
        regions |= set(found.regions)
    return geo.Eligibility(
        geo.REGIONS if regions else geo.COUNTRIES, tuple(sorted(countries)), tuple(sorted(regions))
    )


def _office_places(offices: Any) -> str | None:
    """ "Dublin, Ireland; London, United Kingdom": the addresses of the job's offices."""
    places = [
        single_line(office.get("location"), 160)
        for office in (offices if isinstance(offices, list) else [])
        if isinstance(office, dict)
    ]
    return "; ".join(dict.fromkeys(p for p in places if p))[:500] or None


class GreenhouseConnector(SourceConnector):
    def __init__(
        self, descriptor: ConnectorDescriptor, board: EmployerBoard, client: ClientFactory
    ) -> None:
        self.descriptor = descriptor
        self.board = board
        self._client = client
        self._jobs: list[Any] = []

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        """Greenhouse answers with the whole board; the cursor walks through that one answer."""
        start = int(cursor or 0)
        if not start:
            with self._client() as client:
                body = require_dict(
                    client.get_json(f"{BASE_URL}/{self.board.token}/jobs", {"content": "true"}),
                    "board response",
                )
            self._jobs = require_list(body.get("jobs"), "jobs")
        end = start + context.max_items_per_page
        jobs = self._jobs[start:end]
        following = str(end) if end < len(self._jobs) else None
        listings = []
        for job in jobs:
            if not isinstance(job, dict):
                listings.append(RawListing(payload={"_invalid": repr(job)[:200]}))
                continue
            listings.append(RawListing(payload=job, external_id=_text_id(job.get("id"))))
        return SourcePage(listings=listings, next_cursor=following)

    def normalize(self, listing: RawListing) -> JobCandidate:
        job = listing.payload
        url = job.get("absolute_url")
        if not isinstance(url, str):
            raise CandidateRejected(RejectionReason.INVALID_URL, "absolute_url is missing")
        if listing.external_id is None:
            raise CandidateRejected(RejectionReason.INVALID_EXTERNAL_ID, "id is missing")
        location = job.get("location") if isinstance(job.get("location"), dict) else {}
        location_name = location.get("name") if isinstance(location.get("name"), str) else None
        published = parse_timestamp(job.get("first_published"), field_name="first_published")
        updated = parse_timestamp(job.get("updated_at"), field_name="updated_at")
        fields = {
            "external_id": "id",
            "title": "title",
            "company_name": "board configuration (employer)",
            "original_url": "absolute_url",
        }
        if job.get("content"):
            fields["description"] = "content (HTML, unescaped and converted to text)"
        if location_name:
            fields["location_text"] = "location.name"
        work_mode = work_mode_from_label(location_name)
        eligibility = None
        if location_name and work_mode is not WorkMode.HYBRID:
            eligibility = _who_may_apply(location_name)
            if eligibility is not None:
                work_mode = WorkMode.REMOTE
        if work_mode is not None:
            fields["work_mode"] = "location.name (explicit remote, home-based or hybrid)"
        if eligibility is not None:
            country = single_country(eligibility)
        else:
            country = geo.country_of_place(location_name)
        if country is not None:
            fields["country_code"] = "location.name (names the country or a town in it)"
        elif eligibility is None and location_name:
            # "Hybrid" or "Dublin": the offices say where that is.
            offices = _office_places(job.get("offices"))
            if offices and _ONLY_MODE.fullmatch(location_name):
                location_name = offices
                fields["location_text"] = "offices.location"
                country = geo.country_of_place(offices)
            elif offices and location_name.casefold() in offices.casefold():
                country = geo.country_of_place(offices)
            if country is not None:
                fields["country_code"] = "offices.location"
        if published is not None:
            fields["published_at"] = "first_published"
        return JobCandidate(
            external_id=listing.external_id,
            title=job.get("title") or "",
            company_name=self.board.company,
            description=html_to_text(job.get("content"), unescape_first=True),
            location_text=location_name,
            country_code=country,
            work_mode=work_mode,
            # "Remote, Nigeria" says who may apply; "Remote" alone does not.
            remote_scope=eligibility.scope if eligibility else None,
            eligible_countries=eligibility.countries if eligibility else (),
            eligible_regions=eligibility.regions if eligibility else (),
            published_at=published,
            original_url=url,
            source_metadata={
                "provider": "greenhouse",
                "board_token": self.board.token,
                "internal_job_id": _text_id(job.get("internal_job_id")),
                "requisition_id": _short(job.get("requisition_id")),
                "updated_at": updated.isoformat() if updated else None,
                "departments": _names(job.get("departments")),
                "offices": _names(job.get("offices")),
                "language": _short(job.get("language")),
                "provenance": provenance(**fields),
            },
        )


def _text_id(value: Any) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | str) and str(value).strip():
        return str(value).strip()[:300]
    return None


def _short(value: Any, limit: int = 120) -> str | None:
    return str(value)[:limit] if isinstance(value, str | int) and str(value) else None


def _names(items: Any) -> list[str]:
    if not isinstance(items, list):
        return []
    return [
        item["name"][:160]
        for item in items
        if isinstance(item, dict) and isinstance(item.get("name"), str)
    ][:20]


def greenhouse_connectors(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> list[tuple[ConnectorDescriptor, Callable[[], SourceConnector]]]:
    client = default_client_factory(settings, frozenset({API_HOST}), transport=transport)
    result: list[tuple[ConnectorDescriptor, Callable[[], SourceConnector]]] = []
    for board in employer_boards("greenhouse", settings.ingestion_greenhouse_boards):
        descriptor = descriptor_for(board)
        result.append((descriptor, lambda d=descriptor, b=board: GreenhouseConnector(d, b, client)))
    return result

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


class GreenhouseConnector(SourceConnector):
    def __init__(
        self, descriptor: ConnectorDescriptor, board: EmployerBoard, client: ClientFactory
    ) -> None:
        self.descriptor = descriptor
        self.board = board
        self._client = client

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        with self._client() as client:
            body = require_dict(
                client.get_json(f"{BASE_URL}/{self.board.token}/jobs", {"content": "true"}),
                "board response",
            )
        jobs = require_list(body.get("jobs"), "jobs")
        listings = []
        for job in jobs:
            if not isinstance(job, dict):
                listings.append(RawListing(payload={"_invalid": repr(job)[:200]}))
                continue
            listings.append(RawListing(payload=job, external_id=_text_id(job.get("id"))))
        return SourcePage(listings=listings, next_cursor=None)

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
        if work_mode is not None:
            fields["work_mode"] = "location.name (explicit 'Remote'/'Hybrid')"
        country = geo.country_of_place(location_name)
        if country is not None:
            fields["country_code"] = "location.name (names the country or a town in it)"
        remote = work_mode is WorkMode.REMOTE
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
            remote_scope=(geo.COUNTRIES if country else geo.UNSPECIFIED) if remote else None,
            eligible_countries=(country,) if remote and country else (),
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

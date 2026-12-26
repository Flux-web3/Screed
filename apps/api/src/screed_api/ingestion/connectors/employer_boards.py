"""Ashby and Recruitee public job boards (one source per employer board).

* **Ashby** — ``GET https://api.ashbyhq.com/posting-api/job-board/{name}
  ?includeCompensation=true`` returns every published posting in one response.
* **Recruitee** — ``GET https://{company}.recruitee.com/api/offers/`` returns
  every published offer in one response.

Both are full snapshots, like Greenhouse. Neither provider's documentation
grants third parties a right to republish an employer's postings, so each board
stays ``pending_review`` until that employer agrees (``docs/SOURCES.md``).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

from screed_api import geo
from screed_api.config import EmployerBoard, Settings
from screed_api.ingestion.approvals import authorization_for, employer_boards
from screed_api.ingestion.connectors.common import (
    ClientFactory,
    amount,
    any_of,
    default_client_factory,
    employment_type,
    html_to_text,
    open_area,
    parse_timestamp,
    provenance,
    raw_listings,
    require_dict,
    require_list,
    single_country,
    single_line,
    who_may_apply,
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

ASHBY_HOST = "api.ashbyhq.com"
ASHBY_URL = f"https://{ASHBY_HOST}/posting-api/job-board"

_PERMISSION = "Not addressed for third parties; requires the employer's permission per board"
_RETENTION = "Not stated; SCREED closes postings that leave the complete board"

ASHBY_POLICY = SourcePolicy(
    provider="Ashby public job posting API (employer-published board)",
    access_method="Public JSON API, GET /posting-api/job-board/{name}, no key",
    terms_url="https://developers.ashbyhq.com/docs/public-job-posting-api",
    retention_policy=_RETENTION,
    commercial_use=_PERMISSION,
    geographic_coverage="Whatever the employer posts; country per posting",
    rate_limit_notes="No published limit; one request per board per run",
    review_reference="docs/SOURCES.md#ashby-and-recruitee",
    terms_reviewed_on="2026-12-23",
)
RECRUITEE_POLICY = SourcePolicy(
    provider="Recruitee careers site API (employer-published board)",
    access_method="Public JSON API, GET https://{company}.recruitee.com/api/offers/, no key",
    terms_url="https://docs.recruitee.com/reference/intro-to-careers-site-api",
    retention_policy=_RETENTION,
    commercial_use=_PERMISSION,
    geographic_coverage="Whatever the employer posts; country per posting",
    rate_limit_notes="No published limit; one request per board per run",
    review_reference="docs/SOURCES.md#ashby-and-recruitee",
    terms_reviewed_on="2026-12-23",
)


def _descriptor(
    family: str, label: str, policy: SourcePolicy, board: EmployerBoard, url: str
) -> ConnectorDescriptor:
    key = f"{family}-{board.token}"
    return ConnectorDescriptor(
        provider_family=family,
        source_key=key,
        display_name=f"{board.company} ({label})",
        kind=SourceKind.LIVE,
        authorization_status=authorization_for(key),
        policy=policy,
        base_url=url,
        rate_limit_per_minute=30,
        urls_identify_jobs=True,
        full_snapshot=True,
    )


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _remote_scope(remote: bool, names: list[Any]) -> geo.Eligibility | None:
    """Eligibility from the posting's own list of hiring countries."""
    if not remote:
        return None
    # "European Union" and similar labels are regions; parse_label knows both.
    return any_of([geo.parse_label(n) for n in names if isinstance(n, str) and n.strip()])


def _country(place: dict[str, Any]) -> str | None:
    name = _dict(_dict(place.get("address")).get("postalAddress")).get("addressCountry")
    return name if isinstance(name, str) and name.strip() else None


def _ashby_scope(places: list[dict[str, Any]]) -> geo.Eligibility:
    """Who a remote Ashby posting is open to. A place without a country says it in its
    label: "Remote, EMEA", "Global". An office beside it, "London (Hybrid)", adds nothing."""
    areas = []
    for place in places:
        label = single_line(place.get("location"), 500) or ""
        if country := _country(place):
            areas.append(geo.parse_label(country))
        elif label and work_mode_from_label(label) is not WorkMode.HYBRID:
            areas.append(open_area(label))
    return any_of(areas)


class AshbyConnector(SourceConnector):
    _MODES = {"Remote": WorkMode.REMOTE, "Hybrid": WorkMode.HYBRID, "OnSite": WorkMode.ON_SITE}
    _TYPES = {
        "FullTime": "full_time", "PartTime": "part_time", "Intern": "internship",
        "Contract": "contract", "Temporary": "temporary",
    }  # fmt: skip
    _PERIODS = {
        "1 YEAR": "year",
        "1 MONTH": "month",
        "1 WEEK": "week",
        "1 DAY": "day",
        "1 HOUR": "hour",
    }

    def __init__(
        self, descriptor: ConnectorDescriptor, board: EmployerBoard, client: ClientFactory
    ) -> None:
        self.descriptor = descriptor
        self.board = board
        self._client = client

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        with self._client() as client:
            body = require_dict(
                client.get_json(f"{ASHBY_URL}/{self.board.token}", {"includeCompensation": "true"}),
                "board response",
            )
        jobs = require_list(body.get("jobs"), "jobs")
        # Unlisted postings are reachable by link only; the employer did not publish them.
        return SourcePage(
            listings=raw_listings(
                [j for j in jobs if not (isinstance(j, dict) and j.get("isListed") is False)], "id"
            )
        )

    def _salary(self, job: dict[str, Any]) -> dict[str, Any]:
        """The one salary range shown on the posting; several ranges stay unstated."""
        if job.get("shouldDisplayCompensationOnJobPostings") is not True:
            return {}
        parts = _dict(job.get("compensation")).get("summaryComponents")
        salaries = [
            p
            for p in (parts if isinstance(parts, list) else [])
            if isinstance(p, dict) and p.get("compensationType") == "Salary"
        ]
        if len(salaries) != 1 or not salaries[0].get("currencyCode"):
            return {}
        low = amount(salaries[0].get("minValue"), field_name="minValue")
        high = amount(salaries[0].get("maxValue"), field_name="maxValue")
        if low is None and high is None:
            return {}
        return {
            "salary_min": low,
            "salary_max": high,
            "salary_currency": salaries[0]["currencyCode"],
            "salary_period": self._PERIODS.get(str(salaries[0].get("interval"))),
        }

    def normalize(self, listing: RawListing) -> JobCandidate:
        job = listing.payload
        if listing.external_id is None:
            raise CandidateRejected(RejectionReason.INVALID_EXTERNAL_ID, "id is missing")
        mode = self._MODES.get(str(job.get("workplaceType")))
        if mode is None and job.get("isRemote") is True:
            mode = WorkMode.REMOTE
        address = _dict(_dict(job.get("address")).get("postalAddress"))
        others = job.get("secondaryLocations")
        places = [job, *(o for o in (others if isinstance(others, list) else []) if _dict(o))]
        if mode is None and any(who_may_apply(str(p.get("location") or "")) for p in places):
            mode = WorkMode.REMOTE
        eligibility = _ashby_scope(places) if mode is WorkMode.REMOTE else None
        name = _country(job)
        country = geo.country_code(name) if name else None
        if name is None and eligibility is not None:
            country = single_country(eligibility)
        return JobCandidate(
            external_id=listing.external_id,
            title=single_line(job.get("title")) or "",
            company_name=self.board.company,
            description=html_to_text(job.get("descriptionHtml")),
            location_text=single_line(job.get("location"), 500),
            country_code=country,
            city=single_line(address.get("addressLocality"), 160)
            if mode is not WorkMode.REMOTE
            else None,
            work_mode=mode,
            remote_scope=eligibility.scope if eligibility else None,
            eligible_countries=eligibility.countries if eligibility else (),
            eligible_regions=eligibility.regions if eligibility else (),
            employment_type=self._TYPES.get(str(job.get("employmentType"))),
            published_at=parse_timestamp(job.get("publishedAt"), field_name="publishedAt"),
            original_url=job.get("jobUrl") or "",
            source_metadata={
                "provider": "ashby",
                "board": self.board.token,
                "department": single_line(job.get("department"), 160),
                "provenance": provenance(
                    external_id="id",
                    title="title",
                    company_name="board configuration (employer)",
                    description="descriptionHtml (converted to text)",
                    location_text="location",
                    work_mode="workplaceType / isRemote / location (says remote)",
                    remote_eligibility="countries, else labels, of location and secondaryLocations",
                    salary="compensation (only when shown on the posting)",
                    published_at="publishedAt",
                    original_url="jobUrl (the employer's posting)",
                ),
            },
            **self._salary(job),
        )


class RecruiteeConnector(SourceConnector):
    def __init__(
        self, descriptor: ConnectorDescriptor, board: EmployerBoard, client: ClientFactory
    ) -> None:
        self.descriptor = descriptor
        self.board = board
        self._client = client

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        with self._client() as client:
            body = require_dict(
                client.get_json(f"https://{self.board.token}.recruitee.com/api/offers/"),
                "offers response",
            )
        return SourcePage(listings=raw_listings(require_list(body.get("offers"), "offers"), "id"))

    def normalize(self, listing: RawListing) -> JobCandidate:
        offer = listing.payload
        if listing.external_id is None:
            raise CandidateRejected(RejectionReason.INVALID_EXTERNAL_ID, "id is missing")
        flags = {
            WorkMode.REMOTE: offer.get("remote") is True,
            WorkMode.HYBRID: offer.get("hybrid") is True,
            WorkMode.ON_SITE: offer.get("on_site") is True,
        }
        chosen = [mode for mode, on in flags.items() if on]
        mode = chosen[0] if len(chosen) == 1 else None  # several options: not one answer
        locations = offer.get("locations") if isinstance(offer.get("locations"), list) else []
        names = [_dict(place).get("country") for place in locations]
        eligibility = _remote_scope(mode is WorkMode.REMOTE, names)
        kind = str(offer.get("employment_type_code") or "")
        low, high, currency, period = None, None, None, None
        pay = _dict(offer.get("salary"))
        if pay.get("currency"):
            low = amount(pay.get("min"), field_name="salary.min")
            high = amount(pay.get("max"), field_name="salary.max")
            currency = pay["currency"] if low or high else None
            period = pay.get("period") if currency else None
        code = offer.get("country_code")
        return JobCandidate(
            external_id=listing.external_id,
            title=single_line(offer.get("title")) or "",
            company_name=self.board.company,
            description="\n\n".join(
                filter(
                    None,
                    [
                        html_to_text(offer.get("description")),
                        html_to_text(offer.get("requirements")),
                    ],
                )
            )
            or None,
            location_text=single_line(offer.get("location"), 500),
            country_code=code if isinstance(code, str) else None,
            city=single_line(offer.get("city"), 160) if mode is not WorkMode.REMOTE else None,
            work_mode=mode,
            remote_scope=eligibility.scope if eligibility else None,
            eligible_countries=eligibility.countries if eligibility else (),
            eligible_regions=eligibility.regions if eligibility else (),
            employment_type=employment_type(kind.split("_")[0]),
            salary_min=low,
            salary_max=high,
            salary_currency=currency,
            salary_period=period,
            published_at=_recruitee_time(offer.get("published_at"), "published_at"),
            closes_at=_recruitee_time(offer.get("close_at"), "close_at"),
            original_url=offer.get("careers_url") or "",
            source_metadata={
                "provider": "recruitee",
                "board": self.board.token,
                "department": single_line(offer.get("department"), 160),
                "provenance": provenance(
                    external_id="id",
                    title="title",
                    company_name="board configuration (employer)",
                    description="description and requirements (converted to text)",
                    location_text="location",
                    country_code="country_code",
                    work_mode="remote / hybrid / on_site, when exactly one is set",
                    remote_eligibility="countries of locations",
                    salary="salary",
                    published_at="published_at",
                    closes_at="close_at",
                    original_url="careers_url (the employer's posting)",
                ),
            },
        )


def _recruitee_time(value: Any, field_name: str) -> datetime | None:
    """``2026-12-15 10:26:39 UTC``."""
    if value in (None, ""):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S UTC").replace(tzinfo=UTC)
    except (TypeError, ValueError):
        raise CandidateRejected(
            RejectionReason.INVALID_DATE, f"{field_name} is not a UTC timestamp"
        ) from None


def employer_board_connectors(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> list[tuple[ConnectorDescriptor, Callable[[], SourceConnector]]]:
    result: list[tuple[ConnectorDescriptor, Callable[[], SourceConnector]]] = []
    ashby = default_client_factory(settings, frozenset({ASHBY_HOST}), transport=transport)
    for board in employer_boards("ashby", settings.ingestion_ashby_boards):
        descriptor = _descriptor(
            "ashby", "Ashby", ASHBY_POLICY, board, f"{ASHBY_URL}/{board.token}"
        )
        result.append((descriptor, lambda d=descriptor, b=board: AshbyConnector(d, b, ashby)))
    for board in employer_boards("recruitee", settings.ingestion_recruitee_boards):
        host = f"{board.token}.recruitee.com"
        client = default_client_factory(settings, frozenset({host}), transport=transport)
        descriptor = _descriptor(
            "recruitee", "Recruitee", RECRUITEE_POLICY, board, f"https://{host}/api/offers/"
        )
        result.append(
            (descriptor, lambda d=descriptor, b=board, c=client: RecruiteeConnector(d, b, c))
        )
    return result

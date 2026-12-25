"""Employer job feeds on seven more recruiting systems, one source per employer.

========================  =====================================================
Pinpoint                  ``GET https://{host}/postings.json``
Personio                  ``GET https://{host}/xml``
Teamtailor                ``GET https://{host}/jobs.rss``, 100 jobs a page
Breezy HR                 ``GET https://{host}/json`` (no job description)
SmartRecruiters           ``GET https://api.smartrecruiters.com/v1/companies/{token}/postings``
                          plus one request for each posting's text
BambooHR                  ``GET https://{host}/careers/list`` plus one request for
                          each posting
Workable                  ``GET https://apply.workable.com/api/v1/widget/accounts/{token}``
========================  =====================================================

``host`` is the employer's address on the system; ``EmployerBoard.host`` replaces it
when the employer uses its own domain. Every feed is the complete list of open jobs,
so a job that leaves it is treated as removed.

An open endpoint is not permission to republish. A board runs only once that
employer's agreement is recorded in ``approvals.EMPLOYER_AUTHORIZATIONS``, or the owner
decides to list it as a search result (``approvals.OWNER_BOARDS``).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

import httpx

from screed_api import geo
from screed_api.config import EmployerBoard, Settings
from screed_api.ingestion.approvals import employer_boards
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
    single_line,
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


class EmployerFeed(SourceConnector):
    """Shared by every feed: the employer's name, its address and one client."""

    family = ""
    label = ""
    #: Address on the recruiting system; ``{}`` is the board's token.
    host_pattern = ""
    path = ""
    terms_url: str | None = None
    min_run_interval_seconds = 3 * 3600

    def __init__(
        self, descriptor: ConnectorDescriptor, board: EmployerBoard, client: ClientFactory
    ) -> None:
        self.descriptor = descriptor
        self.board = board
        self.host = self.host_for(board)
        self._client = client

    @classmethod
    def host_for(cls, board: EmployerBoard) -> str:
        return board.host or cls.host_pattern.format(board.token)

    @classmethod
    def url_for(cls, board: EmployerBoard) -> str:
        return f"https://{cls.host_for(board)}{cls.path}"

    @classmethod
    def describe(cls, board: EmployerBoard) -> ConnectorDescriptor:
        return ConnectorDescriptor(
            provider_family=cls.family,
            source_key=f"{cls.family}-{board.token}",
            display_name=f"{board.company} ({cls.label})",
            kind=SourceKind.LIVE,
            authorization_status=AuthorizationStatus.PENDING_REVIEW,  # set by ``register``
            policy=SourcePolicy(
                provider=f"{cls.label} job feed (published by the employer)",
                access_method="Public feed of one employer's jobs, no key",
                terms_url=cls.terms_url,
                retention_policy="Not stated; SCREED closes jobs that leave the feed",
                commercial_use="Not addressed for third parties; needs the employer's permission",
                geographic_coverage="Whatever the employer posts",
                rate_limit_notes=(
                    "No published limit for the feed; a run at most every "
                    f"{cls.min_run_interval_seconds // 3600} hours"
                ),
                review_reference="docs/SOURCES.md#more-employer-feeds",
                terms_reviewed_on="2026-12-24",
            ),
            base_url=cls.url_for(board),
            rate_limit_per_minute=20,
            urls_identify_jobs=True,
            full_snapshot=True,
            min_run_interval_seconds=cls.min_run_interval_seconds,
        )

    def _candidate(
        self,
        listing: RawListing,
        *,
        mode: WorkMode | None,
        metadata: dict[str, Any],
        sources: dict[str, str],
        **fields: Any,
    ) -> JobCandidate:
        if listing.external_id is None:
            raise CandidateRejected(RejectionReason.INVALID_EXTERNAL_ID, "id is missing")
        remote = mode is WorkMode.REMOTE
        if remote:
            fields.pop("city", None)
        return JobCandidate(
            external_id=listing.external_id,
            company_name=self.board.company,
            work_mode=mode,
            # These feeds give the office, not the countries a remote employee may live in.
            remote_scope=geo.UNSPECIFIED if remote else None,
            source_metadata={
                "provider": self.family,
                "board": self.board.token,
                **metadata,
                "provenance": provenance(company_name="board configuration (employer)", **sources),
            },
            **fields,
        )


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _day(value: Any, field_name: str) -> datetime | None:
    """Midnight UTC of a stated calendar day."""
    return parse_timestamp(f"{value}T00:00:00Z" if value else None, field_name=field_name)


def _joined(*parts: Any) -> str | None:
    return "\n\n".join(filter(None, (html_to_text(part) for part in parts))) or None


def _place(*parts: Any) -> str | None:
    """ "Berlin, Germany" from parts that may be empty or repeat each other."""
    names: list[str] = []
    for part in parts:
        name = single_line(part, 160)
        if name and name.casefold() not in (n.casefold() for n in names):
            names.append(name)
    return ", ".join(names)[:500] or None


class PinpointFeed(EmployerFeed):
    family, label = "pinpoint", "Pinpoint"
    host_pattern, path = "{}.pinpointhq.com", "/postings.json"
    _MODES = {"remote": WorkMode.REMOTE, "hybrid": WorkMode.HYBRID, "onsite": WorkMode.ON_SITE}
    _PERIODS = ("year", "month", "week", "day", "hour")

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        with self._client() as client:
            body = require_dict(client.get_json(self.url_for(self.board)), "postings response")
        return SourcePage(listings=raw_listings(require_list(body.get("data"), "data"), "id"))

    def _salary(self, job: dict[str, Any]) -> dict[str, Any]:
        """Only pay the employer shows on the posting, with its currency and period."""
        period = job.get("compensation_frequency")
        currency = job.get("compensation_currency")
        if job.get("compensation_visible") is not True or period not in self._PERIODS:
            return {}
        low = amount(job.get("compensation_minimum"), field_name="compensation_minimum")
        high = amount(job.get("compensation_maximum"), field_name="compensation_maximum")
        if not currency or (low is None and high is None):
            return {}
        return {
            "salary_min": low,
            "salary_max": high,
            "salary_currency": currency,
            "salary_period": period,
        }

    def normalize(self, listing: RawListing) -> JobCandidate:
        job = listing.payload
        mode = self._MODES.get(str(job.get("workplace_type")))
        location = _dict(job.get("location"))
        name, city = location.get("name"), single_line(location.get("city"), 160)
        named_country = geo.country_code(single_line(name, 160) or "")
        try:
            closes_at = parse_timestamp(job.get("deadline_at"), field_name="deadline_at")
        except CandidateRejected:  # its format is not documented; the text is kept below
            closes_at = None
        return self._candidate(
            listing,
            mode=mode,
            title=single_line(job.get("title")) or "",
            description=_joined(
                job.get("description"),
                job.get("key_responsibilities"),
                job.get("skills_knowledge_expertise"),
                job.get("benefits"),
            ),
            # Some employers name the location after the country: "Arusha, Tanzania".
            location_text=_place(name)
            if mode is WorkMode.REMOTE
            else _place(city, name)
            if named_country
            else _place(name, city),
            country_code=named_country or geo.country_of_place(single_line(name, 160)),
            city=city,
            employment_type=employment_type(job.get("employment_type")),
            closes_at=closes_at,
            original_url=own_page(job.get("url"), self.host),
            metadata={
                "department": single_line(
                    _dict(_dict(job.get("job")).get("department")).get("name"), 160
                ),
                "stated_deadline": single_line(job.get("deadline_at"), 40),
            },
            sources={
                "external_id": "id",
                "title": "title",
                "description": "description, responsibilities, skills and benefits",
                "location_text": "location",
                "work_mode": "workplace_type",
                "employment_type": "employment_type",
                "salary": "compensation, only when the employer shows it",
                "closes_at": "deadline_at",
                "original_url": "url",
            },
            **self._salary(job),
        )


class BreezyFeed(EmployerFeed):
    family, label = "breezy", "Breezy HR"
    host_pattern, path = "{}.breezy.hr", "/json"

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        with self._client() as client:
            jobs = require_list(client.get_json(self.url_for(self.board)), "positions response")
        return SourcePage(listings=raw_listings(jobs, "id"))

    def normalize(self, listing: RawListing) -> JobCandidate:
        job = listing.payload
        location = _dict(job.get("location"))
        country = _dict(location.get("country"))
        remote = location.get("is_remote") is True
        code = country.get("id")
        return self._candidate(
            listing,
            mode=WorkMode.REMOTE if remote else None,
            title=single_line(job.get("name")) or "",
            location_text=_place(location.get("name"), country.get("name")),
            country_code=code if isinstance(code, str) and len(code) == 2 else None,
            city=single_line(location.get("city"), 160),
            employment_type=employment_type(_dict(job.get("type")).get("name")),
            published_at=parse_timestamp(job.get("published_date"), field_name="published_date"),
            original_url=own_page(job.get("url"), self.host),
            metadata={
                "department": single_line(job.get("department"), 160),
                "stated_salary": single_line(job.get("salary"), 120),
                "summary_only": True,
            },
            sources={
                "external_id": "id",
                "title": "name",
                "location_text": "location",
                "country_code": "location.country",
                "work_mode": "location.is_remote, only when true",
                "employment_type": "type",
                "published_at": "published_date",
                "original_url": "url",
            },
        )


class PersonioFeed(EmployerFeed):
    family, label = "personio", "Personio"
    host_pattern, path = "{}.jobs.personio.de", "/xml"
    terms_url = "https://developer.personio.de/docs/retrieving-open-job-positions"
    _KINDS = {"intern": "internship", "freelance": "freelance"}

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        with self._client() as client:
            root = client.get_xml(self.url_for(self.board))
        if root.tag != "workzag-jobs":
            raise ConnectorError("invalid_response", "not a Personio feed", retryable=False)
        jobs: list[Any] = []
        for position in root.iter("position"):
            job: dict[str, Any] = {
                child.tag: child.text.strip()
                for child in position
                if child.text and child.text.strip()
            }
            job["offices"] = [o.text for o in position.iterfind("additionalOffices/office")]
            job["sections"] = [
                part
                for section in position.iterfind("jobDescriptions/jobDescription")
                for part in (section.findtext("name"), section.findtext("value"))
            ]
            jobs.append(job)
        return SourcePage(listings=raw_listings(jobs, "id"))

    def normalize(self, listing: RawListing) -> JobCandidate:
        job = listing.payload
        kind = self._KINDS.get(str(job.get("employmentType")))
        url = job.get("applyUrl") or f"https://{self.host}/job/{listing.external_id}"
        return self._candidate(
            listing,
            mode=None,
            title=single_line(job.get("name")) or "",
            description=_joined(*job["sections"]),
            location_text="; ".join(filter(None, [job.get("office"), *job["offices"]]))[:500]
            or None,
            employment_type=kind or employment_type(job.get("schedule")),
            seniority=single_line(job.get("seniority"), 40),
            original_url=own_page(url, self.host),
            metadata={
                "department": single_line(job.get("department"), 160),
                # When the position was created, which may be before it was published.
                "created_at": single_line(job.get("createdAt"), 40),
            },
            sources={
                "external_id": "id",
                "title": "name",
                "description": "jobDescriptions",
                "location_text": "office and additionalOffices",
                "employment_type": "employmentType (intern, freelance), else schedule",
                "seniority": "seniority",
                "original_url": "applyUrl, or the job page built from id",
            },
        )


class TeamtailorFeed(EmployerFeed):
    family, label = "teamtailor", "Teamtailor"
    host_pattern, path = "{}.teamtailor.com", "/jobs.rss"
    terms_url = "https://support.teamtailor.com/en/articles/11171756-rss-feed-how-to-guide"
    PAGE_SIZE = 100
    _NS = "{https://teamtailor.com/locations}"
    #: "none" is left out: it does not say whether the employer chose it.
    _MODES = {"fully": WorkMode.REMOTE, "hybrid": WorkMode.HYBRID, "onsite": WorkMode.ON_SITE}

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        if cursor is not None and not cursor.isdecimal():
            raise ConnectorError("invalid_cursor", "malformed Teamtailor cursor", retryable=False)
        offset = int(cursor or 0)
        with self._client() as client:
            root = client.get_xml(
                self.url_for(self.board), {"per_page": self.PAGE_SIZE, "offset": offset}
            )
        jobs: list[Any] = xml_items(root, "item")
        for job, element in zip(jobs, root.iter("item"), strict=True):
            job["places"] = [
                {name: place.findtext(f"{self._NS}{name}") for name in ("name", "city", "country")}
                for place in element.iter(f"{self._NS}location")
            ]
        following = str(offset + self.PAGE_SIZE) if len(jobs) >= self.PAGE_SIZE else None
        return SourcePage(listings=raw_listings(jobs, "guid"), next_cursor=following)

    def normalize(self, listing: RawListing) -> JobCandidate:
        job = listing.payload
        places = job["places"]
        codes = {geo.country_code(p["country"]) for p in places if p["country"]}
        texts = [_place(p["city"] or p["name"], p["country"]) for p in places]
        return self._candidate(
            listing,
            mode=self._MODES.get(str(job.get("remoteStatus") or "").strip()),
            title=single_line(job.get("title")) or "",
            description=html_to_text(job.get("description")),
            location_text="; ".join(filter(None, texts))[:500] or None,
            country_code=codes.pop() if len(codes) == 1 else None,
            city=single_line(places[0]["city"], 160) if len(places) == 1 else None,
            published_at=parse_http_date(job.get("pubDate"), field_name="pubDate"),
            original_url=own_page((job.get("link") or "").strip(), self.host),
            metadata={"department": single_line(job.get(f"{self._NS}department"), 160)},
            sources={
                "external_id": "guid",
                "title": "title",
                "description": "description",
                "location_text": "locations",
                "country_code": "locations, when all are in one country",
                "work_mode": "remoteStatus",
                "published_at": "pubDate",
                "original_url": "link",
            },
        )


class SmartRecruitersFeed(EmployerFeed):
    family, label = "smartrecruiters", "SmartRecruiters"
    host_pattern = "api.smartrecruiters.com"
    terms_url = "https://developers.smartrecruiters.com/docs/posting-api"
    min_run_interval_seconds = 6 * 3600
    PAGE_HOST = "jobs.smartrecruiters.com"
    PAGE_SIZE = 20
    #: Each posting costs a request, so a larger employer is refused, not cut short.
    MAX_POSTINGS = 500
    _KEEP = (
        "id", "name", "location", "releasedDate", "postingUrl", "jobAd", "department",
        "typeOfEmployment", "experienceLevel", "active", "visibility",
    )  # fmt: skip

    @classmethod
    def host_for(cls, board: EmployerBoard) -> str:
        return cls.host_pattern  # the same for every employer

    @classmethod
    def url_for(cls, board: EmployerBoard) -> str:
        return f"https://{cls.host_pattern}/v1/companies/{board.token}/postings"

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        if cursor is not None and not cursor.isdecimal():
            raise ConnectorError(
                "invalid_cursor", "malformed SmartRecruiters cursor", retryable=False
            )
        offset = int(cursor or 0)
        url = self.url_for(self.board)
        jobs: list[Any] = []
        with self._client() as client:
            body = require_dict(
                client.get_json(url, {"limit": self.PAGE_SIZE, "offset": offset}), "postings"
            )
            total = body.get("totalFound")
            if not isinstance(total, int):
                raise ConnectorError("invalid_response", "totalFound is missing", retryable=False)
            if total > self.MAX_POSTINGS:
                raise ConnectorError(
                    "too_many_postings",
                    f"{total} postings; at most {self.MAX_POSTINGS} are supported",
                    retryable=False,
                )
            for item in require_list(body.get("content"), "content"):
                job_id = _dict(item).get("id")
                if not isinstance(job_id, str) or not job_id.isalnum():
                    jobs.append(item)
                    continue
                try:
                    detail = require_dict(client.get_json(f"{url}/{job_id}"), "posting")
                except ConnectorError as error:
                    if error.code == "not_found":
                        continue  # withdrawn since the list was read
                    raise
                # The recruiter's name and photo are left out.
                job = {key: detail[key] for key in self._KEEP if key in detail}
                if job.get("active") is not False and job.get("visibility") in (None, "PUBLIC"):
                    jobs.append(job)
        more = offset + self.PAGE_SIZE < total
        return SourcePage(
            listings=raw_listings(jobs, "id"),
            next_cursor=str(offset + self.PAGE_SIZE) if more else None,
        )

    def normalize(self, listing: RawListing) -> JobCandidate:
        job = listing.payload
        location = _dict(job.get("location"))
        flags = [
            mode
            for key, mode in (("remote", WorkMode.REMOTE), ("hybrid", WorkMode.HYBRID))
            if location.get(key) is True
        ]
        sections = _dict(_dict(job.get("jobAd")).get("sections"))
        code = location.get("country")
        return self._candidate(
            listing,
            mode=flags[0] if len(flags) == 1 else None,
            title=single_line(job.get("name")) or "",
            description=_joined(
                *(
                    _dict(sections.get(name)).get("text")
                    for name in (
                        "jobDescription",
                        "qualifications",
                        "additionalInformation",
                        "companyDescription",
                    )
                )
            ),
            location_text=_place(location.get("fullLocation") or location.get("city")),
            country_code=code.upper() if isinstance(code, str) and len(code) == 2 else None,
            city=single_line(location.get("city"), 160),
            employment_type=employment_type(_dict(job.get("typeOfEmployment")).get("label")),
            published_at=parse_timestamp(job.get("releasedDate"), field_name="releasedDate"),
            original_url=own_page(job.get("postingUrl"), self.PAGE_HOST),
            metadata={
                "department": single_line(_dict(job.get("department")).get("label"), 160),
                "experience_level": single_line(_dict(job.get("experienceLevel")).get("label"), 80),
            },
            sources={
                "external_id": "id",
                "title": "name",
                "description": "jobAd.sections",
                "location_text": "location",
                "country_code": "location.country",
                "work_mode": "location.remote or location.hybrid, only when true",
                "employment_type": "typeOfEmployment",
                "published_at": "releasedDate",
                "original_url": "postingUrl",
            },
        )


class WorkableFeed(EmployerFeed):
    """The data behind Workable's own careers-page widget: one request, complete list."""

    family, label = "workable", "Workable"
    host_pattern = "apply.workable.com"
    terms_url = "https://help.workable.com/hc/en-us/articles/115012771647"

    @classmethod
    def host_for(cls, board: EmployerBoard) -> str:
        return cls.host_pattern  # the same for every employer

    @classmethod
    def url_for(cls, board: EmployerBoard) -> str:
        return f"https://{cls.host_pattern}/api/v1/widget/accounts/{board.token}?details=true"

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        with self._client() as client:
            body = require_dict(client.get_json(self.url_for(self.board)), "widget response")
        return SourcePage(
            listings=raw_listings(require_list(body.get("jobs"), "jobs"), "shortcode")
        )

    def normalize(self, listing: RawListing) -> JobCandidate:
        job = listing.payload
        remote = job.get("telecommuting") is True
        places = [p for p in job.get("locations") or [] if _dict(p) and p.get("hidden") is not True]
        codes = {p.get("countryCode") for p in places}
        code = codes.pop() if len(codes) == 1 else None
        city = single_line(job.get("city"), 160)
        return self._candidate(
            listing,
            mode=WorkMode.REMOTE if remote else None,
            title=single_line(job.get("title")) or "",
            description=html_to_text(job.get("description")),
            location_text=_place(city, job.get("state"), job.get("country")),
            country_code=code if isinstance(code, str) and len(code) == 2 else None,
            city=city,
            employment_type=employment_type(job.get("employment_type")),
            published_at=_day(job.get("published_on"), "published_on"),
            original_url=own_page(job.get("url"), self.host),
            metadata={"department": single_line(job.get("department"), 160)},
            sources={
                "external_id": "shortcode",
                "title": "title",
                "description": "description",
                "location_text": "city, state and country",
                "country_code": "locations.countryCode, when all agree",
                "work_mode": "telecommuting, only when true",
                "employment_type": "employment_type",
                "published_at": "published_on",
                "original_url": "url",
            },
        )


class BambooHRFeed(EmployerFeed):
    """The data behind an employer's BambooHR careers page, one request for each job."""

    family, label = "bamboohr", "BambooHR"
    host_pattern, path = "{}.bamboohr.com", "/careers/list"
    min_run_interval_seconds = 6 * 3600
    #: Each posting costs a request, so a larger employer is refused, not cut short.
    MAX_POSTINGS = 100
    _KEEP = (
        "jobOpeningName", "jobOpeningStatus", "departmentLabel", "employmentStatusLabel",
        "location", "atsLocation", "locationType", "datePosted", "description",
        "jobOpeningShareUrl",
    )  # fmt: skip

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        jobs: list[Any] = []
        with self._client() as client:
            body = require_dict(client.get_json(self.url_for(self.board)), "careers list")
            found = require_list(body.get("result"), "result")
            if len(found) > self.MAX_POSTINGS:
                raise ConnectorError(
                    "too_many_postings",
                    f"{len(found)} postings; at most {self.MAX_POSTINGS} are supported",
                    retryable=False,
                )
            for item in found:
                job_id = str(_dict(item).get("id") or "")
                if not job_id.isdecimal():
                    jobs.append(item)
                    continue
                try:
                    answer = client.get_json(f"https://{self.host}/careers/{job_id}/detail")
                except ConnectorError as error:
                    if error.code == "not_found":
                        continue  # withdrawn since the list was read
                    raise
                detail = _dict(_dict(_dict(answer).get("result")).get("jobOpening"))
                if detail.get("jobOpeningStatus") == "Open":
                    jobs.append({"id": job_id} | {k: detail[k] for k in self._KEEP if k in detail})
        return SourcePage(listings=raw_listings(jobs, "id"))

    def normalize(self, listing: RawListing) -> JobCandidate:
        job = listing.payload
        office = _dict(job.get("location"))
        if not any(office.get(k) for k in ("city", "state", "addressCountry")):
            # Remote jobs without an office state their country here.
            hiring = _dict(job.get("atsLocation"))
            office = hiring | {"addressCountry": hiring.get("country")}
        # "1" is remote on their careers page, "2" hybrid; "0" says nothing certain.
        mode = {"1": WorkMode.REMOTE, "2": WorkMode.HYBRID}.get(str(job.get("locationType")))
        state = single_line(office.get("state"), 160)
        if state and not any(c.isalpha() for c in state):  # "." where a country has no states
            state = None
        city = single_line(office.get("city"), 160)
        country = single_line(office.get("addressCountry"), 160)
        return self._candidate(
            listing,
            mode=mode,
            title=single_line(job.get("jobOpeningName")) or "",
            description=html_to_text(job.get("description")),
            location_text=_place(city, state, country),
            country_code=geo.country_of_place(country) if country else None,
            city=city,
            employment_type=employment_type(job.get("employmentStatusLabel")),
            published_at=_day(job.get("datePosted"), "datePosted"),
            original_url=own_page(job.get("jobOpeningShareUrl"), self.host),
            metadata={"department": single_line(job.get("departmentLabel"), 160)},
            sources={
                "external_id": "id",
                "title": "jobOpeningName",
                "description": "description",
                "location_text": "location",
                "country_code": "location.addressCountry, else atsLocation.country",
                "work_mode": "locationType, when remote or hybrid",
                "employment_type": "employmentStatusLabel",
                "published_at": "datePosted",
                "original_url": "jobOpeningShareUrl",
            },
        )


FEEDS: tuple[type[EmployerFeed], ...] = (
    BambooHRFeed,
    BreezyFeed,
    PersonioFeed,
    PinpointFeed,
    SmartRecruitersFeed,
    TeamtailorFeed,
    WorkableFeed,
)


def employer_feed_connectors(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> list[Registration]:
    result: list[Registration] = []
    for feed in FEEDS:
        configured: list[EmployerBoard] = getattr(settings, f"ingestion_{feed.family}_boards")
        for board in employer_boards(feed.family, configured):
            client = default_client_factory(
                settings, frozenset({feed.host_for(board)}), transport=transport
            )

            def make(
                descriptor: ConnectorDescriptor,
                feed: Callable[..., EmployerFeed] = feed,
                board: EmployerBoard = board,
                client: ClientFactory = client,
            ) -> SourceConnector:
                return feed(descriptor, board, client)

            result.append(register(feed.describe(board), make))
    return result

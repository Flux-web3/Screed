"""Boards with a public feed or open API, one :class:`Board` record each.

A record says where the feed is, how to read a page and how one entry becomes a
job; :class:`FeedBoardConnector` does the rest the same way for all of them. Three
are published for anyone to reuse: Teaching Vacancies (Open Government Licence),
Jobs NYC (New York City's open data law) and the Python Job Board (its legal page
licenses posts to every user of the site). The last one is held back because of its
data (:attr:`Board.held_back`). The others answer without a key, but
their publishers have not said whether a job board may store and show the jobs;
see ``approvals.OPEN_PERMISSIONS`` and docs/SOURCE_PERMISSIONS.md.

None is treated as a complete list, so absence never closes a job. Contact and
author fields are never read.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from html import unescape
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from screed_api import geo
from screed_api.config import Settings
from screed_api.ingestion.connectors.common import (
    Registration,
    amount,
    default_client_factory,
    employment_type,
    html_to_text,
    own_page,
    parse_http_date,
    parse_timestamp,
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

Item = dict[str, Any]
#: (client, board, page from 1) -> (entries, whether another page follows). ``None``: the
#: board did not say, so what was read may not be all.
Fetch = Callable[[HttpJsonClient, "Board", int], tuple[list[Any], bool | None]]


@dataclass(frozen=True)
class Board:
    key: str
    name: str
    url: str
    fetch: Fetch
    #: Entry -> ``JobCandidate`` fields, always with ``original_url``.
    read: Callable[[Item], Item]
    #: Where the job pages are: the link shown to people must be on this host.
    page_host: str
    covers: str
    commercial_use: str
    terms_url: str | None = None
    id_field: str = "guid"
    #: Pages read in one run, newest first.
    pages: int = 1
    hours: int = 6
    #: Set when only the newest jobs are read and each says when it ends: newer ones
    #: push a job out of view long before that, so until then it stays in the search.
    newest_days: int | None = None
    #: Why a board that may be read is not approved: something is wrong with its data.
    held_back: str | None = None
    family: str = ""

    @property
    def provider_family(self) -> str:
        return self.family or self.key

    @property
    def host(self) -> str:
        return httpx.URL(self.url).host


#: Cursor after a page that does not say whether another one follows.
_UNSTATED = "unstated"


class FeedBoardConnector(SourceConnector):
    def __init__(
        self,
        descriptor: ConnectorDescriptor,
        board: Board,
        client: Callable[[], HttpJsonClient],
    ) -> None:
        self.descriptor = descriptor
        self._board = board
        self._client = client
        self._read: tuple[int, list[Any], bool | None] | None = None

    def fetch_page(self, cursor: str | None, context: FetchContext) -> SourcePage:
        # "2" is the board's second page, "2:500" the rest of it after 500 entries:
        # some boards answer with one list longer than the pipeline takes at once.
        if cursor == _UNSTATED:
            # The jobs read so far are stored. The run ends as partial, never as complete.
            raise ConnectorError(
                "incomplete_feed",
                "the feed does not say whether more pages follow",
                retryable=False,
            )
        number, _, start = (cursor or "1").partition(":")
        if not number.isdecimal() or not (start or "0").isdecimal():
            raise ConnectorError("invalid_cursor", "unknown page", retryable=False)
        page, offset = int(number), int(start or 0)
        if self._read is None or self._read[0] != page or not offset:
            with self._client() as client:
                self._read = (page, *self._board.fetch(client, self._board, page))
        _, items, more = self._read
        end = offset + context.max_items_per_page
        if end < len(items):
            following: str | None = f"{page}:{end}"
        elif page >= self._board.pages or more is False:
            following = None
        else:
            following = str(page + 1) if more else _UNSTATED
        return SourcePage(
            listings=raw_listings(items[offset:end], self._board.id_field), next_cursor=following
        )

    def normalize(self, listing: RawListing) -> JobCandidate:
        if listing.external_id is None:
            raise CandidateRejected(RejectionReason.INVALID_EXTERNAL_ID, "id is missing")
        fields = self._board.read(listing.payload)
        fields["original_url"] = own_page(fields["original_url"], self._board.page_host)
        metadata = {"provider": self._board.key} | fields.pop("metadata", {})
        return JobCandidate(external_id=listing.external_id, source_metadata=metadata, **fields)


# -- reading pages ---------------------------------------------------------------------

#: Names of people who posted the entry; dropped before anything else sees them.
_AUTHORS = ("creator", "author", "contact", "email")


def _rss(client: HttpJsonClient, board: Board, page: int) -> tuple[list[Any], bool]:
    url = httpx.URL(board.url)
    if page > 1:
        url = url.copy_merge_params({"paged": page})
    # "{http://purl.org/dc/elements/1.1/}creator" -> "creator"
    items = [
        {name.rpartition("}")[2]: value for name, value in item.items()}
        for item in xml_items(client.get_xml(str(url)), "item")
    ]
    if board.key != "euraxess":  # it names the employing institution there, not a person
        for item in items:
            for name in _AUTHORS:
                item.pop(name, None)
    return items, bool(items)


def _json_list(client: HttpJsonClient, board: Board, page: int) -> tuple[list[Any], bool]:
    return require_list(client.get_json(board.url), f"{board.name} feed"), False


# -- reading values --------------------------------------------------------------------


def _reject(why: str) -> CandidateRejected:
    return CandidateRejected(RejectionReason.INVALID_RECORD, why)


def _day(value: Any, field: str, pattern: str = "%Y-%m-%d") -> datetime | None:
    """Midnight UTC of a stated calendar day."""
    if value in (None, ""):
        return None
    try:
        text = str(value)[:10] if pattern == "%Y-%m-%d" else str(value)
        return datetime.strptime(text, pattern).replace(tzinfo=UTC)
    except ValueError:
        raise CandidateRejected(RejectionReason.INVALID_DATE, f"{field} is not a date") from None


def _end_of(day: datetime | None) -> datetime | None:
    """A last day to apply counts until it is over."""
    return day + timedelta(days=1) if day else None


def _no_query(url: Any) -> str:
    return str(url or "").partition("?")[0]


def _place(text: str | None) -> Item:
    """City and country of "City, Region, Country" when the last part is a country."""
    if not text:
        return {}
    parts = [p.strip() for p in text.split(",") if p.strip()]
    code = geo.country_of_place(text)
    found: Item = {"location_text": text[:500]}
    if code:
        found["country_code"] = code
        if len(parts) > 1 and parts[0].casefold() not in ("remote", "remote / hybrid"):
            found["city"] = parts[0][:160]
    return found


def _remote(label: str | None) -> Item:
    """A remote job whose board names who may apply; unknown wording stays unspecified."""
    scope = geo.parse_label(label)
    return {
        "work_mode": WorkMode.REMOTE,
        "remote_scope": scope.scope,
        "eligible_countries": scope.countries,
        "eligible_regions": scope.regions,
        "country_code": single_country(scope),
    }


#: Headlines of round-ups and "send your CV" posts, which are not one vacancy.
_ROUND_UP = re.compile(
    r"\b(?:submit (?:your )?cvs?|(?:new|latest|mass(?:ive)?|ongoing) recruitment|"
    r"fresh jobs|job recruitment|scholarships?)\b"
    r"|\(\s*\d+\s+(?:open )?(?:positions|openings|vacancies)\s*\)\s*$",
    re.IGNORECASE,
)


# -- Teaching Vacancies (England) ------------------------------------------------------


def _teaching_page(
    client: HttpJsonClient, board: Board, page: int
) -> tuple[list[Any], bool | None]:
    body = require_dict(client.get_json(board.url, {"page": page}), "vacancies response")
    jobs = require_list(body.get("data"), "data")
    links = body.get("links")
    # A link to the next page, or null on the last one. Anything else does not say which.
    following = links.get("next", "") if isinstance(links, dict) else ""
    if following is None:
        return jobs, False
    return jobs, True if isinstance(following, str) and following.strip() else None


_POUNDS = re.compile(r"£\s?(\d[\d,]*(?:\.\d+)?)(?:\s*(?:-|–|to)\s*£?\s?(\d[\d,]*(?:\.\d+)?))?")


def _teaching(job: Item) -> Item:
    school = job.get("hiringOrganization") or {}
    address = (job.get("jobLocation") or {}).get("address") or {}
    city = single_line(address.get("addressLocality"), 160)
    kinds = job.get("employmentType") or []
    pay = ((job.get("baseSalary") or {}).get("value") or {}) if job.get("baseSalary") else {}
    stated = single_line(pay.get("value"), 200)
    fields: Item = {}
    # Only a plain amount or range; scales and pro-rata notes stay text.
    if stated and pay.get("unitText") == "YEAR" and (found := _POUNDS.fullmatch(stated)):
        low, high = (v.replace(",", "") if v else None for v in found.groups())
        fields = {
            "salary_min": amount(low, field_name="baseSalary"),
            "salary_max": amount(high or low, field_name="baseSalary"),
            "salary_currency": "GBP",
            "salary_period": "year",
        }
    return fields | {
        "title": single_line(job.get("title")) or "",
        "company_name": single_line(school.get("name"), 240),
        "description": html_to_text(job.get("description")),
        "location_text": ", ".join(filter(None, (city, "England"))),
        "city": city,
        "country_code": "GB",
        "employment_type": employment_type(str(kinds[0]).replace("_", "-"))
        if len(kinds) == 1
        else None,
        "published_at": _day(job.get("datePosted"), "datePosted"),
        "closes_at": parse_timestamp(job.get("validThrough"), field_name="validThrough"),
        "original_url": job.get("url"),
        "metadata": {"stated_salary": stated},
    }


# -- Jobs NYC --------------------------------------------------------------------------

NYC_PAGE = 500
_NYC_FIELDS = (
    "job_id,agency,business_title,full_time_part_time_indicator,salary_range_from,"
    "salary_range_to,salary_frequency,work_location,job_description,"
    "minimum_qual_requirements,preferred_skills,residency_requirement,posting_date,post_until"
)
_NYC_PERIODS = {"Annual": "year", "Hourly": "hour", "Daily": "day"}


def _nyc_page(client: HttpJsonClient, board: Board, page: int) -> tuple[list[Any], bool]:
    params = {
        "$select": _NYC_FIELDS,
        "$where": "posting_type='External'",
        "$order": "posting_date DESC, job_id",
        "$limit": NYC_PAGE,
        "$offset": (page - 1) * NYC_PAGE,
    }
    rows = require_list(client.get_json(board.url, params), "postings")
    return rows, len(rows) == NYC_PAGE


def _nyc(job: Item) -> Item:
    parts = (
        ("", "job_description"),
        ("Minimum qualifications: ", "minimum_qual_requirements"),
        ("Preferred skills: ", "preferred_skills"),
        ("Residency: ", "residency_requirement"),
    )
    text = [f"{label}{body}" for label, name in parts if (body := html_to_text(job.get(name)))]
    period = _NYC_PERIODS.get(str(job.get("salary_frequency")))
    low = amount(job.get("salary_range_from"), field_name="salary_range_from")
    high = amount(job.get("salary_range_to"), field_name="salary_range_to")
    fields: Item = {}
    if period and high:
        fields = {
            "salary_min": low or None,
            "salary_max": high,
            "salary_currency": "USD",
            "salary_period": period,
        }
    closes = job.get("post_until")
    return fields | {
        "title": single_line(job.get("business_title")) or "",
        "company_name": f"City of New York: {single_line(job.get('agency'), 200)}",
        "description": "\n\n".join(text) or None,
        "location_text": "New York City, United States",
        "city": "New York",
        "country_code": "US",
        "employment_type": {"F": "full_time", "P": "part_time"}.get(
            str(job.get("full_time_part_time_indicator"))
        ),
        "published_at": _day(job.get("posting_date"), "posting_date"),
        "closes_at": _end_of(_day(closes.title(), "post_until", "%d-%b-%Y") if closes else None),
        # The city's own search, which finds exactly this posting by its number.
        "original_url": f"https://cityjobs.nyc.gov/jobs?q={job.get('job_id')}",
    }


# -- Python Job Board ------------------------------------------------------------------

_LEGAL_FORM = re.compile(r"(?:Inc|LLC|Ltd|Limited|GmbH|Corp|PLC|S\.?A|B\.?V)\.?", re.IGNORECASE)


def _python(item: Item) -> Item:
    title, _, company = (single_line(item.get("title")) or "").rpartition(", ")
    if _LEGAL_FORM.fullmatch(company):  # "Engineer, Example, Inc."
        title, _, name = title.rpartition(", ")
        company = f"{name}, {company}"
    if not title:
        raise _reject("the employer is not named")
    place, _, _ = str(item.get("description") or "").partition("<")
    place = single_line(place, 200) or ""
    remote = place.casefold().startswith("remote,")
    # "Remote, Remote, North America, Europe": what follows says who may apply.
    who = re.sub(r"^(?:remote,\s*)+", "", place, flags=re.IGNORECASE)
    where = _remote(who) | {"location_text": who or None} if remote else _place(place)
    return where | {
        "title": title,
        "company_name": company,
        "description": html_to_text(str(item.get("description") or "")[len(place) :]),
        "original_url": item.get("link"),
    }


# -- boards whose publisher has not confirmed the use ----------------------------------


def _working_nomads(job: Item) -> Item:
    label = single_line(job.get("location"), 500)
    return _remote("worldwide" if label == "Global" else label) | {
        "title": single_line(job.get("title")) or "",
        "company_name": single_line(job.get("company_name"), 240),
        "description": html_to_text(job.get("description")),
        "location_text": label,
        "published_at": parse_timestamp(job.get("pub_date"), field_name="pub_date"),
        "original_url": job.get("url"),
        "metadata": {"category": single_line(job.get("category_name"), 80)},
    }


def _golang(item: Item) -> Item:
    title, _, company = (single_line(item.get("title")) or "").rpartition(" @ ")
    if not title:
        raise _reject("the employer is not named")
    text = html_to_text(item.get("description")) or ""
    place, _, _ = text.partition(" - ")
    remote = place.strip().casefold() == "remote"
    where = _remote(None) | {"location_text": "Remote"} if remote else _place(place[:200])
    return where | {
        "title": title,
        "company_name": company,
        "description": text or None,
        "original_url": item.get("link"),
    }


def _wordpress(item: Item) -> Item:
    return {
        "title": single_line(item.get("title")) or "",
        "description": html_to_text(item.get("encoded") or item.get("description")),
        "published_at": parse_http_date(item.get("pubDate"), field_name="pubDate"),
        "original_url": item.get("link"),
    }


_LABELLED = re.compile(r"(Employer|Location):\s*([^\n]+)")


def _vuejobs(item: Item) -> Item:
    text = html_to_text(item.get("description")) or ""
    said = dict(_LABELLED.findall(text[:600]))
    places = [p.strip() for p in said.get("Location", "").split("|") if p.strip()]
    where = _place(places[0]) if len(places) == 1 else {"location_text": ", ".join(places)[:500]}
    countries = {_place(place).get("country_code") for place in places}
    if len(places) > 1 and len(countries) == 1:
        where["country_code"] = countries.pop()
    if work_mode_from_label(said.get("Location")) is WorkMode.REMOTE:
        where |= {"work_mode": WorkMode.REMOTE, "remote_scope": geo.UNSPECIFIED}
    return where | {
        "title": single_line(unescape(str(item.get("title") or ""))) or "",
        "company_name": single_line(said.get("Employer"), 240),
        "description": _LABELLED.sub("", text, count=2).strip() or None,
        "published_at": parse_http_date(item.get("pubDate"), field_name="pubDate"),
        "original_url": _no_query(item.get("link")),
    }


_ONBOARD_CATEGORIES = (
    "programming", "mobile-developer", "data-science-analytics", "machine-learning-ai",
    "sysadmin-devops-qa", "cybersecurity", "design-ux", "digital-marketing", "sales",
    "customer-support", "technical-support", "operations-management", "innovation-agile", "hr",
    "advertising-media", "education-coaching", "hardware-electronics", "other",
)  # fmt: skip
_ONBOARD_MODES = {
    "no_remote": WorkMode.ON_SITE,
    "hybrid": WorkMode.HYBRID,
    "remote_local": WorkMode.REMOTE,
    "fully_remote": WorkMode.REMOTE,
}


def _onboard_page(client: HttpJsonClient, board: Board, page: int) -> tuple[list[Any], bool]:
    """Page N is the N-th category's newest 100 jobs."""
    if page > len(_ONBOARD_CATEGORIES):
        raise ConnectorError("invalid_cursor", "malformed Get on Board cursor", retryable=False)
    url = f"{board.url}/{_ONBOARD_CATEGORIES[page - 1]}/jobs"
    params = {"per_page": 100, "page": 1, "expand": '["company","seniority"]'}
    body = require_dict(client.get_json(url, params), "jobs response")
    return require_list(body.get("data"), "data"), page < len(_ONBOARD_CATEGORIES)


def _attribute(job: Item, name: str) -> str | None:
    data = (job.get(name) or {}).get("data") or {}
    return single_line((data.get("attributes") or {}).get("name"), 240)


def _onboard(entry: Item) -> Item:
    job = require_dict(entry.get("attributes"), "job")
    countries = [c for c in job.get("countries") or [] if isinstance(c, str) and c != "Remote"]
    named = geo.country_list({"Brasil": "Brazil"}.get(c, c) for c in countries)
    mode = _ONBOARD_MODES.get(str(job.get("remote_modality")))
    published = job.get("published_at")
    text = [html_to_text(job.get(f)) for f in ("projects", "functions", "description", "desirable")]
    return {
        "title": single_line(job.get("title")) or "",
        "company_name": _attribute(job, "company"),
        "description": "\n\n".join(filter(None, text)) or None,
        "location_text": ", ".join(countries)[:500] or None,
        "country_code": single_country(named),
        "work_mode": mode,
        "remote_scope": geo.UNSPECIFIED if mode is WorkMode.REMOTE else None,
        "published_at": datetime.fromtimestamp(published, UTC)
        if isinstance(published, int) and 0 < published < 4_000_000_000
        else None,
        "original_url": (entry.get("links") or {}).get("public_url"),
        "metadata": {"seniority": _attribute(job, "seniority")},
    }


_DEVIT_MODES = {
    "office": WorkMode.ON_SITE, "hybrid": WorkMode.HYBRID, "remote": WorkMode.REMOTE,
}  # fmt: skip


def _devit_page(client: HttpJsonClient, board: Board, page: int) -> tuple[list[Any], bool]:
    jobs = require_list(client.get_json(board.url), "jobs")
    return [j for j in jobs if not (isinstance(j, dict) and j.get("isPaused"))], False


#: South, north, west and east end of the country: these boards also list jobs abroad and do
#: not say so. The one for the USA says "Canada" where it names the state.
_DEVIT_BOUNDS = {
    "GB": (49.8, 61.0, -8.7, 2.1),
    "DE": (47.2, 55.1, 5.8, 15.1),
    "CH": (45.8, 47.9, 5.9, 10.6),
}


def _devit_country(job: Item, home: str) -> str | None:
    """Where the job is: the board's own country unless the job says otherwise."""
    if home == "US" and job.get("stateCategory") == "Canada":
        return "CA"
    south, north, west, east = _DEVIT_BOUNDS.get(home, (-90, 90, -180, 180))
    latitude, longitude = job.get("latitude"), job.get("longitude")
    if latitude and isinstance(latitude, int | float) and isinstance(longitude, int | float):
        if not (south <= latitude <= north and west <= longitude <= east):
            return None
    return home


def _devit(home: str, currency: str, host: str) -> Callable[[Item], Item]:
    def read(job: Item) -> Item:
        country = _devit_country(job, home)
        mode = _DEVIT_MODES.get(str(job.get("workplace")))
        city = single_line(job.get("actualCity"), 160)
        low = amount(job.get("annualSalaryFrom"), field_name="annualSalaryFrom")
        high = amount(job.get("annualSalaryTo"), field_name="annualSalaryTo")
        pay: Item = {}
        # Pay is shown without a currency: abroad it could be another one.
        if country == home and high and (low is None or low <= high):
            pay = {
                "salary_min": low or None,
                "salary_max": high,
                "salary_currency": currency,
                "salary_period": "year",
            }
        where: Item = {"country_code": country}
        if mode is WorkMode.REMOTE:
            open_to = str(job.get("remoteType"))
            if country is None and open_to == "onlycountry":
                open_to = ""
            where = {
                "onlycountry": {
                    "country_code": country,
                    "remote_scope": geo.COUNTRIES,
                    "eligible_countries": (country,),
                },
                "anywhere": {"country_code": country, "remote_scope": geo.WORLDWIDE},
            }.get(open_to, where | {"remote_scope": geo.UNSPECIFIED})
        skills = [s for s in job.get("technologies") or [] if isinstance(s, str)]
        return (
            pay
            | where
            | {
                "title": single_line(job.get("name")) or "",
                "company_name": single_line(job.get("company"), 240),
                "location_text": ", ".join(
                    filter(None, (city, geo.country_name(country) if country else None))
                ),
                "city": city,
                "work_mode": mode,
                "employment_type": employment_type(job.get("jobType")),
                "skills": tuple(skills[:40]),
                "published_at": parse_timestamp(job.get("activeFrom"), field_name="activeFrom"),
                "original_url": f"https://{host}/jobs/{job.get('jobUrl')}",
                "metadata": {"level": single_line(job.get("expLevel"), 40)},
            }
        )

    return read


def _nhs_page(client: HttpJsonClient, board: Board, page: int) -> tuple[list[Any], bool]:
    root = client.get_xml(board.url, {"page": page, "sort": "publicationDateDesc"})
    items = xml_items(root, "vacancyDetails")
    for item, element in zip(items, root.iter("vacancyDetails"), strict=True):
        item["locations"] = " | ".join(e.text or "" for e in element.iter("location"))
    return items, bool(items)


def _nhs(job: Item) -> Item:
    places = [p.strip() for p in job.get("locations", "").split("|") if p.strip()]
    posted = job.get("postDate")
    try:
        # Fractions have nine digits, and the times are British.
        when = datetime.fromisoformat(posted[:19]).replace(tzinfo=ZoneInfo("Europe/London"))
    except (TypeError, ValueError):
        raise CandidateRejected(RejectionReason.INVALID_DATE, "postDate is not a date") from None
    return {
        "title": single_line(job.get("title")) or "",
        "company_name": single_line(job.get("employer"), 240),
        "description": html_to_text(job.get("description")),
        "location_text": ", ".join((*places, "United Kingdom"))[:500],
        "country_code": "GB",
        "published_at": when.astimezone(UTC),
        "closes_at": _end_of(_day(job.get("closeDate"), "closeDate")),
        "original_url": str(job.get("url") or "").replace("//beta.jobs.", "//www.jobs."),
        "metadata": {
            "summary_only": True,
            "stated_salary": single_line(job.get("salary"), 120),
            "contract": single_line(job.get("type"), 80),
        },
    }


def _singapore_page(client: HttpJsonClient, board: Board, page: int) -> tuple[list[Any], bool]:
    params = {"limit": 100, "page": page - 1, "sortBy": "new_posting_date"}
    body = require_dict(client.get_json(board.url, params), "jobs response")
    jobs = require_list(body.get("results"), "results")
    return jobs, len(jobs) == 100


def _singapore(job: Item) -> Item:
    facts = require_dict(job.get("metadata"), "metadata")
    employer = job.get("hiringCompany") or job.get("postedCompany") or {}
    hidden = facts.get("isHideEmployerName") or facts.get("isHideHiringEmployerName")
    kinds = [employment_type(k.get("employmentType")) for k in job.get("employmentTypes") or []]
    pay = job.get("salary") or {}
    fields: Item = {}
    monthly = (pay.get("type") or {}).get("salaryType") == "Monthly"
    if monthly and pay.get("maximum") and not facts.get("isHideSalary"):
        fields = {
            "salary_min": amount(pay.get("minimum"), field_name="salary"),
            "salary_max": amount(pay.get("maximum"), field_name="salary"),
            "salary_currency": "SGD",
            "salary_period": "month",
        }
    known = {k for k in kinds if k}
    return fields | {
        "title": single_line(job.get("title")) or "",
        "company_name": None if hidden else single_line(employer.get("name"), 240),
        "description": html_to_text(job.get("description")),
        "location_text": "Singapore",
        "country_code": "SG",
        "employment_type": known.pop() if len(known) == 1 else None,
        "published_at": _day(facts.get("newPostingDate"), "newPostingDate"),
        "closes_at": _end_of(_day(facts.get("expiryDate"), "expiryDate")),
        "original_url": facts.get("jobDetailsUrl"),
    }


_EXPIRES = re.compile(r"\s*-\s*Expiry Date:\s*(\d{4}-\d{2}-\d{2})\s*$")


def _vacancymail(item: Item) -> Item:
    headline = single_line(item.get("title")) or ""
    closes = _EXPIRES.search(headline)
    return {
        "title": _EXPIRES.sub("", headline).rstrip(" ."),
        "description": html_to_text(item.get("description")),
        "location_text": "Zimbabwe",
        "country_code": "ZW",
        "closes_at": _end_of(_day(closes[1], "expiry date")) if closes else None,
        "original_url": item.get("link"),
        "metadata": {"employer_in_text_only": True},
    }


def _at_employer(country: str) -> Callable[[Item], Item]:
    """Jobweb sites: "Title at Employer"."""

    def read(item: Item) -> Item:
        headline = single_line(item.get("title")) or ""
        title, _, company = headline.rpartition(" at ")
        if not title or _ROUND_UP.search(headline):
            raise _reject("announcement, not a single vacancy")
        if company.casefold().startswith(("reputable ", "a reputable ")):
            company = ""
        return {
            "title": title,
            "company_name": company or None,
            "description": html_to_text(item.get("encoded") or item.get("description")),
            "location_text": geo.country_name(country),
            "country_code": country,
            "published_at": parse_http_date(item.get("pubDate"), field_name="pubDate"),
            "original_url": item.get("link"),
        }

    return read


_DUTY_STATION = re.compile(r"Duty Station:\s*([^\n]{2,120})")


def _uganda(item: Item) -> Item:
    headline = single_line(item.get("title")) or ""
    title, _, company = headline.rpartition(" – ")
    title = re.sub(r"\s+Jobs$", "", title)
    if not title:
        raise _reject("the employer is not named")
    text = html_to_text(item.get("encoded") or item.get("description")) or ""
    station = _DUTY_STATION.search(text)
    where = _place(single_line(station[1], 120)) if station else {}
    if where.get("country_code") is None:
        # The site also carries posts abroad, so a country is claimed only when stated.
        where = {"location_text": where.get("location_text")}
    return where | {
        "title": title,
        "company_name": company,
        "description": text or None,
        "published_at": parse_http_date(item.get("pubDate"), field_name="pubDate"),
        "original_url": item.get("link"),
    }


def _science_page(client: HttpJsonClient, board: Board, page: int) -> tuple[list[Any], bool]:
    items, _ = _rss(client, board, 1)
    for item in items:
        found = re.search(r"/job/(\d+)/", str(item.get("link")))
        item["id"] = found[1] if found else ""
    return items, False


def _science(item: Item) -> Item:
    """ "Employer: Title"; the text starts with the stated pay."""
    company, _, title = (single_line(item.get("title")) or "").partition(": ")
    if not title:
        raise _reject("the employer is not named")
    return {
        "title": title,
        "company_name": company.strip(),
        "description": html_to_text(item.get("description")),
        "published_at": parse_http_date(item.get("pubDate"), field_name="pubDate"),
        "original_url": _no_query(item.get("link")),
        "metadata": {"summary_only": True},
    }


def _euraxess(item: Item) -> Item:
    return {
        "title": single_line(item.get("title")) or "",
        "company_name": single_line(item.get("creator"), 240),
        "description": html_to_text(item.get("description")),
        "published_at": parse_http_date(item.get("pubDate"), field_name="pubDate"),
        "original_url": item.get("link"),
        "metadata": {"summary_only": True},
    }


SILENT = "Not confirmed: no terms about reusing the feed were found"


def _devitjobs(key: str, name: str, host: str, country: str, currency: str) -> Board:
    page_host = "devitjobs.com" if country == "US" else host
    return Board(
        key, name, f"https://{host}/api/jobsLight", _devit_page,
        _devit(country, currency, page_host), page_host,
        "Developer jobs in the USA and Canada" if country == "US"
        else f"Developer jobs in {geo.country_name(country)}",
        "Not confirmed: the terms page has no text that can be read without its scripts",
        terms_url=f"https://{host}/terms", id_field="_id", hours=12, family="devitjobs",
    )  # fmt: skip


BOARDS: tuple[Board, ...] = (
    Board(
        "teachingvacancies", "Teaching Vacancies (GOV.UK)",
        "https://teaching-vacancies.service.gov.uk/api/v1/jobs.json",
        _teaching_page, _teaching, "teaching-vacancies.service.gov.uk",
        "Schools and colleges in England",
        "Open Government Licence; no fee may be charged for contacting, interviewing or hiring",
        terms_url="https://teaching-vacancies.service.gov.uk/pages/terms-and-conditions",
        id_field="url", pages=5, hours=12, newest_days=7,
    ),
    Board(
        "nycjobs", "Jobs NYC (NYC Open Data)",
        "https://data.cityofnewyork.us/resource/kpav-sd4t.json",
        _nyc_page, _nyc, "cityjobs.nyc.gov",
        "City government jobs in New York, open to the public",
        "Open data: city law allows no licence requirement or limits on use",
        terms_url="https://opendata.cityofnewyork.us/open-data-law/",
        id_field="job_id", pages=5, hours=24,
    ),
    Board(
        "pythonorg", "Python Job Board", "https://www.python.org/jobs/feed/rss/",
        _rss, _python, "www.python.org", "Python jobs worldwide; the newest 20",
        "Posts are licensed to all users of the site to reproduce, distribute and display",
        terms_url="https://www.python.org/about/legal/",
        held_back="Held back: 3 of the 20 jobs in its feed led to missing pages on 24 December "
        "2026, and it gives no dates",
    ),
    Board(
        "workingnomads", "Working Nomads", "https://www.workingnomads.com/api/exposed_jobs/",
        _json_list, _working_nomads, "www.workingnomads.com", "Remote jobs worldwide",
        "Not confirmed: the page about the API could not be read", id_field="url",
    ),
    Board(
        "golangprojects", "Golangprojects", "https://www.golangprojects.com/rss.xml",
        _rss, _golang, "www.golangprojects.com", "Go jobs, many of them remote",
        "Not confirmed: the terms do not mention the feed",
        terms_url="https://www.golangprojects.com/terms.html", id_field="link",
    ),
    Board(
        "wordpressjobs", "WordPress Jobs", "https://jobs.wordpress.net/feed/",
        _rss, _wordpress, "jobs.wordpress.net", "WordPress jobs worldwide; employer in the text",
        SILENT, terms_url="https://jobs.wordpress.net/faq/",
    ),
    Board(
        "vuejobs", "VueJobs", "https://app.vuejobs.com/feed/posts",
        _rss, _vuejobs, "vuejobs.com", "Developer jobs worldwide", SILENT, hours=12,
    ),
    Board(
        "getonboard", "Get on Board", "https://www.getonbrd.com/api/v0/categories",
        _onboard_page, _onboard, "www.getonbrd.com",
        "Technology jobs in Latin America, mostly in Spanish",
        "Not confirmed: a public API is offered; its terms could not be read",
        id_field="id", pages=len(_ONBOARD_CATEGORIES), hours=12,
    ),
    _devitjobs("devitjobs-uk", "DevITjobs UK", "devitjobs.uk", "GB", "GBP"),
    _devitjobs("devitjobs-us", "DevITjobs US", "devitjobs.com", "US", "USD"),
    _devitjobs("devitjobs-de", "GermanTechJobs", "germantechjobs.de", "DE", "EUR"),
    _devitjobs("devitjobs-ch", "SwissDevJobs", "swissdevjobs.ch", "CH", "CHF"),
    Board(
        "nhsjobs", "NHS Jobs", "https://www.jobs.nhs.uk/api/v1/search_xml",
        _nhs_page, _nhs, "www.jobs.nhs.uk", "Health service jobs in England and Wales",
        "Not confirmed: the terms page showed no text about reuse",
        terms_url="https://www.jobs.nhs.uk/candidate/terms-and-conditions",
        id_field="reference", pages=30, hours=6, newest_days=7,
    ),
    Board(
        "mycareersfuture", "MyCareersFuture", "https://api.mycareersfuture.gov.sg/v2/jobs",
        _singapore_page, _singapore, "www.mycareersfuture.gov.sg", "Singapore",
        "Not confirmed: the terms page has no text that can be read without its scripts",
        terms_url="https://www.mycareersfuture.gov.sg/terms-of-use",
        id_field="uuid", pages=5, hours=6, newest_days=7,
    ),
    Board(
        "euraxess", "EURAXESS", "https://euraxess.ec.europa.eu/job-feed",
        _rss, _euraxess, "euraxess.ec.europa.eu",
        "Research jobs in Europe; the newest 20",
        "Not confirmed: Commission content may be reused, adverts belong to third parties",
    ),
    Board(
        "naturecareers", "Nature Careers", "https://www.nature.com/naturecareers/jobsrss/",
        _science_page, _science, "www.nature.com", "Science jobs worldwide; 20 at a time",
        SILENT, id_field="id", family="sciencefeeds",
    ),
    Board(
        "sciencecareers", "Science Careers", "https://jobs.sciencecareers.org/jobsrss/",
        _science_page, _science, "jobs.sciencecareers.org",
        "Science jobs worldwide; 20 at a time", SILENT, id_field="id", family="sciencefeeds",
    ),
    Board(
        "vacancymail", "Vacancy Mail", "https://vacancymail.co.zw/feed/",
        _rss, _vacancymail, "vacancymail.co.zw", "Zimbabwe; employer in the text only", SILENT,
        hours=3, newest_days=7,
    ),
    Board(
        "jobweb-ke", "Jobweb Kenya", "https://jobwebkenya.com/feed/?post_type=job_listing",
        _rss, _at_employer("KE"), "jobwebkenya.com", "Kenya", SILENT,
        pages=3, hours=3, family="jobweb",
    ),
    Board(
        "jobweb-gh", "Jobweb Ghana", "https://jobwebghana.com/feed/?post_type=job_listing",
        _rss, _at_employer("GH"), "jobwebghana.com", "Ghana", SILENT,
        pages=3, hours=3, family="jobweb",
    ),
    Board(
        "ugandanjobline", "The Ugandan Jobline", "https://theugandanjobline.com/feed",
        _rss, _uganda, "theugandanjobline.com", "Uganda", SILENT, pages=3, hours=3,
    ),
)  # fmt: skip

REVIEWED_ON = date(2026, 12, 24)


def _descriptor(board: Board) -> ConnectorDescriptor:
    return ConnectorDescriptor(
        provider_family=board.provider_family,
        source_key=board.key,
        display_name=board.name,
        kind=SourceKind.LIVE,
        authorization_status=AuthorizationStatus.PENDING_REVIEW,
        policy=SourcePolicy(
            provider=board.name,
            access_method=f"Public feed or API without a key, GET {httpx.URL(board.url).path}",
            terms_url=board.terms_url,
            attribution_required=True,
            attribution_text=board.name,
            attribution_url=f"https://{board.page_host}",
            retention_policy="Not stated; closed at the stated date, never for leaving the feed",
            commercial_use=board.commercial_use,
            geographic_coverage=board.covers,
            rate_limit_notes=f"No limit published; at most {board.pages} requests every "
            f"{board.hours} hours",
            review_reference="docs/SOURCES.md#boards-read-through-one-connector",
            terms_reviewed_on=REVIEWED_ON.isoformat(),
            close_when_unseen=False,
            feed_window_days=board.newest_days,
        ),
        base_url=board.url,
        rate_limit_per_minute=20,
        urls_identify_jobs=True,
        min_run_interval_seconds=board.hours * 3600,
        max_requests_per_run=board.pages + 5,
    )


def feed_board_connectors(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> list[Registration]:
    def entry(board: Board) -> Registration:
        client = default_client_factory(settings, frozenset({board.host}), transport=transport)
        return register(_descriptor(board), lambda d: FeedBoardConnector(d, board, client))

    return [entry(board) for board in BOARDS]

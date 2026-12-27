"""Boards with a public feed or open API, one :class:`Board` record each.

A record says where the feed is, how to read a page and how one entry becomes a
job; :class:`FeedBoardConnector` does the rest the same way for all of them. Three
are published for anyone to reuse: Teaching Vacancies (Open Government Licence),
Jobs NYC (New York City's open data law) and the Python Job Board (its legal page
licenses posts to every user of the site). The others answer without a key, but
their publishers have not said whether a job board may store and show the jobs;
see ``approvals.OPEN_PERMISSIONS``, ``approvals.OWNER_DECISIONS`` and
docs/SOURCE_PERMISSIONS.md.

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
    #: A server that knows only one type answers an error when a list of XML types is asked for.
    any_type: bool = False
    #: Requests a run may add to read single jobs.
    details: int = 0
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
    root = client.get_xml(str(url), accept="*/*") if board.any_type else client.get_xml(str(url))
    items = [
        {name.rpartition("}")[2]: value for name, value in item.items()}
        for item in xml_items(root, "item")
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

_POSTED = re.compile(r'<time[^>]*\bdatetime="([^"]+)"')


def _python_page(client: HttpJsonClient, board: Board, page: int) -> tuple[list[Any], bool]:
    """The feed gives no dates and keeps jobs whose page is gone, so each page is read."""
    items, _ = _rss(client, board, 1)
    found: list[Any] = []
    for item in items:
        try:
            detail = client.get_text(own_page(item.get("link"), board.page_host))
        except CandidateRejected:
            found.append(item)  # refused, and counted, when it is read
            continue
        except ConnectorError as error:
            if error.code == "not_found":
                continue
            raise
        posted = _POSTED.search(detail)
        found.append(item | {"posted": posted[1] if posted else None})
    return found, False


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
        "published_at": parse_timestamp(item.get("posted"), field_name="posted"),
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


#: These feeds keep adverts for up to a year and never say when one ends.
_UNDATED_END = timedelta(days=90)


def _recent(item: Item) -> datetime | None:
    posted = parse_http_date(item.get("pubDate"), field_name="pubDate")
    if posted and posted < datetime.now(UTC) - _UNDATED_END:
        raise _reject("old advert without a closing date")
    return posted


def _authentic(item: Item) -> Item:
    title, _, company = (single_line(item.get("title")) or "").rpartition(" at ")
    if not title:
        raise _reject("the employer is not named")
    return {
        "title": title,
        "company_name": company[:240],
        "description": html_to_text(item.get("description")),
        "published_at": _recent(item),
        "original_url": item.get("link"),
        "metadata": {"summary_only": True},
    }


def _django(item: Item) -> Item:
    company = single_line(item.get("company"), 240)
    title = single_line(item.get("title")) or ""
    if company:
        title = title.removesuffix(f" at {company}").rstrip()
    label = single_line(item.get("location"), 500)
    mode = work_mode_from_label(item.get("work_mode"))
    if mode is WorkMode.REMOTE:
        who = re.sub(r"^remote\b[\s,:()–-]*|\)$", "", label or "", flags=re.IGNORECASE)
        where = _remote(who or None) | {"location_text": label}
    else:
        where = _place(label) | {"work_mode": mode}
    return where | {
        "title": title,
        "company_name": company,
        "description": html_to_text(item.get("description")),
        "employment_type": employment_type(item.get("employment_type")),
        "published_at": _recent(item),
        "original_url": item.get("link"),
        "metadata": {"category": single_line(item.get("category"), 80)},
    }


def _crypto_page(client: HttpJsonClient, board: Board, page: int) -> tuple[list[Any], bool]:
    """Here ``dc:creator`` is the employer, not a person."""
    items = [
        {name.rpartition("}")[2]: value for name, value in item.items()}
        for item in xml_items(client.get_xml(board.url), "item")
    ]
    for item in items:
        item["company"] = item.pop("creator", None)
    return items, False


def _crypto(item: Item) -> Item:
    label = single_line(item.get("location"), 500)
    names = [n.strip() for n in (label or "").split(",") if n.strip()]
    countries = {code for n in names if (code := geo.country_code(n))}
    fields: Item = {"location_text": label}
    if len(countries) == 1 and len(names) == 1:
        fields["country_code"] = countries.pop()
    elif label:
        fields |= {k: v for k, v in _place(label).items() if len(countries) < 2}
    if label and re.search(r"\bremote\b", label, re.IGNORECASE):
        fields |= {"work_mode": WorkMode.REMOTE, "remote_scope": geo.UNSPECIFIED}
    return fields | {
        "title": single_line(unescape(str(item.get("title") or ""))) or "",
        "company_name": single_line(item.get("company"), 240),
        "description": html_to_text(item.get("description")),
        "original_url": item.get("link"),
    }


_ELIXIR = re.compile(r"Job (place|type|location):\s*([^\n]*)")


def _elixir(item: Item) -> Item:
    text = html_to_text(item.get("description")) or ""
    said = {name: value.strip() for name, value in _ELIXIR.findall(text[:400])}
    where = _place(said.get("location"))
    if said.get("place") == "Remote":
        who = re.sub(r"^remote[\s,:-]*", "", said.get("location", ""), flags=re.IGNORECASE)
        where = _remote(who or None) | {"location_text": said.get("location") or "Remote"}
    elif said.get("place") == "Onsite":
        where["work_mode"] = WorkMode.ON_SITE
    return where | {
        "title": single_line(item.get("title")) or "",
        "description": _ELIXIR.sub("", text, count=3).strip() or None,
        "employment_type": employment_type(said.get("type")),
        "published_at": _recent(item),
        "original_url": item.get("link"),
        "metadata": {"employer_in_text_only": True},
    }


def _wordpress(item: Item) -> Item:
    return {
        "title": single_line(item.get("title")) or "",
        "description": html_to_text(item.get("encoded") or item.get("description")),
        "published_at": parse_http_date(item.get("pubDate"), field_name="pubDate"),
        "original_url": item.get("link"),
    }


_LABELLED = re.compile(r"(Employer|Location):\s*([^\n]+)")


#: The feed carries a job a week after the board posts it and gives that later time: the
#: job pages state a date exactly seven days earlier (19 of 19 compared on 2026-12-25).
_VUEJOBS_DELAY = timedelta(days=7)


def _vuejobs(item: Item) -> Item:
    shown = parse_http_date(item.get("pubDate"), field_name="pubDate")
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
        "published_at": shown - _VUEJOBS_DELAY if shown else None,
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


_SINGAPORE = ZoneInfo("Asia/Singapore")


def _singapore_day(value: Any, field: str) -> datetime | None:
    """Midnight in Singapore: read as UTC, a new job would be dated up to 8 hours ahead."""
    day = _day(value, field)
    return day.replace(tzinfo=_SINGAPORE).astimezone(UTC) if day else None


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
        "published_at": _singapore_day(
            # newPostingDate moves when the employer reposts the advert.
            facts.get("originalPostingDate"),
            "originalPostingDate",
        ),
        "closes_at": _end_of(_singapore_day(facts.get("expiryDate"), "expiryDate")),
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


# -- Nigeria ---------------------------------------------------------------------------

_LAGOS = ZoneInfo("Africa/Lagos")
_OPENINGS = re.compile(r"\s*(?:[-–]\s*|\()(\d+)\s+(?:openings?|positions?)\)?\s*$", re.IGNORECASE)
#: Posts that collect applications in advance or serve people already chosen.
_NOT_A_JOB = re.compile(
    r"\bexpressions? of interest\b|\((?:EOI|RFP|RFQ)\)|\b(?:invitation (?:to|for)|request for)\s+"
    r"(?:bid|tender|proposal|quotation)s?\b|\bscholarships?\b",
    re.IGNORECASE,
)
_ITS_PLACE = re.compile(r"^[^\S\n]*Locations?:[^\S\n]*([^\n]{2,120})$", re.MULTILINE)
_LAST_NUMBER = re.compile(r"-(\d+)/?$")


def _in_nigeria(place: str | None) -> str:
    return f"{place}, Nigeria" if place and "nigeria" not in place.casefold() else "Nigeria"


def _jobzilla_page(client: HttpJsonClient, board: Board, page: int) -> tuple[list[Any], bool]:
    items, _ = _rss(client, board, 1)
    for item in items:
        found = _LAST_NUMBER.search(str(item.get("link")))
        item["id"] = found[1] if found else None
    return items, False


def _jobzilla(item: Item) -> Item:
    headline = single_line(item.get("title")) or ""
    if _NOT_A_JOB.search(headline):
        raise _reject("announcement, not a single vacancy")
    several = _OPENINGS.search(headline)
    headline = _OPENINGS.sub("", headline)
    title, _, employer = headline.rpartition(" at ")
    if not title:
        title, _, employer = headline.rpartition(" - ")
    if not title:  # nobody is named: the job is kept, and no employer is claimed
        title, employer = headline, ""
    text = html_to_text(item.get("description"))
    place = _ITS_PLACE.search(text or "")
    try:
        # The site gives no zone; it is run in Nigeria.
        posted = datetime.strptime(str(item.get("pubDate")).strip(), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        raise CandidateRejected(RejectionReason.INVALID_DATE, "pubDate is not a time") from None
    return {
        "title": title,
        "company_name": re.sub(r"^the\s+", "", employer, flags=re.IGNORECASE)[:240] or None,
        "description": text,
        "location_text": _in_nigeria(single_line(place[1], 120) if place else None),
        "country_code": "NG",
        "published_at": posted.replace(tzinfo=_LAGOS).astimezone(UTC),
        "original_url": item.get("link"),
        "metadata": {"summary_only": True, "openings": several[1] if several else None},
    }


def _myjobnigeria(item: Item) -> Item:
    """ "Receptionist via Jobvet Services – Lokogoma, Abuja": title, who posts it, place."""
    headline, _, place = (single_line(item.get("title")) or "").rpartition(" – ")
    title, posts = headline or place, ""
    if not headline:
        place = ""
    at, word = max((title.rfind(word), word) for word in (" at ", " via "))
    if at > 0:
        title, posts = title[:at], title[at + len(word) :]
    return {
        "title": title.strip(),
        # "via" names the recruiter: who the employer is, the board does not say.
        "company_name": posts.strip()[:240] or None,
        "description": html_to_text(item.get("description")),
        "location_text": _in_nigeria(place.strip()[:160] or None),
        "country_code": "NG",
        "published_at": parse_http_date(item.get("pubDate"), field_name="pubDate"),
        "original_url": item.get("link"),
        "metadata": {
            "summary_only": True,
            "through_recruiter": (at > 0 and word == " via ") or None,
        },
    }


_NELEX_LAST = re.compile(r"/jobs\?page=(\d+)")
_NELEX_CARD = re.compile(
    r'<h4><a href="https://nelex\.gov\.ng/job/(?P<id>[\w.-]+)">(?P<title>[^<]+)</a></h4>'
    r'(?P<rest>.*?)(?=<div class="job-list">|\Z)',
    re.DOTALL,
)
_NELEX_PLACE = re.compile(r'data-feather="map-pin"></i>\s*<small>([^<]+)</small>')
_NELEX_KIND = re.compile(r'data-feather="clock"></i>([^<]+)</a>')
_NELEX_POSTED = re.compile(r'data-feather="clock"></i>\s*([A-Z][a-z]{2} \d{1,2}, \d{4})\s*<')
_NELEX_PAY = re.compile(r"\(NGN\)\s*(\d+)\s*-\s*(\d+)\s*/\s*(\w+)")
#: The exchange never removes an advert, and few say when they end.
_NELEX_KEEP = timedelta(days=60)


def _nelex_page(client: HttpJsonClient, board: Board, page: int) -> tuple[list[Any], bool]:
    """The exchange has no feed and lists its oldest adverts first: read from the end."""
    pages = [int(n) for n in _NELEX_LAST.findall(client.get_text(board.url))]
    number = max(pages, default=1) - page + 1
    if number < 1:
        return [], False
    cards = list(_NELEX_CARD.finditer(client.get_text(board.url, {"page": number})))
    if not cards and page == 1:
        raise ConnectorError("invalid_response", "no jobs on the NELEX page", retryable=False)
    oldest = datetime.now(UTC) - _NELEX_KEEP
    items: list[Any] = []
    for card in reversed(cards):
        url = f"https://{board.page_host}/job/{card['id']}"
        try:
            detail = client.get_text(url)
        except ConnectorError as error:
            if error.code == "not_found":
                continue  # withdrawn since the list was read
            raise
        posted = _NELEX_POSTED.search(detail)
        day = _day(posted[1], "date", "%b %d, %Y") if posted else None
        if day is None or day < oldest:
            return items, False
        place, kind = _NELEX_PLACE.search(card["rest"]), _NELEX_KIND.search(card["rest"])
        pay = _NELEX_PAY.search(detail)
        items.append(
            {
                "id": card["id"],
                "title": unescape(card["title"]),
                "link": url,
                "posted": posted[1] if posted else None,
                "place": unescape(place[1]) if place else None,
                "kind": kind[1] if kind else None,
                "pay": list(pay.groups()) if pay else None,
            }
        )
    return items, True


def _nelex(item: Item) -> Item:
    headline = single_line(item.get("title")) or ""
    title, _, employer = headline.rpartition(" at ")
    result: Item = {
        "title": title or headline,
        # Unnamed: the exchange itself is not the employer.
        "company_name": employer[:240] or None if title else None,
        "location_text": _in_nigeria(single_line(item.get("place"), 120)),
        "country_code": "NG",
        "employment_type": employment_type(item.get("kind")),
        "published_at": _day(item.get("posted"), "date", "%b %d, %Y"),
        "original_url": item["link"],
        "metadata": {"summary_only": True},
    }
    low, high, period = item.get("pay") or ("0", "0", "")
    if int(high) >= int(low) > 0 and period == "Monthly":
        result |= {
            "salary_min": amount(low, field_name="pay"),
            "salary_max": amount(high, field_name="pay"),
            "salary_currency": "NGN",
            "salary_period": "month",
        }
    return result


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
        _python_page, _python, "www.python.org", "Python jobs worldwide; the newest 20",
        "Posts are licensed to all users of the site to reproduce, distribute and display",
        terms_url="https://www.python.org/about/legal/", details=20,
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
    Board(
        "djangojobs", "DjangoJobs", "https://djangojobs.net/feed.xml",
        _rss, _django, "djangojobs.net", "Python and Django jobs worldwide; the newest 100",
        SILENT, terms_url="https://djangojobs.net/terms", hours=12,
    ),
    Board(
        "elixirjobs", "Elixir Jobs", "https://elixirjobs.net/rss",
        _rss, _elixir, "elixirjobs.net", "Elixir jobs worldwide; employer in the text only",
        SILENT, terms_url="https://elixirjobs.net/terms-and-conditions", hours=12, any_type=True,
    ),
    # Listed on the owner's decision, as a search result only (approvals.OWNER_DECISIONS).
    Board(
        "jobzilla", "Jobzilla Nigeria", "https://www.jobzilla.ng/feed",
        _jobzilla_page, _jobzilla, "www.jobzilla.ng",
        "Nigeria; the newest 200, with the start of each text", SILENT, id_field="id", hours=6,
    ),
    Board(
        "myjobnigeria", "MyJobNigeria", "https://www.myjobnigeria.com/feed/",
        _rss, _myjobnigeria, "www.myjobnigeria.com", "Nigeria; about 470 recent jobs",
        "Not confirmed: the terms forbid storing or showing its content without written permission",
        terms_url="https://www.myjobnigeria.com/terms-of-use/", hours=6,
    ),
    Board(
        "authenticjobs", "Authentic Jobs", "https://authenticjobs.com/job-feed.xml",
        _rss, _authentic, "authenticjobs.com", "Design and technology jobs, mostly United States",
        "Not confirmed: the terms do not mention the feed",
        terms_url="https://authenticjobs.com/terms/", hours=12,
    ),
    Board(
        "cryptojobslist", "CryptoJobsList", "https://api.cryptojobslist.com/jobs.rss",
        _crypto_page, _crypto, "cryptojobslist.com", "Crypto jobs worldwide; the newest 100",
        "Not confirmed: the feed is marked all rights reserved", hours=12,
    ),
    Board(
        "nelex", "National Electronic Labour Exchange (NELEX)", "https://nelex.gov.ng/jobs",
        _nelex_page, _nelex, "nelex.gov.ng", "Nigeria: the labour ministry's exchange",
        "Not confirmed: no terms page was found", id_field="id", pages=4, hours=24,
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
            rate_limit_notes=f"No limit published; at most {board.pages + board.details} requests "
            f"every {board.hours} hours",
            review_reference="docs/SOURCES.md#boards-read-through-one-connector",
            terms_reviewed_on=REVIEWED_ON.isoformat(),
            close_when_unseen=False,
            feed_window_days=board.newest_days,
        ),
        base_url=board.url,
        rate_limit_per_minute=20,
        urls_identify_jobs=True,
        min_run_interval_seconds=board.hours * 3600,
        max_requests_per_run=board.pages + board.details + 5,
    )


def feed_board_connectors(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> list[Registration]:
    def entry(board: Board) -> Registration:
        client = default_client_factory(settings, frozenset({board.host}), transport=transport)
        return register(_descriptor(board), lambda d: FeedBoardConnector(d, board, client))

    return [entry(board) for board in BOARDS]

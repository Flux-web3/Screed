"""Boards added on 2026-12-24. No network: every response is a small fictional
record in the publisher's real format (USAJOBS and web3.career: the format in their
documentation)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest

from screed_api import geo
from screed_api.config import Settings
from screed_api.ingestion.connectors import build_default_registry
from screed_api.ingestion.connectors.african_boards import (
    MYJOBMAG_SITES,
    african_board_connectors,
)
from screed_api.ingestion.connectors.open_boards import open_board_connectors
from screed_api.ingestion.contracts import (
    CandidateRejected,
    ConnectorError,
    FetchContext,
    JobCandidate,
    RejectionReason,
    SourceConnector,
    SourceKind,
    WorkMode,
)
from screed_api.ingestion.http import HttpJsonClient
from screed_api.ingestion.registry import not_runnable_reason
from screed_api.models import Source

KEYS: dict[str, Any] = {
    "web3career_api_token": "w3-secret-token",
    "usajobs_api_key": "usa-secret-key",
    "usajobs_email": "ops@screed.example",
}


class Server:
    def __init__(self, reply: Any) -> None:
        self.reply = reply
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        reply = self.reply(request) if callable(self.reply) else self.reply
        if isinstance(reply, httpx.Response):
            return reply
        if isinstance(reply, str):
            return httpx.Response(200, text=reply)
        return httpx.Response(200, json=reply)


def connector(key: str, reply: Any, **values: Any) -> tuple[SourceConnector, Server]:
    server = Server(reply)
    settings = Settings(_env_file=None, environment="test", **{**KEYS, **values})
    transport = httpx.MockTransport(server)
    pairs = open_board_connectors(settings, transport=transport) + african_board_connectors(
        settings, transport=transport
    )
    return {d.source_key: make for d, make in pairs}[key](), server


def walk(source: SourceConnector) -> list[Any]:
    listings, cursor = [], None
    while True:
        page = source.fetch_page(cursor, FetchContext("test"))
        listings += page.listings
        cursor = page.next_cursor
        if cursor is None:
            return listings


def only(source: SourceConnector) -> JobCandidate:
    [listing] = source.fetch_page(None, FetchContext("test")).listings
    return source.normalize(listing)


def refused(source: SourceConnector) -> RejectionReason:
    with pytest.raises(CandidateRejected) as caught:
        only(source)
    return caught.value.reason


# --- Remote First Jobs ----------------------------------------------------------------


def rfj_job(**changes: Any) -> dict[str, Any]:
    return {
        "id": "support-engineer-1",
        "url": "https://remotefirstjobs.com/companies/example/jobs/support-engineer-1",
        "company_name": "Example Corp",
        "title": "Support Engineer",
        "category": "support",
        "seniority": "middle",
        "description": "<p>Help &amp; support.</p>",
        "salary_min": 0,
        "salary_max": 0,
        "locations": [],
        "published_at": "2026-12-23T05:57:36",
        **changes,
    }


def rfj(*jobs: Any) -> dict[str, Any]:
    return {"page": 0, "jobs_count": len(jobs), "jobs": list(jobs)}


@pytest.mark.parametrize(
    ("places", "scope", "countries", "country"),
    [
        ([], geo.UNSPECIFIED, (), None),
        ([""], geo.UNSPECIFIED, (), None),
        (["Nigeria"], geo.COUNTRIES, ("NG",), "NG"),
        (["Kenya", "Ghana"], geo.COUNTRIES, ("GH", "KE"), None),
        # Three is the most the API gives, so more countries may be missing.
        (["Kenya", "Ghana", "France"], geo.UNSPECIFIED, (), None),
    ],
)
def test_rfj_states_only_the_eligibility_it_was_given(
    places: list[str], scope: str, countries: tuple[str, ...], country: str | None
) -> None:
    source, _ = connector("remotefirstjobs", rfj(rfj_job(locations=places)))
    job = only(source)
    assert (job.remote_scope, job.eligible_countries, job.country_code) == (
        scope,
        countries,
        country,
    )
    assert job.work_mode is WorkMode.REMOTE
    assert job.published_at == datetime(2026, 12, 23, 5, 57, 36, tzinfo=UTC)
    assert job.description == "Help & support."


def test_rfj_keeps_unrestricted_and_african_jobs_only() -> None:
    jobs = [
        rfj_job(id="open", locations=[]),
        rfj_job(id="us", locations=["United States"]),
        rfj_job(id="eg", locations=["Egypt", "France"]),
        rfj_job(id="in", locations=["India"]),
        rfj_job(id="odd", locations=["Atlantis"]),  # not understood: kept, never guessed
        "broken",
    ]
    source, _ = connector("remotefirstjobs", rfj(*jobs), himalayas_countries=["in"])
    kept = [x.external_id for x in source.fetch_page(None, FetchContext("test")).listings]
    assert kept == ["open", "eg", "in", "odd", None]


def test_rfj_reads_the_newest_pages_then_each_country_and_stops() -> None:
    full = [rfj_job(id=str(n), locations=["United States"]) for n in range(100)]

    def reply(request: httpx.Request) -> Any:
        return rfj(*full) if request.url.params["query"] == "" else rfj(rfj_job())

    source, server = connector("remotefirstjobs", reply, himalayas_countries=["ng", "za"])
    walk(source)
    asked = [(r.url.params["query"], int(r.url.params["page"])) for r in server.requests]
    assert asked == [("", n) for n in range(5)] + [("nigeria", 0), ("south africa", 0)]


def test_rfj_salary_without_currency_is_not_a_salary() -> None:
    source, _ = connector("remotefirstjobs", rfj(rfj_job(salary_min=50000, salary_max=70000)))
    job = only(source)
    assert job.salary_min is None and job.salary_currency is None
    assert job.source_metadata["unlabelled_salary"] == {"salary_min": 50000, "salary_max": 70000}


@pytest.mark.parametrize("cursor", ["x", "9|0", "0|x", "|"])
def test_rfj_refuses_a_malformed_cursor(cursor: str) -> None:
    source, server = connector("remotefirstjobs", rfj())
    with pytest.raises(ConnectorError):
        source.fetch_page(cursor, FetchContext("test"))
    assert not server.requests


# --- Real Work From Anywhere ----------------------------------------------------------


def rwfa(
    text: str = "Join us.", link: str = "https://www.realworkfromanywhere.com/jobs/x-1"
) -> str:
    # The bare "&" in the image address is what the real feed contains.
    return f"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><item>
<title><![CDATA[R&amp;D Lead at Example &amp; Co]]></title>
<description><![CDATA[<p>{text}</p>]]></description>
<link>{link}</link><guid>https://www.realworkfromanywhere.com/jobs/x-1</guid>
<pubDate>Thu, 17 Dec 2026 14:55:01 GMT</pubDate><author><![CDATA[Example & Co]]></author>
<enclosure url="https://img.example/favicon?client=SOCIAL&type=FAVICON&size=64" type="image/png"/>
</item></channel></rss>"""


def test_rwfa_reads_a_feed_with_bare_ampersands() -> None:
    source, _ = connector("realworkfromanywhere", rwfa())
    job = only(source)
    assert (job.title, job.company_name) == ("R&D Lead", "Example & Co")
    assert (job.remote_scope, job.location_text) == (geo.WORLDWIDE, "Worldwide")
    assert job.original_url == "https://www.realworkfromanywhere.com/jobs/x-1"


@pytest.mark.parametrize(
    "text",
    [
        "Based in the US, able to travel.",
        "Open to candidates based in the United States.",
        "This role is EU-only.",
        "You must be authorized to work in Canada.",
    ],
)
def test_rwfa_does_not_call_a_restricted_advert_worldwide(text: str) -> None:
    source, _ = connector("realworkfromanywhere", rwfa(text))
    job = only(source)
    assert (job.remote_scope, job.location_text) == (geo.UNSPECIFIED, None)


def test_rwfa_refuses_a_link_to_another_site() -> None:
    source, _ = connector("realworkfromanywhere", rwfa(link="https://evil.example/x"))
    assert refused(source) is RejectionReason.INVALID_URL


def client_for(body: str) -> HttpJsonClient:
    return HttpJsonClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text=body)),
        allowed_hosts=frozenset({"feed.example"}),
    )


def test_ampersand_repair_is_optional_and_changes_nothing_else() -> None:
    body = "<a><b>x?p=1&q=2 &lt;ok&gt; &#8211;</b><c><![CDATA[1 & 2 &amp; 3]]></c></a>"
    with pytest.raises(ConnectorError) as caught:
        client_for(body).get_xml("https://feed.example/")
    assert caught.value.code == "invalid_response"
    root = client_for(body).get_xml("https://feed.example/", repair_ampersands=True)
    assert root.findtext("b") == "x?p=1&q=2 <ok> –"
    assert root.findtext("c") == "1 & 2 &amp; 3"
    with pytest.raises(ConnectorError):  # a DTD is refused all the same
        client_for('<!DOCTYPE a [<!ENTITY z "z">]><a>&z;</a>').get_xml(
            "https://feed.example/", repair_ampersands=True
        )


def test_an_html_entity_in_one_advert_does_not_lose_the_feed() -> None:
    body = (
        "<rss><item><t>Nurse &ndash; Lagos &amp; Abuja &lt;b&gt;</t></item>"
        "<item><t>Night shift &mdash; any hour</t></item>"
        "<item><t><![CDATA[a &mdash; b]]></t></item></rss>"
    )
    root = client_for(body).get_xml("https://feed.example/")
    assert [t.text for t in root.iter("t")] == [
        "Nurse \u2013 Lagos & Abuja <b>",
        "Night shift \u2014 any hour",
        "a &mdash; b",
    ]
    with pytest.raises(ConnectorError, match="invalid XML"):
        client_for("<rss><t>&nosuchname;</t></rss>").get_xml("https://feed.example/")


# --- web3.career ----------------------------------------------------------------------

WEB3_JOB: dict[str, Any] = {
    "id": "123",
    "title": "Solidity Engineer",
    "company": "Example DAO",
    "location": "Remote",
    "remote": True,
    "description": "<p>Write contracts.</p>",
    "tags": ["solidity", "defi"],
    "apply_url": "https://web3.career/solidity-engineer-example/123?ref=abc&utm_source=api",
    "url": "https://web3.career/solidity-engineer-example/123",
    "salary": "$100k - $150k",
    "postedAt": "2026-12-20T10:00:00Z",
}


def web3(**changes: Any) -> list[Any]:
    return ["ok", "v1", [{**WEB3_JOB, **changes}]]


def test_web3career_keeps_the_required_link_and_a_followed_credit() -> None:
    source, server = connector("web3career", web3())
    job = only(source)
    assert job.original_url == WEB3_JOB["apply_url"]
    assert source.descriptor.policy.attribution_follow
    assert (job.work_mode, job.remote_scope) == (WorkMode.REMOTE, geo.UNSPECIFIED)
    assert job.salary_min is None and job.source_metadata["stated_salary"] == "$100k - $150k"
    assert server.requests[0].url.params["token"] == KEYS["web3career_api_token"]


@pytest.mark.parametrize(
    ("place", "remote", "mode", "country"),
    [
        ("Lagos, Nigeria", False, None, "NG"),
        ("Atlanta, Georgia", False, None, None),  # the state, not the country
        ("Berlin, Germany (Hybrid)", False, WorkMode.HYBRID, None),
        (None, False, None, None),
    ],
)
def test_web3career_location(place: Any, remote: bool, mode: Any, country: Any) -> None:
    source, _ = connector("web3career", web3(location=place, remote=remote))
    job = only(source)
    assert (job.work_mode, job.country_code) == (mode, country)


@pytest.mark.parametrize(
    ("posted", "expected"),
    [
        ("Sun, 20 Dec 2026 10:00:00 +0000", datetime(2026, 12, 20, 10, tzinfo=UTC)),
        ("2 days ago", None),
        (None, None),
    ],
)
def test_web3career_leaves_out_dates_it_cannot_read(posted: Any, expected: Any) -> None:
    source, _ = connector("web3career", web3(postedAt=posted))
    assert only(source).published_at == expected


def test_web3career_accepts_both_documented_shapes_and_no_other() -> None:
    assert only(connector("web3career", [WEB3_JOB])[0]).external_id == "123"
    with pytest.raises(ConnectorError) as caught:
        only(connector("web3career", ["Invalid token", "v1"])[0])
    assert caught.value.code == "invalid_response"


def test_web3career_token_never_reaches_an_error() -> None:
    source, _ = connector("web3career", httpx.Response(401, text="bad token"))
    with pytest.raises(ConnectorError) as caught:
        source.fetch_page(None, FetchContext("test"))
    assert KEYS["web3career_api_token"] not in f"{caught.value!r} {caught.value.message}"


# --- USAJOBS --------------------------------------------------------------------------


def usajobs(**changes: Any) -> dict[str, Any]:
    job = {
        "PositionTitle": "IT Specialist",
        "PositionURI": "https://www.usajobs.gov/GetJob/ViewDetails/1",
        "ApplyURI": ["https://www.usajobs.gov/GetJob/ViewDetails/1?PostingChannelID=RESTAPI"],
        "OrganizationName": "Example Agency",
        "PositionSchedule": [{"Name": "Full Time", "Code": "1"}],
        "PositionRemuneration": [
            {"MinimumRange": "92108", "MaximumRange": "119746", "RateIntervalCode": "PA"}
        ],
        "PublicationStartDate": "2026-12-20T00:00:00Z",
        "ApplicationCloseDate": "2027-01-10T23:59:59.9970",
        "UserArea": {
            "Details": {
                "JobSummary": "Keep systems running.",
                "MajorDuties": ["Patch.", "Monitor."],
                "WhoMayApply": {"Name": "United States Citizens", "Code": "15514"},
            }
        },
        **changes,
    }
    item = {"MatchedObjectId": "1", "MatchedObjectDescriptor": job}
    return {"SearchResult": {"SearchResultItems": [item]}}


def test_usajobs_is_never_shown_as_open_outside_the_united_states() -> None:
    source, server = connector("usajobs", usajobs())
    job = only(source)
    assert (job.remote_scope, job.eligible_countries) == (geo.COUNTRIES, ("US",))
    assert (job.salary_min, job.salary_currency, job.salary_period) == (
        Decimal("92108.00"),
        "USD",
        "year",
    )
    assert job.closes_at and job.closes_at.date().isoformat() == "2027-01-10"
    assert job.description == "Keep systems running.\n\nPatch.\nMonitor."
    request = server.requests[0]
    assert request.headers["authorization-key"] == KEYS["usajobs_api_key"]
    assert request.headers["user-agent"] == KEYS["usajobs_email"]
    assert request.url.params["RemoteIndicator"] == "True"


def test_usajobs_pay_without_a_known_period_is_left_out() -> None:
    odd = [{"MinimumRange": "10", "MaximumRange": "20", "RateIntervalCode": "WC"}]
    job = only(connector("usajobs", usajobs(PositionRemuneration=odd))[0])
    assert job.salary_min is None and job.salary_currency is None


def test_usajobs_stops_after_its_page_limit() -> None:
    page = usajobs()
    page["SearchResult"]["SearchResultItems"] *= 100
    source, server = connector("usajobs", page)
    walk(source)
    assert [r.url.params["Page"] for r in server.requests] == ["1", "2", "3", "4", "5"]


# --- MyJobMag -------------------------------------------------------------------------


def myjobmag(**changes: str) -> str:
    fields = {
        "id": "1424515",
        "link": "https://www.myjobmag.com/a_fields.php?id=1424515",
        "title": "Accountant at Example Limited",
        "position": "Accountant",
        "introduction": "Example Limited builds homes.",
        "company": "Example Limited",
        "description": "Keep the books&#39; order.",
        "working_hours": "Full Time , Hybrid",
        "location": "Lagos",
        "pubDate": "Wed, 23 Dec 2026 19:08:45",
        "expiryDate": "Thu, 31 Dec 2026 00:00:00",
        "contact_name": "Ada Person",
        "contact_email": "ada@example.example",
        **changes,
    }
    body = "".join(f"<{k}><![CDATA[{v}]]></{k}>" for k, v in fields.items())
    return f'<?xml version="1.0" encoding="iso-8859-1"?><rss><channel><item>{body}</item></channel></rss>'


def test_myjobmag_maps_the_stated_facts() -> None:
    source, _ = connector("myjobmag-ng", myjobmag())
    job = only(source)
    assert (job.title, job.company_name) == ("Accountant", "Example Limited")
    assert (job.location_text, job.country_code) == ("Lagos, Nigeria", "NG")
    assert (job.work_mode, job.employment_type) == (WorkMode.HYBRID, "full_time")
    # Open until the end of the closing day.
    assert job.closes_at == datetime(2027, 1, 1, tzinfo=UTC)
    assert job.description == "Example Limited builds homes.\n\nKeep the books' order."


def test_myjobmag_never_keeps_contact_persons() -> None:
    source, _ = connector("myjobmag-ng", myjobmag())
    [listing] = source.fetch_page(None, FetchContext("test")).listings
    assert "Ada" not in repr(listing) and "ada@" not in repr(listing)


def test_myjobmag_remote_does_not_mean_worldwide() -> None:
    source, _ = connector(
        "myjobmag-ng", myjobmag(working_hours="Contract , Remote", location="All", expiryDate="")
    )
    job = only(source)
    assert (job.work_mode, job.remote_scope) == (WorkMode.REMOTE, geo.UNSPECIFIED)
    assert (job.location_text, job.employment_type, job.closes_at) == ("Nigeria", "contract", None)


def test_myjobmag_leaves_out_old_adverts_that_never_said_when_they_end() -> None:
    """The Ghana feed of 2026-12-25 held 52 of them, from 2023 on; the site calls them expired."""

    def posted(days: int, expires: str = "") -> str:
        day = datetime.now(UTC) - timedelta(days=days)
        return myjobmag(pubDate=day.strftime("%a, %d %b %Y %H:%M:%S"), expiryDate=expires)

    assert only(connector("myjobmag-ng", posted(89))[0]).closes_at is None
    with pytest.raises(CandidateRejected) as refused:
        only(connector("myjobmag-ng", posted(91))[0])
    assert refused.value.reason is RejectionReason.INVALID_RECORD
    # One that states its end is kept, whatever its age.
    assert only(connector("myjobmag-ng", posted(400, "Thu, 31 Dec 2099 00:00:00"))[0]).closes_at


@pytest.mark.parametrize(("country", "host"), MYJOBMAG_SITES.items())
def test_each_myjobmag_site_is_its_own_source(country: str, host: str) -> None:
    source, server = connector(
        f"myjobmag-{country.lower()}", myjobmag(link=f"https://{host}/a_fields.php?id=1")
    )
    assert only(source).country_code == country
    assert server.requests[0].url.host == host


# --- Hot Nigerian Jobs ----------------------------------------------------------------


def hnj(title: str) -> str:
    link = "https://www.hotnigerianjobs.com/hotjobs/1/accountant.html"
    return (
        f"<rss><channel><item><title>{title}</title><link>{link}</link><guid>{link}</guid>"
        "<description>Example is recruiting an accountant in Awka.</description>"
        "<pubDate>Wed, 23 Dec 2026 18:54:48 +0100</pubDate></item></channel></rss>"
    )


def test_hot_nigerian_jobs_splits_title_and_employer() -> None:
    job = only(connector("hotnigerianjobs", hnj("Head at Scale at Example Bank (EB)"))[0])
    assert (job.title, job.company_name) == ("Head at Scale", "Example Bank (EB)")
    assert job.country_code == "NG" and job.work_mode is None
    assert job.published_at == datetime(2026, 12, 23, 17, 54, 48, tzinfo=UTC)


@pytest.mark.parametrize(
    "title", ["Example Hospital Job Recruitment (4 Positions)", "Massive Recruitment 2027"]
)
def test_announcements_are_not_stored_as_vacancies(title: str) -> None:
    assert refused(connector("hotnigerianjobs", hnj(title))[0]) is RejectionReason.INVALID_RECORD


# --- all of them ----------------------------------------------------------------------

OPEN = {"remotefirstjobs", "realworkfromanywhere", "web3career", "usajobs"}
EMPLOYER_SYSTEMS = (
    "ashby",
    "breezy",
    "greenhouse",
    "personio",
    "pinpoint",
    "recruitee",
    "smartrecruiters",
    "teamtailor",
)
#: Listed as a search result without the publisher's agreement (D-140).
DECIDED = {"hotnigerianjobs", "myjobmag-ng"}
PENDING = {f"myjobmag-{c.lower()}" for c in MYJOBMAG_SITES} - DECIDED


@pytest.mark.parametrize("key", sorted(OPEN | PENDING))
def test_a_wrong_answer_is_an_error_not_an_empty_import(key: str) -> None:
    for reply in ("<html>Blocked</p>", httpx.Response(503), {"unexpected": True}):
        source, _ = connector(key, reply)
        with pytest.raises(ConnectorError):
            source.fetch_page(None, FetchContext("test"))


def test_a_board_without_its_key_or_approval_cannot_run(monkeypatch: pytest.MonkeyPatch) -> None:
    from conftest import SHIPPED_APPROVALS

    from screed_api.ingestion import approvals

    monkeypatch.setattr(approvals, "APPROVED_SOURCES", SHIPPED_APPROVALS)

    def runnable(*, enabled: bool = True, **values: Any) -> set[str]:
        settings = Settings(_env_file=None, environment="production", **values)
        registry = build_default_registry(settings)
        return {
            key
            for key in OPEN | PENDING | DECIDED
            if not_runnable_reason(
                Source(source_key=key, is_enabled=enabled), registry.descriptor(key), settings
            )
            is None
        }

    assert runnable(enabled=False, **KEYS) == set()
    assert runnable() == {"remotefirstjobs", "realworkfromanywhere"} | DECIDED
    assert runnable(**KEYS) == OPEN | DECIDED
    assert runnable(usajobs_api_key="k", web3career_api_token=" ") == runnable()


def test_only_complete_lists_may_close_a_job_for_being_absent() -> None:
    settings = Settings(
        _env_file=None,
        adzuna_countries=["za"],
        **{
            f"ingestion_{s}_boards": [{"token": "acme", "company": "Acme"}]
            for s in EMPLOYER_SYSTEMS
        },
    )
    registry = build_default_registry(settings)
    live = [d for d in map(registry.descriptor, registry.keys()) if d.kind is SourceKind.LIVE]
    may_close = {d.source_key for d in live if d.policy.close_when_unseen and not d.full_snapshot}
    # Both keep the rule they had before (D-107); Jobicy also has a closing date.
    assert may_close == {"adzuna-za", "jobicy"}

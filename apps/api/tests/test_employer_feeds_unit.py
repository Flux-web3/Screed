"""Employer feeds (Breezy HR, Personio, Pinpoint, SmartRecruiters, Teamtailor).
No network: every response is a small fictional record in the system's real format."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from screed_api import geo
from screed_api.config import EmployerBoard, Settings
from screed_api.ingestion import approvals
from screed_api.ingestion.approvals import EmployerAuthorization, authorization_for
from screed_api.ingestion.connectors import build_default_registry
from screed_api.ingestion.connectors.employer_feeds import FEEDS, employer_feed_connectors
from screed_api.ingestion.contracts import (
    AuthorizationStatus,
    CandidateRejected,
    ConnectorError,
    FetchContext,
    JobCandidate,
    SourceConnector,
    WorkMode,
)

FAMILIES = [feed.family for feed in FEEDS]


def feed(
    family: str, reply: Any, *, host: str | None = None
) -> tuple[SourceConnector, list[httpx.Request]]:
    asked: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        answer = reply(request) if callable(reply) else reply
        if isinstance(answer, httpx.Response):
            return answer
        if isinstance(answer, str):
            return httpx.Response(200, text=answer)
        return httpx.Response(200, json=answer)

    board = EmployerBoard(token="examplecorp", company="Example Corp", host=host)
    settings = Settings(
        _env_file=None, environment="test", **{f"ingestion_{family}_boards": [board]}
    )
    [(_, make)] = employer_feed_connectors(settings, transport=httpx.MockTransport(handler))
    return make(), asked


def only(source: SourceConnector) -> JobCandidate:
    [listing] = source.fetch_page(None, FetchContext("test")).listings
    return source.normalize(listing)


def walk(source: SourceConnector) -> list[Any]:
    listings, cursor = [], None
    while True:
        page = source.fetch_page(cursor, FetchContext("test"))
        listings += page.listings
        cursor = page.next_cursor
        if cursor is None:
            return listings


PINPOINT: dict[str, Any] = {
    "id": "610925",
    "title": "Success Engineer",
    "url": "https://examplecorp.pinpointhq.com/en/postings/6fc547ee",
    "description": "<div>Hi.</div>",
    "key_responsibilities": "<ul><li>Build</li></ul>",
    "skills_knowledge_expertise": None,
    "benefits": "<div>Lunch</div>",
    "employment_type": "full_time",
    "workplace_type": "hybrid",
    "compensation_visible": True,
    "compensation_minimum": 40000,
    "compensation_maximum": "50000",
    "compensation_currency": "GBP",
    "compensation_frequency": "year",
    "deadline_at": "2027-01-31T17:00:00Z",
    "job": {"department": {"name": "Support"}},
    "location": {"name": "Head office", "city": "London", "province": "London"},
}


def pinpoint(**changes: Any) -> dict[str, Any]:
    return {"data": [{**PINPOINT, **changes}]}


def test_pinpoint_maps_the_stated_facts() -> None:
    source, asked = feed("pinpoint", pinpoint())
    job = only(source)
    assert str(asked[0].url) == "https://examplecorp.pinpointhq.com/postings.json"
    assert (job.company_name, job.title) == ("Example Corp", "Success Engineer")
    assert (job.location_text, job.city) == ("Head office, London", "London")
    assert (job.work_mode, job.remote_scope) == (WorkMode.HYBRID, None)
    assert (job.salary_min, job.salary_max) == (Decimal("40000.00"), Decimal("50000.00"))
    assert (job.salary_currency, job.salary_period) == ("GBP", "year")
    assert job.closes_at == datetime(2027, 1, 31, 17, tzinfo=UTC)


@pytest.mark.parametrize(
    "changes",
    [
        {"compensation_visible": False},
        {"compensation_currency": None},
        {"compensation_frequency": "sometimes"},
        {"compensation_minimum": None, "compensation_maximum": None},
    ],
)
def test_pinpoint_shows_only_complete_published_pay(changes: dict[str, Any]) -> None:
    job = only(feed("pinpoint", pinpoint(**changes))[0])
    assert job.salary_min is None and job.salary_currency is None


def test_pinpoint_keeps_a_job_whose_deadline_cannot_be_read() -> None:
    job = only(feed("pinpoint", pinpoint(deadline_at="31 January"))[0])
    assert job.closes_at is None and job.source_metadata["stated_deadline"] == "31 January"


def test_remote_never_claims_where_the_employee_may_live() -> None:
    job = only(feed("pinpoint", pinpoint(workplace_type="remote"))[0])
    assert (job.work_mode, job.remote_scope) == (WorkMode.REMOTE, geo.UNSPECIFIED)
    assert job.eligible_countries == () and job.city is None


BREEZY: dict[str, Any] = {
    "id": "98323abf2296",
    "name": "Barista",
    "url": "https://examplecorp.breezy.hr/p/98323abf2296-barista",
    "published_date": "2026-12-15T14:37:22.684Z",
    "type": {"id": "partTime", "name": "Part-Time"},
    "location": {
        "country": {"name": "Kenya", "id": "KE"},
        "city": "Nairobi",
        "is_remote": False,
        "name": "Nairobi",
    },
    "salary": "KES 200 / hour",
}


def test_breezy_leaves_unstated_facts_empty() -> None:
    job = only(feed("breezy", [BREEZY])[0])
    assert (job.country_code, job.city, job.location_text) == ("KE", "Nairobi", "Nairobi, Kenya")
    assert job.employment_type == "part_time"
    # "Not remote" does not say whether the job is on site or hybrid.
    assert job.work_mode is None and job.description is None
    assert job.salary_min is None and job.source_metadata["stated_salary"] == "KES 200 / hour"


PERSONIO = """<?xml version="1.0" encoding="UTF-8"?><workzag-jobs><position>
<id>2919702</id><office>Munich</office>
<additionalOffices><office>Berlin</office></additionalOffices>
<name>Account Manager</name>
<jobDescriptions><jobDescription><name>Your role</name>
<value><![CDATA[<p>Look after customers.</p>]]></value></jobDescription></jobDescriptions>
<employmentType>{kind}</employmentType><seniority>entry-level</seniority>
<schedule>{schedule}</schedule><createdAt>2026-12-03T10:48:46+00:00</createdAt>{link}
</position></workzag-jobs>"""


@pytest.mark.parametrize(
    ("kind", "schedule", "expected"),
    [
        ("permanent", "full-time", "full_time"),
        ("intern", "full-time", "internship"),
        ("permanent", "full-or-part-time", None),
    ],
)
def test_personio(kind: str, schedule: str, expected: str | None) -> None:
    job = only(feed("personio", PERSONIO.format(kind=kind, schedule=schedule, link=""))[0])
    assert job.employment_type == expected
    assert job.location_text == "Munich; Berlin"
    assert job.description == "Your role\n\nLook after customers."
    assert job.original_url == "https://examplecorp.jobs.personio.de/job/2919702"
    # The creation date is not presented as the publication date.
    assert job.published_at is None
    assert job.source_metadata["created_at"] == "2026-12-03T10:48:46+00:00"


def teamtailor(
    count: int = 1, host: str = "examplecorp.teamtailor.com", mode: str = "fully"
) -> str:
    items = "".join(
        f"""<item><title>Designer</title><description>&lt;p&gt;Draw.&lt;/p&gt;</description>
<pubDate>Fri, 18 Dec 2026 10:07:01 +0100</pubDate><link>https://{host}/jobs/{n}-designer</link>
<remoteStatus>{mode}</remoteStatus><guid>g-{n}</guid><tt:locations><tt:location>
<tt:name>HQ</tt:name><tt:city>Accra</tt:city><tt:country>Ghana</tt:country>
</tt:location></tt:locations><tt:department>Brand</tt:department></item>"""
        for n in range(count)
    )
    space = 'xmlns:tt="https://teamtailor.com/locations"'
    return f'<rss version="2.0" {space}><channel>{items}</channel></rss>'


@pytest.mark.parametrize(
    ("stated", "mode"),
    [("fully", WorkMode.REMOTE), ("hybrid", WorkMode.HYBRID), ("none", None)],
)
def test_teamtailor(stated: str, mode: WorkMode | None) -> None:
    job = only(feed("teamtailor", teamtailor(mode=stated))[0])
    assert (job.work_mode, job.country_code) == (mode, "GH")
    assert job.location_text == "Accra, Ghana"
    assert job.published_at == datetime(2026, 12, 18, 9, 7, 1, tzinfo=UTC)
    assert job.source_metadata["department"] == "Brand"


def test_teamtailor_reads_every_page() -> None:
    def reply(request: httpx.Request) -> str:
        return teamtailor(100 if request.url.params["offset"] == "0" else 3)

    source, asked = feed("teamtailor", reply)
    assert len(walk(source)) == 103
    assert [r.url.params["offset"] for r in asked] == ["0", "100"]


def test_own_careers_domain() -> None:
    host = "careers.example.com"
    source, asked = feed("teamtailor", teamtailor(host=host), host=host)
    assert only(source).original_url == f"https://{host}/jobs/0-designer"
    assert asked[0].url.host == host


def test_a_redirect_to_an_unconfigured_domain_is_refused() -> None:
    moved = httpx.Response(302, headers={"location": "https://other.example/jobs.rss"})
    source, asked = feed("teamtailor", moved)
    with pytest.raises(ConnectorError) as caught:
        source.fetch_page(None, FetchContext("test"))
    assert caught.value.code == "host_not_allowed" and len(asked) == 1


@pytest.mark.parametrize(
    "host", ["localhost", "127.0.0.1", "example.com/path", "a.example:8080", "-x.example", "A.com"]
)
def test_an_unusable_careers_domain_is_refused(host: str) -> None:
    with pytest.raises(ValidationError):
        EmployerBoard(token="x", company="X", host=host)


def posting(job_id: str, **changes: Any) -> dict[str, Any]:
    return {
        "id": job_id,
        "name": "Cost Controller",
        "releasedDate": "2026-12-20T06:16:22.042Z",
        "location": {
            "city": "Lagos",
            "country": "ng",
            "remote": False,
            "hybrid": True,
            "fullLocation": "Lagos, Nigeria",
        },
        "typeOfEmployment": {"id": "permanent", "label": "Full-time"},
        "creator": {"name": "Ada Recruiter", "avatarUrl": "https://c.example/ada"},
        "postingUrl": f"https://jobs.smartrecruiters.com/ExampleCorp/{job_id}-cost",
        "jobAd": {"sections": {"jobDescription": {"title": "Job", "text": "<p>Control.</p>"}}},
        "active": True,
        "visibility": "PUBLIC",
        **changes,
    }


def smartrecruiters(total: int, details: dict[str, Any] | None = None) -> Any:
    def reply(request: httpx.Request) -> Any:
        job_id = request.url.path.rpartition("/")[2]
        if job_id != "postings":
            return (details or {}).get(job_id) or posting(job_id)
        first = int(request.url.params["offset"])
        last = min(total, first + int(request.url.params["limit"]))
        return {"totalFound": total, "content": [{"id": f"{n}"} for n in range(first, last)]}

    return reply


def test_smartrecruiters_reads_each_posting() -> None:
    source, asked = feed("smartrecruiters", smartrecruiters(1))
    page = source.fetch_page(None, FetchContext("test"))
    assert "Ada" not in repr(page)  # the recruiter's name is not kept
    job = source.normalize(page.listings[0])
    assert (job.country_code, job.city, job.work_mode) == ("NG", "Lagos", WorkMode.HYBRID)
    assert (job.employment_type, job.description) == ("full_time", "Control.")
    assert job.original_url == "https://jobs.smartrecruiters.com/ExampleCorp/0-cost"
    assert [r.url.path for r in asked] == [
        "/v1/companies/examplecorp/postings",
        "/v1/companies/examplecorp/postings/0",
    ]


def test_smartrecruiters_pages_and_skips_what_is_no_longer_public() -> None:
    details = {
        "3": httpx.Response(404),
        "21": posting("21", active=False),
        "22": posting("22", visibility="INTERNAL"),
    }
    source, _ = feed("smartrecruiters", smartrecruiters(25, details))
    ids = {listing.external_id for listing in walk(source)}
    assert ids == {str(n) for n in range(25)} - {"3", "21", "22"}


def test_smartrecruiters_failure_is_not_a_shorter_list() -> None:
    source, _ = feed("smartrecruiters", smartrecruiters(3, {"1": httpx.Response(503)}))
    with pytest.raises(ConnectorError) as caught:
        source.fetch_page(None, FetchContext("test"))
    assert caught.value.retryable


def test_smartrecruiters_refuses_an_employer_that_is_too_large() -> None:
    source, asked = feed("smartrecruiters", smartrecruiters(4630))
    with pytest.raises(ConnectorError) as caught:
        source.fetch_page(None, FetchContext("test"))
    assert caught.value.code == "too_many_postings" and len(asked) == 1


# --- every feed -----------------------------------------------------------------------


@pytest.mark.parametrize("family", FAMILIES)
def test_a_wrong_answer_never_closes_an_employers_jobs(family: str) -> None:
    # Each feed is a complete list, so an answer that is not one must fail the run.
    for reply in ("<html>Moved</p>", "<other/>", {"unexpected": 1}, httpx.Response(500)):
        if family == "teamtailor" and reply == "<other/>":
            reply = "<other>"
        source, _ = feed(family, reply)
        with pytest.raises(ConnectorError):
            source.fetch_page(None, FetchContext("test"))


@pytest.mark.parametrize(
    ("family", "reply"),
    [
        ("pinpoint", pinpoint(url="https://evil.example/x")),
        ("breezy", [{**BREEZY, "url": "javascript:alert(1)"}]),
        ("teamtailor", teamtailor(host="evil.example")),
        ("smartrecruiters", smartrecruiters(1, {"0": posting("0", postingUrl="http://x.example")})),
        (
            "personio",
            PERSONIO.format(
                kind="intern", schedule="", link="<applyUrl>https://evil.example</applyUrl>"
            ),
        ),
    ],
)
def test_links_must_stay_on_the_employers_page(family: str, reply: Any) -> None:
    with pytest.raises(CandidateRejected):
        only(feed(family, reply)[0])


EVERY_FAMILY = sorted([*FAMILIES, "ashby", "greenhouse", "lever", "recruitee"])


@pytest.mark.parametrize("family", EVERY_FAMILY)
def test_one_agreement_configures_and_approves_a_board(
    family: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = f"{family}-examplecorp"
    board = EmployerBoard(token="examplecorp", company="Example Corp")
    name = f"ingestion_{family}_{'sites' if family == 'lever' else 'boards'}"
    configured = Settings(_env_file=None, environment="test", **{name: [board]})

    def status(settings: Settings) -> AuthorizationStatus:
        return build_default_registry(settings).descriptor(key).authorization_status

    assert status(configured) is AuthorizationStatus.PENDING_REVIEW  # settings approve nothing
    agreement = EmployerAuthorization(
        family=family, board=board, given_on=date(2026, 1, 1), evidence="Owner's mailbox"
    )
    monkeypatch.setattr(approvals, "EMPLOYER_AUTHORIZATIONS", (agreement,))
    assert status(configured) is AuthorizationStatus.APPROVED
    assert status(Settings(_env_file=None, environment="test")) is AuthorizationStatus.APPROVED


def test_an_agreement_holds_for_its_board_and_its_dates(monkeypatch: pytest.MonkeyPatch) -> None:
    agreement = EmployerAuthorization(
        family="pinpoint",
        board=EmployerBoard(token="a", company="A"),
        given_on=date(2027, 1, 5),
        evidence="Owner's mailbox",
        expires_on=date(2027, 6, 30),
    )
    monkeypatch.setattr(approvals, "EMPLOYER_AUTHORIZATIONS", (agreement,))

    def approved(key: str, day: date, **values: Any) -> bool:
        return authorization_for(key, today=day, **values) is AuthorizationStatus.APPROVED

    assert approved("pinpoint-a", date(2027, 1, 5)) and approved("pinpoint-a", date(2027, 6, 30))
    assert not approved("pinpoint-a", date(2027, 1, 4))
    assert not approved("pinpoint-a", date(2027, 7, 1))
    assert not approved("pinpoint-b", date(2027, 2, 1))
    assert not approved("pinpoint-a", date(2027, 2, 1), rejected=frozenset({"pinpoint-a"}))

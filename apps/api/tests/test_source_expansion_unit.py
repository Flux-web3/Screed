"""Connectors added for global coverage. No network: every response is a small
fictional record in the shape the provider really returns (checked 2026-12-23)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest

from screed_api import geo
from screed_api.config import EmployerBoard, Settings
from screed_api.ingestion import approvals
from screed_api.ingestion.connectors import build_default_registry
from screed_api.ingestion.connectors.employer_boards import employer_board_connectors
from screed_api.ingestion.connectors.national_boards import national_board_connectors
from screed_api.ingestion.connectors.remote_boards import (
    HIMALAYAS_WALK_PAGES,
    remote_board_connectors,
    wwr_eligibility,
)
from screed_api.ingestion.contracts import (
    CandidateRejected,
    ConnectorError,
    FetchContext,
    JobCandidate,
    RejectionReason,
    WorkMode,
)
from screed_api.ingestion.readiness import PROVIDERS


class Server:
    """Answers with ``reply(request)`` and records what was asked."""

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


def connector(key: str, reply: Any = None, **values: Any):
    server = Server(reply if reply is not None else {})
    settings = Settings(_env_file=None, environment="test", **values)
    transport = httpx.MockTransport(server)
    pairs = (
        remote_board_connectors(settings, transport=transport)
        + national_board_connectors(settings, transport=transport)
        + employer_board_connectors(settings, transport=transport)
    )
    made = {descriptor.source_key: factory for descriptor, factory in pairs}
    return made[key](), server


def only(source: Any) -> JobCandidate:
    [listing] = source.fetch_page(None, FetchContext("test")).listings
    return source.normalize(listing)


# --- Himalayas ------------------------------------------------------------------------

HIMALAYAS_JOB: dict[str, Any] = {
    "title": "Support Engineer",
    "companyName": "Example Corp",
    "companySlug": "example-corp",
    "employmentType": "Full Time",
    "minSalary": 2000,
    "maxSalary": 3000,
    "salaryPeriod": "monthly",
    "currency": "USD",
    "seniority": ["Senior"],
    "locationRestrictions": ["Nigeria", "Côte d'Ivoire"],
    "timezoneRestrictions": [0, 1],
    "categories": ["Support"],
    "description": "<p>Help customers.</p>",
    "pubDate": 1797980722,
    "expiryDate": 1803164721,
    "applicationLink": "https://himalayas.app/companies/example-corp/jobs/support?utm_source=api",
    "guid": "https://himalayas.app/companies/example-corp/jobs/support",
}


def himalayas_page(total: int = 1, **changes: Any) -> dict[str, Any]:
    return {"totalCount": total, "jobs": [{**HIMALAYAS_JOB, **changes}]}


def test_himalayas_keeps_the_required_apply_link_and_stated_facts() -> None:
    source, _ = connector("himalayas", himalayas_page())
    job = only(source)
    assert job.original_url.endswith("?utm_source=api")  # applicationLink, unchanged
    assert (job.remote_scope, job.eligible_countries) == ("countries", ("CI", "NG"))
    assert job.country_code is None  # two countries are not one
    assert (job.salary_min, job.salary_currency, job.salary_period) == (
        Decimal("2000.00"),
        "USD",
        "month",
    )
    assert job.closes_at == datetime.fromtimestamp(1803164721, UTC)
    assert job.source_metadata["timezone_offsets"] == [0, 1]
    policy = source.descriptor.policy
    assert policy.attribution_required and not policy.structured_data_allowed


@pytest.mark.parametrize(
    ("places", "scope"),
    [
        ([], "worldwide"),
        (["Nigeria"], "countries"),
        (["Nigeria", "Narnia"], "unspecified"),
        (None, "unspecified"),
    ],
)
def test_himalayas_eligibility_is_never_guessed(places: Any, scope: str) -> None:
    source, _ = connector("himalayas", himalayas_page(locationRestrictions=places))
    assert only(source).remote_scope == scope


@pytest.mark.parametrize(
    "link", [None, "https://evil.example/job", "http://himalayas.app/x", "javascript:alert(1)"]
)
def test_himalayas_refuses_links_that_leave_the_board(link: Any) -> None:
    source, _ = connector("himalayas", himalayas_page(applicationLink=link))
    with pytest.raises(CandidateRejected) as refused:
        only(source)
    assert refused.value.reason is RejectionReason.INVALID_URL


def test_himalayas_reads_new_jobs_first_then_walks_on_from_the_last_run() -> None:
    def walk(state: dict[str, Any]) -> tuple[Any, list[tuple[str, int]]]:
        source, server = connector(
            "himalayas", lambda _: himalayas_page(total=200), himalayas_countries=["ng", "ke"]
        )
        cursor = None
        while True:
            cursor = source.fetch_page(cursor, FetchContext("x", sync_state=state)).next_cursor
            if cursor is None:
                break
        asked = [
            (r.url.params.get("country", "worldwide"), int(r.url.params["page"]))
            for r in server.requests
        ]
        return source.next_sync_state(state, datetime.now(UTC)), asked

    state, asked = walk({})
    assert asked[:3] == [("worldwide", 1), ("NG", 1), ("KE", 1)]
    assert len(asked) == 3 + HIMALAYAS_WALK_PAGES
    assert asked[3:6] == [("worldwide", 1), ("worldwide", 2), ("worldwide", 3)]
    assert asked[13] == ("NG", 1)  # 200 jobs are ten pages
    assert state["walk"] == {"slice": "worldwide", "page": 1}  # all three slices done
    _, asked = walk({"walk": {"slice": "KE", "page": 9}, "other": 1})
    assert asked[3:6] == [("KE", 9), ("KE", 10), ("worldwide", 1)]
    _, asked = walk({"walk": {"slice": "removed", "page": "x"}})
    assert asked[3] == ("worldwide", 1)


def test_himalayas_rejects_a_foreign_cursor() -> None:
    source, server = connector("himalayas", himalayas_page())
    for cursor in ("walk|US|1|3", "walk|NG|0|3", "x", "walk|NG|1"):
        with pytest.raises(ConnectorError):
            source.fetch_page(cursor, FetchContext("x"))
    assert not server.requests


# --- Remote OK ------------------------------------------------------------------------

REMOTEOK_JOB: dict[str, Any] = {
    "id": "1",
    "date": "2026-12-22T00:40:07+00:00",
    "company": "Example Corp",
    "position": "Engineer",
    "tags": ["python"],
    "description": (
        "<p>Build things.</p><br/>Please mention the word **LUCKY** and tag RMTI3LjAuMC4x when "
        "applying to show you read the job post completely (#RMTI3LjAuMC4x). This is a beta "
        "feature to avoid spam applicants."
    ),
    "location": "US Only",
    "salary_min": 100000,
    "salary_max": 120000,
    "url": "https://remoteOK.com/remote-jobs/remote-engineer-1",
}


def remoteok(**changes: Any):
    return connector("remoteok", [{"legal": "terms"}, {**REMOTEOK_JOB, **changes}])[0]


def test_remoteok_drops_the_note_that_encodes_our_address() -> None:
    job = only(remoteok())
    assert job.description == "Build things."
    assert "RMT" not in json.dumps(job.model_dump(mode="json"))
    # No currency or period is given, so no salary is claimed.
    assert job.salary_min is None
    assert job.source_metadata["unlabelled_salary"] == [100000, 120000]


@pytest.mark.parametrize(
    ("label", "scope", "countries", "regions"),
    [
        ("US Only", "countries", ("US",), ()),
        ("U.S.", "countries", ("US",), ()),
        ("Worldwide", "worldwide", (), ()),
        ("Latin America", "regions", (), ("latam",)),
        ("North America", "regions", (), ("north_america",)),
        ("Seattle", "unspecified", (), ()),
        ("All Locations", "unspecified", (), ()),
        ("", "unspecified", (), ()),
    ],
)
def test_remoteok_location_labels(label: str, scope: str, countries: Any, regions: Any) -> None:
    job = only(remoteok(location=label))
    assert (job.remote_scope, job.eligible_countries, job.eligible_regions) == (
        scope,
        countries,
        regions,
    )


def test_remoteok_requires_a_followed_credit() -> None:
    policy = remoteok().descriptor.policy
    assert policy.attribution_follow and policy.as_json()["attribution_follow"] is True


# --- We Work Remotely -----------------------------------------------------------------

WWR_FEED = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
<title>We Work Remotely</title><item><title>Example Corp: Sales: Lead</title>
<region>Anywhere in the World</region><country>🇵🇱 Poland and 🇪🇸 Spain</country>
<category>Sales</category><type>Full-Time</type><description>&lt;p&gt;Sell.&lt;/p&gt;</description>
<pubDate>Tue, 22 Dec 2026 18:58:07 +0000</pubDate><expires_at>Thu, 21 Jan 2027 18:58:07 +0000</expires_at>
<guid>https://weworkremotely.com/remote-jobs/sales-lead</guid>
<link>https://weworkremotely.com/remote-jobs/sales-lead?utm_source=rss</link></item></channel></rss>"""


def test_wwr_reads_the_feed() -> None:
    source, _ = connector("weworkremotely", WWR_FEED)
    job = only(source)
    assert (job.company_name, job.title) == ("Example Corp", "Sales: Lead")
    assert (job.remote_scope, job.eligible_countries) == ("countries", ("ES", "PL"))
    assert job.location_text == "Poland and Spain"
    assert job.employment_type == "full_time" and job.description == "Sell."
    assert job.closes_at == datetime(2027, 1, 21, 18, 58, 7, tzinfo=UTC)


@pytest.mark.parametrize(
    ("region", "countries", "expected"),
    [
        ("Anywhere in the World", "", ("worldwide", (), ())),
        ("Anywhere in the World", "🇺🇸 United States of America", ("countries", ("US",), ())),
        (
            "Europe Only",
            "🇦🇹 Austria, 🇧🇦 Bosnia and Herzegovina, and 🇹🇹 Trinidad and Tobago",
            ("countries", ("AT", "BA", "TT"), ()),
        ),
        ("EMEA Only", "", ("regions", (), ("emea",))),
        ("Somewhere", "", ("unspecified", (), ())),
        ("USA Only", "Narnia", ("unspecified", (), ())),
    ],
)
def test_wwr_country_list_beats_anywhere(region: str, countries: str, expected: Any) -> None:
    found = wwr_eligibility(region, countries)
    assert (found.scope, found.countries, found.regions) == expected


@pytest.mark.parametrize(
    "body",
    [
        "<rss><broken>",
        '<!DOCTYPE x [<!ENTITY a "b">]><rss>&a;</rss>',
        "not xml",
    ],
)
def test_unsafe_or_broken_xml_is_refused(body: str) -> None:
    source, _ = connector("weworkremotely", body)
    with pytest.raises(ConnectorError) as refused:
        source.fetch_page(None, FetchContext("x"))
    assert (refused.value.code, refused.value.retryable) == ("invalid_response", False)


# --- jobs.ly --------------------------------------------------------------------------


def jobsly_job(number: int = 1, **changes: str) -> str:
    fields = {
        "title": "Accountant",
        "date": "Tue, 22 Dec 2026 22:33:57 GMT",
        "referencenumber": f"job-{number}",
        "url": f"https://jobs.ly/en/jobs/job-{number}?utm_source=aggregator",
        "company": "Example Trading",
        "city": "Tripoli",
        "country": "LY",
        "description": "Keep the books.",
        "salary": "2,000 – 4,000 LYD",
        "jobtype": "fulltime",
        "category": "Finance",
        "remote": "no",
        "expirationdate": "Fri, 05 Feb 2027 22:33:57 GMT",
    } | changes
    return "<job>" + "".join(f"<{k}>{v}</{k}>" for k, v in fields.items()) + "</job>"


def test_jobsly_states_only_what_the_feed_states() -> None:
    source, server = connector("jobsly", f"<source>{jobsly_job()}</source>")
    job = only(source)
    assert (job.city, job.country_code, job.location_text) == ("Tripoli", "LY", "Tripoli, Libya")
    assert (job.salary_min, job.salary_max, job.salary_currency) == (2000, 4000, "LYD")
    assert job.salary_period is None  # not in the feed
    assert job.work_mode is None  # "no" also covers hybrid and unstated
    assert source.descriptor.full_snapshot
    assert len(server.requests) == 1


def test_jobsly_remote_hidden_employer_and_missing_salary() -> None:
    feed = jobsly_job(remote="yes", city="Remote", company="Undisclosed employer", salary="")
    job = only(connector("jobsly", f"<source>{feed}</source>")[0])
    assert (job.work_mode, job.remote_scope) == (WorkMode.REMOTE, "unspecified")
    assert (job.city, job.company_name, job.salary_min, job.salary_currency) == (None,) * 4


def test_jobsly_splits_a_long_feed_and_refuses_a_truncated_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    feed = "<source>" + "".join(jobsly_job(n) for n in range(5)) + "</source>"
    source, _ = connector("jobsly", feed)
    context = FetchContext("x", max_items_per_page=2)
    seen, cursor = [], None
    while True:
        page = source.fetch_page(cursor, context)
        seen += [listing.external_id for listing in page.listings]
        cursor = page.next_cursor
        if cursor is None:
            break
    assert seen == [f"job-{n}" for n in range(5)]
    # At the provider's cap the feed is no longer complete: it must not close jobs.
    monkeypatch.setattr("screed_api.ingestion.connectors.national_boards.JOBSLY_FEED_LIMIT", 5)
    with pytest.raises(ConnectorError) as refused:
        source.fetch_page(None, context)
    assert refused.value.code == "snapshot_truncated"


# --- Platsbanken ----------------------------------------------------------------------

PLATSBANKEN_AD: dict[str, Any] = {
    "id": "31",
    "webpage_url": "https://arbetsformedlingen.se/platsbanken/annonser/31",
    "headline": "Utvecklare",
    "application_deadline": "2027-01-17T23:59:59",
    "publication_date": "2026-12-23T00:01:04",
    "description": {"text": "Bygg system."},
    "employer": {"name": "Exempel AB", "email": "hr@example.com"},
    "working_hours_type": {"label": "Heltid"},
    "workplace_address": {"country": "Sverige", "city": "Uppsala"},
    "application_contacts": [{"name": "A Person", "telephone": "070"}],
    "removed": False,
}


def test_platsbanken_uses_swedish_time_and_never_keeps_contacts() -> None:
    job = only(connector("platsbanken", {"hits": [PLATSBANKEN_AD]})[0])
    assert job.published_at == datetime(2026, 12, 22, 23, 1, 4, tzinfo=UTC)
    assert (job.country_code, job.city, job.employment_type) == ("SE", "Uppsala", "full_time")
    assert job.work_mode is None  # the search filter is not the employer's statement
    stored = json.dumps(job.model_dump(mode="json"))
    assert "A Person" not in stored and "hr@example.com" not in stored


def test_platsbanken_pages_stop_at_the_documented_offset() -> None:
    source, _ = connector(
        "platsbanken", {"hits": [{**PLATSBANKEN_AD, "id": str(n)} for n in range(100)]}
    )
    page = source.fetch_page("1900", FetchContext("x"))
    assert page.next_cursor == "2000"
    assert source.fetch_page("2000", FetchContext("x")).next_cursor is None


def test_platsbanken_refuses_withdrawn_adverts() -> None:
    source, _ = connector("platsbanken", {"hits": [{**PLATSBANKEN_AD, "removed": True}]})
    with pytest.raises(CandidateRejected):
        only(source)


# --- Employer boards ------------------------------------------------------------------

BOARD = [EmployerBoard(token="example", company="Example Corp")]
ASHBY_JOB: dict[str, Any] = {
    "id": "a1",
    "title": "Engineer",
    "employmentType": "FullTime",
    "location": "Remote - Africa",
    "workplaceType": "Remote",
    "isRemote": True,
    "isListed": True,
    "address": {"postalAddress": {"addressCountry": "Nigeria"}},
    "secondaryLocations": [
        {"location": "Kenya", "address": {"postalAddress": {"addressCountry": "Kenya"}}}
    ],
    "publishedAt": "2026-12-04T14:29:08.532+00:00",
    "jobUrl": "https://jobs.ashbyhq.com/example/a1",
    "descriptionHtml": "<p>Build.</p>",
    "shouldDisplayCompensationOnJobPostings": True,
    "compensation": {
        "summaryComponents": [
            {"compensationType": "Bonus", "currencyCode": "EUR"},
            {
                "compensationType": "Salary",
                "interval": "1 YEAR",
                "currencyCode": "EUR",
                "minValue": 50000,
                "maxValue": 70000,
            },
        ]
    },
}


def ashby(*jobs: dict[str, Any]):
    return connector("ashby-example", {"jobs": list(jobs)}, ingestion_ashby_boards=BOARD)[0]


def test_ashby_eligibility_salary_and_unlisted_postings() -> None:
    source = ashby(ASHBY_JOB, {**ASHBY_JOB, "id": "hidden", "isListed": False})
    job = only(source)  # the unlisted posting was left out
    assert (job.remote_scope, job.eligible_countries) == ("countries", ("KE", "NG"))
    assert (job.salary_min, job.salary_period, job.company_name) == (50000, "year", "Example Corp")


def test_ashby_hides_salary_the_employer_hides_and_reads_eu_as_a_region() -> None:
    job = only(
        ashby(
            {
                **ASHBY_JOB,
                "shouldDisplayCompensationOnJobPostings": False,
                "address": {"postalAddress": {"addressCountry": "European Union"}},
            }
        )
    )
    assert job.salary_min is None
    assert (job.remote_scope, job.eligible_regions) == ("regions", ("europe",))
    assert job.country_code is None


def test_recruitee_maps_one_work_mode_and_utc_dates() -> None:
    offer = {
        "id": 7,
        "title": "Agent",
        "careers_url": "https://example.recruitee.com/o/agent",
        "remote": False,
        "hybrid": True,
        "on_site": False,
        "country_code": "GH",
        "city": "Accra",
        "location": "Accra, Ghana",
        "employment_type_code": "fulltime_permanent",
        "published_at": "2026-12-15 10:26:39 UTC",
        "salary": {"min": None, "max": None, "period": None, "currency": None},
        "locations": [{"country": "Ghana"}],
        "description": "<p>Serve.</p>",
        "requirements": "<p>English.</p>",
    }

    def recruitee(**changes: Any) -> JobCandidate:
        return only(
            connector(
                "recruitee-example",
                {"offers": [{**offer, **changes}]},
                ingestion_recruitee_boards=BOARD,
            )[0]
        )

    job = recruitee()
    assert (job.work_mode, job.country_code, job.city) == (WorkMode.HYBRID, "GH", "Accra")
    assert job.published_at == datetime(2026, 12, 15, 10, 26, 39, tzinfo=UTC)
    assert job.description == "Serve.\n\nEnglish."
    assert recruitee(on_site=True).work_mode is None  # two options are not one answer
    remote = recruitee(remote=True, hybrid=False)
    assert (remote.remote_scope, remote.eligible_countries) == ("countries", ("GH",))


# --- shared rules ---------------------------------------------------------------------


def test_every_live_source_is_documented_and_unapproved_ones_cannot_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from conftest import SHIPPED_APPROVALS

    monkeypatch.setattr(approvals, "APPROVED_SOURCES", SHIPPED_APPROVALS)
    registry = build_default_registry(
        Settings(
            _env_file=None,
            environment="test",
            ingestion_ashby_boards=BOARD,
            ingestion_recruitee_boards=BOARD,
        )
    )
    for key in registry.keys():
        descriptor = registry.descriptor(key)
        assert descriptor.provider_family in PROVIDERS
        if not key.startswith("fixture"):
            assert descriptor.policy.store_raw_payload is False
        registry.create(key)
        if key.startswith(("ashby", "recruitee", "weworkremotely")):
            assert descriptor.authorization_status.value == "pending_review"


@pytest.mark.parametrize("status", [429, 503])
def test_rate_limits_and_outages_are_retryable(status: int) -> None:
    for key in ("himalayas", "remoteok", "weworkremotely", "jobsly", "platsbanken"):
        source, _ = connector(key, httpx.Response(status, headers={"retry-after": "7"}))
        with pytest.raises(ConnectorError) as failed:
            source.fetch_page(None, FetchContext("x"))
        assert failed.value.retryable and failed.value.retry_after_seconds == 7


def test_country_names_resolve_and_ambiguous_labels_do_not() -> None:
    assert geo.country_code("Bolivia (Plurinational State of)") == "BO"
    assert geo.country_code("Korea (Republic of)") == "KR"
    assert geo.country_code("Georgia") == "GE"
    assert geo.parse_label("Georgia").scope == "unspecified"
    assert geo.parse_label("Cameroon, Senegal").countries == ("CM", "SN")

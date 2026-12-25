"""Ashby, Recruitee and We Work Remotely, against small invented records in the shape
each provider really returns. No network."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from screed_api.config import EmployerBoard, Settings
from screed_api.ingestion.connectors.employer_boards import employer_board_connectors
from screed_api.ingestion.connectors.weworkremotely import (
    weworkremotely_connectors,
    wwr_eligibility,
)
from screed_api.ingestion.contacts import CONTACT_REMOVED, protect_contacts
from screed_api.ingestion.contracts import (
    ConnectorError,
    FetchContext,
    JobCandidate,
    SourceConnector,
    WorkMode,
)


def connector(key: str, reply: Any, **values: Any) -> SourceConnector:
    def answer(request: httpx.Request) -> httpx.Response:
        if isinstance(reply, httpx.Response):
            return reply
        if isinstance(reply, str):
            return httpx.Response(200, text=reply)
        return httpx.Response(200, json=reply)

    settings = Settings(_env_file=None, environment="test", **values)
    transport = httpx.MockTransport(answer)
    pairs = weworkremotely_connectors(settings, transport=transport) + employer_board_connectors(
        settings, transport=transport
    )
    return {descriptor.source_key: make for descriptor, make in pairs}[key]()


def only(source: SourceConnector) -> JobCandidate:
    [listing] = source.fetch_page(None, FetchContext("test")).listings
    return source.normalize(listing)


# --- We Work Remotely -----------------------------------------------------------------

WWR_FEED = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
<title>We Work Remotely</title><item><title>Example Corp: Sales: Lead</title>
<region>Anywhere in the World</region><country>🇵🇱 Poland and 🇪🇸 Spain</country>
<category>Sales</category><type>Full-Time</type><description>&lt;p&gt;Sell.&lt;/p&gt;</description>
<pubDate>Tue, 22 Dec 2026 18:58:07 +0000</pubDate><expires_at>Thu, 21 Jan 2027 18:58:07 +0000</expires_at>
<guid>https://weworkremotely.com/remote-jobs/sales-lead</guid>
<link>https://weworkremotely.com/remote-jobs/sales-lead?utm_source=rss</link></item></channel></rss>"""


def test_wwr_reads_the_feed() -> None:
    job = only(connector("weworkremotely", WWR_FEED))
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


@pytest.mark.parametrize("reply", ["<html>Blocked</p>", httpx.Response(429), httpx.Response(503)])
def test_wwr_failure_is_not_an_empty_feed(reply: Any) -> None:
    with pytest.raises(ConnectorError):
        connector("weworkremotely", reply).fetch_page(None, FetchContext("test"))


# --- Ashby and Recruitee --------------------------------------------------------------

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
    return connector("ashby-example", {"jobs": list(jobs)}, ingestion_ashby_boards=BOARD)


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


@pytest.mark.parametrize(
    ("labels", "mode", "expected"),
    [
        # Labels employers used on 2026-12-25, on postings without a country.
        (["Remote, Global"], None, ("worldwide", (), ())),
        (["Remote, EMEA", "Europe"], None, ("regions", (), ("emea", "europe"))),
        (["Remote, AMER"], "Remote", ("regions", (), ("latam", "north_america"))),
        (["North America", "San Francisco, CA (Hybrid)", "EMEA"], "Remote", ("regions", (), ("emea", "north_america"))),
        (["Remote, Japan"], "Remote", ("countries", ("JP",), ())),
        (["Remote", "EMEA"], "Remote", ("unspecified", (), ())),
        (["Remote, Middle-earth"], None, ("unspecified", (), ())),
    ],
)  # fmt: skip
def test_ashby_labels_say_who_may_apply_when_there_is_no_country(
    labels: list[str], mode: str | None, expected: tuple[Any, ...]
) -> None:
    first, *others = ({"location": label, "address": None} for label in labels)
    job = only(
        ashby(
            {**ASHBY_JOB, "workplaceType": mode, "isRemote": None}
            | first
            | {"secondaryLocations": others}
        )
    )
    assert job.work_mode is WorkMode.REMOTE
    assert (job.remote_scope, job.eligible_countries, job.eligible_regions) == expected
    assert job.country_code == ("JP" if "JP" in expected[1] else None)


def test_an_ashby_office_is_not_made_remote_by_its_label() -> None:
    job = only(
        ashby(
            {**ASHBY_JOB, "workplaceType": "Hybrid", "isRemote": False, "location": "Remote, EMEA"}
        )
    )
    assert (job.work_mode, job.remote_scope) == (WorkMode.HYBRID, None)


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
            )
        )

    job = recruitee()
    assert (job.work_mode, job.country_code, job.city) == (WorkMode.HYBRID, "GH", "Accra")
    assert job.published_at == datetime(2026, 12, 15, 10, 26, 39, tzinfo=UTC)
    assert job.description == "Serve.\n\nEnglish."
    assert recruitee(on_site=True).work_mode is None  # two options are not one answer
    remote = recruitee(remote=True, hybrid=False)
    assert (remote.remote_scope, remote.eligible_countries) == ("countries", ("GH",))


def test_contact_details_in_the_text_are_removed() -> None:
    text = "<p>Write to jane.doe@example.com or ring +234 803 555 0199.</p>"
    kept = f"Write to {CONTACT_REMOVED} or ring {CONTACT_REMOVED}."
    job = only(ashby({**ASHBY_JOB, "descriptionHtml": text}))
    assert protect_contacts(job).description == kept
    feed = WWR_FEED.replace("Sell.", "Mail jane.doe@example.com")
    job = only(connector("weworkremotely", feed))
    assert protect_contacts(job).description == f"Mail {CONTACT_REMOVED}"

"""Sources listed on the owner's decision: what each one gives and how much is kept (D-140).
Every employer, advert and answer here is invented."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from conftest import SHIPPED_OPEN_PERMISSIONS, SHIPPED_OWNER_BOARDS
from feed_board_answers import nelex, rss
from test_employer_feeds_unit import feed, only
from test_feed_boards_unit import board, jobs

from screed_api.ingestion.approvals import (
    EMPLOYER_AUTHORIZATIONS,
    OWNER_DECISIONS,
    WITHHELD_SOURCES,
    as_search_result,
)
from screed_api.ingestion.contracts import (
    CandidateRejected,
    ConnectorError,
    FetchContext,
    JobCandidate,
    WorkMode,
)

TEXT = "Candidates sell and count stock every day. " * 40


def candidate(text: str | None = TEXT) -> JobCandidate:
    return JobCandidate(
        external_id="1",
        title="Clerk",
        original_url="https://example.com/1",
        description=text,
        source_metadata={"provider": "x"},
    )


@pytest.mark.parametrize("key", sorted(OWNER_DECISIONS))
def test_only_a_search_result_is_kept(key: str) -> None:
    kept = as_search_result(key, candidate())
    limit = OWNER_DECISIONS[key].extract
    assert limit <= 200
    if limit:
        assert kept.description is not None and kept.description.endswith("…")
        assert len(kept.description) <= limit
        assert TEXT.startswith(kept.description[:-1])
        assert TEXT[len(kept.description) - 1] == " " or kept.description[-2] == "."
    else:
        assert kept.description is None
    assert kept.source_metadata == {"provider": "x", "summary_only": True}
    facts = {"description", "source_metadata"}
    assert kept.model_dump(exclude=facts) == candidate().model_dump(exclude=facts)


def test_short_and_missing_texts_and_other_sources() -> None:
    assert as_search_result("jobzilla", candidate("Sell\n\nstock.")).description == "Sell stock."
    assert as_search_result("jobzilla", candidate(None)).description is None
    assert as_search_result("jobzilla", candidate("a" * 900)).description is None  # one long word
    assert as_search_result("himalayas", candidate()) == candidate()


def test_a_decision_is_not_recorded_as_a_permission() -> None:
    assert not EMPLOYER_AUTHORIZATIONS
    assert not OWNER_DECISIONS.keys() & SHIPPED_OPEN_PERMISSIONS.keys()
    # Linked to, not imported (D-148). Were it ever imported, still without its text.
    assert OWNER_DECISIONS.keys() & WITHHELD_SOURCES.keys() == {"myjobnigeria"}
    boards = {f"{f}-{b.token}" for f, listed in SHIPPED_OWNER_BOARDS.items() for b in listed}
    assert boards < OWNER_DECISIONS.keys()
    assert all(OWNER_DECISIONS[key].extract == 200 for key in boards)
    # Terms that forbid storing, or reserve all rights: facts and the link only.
    for key in ("cryptojobslist", "myjobnigeria", "weworkremotely"):
        assert OWNER_DECISIONS[key].extract == 0
    # The publisher whose terms forbid it: not one sentence of its text.
    assert OWNER_DECISIONS["myjobnigeria"].extract == 0
    assert "forbid" in OWNER_DECISIONS["myjobnigeria"].publisher


# --- boards ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("headline", "title", "company", "place"),
    [
        ("Cleaner at Example Ltd – Abuja", "Cleaner", "Example Ltd", "Abuja, Nigeria"),
        (
            "Clerk via Example Recruiters – Lokogoma, Abuja",
            "Clerk",
            "Example Recruiters",
            "Lokogoma, Abuja, Nigeria",
        ),
        ("Accountant – Lagos", "Accountant", None, "Lagos, Nigeria"),
        ("Copywriter at Example – Nigeria", "Copywriter", "Example", "Nigeria"),
        (
            "Sales Manager – North at First Example Bank – Jos, Plateau",
            "Sales Manager – North",
            "First Example Bank",
            "Jos, Plateau, Nigeria",
        ),
        ("Teacher", "Teacher", None, "Nigeria"),
    ],
)
def test_myjobnigeria_headlines(headline: str, title: str, company: str | None, place: str) -> None:
    link = "https://www.myjobnigeria.com/jobs/x/"
    [job] = jobs("myjobnigeria", rss(headline, link, "Text"))
    assert (job.title, job.company_name, job.location_text) == (title, company, place)
    assert (job.country_code, job.original_url) == ("NG", link)
    assert job.source_metadata["through_recruiter"] is (True if " via " in headline else None)


@pytest.mark.parametrize(
    ("headline", "title", "company"),
    [
        ("Driver at the Example Group (3 openings)", "Driver", "Example Group"),
        ("Nurse - Example Hospital", "Nurse", "Example Hospital"),
        ("Welder", "Welder", None),
    ],
)
def test_jobzilla_headlines(headline: str, title: str, company: str | None) -> None:
    link = "https://www.jobzilla.ng/jobs/x-12"
    text = "<p>Work.</p><p>Location: Ibadan - Oyo</p>"
    [job] = jobs("jobzilla", rss(headline, link, text, pubDate="2026-12-23 11:00:43"))
    assert (job.external_id, job.title, job.company_name) == ("12", title, company)
    assert job.location_text == "Ibadan - Oyo, Nigeria"
    assert job.published_at == datetime(2026, 12, 23, 10, 0, 43, tzinfo=UTC)  # Lagos is UTC+1


def test_jobzilla_leaves_out_what_is_not_a_job() -> None:
    link = "https://www.jobzilla.ng/jobs/x-12"
    with pytest.raises(CandidateRejected):
        jobs("jobzilla", rss("Request for Proposals at Example", link, "Text"))


def test_nelex_states_only_what_the_exchange_says() -> None:
    [job] = jobs("nelex")
    assert (job.title, job.company_name) == ("Clerk", "Example & Sons")
    assert (job.location_text, job.employment_type) == ("Lagos, Nigeria", "full_time")
    assert (job.salary_min, job.salary_max) == (85000, 90000)
    assert (job.salary_currency, job.salary_period) == ("NGN", "month")
    [unpaid] = jobs("nelex", nelex(pay="0 - 0 /"))
    assert unpaid.salary_min is unpaid.salary_currency is None


def test_nelex_reads_the_newest_page_first_and_stops_at_old_adverts() -> None:
    source, server = board("nelex", nelex(posted="Jun 22, 2023"))
    page = source.fetch_page(None, FetchContext("nelex"))
    assert page.listings == [] and page.next_cursor is None
    asked = [str(r.url) for r in server.requests]
    assert asked == [
        "https://nelex.gov.ng/jobs",
        "https://nelex.gov.ng/jobs?page=2",  # the last page holds the newest
        "https://nelex.gov.ng/job/clerk-at-example",
    ]


def test_a_changed_nelex_page_is_an_error_not_an_empty_list() -> None:
    with pytest.raises(ConnectorError):
        jobs("nelex", "<html>Maintenance</html>")


# --- employers ------------------------------------------------------------------------------

WORKABLE: dict[str, Any] = {
    "title": "Risk Analyst",
    "shortcode": "AB12",
    "employment_type": "Full-time",
    "telecommuting": False,
    "department": "Risk",
    "url": "https://apply.workable.com/j/AB12",
    "published_on": "2026-12-17",
    "country": "Nigeria",
    "city": "Lagos",
    "state": "Lagos",
    "locations": [{"country": "Nigeria", "countryCode": "NG", "city": "Lagos", "hidden": False}],
    "description": "<p>Watch the risk.</p>",
}


def test_workable() -> None:
    source, asked = feed("workable", {"jobs": [WORKABLE]})
    job = only(source)
    assert (job.external_id, job.title, job.company_name) == (
        "AB12",
        "Risk Analyst",
        "Example Corp",
    )
    assert (job.location_text, job.country_code) == ("Lagos, Nigeria", "NG")
    assert (job.work_mode, job.employment_type) == (None, "full_time")
    assert job.published_at == datetime(2026, 12, 17, tzinfo=UTC)
    assert job.description == "Watch the risk."
    assert [str(r.url) for r in asked] == [
        "https://apply.workable.com/api/v1/widget/accounts/examplecorp?details=true"
    ]


def test_workable_claims_no_country_when_a_job_has_several() -> None:
    places = [{"countryCode": "NG"}, {"countryCode": "KE"}]
    job = only(feed("workable", {"jobs": [{**WORKABLE, "locations": places}]})[0])
    assert job.country_code is None


BAMBOO: dict[str, Any] = {
    "jobOpeningName": "Country Manager",
    "jobOpeningStatus": "Open",
    "departmentLabel": "Commercial",
    "employmentStatusLabel": "Full-Time",
    "location": {"city": "Lekki", "state": "Lagos", "addressCountry": "Nigeria"},
    "locationType": "0",
    "datePosted": "2026-10-03",
    "description": "<p>Lead.</p>",
    "jobOpeningShareUrl": "https://examplecorp.bamboohr.com/careers/7",
}


def bamboo(ids: list[str], **changes: Any) -> Any:
    def reply(request: httpx.Request) -> Any:
        if request.url.path == "/careers/list":
            return {"result": [{"id": i} for i in ids]}
        if request.url.path == "/careers/404/detail":
            return httpx.Response(404)
        return {"result": {"jobOpening": {**BAMBOO, **changes}}}

    return reply


def test_bamboohr() -> None:
    source, asked = feed("bamboohr", bamboo(["7", "404"]))
    job = only(source)
    assert (job.external_id, job.title, job.company_name) == (
        "7",
        "Country Manager",
        "Example Corp",
    )
    assert (job.location_text, job.country_code, job.city) == (
        "Lekki, Lagos, Nigeria",
        "NG",
        "Lekki",
    )
    assert (job.work_mode, job.employment_type) == (None, "full_time")
    assert job.published_at == datetime(2026, 10, 3, tzinfo=UTC)
    assert len(asked) == 3


def test_bamboohr_places_and_closed_jobs() -> None:
    office = {"city": "Lusaka", "state": ".", "addressCountry": "Zambia"}
    job = only(feed("bamboohr", bamboo(["7"], location=office, locationType="1"))[0])
    assert (job.location_text, job.country_code) == ("Lusaka, Zambia", "ZM")
    assert job.work_mode is WorkMode.REMOTE
    source, _ = feed("bamboohr", bamboo(["7"], jobOpeningStatus="Closed"))
    assert source.fetch_page(None, FetchContext("x")).listings == []


def test_bamboohr_remote_jobs_without_an_office_name_the_country_they_hire_in() -> None:
    nowhere = {"city": None, "state": None, "addressCountry": None}
    hiring = {"country": "South Africa", "state": None, "city": None}
    reply = bamboo(["7"], location=nowhere, atsLocation=hiring, locationType="1")
    job = only(feed("bamboohr", reply)[0])
    assert (job.location_text, job.country_code) == ("South Africa", "ZA")
    assert (job.work_mode, job.remote_scope) == (WorkMode.REMOTE, "unspecified")


def test_bamboohr_refuses_an_employer_that_is_too_large() -> None:
    source, asked = feed("bamboohr", bamboo([str(i) for i in range(101)]))
    with pytest.raises(ConnectorError):
        source.fetch_page(None, FetchContext("x"))
    assert len(asked) == 1


@pytest.mark.parametrize(
    ("family", "reply"),
    [
        ("workable", {"jobs": [{**WORKABLE, "url": "https://evil.example/j/AB12"}]}),
        ("bamboohr", bamboo(["7"], jobOpeningShareUrl="https://evil.example/careers/7")),
    ],
)
def test_links_stay_on_the_employers_page(family: str, reply: Any) -> None:
    with pytest.raises(CandidateRejected):
        only(feed(family, reply)[0])

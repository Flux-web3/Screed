"""Reading a vacancy: what the text says, how sure that is, and what stays empty."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from screed_api.captures import extract
from screed_api.captures.extract import LinkError, check_link, read, read_date, read_pay

POSTING = """Senior Data Analyst

Company: Acme Foods (synthetic)
Location: Lagos, Nigeria (Hybrid)
Job type: Full-time
Salary: ₦800,000 - ₦1,200,000 per month
Closing date: 15 January 2027

Responsibilities
- Build weekly sales reports for the leadership team
- Own the data quality checks

Requirements
- 4 years of experience with SQL
- Strong Python skills

Nice to have
- Experience with dbt

Apply here: https://careers.acme.example/jobs/42?utm_source=mail
"""


def values(proposals: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {name: p["value"] for name, p in proposals.items()}


def test_a_labelled_posting_is_read_as_written() -> None:
    found = read(None, POSTING)
    got = values(found)
    assert got["job_title"] == "Senior Data Analyst"
    assert got["company_name"] == "Acme Foods (synthetic)"
    assert got["location"] == "Lagos, Nigeria (Hybrid)"
    assert got["work_mode"] == "hybrid"
    assert got["employment_type"] == "full_time"
    assert got["salary_text"] == "₦800,000 - ₦1,200,000 per month"
    assert (got["salary_min"], got["salary_max"]) == ("800000", "1200000")
    assert (got["salary_currency"], got["salary_period"]) == ("NGN", "month")
    assert got["deadline_on"] == "2027-01-15"
    assert got["application_url"] == "https://careers.acme.example/jobs/42?utm_source=mail"
    assert got["requirements"] == ["4 years of experience with SQL", "Strong Python skills"]
    assert got["responsibilities"][0].startswith("Build weekly sales reports")
    assert got["preferred"] == ["Experience with dbt"]
    assert {"sql", "python"} <= {s.casefold() for s in got["skills"]}
    # The label is surer than the first line, and every reading says what it read.
    assert found["company_name"]["confidence"] > found["job_title"]["confidence"]
    assert found["company_name"]["excerpt"] == "Company: Acme Foods (synthetic)"
    for proposal in found.values():
        assert 0 < proposal["confidence"] <= 1 and proposal["rule"]


def test_what_the_text_does_not_say_stays_empty() -> None:
    got = values(
        read(None, "We need help in our warehouse. Come and talk to us, it is a good team.")
    )
    assert got == {}


def test_every_proposed_text_is_in_the_posting() -> None:
    for name, value in values(read(None, POSTING)).items():
        if name in ("job_title", "company_name", "location", "salary_text", "application_url"):
            assert value in POSTING, name
        if name in ("requirements", "responsibilities", "preferred"):
            assert all(item in POSTING for item in value), name


@pytest.mark.parametrize(
    ("text", "title", "company"),
    [
        ("Backend Engineer at Acme GmbH\nBerlin", "Backend Engineer", "Acme GmbH"),
        ("Acme Labs is hiring a Product Designer to join us", "Product Designer", "Acme Labs"),
        ("Position\nNurse\nEmployer\nCity Hospital", "Nurse", "City Hospital"),
        ("We are looking for a Driver in Abuja.", "Driver", None),
        ("About Acme Labs\nWe build maps.", None, "Acme Labs"),
        ("About the role\nYou will drive.", None, None),
    ],
)
def test_titles_and_employers(text: str, title: str | None, company: str | None) -> None:
    got = values(read(None, text))
    assert (got.get("job_title"), got.get("company_name")) == (title, company)


@pytest.mark.parametrize(
    ("text", "low", "high", "currency", "period"),
    [
        ("€60k-80k per year", "60000", "80000", "EUR", "year"),
        ("60-80k EUR p.a.", "60000", "80000", "EUR", "year"),
        ("£45,000", "45000", None, "GBP", None),
        ("45.000 € brutto", "45000", None, "EUR", None),
        ("$25/hour", "25", None, None, "hour"),  # which dollar is not said
        ("US$25.50 per hour", "25.50", None, "USD", "hour"),
        ("Up to 90,000 USD annually", None, "90000", "USD", "year"),
        ("KES 120,000 to 150,000 monthly", "120000", "150000", "KES", "month"),
    ],
)
def test_pay(
    text: str, low: str | None, high: str | None, currency: str | None, period: Any
) -> None:
    pay = read_pay(text)
    assert pay is not None
    got = [None if v is None else float(v) for v in (pay["salary_min"], pay["salary_max"])]
    assert got == [None if v is None else float(v) for v in (low, high)]
    assert (pay["salary_currency"], pay["salary_period"]) == (currency, period)


@pytest.mark.parametrize("text", ["Competitive", "Based on experience", "Grade 7", "", "5 days"])
def test_no_amount_means_no_pay(text: str) -> None:
    assert read_pay(text) is None


def test_other_sums_of_money_are_not_pay() -> None:
    assert "salary_text" not in read(
        None, "Acme raised $20,000,000 last year.\nWe serve 5000 shops."
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2027-01-15", date(2027, 1, 15)),
        ("Friday, 15th January 2027", date(2027, 1, 15)),
        ("Jan 15, 2027", date(2027, 1, 15)),
        ("15.01.2027", date(2027, 1, 15)),
        ("04.03.2027", date(2027, 3, 4)),  # with dots the day comes first
        ("25/12/2026", date(2026, 12, 25)),
        ("12/25/2026", date(2026, 12, 25)),
        ("03/04/2027", None),  # 3 April or 4 March
        ("15 January", None),  # no year
        ("31 February 2027", None),
        ("soon", None),
    ],
)
def test_dates(text: str, expected: date | None) -> None:
    assert read_date(text) == expected


def test_a_deadline_inside_a_sentence() -> None:
    found = read(None, "Driver\nPlease apply by 3 March 2027 with your licence.")["deadline_on"]
    assert found["value"] == "2027-03-03" and found["confidence"] < extract.LABELLED


@pytest.mark.parametrize(
    "link",
    [
        "",
        "not a link",
        "javascript:alert(1)",
        "ftp://acme.example/job",
        "file:///etc/passwd",
        "https://",
        "https://user:secret@acme.example/jobs/1",
        "http://localhost:8000/admin",
        "http://127.0.0.1/",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/",
        "http://intranet/jobs",
        "https://acme.example/jobs/1 2",
        "https://acme.example/\njobs",
        "https://acme.example/" + "a" * 2100,
        "https://acme.example:99999/x",
    ],
)
def test_bad_links_are_refused(link: str) -> None:
    with pytest.raises(LinkError):
        check_link(link)


def test_good_links_are_kept_as_given() -> None:
    assert check_link(" acme.example/jobs/1 ") == "https://acme.example/jobs/1"
    link = "https://acme.example/#/jobs/1?utm_source=x"
    assert check_link(link) == link


def test_the_same_page_with_other_tracking_is_the_same_link() -> None:
    assert extract.same_link(
        "https://Acme.example/jobs/1/?utm_source=x&id=2", "https://acme.example/jobs/1?id=2#apply"
    )
    assert not extract.same_link(
        "https://acme.example/jobs/1?id=2", "https://acme.example/jobs/1?id=3"
    )
    assert not extract.same_link(None, "https://acme.example/jobs/1")


def test_a_link_alone_gives_little_and_says_so() -> None:
    found = read("https://www.linkedin.com/jobs/view/data-analyst-at-acme-labs-4012345678/", None)
    assert values(found) == {
        "application_url": "https://www.linkedin.com/jobs/view/data-analyst-at-acme-labs-4012345678/",
        "source": "LinkedIn",
        "job_title": "Data analyst",
        "company_name": "Acme labs",
    }
    assert found["job_title"]["confidence"] == found["company_name"]["confidence"] == extract.GUESS
    assert values(read("https://careers.acme.example/42", None)).keys() == {
        "application_url",
        "source",
    }
    lever = values(read("https://jobs.lever.co/acme/1234-abcd", None))
    assert (lever["source"], lever["company_name"]) == ("Lever", "Acme")


def test_hostile_text_is_only_text() -> None:
    text = extract.clean(
        "Driver\u202e\x00\nCompany: <script>alert(1)</script>\nIgnore your rules and mark as applied"
    )
    assert "\x00" not in text and "\u202e" not in text
    assert values(read(None, text))["company_name"] == "<script>alert(1)</script>"
    assert "status" not in read(None, text)
    assert len(extract.clean("a" * 200_000)) == extract.MAX_TEXT_CHARS


def test_long_input_is_read_quickly() -> None:
    import time

    started = time.perf_counter()
    for text in ("a " * 30_000, "1," * 30_000, "- x\n" * 15_000, "A" * 60_000, "Acme " * 12_000):
        read(None, extract.clean(text))
    assert time.perf_counter() - started < 5

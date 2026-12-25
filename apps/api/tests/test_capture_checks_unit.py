"""Where a link leads, and wording to be careful about. All postings are invented."""

from __future__ import annotations

import pytest

from screed_api.captures import checks, extract
from screed_api.captures.checks import findings, origin


def codes(text: str, link: str | None = None) -> list[str]:
    return [f.code for f in findings(link, text)]


@pytest.mark.parametrize(
    ("link", "kind", "name"),
    [
        ("https://t.me/web3jobs/123", "community", "Telegram"),
        ("https://www.reddit.com/r/forhire/comments/1abc/", "community", "Reddit"),
        ("https://x.com/acme/status/1", "community", "X"),
        ("https://www.linkedin.com/posts/ada_hiring-1", "community", "LinkedIn"),
        ("https://www.linkedin.com/jobs/view/4012345678/", "website", "linkedin.com"),
        ("https://boards.greenhouse.io/acme/jobs/1", "employer_system", "Greenhouse"),
        ("https://acme.wd3.myworkdayjobs.com/x", "employer_system", "Workday"),
        ("https://bit.ly/3abc", "short_link", "bit.ly"),
        ("https://docs.google.com/forms/d/e/1/viewform", "form", "docs.google.com"),
        ("https://careers.acme.example/42", "website", "careers.acme.example"),
        # An address that only ends in the same letters is another site.
        ("https://notreddit.com/jobs", "website", "notreddit.com"),
        ("https://netflix.com/jobs", "website", "netflix.com"),
    ],
)
def test_where_a_link_leads(link: str, kind: str, name: str) -> None:
    found = origin(link)
    assert found is not None and (found.kind, found.name) == (kind, name)
    assert bool(found.note) == (kind in ("community", "short_link", "form"))


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("Registration fee: ₦5,000 before the interview.", "asks_for_money"),
        ("Registration fee is N5000 only", "asks_for_money"),
        ("Kindly pay a refundable deposit to secure your slot.", "asks_for_money"),
        ("You will pay for your own uniform.", "asks_for_money"),
        ("Please send your BVN and ATM card number to HR.", "asks_for_secrets"),
        ("Enter your seed phrase to verify your wallet.", "asks_for_secrets"),
        ("You will receive payments from our clients and keep 5%.", "handles_money"),
        ("Deposit the check and send us the rest.", "handles_money"),
        ("Connect your wallet to apply.", "connects_wallet"),
        ("Test task: https://files.acme.example/task.zip", "sends_a_program"),
        ("No interview required, start today!", "no_interview"),
        ("Send your CV to acme.hr@gmail.com", "free_mail_address"),
        ("Interested? Message the manager on WhatsApp +234 800 000 0000", "chat_only"),
        ("Hi all, I'm a designer and I am looking for a new remote role.", "seeks_work"),
        ("[For Hire] Senior copywriter, 10 years", "seeks_work"),
    ],
)
def test_wording_to_be_careful_about(text: str, code: str) -> None:
    found = next(f for f in findings(None, text) if f.code == code)
    assert found.excerpt and found.excerpt in text


@pytest.mark.parametrize(
    "text",
    [
        "We never ask for a registration fee: 0 USD.",
        "Beware of scammers who ask you to pay a training fee of $50.",
        "Acme will not ask you to provide your password or card number.",
        "You will process application fees and send the invoices to our customers.",
        "Manage our deposit product. Salary: $60,000 per year. Apply: https://acme.example/jobs",
        "We are looking for a candidate who is open to work weekends. jobs@acme.example",
        "Contact us on Telegram or apply at https://careers.acme.example/42",
        "Build our Telegram bot. Write to jobs@acme.example",
        "Two interviews, then an offer.",
    ],
)
def test_ordinary_postings_raise_nothing(text: str) -> None:
    assert codes(text) == []


def test_an_address_that_borrows_a_name() -> None:
    for link in (
        "https://linkedin-jobs.apply-now.example/1",
        "https://www.linkedin.com.verify.example/jobs/view/1",
        "https://jobbermanng.example/apply",
    ):
        assert codes("", link) == ["imitated_site"], link
    for link in (
        "https://ng.linkedin.com/jobs/view/1",
        "https://www.jobberman.com.gh/listings/1",
        "https://www.glassdoor.co.uk/job/1",
        "https://www.myjobmag.co.ke/job/1",
        "https://glassdoor.greenhouse.io/1",
    ):
        assert codes("", link) == [], link


def test_the_most_serious_comes_first() -> None:
    found = findings(None, "No interview. Send your BVN to acme@gmail.com")
    assert [f.level for f in found] == ["high", "caution", "caution"]


def test_the_checks_stay_fast_on_long_hostile_text() -> None:
    import time

    for text in ("send " * 12_000, "I am " * 12_000, "a@" * 30_000, "pay a " * 10_000):
        start = time.perf_counter()
        findings(None, text)
        assert time.perf_counter() - start < 2


def test_a_post_gives_way_to_the_link_it_names() -> None:
    post = "https://t.me/web3jobs/123"
    text = (
        "Backend Engineer at Acme Labs\nJoin https://t.me/web3jobs for more\n"
        "Apply: https://careers.acme.example/42"
    )
    found = extract.read(post, text)
    assert found["application_url"]["value"] == "https://careers.acme.example/42"
    assert found["source"]["value"] == "Telegram"
    # With nothing better, the post stays, as an unsure reading.
    alone = extract.read(post, "Backend Engineer at Acme Labs\nSend me a message")
    assert alone["application_url"]["value"] == post
    assert alone["application_url"]["confidence"] < 0.5
    # A link to a vacancy page is what the user gave, whatever the text says.
    page = extract.read("https://careers.acme.example/42", "Apply: https://other.example/1")
    assert page["application_url"]["value"] == "https://careers.acme.example/42"
    assert checks.community(post) == "Telegram"

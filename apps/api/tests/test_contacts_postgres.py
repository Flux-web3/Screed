"""Personal contact details in adverts never reach the database, whichever source
sends them. Every name, address and number here is invented."""

from __future__ import annotations

import copy
import dataclasses
import json
import re
from typing import Any

import httpx
import pytest
from feed_board_answers import answer as feed_board_answer
from live_fixtures import ADZUNA_SEARCH, GREENHOUSE_BOARD, JOBICY_PAGE_1, LEVER_POSTINGS
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session, sessionmaker
from support import FakeClock
from test_ashby_recruitee_wwr_unit import WWR_FEED
from test_job_boards_unit import KEYS as JOB_BOARD_KEYS
from test_job_boards_unit import hnj, myjobmag, rfj, rfj_job, rwfa, usajobs, web3
from test_source_expansion_unit import (
    PLATSBANKEN_AD,
    REMOTEOK_JOB,
    himalayas_page,
    jobsly_job,
)

from screed_api.config import EmployerBoard, Settings
from screed_api.ingestion import approvals
from screed_api.ingestion.connectors import build_default_registry
from screed_api.ingestion.connectors.adzuna import adzuna_connectors
from screed_api.ingestion.connectors.african_boards import MYJOBMAG_SITES, african_board_connectors
from screed_api.ingestion.connectors.feed_boards import BOARDS, feed_board_connectors
from screed_api.ingestion.connectors.greenhouse import greenhouse_connectors
from screed_api.ingestion.connectors.jobicy import jobicy_connectors
from screed_api.ingestion.connectors.lever import lever_connectors
from screed_api.ingestion.connectors.national_boards import national_board_connectors
from screed_api.ingestion.connectors.open_boards import open_board_connectors
from screed_api.ingestion.connectors.remote_boards import remote_board_connectors
from screed_api.ingestion.connectors.weworkremotely import weworkremotely_connectors
from screed_api.ingestion.contacts import (
    CONTACT_REMOVED,
    PERSONAL_EMAIL,
    protect_contacts,
    without_personal_contacts,
)
from screed_api.ingestion.contracts import FetchContext, JobCandidate, WorkMode
from screed_api.ingestion.pipeline import IngestionPipeline
from screed_api.ingestion.registry import sync_source
from screed_api.ingestion.resilience import Clock
from screed_api.models import Job, JobSource, Source

PERSONAL = [
    "jane.doe@example.com", "jdoe@example.com", "jane@example.com", "Anna.Svensson+jobb@kommun.se",
    "jane.recruiter@example.com", "hr.jane@example.com", "careers@gmail.com", "hiring.acme@yahoo.co.uk",
    "a.b (at) example.se", "a.b[at]example.se", "recruiting (at) example.com", "x_y@sub.example.co.za",
    "talentedjane@example.com", "peoples@example.com",
]  # fmt: skip
SHARED = [
    "accommodations@example.com", "Accessibility@example.com", "careers@example.com",
    "hr@example.com", "talent.acquisition@example.com", "talentacquisition@example.com",
    "hr-privacy@example.com", "jobs+apply@example.com", "security@example.com",
    "accommodation-request@example.co.uk", "ReasonableAccommodations@example.com",
    "recruitingops@example.com", "accessibleinterviewing@example.com",
    "registrator@kommun.se", "rekrytering@example.se", "humanresources@example.com",
]  # fmt: skip
NOT_ADDRESSES = [
    "Follow @example", "python@3", "rules@taxonomy", "50k @ month", "a @ b.com",
    "https://example.com/apply?ref=1", "https://medium.com/@example/post",
]  # fmt: skip


@pytest.mark.parametrize("address", PERSONAL)
def test_a_personal_address_is_removed(address: str) -> None:
    assert without_personal_contacts(f"Write to {address}, or apply.") == (
        f"Write to {CONTACT_REMOVED}, or apply."
    )


@pytest.mark.parametrize("words", SHARED + NOT_ADDRESSES)
def test_a_shared_mailbox_and_other_text_stay(words: str) -> None:
    line = f"Contact: {words}. Thanks"
    assert without_personal_contacts(line) == line


@pytest.mark.parametrize(
    "number",
    [
        "070-123 45 67", "08-123 456 78", "0701234567", "+46 (0)70-123 45 67", "+46701234567",
        "0123 – 45 67 89", "+234 803 555 0101", "0044 20 7946 0958", "+1 (212) 555-0101",
        "0803 555 0101",
    ],
)  # fmt: skip
def test_a_phone_number_is_removed(number: str) -> None:
    assert without_personal_contacts(f"Tel: {number}, ask") == f"Tel: {CONTACT_REMOVED}, ask"


@pytest.mark.parametrize(
    "words",
    [
        "Lön 30 000-45 000 kr", "2026-12-24 08:00-17:00", "ref 2026-000123456", "50 000 000 kr",
        "10.000.000", "org.nr 556123-4567", "24/7, 100%", "$120,000 - $150,000", "0900-1700",
        "01/02/2027", "+1 800 555 0101", "0800 555 010", "ID 0012345678", "+10 000 000 users",
    ],
)  # fmt: skip
def test_other_numbers_stay(words: str) -> None:
    assert without_personal_contacts(words) == words


@pytest.mark.parametrize(
    "number", ["212-555-0101", "(212) 555-0101", "1-212-555-0101", "212 555 0101"]
)
def test_an_american_number_is_removed_unless_it_is_a_service_line(number: str) -> None:
    assert without_personal_contacts(f"Text Jane: {number}, ask") == (
        f"Text Jane: {CONTACT_REMOVED}, ask"
    )
    for words in ("For an accommodation call", "Equal Employment Opportunity office, at"):
        assert without_personal_contacts(f"{words} {number}.") == f"{words} {number}."


@pytest.mark.parametrize(
    "label",
    ["Ref ", "Ref. ", "Ref: ", "Reference: ", "Reference no. ", "Job ID: ", "Job number ",
     "Vacancy ref: ", "Requisition ", "Req #", "(ref: "],
)  # fmt: skip
@pytest.mark.parametrize("number", ["0123456789", "123-456-7890"])
def test_a_number_right_after_a_reference_label_stays(label: str, number: str) -> None:
    assert without_personal_contacts(f"Quote {label}{number} today") == (
        f"Quote {label}{number} today"
    )


@pytest.mark.parametrize(
    "words",
    ["Reference: call ", "Reference Jane ", "Mobile number: ", "Preference ", "Phone no. ",
     "Job ID 12, tel ", "Questions about the job? ", "Position: call "],
)  # fmt: skip
def test_a_phone_number_near_such_a_word_is_still_removed(words: str) -> None:
    for number in ("0123456789", "212-555-0101"):
        assert without_personal_contacts(words + number) == words + CONTACT_REMOVED
    assert without_personal_contacts("Ref +46701234567") == f"Ref {CONTACT_REMOVED}"


def test_a_short_number_is_removed_only_next_to_a_contact_word() -> None:
    assert without_personal_contacts("Send a WhatsApp to 9123 4567 now") == (
        f"Send a WhatsApp to {CONTACT_REMOVED} now"
    )
    for words in (
        "Postcode 9123 4567",
        "from 8000 9000 users",
        "Call 800-555-0101",
        "ref 123-456-78901",
    ):
        assert without_personal_contacts(words) == words


@pytest.mark.parametrize(
    "contact",
    [
        "jane at example dot com", "jane.doe [at] example [dot] com",
        "jane (at) example (dot) co (dot) uk", "https://wa.me/2348035550101",
        "wa.me/+2348035550101", "https://api.whatsapp.com/send?phone=2348035550101&text=Hi",
        "https://t.me/jane_doe", "t.me/jane_doe",
    ],
)  # fmt: skip
def test_a_contact_written_another_way_is_removed(contact: str) -> None:
    assert without_personal_contacts(f"Ask {contact} today") == f"Ask {CONTACT_REMOVED} today"


def test_a_telegram_name_is_removed() -> None:
    for words in ("Telegram: @", "telegram @", "Telegram me at @"):
        assert without_personal_contacts(f"{words}jane_doe, ask") == (
            f"{words[:-1]}{CONTACT_REMOVED}, ask"
        )


@pytest.mark.parametrize(
    "words",
    [
        "Experience with Telegram bots", "Build Telegram bots. Follow us @example on X",
        "WhatsApp Business API", "careers at example dot com", "Work at example dot com",
        "https://chat.whatsapp.com/abc", "https://example.com/t.me", "Meet at noon. Dot the i",
    ],
)  # fmt: skip
def test_other_mentions_of_a_chat_or_a_place_stay(words: str) -> None:
    assert without_personal_contacts(words) == words


NUMBERS_LIKE_PHONES = [
    "0123456789", "212-555-0101", "1-212-555-0101", "+46701234567", "070-123.45.67",
    "0046701234567", "(212)555-0101",
]  # fmt: skip


@pytest.mark.parametrize("number", NUMBERS_LIKE_PHONES)
@pytest.mark.parametrize(
    "link",
    [
        "https://jobs.example.com/apply?id={}", "http://example.com:8080/a?x=1&ref={}&lang=en",
        "https://example.com/jobs/{}", "https://example.com/apply/{}/start", "HTTPS://EXAMPLE.COM/?ID={}",
        "https://example.com/careers#job={}", "https://example.com/apply#/position/{}",
        "www.example.com/apply?jid={}", "jobs.example.com/apply?gh_jid={}",
        "https://example.com/a,b;c=1/apply?id={}", "https://example.com/go?to=https%3A%2F%2Fx.example%2F{}",
        "https://example.com/apply?ids[]={}&utm_source=board", "https://user.example.co.uk/jobs-{}",
        "https://xn--exmple-cua.example/jobb?annons={}", "https://example.com/apply.php?id={}~2",
    ],
)  # fmt: skip
def test_a_link_in_the_text_keeps_its_numbers(link: str, number: str) -> None:
    link = link.format(number)
    for words in (
        "{}", "Apply: {}", "Call us, or apply at {} today.", "({} )", "<{}>", '"{}"',
        "Mobile {}\nnext line", "{} {}",
    ):  # fmt: skip
        words = words.replace("{}", link)
        assert without_personal_contacts(words) == words


def test_a_number_beside_a_link_is_still_removed() -> None:
    link = "https://jobs.example.com/apply?id=0123456789"
    assert without_personal_contacts(
        f"Apply at {link} or call 0701234567. Text Jane: 212-555-0101, WhatsApp 9123 4567, {link}"
    ) == (
        f"Apply at {link} or call {CONTACT_REMOVED}. Text Jane: {CONTACT_REMOVED}, "
        f"WhatsApp {CONTACT_REMOVED}, {link}"
    )
    # Not links, or the link is over before the number begins.
    for before in (
        "tel:", "sms:", "callto:", "www.example.com, ", "www.example.com;Tel:", "example.com ",
        "Thanks.Tel/SMS:", "https://example.com/jobs;", "https://example.com/jobs,Tel:",
        "Questions? ", "www.example.com|", "(https://example.com/jobs)",
    ):  # fmt: skip
        assert without_personal_contacts(f"{before}0701234567?") == f"{before}{CONTACT_REMOVED}?"


def test_a_contact_in_a_link_is_still_removed() -> None:
    """A chat with one person and a personal address go, whatever the link around them."""
    for contact in (
        "https://wa.me/2348035550101", "https://api.whatsapp.com/send?phone=2348035550101",
        "https://t.me/jane_doe", "mailto:jane.doe@example.com",
    ):  # fmt: skip
        cleaned = without_personal_contacts(
            f"Ask {contact} or see https://example.com/?id=0123456789"
        )
        assert "2348035550101" not in cleaned and "jane" not in cleaned
        assert cleaned.endswith("or see https://example.com/?id=0123456789")
    kept = "https://example.com/apply?to=jobs@example.com&id=0123456789"
    assert without_personal_contacts(kept) == kept


def test_a_mark_for_links_that_is_already_in_the_text_changes_nothing() -> None:
    for words in ("\ue000", "a \ue000 https://example.com/?id=0123456789 \ue000 b"):
        assert without_personal_contacts(words) == words


@pytest.mark.parametrize(
    "value",
    [
        "https://," * 20_000,
        "https://example.com/?id=0123456789 " * 5_000,
        "a.bb/," * 30_000,
        "www." * 50_000,
        "a." * 40 + "com/?" * 30_000,
        "\ue000" * 200_000,
        "a at a dot " * 20_000,
        "telegram " * 20_000,
        "a" * 200_000,
        "careers" * 20_000,
        "0 " * 50_000,
        "a." * 50_000,
    ],
)
def test_a_hostile_text_is_read_quickly(value: str) -> None:
    import time

    started = time.monotonic()
    without_personal_contacts(value + "@")
    assert time.monotonic() - started < 3


# --- every adapter ------------------------------------------------------------------------

LINE = f"Ask {PERSONAL[0]} or +46 70 123 45 67. Help: {SHARED[0]}."
CLEAN = f"Ask {CONTACT_REMOVED} or {CONTACT_REMOVED}. Help: {SHARED[0]}."


def _with(record: Any, **changes: Any) -> Any:
    return {**copy.deepcopy(record), **changes}


ANSWERS: dict[str, Any] = {
    "greenhouse-examplecorp": {"jobs": [_with(GREENHOUSE_BOARD["jobs"][0], content=LINE)]},
    "lever-acme": [_with(LEVER_POSTINGS[0], descriptionPlain=LINE)],
    "adzuna-za": _with(
        ADZUNA_SEARCH, count=1, results=[_with(ADZUNA_SEARCH["results"][0], description=LINE)]
    ),
    "jobicy": _with(
        JOBICY_PAGE_1, jobCount=1, jobs=[_with(JOBICY_PAGE_1["jobs"][0], jobDescription=LINE)]
    ),
    "himalayas": himalayas_page(description=LINE),
    "remoteok": [{"legal": "terms"}, _with(REMOTEOK_JOB, description=LINE)],
    "jobsly": f"<jobs>{jobsly_job(1, description=LINE)}</jobs>",
    "platsbanken": {"hits": [_with(PLATSBANKEN_AD, description={"text": LINE})]},
    "weworkremotely": WWR_FEED.replace("Sell.", LINE),
    "remotefirstjobs": rfj(rfj_job(description=LINE)),
    "realworkfromanywhere": rwfa(LINE),
    "web3career": web3(description=LINE),
    "usajobs": usajobs(UserArea={"Details": {"JobSummary": LINE}}),
    **{
        f"myjobmag-{country.lower()}": myjobmag(link=f"https://{host}/job/1", description=LINE)
        for country, host in MYJOBMAG_SITES.items()
    },
    "hotnigerianjobs": hnj("Clerk at Example Bank").replace(
        "Example is recruiting an accountant in Awka.", LINE
    ),
    **{board.key: feed_board_answer(board.key, LINE) for board in BOARDS},
}
#: Its answer holds no job text.
TEXTLESS = {board.key for board in BOARDS if board.family == "devitjobs"} | {"nelex"}


def config() -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        ingestion_greenhouse_boards=[EmployerBoard(token="examplecorp", company="Example Corp")],
        ingestion_lever_sites=[EmployerBoard(token="acme", company="Acme")],
        adzuna_countries=["za"],
        adzuna_app_id="id",
        adzuna_app_key="key",
        **JOB_BOARD_KEYS,
    )


def adapter(key: str) -> Any:
    def answer(request: httpx.Request) -> httpx.Response:
        body = ANSWERS[key]
        return httpx.Response(200, **({"text": body} if isinstance(body, str) else {"json": body}))

    transport = httpx.MockTransport(answer)
    for family in (
        greenhouse_connectors, lever_connectors, adzuna_connectors, jobicy_connectors,
        remote_board_connectors, national_board_connectors, open_board_connectors,
        african_board_connectors, feed_board_connectors, weworkremotely_connectors,
    ):  # fmt: skip
        for descriptor, make in family(config(), transport=transport):
            if descriptor.source_key == key:
                return make()
    raise AssertionError(key)


def test_every_registered_source_is_covered_here() -> None:
    registry = build_default_registry(config())
    assert {k for k in registry.keys() if not k.startswith("fixture")} == set(ANSWERS)


@pytest.mark.parametrize("key", sorted(set(ANSWERS) - TEXTLESS))
def test_only_the_text_changes(key: str) -> None:
    """The application link, identity, employer and credit are the publisher's own."""
    source = adapter(key)
    [listing] = source.fetch_page(None, FetchContext(key)).listings
    before = source.normalize(listing)
    after = protect_contacts(before)
    assert CLEAN in after.description and LINE in before.description
    assert after.model_copy(update={"description": None}) == before.model_copy(
        update={"description": None}
    )


@pytest.mark.postgres
@pytest.mark.parametrize("key", sorted(set(ANSWERS) - TEXTLESS))
def test_no_source_can_store_a_personal_contact(
    key: str,
    pg_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(approvals, "APPROVED_SOURCES", frozenset({key}))
    source = adapter(key)
    source.descriptor = dataclasses.replace(
        source.descriptor, authorization_status=approvals.authorization_for(key)
    )
    clock = FakeClock()  # no real waiting between requests
    pipeline = IngestionPipeline(
        pg_session_factory, config(), clock=Clock(clock.monotonic, clock.sleep)
    )
    with pg_session_factory() as session, session.begin():
        sync_source(session, source.descriptor)
        session.execute(update(Source).where(Source.source_key == key).values(is_enabled=True))
    pipeline.run(source, trigger="test")
    with pg_session_factory() as session:
        job, link = session.execute(select(Job, JobSource).join(JobSource)).one()
        # A publisher that forbids it: none of its text is kept, clean or not.
        textless = key in approvals.OWNER_DECISIONS and not approvals.OWNER_DECISIONS[key].extract
        assert job.description is None if textless else CLEAN in job.description
        assert link.original_url.startswith("https://")
        tables = session.scalars(
            text("select table_name from information_schema.tables where table_schema = 'public'"
                 " and table_type = 'BASE TABLE'")
        ).all()  # fmt: skip
        stored = json.dumps(
            [session.scalars(text(f'select t::text from "{t}" t')).all() for t in tables]
        )
    for place in (stored, caplog.text):
        assert "jane.doe" not in place and "123 45 67" not in place
    assert (SHARED[0] in stored) is not textless


@pytest.mark.postgres
def test_postgresql_reads_the_pattern_the_same_way(
    pg_session_factory: sessionmaker[Session],
) -> None:
    """The clean-up of stored jobs (docs/OPERATIONS.md) uses this pattern in SQL."""
    plain = [a for a in PERSONAL if "@" in a]
    with pg_session_factory() as session:
        for words in plain + SHARED + NOT_ADDRESSES:
            line = f"Write to {words}, please"
            found = session.scalar(
                text("select regexp_replace(:line, :pattern, '#', 'gi')"),
                {"line": line, "pattern": PERSONAL_EMAIL},
            )
            assert found == re.sub(PERSONAL_EMAIL, "#", line, flags=re.IGNORECASE)


def test_a_title_is_covered_too() -> None:
    candidate = JobCandidate(
        external_id="1",
        title="Nurse, call 070-123 45 67",
        company_name="Example",
        original_url="https://example.com/1",
        work_mode=WorkMode.REMOTE,
    )
    assert protect_contacts(candidate).title == f"Nurse, call {CONTACT_REMOVED}"

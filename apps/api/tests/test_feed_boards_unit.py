"""Boards read through one connector (``connectors/feed_boards.py``). No network."""

from __future__ import annotations

import html
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest
from feed_board_answers import POSTER, answer, devit, rss, singapore

from screed_api import geo
from screed_api.config import Settings
from screed_api.ingestion.approvals import OPEN_PERMISSIONS, WITHHELD_SOURCES
from screed_api.ingestion.connectors.common import html_to_text
from screed_api.ingestion.connectors.feed_boards import BOARDS, feed_board_connectors
from screed_api.ingestion.contracts import (
    AuthorizationStatus,
    CandidateRejected,
    ConnectorError,
    FetchContext,
    JobCandidate,
    RejectionReason,
    SourceConnector,
    WorkMode,
)

KEYS = [board.key for board in BOARDS]
PERMITTED = {"nycjobs", "pythonorg", "teachingvacancies"}
#: Permitted, but not approved because of its data.
HELD_BACK: set[str] = set()
#: Listed without the publisher's agreement, as a search result only.
DECIDED = {"authenticjobs", "cryptojobslist", "jobzilla", "myjobnigeria", "nelex"}


class Server:
    def __init__(self, reply: Any) -> None:
        self.reply = reply
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        reply = self.reply
        if isinstance(reply, httpx.Response):
            return reply
        if isinstance(reply, str):
            return httpx.Response(200, text=reply)
        return httpx.Response(200, json=reply)


def board(key: str, reply: Any = None) -> tuple[SourceConnector, Server]:
    server = Server(answer(key) if reply is None else reply)
    settings = Settings(_env_file=None, environment="test")
    pairs = feed_board_connectors(settings, transport=httpx.MockTransport(server))
    return {d.source_key: make for d, make in pairs}[key](), server


def jobs(key: str, reply: Any = None) -> list[JobCandidate]:
    source, _ = board(key, reply)
    page = source.fetch_page(None, FetchContext(key))
    return [source.normalize(listing) for listing in page.listings]


def only(key: str, reply: Any = None) -> JobCandidate:
    [job] = jobs(key, reply)
    return job


@pytest.mark.parametrize("key", KEYS)
def test_every_board_gives_a_job_with_its_own_link_and_no_poster(key: str) -> None:
    source, server = board(key)
    page = source.fetch_page(None, FetchContext(key))
    [job] = [source.normalize(listing) for listing in page.listings]
    policy = source.descriptor.policy
    assert job.title and job.external_id
    assert httpx.URL(job.original_url).host == httpx.URL(policy.attribution_url).host
    assert "utm_" not in job.original_url
    assert policy.attribution_required and policy.attribution_text
    assert POSTER not in repr(job)
    assert {r.url.scheme for r in server.requests} == {"https"}
    assert not policy.store_raw_payload and not policy.structured_data_allowed
    # None is known to be a complete list, so absence never closes a job.
    assert not policy.close_when_unseen and not source.descriptor.full_snapshot


@pytest.mark.parametrize("key", KEYS)
def test_a_wrong_answer_is_an_error_not_an_empty_import(key: str) -> None:
    for reply in ("<html>Blocked</p>", httpx.Response(503), {"unexpected": True}):
        source, _ = board(key, reply)
        with pytest.raises(ConnectorError):
            source.fetch_page(None, FetchContext(key))


@pytest.mark.parametrize("key", KEYS)
def test_a_link_to_another_site_is_refused(key: str) -> None:
    if key == "nycjobs" or key.startswith("devitjobs"):
        return  # SCREED builds these links from the posting's own ID
    source, _ = board(key)
    [listing] = source.fetch_page(None, FetchContext(key)).listings
    text = repr(listing.payload)
    host = httpx.URL(source.descriptor.policy.attribution_url).host
    moved = eval(  # noqa: S307 - our own fixture
        text.replace("beta.jobs.nhs.uk", "evil.example").replace(host, "evil.example")
    )
    with pytest.raises(CandidateRejected) as refused:
        source.normalize(type(listing)(payload=moved, external_id=listing.external_id))
    assert refused.value.reason is RejectionReason.INVALID_URL


def test_only_licensed_boards_and_the_owners_decisions_are_approved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from conftest import SHIPPED_APPROVALS, SHIPPED_OPEN_PERMISSIONS

    assert SHIPPED_APPROVALS & set(KEYS) == PERMITTED - HELD_BACK | DECIDED - {"myjobnigeria"}
    assert {entry.key for entry in BOARDS if entry.held_back} == HELD_BACK
    withheld = HELD_BACK | WITHHELD_SOURCES.keys()
    assert not withheld & SHIPPED_OPEN_PERMISSIONS.keys()  # no acknowledgement starts it
    assert not withheld & SHIPPED_APPROVALS
    assert set(KEYS) - PERMITTED - DECIDED <= SHIPPED_OPEN_PERMISSIONS.keys()
    for entry in BOARDS:
        asked = entry.commercial_use.startswith("Not confirmed")
        assert asked == (entry.key not in PERMITTED)
    assert OPEN_PERMISSIONS == {}  # the suite's default: nothing may run
    assert {d.authorization_status for d, _ in feed_board_connectors(Settings(_env_file=None))} == {
        AuthorizationStatus.PENDING_REVIEW
    }


def test_pages_stop_at_the_boards_own_limit() -> None:
    source, server = board("jobweb-ke")
    cursor, read = None, 0
    while True:
        page = source.fetch_page(cursor, FetchContext("jobweb-ke"))
        read += 1
        cursor = page.next_cursor
        if cursor is None:
            break
    assert read == 3
    asked = [dict(r.url.params) for r in server.requests]
    assert asked == [
        {"post_type": "job_listing"},
        {"post_type": "job_listing", "paged": "2"},
        {"post_type": "job_listing", "paged": "3"},
    ]


# --- what each board says, and what it does not -------------------------------------------


def test_teaching_vacancies() -> None:
    job = only("teachingvacancies")
    assert (job.company_name, job.city, job.country_code) == (
        "Example Primary Academy", "Dartford", "GB",
    )  # fmt: skip
    assert (job.salary_min, job.salary_max, job.salary_currency, job.salary_period) == (
        Decimal("26016.00"), Decimal("27274"), "GBP", "year",
    )  # fmt: skip
    assert job.employment_type == "part_time"
    assert job.closes_at == datetime(2027, 1, 15, 9, tzinfo=UTC)
    reply = answer("teachingvacancies")
    reply["data"][0]["baseSalary"]["value"]["value"] = "£38,049 to £45,445 pro rata"
    assert only("teachingvacancies", reply).salary_max is None  # not a plain range
    del reply["data"][0]["baseSalary"]
    assert only("teachingvacancies", reply).salary_max is None


def test_teaching_vacancies_follows_the_stated_pages() -> None:
    first = answer("teachingvacancies")
    for following, cursor in (("https://example.gov.uk/?page=2", "2"), (None, None)):
        source, server = board("teachingvacancies", first | {"links": {"next": following}})
        page = source.fetch_page(None, FetchContext("teachingvacancies"))
        assert len(page.listings) == 1 and page.next_cursor == cursor
        assert len(server.requests) == 1
    source, _ = board("teachingvacancies", first | {"links": {"next": "x"}})
    # Five pages are read on purpose; the last of them needs no further answer.
    assert source.fetch_page("5", FetchContext("teachingvacancies")).next_cursor is None


@pytest.mark.parametrize(
    "links",
    [
        "absent", None, {}, [], "text", 7, {"next": ""}, {"next": " "}, {"next": 3},
        {"next": False}, {"next": {}}, {"prev": None, "last": None},
    ],
)  # fmt: skip
def test_teaching_vacancies_without_a_stated_next_page_is_not_complete(links: Any) -> None:
    reply = {k: v for k, v in answer("teachingvacancies").items() if k != "links"}
    source, server = board(
        "teachingvacancies", reply | ({} if links == "absent" else {"links": links})
    )
    page = source.fetch_page(None, FetchContext("teachingvacancies"))
    assert len(page.listings) == 1  # what was sent is used
    assert page.next_cursor is not None  # but the run does not end as complete
    with pytest.raises(ConnectorError) as failed:
        source.fetch_page(page.next_cursor, FetchContext("teachingvacancies"))
    assert failed.value.code == "incomplete_feed" and not failed.value.retryable
    assert len(server.requests) == 1  # nor is a page guessed


def test_nyc_postings_stay_open_until_their_last_day_is_over() -> None:
    job = only("nycjobs")
    assert job.closes_at == datetime(2027, 1, 7, tzinfo=UTC)
    assert job.original_url == "https://cityjobs.nyc.gov/jobs?q=810170"
    assert (job.salary_min, job.salary_period) == (Decimal("41000"), "year")
    assert job.description == "Build things.\n\nMinimum qualifications: A diploma."
    _, server = board("nycjobs")
    source, server = board("nycjobs")
    source.fetch_page("2", FetchContext("nycjobs"))
    asked = server.requests[0].url.params
    assert asked["$where"] == "posting_type='External'" and asked["$offset"] == "500"


def test_python_board_splits_title_employer_and_place() -> None:
    job = only("pythonorg")
    assert (job.title, job.company_name) == ("Backend Engineer, Data", "Example, Inc.")
    assert (job.city, job.country_code, job.work_mode) == ("Berlin", "DE", None)
    assert job.description == "Build things."
    link = "https://www.python.org/jobs/1/"
    remote = only("pythonorg", rss("Dev, Example", link, "Remote, Remote, Europe <p>x</p>"))
    assert (remote.work_mode, remote.remote_scope) == (WorkMode.REMOTE, "regions")
    unnamed = rss("Developer", link, "Paris, France <p>x</p>")
    with pytest.raises(CandidateRejected):
        only("pythonorg", unnamed)


def test_python_board_dates_jobs_and_leaves_out_those_whose_page_is_gone() -> None:
    """Seen on 2026-12-25: 3 of 20 pages were missing, and only the pages state a date."""
    links = [f"https://www.python.org/jobs/{n}/" for n in (8239, 8139)]
    entries = "".join(
        f"<item><title>Dev, Example</title><link>{link}</link><guid>{link}</guid>"
        "<description>Paris, France</description></item>"
        for link in links
    )
    seen: list[str] = []

    def reply(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path == "/jobs/feed/rss/":
            return httpx.Response(200, text=f"<rss><channel>{entries}</channel></rss>")
        if request.url.path == "/jobs/8139/":
            return httpx.Response(404)
        page = 'Posted <time datetime="2026-11-30T05:52:57.989522+00:00">30 November</time>'
        return httpx.Response(200, text=page)

    settings = Settings(_env_file=None, environment="test")
    pairs = feed_board_connectors(settings, transport=httpx.MockTransport(reply))
    [(descriptor, make)] = [p for p in pairs if p[0].source_key == "pythonorg"]
    source = make()
    [listing] = source.fetch_page(None, FetchContext("pythonorg")).listings
    job = source.normalize(listing)
    assert job.original_url == links[0]
    assert job.published_at == datetime(2026, 11, 30, 5, 52, 57, 989522, tzinfo=UTC)
    assert seen == ["/jobs/feed/rss/", "/jobs/8239/", "/jobs/8139/"]
    assert descriptor.max_requests_per_run >= 21


def test_authentic_jobs_names_the_employer_after_the_last_at() -> None:
    job = only("authenticjobs")
    assert (job.title, job.company_name) == ("Designer, Look at Me", "Example Studio")
    assert job.location_text is None and job.source_metadata["summary_only"] is True
    with pytest.raises(CandidateRejected):
        only("authenticjobs", rss("Designer", "https://authenticjobs.com/job/2/x/", "Text"))


@pytest.mark.parametrize("key", ["authenticjobs", "djangojobs", "elixirjobs"])
def test_feeds_that_never_say_when_a_job_ends_do_not_bring_old_ones(key: str) -> None:
    old = answer(key).replace("Wed, 23 Dec 2026 18:54:48", "Fri, 21 Nov 2025 16:05:35")
    with pytest.raises(CandidateRejected) as refused:
        only(key, old)
    assert "old advert" in str(refused.value.detail)


def test_django_jobs_reads_the_feeds_own_fields() -> None:
    job = only("djangojobs")
    assert (job.title, job.company_name) == ("Data Engineer", "Example Energy")
    assert (job.city, job.country_code, job.work_mode) == ("Lagos", "NG", WorkMode.HYBRID)
    assert job.employment_type == "full_time"
    for place, scope, countries in (
        ("Remote (Germany)", "countries", ("DE",)),
        ("Remote - Worldwide", "worldwide", ()),
        ("Remote", "unspecified", ()),
    ):
        reply = answer("djangojobs").replace("Lagos, Nigeria", place).replace("hybrid", "remote")
        remote = only("djangojobs", reply)
        assert (remote.work_mode, remote.remote_scope) == (WorkMode.REMOTE, scope)
        assert remote.eligible_countries == countries


def test_elixir_jobs_reads_the_facts_above_the_text() -> None:
    source, server = board("elixirjobs")
    [listing] = source.fetch_page(None, FetchContext("elixirjobs")).listings
    job = source.normalize(listing)
    assert (job.work_mode, job.eligible_regions) == (WorkMode.REMOTE, ("europe",))
    assert (job.employment_type, job.company_name) == ("full_time", None)
    assert job.description == "Build things."
    # Its server answers 500 when it is asked for XML types only.
    assert server.requests[0].headers["Accept"] == "*/*"


def test_crypto_jobs_list_places() -> None:
    job = only("cryptojobslist")
    assert (job.title, job.company_name) == ("Rust Engineer", "Example Labs")
    assert (job.city, job.country_code, job.published_at) == ("Lagos", "NG", None)
    several = answer("cryptojobslist").replace("Lagos, Nigeria", "Brazil, Peru, South Africa")
    assert only("cryptojobslist", several).country_code is None
    remote = only("cryptojobslist", answer("cryptojobslist").replace("Lagos, Nigeria", "Remote"))
    assert (remote.work_mode, remote.remote_scope) == (WorkMode.REMOTE, "unspecified")


def test_working_nomads_eligibility() -> None:
    job = only("workingnomads")
    assert (job.remote_scope, job.eligible_countries) == ("countries", ("US", "ZA"))
    for label, scope in (("Global", "worldwide"), ("Time zone: CET (+/- 3 hours)", "unspecified")):
        reply = [{**answer("workingnomads")[0], "location": label}]
        assert only("workingnomads", reply).remote_scope == scope


def test_golang_and_vue_places() -> None:
    assert only("golangprojects").country_code == "DK"
    link = "https://www.golangprojects.com/x.html"
    remote = only("golangprojects", rss("Dev @ Example", link, "Remote - Build."))
    assert (remote.work_mode, remote.remote_scope) == (WorkMode.REMOTE, "unspecified")
    vue = only("vuejobs")
    assert (vue.title, vue.company_name) == ("R&D Developer", "Example AG")
    assert (vue.city, vue.country_code, vue.description) == ("Lubbock", "US", "Build things.")


def test_vuejobs_date_is_the_one_on_the_job_page() -> None:
    """The feed gives 25 December where the job's page says 18 December (2026-12-25)."""
    link = "https://vuejobs.com/jobs/developer"
    text = "<p>Employer: Example AG</p>"
    job = only("vuejobs", rss("Dev", link, text, pubDate="Fri, 25 Dec 2026 17:07:32 +0000"))
    assert job.published_at == datetime(2026, 12, 18, 17, 7, 32, tzinfo=UTC)
    assert only("vuejobs", rss("Dev", link, text, pubDate="")).published_at is None


def test_get_on_board_reads_each_category() -> None:
    job = only("getonboard")
    assert (job.company_name, job.country_code) == ("Empresa Ejemplo", "BR")
    assert job.work_mode is WorkMode.HYBRID and job.remote_scope is None
    source, server = board("getonboard")
    page = source.fetch_page("18", FetchContext("getonboard"))
    assert page.next_cursor is None and server.requests[0].url.path.endswith("/other/jobs")
    with pytest.raises(ConnectorError):
        source.fetch_page("19", FetchContext("getonboard"))


def test_devitjobs_skips_paused_jobs_and_keeps_stated_limits() -> None:
    job = only("devitjobs-uk")
    assert (job.remote_scope, job.eligible_countries) == ("countries", ("GB",))
    assert (job.salary_max, job.salary_currency, job.skills) == (
        Decimal("60000"), "GBP", ("Python",),
    )  # fmt: skip
    unsaid = [{**devit("")[0], "remoteType": None}]
    assert only("devitjobs-de", unsaid).remote_scope == "unspecified"
    assert only("devitjobs-us").original_url == "https://devitjobs.com/jobs/Example-Engineer"


def test_nhs_times_are_british_and_links_are_current() -> None:
    job = only("nhsjobs")
    assert job.published_at == datetime(2026, 7, 7, 15, 22, 37, tzinfo=UTC)
    assert job.closes_at == datetime(2027, 1, 8, tzinfo=UTC)
    assert job.location_text == "Poole, BH15 2JB, United Kingdom"
    assert job.salary_max is None and job.source_metadata["stated_salary"] == "£30.27"


def test_singapore_keeps_what_the_employer_hides_hidden() -> None:
    job = only("mycareersfuture")
    assert (job.company_name, job.salary_max) == ("EXAMPLE PTE. LTD.", Decimal("4000"))
    # Singapore's days: midnight there is 16:00 UTC of the day before.
    assert job.published_at == datetime(2026, 12, 23, 16, tzinfo=UTC)
    assert job.closes_at == datetime(2027, 1, 23, 16, tzinfo=UTC)
    reply = singapore("x")
    reply["results"][0]["metadata"] |= {"isHideSalary": True, "isHideEmployerName": True}
    hidden = only("mycareersfuture", reply)
    assert hidden.company_name is None and hidden.salary_max is None


def test_african_boards() -> None:
    zimbabwe = only("vacancymail")
    assert (zimbabwe.title, zimbabwe.country_code) == ("Matron", "ZW")
    assert zimbabwe.closes_at == datetime(2027, 1, 3, tzinfo=UTC)
    kenya, ghana, uganda = only("jobweb-ke"), only("jobweb-gh"), only("ugandanjobline")
    assert (kenya.title, kenya.company_name) == ("Team Lead", "Example Ltd")
    assert ghana.company_name is None  # "Reputable Company" names nobody
    assert (uganda.title, uganda.company_name) == ("Store Incharge", "Example Packaging")
    assert (uganda.city, uganda.country_code) == ("Kampala", "UG")
    abroad = rss("Cook – Example", "https://theugandanjobline.com/c.html", "<p>Cook abroad.</p>")
    assert only("ugandanjobline", abroad).country_code is None


@pytest.mark.parametrize(
    "title", ["Submit CVs – New Recruitment at Example", "Graduate roles at Example (6 Positions)"]
)
def test_a_round_up_is_not_a_vacancy(title: str) -> None:
    with pytest.raises(CandidateRejected) as refused:
        only("jobweb-ke", rss(title, "https://jobwebkenya.com/jobs/x/", "Text"))
    assert refused.value.reason is RejectionReason.INVALID_RECORD


def test_science_feeds_and_euraxess_name_the_institution() -> None:
    job = only("naturecareers")
    assert (job.company_name, job.title) == ("Example University", "Faculty: Biology")
    assert job.external_id == "12834735"
    assert only("euraxess").company_name == "University of Example"


def test_a_long_list_is_read_once_and_handed_over_in_parts() -> None:
    long = [{**devit("")[0], "_id": f"d{n}"} for n in range(1201)]
    source, server = board("devitjobs-us", long)
    cursor, sizes, seen = None, [], set()
    while True:
        page = source.fetch_page(cursor, FetchContext("devitjobs-us"))
        sizes.append(len(page.listings))
        seen |= {listing.external_id for listing in page.listings}
        cursor = page.next_cursor
        if cursor is None:
            break
    assert sizes == [500, 500, 201] and len(seen) == 1201 and len(server.requests) == 1
    for wrong in ("x", "1:x", "-1", "1:-5"):
        with pytest.raises(ConnectorError):
            source.fetch_page(wrong, FetchContext("devitjobs-us"))


def test_html_that_a_feed_encoded_twice_becomes_text() -> None:
    twice = (
        "&lt;div class=&quot;intro&quot;&gt;&lt;p&gt;Hello &amp;amp; welcome&lt;/p&gt;&lt;/div&gt;"
    )
    assert html_to_text(twice) == "Hello & welcome"
    assert html_to_text(f"Intro<br>{twice}") == "Intro\n\nHello & welcome"
    for words in ("You know the &lt;div&gt; tag", "a &lt; b and c &gt; d"):
        assert html_to_text(words) == html.unescape(words)


def test_an_encoded_tag_without_its_end_is_text() -> None:
    for words in (
        "Use &lt;p&gt; and &lt;div&gt;", "&lt;/p&gt; then &lt;p&gt;", "&lt;p&gt; ends &lt;/div&gt;",
    ):  # fmt: skip
        assert html_to_text(words) == html.unescape(words)
    assert html_to_text("&lt;ul&gt; &lt;p&gt;a&lt;/p&gt;") == "a"  # any pair is enough


@pytest.mark.parametrize(
    "unit",
    [
        "&lt;p&gt;", "&lt;div&gt;&lt;p&gt;", "&lt;p ", "&lt;/p&gt;&lt;p&gt;", "&lt;h1&gt;&lt;/h2&gt;",
        "&amp;lt;p&amp;gt;", "<p>", "<", "</", "<!--", "<![CDATA[", "<a b='", "<script>",
        "<script></", "<textarea>", "&#", " \n",
    ],
)  # fmt: skip
def test_a_huge_or_malformed_advert_is_read_quickly(unit: str) -> None:
    """Quadratic work would need minutes here; the limit is loose for a slow machine."""
    import time

    started = time.monotonic()
    text = html_to_text(unit * (3_000_000 // len(unit)))
    assert time.monotonic() - started < 10
    assert len(text or "") <= 100_000


def test_a_long_advert_is_cut_between_tags_and_keeps_its_cleanup() -> None:
    paragraph = "<p class='x'>Build <b>things</b> &amp; more</p><script>steal()</script>"
    text = html_to_text(paragraph * 2_000)
    assert text is not None and text.count("Build things & more") == 2_000
    assert "steal" not in text and "<" not in text
    # The input ends inside a tag, or inside a script: neither is shown as text.
    filler = "<i></i>" * 142_856  # 999,992 characters
    assert html_to_text(f"Hello{filler[:-7]}<a href='https://example.com/x'>there</a>") == "Hello"
    assert html_to_text(f"Hello<script>{filler}hidden</script>") == "Hello"


def test_boards_that_show_only_their_newest_jobs_do_not_hide_the_others() -> None:
    newest = {
        descriptor.source_key
        for descriptor, _ in feed_board_connectors(Settings(_env_file=None))
        if descriptor.policy.feed_window_days
    }
    assert newest == {"teachingvacancies", "nhsjobs", "mycareersfuture", "vacancymail"}


def test_devitjobs_abroad_are_not_put_in_the_boards_own_country() -> None:
    canada = only("devitjobs-us", [{**devit("")[0], "stateCategory": "Canada"}])
    assert (canada.country_code, canada.location_text) == ("CA", "Leeds, Canada")
    assert canada.eligible_countries == ("CA",)
    assert (canada.salary_max, canada.salary_currency) == (None, None)
    vienna = {**devit("")[0], "actualCity": "Vienna", "latitude": 48.2, "longitude": 16.4}
    job = only("devitjobs-de", [vienna])
    assert (job.country_code, job.location_text) == (None, "Vienna")
    assert (job.remote_scope, job.salary_max) == ("unspecified", None)


@pytest.mark.parametrize(
    ("text", "country"),
    [
        # Nigeria: states, towns and the short forms boards use for them.
        *((place, "NG") for place in (
            "Lagos", "Lagos State", "Lagos, Nigeria", "Remote, Lagos, Nigeria", "Lagos, LA",
            "Victoria Island, Lagos", "Ikeja", "Abuja, FCT", "FCT", "Benin City", "Benin City, Edo",
            "Edo State", "Niger State", "Minna, Niger", "Asaba, DE", "Asaba, Delta", "Jos, PL",
            "Delta State", "Rivers State", "Port Harcourt, RI", "Uyo, AK", "Kano, KN",
            "Kaduna, KD", "Cross River", "Rivers, Nigeria", "North Central, Nigeria",
            "Lagos; Abuja", "Lagos, Nigeria / Remote", "Nigeria (Remote)",
        )),
        # Its neighbours and namesakes stay what they are.
        ("Niger", "NE"), ("Niamey, Niger", "NE"), ("Benin", "BJ"), ("Cotonou, Benin", "BJ"),
        ("Lagos, Portugal", "PT"), ("Accra, GA", "GH"), ("Nairobi, KE", "KE"),
        ("Durban, KZN", "ZA"), ("Lagos, Nigeria; Nairobi, Kenya", None),
        ("Lagos, Nigeria or London, United Kingdom", None),
        # Not certain, so no country.
        ("Delta", None), ("Rivers", None), ("Plateau", None), ("Edo", None), ("Remote", None),
        ("Georgia", None), ("", None), (None, None),
        # Elsewhere, as before.
        ("Atlanta, Georgia", "US"), ("Tbilisi, Georgia", "GE"), ("Nashville, TN", "US"),
        ("Wilmington, DE", "US"), ("Berlin, DE", "DE"), ("Bratislava, SK", "SK"),
    ],
)  # fmt: skip
def test_a_place_gets_its_own_country_or_none(text: str | None, country: str | None) -> None:
    assert geo.country_of_place(text) == country

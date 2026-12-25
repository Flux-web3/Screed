"""Unit tests for the Batch 6 live connectors (no network: httpx.MockTransport)."""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest
from live_fixtures import (
    ADZUNA_SEARCH,
    GREENHOUSE_BOARD,
    JOBICY_PAGE_1,
    JOBICY_PAGE_2,
    LEVER_POSTINGS,
    copy_of,
)
from pydantic import ValidationError

from screed_api.config import EmployerBoard, Settings
from screed_api.ingestion.approvals import authorization_for
from screed_api.ingestion.connectors import (
    adzuna,
    build_default_registry,
    greenhouse,
    jobicy,
    lever,
)
from screed_api.ingestion.connectors.common import (
    amount,
    employment_type,
    html_to_text,
    parse_timestamp,
    work_mode_from_label,
)
from screed_api.ingestion.contracts import (
    AuthorizationStatus,
    CandidateRejected,
    ConnectorError,
    FetchContext,
    JobCandidate,
    RejectionReason,
    SourceKind,
    WorkMode,
)
from screed_api.ingestion.registry import SourceNotRunnable, ensure_runnable
from screed_api.models import Source
from screed_api.worker.tasks import plan_schedules

BOARD = EmployerBoard(token="examplecorp", company="Example Corp")
SITE = EmployerBoard(token="acme", company="Acme", region="eu")


def settings(**values: Any) -> Settings:
    return Settings(_env_file=None, environment="test", **values)


class Recorder:
    """MockTransport handler that records requests and replays responses."""

    def __init__(self, *responses: httpx.Response | dict | list) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, httpx.Response):
            return response
        return httpx.Response(200, json=response)


def first(pairs):
    descriptor, factory = pairs[0]
    return descriptor, factory()


CTX = FetchContext(source_key="test")


# --- shared helpers -------------------------------------------------------------------


def test_html_to_text_drops_scripts_and_keeps_structure() -> None:
    text = html_to_text("<p>One &amp; two</p><script>x()</script><ul><li>A</li><li>B</li></ul>")
    assert text == "One & two\n\n• A\n• B"
    assert html_to_text("&lt;p&gt;Hi&lt;/p&gt;", unescape_first=True) == "Hi"
    assert html_to_text("   ") is None and html_to_text(None) is None


@pytest.mark.parametrize(
    ("label", "mode"),
    [
        ("Remote - Africa", WorkMode.REMOTE),
        ("Nairobi (Hybrid)", WorkMode.HYBRID),
        ("Lagos, Nigeria", None),
        ("Remoteville", None),
        (None, None),
    ],
)
def test_work_mode_only_from_explicit_words(label: str | None, mode: WorkMode | None) -> None:
    assert work_mode_from_label(label) == mode


def test_amounts_dates_and_employment_labels() -> None:
    assert amount("1,200.5", field_name="x") == Decimal("1200.50")
    assert amount(0, field_name="x") is None
    for bad in (-1, "abc", True, "NaN"):
        with pytest.raises(CandidateRejected) as caught:
            amount(bad, field_name="x")
        assert caught.value.reason is RejectionReason.INVALID_SALARY
    assert parse_timestamp("2026-12-10T09:00:00Z", field_name="d") == datetime(
        2026, 12, 10, 9, tzinfo=UTC
    )
    with pytest.raises(CandidateRejected):
        parse_timestamp("2026-12-10T09:00:00", field_name="d")  # no zone: not guessed
    assert employment_type("Full-Time") == "full_time"
    assert employment_type("Contract (6 months)") is None


# --- authorization ------------------------------------------------------------------------


def test_live_sources_default_to_pending_review_and_unscheduled() -> None:
    assert authorization_for("greenhouse-examplecorp") is AuthorizationStatus.PENDING_REVIEW
    assert (
        authorization_for("x", approved=frozenset({"x"}), rejected=frozenset())
        is AuthorizationStatus.APPROVED
    )
    assert (
        authorization_for("x", approved=frozenset({"x"}), rejected=frozenset({"x"}))
        is AuthorizationStatus.REJECTED
    )
    registry = build_default_registry(
        settings(
            ingestion_greenhouse_boards=[BOARD],
            ingestion_lever_sites=[SITE],
            adzuna_countries=["za"],
            jobicy_geo=["emea"],
        )
    )
    live = [k for k in registry.keys() if registry.descriptor(k).kind is SourceKind.LIVE]
    boards = {
        "authenticjobs",
        "cryptojobslist",
        "devitjobs-ch",
        "devitjobs-de",
        "devitjobs-uk",
        "devitjobs-us",
        "djangojobs",
        "elixirjobs",
        "euraxess",
        "getonboard",
        "golangprojects",
        "himalayas",
        "hotnigerianjobs",
        "jobsly",
        "jobweb-gh",
        "jobweb-ke",
        "jobzilla",
        "mycareersfuture",
        "myjobmag-gh",
        "myjobmag-ke",
        "myjobmag-ng",
        "myjobmag-za",
        "myjobnigeria",
        "naturecareers",
        "nelex",
        "nhsjobs",
        "nycjobs",
        "platsbanken",
        "pythonorg",
        "realworkfromanywhere",
        "remotefirstjobs",
        "remoteok",
        "sciencecareers",
        "teachingvacancies",
        "ugandanjobline",
        "usajobs",
        "vacancymail",
        "vuejobs",
        "web3career",
        "weworkremotely",
        "wordpressjobs",
        "workingnomads",
    }
    assert set(live) == boards | {
        "adzuna-za",
        "greenhouse-examplecorp",
        "jobicy-emea",
        "lever-acme",
    }
    for key in live:
        assert registry.descriptor(key).authorization_status is AuthorizationStatus.PENDING_REVIEW
    scheduled = {spec.params.get("source_key") for spec in plan_schedules(registry, settings())}
    assert not scheduled & set(live)


def test_approved_source_is_scheduled_no_more_often_than_its_minimum() -> None:
    descriptor, _ = first(jobicy.jobicy_connectors(settings()))
    approved = dataclasses.replace(descriptor, authorization_status=AuthorizationStatus.APPROVED)

    class OneSource:
        def keys(self) -> list[str]:
            return [approved.source_key]

        def descriptor(self, key: str):
            return approved

    specs = plan_schedules(OneSource(), settings(worker_ingestion_interval_minutes=30))  # type: ignore[arg-type]
    ingest = [s for s in specs if s.task_type == "ingest"]
    assert ingest[0].interval_seconds == 7200


def test_gates_order_approval_then_credentials_then_kill_switch() -> None:
    descriptor, _ = first(adzuna.adzuna_connectors(settings(adzuna_countries=["za"])))
    assert descriptor.credentials_configured is False
    source = Source(source_key="adzuna-za", is_enabled=True)
    with pytest.raises(SourceNotRunnable) as caught:
        ensure_runnable(source, descriptor, settings())
    assert caught.value.code == "source_not_approved"
    approved = dataclasses.replace(descriptor, authorization_status=AuthorizationStatus.APPROVED)
    with pytest.raises(SourceNotRunnable) as caught:
        ensure_runnable(source, approved, settings())
    assert caught.value.code == "credentials_missing"
    ready = dataclasses.replace(approved, credentials_configured=True)
    source.is_enabled = False
    with pytest.raises(SourceNotRunnable) as caught:
        ensure_runnable(source, ready, settings())
    assert caught.value.code == "source_disabled"


def test_board_configuration_is_validated() -> None:
    with pytest.raises(ValidationError):
        EmployerBoard(token="../admin", company="X")
    with pytest.raises(ValidationError):
        settings(adzuna_countries=["z@"])


# --- Greenhouse ---------------------------------------------------------------------------


def greenhouse_connector(handler) -> greenhouse.GreenhouseConnector:
    pairs = greenhouse.greenhouse_connectors(
        settings(ingestion_greenhouse_boards=[BOARD]), transport=httpx.MockTransport(handler)
    )
    return first(pairs)[1]


def test_greenhouse_fetches_the_whole_board_with_content() -> None:
    recorder = Recorder(copy_of(GREENHOUSE_BOARD))
    connector = greenhouse_connector(recorder)
    page = connector.fetch_page(None, CTX)
    assert page.next_cursor is None and len(page.listings) == 3
    request = recorder.requests[0]
    assert (
        str(request.url)
        == "https://boards-api.greenhouse.io/v1/boards/examplecorp/jobs?content=true"
    )
    assert connector.descriptor.full_snapshot is True
    assert connector.descriptor.urls_identify_jobs is True


def greenhouse_job(**changes: Any) -> JobCandidate:
    board = copy_of(GREENHOUSE_BOARD)
    board["jobs"] = [board["jobs"][0] | changes]
    connector = greenhouse_connector(Recorder(board))
    [listing] = connector.fetch_page(None, CTX).listings
    return connector.normalize(listing)


def test_a_greenhouse_board_longer_than_one_page_is_read_once_and_completely() -> None:
    board = copy_of(GREENHOUSE_BOARD)
    board["jobs"] = [board["jobs"][0] | {"id": n} for n in range(1, 6)]
    recorder = Recorder(board)
    connector = greenhouse_connector(recorder)
    context = FetchContext("test", max_items_per_page=2)
    seen, cursor = [], None
    while True:
        page = connector.fetch_page(cursor, context)
        assert len(page.listings) <= 2
        seen += [listing.external_id for listing in page.listings]
        if (cursor := page.next_cursor) is None:
            break
    assert seen == ["1", "2", "3", "4", "5"]
    assert len(recorder.requests) == 1


@pytest.mark.parametrize(
    ("label", "scope", "countries", "regions"),
    [
        # Labels employers used on 2026-12-25.
        ("Home based - Worldwide", "worldwide", (), ()),
        ("Home based - EMEA", "regions", (), ("emea",)),
        ("Home Based - Americas; Home based - EMEA", "regions", (), ("emea", "latam", "north_america")),
        ("Home based - EMEA; Office Based - London, UK", "regions", (), ("emea",)),
        ("Remote Sweden", "countries", ("SE",), ()),
        ("Remote in USA; Austin, Texas, USA", "countries", ("US",), ()),
        ("Republic of Ireland (Remote)", "countries", ("IE",), ()),
        ("Remote, Nigeria", "countries", ("NG",), ()),
        ("Remote locations: Cote D'Ivoire, Kenya, Nigeria and Thailand.", "countries", ("CI", "KE", "NG", "TH"), ()),
        ("Remote", "unspecified", (), ()),
        ("Remote - Somewhere", "unspecified", (), ()),
        ("Remote Germany; Remote Somewhere", "unspecified", (), ()),
        ("Distributed", "unspecified", (), ()),
    ],
)  # fmt: skip
def test_greenhouse_remote_labels_say_who_may_apply(
    label: str, scope: str, countries: tuple[str, ...], regions: tuple[str, ...]
) -> None:
    job = greenhouse_job(location={"name": label})
    assert (job.work_mode, job.remote_scope) == (WorkMode.REMOTE, scope)
    assert (job.eligible_countries, job.eligible_regions) == (countries, regions)
    assert job.country_code == (countries[0] if len(countries) == 1 else None)
    assert job.location_text == label


@pytest.mark.parametrize(
    ("label", "offices", "text", "country", "mode"),
    [
        ("Hybrid", ["Austin, Texas, United States"], "Austin, Texas, United States", "US", WorkMode.HYBRID),
        ("In-Office", ["Lagos, Nigeria"], "Lagos, Nigeria", "NG", None),
        ("Hybrid", ["Lagos, Nigeria", "London, United Kingdom"], "Lagos, Nigeria; London, United Kingdom", None, WorkMode.HYBRID),
        ("Hybrid", [None], "Hybrid", None, WorkMode.HYBRID),
        ("Dublin", ["Dublin, Ireland"], "Dublin", "IE", None),
        ("Dublin", ["London, United Kingdom"], "Dublin", None, None),
    ],
)  # fmt: skip
def test_greenhouse_offices_say_where_a_job_is_when_the_label_does_not(
    label: str, offices: list[str | None], text: str, country: str | None, mode: WorkMode | None
) -> None:
    job = greenhouse_job(
        location={"name": label}, offices=[{"name": "Office", "location": o} for o in offices]
    )
    assert (job.location_text, job.country_code, job.work_mode) == (text, country, mode)
    assert job.remote_scope is None


def test_greenhouse_normalizes_only_stated_facts() -> None:
    connector = greenhouse_connector(Recorder(copy_of(GREENHOUSE_BOARD)))
    listings = connector.fetch_page(None, CTX).listings
    job = connector.normalize(listings[0])
    assert job.external_id == "4012345"
    assert job.company_name == "Example Corp"
    assert job.description == "Build payment APIs.\n\n• Python\n• PostgreSQL"
    assert job.location_text == "Lagos, Nigeria"
    # The location names its country (D-139); the city stays part of the text.
    assert job.work_mode is None and job.country_code == "NG" and job.city is None
    assert job.published_at == datetime(2026, 12, 10, 9, tzinfo=UTC)
    assert job.salary_min is None and job.employment_type is None
    meta = job.source_metadata
    assert meta["departments"] == ["Engineering"] and meta["requisition_id"] == "ENG-104"
    assert meta["provenance"]["published_at"] == "first_published"
    assert "work_mode" not in meta["provenance"]

    remote = connector.normalize(listings[1])
    assert remote.work_mode is WorkMode.REMOTE and remote.published_at is None
    assert remote.source_metadata["provenance"]["work_mode"].startswith("location.name")

    with pytest.raises(ValidationError):  # javascript: URL is refused by the candidate model
        connector.normalize(listings[2])


@pytest.mark.parametrize(
    ("response", "code", "retryable"),
    [
        (httpx.Response(404), "not_found", False),
        (httpx.Response(429, headers={"Retry-After": "7"}), "rate_limited", True),
        (httpx.Response(503), "upstream_unavailable", True),
        (httpx.Response(200, json={"jobs": "nope"}), "invalid_response", False),
        (httpx.Response(200, content=b"<html>"), "invalid_response", False),
    ],
)
def test_greenhouse_errors_map_to_retry_policy(
    response: httpx.Response, code: str, retryable: bool
) -> None:
    connector = greenhouse_connector(Recorder(response))
    with pytest.raises(ConnectorError) as caught:
        connector.fetch_page(None, CTX)
    assert (caught.value.code, caught.value.retryable) == (code, retryable)
    if code == "rate_limited":
        assert caught.value.retry_after_seconds == 7


def test_redirect_to_another_host_is_refused() -> None:
    connector = greenhouse_connector(
        Recorder(httpx.Response(302, headers={"Location": "https://evil.example/jobs"}))
    )
    with pytest.raises(ConnectorError) as caught:
        connector.fetch_page(None, CTX)
    assert caught.value.code == "host_not_allowed"


# --- Lever --------------------------------------------------------------------------------


def lever_connector(handler, page_size: int = 2) -> lever.LeverConnector:
    descriptor, connector = first(
        lever.lever_connectors(
            settings(ingestion_lever_sites=[SITE]), transport=httpx.MockTransport(handler)
        )
    )
    connector.page_size = page_size
    return connector


def test_lever_paginates_with_skip_and_limit_until_a_short_page() -> None:
    postings = copy_of(LEVER_POSTINGS)
    recorder = Recorder(postings[:2], postings[2:])
    connector = lever_connector(recorder)
    first_page = connector.fetch_page(None, CTX)
    assert first_page.next_cursor == "skip:2"
    second = connector.fetch_page(first_page.next_cursor, CTX)
    assert second.next_cursor is None and len(second.listings) == 1
    urls = [str(r.url) for r in recorder.requests]
    assert urls[0] == "https://api.eu.lever.co/v0/postings/acme?mode=json&skip=0&limit=2"
    assert urls[1].endswith("skip=2&limit=2")
    with pytest.raises(ConnectorError):
        connector.fetch_page("offset:9", CTX)


def test_lever_maps_workplace_salary_and_commitment() -> None:
    connector = lever_connector(Recorder())
    designer, support, platform = (
        connector.normalize(lever.RawListing(payload=p, external_id=p["id"]))
        for p in copy_of(LEVER_POSTINGS)
    )
    assert designer.work_mode is WorkMode.HYBRID and designer.country_code == "GH"
    assert (designer.salary_min, designer.salary_max) == (Decimal("40000.00"), Decimal("55000.00"))
    assert (designer.salary_currency, designer.salary_period) == ("USD", "year")
    assert designer.employment_type == "full_time"
    assert "Requirements\n• Figma\n• Research" in designer.description
    assert designer.source_metadata["created_at_ms"] == 1765200000000
    assert designer.published_at is None  # createdAt is undocumented: metadata only
    assert (
        support.work_mode is None
        and support.employment_type is None
        and support.country_code is None
    )
    assert platform.work_mode is WorkMode.ON_SITE
    assert platform.salary_min is None and platform.salary_currency is None  # 0/0 = undisclosed


# --- Adzuna -------------------------------------------------------------------------------

SECRET_KEY = "adzuna-test-key-123456"


def adzuna_connector(handler, **values: Any) -> adzuna.AdzunaConnector:
    config = {"adzuna_countries": ["za"], "adzuna_app_id": "app-1", "adzuna_app_key": SECRET_KEY}
    config.update(values)
    return first(
        adzuna.adzuna_connectors(settings(**config), transport=httpx.MockTransport(handler))
    )[1]


def test_adzuna_requires_credentials_before_any_request() -> None:
    recorder = Recorder()
    connector = adzuna_connector(recorder, adzuna_app_id=None, adzuna_app_key=None)
    with pytest.raises(ConnectorError) as caught:
        connector.fetch_page(None, CTX)
    assert caught.value.code == "missing_credentials" and not recorder.requests


def test_adzuna_errors_never_contain_the_key() -> None:
    connector = adzuna_connector(Recorder(httpx.Response(401)))
    with pytest.raises(ConnectorError) as caught:
        connector.fetch_page(None, CTX)
    assert caught.value.code == "unauthorized"
    assert SECRET_KEY not in caught.value.message and SECRET_KEY not in repr(caught.value)
    assert SECRET_KEY not in repr(settings(adzuna_app_key=SECRET_KEY))


def test_adzuna_paginates_by_page_number_with_bounded_pages() -> None:
    full = copy_of(ADZUNA_SEARCH)
    recorder = Recorder(full, full)
    connector = adzuna_connector(recorder, adzuna_results_per_page=2, adzuna_max_pages=2)
    page = connector.fetch_page(None, CTX)
    assert page.next_cursor == "page:2"
    assert connector.fetch_page("page:2", CTX).next_cursor is None  # max pages reached
    params = recorder.requests[0].url.params
    assert recorder.requests[0].url.path == "/v1/api/jobs/za/search/1"
    assert params["results_per_page"] == "2" and params["sort_by"] == "date"
    assert params["max_days_old"] == "7"


def test_adzuna_incremental_window_follows_the_last_success() -> None:
    connector = adzuna_connector(Recorder())
    now = datetime(2026, 12, 19, 12, tzinfo=UTC)
    assert connector.max_days_old({}, now) == 7
    assert connector.max_days_old({"last_success_at": "2026-12-18T12:00:00+00:00"}, now) == 2
    assert connector.max_days_old({"last_success_at": "2026-11-01T00:00:00+00:00"}, now) == 7
    state = connector.next_sync_state({}, now)
    assert state == {"last_success_at": "2026-12-19T12:00:00+00:00"}


def test_adzuna_keeps_estimates_and_unstated_currency_out_of_salary() -> None:
    connector = adzuna_connector(Recorder())
    ads = copy_of(ADZUNA_SEARCH)["results"]
    accountant = connector.normalize(adzuna.RawListing(payload=ads[0], external_id="4400000001"))
    assert accountant.title == "Accountant"
    assert accountant.salary_min is None and accountant.salary_currency is None
    assert accountant.source_metadata["salary_reported"] == {
        "min": "360000.00",
        "max": "420000.00",
        "predicted": True,
    }
    assert accountant.published_at is None  # Adzuna's "created" is not the employer's date
    assert accountant.source_metadata["adzuna_created"] == "2026-12-14T07:00:00Z"
    assert accountant.country_code == "ZA" and accountant.employment_type == "full_time"
    assert accountant.canonical_url == "https://www.adzuna.co.za/land/ad/4400000001?se=abc"
    assert accountant.source_metadata["description_truncated"] is True
    warehouse = connector.normalize(adzuna.RawListing(payload=ads[1], external_id="4400000002"))
    assert warehouse.employment_type == "contract"
    assert connector.descriptor.policy.attribution_text == "Adzuna"
    assert connector.descriptor.urls_identify_jobs is False


# --- Jobicy -------------------------------------------------------------------------------


def jobicy_connector(handler, geo: list[str] | None = None) -> jobicy.JobicyConnector:
    return first(
        jobicy.jobicy_connectors(
            settings(jobicy_geo=geo or []), transport=httpx.MockTransport(handler)
        )
    )[1]


def test_jobicy_follows_next_cursor_while_has_more() -> None:
    recorder = Recorder(copy_of(JOBICY_PAGE_1), copy_of(JOBICY_PAGE_2))
    connector = jobicy_connector(recorder, ["emea"])
    page = connector.fetch_page(None, CTX)
    assert page.next_cursor == "eyJvZmZzZXQiOjJ9"
    assert connector.fetch_page(page.next_cursor, CTX).next_cursor is None
    assert dict(recorder.requests[0].url.params) == {"count": "100", "geo": "emea"}
    assert recorder.requests[1].url.params["cursor"] == "eyJvZmZzZXQiOjJ9"
    assert connector.descriptor.full_snapshot is False  # 7-day window: absence is not closure


@pytest.mark.parametrize(
    ("label", "country"),
    [
        ("USA", "US"),
        ("UK", "GB"),
        ("Türkiye", "TR"),
        ("Canada,  USA", None),  # several countries: never reduced to one
        ("EMEA", None),
        ("Anywhere", None),
        ("Atlantis", None),
        (None, None),
    ],
)
def test_jobicy_country_only_from_a_single_country_label(
    label: str | None, country: str | None
) -> None:
    payload = {**copy_of(JOBICY_PAGE_2)["jobs"][0], "jobGeo": label}
    connector = jobicy_connector(lambda _: httpx.Response(500))
    candidate = connector.normalize(jobicy.RawListing(payload=payload, external_id="1"))
    assert candidate.country_code == country


def test_jobicy_success_false_is_a_retryable_upstream_error() -> None:
    connector = jobicy_connector(Recorder({"success": False, "jobs": []}))
    with pytest.raises(ConnectorError) as caught:
        connector.fetch_page(None, CTX)
    assert caught.value.retryable


def test_jobicy_normalization_credits_jobicy_and_keeps_its_url() -> None:
    connector = jobicy_connector(Recorder())
    jobs = copy_of(JOBICY_PAGE_1)["jobs"]
    sales = connector.normalize(jobicy.RawListing(payload=jobs[0], external_id="169998"))
    assert sales.original_url == "https://jobicy.com/jobs/169998-enterprise-sales-engineer"
    assert sales.work_mode is WorkMode.REMOTE and sales.location_text == "EMEA"
    assert sales.description == "Sell secure software."
    assert (sales.salary_min, sales.salary_currency, sales.salary_period) == (
        Decimal("90000.00"),
        "EUR",
        "year",
    )
    assert sales.closes_at == datetime(2027, 1, 18, 23, 59, 59, tzinfo=UTC)
    assert sales.employment_type == "full_time"
    writer = connector.normalize(jobicy.RawListing(payload=jobs[1], external_id="169999"))
    assert writer.employment_type is None  # "Full-Time" and "Contract": ambiguous
    assert writer.closes_at is None
    policy = connector.descriptor.policy
    assert (policy.attribution_text, policy.attribution_url) == ("Jobicy", "https://jobicy.com")
    assert policy.structured_data_allowed is False


def test_policies_never_store_raw_payloads_or_allow_structured_data_by_default() -> None:
    for policy in (
        greenhouse.GREENHOUSE_POLICY,
        lever.LEVER_POLICY,
        adzuna.ADZUNA_POLICY,
        jobicy.JOBICY_POLICY,
    ):
        assert policy.store_raw_payload is False
        assert policy.structured_data_allowed is False
        assert policy.terms_reviewed_on == "2026-12-19"
        assert json.dumps(policy.as_json())

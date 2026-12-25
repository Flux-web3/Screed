"""Database-free tests for the ingestion building blocks."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from pydantic import ValidationError
from support import FakeClock

from screed_api.config import Settings
from screed_api.ingestion.connectors import build_default_registry
from screed_api.ingestion.connectors.fixture import (
    FixtureConnector,
    fixture_descriptor,
    load_dataset,
)
from screed_api.ingestion.contracts import (
    AuthorizationStatus,
    ConnectorDescriptor,
    ConnectorError,
    FetchContext,
    JobCandidate,
    RejectionReason,
    SourceKind,
    SourcePolicy,
    rejection_from_validation_error,
)
from screed_api.ingestion.http import HttpJsonClient, parse_retry_after, redact_url
from screed_api.ingestion.normalization import (
    canonicalize_url,
    content_fingerprint,
    normalize_company_name,
)
from screed_api.ingestion.persistence import PreparedCandidate, dedupe_within_page
from screed_api.ingestion.resilience import (
    Clock,
    RateLimiter,
    RetryPolicy,
    RetryStats,
    call_with_retry,
)

# --- URL canonicalization -------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("HTTPS://Jobs.Example.COM/Role/1/", "https://jobs.example.com/Role/1"),
        (
            "https://jobs.example.com:443/a?utm_source=x&b=2&a=1#apply",
            "https://jobs.example.com/a?a=1&b=2",
        ),
        ("http://jobs.example.com:8080/a?gclid=abc", "http://jobs.example.com:8080/a"),
        ("https://jobs.example.com", "https://jobs.example.com/"),
        ("https://user:pw@jobs.example.com/x", "https://jobs.example.com/x"),
        ("  https://jobs.example.com/x?ref=board  ", "https://jobs.example.com/x?ref=board"),
    ],
)
def test_canonicalize_url(raw: str, expected: str) -> None:
    assert canonicalize_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "ftp://jobs.example.com/x",
        "jobs.example.com/x",
        "",
        "https://",
        "https://a b.example/x",
        "https://example.com:notaport/",
        "https://example.com/" + "a" * 2100,
    ],
)
def test_canonicalize_url_rejects_invalid(raw: str) -> None:
    with pytest.raises(ValueError):
        canonicalize_url(raw)


def test_company_normalization_is_conservative() -> None:
    assert normalize_company_name("  ACME,  Corp. ") == normalize_company_name("acme corp")
    assert normalize_company_name("Acme Ltd") != normalize_company_name("Acme Inc")
    assert normalize_company_name("...") is None


def test_fingerprint_is_order_independent_and_type_stable() -> None:
    first = content_fingerprint({"a": Decimal("1.50"), "b": "x"})
    second = content_fingerprint({"b": "x", "a": Decimal("1.5")})
    assert first == second
    assert first != content_fingerprint({"a": Decimal("1.6"), "b": "x"})


# --- candidate validation ---------------------------------------------------


def _candidate(**overrides: object) -> JobCandidate:
    values: dict[str, object] = {
        "external_id": "42",
        "title": "  Backend   Engineer ",
        "original_url": "https://jobs.example.com/42?utm_medium=feed",
    }
    values.update(overrides)
    return JobCandidate(**values)  # type: ignore[arg-type]


def test_candidate_normalizes_fields() -> None:
    candidate = _candidate(
        country_code="ng",
        salary_currency="ngn",
        salary_min="100",
        published_at=datetime(2026, 1, 1, 10, tzinfo=timezone_plus(1)),
        external_id=" 42 ",
    )
    assert candidate.title == "Backend Engineer"
    assert candidate.canonical_url == "https://jobs.example.com/42"
    assert candidate.original_url.endswith("utm_medium=feed")
    assert candidate.country_code == "NG"
    assert candidate.salary_currency == "NGN"
    assert candidate.external_id == "42"
    assert candidate.published_at == datetime(2026, 1, 1, 9, tzinfo=UTC)
    assert candidate.salary_max is None  # never invented


def timezone_plus(hours: int):
    from datetime import timezone

    return timezone(timedelta(hours=hours))


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"title": "   "}, RejectionReason.MISSING_TITLE),
        ({"original_url": "ftp://x.example/1"}, RejectionReason.INVALID_URL),
        ({"country_code": "Nigeria"}, RejectionReason.INVALID_LOCATION),
        ({"salary_min": "-5", "salary_currency": "USD"}, RejectionReason.INVALID_SALARY),
        ({"salary_min": "10"}, RejectionReason.INVALID_SALARY),
        (
            {"salary_min": "10", "salary_max": "5", "salary_currency": "USD"},
            RejectionReason.INVALID_SALARY,
        ),
        ({"published_at": datetime(2026, 1, 1)}, RejectionReason.INVALID_DATE),
        ({"external_id": "x" * 301}, RejectionReason.INVALID_EXTERNAL_ID),
    ],
)
def test_invalid_candidates_map_to_reason_codes(
    overrides: dict[str, object], reason: RejectionReason
) -> None:
    with pytest.raises(ValidationError) as caught:
        _candidate(**overrides)
    assert rejection_from_validation_error(caught.value).reason is reason


def test_in_page_dedupe_counts_repeats_and_rejects_url_conflicts() -> None:
    items = [
        PreparedCandidate(_candidate(external_id="1", original_url="https://x.example/a")),
        PreparedCandidate(_candidate(external_id="1", original_url="https://x.example/a?utm_x=1")),
        PreparedCandidate(_candidate(external_id="2", original_url="https://x.example/a")),
        PreparedCandidate(_candidate(external_id=None, original_url="https://x.example/b")),
        PreparedCandidate(_candidate(external_id=None, original_url="https://x.example/b/")),
    ]
    unique, duplicates, rejections = dedupe_within_page(items)
    assert [i.candidate.external_id for i in unique] == ["1", None]
    assert duplicates == 2
    assert [r.reason for r in rejections] == [RejectionReason.CANONICAL_URL_CONFLICT]


# --- descriptors and settings ----------------------------------------------


def test_descriptor_rejects_inconsistent_fixture_status() -> None:
    policy = SourcePolicy(provider="x", access_method="y")
    with pytest.raises(ValueError):
        ConnectorDescriptor("live_x", "Live", SourceKind.LIVE, AuthorizationStatus.FIXTURE, policy)
    with pytest.raises(ValueError):
        ConnectorDescriptor("fx", "Fx", SourceKind.FIXTURE, AuthorizationStatus.APPROVED, policy)
    with pytest.raises(ValueError):
        ConnectorDescriptor(
            "x", "X", SourceKind.LIVE, AuthorizationStatus.APPROVED, policy, rate_limit_per_minute=0
        )


def test_fixture_sources_are_refused_in_production_by_default() -> None:
    assert Settings(_env_file=None, environment="local").fixture_sources_allowed
    assert not Settings(_env_file=None, environment="production").fixture_sources_allowed
    assert Settings(
        _env_file=None, environment="production", ingestion_allow_fixture_sources=True
    ).fixture_sources_allowed


def test_blank_database_urls_are_treated_as_unset() -> None:
    settings = Settings(
        _env_file=None,
        database_url="postgresql://runtime:secret@pooler.example/db",
        database_direct_url="  ",
    )
    assert settings.database_direct_url is None
    assert "runtime:secret@pooler.example" in settings.migration_database_url


def test_default_registry_has_fixtures_and_only_unapproved_live_sources() -> None:
    # With no employer boards or Adzuna countries configured, only the general
    # feeds are registered, and all are pending review here.
    registry = build_default_registry(Settings(_env_file=None, environment="test"))
    assert registry.keys() == [
        "authenticjobs",
        "cryptojobslist",
        "devitjobs-ch",
        "devitjobs-de",
        "devitjobs-uk",
        "devitjobs-us",
        "djangojobs",
        "elixirjobs",
        "euraxess",
        "fixture_board_a",
        "fixture_board_b",
        "getonboard",
        "golangprojects",
        "himalayas",
        "hotnigerianjobs",
        "jobicy",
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
    ]
    for key in registry.keys():
        descriptor = registry.descriptor(key)
        if key.startswith("fixture_"):
            assert descriptor.kind is SourceKind.FIXTURE
        else:
            assert descriptor.kind is SourceKind.LIVE
            assert descriptor.authorization_status is AuthorizationStatus.PENDING_REVIEW
        assert registry.create(key).descriptor.source_key == key


def test_fixture_data_is_clearly_synthetic() -> None:
    for name in ("fixture_board_a", "fixture_board_b"):
        for record in load_dataset(name):
            host = record["url"].split("/")[2]
            assert host.endswith(".example")
            assert "(synthetic)" in record["company"]["name"]


# --- fixture connector paging -------------------------------------------


def test_fixture_connector_pages_with_opaque_cursors() -> None:
    descriptor = fixture_descriptor("fx", "Fx (synthetic)")
    records = [{"id": str(i), "title": "t", "url": f"https://x.example/{i}"} for i in range(7)]
    connector = FixtureConnector(descriptor, records, page_size=3)
    context = FetchContext(source_key="fx")
    first = connector.fetch_page(None, context)
    second = connector.fetch_page(first.next_cursor, context)
    third = connector.fetch_page(second.next_cursor, context)
    assert [len(p.listings) for p in (first, second, third)] == [3, 3, 1]
    assert third.next_cursor is None
    with pytest.raises(ConnectorError) as caught:
        connector.fetch_page("garbage", context)
    assert caught.value.code == "invalid_cursor" and not caught.value.retryable


# --- retry and rate limiting ---------------------------------------------


def test_retry_succeeds_after_transient_errors_with_bounded_jittered_backoff() -> None:
    clock = FakeClock()
    errors = [
        ConnectorError("timeout", "t", retryable=True),
        ConnectorError("upstream_unavailable", "u", retryable=True),
    ]

    def operation() -> str:
        if errors:
            raise errors.pop(0)
        return "ok"

    stats = RetryStats()
    policy = RetryPolicy(max_attempts=4, base_delay_seconds=2, max_delay_seconds=3)
    result = call_with_retry(
        operation,
        policy,
        clock=Clock(clock.monotonic, clock.sleep),
        rng=random.Random(7),
        stats=stats,
    )
    assert result == "ok"
    assert stats.attempts == 3 and stats.retries == 2
    assert 0 <= clock.sleeps[0] <= 2 and 0 <= clock.sleeps[1] <= 3


def test_retry_honours_retry_after_but_caps_it() -> None:
    clock = FakeClock()
    errors = [
        ConnectorError("rate_limited", "r", retryable=True, retry_after_seconds=5),
        ConnectorError("rate_limited", "r", retryable=True, retry_after_seconds=500),
    ]

    def operation() -> str:
        if errors:
            raise errors.pop(0)
        return "ok"

    policy = RetryPolicy(max_attempts=3, base_delay_seconds=0, max_delay_seconds=60)
    call_with_retry(
        operation, policy, clock=Clock(clock.monotonic, clock.sleep), rng=random.Random(1)
    )
    assert clock.sleeps == [5, 60]


def test_non_retryable_errors_fail_immediately_and_bugs_are_wrapped() -> None:
    clock = FakeClock()
    calls = {"n": 0}

    def unauthorized() -> None:
        calls["n"] += 1
        raise ConnectorError("unauthorized", "no", retryable=False)

    with pytest.raises(ConnectorError):
        call_with_retry(unauthorized, RetryPolicy(), clock=Clock(clock.monotonic, clock.sleep))
    assert calls["n"] == 1 and clock.sleeps == []

    def buggy() -> None:
        raise KeyError("boom")

    with pytest.raises(ConnectorError) as caught:
        call_with_retry(buggy, RetryPolicy(), clock=Clock(clock.monotonic, clock.sleep))
    assert caught.value.code == "connector_bug" and not caught.value.retryable


def test_retry_gives_up_after_max_attempts() -> None:
    clock = FakeClock()

    def always_timeout() -> None:
        raise ConnectorError("timeout", "t", retryable=True)

    stats = RetryStats()
    with pytest.raises(ConnectorError):
        call_with_retry(
            always_timeout,
            RetryPolicy(max_attempts=3, base_delay_seconds=1),
            clock=Clock(clock.monotonic, clock.sleep),
            stats=stats,
        )
    assert stats.attempts == 3 and stats.retries == 2


def test_rate_limiter_spaces_requests() -> None:
    clock = FakeClock()
    limiter = RateLimiter(per_minute=30, clock=Clock(clock.monotonic, clock.sleep))
    assert limiter.acquire() == 0
    assert limiter.acquire() == pytest.approx(2.0)
    clock.now += 10  # idle time is not banked into a burst beyond one request
    assert limiter.acquire() == 0
    assert limiter.acquire() == pytest.approx(2.0)
    limiter.defer(15)
    assert limiter.acquire() == pytest.approx(15.0)
    assert limiter.total_wait_seconds == pytest.approx(19.0)


# --- HTTP helper -----------------------------------------------------------


def _client(handler, **kwargs) -> HttpJsonClient:
    return HttpJsonClient(transport=httpx.MockTransport(handler), **kwargs)


def test_http_client_returns_json_and_sends_user_agent() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["ua"] = request.headers["user-agent"]
        return httpx.Response(200, json={"jobs": [1]})

    with _client(handler) as client:
        assert client.get_json("https://api.example/jobs", params={"page": 1}) == {"jobs": [1]}
    assert seen["ua"].startswith("SCREED-ingestion/")


@pytest.mark.parametrize(
    ("status", "headers", "code", "retryable", "retry_after"),
    [
        (429, {"retry-after": "7"}, "rate_limited", True, 7.0),
        (503, {}, "upstream_unavailable", True, None),
        (401, {}, "unauthorized", False, None),
        (404, {}, "not_found", False, None),
        (400, {}, "http_error", False, None),
    ],
)
def test_http_client_maps_status_codes(status, headers, code, retryable, retry_after) -> None:
    with _client(lambda request: httpx.Response(status, headers=headers)) as client:
        with pytest.raises(ConnectorError) as caught:
            client.get_json("https://api.example/jobs?app_key=SECRET")
    assert caught.value.code == code
    assert caught.value.retryable is retryable
    assert caught.value.retry_after_seconds == retry_after
    assert "SECRET" not in caught.value.message


def test_http_client_maps_timeouts_and_invalid_json_and_size_limit() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with _client(timeout) as client, pytest.raises(ConnectorError) as caught:
        client.get_json("https://api.example/jobs")
    assert caught.value.code == "timeout" and caught.value.retryable

    with _client(lambda r: httpx.Response(200, content=b"<html>")) as client:
        with pytest.raises(ConnectorError) as caught:
            client.get_json("https://api.example/jobs")
    assert caught.value.code == "invalid_response"

    with _client(
        lambda r: httpx.Response(200, content=b"[" + b"1," * 100 + b"1]"), max_response_bytes=50
    ) as client:
        with pytest.raises(ConnectorError) as caught:
            client.get_json("https://api.example/jobs")
    assert caught.value.code == "response_too_large"


def test_redaction_and_retry_after_parsing() -> None:
    assert (
        redact_url("https://u:p@api.example:8443/v1/jobs?app_key=s#x")
        == "https://api.example:8443/v1/jobs"
    )
    now = datetime(2026, 1, 1, tzinfo=UTC)
    assert parse_retry_after("Thu, 01 Jan 2026 00:00:30 GMT", now) == 30
    assert parse_retry_after("soon") is None
    assert parse_retry_after(None) is None


def test_http_client_enforces_host_allowlist_including_redirects() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.example":
            return httpx.Response(302, headers={"location": "https://169.254.169.254/latest"})
        return httpx.Response(200, json={"secret": True})

    allowed = frozenset({"api.example"})
    with _client(handler, allowed_hosts=allowed) as client:
        with pytest.raises(ConnectorError) as caught:
            client.get_json("https://api.example/jobs")
        assert caught.value.code == "host_not_allowed" and not caught.value.retryable
        with pytest.raises(ConnectorError) as caught:
            client.get_json("http://api.example/jobs")
        assert caught.value.code == "host_not_allowed"

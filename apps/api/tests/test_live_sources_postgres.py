"""PostgreSQL integration tests for the Batch 6 live connectors.

Every provider response is a recorded, sanitized fixture served by
``httpx.MockTransport``: nothing here touches a third-party API. Sources are
approved only inside the test (``dataclasses.replace``) — the code-level
approval list stays empty.
"""

from __future__ import annotations

import dataclasses
import random
from datetime import UTC, datetime, timedelta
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
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker
from support import FakeClock
from test_search_api_postgres import ADMIN_TOKEN, make_client

from screed_api.config import EmployerBoard, Settings
from screed_api.ingestion.connectors import (
    adzuna,
    build_default_registry,
    greenhouse,
    jobicy,
    lever,
)
from screed_api.ingestion.contracts import AuthorizationStatus, SourceConnector
from screed_api.ingestion.pipeline import IngestionPipeline
from screed_api.ingestion.registry import SourceNotRunnable, sync_registered_sources
from screed_api.ingestion.resilience import Clock, RetryPolicy
from screed_api.models import Job, JobSource, Source

pytestmark = pytest.mark.postgres

BOARD = EmployerBoard(token="examplecorp", company="Example Corp")
SITE = EmployerBoard(token="acme", company="Acme")
SECRET_KEY = "adzuna-secret-value-987"
HEADERS = {"Authorization": f"Bearer {ADMIN_TOKEN}"}


class Responses:
    def __init__(self, *items: Any) -> None:
        self.items = list(items)
        self.calls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        item = self.items.pop(0)
        if callable(item):
            item = item(request)
        return item if isinstance(item, httpx.Response) else httpx.Response(200, json=item)


class Harness:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory
        self.clock = FakeClock()
        self.time = datetime(2026, 12, 19, 12, tzinfo=UTC)
        self.settings = Settings(
            _env_file=None,
            environment="test",
            ingestion_greenhouse_boards=[BOARD],
            ingestion_lever_sites=[SITE],
            adzuna_countries=["za"],
            adzuna_app_id="app-id",
            adzuna_app_key=SECRET_KEY,
        )

    def run(self, connector: SourceConnector):
        pipeline = IngestionPipeline(
            self.factory,
            self.settings,
            clock=Clock(self.clock.monotonic, self.clock.sleep),
            rng=random.Random(3),
            now=lambda: self.time,
            retry_policy=RetryPolicy(max_attempts=3, base_delay_seconds=1),
        )
        return pipeline.run(connector, trigger="test")

    def source(self, key: str) -> Source:
        with self.factory() as session:
            return session.scalar(select(Source).where(Source.source_key == key))

    def enable(self, key: str) -> None:
        with self.factory() as session, session.begin():
            session.execute(update(Source).where(Source.source_key == key).values(is_enabled=True))

    def listings(self, key: str) -> list[JobSource]:
        with self.factory() as session:
            return list(
                session.scalars(
                    select(JobSource)
                    .join(Source, Source.id == JobSource.source_id)
                    .where(Source.source_key == key)
                    .order_by(JobSource.external_job_id)
                )
            )


def approved(connector: SourceConnector) -> SourceConnector:
    connector.descriptor = dataclasses.replace(
        connector.descriptor, authorization_status=AuthorizationStatus.APPROVED
    )
    return connector


def build(module, factory_name: str, harness: Harness, responses: Responses, **settings: Any):
    config = harness.settings.model_copy(update=settings) if settings else harness.settings
    pairs = getattr(module, factory_name)(config, transport=httpx.MockTransport(responses))
    return approved(pairs[0][1]())


def ready(harness: Harness, connector: SourceConnector) -> SourceConnector:
    """Register (refused: disabled on first registration), then enable."""
    with pytest.raises(SourceNotRunnable) as caught:
        harness.run(connector)
    assert caught.value.code == "source_disabled"
    harness.enable(connector.descriptor.source_key)
    return connector


@pytest.fixture()
def harness(pg_session_factory: sessionmaker[Session]) -> Harness:
    return Harness(pg_session_factory)


# --- authorization gates -------------------------------------------------------------------


def test_pending_source_is_registered_disabled_and_never_fetched(harness: Harness) -> None:
    responses = Responses(copy_of(GREENHOUSE_BOARD))
    pairs = greenhouse.greenhouse_connectors(
        harness.settings, transport=httpx.MockTransport(responses)
    )
    connector = pairs[0][1]()
    with pytest.raises(SourceNotRunnable) as caught:
        harness.run(connector)
    assert caught.value.code == "source_not_approved"
    assert responses.calls == 0
    source = harness.source("greenhouse-examplecorp")
    assert source.source_kind == "live" and source.authorization_status == "pending_review"
    assert source.is_enabled is False
    assert source.policy["terms_reviewed_on"] == "2026-12-19"

    harness.enable("greenhouse-examplecorp")  # even a flipped kill switch does not bypass review
    with pytest.raises(SourceNotRunnable):
        harness.run(connector)
    assert responses.calls == 0


def test_worker_start_registers_every_configured_source(harness: Harness) -> None:
    registry = build_default_registry(harness.settings)
    with harness.factory() as session, session.begin():
        count = sync_registered_sources(session, registry)
    assert count == len(registry.keys())
    with harness.factory() as session:
        rows = {s.source_key: s for s in session.scalars(select(Source))}
    for key in ("adzuna-za", "greenhouse-examplecorp", "jobicy", "lever-acme"):
        assert rows[key].is_enabled is False and rows[key].authorization_status == "pending_review"


# --- Greenhouse: full snapshot lifecycle ------------------------------------------------


def test_greenhouse_full_snapshot_marks_missing_only_after_a_successful_run(harness) -> None:
    board = copy_of(GREENHOUSE_BOARD)
    shrunk = copy_of(GREENHOUSE_BOARD)
    shrunk["jobs"] = shrunk["jobs"][1:]
    responses = Responses(
        board, board, httpx.Response(500), httpx.Response(500), httpx.Response(500), shrunk
    )
    connector = ready(harness, build(greenhouse, "greenhouse_connectors", harness, responses))

    first = harness.run(connector)
    assert (first.status, first.inserted, first.rejected) == ("succeeded", 2, 1)
    assert first.rejection_reasons == {"invalid_url": 1}

    harness.time += timedelta(hours=1)
    again = harness.run(connector)
    assert (again.inserted, again.unchanged, again.missing_marked) == (0, 2, 0)

    harness.time += timedelta(hours=1)
    failed = harness.run(connector)  # three 500s: retries exhausted
    assert failed.status == "failed" and failed.missing_marked == 0
    assert all(
        listing.missing_since is None for listing in harness.listings("greenhouse-examplecorp")
    )

    harness.time += timedelta(hours=1)
    later = harness.run(connector)
    assert later.status == "succeeded" and later.missing_marked == 1
    gone = [x for x in harness.listings("greenhouse-examplecorp") if x.missing_since is not None]
    assert [x.external_job_id for x in gone] == ["4012345"]


def test_greenhouse_listing_keeps_provenance_without_raw_payload(harness: Harness) -> None:
    connector = ready(
        harness,
        build(greenhouse, "greenhouse_connectors", harness, Responses(copy_of(GREENHOUSE_BOARD))),
    )
    harness.run(connector)
    listing = harness.listings("greenhouse-examplecorp")[0]
    assert listing.raw_payload is None
    assert listing.original_url == "https://boards.greenhouse.io/examplecorp/jobs/4012345"
    assert listing.source_metadata["provenance"]["title"] == "title"
    assert listing.source_metadata["requisition_id"] == "ENG-104"
    with harness.factory() as session:
        job = session.get(Job, listing.job_id)
        assert job.is_synthetic is False
        assert job.salary_min is None and job.work_mode is None  # nothing inferred


# --- Lever: pagination, retries, partial runs ---------------------------------------------


def test_lever_retries_429_and_paginates(harness: Harness) -> None:
    postings = copy_of(LEVER_POSTINGS)
    responses = Responses(
        httpx.Response(429, headers={"Retry-After": "5"}), postings[:2], postings[2:]
    )
    connector = ready(harness, build(lever, "lever_connectors", harness, responses))
    connector.page_size = 2
    report = harness.run(connector)
    assert (report.status, report.pages, report.inserted, report.retries) == ("succeeded", 2, 3, 1)
    assert max(harness.clock.sleeps) >= 5  # Retry-After honoured


def test_lever_partial_run_never_marks_missing(harness: Harness) -> None:
    postings = copy_of(LEVER_POSTINGS)
    page_one_only = Responses(
        postings[:2], postings[2:], postings[:1], httpx.Response(200, content=b"<html>")
    )
    connector = ready(harness, build(lever, "lever_connectors", harness, page_one_only))
    connector.page_size = 2
    assert harness.run(connector).inserted == 3
    harness.time += timedelta(hours=1)
    connector.page_size = 1
    partial = harness.run(connector)  # first page ok, second page malformed
    assert partial.status in {"partial", "failed"} and partial.error_code == "invalid_response"
    assert partial.missing_marked == 0
    assert all(x.missing_since is None for x in harness.listings("lever-acme"))
    assert harness.source("lever-acme").consecutive_failures == 1


def test_cross_source_merge_needs_same_url_and_company(harness: Harness) -> None:
    board = copy_of(GREENHOUSE_BOARD)
    shared_url = board["jobs"][0]["absolute_url"]
    posting = copy_of(LEVER_POSTINGS)[0]
    posting["hostedUrl"] = shared_url
    gh = ready(harness, build(greenhouse, "greenhouse_connectors", harness, Responses(board)))
    harness.run(gh)
    same_company = ready(
        harness,
        build(
            lever,
            "lever_connectors",
            harness,
            Responses([posting]),
            ingestion_lever_sites=[EmployerBoard(token="examplecorp", company="Example Corp")],
        ),
    )
    report = harness.run(same_company)
    assert (report.inserted, report.merged) == (0, 1)
    with harness.factory() as session:
        assert session.scalar(select(func.count()).select_from(Job)) == 2

    other = copy_of(LEVER_POSTINGS)[1]
    other["hostedUrl"] = shared_url
    different = ready(harness, build(lever, "lever_connectors", harness, Responses([other])))
    assert harness.run(different).inserted == 1  # different company: never merged


# --- Adzuna and Jobicy: non-snapshot sources ------------------------------------------------


def test_adzuna_never_merges_on_redirect_urls_and_never_leaks_the_key(harness: Harness) -> None:
    def assert_query(request: httpx.Request) -> httpx.Response:
        assert request.url.params["app_key"] == SECRET_KEY
        return httpx.Response(200, json=copy_of(ADZUNA_SEARCH))

    connector = ready(harness, build(adzuna, "adzuna_connectors", harness, Responses(assert_query)))
    report = harness.run(connector)
    assert (report.status, report.inserted) == ("succeeded", 2)
    assert harness.source("adzuna-za").sync_state == {
        "last_success_at": "2026-12-19T12:00:00+00:00"
    }
    listing = harness.listings("adzuna-za")[0]
    assert listing.url_is_job_specific is False
    assert "salary_reported" in listing.source_metadata

    failing = build(adzuna, "adzuna_connectors", harness, Responses(httpx.Response(401)))
    result = harness.run(failing)
    assert result.status == "failed" and result.error_code == "unauthorized"
    assert SECRET_KEY not in (result.error_summary or "")
    assert SECRET_KEY not in str(harness.source("adzuna-za").last_error_summary)


def test_jobicy_follows_cursor_and_absence_is_not_closure(harness: Harness) -> None:
    responses = Responses(copy_of(JOBICY_PAGE_1), copy_of(JOBICY_PAGE_2), copy_of(JOBICY_PAGE_2))
    connector = ready(harness, build(jobicy, "jobicy_connectors", harness, responses))
    first = harness.run(connector)
    assert (first.pages, first.inserted) == (2, 3)
    harness.time += timedelta(hours=3)
    second = harness.run(connector)  # only one job still in the feed window
    assert second.status == "succeeded" and second.missing_marked == 0
    assert all(x.missing_since is None for x in harness.listings("jobicy"))


# --- API: attribution, admin visibility and the kill switch ----------------------------


def test_job_detail_carries_jobicy_attribution(harness: Harness) -> None:
    connector = ready(
        harness,
        build(jobicy, "jobicy_connectors", harness, Responses(copy_of(JOBICY_PAGE_2))),
    )
    harness.run(connector)
    job_id = harness.listings("jobicy")[0].job_id
    client = make_client(harness.factory, now=harness.time)
    detail = client.get(f"/v1/jobs/{job_id}").json()
    listing = detail["listings"][0]
    assert listing["attribution"] == "Jobicy"
    assert listing["attribution_url"] == "https://jobicy.com"
    assert listing["structured_data_allowed"] is False
    assert listing["original_url"].startswith("https://jobicy.com/jobs/")


def test_every_job_surface_credits_jobicy(harness: Harness) -> None:
    """Jobicy's terms: credit it wherever its listings are shown, not only on detail."""
    connector = ready(
        harness,
        build(jobicy, "jobicy_connectors", harness, Responses(copy_of(JOBICY_PAGE_2))),
    )
    harness.run(connector)
    job_id = harness.listings("jobicy")[0].job_id
    client = make_client(harness.factory, now=harness.time)
    credit = {"name": "Jobicy", "url": "https://jobicy.com"}
    items = client.get("/v1/jobs").json()["items"]
    assert items and all(item["source_credit"] == credit for item in items)
    assert client.get(f"/v1/jobs/{job_id}").json()["source_credit"] == credit

    from screed_api.notifications.cards import load_cards
    from screed_api.notifications.render import (
        AlertItem,
        job_detail,
        render_alert,
        render_digest,
    )

    with harness.factory() as session:
        card = load_cards(session, [job_id], harness.time)[job_id]
    link = 'via <a href="https://jobicy.com">Jobicy</a>'
    alert = AlertItem(job=card, score=80, category="strong")
    assert link in job_detail(card).text
    assert link in render_alert(alert, web_url=None).text
    assert link in render_digest([alert], frequency="daily").text


def test_admin_sources_explain_state_without_secrets(harness: Harness) -> None:
    with harness.factory() as session, session.begin():
        sync_registered_sources(session, build_default_registry(harness.settings))
    client = make_client(
        harness.factory,
        adzuna_countries=["za"],
        ingestion_greenhouse_boards=[BOARD],
    )
    response = client.get("/v1/admin/sources", headers=HEADERS)
    assert response.status_code == 200
    assert SECRET_KEY not in response.text and "app-id" not in response.text
    rows = {row["source_key"]: row for row in response.json()}
    assert rows["adzuna-za"]["not_runnable_reason"] == "source_not_approved"
    assert rows["adzuna-za"]["credentials_configured"] is False  # this app has no Adzuna keys
    assert rows["adzuna-za"]["full_snapshot"] is False
    assert rows["greenhouse-examplecorp"]["registered"] is True
    assert rows["lever-acme"]["registered"] is False  # not configured in this app
    assert rows["lever-acme"]["not_runnable_reason"] == "not_registered"
    assert rows["jobicy"]["policy"]["attribution_text"] == "Jobicy"
    assert rows["jobicy"]["listings"] == {
        "present": 0,
        "missing": 0,
        "stale_jobs": 0,
        "closed_jobs": 0,
    }


def test_kill_switch(harness: Harness) -> None:
    with harness.factory() as session, session.begin():
        sync_registered_sources(session, build_default_registry(harness.settings))
    client = make_client(harness.factory, now=harness.time)
    url = "/v1/admin/sources/{}/status"
    assert client.post(url.format("jobicy"), json={"enabled": True}).status_code == 401
    assert (
        client.post(
            url.format("nope"), json={"enabled": False, "reason": "x" * 5}, headers=HEADERS
        ).status_code
        == 404
    )
    refused = client.post(url.format("jobicy"), json={"enabled": True}, headers=HEADERS)
    assert refused.status_code == 409
    assert (
        client.post(
            url.format("fixture_board_a"), json={"enabled": False}, headers=HEADERS
        ).status_code
        == 422
    )
    # Fixture sources (synthetic, allowed in test) can be switched off and on.
    ok = client.post(
        url.format("fixture_board_a"),
        json={"enabled": False, "reason": "  provider   incident  "},
        headers=HEADERS,
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["is_enabled"] is False and body["disabled_reason"] == "provider incident"
    assert body["enabled_changed_at"] is not None
    back = client.post(
        url.format("fixture_board_a"), json={"enabled": True}, headers=HEADERS
    ).json()
    assert back["is_enabled"] is True and back["disabled_reason"] is None

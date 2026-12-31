"""PostgreSQL tests for Batch 9 source readiness and coverage analytics.

Live listings come from recorded, sanitized provider fixtures served by
``httpx.MockTransport`` (no provider is contacted). Sources are approved only
inside a test via ``dataclasses.replace``; ``APPROVED_SOURCES`` stays empty.
"""

from __future__ import annotations

import json
from datetime import timedelta

import httpx
import pytest
from live_fixtures import ADZUNA_SEARCH, GREENHOUSE_BOARD, JOBICY_PAGE_1, LEVER_POSTINGS, copy_of
from sqlalchemy import select, text, update
from test_live_sources_postgres import (
    HEADERS,
    SECRET_KEY,
    Harness,
    Responses,
    build,
    ready,
)
from test_search_api_postgres import ingest, make_client

from screed_api.catalogue.coverage import (
    _BY_SOURCE,
    _COMPLETENESS,
    _COUNTRIES,
    _EXCLUDED,
    _LAST_SEEN,
    _PUBLISHED,
    _REJECTIONS,
    _RUNS,
    _TOTALS,
    _distribution,
    coverage_report,
)
from screed_api.config import EmployerBoard
from screed_api.ingestion import approvals
from screed_api.ingestion.connectors import (
    adzuna,
    build_default_registry,
    greenhouse,
    jobicy,
    lever,
)
from screed_api.ingestion.contracts import AuthorizationStatus
from screed_api.ingestion.readiness import source_readiness
from screed_api.ingestion.registry import sync_registered_sources
from screed_api.models import Job, Source

pytestmark = pytest.mark.postgres


@pytest.fixture()
def harness(pg_session_factory) -> Harness:  # noqa: ANN001
    return Harness(pg_session_factory)


def coverage(harness: Harness, **params) -> dict:  # noqa: ANN003
    client = make_client(harness.factory, now=harness.time)
    response = client.get("/v1/admin/coverage", params=params, headers=HEADERS)
    assert response.status_code == 200, response.text
    return response.json()


def run_greenhouse(harness: Harness) -> None:
    connector = build(greenhouse, "greenhouse_connectors", harness, Responses(GREENHOUSE_BOARD))
    harness.run(ready(harness, connector))


def run_lever(harness: Harness, postings=None) -> None:  # noqa: ANN001
    responses = Responses(copy_of(LEVER_POSTINGS) if postings is None else postings)
    harness.run(ready(harness, build(lever, "lever_connectors", harness, responses)))


# --- synthetic exclusion and "not measurable" -------------------------------------------


def test_fixture_data_alone_is_not_measurable(harness: Harness) -> None:
    ingest(harness.factory, "fixture_board_a")
    report = coverage(harness)
    assert report["measurable"] is False
    assert "not evidence" in report["reason"]
    for key in ("totals", "by_source", "countries", "distributions", "completeness"):
        assert report[key] is None  # null, never zero
    assert report["scope"]["excluded_listings"]["fixture_source_listings"] > 0


def test_synthetic_records_never_inflate_coverage(harness: Harness) -> None:
    run_greenhouse(harness)
    baseline = coverage(harness)["totals"]
    assert baseline == {"listings": 2, "jobs": 2, "sources": 1, "jobs_with_multiple_listings": 0}

    ingest(harness.factory, "fixture_board_a")
    ingest(harness.factory, "fixture_board_b")
    # Even a fixture job wrongly stored as non-synthetic stays out: its source is a fixture.
    with harness.factory() as session, session.begin():
        fixture_ids = select(Source.id).where(Source.source_kind == "fixture")
        session.execute(
            update(Job).where(Job.primary_source_id.in_(fixture_ids)).values(is_synthetic=False)
        )
    report = coverage(harness)
    assert report["totals"] == baseline
    assert report["scope"]["excluded_listings"]["fixture_source_listings"] > 0

    # A synthetic job on a live source is excluded too (and reported as excluded).
    with harness.factory() as session, session.begin():
        live_job = session.scalar(
            text(
                "SELECT l.job_id FROM job_sources l JOIN sources s ON s.id = l.source_id "
                "WHERE s.source_kind = 'live' LIMIT 1"
            )
        )
        session.execute(update(Job).where(Job.id == live_job).values(is_synthetic=True))
    report = coverage(harness)
    assert report["totals"]["jobs"] == 1
    assert report["scope"]["excluded_listings"]["synthetic_job_listings"] == 1


# --- job-level vs listing-level --------------------------------------------------------


def test_one_job_with_two_listings_is_one_job(harness: Harness) -> None:
    board = copy_of(GREENHOUSE_BOARD)
    posting = copy_of(LEVER_POSTINGS)[0]
    posting["hostedUrl"] = board["jobs"][0]["absolute_url"]
    harness.run(
        ready(harness, build(greenhouse, "greenhouse_connectors", harness, Responses(board)))
    )
    same_company = build(
        lever,
        "lever_connectors",
        harness,
        Responses([posting]),
        ingestion_lever_sites=[EmployerBoard(token="examplecorp", company="Example Corp")],
    )
    assert harness.run(ready(harness, same_company)).merged == 1

    report = coverage(harness)
    assert report["totals"] == {
        "listings": 3,
        "jobs": 2,
        "sources": 2,
        "jobs_with_multiple_listings": 1,
    }
    by_source = {row["source_key"]: row for row in report["by_source"]}
    assert (
        by_source["greenhouse-examplecorp"]["jobs"],
        by_source["lever-examplecorp"]["jobs"],
    ) == (
        2,
        1,
    )
    # Distributions are job-level: the merged job is counted once.
    work_mode = report["distributions"]["work_mode"]
    assert sum(v["jobs"] for v in work_mode["values"]) + work_mode["unknown_jobs"] == 2


# --- geography -------------------------------------------------------------------------


def test_unknown_geography_stays_unknown(harness: Harness) -> None:
    run_greenhouse(harness)  # one office says "Lagos, Nigeria", the other names no country
    run_lever(harness)  # GH, no country, ZA
    jobicy_connector = build(jobicy, "jobicy_connectors", harness, Responses(JOBICY_PAGE_1))
    harness.run(ready(harness, jobicy_connector))  # jobGeo "EMEA": region text only

    report = coverage(harness)
    known = {row["country"]: row["jobs"] for row in report["countries"]["known"]}
    assert known == {"GH": 1, "NG": 1, "ZA": 1}  # only where the country is written out
    total = report["totals"]["jobs"]
    assert report["countries"]["unknown"]["jobs"] == total - 3
    assert report["countries"]["known_country_jobs_share"] == round(3 / total, 4)
    completeness = {row["source_key"]: row for row in report["completeness"]}
    assert completeness["greenhouse-examplecorp"]["missing_country"]["count"] == 1
    assert completeness["greenhouse-examplecorp"]["missing_location"]["count"] == 0


def test_invalid_stored_country_codes_are_unknown(harness: Harness) -> None:
    run_lever(harness)
    with harness.factory() as session, session.begin():
        session.execute(update(Job).where(Job.country_code == "GH").values(country_code="gh"))
    known = {row["country"] for row in coverage(harness)["countries"]["known"]}
    assert known == {"ZA"}


# --- failed and partial runs -----------------------------------------------------------


def test_failed_run_creates_no_coverage(harness: Harness) -> None:
    failing = build(adzuna, "adzuna_connectors", harness, Responses(httpx.Response(401)))
    assert harness.run(ready(harness, failing)).status == "failed"
    assert coverage(harness)["measurable"] is False

    client = make_client(harness.factory, now=harness.time)
    quality = client.get("/v1/admin/coverage/quality", headers=HEADERS).json()
    rows = {row["source_key"]: row for row in quality["sources"]}
    assert (rows["adzuna-za"]["failed"], rows["adzuna-za"]["succeeded"]) == (1, 0)
    assert rows["adzuna-za"]["last_success_at"] is None
    assert SECRET_KEY not in json.dumps(quality)


def test_partial_run_listings_are_flagged(harness: Harness) -> None:
    postings = copy_of(LEVER_POSTINGS)
    responses = Responses(postings[:1], httpx.Response(200, content=b"<html>"))
    connector = ready(harness, build(lever, "lever_connectors", harness, responses))
    connector.page_size = 1
    report = harness.run(connector)
    assert (report.status, report.inserted) == ("partial", 1)
    stored = coverage(harness)
    assert stored["totals"]["listings"] == 1  # what was really stored is still counted
    row = {r["source_key"]: r for r in stored["by_source"]}["lever-acme"]
    assert row["has_successful_run"] is False
    assert "lever-acme has stored listings but no successful run" in stored["warnings"]


def test_quality_report_counts_runs_and_rejection_reasons(harness: Harness) -> None:
    board = copy_of(GREENHOUSE_BOARD)
    responses = Responses(board, *[httpx.Response(500)] * 3)
    connector = ready(harness, build(greenhouse, "greenhouse_connectors", harness, responses))
    harness.run(connector)
    harness.time += timedelta(hours=1)
    harness.run(connector)
    ingest(harness.factory, "fixture_board_a")

    client = make_client(harness.factory, now=harness.time)
    quality = client.get("/v1/admin/coverage/quality", headers=HEADERS).json()
    rows = {row["source_key"]: row for row in quality["sources"]}
    assert "fixture_board_a" not in rows  # synthetic excluded by default
    gh = rows["greenhouse-examplecorp"]
    assert (gh["runs"], gh["succeeded"], gh["failed"]) == (2, 1, 1)
    assert gh["rejections_by_reason"] == {"invalid_url": 1}
    assert gh["rejection_reasons_complete"] is True
    assert gh["last_success_at"] is not None and gh["last_failure_at"] is not None

    with_synthetic = client.get(
        "/v1/admin/coverage/quality", params={"include_synthetic": True}, headers=HEADERS
    ).json()
    flagged = {row["source_key"]: row["synthetic"] for row in with_synthetic["sources"]}
    assert flagged["fixture_board_a"] is True and flagged["greenhouse-examplecorp"] is False


def test_closed_and_missing_listings_are_out_of_the_active_scope(harness: Harness) -> None:
    run_lever(harness)
    with harness.factory() as session, session.begin():
        session.execute(update(Job).where(Job.country_code == "ZA").values(status="closed"))
    active = coverage(harness)
    everything = coverage(harness, include_closed=True)
    assert active["totals"]["jobs"] == everything["totals"]["jobs"] - 1
    assert "ZA" not in {row["country"] for row in active["countries"]["known"]}


# --- readiness and authorization -------------------------------------------------------


def test_readiness_matrix_reports_blockers_and_unknowns(harness: Harness) -> None:
    assert approvals.APPROVED_SOURCES == frozenset()
    with harness.factory() as session, session.begin():
        sync_registered_sources(session, build_default_registry(harness.settings))
    client = make_client(harness.factory, adzuna_countries=["za"])
    response = client.get("/v1/admin/sources/readiness", headers=HEADERS)
    assert response.status_code == 200
    body = response.json()
    rows = {row["source_key"]: row for row in body["items"]}

    jobicy_row = rows["jobicy"]
    assert jobicy_row["readiness_state"] == "awaiting_approval"
    assert jobicy_row["runnable"] is False and jobicy_row["is_enabled"] is False
    codes = {b["code"] for b in jobicy_row["blockers"]}
    assert {"source_not_approved", "evidence_required"} <= codes
    assert jobicy_row["structured_data_allowed"] == "unknown"

    adzuna_row = rows["adzuna-za"]
    assert adzuna_row["credentials"] == {
        "required": ["ADZUNA_APP_ID", "ADZUNA_APP_KEY"],
        "configured": False,
    }
    assert "credentials_missing" in {b["code"] for b in adzuna_row["blockers"]}
    assert adzuna_row["requirements"]["commercial_use"]["required"] == "yes"

    greenhouse_row = rows["greenhouse-examplecorp"]
    assert greenhouse_row["registered"] is False  # not configured in this app
    assert greenhouse_row["readiness_state"] == "not_registered"

    assert rows["fixture_board_a"]["readiness_state"] == "synthetic_fixture"
    assert all(not row["runnable"] for row in body["items"] if row["source_kind"] == "live")

    filtered = client.get(
        "/v1/admin/sources/readiness",
        params={"kind": "live", "state": "awaiting_approval", "limit": 1},
        headers=HEADERS,
    ).json()
    assert len(filtered["items"]) == 1 and filtered["total"] >= 2
    assert all(row["readiness_state"] == "awaiting_approval" for row in filtered["items"])
    assert (
        client.get(
            "/v1/admin/sources/readiness", params={"state": "bogus"}, headers=HEADERS
        ).status_code
        == 422
    )


def test_unsynced_registered_source_is_listed_disabled(harness: Harness) -> None:
    client = make_client(harness.factory, now=harness.time)  # nothing synced yet
    rows = {
        row["source_key"]: row
        for row in client.get("/v1/admin/sources/readiness", headers=HEADERS).json()["items"]
    }
    assert rows["jobicy"]["synced"] is False
    assert rows["jobicy"]["is_enabled"] is False and rows["jobicy"]["runnable"] is False


def test_approval_never_enables_a_source(harness: Harness) -> None:
    connector = build(jobicy, "jobicy_connectors", harness, Responses())
    with harness.factory() as session, session.begin():
        sync_registered_sources(session, build_default_registry(harness.settings))
        source = session.scalar(select(Source).where(Source.source_key == "jobicy"))
        row = source_readiness(source, connector.descriptor, harness.settings)
    assert connector.descriptor.authorization_status is AuthorizationStatus.APPROVED
    assert row["readiness_state"] == "approved_disabled"
    assert row["runnable"] is False and row["is_enabled"] is False
    assert harness.source("jobicy").is_enabled is False


def test_admin_coverage_endpoints_require_the_admin_token(harness: Harness) -> None:
    client = make_client(harness.factory, now=harness.time)
    paths = ("/v1/admin/sources/readiness", "/v1/admin/coverage", "/v1/admin/coverage/quality")
    for path in paths:
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
    unconfigured = make_client(harness.factory, admin_api_token=None)
    for path in paths:
        assert unconfigured.get(path, headers=HEADERS).status_code == 404
    assert client.get("/v1/coverage").status_code == 404


def test_metrics_expose_no_secrets_payloads_or_records(harness: Harness) -> None:
    adzuna_connector = build(adzuna, "adzuna_connectors", harness, Responses(ADZUNA_SEARCH))
    harness.run(ready(harness, adzuna_connector))
    run_greenhouse(harness)
    client = make_client(harness.factory, adzuna_app_id="app-id", adzuna_app_key=SECRET_KEY)
    bodies = [
        client.get(path, headers=HEADERS).text
        for path in (
            "/v1/admin/sources/readiness",
            "/v1/admin/coverage",
            "/v1/admin/coverage/quality",
        )
    ]
    titles = [job["title"] for job in GREENHOUSE_BOARD["jobs"]]
    for body in bodies:
        assert SECRET_KEY not in body and "app-id" not in body
        assert "raw_payload" not in body and "source_metadata" not in body
        assert "@" not in body  # no e-mail addresses
        assert not any(title in body for title in titles)  # aggregates, not records


# --- efficiency: aggregation happens in PostgreSQL -------------------------------------

LARGE = 20_000


def _seed_large(harness: Harness) -> None:
    run_lever(harness)
    with harness.factory() as session, session.begin():
        source_id = session.scalar(select(Source.id).where(Source.source_key == "lever-acme"))
        session.execute(
            text(
                """
                INSERT INTO jobs (title, canonical_url, status, country_code, work_mode,
                                  published_at, field_provenance)
                SELECT 'Generated ' || g, 'https://example.invalid/g/' || g, 'open',
                       CASE WHEN g % 3 = 0 THEN NULL ELSE (ARRAY['ZA','GH','KE'])[1 + g % 3] END,
                       (ARRAY['remote','hybrid','on_site'])[1 + g % 3],
                       CAST(:now AS timestamptz) - (g % 120) * interval '1 day',
                       jsonb_build_object('work_mode', jsonb_build_object('origin', 'source'))
                FROM generate_series(1, :n) g
                """
            ),
            {"n": LARGE, "now": harness.time},
        )
        session.execute(
            text(
                """
                INSERT INTO job_sources (job_id, source_id, canonical_url, original_url)
                SELECT id, :source, canonical_url, canonical_url FROM jobs
                WHERE title LIKE 'Generated %'
                """
            ),
            {"source": source_id},
        )
        session.execute(
            text(
                """
                INSERT INTO source_runs (source_id, status, trigger, started_at, rejected_count)
                SELECT :source, 'succeeded', 'test', CAST(:now AS timestamptz) - g * interval '1 hour', 0
                FROM generate_series(1, 2000) g
                """
            ),
            {"source": source_id, "now": harness.time},
        )
    with harness.factory() as session, session.begin():
        session.execute(text("ANALYZE jobs; ANALYZE job_sources; ANALYZE source_runs"))


def test_large_dataset_is_aggregated_in_the_database(harness: Harness) -> None:
    _seed_large(harness)
    with harness.factory() as session:
        report = coverage_report(session, now=harness.time)
    assert report["totals"]["listings"] == LARGE + 3
    known = {row["country"]: row["jobs"] for row in report["countries"]["known"]}
    assert sum(known.values()) + report["countries"]["unknown"]["jobs"] == LARGE + 3
    # Each statement returns a bounded number of rows (one per group), never per-record rows.
    statements = [_TOTALS, _EXCLUDED, _BY_SOURCE, _COUNTRIES, _PUBLISHED, _LAST_SEEN, _COMPLETENESS]
    statements += [_distribution(name) for name in ("work_mode", "job_function", "employment_type")]
    params = {"source_key": None, "include_closed": False, "now": harness.time}
    with harness.factory() as session:
        for statement in statements:
            rows = session.execute(statement, params).all()
            assert len(rows) <= 50, statement


def _plan(harness: Harness, statement, params: dict) -> str:  # noqa: ANN001
    with harness.factory() as session, session.begin():
        rows = session.execute(text(f"EXPLAIN (FORMAT JSON) {statement.text}"), params).scalar()
    return json.dumps(rows)


def test_query_plans_use_indexes_where_they_are_selective(harness: Harness) -> None:
    _seed_large(harness)
    # Per-source quality over a time window: served by ix_source_runs_source_started.
    plan = _plan(
        harness,
        _RUNS,
        {
            "since": harness.time - timedelta(days=1),
            "source_key": "lever-acme",
            "include_synthetic": False,
        },
    )
    assert "ix_source_runs_source_started" in plan, plan
    plan = _plan(
        harness,
        _REJECTIONS,
        {"since": harness.time - timedelta(days=1), "source_key": None, "include_synthetic": False},
    )
    assert "SubPlan" not in plan, plan
    # Whole-catalogue coverage reads every eligible listing once: a single hash
    # aggregate over a scan is the right plan; there must be no per-row subplan loop.
    plan = _plan(
        harness, _COUNTRIES, {"source_key": None, "include_closed": False, "now": harness.time}
    )
    assert "SubPlan" not in plan, plan

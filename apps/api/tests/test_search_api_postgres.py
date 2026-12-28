"""PostgreSQL integration tests for the v1 search, catalogue and admin API."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session, sessionmaker
from support import FakeClock

from screed_api.api.deps import SettingsDep, get_read_session
from screed_api.config import Settings
from screed_api.ingestion.connectors.fixture import (
    FixtureConnector,
    fixture_descriptor,
    load_dataset,
)
from screed_api.ingestion.pipeline import IngestionPipeline
from screed_api.ingestion.resilience import Clock
from screed_api.main import create_app
from screed_api.models import Company, Job

pytestmark = pytest.mark.postgres

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)
ADMIN_TOKEN = "test-admin-token"


def ingest(factory: sessionmaker[Session], key: str, records=None, at: datetime = NOW) -> None:
    clock = FakeClock()
    pipeline = IngestionPipeline(
        factory,
        Settings(_env_file=None, environment="test"),
        clock=Clock(clock.monotonic, clock.sleep),
        rng=random.Random(1),
        now=lambda: at,
    )
    descriptor = fixture_descriptor(key, f"{key} (synthetic)")
    dataset = load_dataset(key) if records is None else records
    pipeline.run(FixtureConnector(descriptor, list(dataset)), trigger="test")


def make_client(
    factory: sessionmaker[Session], *, now: datetime | None = None, **overrides: Any
) -> TestClient:
    values: dict[str, Any] = {
        "environment": "test",
        "admin_api_token": ADMIN_TOKEN,
        "api_rate_limit_per_minute": 0,
    }
    values.update(overrides)
    app = create_app(Settings(_env_file=None, **values))
    app.state.session_factory = factory
    if now is not None:
        app.state.clock = lambda: now
    return TestClient(app)


@pytest.fixture()
def catalogue(pg_session_factory: sessionmaker[Session]) -> sessionmaker[Session]:
    ingest(pg_session_factory, "fixture_board_a")
    ingest(pg_session_factory, "fixture_board_b")
    return pg_session_factory


@pytest.fixture()
def client(catalogue: sessionmaker[Session]) -> TestClient:
    return make_client(catalogue, now=NOW)


def titles(response) -> list[str]:  # noqa: ANN001
    assert response.status_code == 200, response.text
    return [item["title"] for item in response.json()["items"]]


# --- search and filters ----------------------------------------------------


def test_browse_returns_open_jobs_newest_first(client: TestClient) -> None:
    body = client.get("/v1/jobs", params={"limit": 50}).json()
    assert body["sort"] == "recent"
    assert len(body["items"]) == 12
    listed = [item["listed_at"] for item in body["items"]]
    assert listed == sorted(listed, reverse=True)
    assert all(item["is_synthetic"] for item in body["items"])  # always labelled


def test_full_text_search_ranks_title_matches_first(client: TestClient) -> None:
    body = client.get("/v1/jobs", params={"q": "backend"}).json()
    assert body["sort"] == "relevance"
    assert [i["title"] for i in body["items"]][0] == "Senior Backend Engineer"
    assert titles(client.get("/v1/jobs", params={"q": "kubernetes"})) == [
        "Senior Backend Engineer"
    ]  # one of its skills
    assert titles(client.get("/v1/jobs", params={"q": "nonexistentterm"})) == []
    # websearch syntax: quoted phrase and exclusion (title + description only)
    assert set(titles(client.get("/v1/jobs", params={"q": '"data analyst"'}))) == {"Data Analyst"}
    excluded = titles(client.get("/v1/jobs", params={"q": "engineer -frontend", "limit": 50}))
    assert excluded and "Frontend Engineer" not in excluded


def test_a_dash_between_spaces_is_punctuation_not_an_exclusion(client: TestClient) -> None:
    for q in (
        "Senior - Backend Engineer",
        "Senior Backend - Engineer",
        "- Senior Backend Engineer",
    ):
        assert "Senior Backend Engineer" in titles(client.get("/v1/jobs", params={"q": q})), q
    assert "Frontend Engineer" not in titles(
        client.get("/v1/jobs", params={"q": "engineer -frontend"})
    )
    assert titles(client.get("/v1/jobs", params={"q": "-"})) == []


def test_search_finds_an_employers_jobs_by_name_and_keeps_filters(
    client: TestClient, catalogue: sessionmaker[Session]
) -> None:
    with catalogue.begin() as session:
        job = session.scalar(select(Job).where(Job.title == "Data Analyst"))
        session.get(Company, job.company_id).name = "Zanzibarium Holdings"
        same = session.scalars(select(Job.title).where(Job.company_id == job.company_id)).all()
        other = session.scalar(select(Job).where(Job.title == "Frontend Engineer"))
        assert other.company_id != job.company_id
        other.description = f"{other.description} Our client is Zanzibarium."
    found = titles(client.get("/v1/jobs", params={"q": "zanzibarium", "limit": 50}))
    assert "Data Analyst" in found[: len(same)]  # its own jobs first
    assert "Frontend Engineer" not in found  # a mention is not enough
    everywhere = {"q": "zanzibarium", "search_in": "advert", "limit": 50}
    found = titles(client.get("/v1/jobs", params=everywhere))
    assert "Data Analyst" in found[: len(same)]
    assert found[-1] == "Frontend Engineer"  # unless the whole advert is searched
    none = client.get("/v1/jobs", params={"q": "zanzibarium", "country": "JP"})
    assert "Data Analyst" not in titles(none)
    # An exclusion looks at the job text only, so the name cannot get around it.
    assert "Data Analyst" not in titles(
        client.get("/v1/jobs", params={"q": "zanzibarium -analyst", "limit": 50})
    )


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"country": ["ke"]}, {"Product Designer"}),
        (
            {"country": ["GB", "ug"]},
            {"Senior Backend Engineer", "Marketing Lead", "Site Reliability Engineer"},
        ),
        ({"location": "Lagos"}, {"Data Analyst"}),
        ({"location": "cape town"}, {"Customer Success Manager"}),
        ({"work_mode": ["on_site"]}, {"Product Designer", "Junior QA Engineer"}),
        ({"seniority": ["junior"]}, {"Junior QA Engineer"}),
        (
            {"employment_type": ["contract", "part_time"]},
            {"Junior QA Engineer", "Technical Writer"},
        ),
        ({"job_function": ["writing"]}, {"Technical Writer"}),
        ({"skill": ["ReactJS"]}, {"Frontend Engineer"}),
        ({"skill": ["python", "docker"], "skills_match": "all"}, {"Senior Backend Engineer"}),
        (
            {"skill": ["graphql", "docker"], "skills_match": "any"},
            {"Frontend Engineer", "Senior Backend Engineer"},
        ),
        ({"salary_min": 100000, "currency": "usd"}, {"Frontend Engineer"}),
        (
            {"salary_min": 60000, "currency": "USD"},
            {"Frontend Engineer", "Site Reliability Engineer"},
        ),
        ({"currency": "GBP"}, {"Senior Backend Engineer"}),
        ({"q": "engineer", "work_mode": ["remote"], "country": ["US"]}, {"Frontend Engineer"}),
    ],
)
def test_filters(client: TestClient, params: dict[str, Any], expected: set[str]) -> None:
    assert set(titles(client.get("/v1/jobs", params={**params, "limit": 50}))) == expected


def test_salary_filter_never_matches_unknown_salary(client: TestClient) -> None:
    results = client.get("/v1/jobs", params={"salary_min": 0, "currency": "USD", "limit": 50})
    assert all(item["salary"] is not None for item in results.json()["items"])


def test_company_filter_and_posted_within(client: TestClient, catalogue) -> None:
    with catalogue() as session:
        company_id = session.scalar(
            text("SELECT id FROM companies WHERE name LIKE 'Sample Health%'")
        )
    assert set(titles(client.get("/v1/jobs", params={"company_id": str(company_id)}))) == {
        "Product Designer",
        "DevOps Engineer",
    }
    with catalogue() as session, session.begin():
        session.execute(update(Job).values(published_at=NOW - timedelta(days=20)))
        session.execute(
            update(Job)
            .where(Job.title == "Marketing Lead")
            .values(published_at=NOW - timedelta(hours=2))
        )
    assert titles(client.get("/v1/jobs", params={"posted_within_days": 1})) == ["Marketing Lead"]
    assert titles(client.get("/v1/jobs", params={"posted_within_days": 14})) == ["Marketing Lead"]
    assert client.get("/v1/jobs", params={"posted_within_days": 365}).status_code == 422


def test_salary_sort_is_per_currency_and_excludes_unknown(client: TestClient) -> None:
    assert client.get("/v1/jobs", params={"sort": "salary"}).status_code == 422
    body = client.get("/v1/jobs", params={"sort": "salary", "currency": "USD"}).json()
    # Monthly 7000 USD annualises to 84000 and ranks below 150000/year.
    assert [i["title"] for i in body["items"]] == ["Frontend Engineer", "Site Reliability Engineer"]
    assert [i["salary"]["annual_max"] for i in body["items"]] == ["150000.00", "84000.00"]


def test_salary_sort_excludes_currency_without_amount(client: TestClient, catalogue) -> None:
    with catalogue() as session, session.begin():
        session.execute(
            update(Job).where(Job.title == "Marketing Lead").values(salary_currency="USD")
        )
    body = client.get("/v1/jobs", params={"sort": "salary", "currency": "USD"}).json()
    assert "Marketing Lead" not in [i["title"] for i in body["items"]]


def test_keyset_pagination_is_complete_and_stable(client: TestClient) -> None:
    seen: list[str] = []
    cursor = None
    pages = 0
    while True:
        params = {"limit": 5}
        if cursor:
            params["cursor"] = cursor
        body = client.get("/v1/jobs", params=params).json()
        seen += [item["id"] for item in body["items"]]
        pages += 1
        cursor = body["next_cursor"]
        if cursor is None:
            break
    assert pages == 3 and len(seen) == len(set(seen)) == 12


def test_offset_cursor_for_relevance(client: TestClient) -> None:
    first = client.get("/v1/jobs", params={"q": "engineer", "limit": 2}).json()
    second = client.get(
        "/v1/jobs", params={"q": "engineer", "limit": 2, "cursor": first["next_cursor"]}
    ).json()
    assert not {i["id"] for i in first["items"]} & {i["id"] for i in second["items"]}
    mismatched = client.get("/v1/jobs", params={"cursor": first["next_cursor"]})
    assert mismatched.status_code == 400  # relevance cursor used for recent sort


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 51},
        {"country": "Kenya"},
        {"work_mode": "spaceship"},
        {"salary_min": 10},
        {"q": "x" * 201},
        {"skill": [f"s{i}" for i in range(21)]},
        {"posted_within_days": 0},
    ],
)
def test_invalid_parameters_are_rejected(client: TestClient, params: dict[str, Any]) -> None:
    assert client.get("/v1/jobs", params=params).status_code == 422


def test_garbage_cursor_is_rejected(client: TestClient) -> None:
    assert client.get("/v1/jobs", params={"cursor": "%%%"}).status_code == 400
    assert client.get("/v1/jobs", params={"cursor": "eyJzIjoicmVjZW50In0"}).status_code == 400


def test_stale_jobs_hidden_unless_requested_and_closed_never_listed(client, catalogue) -> None:
    with catalogue() as session, session.begin():
        session.execute(
            update(Job).where(Job.title == "Marketing Lead").values(status="possibly_stale")
        )
        session.execute(update(Job).where(Job.title == "Technical Writer").values(status="closed"))
    default = titles(client.get("/v1/jobs", params={"limit": 50}))
    assert "Marketing Lead" not in default and "Technical Writer" not in default
    with_stale = titles(client.get("/v1/jobs", params={"limit": 50, "include_stale": True}))
    assert "Marketing Lead" in with_stale and "Technical Writer" not in with_stale


# --- synthetic data is never presented as real -------------------------------


def test_production_hides_synthetic_jobs_everywhere(catalogue) -> None:
    prod = make_client(catalogue, now=NOW, environment="production")
    assert prod.get("/v1/jobs").json()["items"] == []
    with catalogue() as session:
        job_id = session.scalar(text("SELECT id FROM jobs LIMIT 1"))
        company_id = session.scalar(text("SELECT id FROM companies LIMIT 1"))
    assert prod.get(f"/v1/jobs/{job_id}").status_code == 404
    assert prod.get("/v1/sources").json() == []
    assert prod.get("/v1/companies").json()["items"] == []
    assert prod.get(f"/v1/companies/{company_id}").json()["open_jobs"] == 0


# --- details, companies, sources ------------------------------------------


def test_job_detail_exposes_provenance_and_all_listings(client: TestClient, catalogue) -> None:
    with catalogue() as session:
        job_id = session.scalar(text("SELECT id FROM jobs WHERE title = 'Senior Backend Engineer'"))
    detail = client.get(f"/v1/jobs/{job_id}").json()
    assert [listing["source_key"] for listing in detail["listings"]] == [
        "fixture_board_a",
        "fixture_board_b",
    ]
    assert detail["apply_url"].endswith("/jobs/1001?utm_source=board_a")  # primary listing
    assert detail["responsibilities"][0].startswith("Design and build REST APIs")
    assert detail["field_provenance"]["seniority"]["origin"] == "source"
    assert detail["field_provenance"]["skills"]["origin"] == "extracted"
    assert detail["salary"]["period"] == "year" and detail["is_synthetic"] is True
    assert client.get("/v1/jobs/00000000-0000-0000-0000-000000000000").status_code == 404
    assert client.get("/v1/jobs/not-a-uuid").status_code == 422


def test_companies_and_sources(client: TestClient) -> None:
    companies = client.get("/v1/companies", params={"limit": 2}).json()
    assert len(companies["items"]) == 2 and companies["next_cursor"]
    rest = client.get("/v1/companies", params={"limit": 50, "cursor": companies["next_cursor"]})
    names = [c["name"] for c in companies["items"] + rest.json()["items"]]
    assert len(names) == len(set(names)) == 6  # keyset pages never overlap
    found = client.get("/v1/companies", params={"q": "fintech"}).json()["items"]
    assert {c["name"] for c in found} == {
        "Placeholder Fintech (synthetic)",
        "Placeholder Fintech Inc (synthetic)",
    }
    detail = client.get(f"/v1/companies/{found[0]['id']}").json()
    assert detail["open_jobs"] >= 1
    sources = client.get("/v1/sources").json()
    assert [s["source_key"] for s in sources] == ["fixture_board_a", "fixture_board_b"]
    assert "health_status" not in sources[0]  # operational detail is admin-only


# --- abuse protection and security headers --------------------------------------


def test_rate_limit_returns_429_with_retry_after(catalogue) -> None:
    limited = make_client(catalogue, now=NOW, api_rate_limit_per_minute=3)
    codes = [limited.get("/v1/jobs").status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    blocked = limited.get("/v1/jobs")
    assert int(blocked.headers["retry-after"]) >= 1
    assert limited.get("/health/live").status_code == 200  # liveness never limited


def test_security_headers(client: TestClient) -> None:
    response = client.get("/v1/jobs")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"


_captured_timeouts: list[str] = []


def _timeout_spy(request: Request, settings: SettingsDep):  # noqa: ANN201
    for session in get_read_session(request, settings):
        _captured_timeouts.append(session.scalar(text("SHOW statement_timeout")))
        yield session


def test_statement_timeout_is_applied(client: TestClient) -> None:
    _captured_timeouts.clear()
    client.app.dependency_overrides[get_read_session] = _timeout_spy
    response = client.get("/v1/jobs")
    assert response.status_code == 200, response.text
    assert _captured_timeouts == ["5s"]


# --- admin ---------------------------------------------------------------------


def test_admin_requires_token_and_hides_when_unconfigured(catalogue) -> None:
    client = make_client(catalogue, now=NOW)
    assert client.get("/v1/admin/overview").status_code == 401
    bad = client.get("/v1/admin/overview", headers={"Authorization": "Bearer wrong"})
    assert bad.status_code == 401
    unconfigured = make_client(catalogue, now=NOW, admin_api_token=None)
    assert unconfigured.get("/v1/admin/overview").status_code == 404


def test_admin_endpoints_report_operational_state(client: TestClient) -> None:
    headers = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
    overview = client.get("/v1/admin/overview", headers=headers).json()
    assert overview["catalogue"]["jobs_by_status"] == {"open": 12}
    assert overview["catalogue"]["synthetic_jobs"] == 12
    assert overview["catalogue"]["listings"] == 14
    sources = client.get("/v1/admin/sources", headers=headers).json()
    assert sources[0]["health_status"] == "healthy"
    runs = client.get("/v1/admin/runs", headers=headers, params={"source_key": "fixture_board_a"})
    run = runs.json()[0]
    assert (run["inserted_count"], run["rejected_count"]) == (9, 4)
    rejections = client.get(f"/v1/admin/runs/{run['id']}/rejections", headers=headers).json()
    assert rejections["rejected_count"] == 4 and len(rejections["recorded"]) == 4
    quality = client.get("/v1/admin/jobs/quality", headers=headers).json()
    assert quality["unclassified"] == 0 and "missing_salary" in quality["flags"]
    assert "schedules" in client.get("/v1/admin/worker", headers=headers).json()


# --- query plans: filters are index-backed ---------------------------------------


@pytest.mark.parametrize(
    ("where", "index"),
    [
        ("search_vector @@ websearch_to_tsquery('english', 'engineer')", "ix_jobs_search_vector"),
        ("skills ?| array['python']", "ix_jobs_skills"),
        ("location_text ILIKE '%lagos%'", "ix_jobs_location_text_trgm"),
        ("status = 'open' ORDER BY listed_at DESC, id DESC LIMIT 20", "ix_jobs_status_listed_at"),
    ],
)
def test_search_predicates_can_use_their_indexes(catalogue, where: str, index: str) -> None:
    with catalogue() as session, session.begin():
        session.execute(text("SET LOCAL enable_seqscan = off"))
        plan = "\n".join(session.scalars(text(f"EXPLAIN SELECT id FROM jobs WHERE {where}")))
    assert index in plan, plan


def test_api_search_query_uses_indexes(client: TestClient, catalogue) -> None:
    """The statement the API builds (not a hand-written one) is index-backed."""
    from screed_api.api.search import SearchParams, build_search

    statement, _, _ = build_search(
        SearchParams(q="engineer", skills=("python",), include_synthetic=True), NOW
    )
    compiled = statement.compile(
        dialect=catalogue.kw["bind"].dialect, compile_kwargs={"literal_binds": True}
    )
    with catalogue() as session, session.begin():
        session.execute(text("SET LOCAL enable_seqscan = off"))
        plan = "\n".join(session.scalars(text(f"EXPLAIN {compiled}")))
    # Which index the planner prefers depends on statistics (on this tiny table
    # it may pick the status index); the invariant is that the statement is
    # index-servable. Per-predicate index use is asserted above.
    assert "Seq Scan on jobs" not in plan, plan
    assert any(
        index in plan
        for index in ("ix_jobs_search_vector", "ix_jobs_skills", "ix_jobs_status_listed_at")
    ), plan

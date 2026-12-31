"""A search finds jobs that are the role, not adverts that mention it (D-168)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from test_search_api_postgres import ingest, make_client, titles

from screed_api.intelligence import advert
from screed_api.models import Job

pytestmark = pytest.mark.postgres

ADVERTS = [
    # title, text, other fields
    ("Product Manager", "", {}),
    ("Senior Product Manager, Payments", "", {}),
    ("Director of Product Management", "", {}),
    ("Product Marketing Manager", "", {}),
    ("Machine Learning Engineer", "Work with our product manager.", {"skills": ["python"]}),
    ("Data Engineer", "You report to the product manager.", {"skills": ["python", "sql"]}),
    ("Cloud Architect", "The product manager and you.", {"skills": ["aws"]}),
    ("Production Manager", "Our product and its manager.", {}),
    ("Account Executive", "For accountants.", {}),
    ("Accounting Officer", "", {"city": "Lagos", "location_text": "Lagos, Nigeria"}),
    ("Junior-Accountant (m/f/d)", "", {"city": "Abuja", "location_text": "Abuja"}),
    ("Project Manager", "", {"city": "Lagos", "location_text": "Lagos, Nigeria"}),
    ("Executive Assistant", "You help our product manager.", {}),
    (
        "Chief of Staff",
        "You own the product roadmap and product strategy, and write the product requirements.",
        {},
    ),
    (
        "Rewards Lead",
        "You know our product roadmap. User stories come to you. The product roadmap again.",
        {},
    ),
    ("Front End Developer", "", {"work_mode": "remote", "skills": ["react"]}),
]


@pytest.fixture()
def client(pg_session_factory: sessionmaker[Session]) -> TestClient:
    now = datetime.now(UTC)  # The search leaves out what is older than 30 days.
    ingest(pg_session_factory, "fixture_board_a", at=now)
    ingest(pg_session_factory, "fixture_board_b", at=now)
    with pg_session_factory.begin() as session:
        jobs = list(session.scalars(select(Job).order_by(Job.id)))
        for number in range(len(ADVERTS) + 1 - len(jobs)):
            same = ("status", "listed_at", "first_seen_at", "company_id", "is_synthetic")
            url = f"https://more.example/{number}"
            copy = Job(canonical_url=url, title="x", **{k: getattr(jobs[0], k) for k in same})
            session.add(copy)
            jobs.append(copy)
        for number, job in enumerate(jobs):
            values: dict[str, Any] = {
                "title": "Beekeeper", "description": "Bees.", "skills": [], "work_mode": "on_site",
                "published_at": job.first_seen_at, "seniority": None, "city": None, "location_text": None,
            }  # fmt: skip
            if number < len(ADVERTS):
                title, text, more = ADVERTS[number]
                # As the import does: the duties are read before the advert is shortened.
                described = advert.described_roles(text or "")
                values |= {"title": title, "description": text or "Work.", **more}
                values["described_roles"] = described
            for name, value in values.items():
                setattr(job, name, value)
    assert len(jobs) > len(ADVERTS)
    return make_client(pg_session_factory)


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        (
            "product manager",
            {"Product Manager", "Senior Product Manager, Payments",
             "Director of Product Management", "Product Marketing Manager",
             "Project Manager", "Chief of Staff"},
        ),
        ("executive assistant", {"Executive Assistant"}),
        ("accountant", {"Accounting Officer", "Junior-Accountant (m/f/d)"}),
        ("junior accountant", {"Junior-Accountant (m/f/d)"}),
        ("accountant in Lagos", {"Accounting Officer"}),
        ("account executive", {"Account Executive"}),
        ("frontend engineer", {"Front End Developer"}),
        ("remote frontend developer", {"Front End Developer"}),
        ("react developer", {"Front End Developer"}),
        ("python", {"Machine Learning Engineer", "Data Engineer"}),
        ("python engineer sql", {"Data Engineer"}),
        ("ML engineer", {"Machine Learning Engineer"}),
        ('"product manager"', {"Product Manager", "Senior Product Manager, Payments"}),
        ("cloud architect or data engineer", {"Cloud Architect", "Data Engineer"}),
        ("engineer -python", set()),
        ("product manager -bees", {"Product Manager", "Senior Product Manager, Payments",
                                   "Director of Product Management", "Product Marketing Manager",
                                   "Project Manager", "Chief of Staff"}),
        ("%", set()),
        (".*", set()),
        ("\\", set()),
        ("(", set()),
    ],
)  # fmt: skip
def test_only_that_role(client: TestClient, q: str, expected: set[str]) -> None:
    assert set(titles(client.get("/v1/jobs", params={"q": q, "limit": 50}))) == expected


def test_the_role_comes_first_then_the_roles_close_to_it(client: TestClient) -> None:
    found = titles(client.get("/v1/jobs", params={"q": "product manager"}))
    assert found[3:] == ["Product Marketing Manager", "Project Manager", "Chief of Staff"]
    # Three different duties of the role, not one of them often, nor its name.
    assert not {"Executive Assistant", "Rewards Lead"} & set(found)
    # What else was typed must fit the related role too.
    assert titles(client.get("/v1/jobs", params={"q": "product manager Lagos"})) == [
        "Project Manager"
    ]
    # In quotes: only that.
    found = titles(client.get("/v1/jobs", params={"q": '"product manager"'}))
    assert set(found) == {"Product Manager", "Senior Product Manager, Payments"}


def test_the_whole_advert_on_request(client: TestClient) -> None:
    params = {"q": "product manager", "limit": 50}
    everywhere = titles(client.get("/v1/jobs", params=params | {"search_in": "advert"}))
    assert set(titles(client.get("/v1/jobs", params=params))) < set(everywhere)
    assert {"Data Engineer", "Cloud Architect"} <= set(everywhere)
    assert client.get("/v1/jobs", params=params | {"search_in": "x"}).status_code == 422

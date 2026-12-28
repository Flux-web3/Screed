"""Up to five roles and five places in one search (D-167)."""

from __future__ import annotations

import itertools
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from test_notifications_postgres import NotifyEnv
from test_notifications_postgres import env as notify_env
from test_saved_searches_postgres import backdate, linked_user
from test_search_api_postgres import NOW, make_client, titles

from screed_api.api.search import SearchParams, build_search
from screed_api.models import Company, Job, SavedSearch

pytestmark = pytest.mark.postgres

env = pytest.fixture(name="env")(notify_env.__wrapped__)

EMPTY: dict[str, Any] = {"work_mode": "on_site"}
#: title → where it is. The titles are the answers the tests look for.
WHERE: dict[str, dict[str, Any]] = {
    "Lagos office": {"location_text": "Lagos, Nigeria", "country_code": "NG", "city": "Lagos"},
    "Abuja office": {"location_text": "Abuja", "country_code": "NG", "city": "Abuja"},
    "Accra office": {"location_text": "Accra, Ghana", "country_code": "GH", "city": "Accra"},
    "Lagos or Accra": {"location_text": "Lagos, Nigeria; Accra, Ghana"},
    "Niamey office": {"location_text": "Niamey, Niger", "country_code": "NE", "city": "Niamey"},
    "Lagos in Portugal": {"location_text": "Lagos, Portugal", "country_code": "PT"},
    "Berlin office": {"location_text": "Berlin", "country_code": "DE", "city": "Berlin"},
    "New Mexico office": {"location_text": "Santa Fe, New Mexico", "country_code": "US"},
    "Tbilisi office": {"location_text": "Tbilisi", "country_code": "GE", "city": "Tbilisi"},
    "Georgia, a state": {"location_text": "Savannah, Georgia", "country_code": "US"},
    "Kuala Lumpur office": {"location_text": "Kuala Lumpur, Malaysia", "country_code": "MY"},
    "Remote worldwide": {"location_text": "Remote", "remote_scope": "worldwide"},
    "Remote Nigeria": {
        "location_text": "Remote",
        "remote_scope": "countries",
        "eligible_countries": ["NG"],
    },
    "Remote Africa": {
        "location_text": "Remote",
        "remote_scope": "regions",
        "eligible_regions": ["africa"],
    },
    "Remote EMEA": {
        "location_text": "Remote",
        "remote_scope": "regions",
        "eligible_regions": ["emea"],
    },
    "Remote USA": {
        "location_text": "Remote",
        "remote_scope": "countries",
        "eligible_countries": ["US"],
    },
    "Remote unstated": {"location_text": "Remote", "remote_scope": "unspecified"},
}
NIGERIA = {
    *("Lagos office", "Abuja office", "Lagos or Accra"),
    *("Remote worldwide", "Remote Nigeria", "Remote Africa", "Remote EMEA"),
}
GHANA = {
    *("Accra office", "Lagos or Accra"),
    *("Remote worldwide", "Remote Africa", "Remote EMEA"),
}


@pytest.fixture()
def world(pg_session_factory) -> TestClient:  # noqa: ANN001
    with pg_session_factory() as session, session.begin():
        company = Company(name="Acme", normalized_name="acme")
        session.add(company)
        session.flush()
        for n, (title, facts) in enumerate(WHERE.items()):
            session.add(job(company, title, n, **facts))
    return make_client(pg_session_factory, now=NOW)


def job(company: Company, title: str, n: int = 0, **facts: Any) -> Job:
    remote = {"work_mode": "remote"} if "remote_scope" in facts else EMPTY
    at = NOW - timedelta(minutes=n)
    values = {"company_id": company.id, "canonical_url": f"https://x.example/{title}"}
    seen = {
        "published_at": at,
        "listed_at": at,
        "first_seen_at": at,
        "last_seen_at": at,
        "last_verified_at": at,
    }
    return Job(title=title, status="open", **values, **seen, **{**remote, **facts})


def found(client: TestClient, **params: Any) -> set[str]:
    return set(titles(client.get("/v1/jobs", params={"limit": 50, **params})))


# --- places ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("place", "expected"),
    [
        ("Nigeria", NIGERIA),
        ("nigeria ", NIGERIA),
        ("Ghana", GHANA),
        ("Lagos, Nigeria", {"Lagos office", "Lagos or Accra"}),
        ("Lagos", {"Lagos office", "Lagos or Accra", "Lagos in Portugal"}),
        ("Niger", {"Niamey office", "Remote worldwide", "Remote Africa", "Remote EMEA"}),
        ("Mexico", {"Remote worldwide"}),
        ("Georgia", {"Tbilisi office", "Remote worldwide", "Remote EMEA"}),
        ("Atlantis", set()),
        ("Berlin, Europe", {"Berlin office"}),
        (
            "Africa",
            NIGERIA | GHANA | {"Niamey office"},
        ),
        (
            "EMEA",
            NIGERIA
            | GHANA
            | {"Niamey office", "Berlin office", "Lagos in Portugal", "Tbilisi office"},
        ),
        ("Asia", {"Kuala Lumpur office", "Tbilisi office", "Remote worldwide"}),
        ("Worldwide", {"Remote worldwide"}),
        ("50%_\\", set()),
    ],
)
def test_one_place(world: TestClient, place: str, expected: set[str]) -> None:
    assert found(world, place=place) == expected


def test_a_place_list_finds_what_each_place_finds(world: TestClient) -> None:
    several = ["Ghana", "EMEA", "Berlin", "Lagos, Nigeria", "Atlantis"]
    for size in range(2, 6):
        for places in itertools.combinations(several, size):
            expected = set().union(*(found(world, place=place) for place in places))
            assert found(world, place=list(places)) == expected, places
    assert found(world, place="Nigeria, Ghana") == NIGERIA | GHANA
    assert found(world, place=["Nigeria", "NIGERIA"]) == NIGERIA


def test_text_locations_stay_text(world: TestClient) -> None:
    """The box of earlier releases: links and saved searches made with it keep their answer."""
    assert found(world, location="Nigeria") == {"Lagos office", "Lagos or Accra"}
    assert found(world, location="Niger") == {"Lagos office", "Lagos or Accra", "Niamey office"}
    assert found(world, location="EMEA") == set()
    assert found(world, location=["Berlin", "Abuja"]) == {"Berlin office", "Abuja office"}
    assert found(world, location="Berlin", place="Ghana") == GHANA | {"Berlin office"}


def test_other_filters_still_narrow(world: TestClient) -> None:
    here = found(world, place=["Nigeria", "Ghana"], work_mode="on_site")
    assert here == {"Lagos office", "Abuja office", "Accra office", "Lagos or Accra"}
    assert found(world, place=["Nigeria", "Berlin"], country="DE") == {
        "Berlin office",
        "Remote worldwide",
        "Remote EMEA",
    }


# --- roles -------------------------------------------------------------------------


@pytest.fixture()
def client(env: NotifyEnv) -> TestClient:
    return make_client(env.factory, now=env.clock())


def test_any_role_and_any_place(client: TestClient) -> None:
    roles = ["designer", "backend", '"data analyst"', "writer", "astronaut"]
    places = ["Nigeria", "Germany", "Cape Town", "EMEA", "Atlantis"]
    each = {(q, p): found(client, q=q, place=p) for q in roles for p in places}
    assert sum(bool(answer) for answer in each.values()) >= 5
    for some_roles, some_places in ((roles, places), (roles[:2], places[:2]), (roles, places[:1])):
        expected = set().union(*(each[q, p] for q in some_roles for p in some_places))
        assert found(client, q=some_roles, place=some_places) == expected
    assert found(client, q=roles) == set().union(*(found(client, q=q) for q in roles))


def test_an_exclusion_belongs_to_its_own_role(client: TestClient) -> None:
    without = found(client, q="engineer -frontend")
    assert without and "Frontend Engineer" not in without
    assert found(client, q=["engineer -frontend", "designer"]) == without | found(
        client, q="designer"
    )
    assert "Frontend Engineer" in found(client, q=["engineer -frontend", "frontend"])


def test_the_best_role_counts_not_their_sum(client: TestClient) -> None:
    def ranks(*roles: str) -> dict[str, float]:
        statement, _, _ = build_search(
            SearchParams(roles=roles, include_synthetic=True, limit=50), NOW
        )
        with client.app.state.session_factory() as session:
            return {str(row.id): float(row.rank) for row in session.execute(statement)}

    single = [ranks("engineer"), ranks("backend"), ranks("engineer -frontend")]
    together = ranks("engineer", "backend", "engineer -frontend")
    assert set(together) == set().union(*single) and len(together) > 3
    for key, rank in together.items():
        assert rank == pytest.approx(max(one.get(key, 0.0) for one in single))
    # Repeating a role changes nothing.
    assert ranks("backend", "Backend ") == ranks("backend")


@pytest.mark.parametrize("sort", ["relevance", "recent"])
def test_pages_are_complete_and_never_repeat(client: TestClient, sort: str) -> None:
    params = {"q": ["engineer", "designer", "writer"], "place": ["EMEA", "USA"], "sort": sort}
    whole = client.get("/v1/jobs", params={**params, "limit": 50}).json()["items"]
    seen: list[str] = []
    cursor = None
    while True:
        page = client.get(
            "/v1/jobs", params={**params, "limit": 2, **({"cursor": cursor} if cursor else {})}
        ).json()
        seen += [item["id"] for item in page["items"]]
        if not (cursor := page["next_cursor"]):
            break
    assert seen == [item["id"] for item in whole] and len(seen) == len(set(seen)) > 4


def test_limits(client: TestClient) -> None:
    five = list("abcde")
    assert client.get("/v1/jobs", params={"q": five, "place": five}).status_code == 200
    assert client.get("/v1/jobs", params={"q": [*five, "A", "b "]}).status_code == 200
    for params in (
        {"q": [*five, "f"]},
        {"place": [*five, "f"]},
        {"location": [*five, "f"]},
        {"location": "f", "place": five},
        {"place": ["Nigeria, Ghana, Kenya", "Togo, Benin, Mali"]},
        {"q": ["ok", "x" * 201]},
        {"place": ["ok", "x" * 101]},
        {"location": ["ok", ""]},
    ):
        assert client.get("/v1/jobs", params=params).status_code == 422, params


def test_one_value_in_a_list_is_the_search_it_always_was() -> None:
    def sql(**kwargs: Any) -> str:
        from sqlalchemy.dialects import postgresql

        statement, sort, _ = build_search(SearchParams(**kwargs), NOW)
        compiled = statement.compile(dialect=postgresql.dialect())
        return f"{compiled} {compiled.params} {sort}"

    assert sql(q="nurse", location="Lagos") == sql(roles=("nurse",), locations=("Lagos",))
    # The rule about the age (D-165) has the only ones: one role needs no best of several.
    ages = sql().count("greatest")
    assert sql(q="nurse").count("greatest") == ages < sql(roles=("a", "b")).count("greatest")


# --- a user's own states, saved searches, alerts and the bot --------------------------


@pytest.mark.parametrize("state", ["hidden", "viewed"])
def test_both_states_work_the_same(env: NotifyEnv, state: str) -> None:
    client = env.client
    ada = env.user("ada@example.com")
    params = {"q": ["designer", "backend"], "place": ["EMEA", "Germany", "USA"], "limit": 50}
    before = client.get("/v1/jobs", params=params, headers=ada).json()["items"]
    target = before[0]["id"]
    assert client.put(f"/v1/me/{state}-jobs/{target}", headers=ada).status_code in (200, 204)
    after = client.get("/v1/jobs", params=params, headers=ada).json()["items"]
    expected = [item["id"] for item in before]
    if state == "hidden":
        expected.remove(target)
    assert [item["id"] for item in after] == expected
    marks = {i["id"]: i["viewed"] for i in after}
    if state != "hidden":
        assert marks.pop(target) is True
    assert not any(marks.values())


SEVERAL = {"roles": ["designer", "data analyst"], "places": ["Nigeria", "EMEA"]}


def test_a_saved_search_keeps_every_value_and_alerts_like_the_search(env: NotifyEnv) -> None:
    ada = linked_user(env)
    saved = env.client.post(
        "/v1/me/saved-searches", headers=ada, json={"name": "Two", "query": SEVERAL}
    )
    assert saved.status_code == 201 and saved.json()["query"] == SEVERAL
    assert env.client.get("/v1/me/saved-searches", headers=ada).json()[0]["query"] == SEVERAL
    wanted = {
        item["id"]: item["title"]
        for item in env.client.get(
            "/v1/jobs",
            headers=ada,
            params={"q": SEVERAL["roles"], "place": SEVERAL["places"], "limit": 50},
        ).json()["items"]
    }
    assert len(wanted) >= 2
    # The one without a copy on another board: a copy would go quiet with it.
    skipped = next(key for key, title in wanted.items() if title == "Product Designer")
    env.client.put(f"/v1/me/hidden-jobs/{skipped}", headers=ada)
    backdate(env)
    env.generate()
    alerted = {str(n.job_id) for n in env.notifications(kind="saved_search")}
    assert alerted == set(wanted) - {skipped}
    exported = env.client.get("/v1/me/export", headers=ada)
    if exported.status_code == 200:
        assert "data analyst" in exported.text


def test_searches_saved_before_run_and_alert_unchanged(env: NotifyEnv) -> None:
    ada = linked_user(env)
    old = {"q": "designer", "location": "Berlin"}
    env.client.post("/v1/me/saved-searches", headers=ada, json={"name": "Old", "query": old})
    with env.factory() as session, session.begin():
        assert session.scalar(select(SavedSearch.query)) == old
        # As an earlier release wrote it.
        session.execute(update(SavedSearch).values(query=old))
    params = {**old, "limit": 50}
    wanted = {i["id"] for i in env.client.get("/v1/jobs", params=params).json()["items"]}
    backdate(env)
    env.generate()
    assert {str(n.job_id) for n in env.notifications(kind="saved_search")} == wanted


def test_employers_are_looked_up_once_for_each_role(client: TestClient) -> None:
    params = SearchParams(roles=("designer", "analyst", "writer"), include_synthetic=True)
    statement, _, _ = build_search(params, NOW)
    with client.app.state.session_factory() as session:
        compiled = statement.compile(
            dialect=session.get_bind().dialect, compile_kwargs={"literal_binds": True}
        )
        plan = "\n".join(session.scalars(text(f"EXPLAIN {compiled}".replace(":", "\\:"))))
    assert plan.count("to_tsvector(") == 3, plan

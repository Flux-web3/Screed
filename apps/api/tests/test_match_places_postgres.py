"""Matches by location: what each choice finds, its count, and adding it to the profile."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from test_accounts_postgres import CRITERIA
from test_hidden_jobs_postgres import clone, hide
from test_matching_postgres import create_profile, recalc, recommendations
from test_notifications_postgres import NotifyEnv
from test_notifications_postgres import env as notify_env

from screed_api import geo
from screed_api.models import PreferenceProfile

pytestmark = pytest.mark.postgres

env = pytest.fixture(name="env")(notify_env.__wrapped__)

Headers = dict[str, str]
#: No place at all, so that every job below is a match.
ANYWHERE = {k: v for k, v in CRITERIA.items() if k not in ("countries", "locations", "work_modes")}

JOBS: dict[str, dict[str, Any]] = {
    "world": {"remote_scope": "worldwide"},
    "world from the US": {"remote_scope": "worldwide", "country_code": "US"},
    "emea": {"remote_scope": "regions", "eligible_regions": ["emea"]},
    "africa": {"remote_scope": "regions", "eligible_regions": ["africa"]},
    "apac or Canada": {
        "remote_scope": "regions",
        "eligible_regions": ["apac"],
        "eligible_countries": ["CA"],
    },
    "US only": {"remote_scope": "countries", "eligible_countries": ["US"], "country_code": "US"},
    "Nigeria only": {"remote_scope": "countries", "eligible_countries": ["NG"]},
    "nothing said": {"remote_scope": "unspecified"},
    "not assessed": {"remote_scope": None},
    "from the UK": {"remote_scope": "unspecified", "country_code": "GB"},
    "Lagos office": {"work_mode": "on_site", "remote_scope": None, "country_code": "NG"},
}


@pytest.fixture
def ada(env: NotifyEnv) -> tuple[Headers, str]:
    headers = env.user("ada@example.com")
    profile = create_profile(env, headers, ANYWHERE)["id"]
    recalc(env, headers, profile)
    best = recommendations(env, headers)["items"][0]["job"]["id"]
    now = env.clock()
    for name, place in JOBS.items():
        values = {
            "work_mode": "remote",
            "country_code": None,
            "city": None,
            "location_text": None,
            "eligible_countries": [],
            "eligible_regions": [],
            **place,
        }
        clone(
            env,
            best,
            title=f"Backend Engineer {name} {uuid4()}",
            first_seen_at=now,
            listed_at=now,
            content_changed_at=now,
            **values,
        )
    recalc(env, headers, profile)
    return headers, profile


def found(env: NotifyEnv, headers: Headers, *place: str, **params: Any) -> set[str]:
    """The names of the jobs above that the choice finds (the fixture boards are left out)."""
    page = recommendations(env, headers, place=list(place), limit=50, **params)
    return {
        name
        for item in page["items"]
        for name in JOBS
        if item["job"]["title"].startswith(f"Backend Engineer {name} ")
        and len(item["job"]["title"]) == len(f"Backend Engineer {name} ") + 36
    }


def places(env: NotifyEnv, headers: Headers, **params: Any) -> dict[str, dict[str, Any]]:
    response = env.client.get("/v1/me/recommendations/places", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return {place["value"]: place for place in response.json()["places"]}


@pytest.mark.parametrize(
    ("place", "expected"),
    [
        (["worldwide"], {"world", "world from the US"}),
        (["emea"], {"emea"}),
        (["africa"], {"emea", "africa"}),  # a job for all of EMEA is open to all of Africa
        (["apac"], {"apac or Canada"}),
        (["NG"], {"Nigeria only", "Lagos office"}),
        (["CA"], {"apac or Canada"}),
        (["US"], {"US only", "world from the US"}),
        (["GB"], {"from the UK"}),
        (["unstated"], {"nothing said", "not assessed"}),
        (["AQ"], set()),
        (["worldwide", "emea", "NG"], {"world", "world from the US", "emea", "Nigeria only", "Lagos office"}),
    ],
)  # fmt: skip
def test_a_choice_finds_the_jobs_it_names(
    env: NotifyEnv, ada: tuple[Headers, str], place: list[str], expected: set[str]
) -> None:
    assert found(env, ada[0], *place) == expected


def test_every_count_is_what_the_filter_shows(env: NotifyEnv, ada: tuple[Headers, str]) -> None:
    headers, _ = ada
    options = places(env, headers)
    assert set(options) == {*geo.AREAS, "unstated", *geo.country_names()}
    for value, option in options.items():
        if option["count"] or option["kind"] == "area" or value in ("NG", "KE"):
            shown = recommendations(env, headers, place=[value], limit=50)["items"]
            assert len(shown) == option["count"], value
    narrowed = places(env, headers, min_score=100)
    assert all(option["count"] == 0 for option in narrowed.values())
    assert (options["US"]["label"], options["US"]["name"]) == ("USA", "United States")


def test_order_paging_and_hidden_jobs_are_as_without_the_filter(
    env: NotifyEnv, ada: tuple[Headers, str]
) -> None:
    headers, _ = ada
    choice = ["worldwide", "africa", "NG"]
    everything = [i["job"]["id"] for i in recommendations(env, headers, limit=50)["items"]]
    chosen = recommendations(env, headers, place=choice, limit=50)["items"]
    ids = [item["job"]["id"] for item in chosen]
    assert ids == [i for i in everything if i in set(ids)]
    paged, cursor = [], None
    while True:
        params = {"cursor": cursor} if cursor else {}
        page = recommendations(env, headers, place=choice, limit=2, **params)
        paged += [item["job"]["id"] for item in page["items"]]
        if not (cursor := page["next_cursor"]):
            break
    assert paged == ids
    before = places(env, headers)["worldwide"]["count"]
    hide(env, headers, next(i["job"]["id"] for i in chosen if " world " in i["job"]["title"]))
    assert places(env, headers)["worldwide"]["count"] == before - 1


def test_unknown_places_are_refused(env: NotifyEnv, ada: tuple[Headers, str]) -> None:
    headers, profile = ada
    for bad in ("XX", "ng", "moon", "' OR 1=1"):
        get = env.client.get("/v1/me/recommendations", headers=headers, params={"place": bad})
        assert get.status_code == 422, bad
        assert add(env, headers, profile, bad).status_code == 422
    assert add(env, headers, profile, "unstated").status_code == 422
    assert add(env, headers, profile).status_code == 422


def add(env: NotifyEnv, headers: Headers, profile: str, *place: str) -> Any:
    return env.client.post(
        f"/v1/me/preferences/{profile}/places", headers=headers, json={"places": list(place)}
    )


def test_added_places_decide_what_is_matched(env: NotifyEnv, ada: tuple[Headers, str]) -> None:
    headers, profile = ada
    before = env.client.get(f"/v1/me/preferences/{profile}", headers=headers).json()
    assert "remote_areas" not in before["criteria"]
    changed = add(env, headers, profile, "NG", "worldwide", "apac").json()
    assert changed["criteria"] == {
        **before["criteria"],
        "countries": ["NG"],
        "remote_areas": ["worldwide", "apac"],
    }
    assert (changed["version"], changed["matching"]["status"]) == (before["version"] + 1, "stale")
    recalc(env, headers, profile)
    everything = [i["job"]["title"] for i in recommendations(env, headers, limit=50)["items"]]
    # Open to Nigeria, to all of APAC, or without a word on where. Not the USA or the UK.
    for name in JOBS:
        listed = any(title.startswith(f"Backend Engineer {name} ") for title in everything)
        assert listed == (name not in ("US only", "from the UK")), name
    options = places(env, headers)
    assert {v for v, option in options.items() if option["in_profile"]} == {
        "NG",
        "worldwide",
        "apac",
    }
    # Again: nothing to do, so nothing changes.
    again = add(env, headers, profile, "NG", "apac").json()
    assert (again["version"], again["matching"]["status"]) == (changed["version"], "current")


def test_the_profile_form_keeps_and_clears_the_areas(
    env: NotifyEnv, ada: tuple[Headers, str]
) -> None:
    headers, profile = ada
    url = f"/v1/me/preferences/{profile}"
    body = {"name": "x", "criteria": {**ANYWHERE, "remote_areas": ["EMEA", "emea"]}}
    saved = env.client.put(url, headers=headers, json=body).json()
    assert saved["criteria"]["remote_areas"] == ["emea"]
    with env.factory() as session:
        row = session.scalar(select(PreferenceProfile).where(PreferenceProfile.id == UUID(profile)))
        # Beside the document, which older code still reads.
        assert (row.remote_areas, "remote_areas" in row.criteria) == (["emea"], False)
    assert "remote_areas" not in env.client.post(f"{url}/reset", headers=headers).json()["criteria"]


def test_a_profile_is_changed_only_by_its_owner(env: NotifyEnv, ada: tuple[Headers, str]) -> None:
    _, profile = ada
    eve = env.user("eve@example.com")
    assert add(env, eve, profile, "NG").status_code == 404
    params = {"preference_id": profile}
    other = env.client.get("/v1/me/recommendations/places", headers=eve, params=params)
    assert other.status_code == 404


def test_a_profile_holds_no_more_countries_than_it_may(
    env: NotifyEnv, ada: tuple[Headers, str]
) -> None:
    headers, profile = ada
    codes = list(geo.country_names())
    assert add(env, headers, profile, *codes[:30]).status_code == 200
    assert add(env, headers, profile, codes[30]).status_code == 422

"""How a typed list of places is read, and what the website shares with the API."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from screed_api import geo
from screed_api.api.saved_searches import SearchQuery, to_params
from screed_api.api.search import SearchParams, distinct

WEB = Path(__file__).parents[2] / "web"
CASES = json.loads((WEB / "tests/unit/place-cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(("text", "expected"), CASES)
def test_split_places(text: str, expected: list[str]) -> None:
    assert geo.split_places(text) == expected


def test_the_website_knows_the_same_names() -> None:
    names = json.loads((WEB / "src/lib/place-names.json").read_text(encoding="utf-8"))
    assert names == geo.known_place_names(), "run scripts/export_places.py"
    assert {"nigeria", "emea", "middle east", "uk", "worldwide", "georgia"} <= set(names)


def test_regions_and_names() -> None:
    assert geo.area_code(" Latin  America ") == "latam"
    assert geo.area_code("Anywhere") == geo.WORLDWIDE
    assert geo.area_code("Lagos") is None
    assert geo.regions_within("emea") == ["africa", "emea", "europe", "middle_east"]
    assert geo.regions_within("africa") == ["africa"]
    assert "niger" not in geo.spellings(["NE", "NG"]) and "nigeria" in geo.spellings(["NG"])


def test_distinct_keeps_the_first_spelling_and_the_order() -> None:
    assert distinct(["Nurse", " ", "nurse ", "Data  Analyst", "data analyst"]) == [
        "Nurse",
        "Data  Analyst",
    ]


def test_one_value_is_stored_as_it_always_was() -> None:
    """So the release before this one can run it."""
    stored = SearchQuery(roles=["nurse", "Nurse"], locations=["Lagos"])
    assert stored.model_dump(mode="json", exclude_defaults=True) == {
        "q": "nurse",
        "location": "Lagos",
    }
    both = SearchQuery(q="nurse", roles=["driver"], places=["Nigeria, Ghana"])
    dumped = both.model_dump(mode="json", exclude_defaults=True)
    assert dumped == {"roles": ["nurse", "driver"], "places": ["Nigeria", "Ghana"]}
    # Reading back what was stored changes nothing.
    again = SearchQuery.model_validate(dumped)
    assert again.model_dump(mode="json", exclude_defaults=True) == dumped
    params = to_params(dumped, limit=5, include_synthetic=False)
    assert params.queries == ["nurse", "driver"] and params.places == ("Nigeria", "Ghana")


@pytest.mark.parametrize(
    "query",
    [
        {"roles": list("abcdef")},
        {"q": "f", "roles": list("abcde")},
        {"places": list("abcdef")},
        {"places": ["Nigeria, Ghana, Kenya", "Togo, Benin, Mali"]},
        {"location": "x", "places": list("abcde")},
        {"locations": ["x", "y"], "places": list("abcd")},
        {"roles": ["x" * 201]},
        {"places": ["x" * 101]},
        {"roles": [" "], "places": [","]},
    ],
)
def test_too_much_or_nothing_is_refused(query: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        SearchQuery.model_validate(query)


def test_relevance_is_the_default_order_only_with_words() -> None:
    assert SearchParams(roles=("nurse", "driver")).effective_sort == "relevance"
    assert SearchParams(roles=(" ",), places=("Nigeria",)).effective_sort == "recent"

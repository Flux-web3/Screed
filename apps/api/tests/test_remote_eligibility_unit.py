"""Remote eligibility: reading source labels and its effect on match scores."""

from __future__ import annotations

from typing import Any

import pytest
from test_matching_unit import FULL, NOW, criteria, dims, job

from screed_api import geo
from screed_api.matching.engine import evaluate


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("USA", geo.Eligibility("countries", ("US",))),
        ("Canada,  UK,  USA", geo.Eligibility("countries", ("CA", "GB", "US"))),
        ("Anywhere", geo.Eligibility("worldwide")),
        ("EMEA", geo.Eligibility("regions", (), ("emea",))),
        ("LATAM,  Canada,  USA", geo.Eligibility("regions", ("CA", "US"), ("latam",))),
        ("USA,  Anywhere", geo.Eligibility("worldwide")),
        ("Türkiye", geo.Eligibility("countries", ("TR",))),
        # One unknown part: a partial reading could exclude someone wrongly.
        ("USA,  Atlantis", geo.Eligibility("unspecified")),
        ("Georgia", geo.Eligibility("unspecified")),  # country or US state
        (" , ", geo.Eligibility("unspecified")),
        (None, geo.Eligibility("unspecified")),
    ],
)
def test_labels(label: str | None, expected: geo.Eligibility) -> None:
    assert geo.parse_label(label) == expected


def test_regions_hold_only_plausible_codes() -> None:
    for _, members in geo.REGION_COUNTRIES.values():
        assert members and all(len(c) == 2 and c.isupper() for c in members)
    assert geo.regions_containing(["NG"]) == ["africa", "emea"]
    assert geo.regions_containing(["GB"]) == ["emea", "europe"]
    assert geo.regions_containing(["US"]) == ["north_america"]
    assert geo.regions_containing(["AQ"]) == []


def test_summaries() -> None:
    assert geo.summary("remote", "worldwide", [], []) == "Open to candidates worldwide"
    assert (
        geo.summary("remote", "regions", ["US", "CA"], ["latam"])
        == "Only for candidates in LATAM, Canada, USA"
    )
    assert "does not say" in (geo.summary("remote", "unspecified", [], []) or "")
    assert geo.summary("remote", None, [], []) is None  # not assessed: claim nothing
    assert geo.summary("hybrid", "countries", ["US"], []) is None


def remote(scope: str | None, countries: tuple[str, ...] = (), regions: tuple[str, ...] = ()):
    single = countries[0] if len(countries) == 1 and not regions else None
    return job(
        country_code=single,
        remote_scope=scope,
        eligible_countries=countries,
        eligible_regions=regions,
    )


def nigerian(**overrides: Any):
    values = {**FULL, "countries": ["NG"], **overrides}
    values.pop("salary")
    return criteria(**values)


@pytest.mark.parametrize(
    "listing",
    [
        remote("worldwide"),
        remote("countries", ("NG",)),
        remote("countries", ("GB", "NG")),
        remote("regions", (), ("emea",)),
        remote("regions", ("US",), ("africa",)),
    ],
)
def test_eligible_remote_jobs_match_in_full(listing: Any) -> None:
    result = evaluate(listing, nigerian(), NOW)
    assert result.category == "strong" and dims(result)["location"].status == "matched"


@pytest.mark.parametrize(
    "listing",
    [remote("countries", ("US",)), remote("regions", ("US",), ("latam",))],
)
def test_ineligible_remote_jobs_are_never_recommended(listing: Any) -> None:
    result = evaluate(listing, nigerian(), NOW)
    assert result.category == "ineligible"
    (failure,) = result.hard_failures
    assert failure.code == "remote_eligibility" and "not your countries" in failure.message


def test_relocating_user_sees_the_job_but_never_as_strong() -> None:
    result = evaluate(remote("countries", ("US",)), nigerian(willing_to_relocate=True), NOW)
    assert result.category == "partial" and result.score <= 74
    assert "relocate" in dims(result)["location"].message
    assert any("Not rated a strong match" in note for note in result.notes)


def test_country_without_a_stated_scope_is_for_that_country() -> None:
    """The job names another country and does not open itself to anyone else (D-126)."""
    listing = job(country_code="US", remote_scope=None)
    result = evaluate(listing, nigerian(), NOW)
    assert result.category == "ineligible"
    assert [f.code for f in result.hard_failures] == ["remote_eligibility"]
    moving = evaluate(listing, nigerian(willing_to_relocate=True), NOW)
    assert moving.category == "partial" and moving.score <= 74


def test_unspecified_is_unknown_not_a_match_or_refusal() -> None:
    result = evaluate(remote("unspecified"), nigerian(), NOW)
    assert dims(result)["location"].status == "unknown" and result.category != "ineligible"


def test_user_without_countries_is_told_about_the_restriction() -> None:
    values = {k: v for k, v in FULL.items() if k not in ("countries", "salary")}
    result = evaluate(remote("countries", ("US",)), criteria(**values), NOW)
    assert any("Only for candidates in USA" in note for note in result.notes)
    assert not evaluate(remote("worldwide"), criteria(**values), NOW).notes


def test_office_jobs_ignore_the_remote_scope() -> None:
    office = job(work_mode="on_site", country_code="US")
    before = evaluate(office, nigerian(work_modes=["on_site"]), NOW)
    assert not any(f.code == "remote_eligibility" for f in before.hard_failures)

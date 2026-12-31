"""The education an advert asks for (D-180)."""

from __future__ import annotations

import pytest

from screed_api.intelligence import education


@pytest.mark.parametrize(
    ("lines", "level"),
    [
        (["Bachelor’s Degree"], "bachelor"),
        (["Bachelor's level degree in engineering or computer science"], "bachelor"),
        (["B.Sc/HND in Accounting or any related field"], "associate"),
        (["Minimum of OND in any discipline"], "vocational"),
        (["Minimum academic qualification of SSCE or OND"], "secondary"),
        (["O'Level certificate"], "secondary"),
        (["A degree in Law (LL.B) and call to the Nigerian Bar"], "bachelor"),
        (["Master's degree in Public Health; PhD is an added advantage"], "master"),
        (["PhD in Biology"], "doctorate"),
        (["Good O level results", "University degree in Nursing"], "bachelor"),
        (["Higher National Diploma in Electrical Engineering"], "associate"),
        # Not a requirement, or another meaning of the same letters.
        (["Bachelor's degree in Marketing preferred."], None),
        (["Degree in Finance or equivalent practical experience"], None),
        (["Undergraduate degree in STEM, or a compelling narrative about your path"], None),
        (["MBA is a plus"], None),
        (["Go above and beyond; correspond with partners"], None),
        (["Master data management", "Scrum Master"], None),
        (["A high degree of accuracy", "Work with master schedules"], None),
        (["ma and nd in lower case"], None),
        ([], None),
    ],
)
def test_the_level_an_advert_asks_for(lines: list[str], level: str | None) -> None:
    found = education.asked(lines)
    assert (found and found[0]) == level
    if found:
        assert found[1] in lines  # always the advert's own words


def test_what_the_profile_lists() -> None:
    assert education.held(None, []) is None
    assert education.held("other", [None, "Certificate of attendance"]) is None
    assert education.held("secondary", ["HND Accounting", None]) == "associate"
    assert education.held("master", ["BSc Physics"]) == "master"


def test_comparing_never_guesses() -> None:
    asks = ("bachelor", "B.Sc in Physics")
    assert education.compare(None, "master") is None
    for has, status in ((None, "unknown"), ("associate", "not_met"), ("bachelor", "met")):
        found = education.compare(asks, has)
        assert found is not None and found["status"] == status
        assert found["quote"] == "B.Sc in Physics"

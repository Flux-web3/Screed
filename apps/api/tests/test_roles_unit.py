"""Which titles count as the role that was asked for (D-168)."""

from __future__ import annotations

import re

import pytest

from screed_api.intelligence import roles

SAME = [
    ("Product Manager", "Senior Product Manager, Payments"),
    ("Product Manager", "Director of Product Management"),
    ("Product Manager", "Head of Product"),
    ("Product Managers", "Technical Product Manager"),
    ("Software Engineer", "Software Developer"),
    ("Software Engineer", "Backend Engineer (Go)"),
    ("Frontend Developer", "Front-End Engineer"),
    ("HR Manager", "Human Resources Manager"),
    ("Accountant", "Accounting Manager"),
    ("Machine Learning Engineer", "ML Engineer"),
    ("Data Analyst", "Analyst, Data"),
    ("Designer", "Graphic Designer"),
]
OTHER = [
    ("Product Manager", "Machine Learning Engineer"),
    ("Product Manager", "Data Engineer"),
    ("Product Manager", "Cloud Architect"),
    ("Product Manager", "Marketing Manager"),
    ("Product Manager", "Product Designer"),
    ("Product Manager", "Production Manager"),
    ("Accountant", "Account Executive"),
    ("Accountant", "Accounts Officer"),
    ("Data Analyst", "Data Engineer"),
    ("Data Analyst", "Business Analyst"),
    ("Developer", "Mechanical Engineer"),
    ("Marketing Manager", "Market Analyst"),
    ("Nurse", "Office Manager"),
    ("Software Engineer", "Civil Engineer"),
]


@pytest.mark.parametrize(("wanted", "title"), SAME)
def test_the_same_role(wanted: str, title: str) -> None:
    assert roles.similarity(wanted, title) >= 0.4


@pytest.mark.parametrize(("wanted", "title"), OTHER)
def test_another_role(wanted: str, title: str) -> None:
    assert roles.similarity(wanted, title) == 0.0


@pytest.mark.parametrize(
    ("wanted", "title", "close"),
    [
        ("Product Manager", "Senior Project Manager", True),
        ("Project Manager", "Product Manager, Payments", True),
        ("Product Manager", "Executive Assistant to the CEO", True),
        ("Executive Assistant", "Product Manager", False),
        ("Senior Product Manager", "Scrum Master", True),
        ("Product Manager", "Machine Learning Engineer", False),
        ("Product Manager", "Data Engineer", False),
        ("Product Manager", "Cloud Architect", False),
        ("Product Manager", "Customer Success Manager, Product", False),
        ("Product Marketing Manager", "Project Manager", False),
        ("Accountant", "Book-keeper / Auditor", True),
        ("Accountant", "Account Executive", False),
        ("Human Resources Manager", "Talent Acquisition Partner", True),
        ("Front-end Developer", "Full Stack Engineer", True),
        ("Beekeeper", "Gardener", False),
    ],
)
def test_close_roles(wanted: str, title: str, close: bool) -> None:
    assert roles.is_related(wanted, title) is close


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("Head of Product", ["head", "product"]),
        ("front-end developer jobs in Lagos", ["frontend", "developer", "lagos"]),
        ("C# / .NET developer", ["c#", ".net", "developer"]),
        ("Human Resources (HR)", ["hr"]),
        ("node.js, react", ["node.js", "react"]),
        ("the", ["the"]),
        ("...", []),
    ],
)
def test_the_words_of_a_search(text: str, words: list[str]) -> None:
    assert roles.search_words(text) == words


def test_every_spelling_is_a_valid_pattern_that_finds_itself() -> None:
    for family in roles.FAMILIES:
        for word in family:
            pattern = roles.whole(roles.spellings(family[0], alone=True))
            pattern = pattern.replace("[^[:alnum:]]", r"[\W_]")
            assert re.search(pattern, f"a {word}, b", re.I), word
    for text in ("c++", "a.b*c", "[x", "x)", "\\", "$^"):
        for word in roles.search_words(text):
            re.compile(roles.spellings(word, alone=True))

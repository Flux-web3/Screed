"""Facts read from the whole advert (D-177). All texts are made up."""

from __future__ import annotations

import pytest

from screed_api.intelligence import EnrichmentInput, advert, enrich

YES, NO = "offered", "not_offered"


@pytest.mark.parametrize(
    ("text", "visa", "relocation"),
    [
        ("Visa sponsorship available.", YES, None),
        ("Benefits:\n- Visa sponsorship\n- Lunch", YES, None),
        ("We offer H1B visa sponsorship", YES, None),
        ("Visa sponsorship and relocation support provided", YES, YES),
        ("We are unable to offer visa sponsorship at this time.", NO, None),
        ("Candidates must not require visa sponsorship now or in future", NO, None),
        ("We will not sponsor work visas", NO, None),
        ("Applicants requiring visa sponsorship will not be considered", NO, None),
        # A question, an open answer, a no-need and a contradiction say nothing.
        ("Do you require visa sponsorship?", None, None),
        ("Visa sponsorship may be considered", None, None),
        ("Visa sponsorship is not required for this position", None, None),
        ("Visa sponsorship available. We cannot offer visa sponsorship to interns.", None, None),
        ("You will sponsor the project and process visa card payments", None, None),
        ("Benefits:\n- Relocation assistance\n- Health", None, YES),
        ("We'll help you relocate to Berlin", None, YES),
        ("No relocation assistance", None, NO),
        ("Relocation is not provided", None, NO),
        ("Must be willing to relocate", None, None),
        ("Relocation assistance may be available", None, None),
        ("", None, None),
    ],
)
def test_sponsorship_and_relocation(text: str, visa: str | None, relocation: str | None) -> None:
    result = enrich(EnrichmentInput(title="Accountant", description=text))
    assert (result.visa_sponsorship, result.relocation_support) == (visa, relocation)
    if visa:  # The advert's own words are kept with it.
        assert result.field_provenance["visa_sponsorship"]["text"] in text
    else:
        assert "visa_sponsorship" not in result.field_provenance


def test_a_described_role_needs_three_different_duties() -> None:
    two = "You own the product roadmap and write user stories. User story mapping."
    assert advert.described_roles(two) == []
    assert advert.described_roles(two + " Product-discovery with customers.") == ["product manager"]


SECTIONS = """About us
Job Requirements:
- Degree in accounting
- Three years of experience
Key Duties & Responsibilities
• Prepare the monthly accounts
Desirable
1. ICAN member
"""


def test_the_headings_nigerian_boards_use() -> None:
    found = enrich(EnrichmentInput(title="Accountant", description=SECTIONS))
    assert found.required_qualifications == ["Degree in accounting", "Three years of experience"]
    assert found.responsibilities == ["Prepare the monthly accounts"]
    assert found.preferred_qualifications == ["ICAN member"]


def test_of_an_advert_read_in_passing_only_short_lines_are_kept() -> None:
    lines = "\n".join(f"- {i} {'word ' * 60}" for i in range(20))
    text = f"Requirements\n{lines}"
    kept = enrich(EnrichmentInput(title="Accountant", description=text, transient=True))
    whole = enrich(EnrichmentInput(title="Accountant", description=text))
    assert len(kept.required_qualifications) == 8 and len(whole.required_qualifications) == 20
    assert max(map(len, kept.required_qualifications)) <= 161
    assert all(item.endswith("word…") for item in kept.required_qualifications)

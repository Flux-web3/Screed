"""Unit tests for normalization, extraction, classification and quality scoring."""

from __future__ import annotations

from decimal import Decimal

import pytest

from screed_api.intelligence import (
    CLASSIFIER_VERSION,
    EnrichmentInput,
    Proposal,
    RuleBasedExtractor,
    description_to_text,
    enrich,
)

STRUCTURED = """About us: a synthetic company.

Responsibilities:
- Build REST APIs in Python
- Operate PostgreSQL on AWS

Requirements
* 3+ years with Django
* Comfortable with Docker

Nice to have:
1. Kubernetes experience
We excel at communication and value Go-getters."""


def test_explicit_source_values_win_over_inference() -> None:
    # The title states a contract and remote work, and no level (see test_titles_unit.py
    # for the one exception: a level the title does state).
    result = enrich(
        EnrichmentInput(
            title="Engineer (Contract, Remote)",
            source_seniority="Mid-Level",
            source_employment_type="Full-time",
            source_work_mode="hybrid",
        )
    )
    assert (result.seniority, result.employment_type, result.work_mode) == (
        "mid",
        "full_time",
        "hybrid",
    )
    for field_name in ("seniority", "employment_type", "work_mode"):
        assert result.field_provenance[field_name]["origin"] == "source"


def test_inference_is_labelled_with_rule_and_confidence() -> None:
    result = enrich(EnrichmentInput(title="Sr. Data Engineer", location_text="Remote - Kenya"))
    assert result.seniority == "senior"
    assert result.work_mode == "remote"
    assert result.job_function == "data"
    provenance = result.field_provenance["seniority"]
    assert provenance["origin"] == "inferred" and provenance["rule"] == "title:senior"
    assert 0.5 <= provenance["confidence"] < 1
    assert provenance["by"] == f"rules@{CLASSIFIER_VERSION}"


@pytest.mark.parametrize(
    ("title", "seniority", "employment", "function"),
    [
        ("Software Engineering Intern", "intern", "internship", "engineering"),
        ("Head of Marketing", "executive", None, "marketing"),
        ("Staff Platform Engineer", "principal", None, "engineering"),
        ("Junior QA Engineer", "junior", None, "engineering"),
        ("Product Designer", None, None, "design"),
        ("Customer Success Manager", None, None, "customer_success"),
        ("Part-time Accountant", None, "part_time", "finance"),
        ("Office Manager", None, None, "administration"),
    ],
)
def test_title_rules(title, seniority, employment, function) -> None:
    result = enrich(EnrichmentInput(title=title))
    assert (result.seniority, result.employment_type, result.job_function) == (
        seniority,
        employment,
        function,
    )


def test_absence_of_evidence_stays_unknown() -> None:
    result = enrich(EnrichmentInput(title="Analyst", location_text="Lagos, Nigeria"))
    # A city does not imply on-site; a plain title does not imply "mid".
    assert result.work_mode is None and result.seniority is None
    assert result.skills == [] and result.salary_annual_min is None


def test_unrecognized_explicit_value_is_recorded_not_guessed() -> None:
    result = enrich(EnrichmentInput(title="Analyst", source_seniority="Level 7 band C"))
    assert result.seniority is None
    assert result.field_provenance["seniority"] == {
        "origin": "source_unrecognized",
        "raw": "Level 7 band C",
    }


def test_structured_extraction_from_sections_and_skills() -> None:
    result = enrich(EnrichmentInput(title="Backend Engineer", description=STRUCTURED))
    assert result.responsibilities == ["Build REST APIs in Python", "Operate PostgreSQL on AWS"]
    assert result.required_qualifications == ["3+ years with Django", "Comfortable with Docker"]
    assert result.preferred_qualifications == ["Kubernetes experience"]
    assert set(result.skills) == {
        "python",
        "postgresql",
        "aws",
        "django",
        "docker",
        "kubernetes",
        "rest apis",
    }
    assert "excel" not in result.skills and "go" not in result.skills  # no false positives
    assert result.field_provenance["skills"]["origin"] == "extracted"


def test_html_descriptions_are_converted_for_extraction() -> None:
    html = (
        "<p>Intro &amp; context</p><h3>Requirements</h3>"
        "<ul><li>Strong SQL</li><li>Tableau dashboards</li></ul>"
    )
    assert "Intro & context" in description_to_text(html)
    result = enrich(EnrichmentInput(title="BI Analyst", description=html))
    assert result.required_qualifications == ["Strong SQL", "Tableau dashboards"]
    assert {"sql", "tableau"} <= set(result.skills)


def test_source_skills_are_canonicalized_and_merged_with_extracted() -> None:
    result = enrich(
        EnrichmentInput(
            title="Frontend Engineer",
            description="We use GraphQL.",
            source_skills=["ReactJS", "TypeScript", "Elm"],
        )
    )
    assert result.skills == ["react", "typescript", "elm", "graphql"]
    provenance = result.field_provenance["skills"]
    assert provenance["origin"] == "source+extracted" and provenance["extracted"] == ["graphql"]


def test_salary_is_explicit_only_and_annualization_is_derived() -> None:
    result = enrich(
        EnrichmentInput(
            title="Engineer",
            salary_min=Decimal("40"),
            salary_max=Decimal("50"),
            salary_currency="USD",
            salary_period="Hourly",
        )
    )
    assert result.salary_period == "hour"
    assert (result.salary_annual_min, result.salary_annual_max) == (
        Decimal("83200.00"),
        Decimal("104000.00"),
    )
    assert result.field_provenance["salary_annual"]["origin"] == "derived"
    unknown_period = enrich(
        EnrichmentInput(title="Engineer", salary_min=Decimal("40"), salary_currency="USD")
    )
    assert unknown_period.salary_annual_min is None  # never guessed


class _Hallucinating:
    """A misbehaving extractor (e.g. a future model-backed one)."""

    name = "fake-model"
    version = "0"

    def propose(self, data, text):  # noqa: ANN001, ANN201
        return [
            Proposal("salary_min", Decimal("999999"), 0.99, "made-up"),
            Proposal("apply_url", "https://evil.example", 0.99, "made-up"),
            Proposal("seniority", "galactic", 0.99, "made-up"),
            Proposal("required_qualifications", ["PhD in astrophysics"], 0.99, "made-up"),
            Proposal("skills", ["cobol", "python"], 0.99, "made-up"),
            Proposal("job_function", "engineering", 0.4, "low-confidence"),
        ]


def test_guards_drop_fabricated_or_out_of_scope_proposals() -> None:
    result = enrich(
        EnrichmentInput(title="Developer", description="Python services."),
        extractors=[_Hallucinating()],
    )
    columns = result.as_columns()
    assert "salary_min" not in columns and "apply_url" not in columns
    assert result.seniority is None  # not in the controlled vocabulary
    assert result.required_qualifications == []  # not present in the source text
    assert result.skills == ["python"]  # cobol is not in the text
    assert result.job_function is None  # below minimum confidence


def test_highest_confidence_extractor_wins() -> None:
    class Confident:
        name, version = "confident", "1"

        def propose(self, data, text):  # noqa: ANN001, ANN201
            return [Proposal("job_function", "product", 0.95, "x")]

    result = enrich(
        EnrichmentInput(title="Engineering Product Manager"),
        extractors=[RuleBasedExtractor(), Confident()],
    )
    assert result.job_function == "product"
    assert result.field_provenance["job_function"]["by"] == "confident@1"


def test_quality_score_weights_explicit_over_inferred() -> None:
    complete = enrich(
        EnrichmentInput(
            title="Engineer",
            description="x" * 250 + " python",
            source_seniority="senior",
            source_employment_type="full_time",
            source_work_mode="remote",
            source_skills=["python"],
            salary_min=Decimal("1"),
            salary_currency="USD",
            salary_period="year",
            has_company=True,
            has_location=True,
            published_at=__import__("datetime").datetime(2026, 1, 1),
        )
    )
    assert complete.quality_score == 100 and complete.quality_flags == []
    inferred = enrich(EnrichmentInput(title="Senior Engineer (Remote)"))
    assert inferred.quality_score == 8  # (10 + 5) / 2, rounded
    assert {"inferred_seniority", "inferred_work_mode", "missing_salary"} <= set(
        inferred.quality_flags
    )

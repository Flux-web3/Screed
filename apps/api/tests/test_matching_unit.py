"""Unit tests for the deterministic matching engine and preference validation."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from screed_api.matching.engine import (
    DEFAULT_CONFIG,
    MODEL_BASE_VERSION,
    JobFacts,
    ScoringConfig,
    evaluate,
    title_similarity,
)
from screed_api.preferences import (
    AlertSettingsUpdate,
    Criteria,
    NotificationSettings,
    fingerprint,
    load_criteria,
)

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)


def job(**overrides: Any) -> JobFacts:
    values: dict[str, Any] = {
        "title": "Senior Backend Engineer",
        "status": "open",
        "listed_at": NOW - timedelta(days=1),
        "job_function": "engineering",
        "skills": ("python", "postgresql", "aws"),
        "seniority": "senior",
        "employment_type": "full_time",
        "work_mode": "remote",
        "country_code": "GB",
        "city": None,
        "location_text": "Remote, United Kingdom",
        "salary_currency": "GBP",
        "salary_annual_min": Decimal("70000"),
        "salary_annual_max": Decimal("90000"),
        "quality_score": 90,
    }
    values.update(overrides)
    return JobFacts(**values)


def criteria(**values: Any) -> Criteria:
    return Criteria(**values)


FULL = {
    "titles": ["Backend Engineer"],
    "job_functions": ["engineering"],
    "required_skills": ["Python", "PostgreSQL"],
    "preferred_skills": ["AWS"],
    "seniorities": ["senior"],
    "employment_types": ["full_time"],
    "work_modes": ["remote"],
    "countries": ["GB"],
    "salary": {"minimum": 60000, "currency": "gbp"},
}


def dims(result) -> dict[str, Any]:  # noqa: ANN001
    return {d.key: d for d in result.dimensions}


# --- scoring ---------------------------------------------------------------------


def test_complete_match_is_strong_and_explained() -> None:
    result = evaluate(job(), criteria(**FULL), NOW)
    assert result.category == "strong"
    assert 90 <= result.score <= 100
    explanation = result.explanation()
    assert explanation["model_version"] == DEFAULT_CONFIG.version
    assert explanation["hard_constraints_failed"] == []
    assert {b["dimension"] for b in explanation["breakdown"]} == {
        "title",
        "job_function",
        "skills",
        "seniority",
        "employment_type",
        "work_mode",
        "location",
        "salary",
        "freshness",
        "quality",
    }
    skills = next(b for b in explanation["breakdown"] if b["dimension"] == "skills")
    assert skills["details"]["required_matched"] == ["python", "postgresql"]
    assert sum(b["points"] for b in explanation["breakdown"]) == pytest.approx(result.score, abs=1)


def test_evaluation_is_deterministic() -> None:
    first = evaluate(job(), criteria(**FULL), NOW).explanation()
    for _ in range(5):
        assert evaluate(job(), criteria(**FULL), NOW).explanation() == first


def test_score_is_normalised_to_0_100() -> None:
    for facts in (job(), job(skills=()), job(title="Chef", job_function="operations")):
        score = evaluate(facts, criteria(**FULL), NOW).score
        assert 0 <= score <= 100


def test_missing_data_never_counts_as_positive() -> None:
    known = evaluate(job(), criteria(**FULL), NOW)
    unknown = evaluate(
        job(
            skills=(),
            seniority=None,
            salary_currency=None,
            salary_annual_min=None,
            salary_annual_max=None,
        ),
        criteria(**FULL),
        NOW,
    )
    assert unknown.score < known.score
    statuses = dims(unknown)
    assert statuses["skills"].status == "unknown" and statuses["skills"].score is None
    assert "Salary information unavailable" in unknown.explanation()["missing_information"]


def test_mostly_unknown_job_is_insufficient_information() -> None:
    sparse = job(
        job_function=None,
        skills=(),
        seniority=None,
        employment_type=None,
        work_mode=None,
        country_code=None,
        location_text=None,
        salary_currency=None,
        salary_annual_min=None,
        salary_annual_max=None,
    )
    assert evaluate(sparse, criteria(**FULL), NOW).category == "insufficient_information"


def test_no_relevance_criteria_is_insufficient_information() -> None:
    result = evaluate(job(), criteria(countries=["GB"], work_modes=["remote"]), NOW)
    assert result.category == "insufficient_information"


def test_title_alone_cannot_produce_a_strong_match() -> None:
    result = evaluate(job(), criteria(titles=["Senior Backend Engineer"]), NOW)
    assert result.score == DEFAULT_CONFIG.title_only_cap
    assert result.category == "partial"
    assert result.notes


def test_unrelated_role_is_left_out_even_when_context_matches() -> None:
    wanted = dict(
        FULL,
        titles=["Data Analyst"],
        job_functions=["data"],
        required_skills=["Tableau"],
        preferred_skills=[],
    )
    result = evaluate(job(), criteria(**wanted), NOW)
    assert (result.score, result.category) == (0, "ineligible")
    assert [f.code for f in result.hard_failures] == ["unrelated_role"]


@pytest.mark.parametrize(
    ("facts", "wanted", "relevant"),
    [
        # The function is broad: it does not make a data engineer a product manager.
        ({"title": "Data Engineer", "job_function": "data"}, {"job_functions": ["data"]}, False),
        (
            {"title": "Associate PM", "job_function": "product"},
            {"job_functions": ["product"]},
            False,
        ),
        # Nor do the same function and the same tools: that is no level of the rule.
        (
            {"title": "Associate PM", "job_function": "product", "skills": ("figma", "jira")},
            {"job_functions": ["product"], "required_skills": ["figma", "jira", "sql"]},
            False,
        ),
        ({"title": "Senior Product Manager", "job_function": None, "skills": ()}, {}, True),
        ({"title": "Product Marketing Lead"}, {}, True),
        ({"title": "Project Manager"}, {}, True),
        ({"title": "Executive Assistant"}, {}, False),
        # Another title, but the advert describes the work.
        ({"title": "Chief of Staff", "describes": frozenset({"product manager"})}, {}, True),
        ({"title": "Chief of Staff", "describes": frozenset({"project manager"})}, {}, False),
        ({"title": "Marketing Manager"}, {}, False),
        ({"title": "Product Designer"}, {}, False),
    ],
)
def test_a_match_is_a_role_the_user_asked_for(
    facts: dict[str, Any], wanted: dict[str, Any], relevant: bool
) -> None:
    result = evaluate(job(**facts), criteria(titles=["Product Manager"], **wanted), NOW)
    assert (result.category != "ineligible") is relevant


def test_the_three_levels_rank_in_that_order_and_say_why() -> None:
    wanted = criteria(titles=["Product Manager"])
    titles = [
        dims(evaluate(job(**facts), wanted, NOW))["title"]
        for facts in (
            {"title": "Product Manager"},
            {"title": "Project Manager"},
            {"title": "Chief of Staff", "describes": frozenset({"product manager"})},
        )
    ]
    assert [t.score for t in titles] == sorted({t.score for t in titles}, reverse=True)
    assert "Close to your target role" in titles[1].message
    assert "describes the work of a “Product Manager”" in titles[2].message


def test_required_skills_weigh_more_than_preferred() -> None:
    wanted = criteria(required_skills=["python"], preferred_skills=["go"])
    has_required = dims(evaluate(job(skills=("python",)), wanted, NOW))["skills"]
    has_preferred = dims(evaluate(job(skills=("go",)), wanted, NOW))["skills"]
    assert has_required.score > has_preferred.score
    assert has_required.score == pytest.approx(2 / 3, abs=1e-3)


def test_skill_aliases_are_canonicalised_like_jobs() -> None:
    wanted = Criteria(required_skills=["Postgres", " python "])
    assert wanted.required_skills == ["postgresql", "python"]


def test_title_similarity() -> None:
    assert title_similarity("Backend Engineer", "Senior Backend Engineer") == 1.0
    assert 0.4 < title_similarity("Engineer", "Frontend Engineer") < 1.0
    assert title_similarity("Data Analyst", "Backend Engineer") == 0.0
    assert title_similarity("Designers", "Product Designer") > 0.8  # plural folded


def test_alternative_titles_score_below_primary_titles() -> None:
    primary = dims(evaluate(job(), criteria(titles=["Backend Engineer"]), NOW))["title"]
    alternative = dims(
        evaluate(job(), criteria(titles=["Chef"], alternative_titles=["Backend Engineer"]), NOW)
    )["title"]
    assert primary.score == 1.0
    assert alternative.score == pytest.approx(DEFAULT_CONFIG.alternative_title_factor)


@pytest.mark.parametrize(
    ("job_level", "status", "score"),
    [("senior", "matched", 1.0), ("lead", "partial", 0.5), ("junior", "unmatched", 0.0)],
)
def test_seniority_distance(job_level: str, status: str, score: float) -> None:
    dim = dims(evaluate(job(seniority=job_level), criteria(seniorities=["senior"]), NOW))
    assert (dim["seniority"].status, dim["seniority"].score) == (status, score)


def test_seniority_aliases_use_batch2_taxonomy() -> None:
    assert Criteria(seniorities=["Graduate", "staff"]).seniorities == ["junior", "principal"]
    with pytest.raises(ValidationError):
        Criteria(seniorities=["wizard"])


# --- hard constraints ----------------------------------------------------------------


def hard_codes(result) -> set[str]:  # noqa: ANN001
    return {f.code for f in result.hard_failures}


@pytest.mark.parametrize(
    ("facts", "wanted", "code"),
    [
        ({"status": "closed"}, {}, "job_closed"),
        ({}, {"excluded_skills": ["aws"]}, "excluded_skill"),
        (
            {"title": "Senior Backend Engineer (Crypto)"},
            {"excluded_keywords": ["crypto"]},
            "excluded_keyword",
        ),
        ({"employment_type": "contract"}, {"employment_types": ["full_time"]}, "employment_type"),
        ({"work_mode": "on_site"}, {"work_modes": ["remote"]}, "work_mode"),
        ({"work_mode": "on_site", "country_code": "US"}, {"countries": ["GB"]}, "location"),
        ({}, {"salary": {"minimum": 120000, "currency": "GBP", "strict": True}}, "salary"),
    ],
)
def test_hard_constraints_make_job_ineligible(
    facts: dict[str, Any], wanted: dict[str, Any], code: str
) -> None:
    result = evaluate(job(**facts), criteria(titles=["Backend Engineer"], **wanted), NOW)
    assert code in hard_codes(result)
    assert (result.category, result.score) == ("ineligible", 0)
    assert result.explanation()["hard_constraints_failed"]


def test_hard_constraints_are_separate_from_weighted_score() -> None:
    # Everything else is a perfect match: the excluded skill still wins.
    result = evaluate(
        job(), criteria(**dict(FULL, excluded_skills=["aws"], preferred_skills=[])), NOW
    )
    assert result.category == "ineligible"


def test_excluded_keyword_matches_whole_words_only() -> None:
    wanted = criteria(titles=["Backend Engineer"], excluded_keywords=["java"])
    assert "excluded_keyword" not in hard_codes(
        evaluate(replace(job(), description_text="We use JavaScript"), wanted, NOW)
    )
    assert "excluded_keyword" in hard_codes(
        evaluate(replace(job(), description_text="Java and Kotlin"), wanted, NOW)
    )


def test_relocation_softens_country_mismatch() -> None:
    on_site_us = job(work_mode="on_site", country_code="US")
    stay = evaluate(on_site_us, criteria(titles=["Backend Engineer"], countries=["GB"]), NOW)
    move = evaluate(
        on_site_us,
        criteria(titles=["Backend Engineer"], countries=["GB"], willing_to_relocate=True),
        NOW,
    )
    assert stay.category == "ineligible"
    assert move.category != "ineligible"
    assert dims(move)["location"].status == "partial"


def test_remote_job_without_country_is_unknown_location() -> None:
    result = evaluate(
        job(country_code=None, location_text="Remote"),
        criteria(titles=["Backend Engineer"], countries=["GB"]),
        NOW,
    )
    assert dims(result)["location"].status == "unknown"


def test_remote_job_for_on_site_preference_is_partial_not_ineligible() -> None:
    result = evaluate(job(), criteria(titles=["Backend Engineer"], work_modes=["on_site"]), NOW)
    assert dims(result)["work_mode"].status == "partial"
    assert result.category != "ineligible"


# --- salary ---------------------------------------------------------------------------


def salary_dim(minimum: Any = None, maximum: Any = None, currency: str = "GBP", **facts: Any):  # noqa: ANN201
    pref: dict[str, Any] = {"currency": currency}
    if minimum is not None:
        pref["minimum"] = minimum
    if maximum is not None:
        pref["maximum"] = maximum
    return dims(evaluate(job(**facts), criteria(titles=["x"], salary=pref), NOW))["salary"]


def test_salary_is_never_converted_between_currencies() -> None:
    dim = salary_dim(minimum=10, currency="USD")
    assert dim.status == "unknown"
    assert "cannot be compared" in dim.message


def test_salary_thresholds() -> None:
    assert salary_dim(minimum=90000).status == "matched"  # boundary: top == minimum
    assert salary_dim(minimum=95000).status == "partial"  # within 10 %
    assert salary_dim(minimum=200000).status == "unmatched"
    assert salary_dim(maximum=60000).status == "unmatched"
    assert salary_dim(maximum=70000).status == "matched"


def test_salary_period_is_annualised() -> None:
    def monthly(amount: int) -> Any:
        wanted = Criteria(
            titles=["x"], salary={"minimum": amount, "currency": "GBP", "period": "month"}
        )
        return dims(evaluate(job(), wanted, NOW))["salary"]

    assert monthly(7000).status == "matched"  # 84 000 a year <= the 90 000 top
    assert monthly(8000).status == "partial"  # 96 000 a year: within 10 %
    assert monthly(10000).status == "unmatched"


# --- freshness, quality, versioning ---------------------------------------------------


def test_freshness_decays_and_possibly_stale_is_capped() -> None:
    fresh = dims(evaluate(job(), criteria(titles=["x"]), NOW))["freshness"]
    old = dims(evaluate(job(listed_at=NOW - timedelta(days=40)), criteria(titles=["x"]), NOW))[
        "freshness"
    ]
    mid = dims(
        evaluate(job(listed_at=NOW - timedelta(days=16, hours=12)), criteria(titles=["x"]), NOW)
    )["freshness"]
    stale = dims(evaluate(job(status="possibly_stale"), criteria(titles=["x"]), NOW))["freshness"]
    assert (fresh.score, old.score) == (1.0, 0.0)
    assert mid.score == pytest.approx(0.5, abs=0.01)
    assert stale.score == DEFAULT_CONFIG.possibly_stale_freshness_cap


def test_unknown_quality_is_not_positive() -> None:
    dim = dims(evaluate(job(quality_score=None), criteria(titles=["x"]), NOW))["quality"]
    assert (dim.status, dim.score) == ("unknown", None)


def test_model_version_changes_with_configuration() -> None:
    assert DEFAULT_CONFIG.version.startswith(MODEL_BASE_VERSION + "+")
    assert ScoringConfig().version == DEFAULT_CONFIG.version
    tweaked = ScoringConfig(strong_threshold=80)
    assert tweaked.version != DEFAULT_CONFIG.version
    assert evaluate(job(), criteria(**FULL), NOW, tweaked).model_version == tweaked.version


def test_category_thresholds_are_configurable() -> None:
    result = evaluate(job(), criteria(**FULL), NOW, ScoringConfig(strong_threshold=101))
    assert result.category == "partial"


# --- preference validation ---------------------------------------------------------------


def test_criteria_normalisation_and_fingerprint_stability() -> None:
    a = Criteria(
        titles=[" Backend  Engineer ", "backend engineer"],
        countries=["gb", "GB"],
        work_modes=["On-Site", "remote"],
        employment_types=["Full Time"],
    )
    assert a.titles == ["Backend Engineer"]
    assert a.countries == ["GB"]
    assert a.work_modes == ["on_site", "remote"]
    assert a.employment_types == ["full_time"]
    b = load_criteria(a.model_dump(mode="json"))
    assert fingerprint(a) == fingerprint(b)
    assert fingerprint(a) != fingerprint(Criteria(titles=["Frontend Engineer"]))


@pytest.mark.parametrize(
    "values",
    [
        {"countries": ["GBR"]},
        {"required_skills": ["python"], "excluded_skills": ["Python"]},
        {"salary": {"currency": "GBP"}},
        {"salary": {"minimum": 10, "maximum": 5, "currency": "GBP"}},
        {"salary": {"minimum": 10, "currency": "pounds"}},
        {"salary": {"minimum": -1, "currency": "GBP"}},
        {"titles": ["x" * 121]},
        {"titles": ["t"] * 11},
        {"unknown_field": True},
        {"schema_version": 2},
        {"job_functions": ["astronaut"]},
    ],
)
def test_invalid_criteria_are_rejected(values: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Criteria(**values)


def test_preferred_skills_that_are_required_are_dropped() -> None:
    c = Criteria(required_skills=["python"], preferred_skills=["Python", "go"])
    assert c.preferred_skills == ["go"]


@pytest.mark.parametrize(
    "values",
    [
        {"enabled": None},
        {"quiet_hours_start": "22:00"},
        {"quiet_hours_start": "22:00", "quiet_hours_end": None},
        {"quiet_hours_start": "22:00", "quiet_hours_end": "22:00"},
        {"quiet_hours_start": "25:00", "quiet_hours_end": "07:00"},
        {"timezone": "Mars/Olympus"},
        {"timezone": "../../etc/passwd"},
        {"min_score": 101},
        {"frequency": "hourly"},
        {"unknown": 1},
    ],
)
def test_invalid_alert_settings(values: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        AlertSettingsUpdate(**values)


def test_alert_settings_accept_a_partial_update() -> None:
    update = AlertSettingsUpdate(
        enabled=True, quiet_hours_start="22:00", quiet_hours_end="07:00", timezone="Africa/Lagos"
    )
    assert update.model_fields_set == {
        "enabled",
        "quiet_hours_start",
        "quiet_hours_end",
        "timezone",
    }
    cleared = AlertSettingsUpdate(quiet_hours_start=None, quiet_hours_end=None)
    assert cleared.quiet_hours_start is None


def test_profile_alert_settings() -> None:
    settings = NotificationSettings()
    assert (settings.include_in_alerts, settings.min_score) == (True, None)
    with pytest.raises(ValidationError):
        NotificationSettings(frequency="daily")  # delivery settings are account-level
    with pytest.raises(ValidationError):
        NotificationSettings(min_score=101)

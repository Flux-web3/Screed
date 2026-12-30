"""Unit tests for the deterministic matching engine and preference validation."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from screed_api.intelligence import EnrichmentInput, enrich
from screed_api.matching.engine import (
    DEFAULT_CONFIG,
    MODEL_BASE_VERSION,
    JobFacts,
    ScoringConfig,
    evaluate,
    title_similarity,
)
from screed_api.matching.service import facts_from_row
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
    assert "though not the same role" in titles[1].message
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


def test_an_undated_advert_gets_no_points_for_freshness_and_keeps_its_relevance() -> None:
    wanted = criteria(**FULL)
    new, undated = evaluate(job(), wanted, NOW), evaluate(job(dated=False), wanted, NOW)
    aged = evaluate(job(listed_at=NOW - timedelta(days=40)), wanted, NOW)
    fresh = dims(undated)["freshness"]
    assert (fresh.status, fresh.score) == ("unknown", None)
    assert fresh.message == "The advert states no publication date"
    assert fresh.message in undated.explanation()["missing_information"]
    # No better than an old advert, however recently it was found. Nothing else differs.
    assert undated.score == aged.score < new.score
    assert {k: d for k, d in dims(undated).items() if k != "freshness"} == {
        k: d for k, d in dims(new).items() if k != "freshness"
    }
    assert undated.category == aged.category != "insufficient_information"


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


# --- related work, other work and unsure labels (D-176) -------------------------------


def from_title(title: str, label: str | None = None, **more: Any) -> JobFacts:
    """A job as it is stored and read back, classified from its title."""
    columns = enrich(EnrichmentInput(title=title, source_seniority=label)).as_columns()
    names = ("job_function", "seniority", "field_provenance")
    row = SimpleNamespace(
        **{name: None for name in JobFacts.__dataclass_fields__}
        | {"title": title, "status": "open", "published_at": NOW, "listed_at": NOW}
        | {"employment_type": "full_time", "work_mode": "remote", "country_code": "NG"}
        | {"remote_scope": "worldwide", "quality_score": 80, "described_roles": []}
        | {name: columns[name] for name in names}
        | more
    )
    return facts_from_row(row)


ABROAD_OR_HOME = {"countries": ["NG"], "work_modes": ["remote"], "employment_types": ["full_time"]}
PROFILES = {
    "title only": {"titles": ["Software Engineer"]},
    "title and function": {"titles": ["Software Engineer"], "job_functions": ["engineering"]},
    "with skills": {
        "titles": ["Software Engineer"],
        "job_functions": ["engineering"],
        "required_skills": ["python"],
    },
    "with a level": {
        "titles": ["Software Engineer"],
        "job_functions": ["engineering"],
        "seniorities": ["mid"],
    },
}


@pytest.mark.parametrize("profile", PROFILES)
@pytest.mark.parametrize("skills", [(), ("python",)])
def test_exact_role_then_related_role_then_other_work(profile: str, skills: tuple) -> None:
    wanted = criteria(**PROFILES[profile], **ABROAD_OR_HOME)

    def result(title: str):  # noqa: ANN202
        return evaluate(from_title(title, skills=skills), wanted, NOW)

    exact = result("Software Engineer")
    others = ["Mechanical Engineer (Rotating)", "Sales Engineer", "Software Engineering Trainer"]
    for related in ("Python Developer", "Backend Engineer", "Softwareentwickler Java (m/w/d)"):
        found = result(related)
        assert exact.score > found.score >= DEFAULT_CONFIG.partial_threshold
        title = dims(found)["title"]
        assert title.status == "partial" and title.details == {"related": True}
        assert "not the same role" in title.message
        for other in others:
            assert found.score > result(other).score
            assert dims(result(other))["title"].status == "unmatched"
            assert result(other).category == "ineligible"


def test_related_role_is_strong_only_with_skills() -> None:
    wanted = criteria(**PROFILES["with skills"], **ABROAD_OR_HOME)
    bare = evaluate(from_title("Python Developer"), wanted, NOW)
    assert bare.score <= DEFAULT_CONFIG.partial_title_cap and bare.category != "strong"
    assert evaluate(from_title("Python Developer", skills=("python",)), wanted, NOW).score > (
        DEFAULT_CONFIG.partial_title_cap
    )


def test_software_is_not_offered_to_a_civil_engineer() -> None:
    wanted = criteria(titles=["Civil Engineer"], job_functions=["engineering"], **ABROAD_OR_HOME)
    found = evaluate(from_title("Python Developer"), wanted, NOW)
    assert dims(found)["job_function"].status == "unmatched" and found.category == "ineligible"
    # The same field, and a title that could be either, stay in.
    assert evaluate(from_title("Site Engineer"), wanted, NOW).category == "partial"
    assert dims(evaluate(from_title("Systems Engineer"), wanted, NOW))["job_function"].score == 1


@pytest.mark.parametrize(
    ("wanted", "title", "alike"),
    [
        ("HR Officer", "Legal Officer", False),
        ("HR Officer", "Facilities Technician (East, 12-hr shift)", False),
        ("Product Manager", "Hostel Manager", False),
        ("Data Analyst", "Fleet Analyst", False),
        ("Data Analyst", "Senior Data Centre Engineer", False),
        ("Software Engineer", "Software Sales Executive", False),
        ("HR Officer", "Senior Human Resources Officer", True),
        ("Administrative Officer", "Admin Officer II", True),
        ("Full Stack Developer", "Fullstack Developer", True),
        ("Engineer", "Mechanical Engineer", True),  # Asked for any engineer.
        ("Consultant", "SAP Consultant", True),
    ],
)
def test_a_general_word_in_common_is_no_likeness(wanted: str, title: str, alike: bool) -> None:
    assert (title_similarity(wanted, title) >= 0.4) is alike


def test_second_function_counts_half_and_outside_work_not_at_all() -> None:
    wanted = criteria(job_functions=["sales"], **ABROAD_OR_HOME)
    first = dims(evaluate(from_title("Sales Executive"), wanted, NOW))["job_function"]
    second = dims(evaluate(from_title("Sales & Marketing Officer"), wanted, NOW))["job_function"]
    outside = dims(evaluate(from_title("Office Driver"), wanted, NOW))["job_function"]
    unsure = dims(evaluate(from_title("Consultant"), wanted, NOW))["job_function"]
    assert (first.score, second.score, second.status) == (1.0, 0.5, "partial")
    assert (outside.status, unsure.status) == ("unmatched", "unknown")


def test_a_range_of_levels_fits_either_and_a_label_says_whose_it_is() -> None:
    def level(facts: JobFacts, wanted: str):  # noqa: ANN202
        return dims(evaluate(facts, criteria(seniorities=[wanted]), NOW))["seniority"]

    both = from_title("Senior/ Principal Product Manager")
    assert level(both, "senior").status == level(both, "principal").status == "matched"
    assert level(both, "intern").status == "unmatched"
    labelled = level(from_title("Flutter Developer", "Mid-level"), "mid")
    assert labelled.status == "matched" and "the job board's label" in labelled.message
    assert "label" not in level(from_title("Senior Accountant"), "senior").message
    assert level(from_title("Accountant"), "senior").status == "unknown"


def test_jobs_classified_before_still_match() -> None:
    """Rows of the version before have no ``also``, no reason and no label confidence < 1."""
    old = from_title("Accountant", field_provenance={"seniority": {"origin": "source"}})
    assert not old.function_outside and not old.seniority_from_source and not old.also_functions
    for provenance in (None, {}, {"job_function": None}):
        assert from_title("Accountant", field_provenance=provenance).job_function == "finance"


def test_the_function_alone_is_no_match_for_a_named_role() -> None:
    wanted = criteria(titles=["Accountant"], job_functions=["finance"], **ABROAD_OR_HOME)
    found = evaluate(from_title("Senior Internal Auditor"), wanted, NOW)
    assert dims(found)["job_function"].status == "matched"
    assert (found.category, found.score) == ("ineligible", 0)
    assert [f.code for f in found.hard_failures] == ["unrelated_role"]
    # Whoever names no title is asking for the function.
    any_title = criteria(job_functions=["finance"], **ABROAD_OR_HOME)
    assert evaluate(from_title("Senior Internal Auditor"), any_title, NOW).score >= 50


@pytest.mark.parametrize(
    ("wanted", "title", "related"),
    [
        ("Software Engineer", "Python Developer", True),
        ("Software Engineer", "Backend Engineer", True),
        ("Backend Engineer", "Python Developer", True),
        ("Backend Engineer", "Full Stack Developer", True),
        ("Backend Engineer", "Frontend Developer", False),
        ("Android Developer", "Backend Engineer", False),
        ("Android Developer", "Mobile Developer", True),
    ],
)
def test_kinds_of_software_work(wanted: str, title: str, related: bool) -> None:
    found = evaluate(from_title(title), criteria(titles=[wanted], **ABROAD_OR_HOME), NOW)
    assert (dims(found)["title"].status == "partial") is related
    assert (found.category == "ineligible") is not related

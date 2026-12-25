"""Unit tests for duplicate scoring: distinct vacancies must never pair up."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from screed_api.catalogue.duplicates import (
    MIN_CONFIDENCE,
    JobFacts,
    is_certain,
    score_pair,
    suggested_canonical,
    title_key,
)

T0 = datetime(2026, 12, 1, tzinfo=UTC)
COMPANY = uuid4()
TEXT = " ".join(f"word{i}" for i in range(60))


def job(**values: object) -> JobFacts:
    base = JobFacts(
        id=uuid4(),
        company_id=COMPANY,
        title="Data Analyst",
        country_code="NG",
        city="Lagos",
        work_mode="on_site",
        employment_type="full_time",
        seniority="mid",
        salary_min=None,
        salary_max=None,
        salary_currency=None,
        published_at=T0,
        first_seen_at=T0,
        quality_score=70,
        description=TEXT,
        is_synthetic=False,
        sources=frozenset({uuid4()}),
    )
    return replace(base, **values)


def test_title_key_ignores_case_accents_punctuation_and_markers() -> None:
    assert title_key("Senior Backend Engineer (Remote)") == "senior backend engineer"
    assert title_key("Développeur – Backend (m/f/d)") == "developpeur backend"
    assert title_key("  DATA-ANALYST ") == "data analyst"


def test_identical_vacancy_scores_high_with_evidence() -> None:
    confidence, evidence = score_pair(job(), job())
    assert confidence >= 90
    assert "description_near_identical" in evidence["signals"]
    assert evidence["title_key"] == "data analyst"


def test_similar_but_distinct_vacancies_are_never_paired() -> None:
    a = job()
    distinct = [
        job(company_id=uuid4()),  # another company
        job(title="Senior Data Analyst"),  # a different role
        job(city="Abuja"),
        job(country_code="KE", city=None),
        job(work_mode="remote"),
        job(employment_type="contract"),
        job(seniority="senior"),
        job(sources=a.sources),  # one provider listing two postings
        job(is_synthetic=True),
        job(id=a.id),
    ]
    for other in distinct:
        assert score_pair(a, other) is None, other


def test_conflicting_disclosed_salary_rules_out_a_pair() -> None:
    a = job(salary_currency="NGN", salary_min=Decimal(100), salary_max=Decimal(200))
    same = score_pair(a, replace(a, id=uuid4(), sources=frozenset()))
    assert same is not None and "same_salary" in same[1]["signals"]
    assert score_pair(a, job(salary_currency="NGN", salary_max=Decimal(300))) is None
    assert score_pair(a, job(salary_currency="USD")) is None


def test_reposts_and_different_descriptions_stay_below_the_threshold() -> None:
    a = job(city=None, seniority=None)
    other_text = " ".join(f"other{i}" for i in range(60))
    different = job(city=None, seniority=None, description=other_text)
    scored = score_pair(a, different)
    assert scored is None or scored[0] < MIN_CONFIDENCE
    repost = job(city=None, seniority=None, published_at=T0 + timedelta(days=120))
    scored = score_pair(a, repost)
    assert scored is not None and "published_far_apart" in scored[1]["signals"]


def test_missing_fields_are_not_evidence_either_way() -> None:
    sparse = job(country_code=None, city=None, description="short", published_at=None)
    confidence, evidence = score_pair(sparse, job())
    assert "description_similarity" not in evidence
    assert confidence < 90


def certain(a: JobFacts, b: JobFacts) -> bool:
    scored = score_pair(a, b)
    return scored is not None and is_certain(a, b, scored[1])


def test_only_near_identical_recent_postings_are_certain() -> None:
    assert certain(job(), job())
    assert certain(job(), job(published_at=T0 + timedelta(days=14)))
    assert not certain(job(), job(published_at=T0 + timedelta(days=15)))
    assert not certain(job(), job(published_at=None))
    assert not certain(job(), job(description=None))
    assert not certain(job(), job(description=TEXT + " " + " ".join(f"x{i}" for i in range(10))))


def test_extracts_of_one_advert_are_the_same_job_though_their_words_differ() -> None:
    """Two boards of which only the start of the advert is kept."""
    a = job(extract_only=True, description="Acme is recruiting", location_text="Nigeria")
    b = job(extract_only=True, description=TEXT, location_text="Ikeja, Lagos, Nigeria")
    other_words = job(extract_only=True, description=" ".join(f"y{i}" for i in range(60)))
    assert certain(a, b) and certain(b, other_words)
    assert certain(job(), a)  # the employer's own board, and a board that shows an extract
    assert suggested_canonical(a, b) == suggested_canonical(b, a) == b.id
    two_days = timedelta(days=2)
    assert certain(a, job(extract_only=True, published_at=T0 + two_days))
    late = job(extract_only=True, published_at=T0 + two_days + timedelta(seconds=1))
    assert not certain(a, late)
    assert not certain(a, job(extract_only=True, published_at=None))
    assert not certain(a, job(extract_only=True, country_code=None))
    assert not certain(job(city="Lagos"), job(extract_only=True, city="Abuja"))


def test_who_may_apply_decides_whether_a_remote_job_is_the_same() -> None:
    def open_to(scope: str | None, *countries: str) -> JobFacts:
        return job(remote_scope=scope, eligible_countries=countries)

    assert score_pair(open_to("countries", "US"), open_to("countries", "DE")) is None
    assert certain(open_to("countries", "US"), open_to("countries", "US"))
    # Plausible, but the statements differ: an operator decides.
    assert score_pair(open_to("countries", "US"), open_to("worldwide")) is not None
    assert not certain(open_to("countries", "US"), open_to("worldwide"))
    assert not certain(open_to("countries", "US"), open_to("countries", "US", "CA"))
    # A source that says nothing does not contradict; the one that says so leads.
    vague, stated = open_to("unspecified"), open_to("countries", "US")
    vague = replace(vague, quality_score=99)
    assert certain(vague, stated) and suggested_canonical(vague, stated) == stated.id


def test_suggested_canonical_prefers_quality_then_earliest() -> None:
    a = job(quality_score=50)
    b = job(quality_score=80, first_seen_at=T0 + timedelta(days=1))
    assert suggested_canonical(a, b) == b.id
    c = job(quality_score=80)
    assert suggested_canonical(b, c) == c.id

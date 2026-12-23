"""Question rules and coaching notes: grounded in the inputs, nothing invented."""

from __future__ import annotations

import re

from screed_api.prep import coach, questions


def ctx(**overrides: object) -> questions.PrepContext:
    base: dict[str, object] = {
        "job_title": "Backend Engineer",
        "company_name": "Acme",
        "responsibilities": [
            "Design and maintain REST APIs",
            "Mentor junior engineers",
            "Work with stakeholders across product",
        ],
        "required": ["3+ years of Python"],
        "preferred": [],
        "skills": [
            {
                "skill": "Python",
                "status": "confirmed",
                "evidence": [{"kind": "experience", "id": "e1", "label": "Engineer at Northwind"}],
            },
            {"skill": "Kubernetes", "status": "unconfirmed", "evidence": []},
            {"skill": "Go", "status": "missing", "evidence": []},
        ],
        "experience": [
            {
                "id": "e1",
                "title": "Engineer",
                "company": "Northwind",
                "achievements": ["Cut API latency by 40%"],
            },
            {"id": "e2", "title": "Intern", "company": None, "achievements": []},
        ],
        "related_experience_ids": ["e1"],
    }
    base.update(overrides)
    return questions.PrepContext(**base)  # type: ignore[arg-type]


def test_rules_cover_every_category_with_reasons_and_evidence() -> None:
    drafts = questions.provider().generate(ctx())
    assert questions.provider().name == "rules"
    assert {d.category for d in drafts} == set(questions_categories())
    for d in drafts:
        assert d.text and d.competency and d.rationale and d.rule
    rules = {d.rule for d in drafts}
    assert {
        "technical:confirmed_skill",
        "technical:unconfirmed_skill",
        "technical:missing_skill",
        "situational:responsibility",
        "experience:achievement",
        "experience:role",
        "experience:motivation",
        "keyword:leadership",
        "keyword:stakeholder_communication",
    } <= rules


def questions_categories() -> tuple[str, ...]:
    from screed_api.models.prep import QUESTION_CATEGORIES

    return QUESTION_CATEGORIES


def test_questions_only_use_given_text() -> None:
    drafts = questions.provider().generate(ctx())
    allowed_skills = {"python", "kubernetes", "go"}
    for d in drafts:
        if d.category == "technical":
            assert d.competency.casefold() in allowed_skills
    confirmed = next(d for d in drafts if d.rule == "technical:confirmed_skill")
    assert "Engineer at Northwind" in confirmed.rationale
    achievement = next(d for d in drafts if d.rule == "experience:achievement")
    assert "Cut API latency by 40%" in achievement.text  # the user's own words, quoted
    # No question states a fact about the company.
    assert not any("Acme" in d.text for d in drafts)


def test_empty_listing_and_profile_still_give_core_questions() -> None:
    drafts = questions.provider().generate(
        ctx(responsibilities=[], required=[], skills=[], experience=[], related_experience_ids=[])
    )
    assert drafts and {d.rule.split(":")[0] for d in drafts} == {"core", "experience"}
    assert not any(d.category == "technical" for d in drafts)


def test_caps_and_dedup() -> None:
    many = [{"skill": f"Skill{i}", "status": "missing", "evidence": []} for i in range(20)]
    drafts = questions.provider().generate(ctx(skills=many))
    assert sum(d.category == "technical" for d in drafts) <= questions.MAX_PER_CATEGORY
    assert len({d.text for d in drafts}) == len(drafts)


def test_suggested_tasks_mention_gaps_without_judgement() -> None:
    suggested = questions.suggested_tasks(ctx(), has_interview=True)
    assert {priority for _, priority in suggested} == {"high", "normal"}
    tasks = [label for label, _ in suggested]
    assert "Prepare an honest answer about Kubernetes" in tasks
    assert "Prepare an honest answer about Go" in tasks
    assert any("interview time" in t for t in tasks)
    assert not any("Python" in t for t in tasks)


def test_star_feedback_never_invents_figures() -> None:
    notes = coach.star_feedback(
        {
            "situation": "The team had slow releases.",
            "task": "I had to speed them up.",
            "action": "We changed the pipeline.",
            "result": "Releases improved after that.",
        },
        links=0,
        focus_terms=["Python"],
    )
    by = {n["criterion"]: n for n in notes}
    assert by["structure"]["status"] == "good"
    assert by["ownership"]["status"] == "improve"
    assert by["outcome"]["status"] == "improve"
    assert by["evidence"]["status"] == "improve"
    assert all(n["source"] == "rules" for n in notes)
    assert not any(re.search(r"\d", n["message"]) for n in notes)


def test_star_feedback_recognises_user_figures_and_relevance() -> None:
    notes = coach.star_feedback(
        {
            "situation": "In 2023 our Python API timed out under load at month end.",
            "task": "I owned the fix for the billing endpoints.",
            "action": "I profiled the endpoints, I rewrote the slow queries in Python and I added"
            " caching, then I load-tested each change with the team before releasing it.",
            "result": "Timeouts dropped from 30 a day to 2.",
        },
        links=2,
        focus_terms=["Python", "Go"],
    )
    by = {n["criterion"]: n for n in notes}
    assert by["ownership"]["status"] == "good"
    assert by["outcome"]["status"] == "good"
    assert by["specificity"]["status"] == "good"
    assert by["relevance"]["status"] == "good" and "Python" in by["relevance"]["message"]


def test_response_feedback_and_improvement_areas() -> None:
    assert coach.response_feedback("Too short.", ["Python"])[0]["criterion"] == "structure"
    areas = coach.improvement_areas(
        [{"outcome": 1, "structure": 3}, {"outcome": 2, "bogus": 4}, {"structure": 9}]
    )
    assert [(a["criterion"], a["average"], a["rated"]) for a in areas] == [
        ("outcome", 1.5, 2),
        ("structure", 3.0, 1),
    ]
    assert coach.improvement_areas([]) == []
    assert [c["key"] for c in coach.RUBRIC] == list(coach.RUBRIC_KEYS)
    assert all(len(c["levels"]) == 4 for c in coach.RUBRIC)

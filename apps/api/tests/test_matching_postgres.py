"""PostgreSQL integration tests for saved jobs, match persistence and recommendations.

Jobs come from the synthetic fixture boards only.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from test_accounts_postgres import CRITERIA, Env
from test_search_api_postgres import ingest

from screed_api.matching.engine import DEFAULT_CONFIG
from screed_api.matching.service import profiles_due, recalculate
from screed_api.models import Job, JobMatch, PreferenceProfile, SavedJob
from screed_api.worker.tasks import TaskContext, matching

pytestmark = pytest.mark.postgres


@pytest.fixture()
def env(pg_session_factory: sessionmaker[Session]) -> Env:
    ingest(pg_session_factory, "fixture_board_a")
    ingest(pg_session_factory, "fixture_board_b")
    return Env(pg_session_factory)


def job_id(env: Env, title: str) -> str:
    with env.factory() as session:
        return str(session.scalar(select(Job.id).where(Job.title == title).limit(1)))


def create_profile(
    env: Env, headers: dict[str, str], criteria: dict[str, Any] | None = None, **extra: Any
) -> dict[str, Any]:
    response = env.client.post(
        "/v1/me/preferences", headers=headers, json={"criteria": criteria or CRITERIA, **extra}
    )
    assert response.status_code == 201, response.text
    return response.json()


def recalc(env: Env, headers: dict[str, str], profile_id: str) -> dict[str, Any]:
    response = env.client.post(f"/v1/me/preferences/{profile_id}/recalculate", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def recommendations(env: Env, headers: dict[str, str], **params: Any) -> dict[str, Any]:
    response = env.client.get("/v1/me/recommendations", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


# --- saved jobs ----------------------------------------------------------------------------


def test_save_is_idempotent_and_unsave_keeps_history(env: Env) -> None:
    headers = env.user("ada@example.com")
    target = job_id(env, "Data Analyst")
    first = env.client.put(f"/v1/me/saved-jobs/{target}", headers=headers)
    assert first.status_code == 200 and first.json()["job"]["id"] == target
    env.clock.advance(minutes=5)
    again = env.client.put(f"/v1/me/saved-jobs/{target}", headers=headers)
    assert again.json()["saved_at"] == first.json()["saved_at"]  # unchanged
    assert env.client.delete(f"/v1/me/saved-jobs/{target}", headers=headers).status_code == 204
    assert env.client.delete(f"/v1/me/saved-jobs/{target}", headers=headers).status_code == 204
    assert env.client.get(f"/v1/me/saved-jobs/{target}", headers=headers).status_code == 404
    assert env.client.get("/v1/me/saved-jobs", headers=headers).json()["items"] == []
    with env.factory() as session:
        row = session.scalar(select(SavedJob))
        assert row.unsaved_at is not None  # history preserved
    resaved = env.client.put(f"/v1/me/saved-jobs/{target}", headers=headers).json()
    assert resaved["saved_at"] > first.json()["saved_at"]
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(SavedJob)) == 1


def test_saved_job_uniqueness_is_enforced_by_the_database(env: Env) -> None:
    headers = env.user("ada@example.com")
    target = job_id(env, "Data Analyst")
    env.client.put(f"/v1/me/saved-jobs/{target}", headers=headers)
    with env.factory() as session, pytest.raises(IntegrityError):
        existing = session.scalar(select(SavedJob))
        session.add(
            SavedJob(user_id=existing.user_id, job_id=existing.job_id, saved_at=env.clock.value)
        )
        session.flush()


def test_saved_jobs_pagination_and_closed_jobs(env: Env) -> None:
    headers = env.user("ada@example.com")
    with env.factory() as session:
        ids = [str(i) for i in session.scalars(select(Job.id).order_by(Job.id))]
    for target in ids:
        env.clock.advance(seconds=1)
        assert env.client.put(f"/v1/me/saved-jobs/{target}", headers=headers).status_code == 200
    # A saved job that later closes stays in the list, with its status.
    with env.factory() as session, session.begin():
        session.execute(update(Job).where(Job.id == ids[0]).values(status="closed"))
    seen: list[str] = []
    cursor = None
    while True:
        params = {"limit": 3, **({"cursor": cursor} if cursor else {})}
        page = env.client.get("/v1/me/saved-jobs", headers=headers, params=params).json()
        seen += [item["job"]["id"] for item in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == list(reversed(ids))  # newest first, complete, no duplicates
    closed = env.client.get(f"/v1/me/saved-jobs/{ids[0]}", headers=headers).json()
    assert closed["job"]["status"] == "closed"
    bad = env.client.get("/v1/me/saved-jobs", headers=headers, params={"cursor": "garbage"})
    assert bad.status_code == 422


def test_saved_jobs_are_isolated_between_users(env: Env) -> None:
    ada = env.user("ada@example.com")
    bob = env.user("bob@example.com")
    target = job_id(env, "Data Analyst")
    env.client.put(f"/v1/me/saved-jobs/{target}", headers=ada)
    assert env.client.get("/v1/me/saved-jobs", headers=bob).json()["items"] == []
    assert env.client.get(f"/v1/me/saved-jobs/{target}", headers=bob).status_code == 404
    env.client.delete(f"/v1/me/saved-jobs/{target}", headers=bob)  # no effect on Ada
    assert env.client.get(f"/v1/me/saved-jobs/{target}", headers=ada).status_code == 200


def test_unknown_job_cannot_be_saved(env: Env) -> None:
    headers = env.user("ada@example.com")
    missing = "00000000-0000-0000-0000-000000000001"
    assert env.client.put(f"/v1/me/saved-jobs/{missing}", headers=headers).status_code == 404
    assert env.client.put("/v1/me/saved-jobs/not-a-uuid", headers=headers).status_code == 422


def test_synthetic_jobs_cannot_be_saved_or_listed_in_production(env: Env) -> None:
    headers = env.user("ada@example.com")
    target = job_id(env, "Data Analyst")
    env.client.put(f"/v1/me/saved-jobs/{target}", headers=headers)
    production = Env(env.factory, environment="production")
    prod_headers = production.user("bob@example.com")
    assert (
        production.client.put(f"/v1/me/saved-jobs/{target}", headers=prod_headers).status_code
        == 404
    )
    ada_in_prod = {"Authorization": headers["Authorization"]}
    assert production.client.get("/v1/me/saved-jobs", headers=ada_in_prod).json()["items"] == []


# --- matching -------------------------------------------------------------------------------


def test_recommendations_before_and_after_calculation(env: Env) -> None:
    headers = env.user("ada@example.com")
    profile = create_profile(env, headers)
    before = recommendations(env, headers)
    assert before["matching"]["status"] == "never_calculated" and before["items"] == []

    result = recalc(env, headers, profile["id"])
    assert result["mode"] == "full" and result["evaluated"] > 0 and result["stored"] > 0
    assert result["matching"]["status"] == "current"
    after = recommendations(env, headers)
    assert after["matching"]["model_version"] == DEFAULT_CONFIG.version
    scores = [item["score"] for item in after["items"]]
    assert scores == sorted(scores, reverse=True)
    top = after["items"][0]
    assert top["job"]["title"].startswith("Senior Backend Engineer")
    assert top["category"] in ("strong", "partial")
    assert top["matched"] and top["job"]["is_synthetic"] is True
    # Ineligible jobs are never stored: on-site jobs outside GB fail the
    # remote-only constraint.
    titles = {item["job"]["title"] for item in after["items"]}
    assert "Product Designer" not in titles
    assert all(item["score"] >= env.settings.match_min_stored_score for item in after["items"])


def test_recommendation_filters_sorting_and_pagination(env: Env) -> None:
    headers = env.user("ada@example.com")
    broad = {"titles": ["Engineer"], "job_functions": ["engineering", "data", "design"]}
    profile = create_profile(env, headers, broad)
    recalc(env, headers, profile["id"])
    full = recommendations(env, headers, limit=50)["items"]
    assert len(full) >= 3
    seen: list[str] = []
    cursor = None
    while True:
        params: dict[str, Any] = {"limit": 2}
        if cursor:
            params["cursor"] = cursor
        page = recommendations(env, headers, **params)
        seen += [item["job"]["id"] for item in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert seen == [item["job"]["id"] for item in full]
    recent = recommendations(env, headers, sort="recent", limit=50)["items"]
    assert sorted(i["job"]["id"] for i in recent) == sorted(seen)
    threshold = full[0]["score"]
    assert all(
        i["score"] >= threshold for i in recommendations(env, headers, min_score=threshold)["items"]
    )
    only = recommendations(env, headers, category=["partial"])["items"]
    assert all(i["category"] == "partial" for i in only)
    bad = env.client.get(
        "/v1/me/recommendations", headers=headers, params={"cursor": "x", "sort": "recent"}
    )
    assert bad.status_code == 422


def test_preference_change_makes_matches_stale_until_recalculated(env: Env) -> None:
    headers = env.user("ada@example.com")
    profile = create_profile(env, headers)
    recalc(env, headers, profile["id"])
    assert recommendations(env, headers)["items"]
    changed = env.client.put(
        f"/v1/me/preferences/{profile['id']}",
        headers=headers,
        json={
            "name": "Default",
            "criteria": {"titles": ["Data Analyst"], "job_functions": ["data"]},
        },
    )
    assert changed.json()["matching"]["status"] == "stale"
    stale = recommendations(env, headers)
    assert stale["matching"]["status"] == "stale"
    assert stale["items"] == []  # old scores are never presented as current
    recalc(env, headers, profile["id"])
    titles = {i["job"]["title"] for i in recommendations(env, headers)["items"]}
    assert "Data Analyst" in titles and not any("Backend" in t for t in titles)


def test_job_content_change_hides_the_outdated_match(env: Env) -> None:
    headers = env.user("ada@example.com")
    profile = create_profile(env, headers)
    recalc(env, headers, profile["id"])
    top = recommendations(env, headers)["items"][0]["job"]["id"]
    with env.factory() as session, session.begin():
        session.execute(update(Job).where(Job.id == top).values(content_changed_at=env.clock.value))
    assert top not in [i["job"]["id"] for i in recommendations(env, headers)["items"]]
    detail = env.client.get(f"/v1/me/matches/{top}", headers=headers).json()
    assert detail["stored"]["is_current"] is False


def test_closed_job_is_not_recommended(env: Env) -> None:
    headers = env.user("ada@example.com")
    profile = create_profile(env, headers)
    recalc(env, headers, profile["id"])
    top = recommendations(env, headers)["items"][0]["job"]["id"]
    with env.factory() as session, session.begin():
        session.execute(update(Job).where(Job.id == top).values(status="closed"))
    assert top not in [i["job"]["id"] for i in recommendations(env, headers)["items"]]


def test_match_detail_explains_live_evaluation(env: Env) -> None:
    headers = env.user("ada@example.com")
    profile = create_profile(env, headers)
    target = job_id(env, "Product Designer")
    detail = env.client.get(f"/v1/me/matches/{target}", headers=headers).json()
    assert detail["stored"] is None
    evaluation = detail["evaluation"]
    assert evaluation["category"] == "ineligible"
    assert evaluation["hard_constraints_failed"]
    assert evaluation["model_version"] == DEFAULT_CONFIG.version
    recalc(env, headers, profile["id"])
    backend = recommendations(env, headers)["items"][0]["job"]["id"]
    stored = env.client.get(
        f"/v1/me/matches/{backend}", headers=headers, params={"preference_id": profile["id"]}
    ).json()
    assert stored["stored"]["is_current"] is True
    assert stored["stored"]["score"] == stored["evaluation"]["score"]
    assert {b["dimension"] for b in stored["evaluation"]["breakdown"]} >= {"title", "skills"}


def test_matches_are_isolated_between_users(env: Env) -> None:
    ada = env.user("ada@example.com")
    bob = env.user("bob@example.com")
    profile = create_profile(env, ada)
    recalc(env, ada, profile["id"])
    assert env.client.get("/v1/me/recommendations", headers=bob).status_code == 404  # no profile
    foreign = env.client.get(
        "/v1/me/recommendations", headers=bob, params={"preference_id": profile["id"]}
    )
    assert foreign.status_code == 404
    target = recommendations(env, ada)["items"][0]["job"]["id"]
    detail = env.client.get(
        f"/v1/me/matches/{target}", headers=bob, params={"preference_id": profile["id"]}
    )
    assert detail.status_code == 404


def test_inactive_profile_has_no_recommendations_and_worker_clears_it(env: Env) -> None:
    headers = env.user("ada@example.com")
    profile = create_profile(env, headers)
    recalc(env, headers, profile["id"])
    env.client.post(f"/v1/me/preferences/{profile['id']}/deactivate", headers=headers)
    page = recommendations(env, headers)
    assert page["matching"]["status"] == "inactive" and page["items"] == []
    run_matching(env)
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(JobMatch)) == 0
    assert run_matching(env)["profiles"] == 0  # cleared profiles are not re-selected


def test_recalculation_is_rate_limited_per_user(pg_session_factory) -> None:
    ingest(pg_session_factory, "fixture_board_a")
    env = Env(pg_session_factory, match_recalculations_per_hour=1)
    headers = env.user("ada@example.com")
    profile = create_profile(env, headers)
    path = f"/v1/me/preferences/{profile['id']}/recalculate"
    assert env.client.post(path, headers=headers).status_code == 200
    limited = env.client.post(path, headers=headers)
    assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 60
    other = env.user("bob@example.com")
    other_profile = create_profile(env, other)
    assert (
        env.client.post(
            f"/v1/me/preferences/{other_profile['id']}/recalculate", headers=other
        ).status_code
        == 200
    )


# --- worker and incremental recalculation ---------------------------------------------------


def run_matching(env: Env) -> dict[str, Any]:
    ctx = TaskContext(
        session_factory=env.factory,
        settings=env.settings,
        registry=None,  # type: ignore[arg-type]
        now=env.clock,
        pipeline_factory=None,  # type: ignore[arg-type]
    )
    return matching(ctx, {})


def test_worker_calculates_due_profiles_then_runs_incrementally(env: Env) -> None:
    headers = env.user("ada@example.com")
    profile = create_profile(env, headers)
    first = run_matching(env)
    assert first["profiles"] == 1 and first["modes"] == {"full": 1}
    assert recommendations(env, headers)["matching"]["status"] == "current"
    stored_before = recommendations(env, headers)["items"]
    assert stored_before
    assert run_matching(env)["profiles"] == 0  # not due yet

    # One job changes materially; the next run is incremental and only
    # re-evaluates changed jobs.
    env.clock.advance(minutes=env.settings.match_refresh_interval_minutes + 1)
    target = stored_before[0]["job"]["id"]
    with env.factory() as session, session.begin():
        session.execute(
            update(Job)
            .where(Job.id == target)
            .values(content_changed_at=env.clock.value, quality_score=10)
        )
    second = run_matching(env)
    assert second["modes"] == {"incremental": 1}
    with env.factory() as session:
        evaluated_profile = session.get(PreferenceProfile, profile["id"])
        assert evaluated_profile.matches_computed_at == env.clock.value
        match = session.scalar(select(JobMatch).where(JobMatch.job_id == target))
        assert match.job_version == env.clock.value
        assert match.previous_score == stored_before[0]["score"]
        assert match.score < match.previous_score
        assert match.score_changed_at == env.clock.value
    ids = [i["job"]["id"] for i in recommendations(env, headers)["items"]]
    assert target in ids


def test_incremental_run_evaluates_only_changed_jobs(env: Env) -> None:
    headers = env.user("ada@example.com")
    profile_id = create_profile(env, headers)["id"]
    with env.factory() as session, session.begin():
        profile = session.get(PreferenceProfile, profile_id)
        full = recalculate(session, env.settings, profile, env.clock.value)
    env.clock.advance(hours=3)
    with env.factory() as session, session.begin():
        profile = session.get(PreferenceProfile, profile_id)
        nothing = recalculate(session, env.settings, profile, env.clock.value)
    assert full.mode == "full" and full.evaluated > 0
    assert (nothing.mode, nothing.evaluated) == ("incremental", 0)
    env.clock.advance(hours=25)  # freshness decays: a periodic full refresh
    with env.factory() as session, session.begin():
        profile = session.get(PreferenceProfile, profile_id)
        assert recalculate(session, env.settings, profile, env.clock.value).mode == "full"


def test_recalculation_is_idempotent(env: Env) -> None:
    headers = env.user("ada@example.com")
    profile = create_profile(env, headers)
    recalc(env, headers, profile["id"])
    with env.factory() as session:
        before = {
            (m.job_id, m.score, m.category, m.first_matched_at)
            for m in session.scalars(select(JobMatch))
        }
    env.clock.advance(minutes=1)
    recalc(env, headers, profile["id"])
    with env.factory() as session:
        rows = list(session.scalars(select(JobMatch)))
        after = {(m.job_id, m.score, m.category, m.first_matched_at) for m in rows}
        assert all(m.previous_score is None for m in rows)
    assert before == after


def test_concurrent_workers_never_take_the_same_profile(env: Env) -> None:
    headers = env.user("ada@example.com")
    create_profile(env, headers)
    with env.factory() as first, first.begin():
        taken = profiles_due(first, env.settings, env.clock.value, 10)
        assert len(taken) == 1
        with env.factory() as second, second.begin():
            assert profiles_due(second, env.settings, env.clock.value, 10) == []


def test_production_never_matches_synthetic_jobs(env: Env) -> None:
    production = Env(env.factory, environment="production")
    headers = production.user("ada@example.com")
    profile = create_profile(production, headers)
    result = recalc(production, headers, profile["id"])
    assert (result["evaluated"], result["stored"]) == (0, 0)
    target = job_id(env, "Data Analyst")
    assert production.client.get(f"/v1/me/matches/{target}", headers=headers).status_code == 404


def test_jobs_past_the_age_limit_are_no_candidates(env: Env) -> None:
    headers = env.user("ada@example.com")
    profile = create_profile(env, headers)
    env.clock.advance(days=40)
    headers = {"Authorization": f"Bearer {env.login('ada@example.com').json()['access_token']}"}
    result = recalc(env, headers, profile["id"])
    assert result["evaluated"] == 0


def test_job_matches_cascade_with_profile_deletion(env: Env) -> None:
    headers = env.user("ada@example.com")
    profile = create_profile(env, headers)
    recalc(env, headers, profile["id"])
    env.client.delete(f"/v1/me/preferences/{profile['id']}", headers=headers)
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(JobMatch)) == 0
    assert env.client.get("/v1/me/recommendations", headers=headers).status_code == 404


def test_jobs_with_saves_cannot_be_deleted_silently(env: Env) -> None:
    headers = env.user("ada@example.com")
    target = job_id(env, "Data Analyst")
    env.client.put(f"/v1/me/saved-jobs/{target}", headers=headers)
    with env.factory() as session, pytest.raises(IntegrityError):
        session.execute(Job.__table__.delete().where(Job.id == target))
        session.flush()


def test_content_changed_at_is_stable_when_ingestion_sees_unchanged_jobs(env: Env) -> None:
    with env.factory() as session:
        before = dict(session.execute(select(Job.id, Job.content_changed_at)).all())
    ingest(env.factory, "fixture_board_a", at=env.clock.value + timedelta(hours=1))
    with env.factory() as session:
        after = dict(session.execute(select(Job.id, Job.content_changed_at)).all())
    assert before == after


def test_the_education_an_advert_asks_for_stands_beside_the_score(env: Env) -> None:
    headers = env.user("ada@example.com")
    create_profile(env, headers)
    with env.factory() as session, session.begin():
        job = session.scalars(select(Job).where(Job.status == "open").limit(1)).one()
        target = job.id
        job.required_qualifications = ["B.Sc in Computer Science", "Two years of experience"]

    def shown() -> tuple[int, Any]:
        found = env.client.get(f"/v1/me/matches/{target}", headers=headers).json()
        return found["evaluation"]["score"], found["education"]

    score, fit = shown()
    assert fit["status"] == "unknown" and fit["quote"] == "B.Sc in Computer Science"
    school = {"institution": "Yaba College", "qualification": "HND Computer Science"}
    assert (
        env.client.post("/v1/me/profile/education", headers=headers, json=school).status_code == 201
    )
    assert (shown()[0], shown()[1]["status"]) == (score, "not_met")
    school = {"institution": "Unilag", "qualification": "MSc Computer Science"}
    env.client.post("/v1/me/profile/education", headers=headers, json=school)
    assert (shown()[0], shown()[1]["status"]) == (score, "met")
    with env.factory() as session, session.begin():
        session.get_one(Job, target).required_qualifications = ["Degree preferred"]
    assert shown() == (score, None)

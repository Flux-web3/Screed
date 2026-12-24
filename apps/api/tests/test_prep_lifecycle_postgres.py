"""Preparing for one role: the fit with the user's own record, research with its source,
points and questions to keep, and what happens when the listing is missing or changes.

Jobs come from the fixture boards; nothing calls an external service.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select, text, update
from test_prep_postgres import ME, PREP, PrepEnv, env

from screed_api.models import Job, PrepEvent

pytestmark = pytest.mark.postgres
__all__ = ["env"]


def ok(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json()


def note(env: PrepEnv, headers: Any, plan: Any, **body: Any) -> Any:
    return env.client.post(f"{PREP}/plans/{plan['id']}/notes", headers=headers, json=body)


def reload(env: PrepEnv, headers: Any, plan: Any) -> Any:
    return ok(env.client.get(f"{PREP}/plans/{plan['id']}", headers=headers))


def test_the_fit_shows_only_what_the_profile_supports(env: PrepEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    job = env.job_with_skills()
    skill = job.skills[0]
    empty = env.plan(ada, job_id=str(job.id))["fit"]
    assert empty["document"] is None and empty["strengths"] == 0
    assert not any(i["category"] == "supported" for i in empty["items"])
    ok(env.client.post(f"{ME}/profile/skills", headers=ada, json={"name": skill}), 201)
    env.add_role(ada, title="Engineer", company="Northwind", description=f"Daily {skill} work")
    plan = env.plan(ada, job_id=str(env.job_with_skills().id))
    fit = plan["fit"]
    by_text = {i["text"].casefold(): i for i in fit["items"] if i["group"] == "skills"}
    assert by_text[skill.casefold()]["category"] == "supported"
    others = [i for name, i in by_text.items() if name != skill.casefold()]
    assert others and all(i["category"] != "supported" for i in others)
    assert fit["strengths"] >= 1 and fit["gaps"] >= 1 and fit["note"]
    # Someone else's record changes nothing for Bob.
    assert env.plan(bob, job_id=str(job.id))["fit"]["strengths"] == 0


def test_points_to_make_rest_on_the_users_own_words(env: PrepEnv) -> None:
    ada = env.user("ada@example.com")
    job = env.job_with_skills()
    before = env.plan(ada, job_id=str(job.id))
    assert not [s for s in before["suggestions"] if s["kind"] == "talking_point"]
    skill = job.skills[0]
    ok(env.client.post(f"{ME}/profile/skills", headers=ada, json={"name": skill}), 201)
    env.add_role(
        ada, title="Engineer", company="Northwind", achievements=[f"Cut costs 12% with {skill}"]
    )
    after = reload(env, ada, before)
    points = [s for s in after["suggestions"] if s["kind"] == "talking_point"]
    assert points and all(p["evidence"] for p in points)
    assert any("Northwind" in p["text"] for p in points)
    asks = [s for s in after["suggestions"] if s["kind"] == "ask"]
    assert asks and any(not a["evidence"] for a in asks)  # general ones say so


def test_a_kept_suggestion_keeps_its_evidence_until_it_is_rewritten(env: PrepEnv) -> None:
    ada = env.user("ada@example.com")
    plan = env.plan(ada, job_id=str(env.job_with_skills().id))
    offered = next(s for s in plan["suggestions"] if s["kind"] == "ask")
    kept = ok(note(env, ada, plan, kind="ask", text=offered["text"]), 201)
    assert kept["source"] == "rules" and kept["evidence"] == offered["evidence"]
    twice = ok(note(env, ada, plan, kind="ask", text=offered["text"]), 201)
    assert twice["id"] == kept["id"]
    now = reload(env, ada, plan)
    assert [n["id"] for n in now["entries"]] == [kept["id"]]
    assert offered["text"] not in [s["text"] for s in now["suggestions"]]
    path = f"{PREP}/plans/{plan['id']}/notes/{kept['id']}"
    changed = ok(env.client.patch(path, headers=ada, json={"text": "What is the budget?"}))
    assert changed["source"] == "user" and changed["evidence"] == []
    assert env.client.patch(path, headers=ada, json={"text": None}).status_code == 422
    # A client cannot claim that its own text came from the rules.
    assert note(env, ada, plan, kind="ask", text="x", source="rules").status_code == 422


def test_research_names_its_source_and_day(env: PrepEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    plan = env.plan(ada, job_id=str(env.job_with_skills().id))
    fact = {"kind": "research", "text": "They opened an office in Accra"}
    bare = note(env, ada, plan, **fact)
    assert bare.status_code == 409 or bare.status_code == 422
    assert bare.json()["code"] == "source_required"
    assert note(env, ada, plan, **fact, source_url="javascript:alert(1)").status_code == 422
    future = (env.clock() + timedelta(days=3)).date().isoformat()
    assert note(env, ada, plan, **fact, source_name="News", found_on=future).status_code >= 400
    kept = ok(note(env, ada, plan, **fact, source_url="https://news.example/a"), 201)
    assert kept["found_on"] == env.clock().date().isoformat() and kept["source"] == "user"
    path = f"{PREP}/plans/{plan['id']}/notes/{kept['id']}"
    cleared = env.client.patch(path, headers=ada, json={"source_url": None})
    assert cleared.json()["code"] == "source_required"
    assert reload(env, ada, plan)["entries"][0]["source_url"] == "https://news.example/a"
    for call in (env.client.patch, env.client.delete):
        more = {"json": {"text": "x"}} if call == env.client.patch else {}
        assert call(path, headers=bob, **more).status_code == 404
    assert note(env, bob, plan, **fact, source_name="News").status_code == 404
    assert "office in Accra" in env.client.get("/v1/me/export", headers=ada).text
    with env.factory() as session:  # the audit trail names fields, never the text
        assert "Accra" not in str(session.scalars(select(PrepEvent.fields)).all())
    assert env.client.delete(path, headers=ada).status_code == 204
    env.client.delete(f"{PREP}/plans/{plan['id']}", headers=ada)
    with env.factory() as session:
        assert session.scalar(text("SELECT count(*) FROM prep_notes")) == 0


def test_tasks_have_a_priority_the_user_can_change(env: PrepEnv) -> None:
    ada = env.user("ada@example.com")
    plan = env.plan(ada, job_id=str(env.job_with_skills().id))
    assert {t["priority"] for t in plan["tasks"]} == {"high", "normal"}
    path = f"{PREP}/plans/{plan['id']}/tasks"
    mine = ok(env.client.post(path, headers=ada, json={"label": "Iron", "priority": "low"}), 201)
    assert mine["priority"] == "low"
    raised = env.client.patch(f"{path}/{mine['id']}", headers=ada, json={"priority": "high"})
    assert ok(raised)["priority"] == "high"
    wrong = env.client.patch(f"{path}/{mine['id']}", headers=ada, json={"priority": "urgent"})
    assert wrong.status_code == 422


def test_without_a_description_the_user_is_asked_for_one(env: PrepEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada)
    plan = env.plan(ada, application_id=app["id"])
    assert plan["listing"]["state"] == "missing"
    assert plan["fit"]["items"] == []  # nothing is made up
    assert any("Add the job description" in t["label"] for t in plan["tasks"])
    vacancy = f"/v1/me/applications/{app['id']}/vacancy"
    ok(env.client.patch(vacancy, headers=ada, json={"requirements": ["5 years of welding"]}))
    changed = reload(env, ada, plan)
    assert changed["listing"]["state"] == "changed"
    fresh = ok(env.client.post(f"{PREP}/plans/{plan['id']}/refresh", headers=ada))
    assert fresh["listing"]["state"] == "current"
    assert "5 years of welding" in [i["text"] for i in fresh["fit"]["items"]]


def test_an_old_closed_or_changed_listing_is_pointed_out(env: PrepEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    job = env.job_with_skills()
    plan = env.plan(ada, job_id=str(job.id))
    assert plan["listing"]["state"] == "current"

    def change(**values: Any) -> None:
        with env.factory() as session, session.begin():
            session.execute(update(Job).where(Job.id == job.id).values(**values))

    with env.factory() as session, session.begin():
        session.execute(
            text(
                "UPDATE prep_plans SET requirements = requirements || "
                "jsonb_build_object('captured_at', cast(:at as text))"
            ),
            {"at": (env.clock() - timedelta(days=31)).isoformat()},
        )
    assert reload(env, ada, plan)["listing"]["state"] == "old"
    confirm = f"{PREP}/plans/{plan['id']}/confirm-listing"
    assert env.client.post(confirm, headers=bob).status_code == 404
    assert ok(env.client.post(confirm, headers=ada))["listing"]["state"] == "current"
    change(responsibilities=["Something else entirely"])
    assert reload(env, ada, plan)["listing"]["state"] == "changed"
    updated = ok(env.client.post(f"{PREP}/plans/{plan['id']}/refresh", headers=ada))
    assert updated["requirements"]["responsibilities"] == ["Something else entirely"]
    change(status="closed", closed_reason="expired", closed_at=env.clock())
    assert reload(env, ada, plan)["listing"]["state"] == "closed"

"""Interview preparation: plans from jobs, applications and interviews; the
question bank and its evidence; STAR answers and job-specific versions;
practice sessions; reminders; the /prep bot command; isolation; export and
deletion. Jobs come from the fixture boards; nothing calls an external service.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker
from test_accounts_postgres import PASSWORD
from test_applications_postgres import AppEnv
from test_search_api_postgres import ingest

from screed_api.models import (
    Job,
    PracticeResponse,
    PracticeSession,
    PrepEvent,
    PrepPlan,
    PrepQuestion,
    PrepTask,
    StarAnswer,
)

pytestmark = pytest.mark.postgres

ME = "/v1/me"
PREP = "/v1/me/prep"


class PrepEnv(AppEnv):
    def job_with_skills(self) -> Job:
        with self.factory() as session:
            job = session.scalars(
                select(Job)
                .where(Job.status != "closed", func.jsonb_array_length(Job.skills) >= 2)
                .order_by(Job.id)
            ).first()
            assert job is not None
            session.expunge(job)
            return job

    def plan(self, headers: dict[str, str], **body: Any) -> dict[str, Any]:
        response = self.client.post(f"{PREP}/plans", headers=headers, json=body)
        assert response.status_code == 201, response.text
        return response.json()

    def count(self, model: Any) -> int:
        with self.factory() as session:
            return session.scalar(select(func.count()).select_from(model)) or 0

    def add_role(self, headers: dict[str, str], **data: Any) -> dict[str, Any]:
        response = self.client.post(f"{ME}/profile/experience", headers=headers, json=data)
        assert response.status_code == 201, response.text
        return response.json()


@pytest.fixture()
def env(pg_session_factory: sessionmaker[Session]) -> PrepEnv:
    ingest(pg_session_factory, "fixture_board_a")
    ingest(pg_session_factory, "fixture_board_b")
    return PrepEnv(pg_session_factory, application_reminders_enabled=True)


def by_rule(plan: dict[str, Any], prefix: str) -> list[dict[str, Any]]:
    return [q for q in plan["questions"] if (q["rule"] or "").startswith(prefix)]


# --- plans and questions ---------------------------------------------------------------------


def test_plan_from_a_job_before_applying_snapshots_requirements(env: PrepEnv) -> None:
    ada = env.user("ada@example.com")
    job = env.job_with_skills()
    plan = env.plan(ada, job_id=str(job.id))
    assert plan["job_id"] == str(job.id) and plan["application_id"] is None
    assert plan["job_title"] == job.title and plan["status"] == "active"
    assert plan["requirements"]["skills"] == job.skills[:30]
    assert plan["requirements"]["responsibilities"] == (job.responsibilities or [])[:20]
    assert plan["profile_version"] >= 1
    assert plan["generator"] == "prep-rules-1" and "not by AI" in plan["generator_note"]
    # Every category is represented and every question explains itself.
    assert {q["category"] for q in plan["questions"]} >= {
        "behavioural",
        "technical",
        "situational",
        "collaboration",
        "experience",
    }
    for q in plan["questions"]:
        assert q["source"] == "rules" and q["rationale"] and q["competency"]
    # An empty profile: every listed skill is missing, never assumed.
    assert {s["status"] for s in plan["skills"]} == {"missing"}
    technical = by_rule(plan, "technical:")
    assert {q["rule"] for q in technical} == {"technical:missing_skill"}
    assert all("not a judgement" in q["rationale"] for q in technical)
    assert {q["competency"] for q in technical} <= set(job.skills)
    # Suggested checklist with progress.
    assert plan["progress"]["tasks_total"] == len(plan["tasks"]) >= 5
    assert plan["progress"]["tasks_done"] == 0
    assert all(t["source"] == "suggested" for t in plan["tasks"])


def test_questions_are_grounded_in_confirmed_skills_and_documented_experience(
    env: PrepEnv,
) -> None:
    ada = env.user("ada@example.com")
    job = env.job_with_skills()
    first, second = job.skills[0], job.skills[1]
    role = env.add_role(
        ada,
        title=job.title,
        company="Northwind Labs",
        achievements=[f"Rebuilt the billing service using {first}"],
    )
    env.client.post(f"{ME}/profile/skills", headers=ada, json={"name": first})
    plan = env.plan(ada, job_id=str(job.id))
    status = {s["skill"].casefold(): s["status"] for s in plan["skills"]}
    assert status[first.casefold()] == "confirmed"
    assert status[second.casefold()] == "missing"
    [confirmed] = by_rule(plan, "technical:confirmed_skill")
    assert first in confirmed["text"]
    kinds = {e["kind"] for e in confirmed["evidence"]}
    assert kinds == {"job_skill", "experience"}
    assert any(e.get("id") == role["id"] for e in confirmed["evidence"])
    [achievement] = by_rule(plan, "experience:achievement")
    assert f"Rebuilt the billing service using {first}" in achievement["text"]
    assert achievement["evidence"][0]["id"] == role["id"]
    assert [r["id"] for r in plan["related_experience"]] == [role["id"]]
    # Nothing in a question names a skill that is neither listed nor in the profile.
    listed = {s.casefold() for s in job.skills}
    for q in by_rule(plan, "technical:"):
        assert q["competency"].casefold() in listed


def test_plan_from_an_application_links_interview_and_materials(env: PrepEnv) -> None:
    ada = env.user("ada@example.com")
    job = env.job_with_skills()
    app = env.create(ada, job_id=str(job.id)).json()
    when = env.clock() + timedelta(days=4)
    detail = env.client.post(
        f"{ME}/applications/{app['id']}/interviews",
        headers=ada,
        json={"scheduled_at": when.isoformat(), "kind": "video"},
    ).json()
    interview_id = detail["interviews"][0]["id"]
    plan = env.plan(ada, application_id=app["id"])
    assert plan["application_id"] == app["id"] and plan["job_id"] == str(job.id)
    assert plan["interview"]["id"] == interview_id
    assert any("interview time" in t["label"] for t in plan["tasks"])
    listed = env.client.get(f"{PREP}/plans", headers=ada, params={"application_id": app["id"]})
    assert [p["id"] for p in listed.json()] == [plan["id"]]
    overview = env.client.get(PREP, headers=ada).json()
    [upcoming] = overview["upcoming"]
    assert upcoming["interview_id"] == interview_id and upcoming["plan_id"] == plan["id"]
    assert upcoming["progress"]["tasks_total"] == len(plan["tasks"])
    # A manual application (no listing) can be prepared for too, from the interview.
    manual = env.manual(ada, company="Acme", title="Analyst")
    iv = env.client.post(
        f"{ME}/applications/{manual['id']}/interviews",
        headers=ada,
        json={"scheduled_at": (when + timedelta(days=1)).isoformat()},
    ).json()["interviews"][0]
    from_interview = env.plan(ada, interview_id=iv["id"])
    assert from_interview["job_id"] is None and from_interview["job_title"] == "Analyst"
    assert from_interview["requirements"]["skills"] == []
    assert by_rule(from_interview, "technical:") == []


def test_checklist_notes_archive_refresh_and_validation(env: PrepEnv) -> None:
    ada = env.user("ada@example.com")
    job = env.job_with_skills()
    plan = env.plan(ada, job_id=str(job.id))
    pid = plan["id"]
    task = plan["tasks"][0]
    ticked = env.client.patch(
        f"{PREP}/plans/{pid}/tasks/{task['id']}", headers=ada, json={"done": True}
    )
    assert ticked.json()["done"] is True
    added = env.client.post(
        f"{PREP}/plans/{pid}/tasks", headers=ada, json={"label": "Research the team"}
    )
    assert added.status_code == 201 and added.json()["source"] == "user"
    assert (
        env.client.post(f"{PREP}/plans/{pid}/tasks", headers=ada, json={"label": ""}).status_code
        == 422
    )
    notes = env.client.patch(f"{PREP}/plans/{pid}", headers=ada, json={"notes": "Private note"})
    detail = notes.json()
    assert detail["notes"] == "Private note"
    assert detail["progress"]["tasks_done"] == 1
    assert detail["progress"]["tasks_total"] == len(plan["tasks"]) + 1
    # A user question, an answer link, then a refresh keeps both.
    own = env.client.post(
        f"{PREP}/plans/{pid}/questions",
        headers=ada,
        json={"category": "behavioural", "text": "What motivates you on hard days?"},
    ).json()
    assert own["source"] == "user" and own["rationale"] == "Added by you."
    env.add_role(ada, title=job.title, achievements=["Shipped the mobile release"])
    refreshed = env.client.post(f"{PREP}/plans/{pid}/refresh", headers=ada).json()
    assert own["id"] in [q["id"] for q in refreshed["questions"]]
    assert by_rule(refreshed, "experience:achievement")
    assert refreshed["profile_version"] > plan["profile_version"]
    archived = env.client.patch(f"{PREP}/plans/{pid}", headers=ada, json={"status": "archived"})
    assert archived.json()["status"] == "archived"
    assert env.client.get(PREP, headers=ada).json()["plans"] == []
    assert (
        len(env.client.get(f"{PREP}/plans", headers=ada, params={"include_archived": True}).json())
        == 1
    )
    # Validation and a missing target.
    missing = env.client.post(f"{PREP}/plans", headers=ada, json={})
    assert missing.status_code == 422 and missing.json()["code"] == "target_required"
    unknown = env.client.post(
        f"{PREP}/plans", headers=ada, json={"job_id": "00000000-0000-4000-8000-000000000000"}
    )
    assert unknown.status_code == 404
    assert env.client.post(f"{PREP}/plans", headers=ada, json={"extra": 1}).status_code == 422


# --- STAR answers ----------------------------------------------------------------------------


def test_star_answers_drafts_links_feedback_reuse_and_versions(env: PrepEnv) -> None:
    ada = env.user("ada@example.com")
    job = env.job_with_skills()
    role = env.add_role(ada, title="Engineer", company="Northwind")
    skill = env.client.post(
        f"{ME}/profile/skills", headers=ada, json={"name": job.skills[0]}
    ).json()
    # A draft with only a title is accepted, and coaching says what is missing.
    draft = env.client.post(f"{PREP}/answers", headers=ada, json={"title": "Billing rebuild"})
    assert draft.status_code == 201
    body = draft.json()
    structure = next(n for n in body["feedback"] if n["criterion"] == "structure")
    assert structure["status"] == "improve" and "situation" in structure["message"]
    assert all(n["source"] == "rules" for n in body["feedback"])
    # Fill it in, with "we"-heavy action and no figures.
    full = env.client.patch(
        f"{PREP}/answers/{body['id']}",
        headers=ada,
        json={
            "situation": "Our billing service failed every month end and customers complained.",
            "task": "I was asked to make month end reliable within one quarter.",
            "action": "We discussed options and we rebuilt the jobs and we tested them together.",
            "result": "Month end ran without incidents and support tickets dropped.",
            "links": [
                {"kind": "experience", "id": role["id"]},
                {"kind": "skill", "id": skill["id"]},
            ],
            "competencies": ["Ownership"],
        },
    ).json()
    notes = {n["criterion"]: n for n in full["feedback"]}
    assert notes["structure"]["status"] == "good"
    assert notes["ownership"]["status"] == "improve"
    assert notes["outcome"]["status"] == "improve" and "leave it out" in notes["outcome"]["message"]
    assert notes["evidence"]["status"] == "good"
    assert [link["label"] for link in full["links"]] == ["Engineer at Northwind", skill["name"]]
    # Coaching never adds numbers the user did not write.
    assert not any(
        ch.isdigit()
        for n in full["feedback"]
        for ch in n["message"]
        if n["criterion"] != "evidence"
    )
    # Links must point at the user's own records.
    bad = env.client.patch(
        f"{PREP}/answers/{body['id']}",
        headers=ada,
        json={"links": [{"kind": "experience", "id": "00000000-0000-4000-8000-000000000000"}]},
    )
    assert bad.status_code == 422 and bad.json()["code"] == "bad_link"
    # Reuse across plans and a job-specific version.
    plan_a = env.plan(ada, job_id=str(job.id))
    other = env.jobs(5)[-1]
    plan_b = env.plan(ada, job_id=str(other))
    q_a, q_b = plan_a["questions"][0], plan_b["questions"][0]
    for q in (q_a, q_b):
        linked = env.client.put(
            f"{PREP}/questions/{q['id']}/answer", headers=ada, json={"answer_id": body["id"]}
        )
        assert linked.json()["answer_id"] == body["id"]
    assert (
        env.client.get(f"{PREP}/plans/{plan_a['id']}", headers=ada).json()["progress"]["answered"]
        == 1
    )
    version = env.client.post(
        f"{PREP}/answers/{body['id']}/adapt", headers=ada, params={"plan_id": plan_a["id"]}
    ).json()
    assert version["base_answer_id"] == body["id"] and version["plan_id"] == plan_a["id"]
    assert version["action"] == full["action"] and version["links"] == full["links"]
    relevance = next(n for n in version["feedback"] if n["criterion"] == "relevance")
    assert relevance["status"] in ("good", "improve")
    scoped = env.client.get(f"{PREP}/answers", headers=ada, params={"plan_id": plan_b["id"]}).json()
    assert [a["id"] for a in scoped] == [body["id"]]  # B sees the library answer, not A's version


# --- practice --------------------------------------------------------------------------------


def test_practice_session_progression_feedback_and_history(env: PrepEnv) -> None:
    ada = env.user("ada@example.com")
    job = env.job_with_skills()
    plan = env.plan(ada, job_id=str(job.id))
    started = env.client.post(
        f"{PREP}/practice", headers=ada, json={"plan_id": plan["id"], "count": 5}
    )
    assert started.status_code == 201
    session = started.json()
    assert session["status"] == "in_progress" and session["total"] == 5
    assert len({r["category"] for r in session["responses"]}) >= 4  # mixed covers categories
    assert [c["key"] for c in session["rubric"]] == [
        "relevance",
        "structure",
        "specificity",
        "ownership",
        "outcome",
    ]
    sid = session["id"]
    short = env.client.put(
        f"{PREP}/practice/{sid}/responses/0", headers=ada, json={"response": "I did it."}
    ).json()
    assert short["responses"][0]["feedback"][0]["criterion"] == "structure"
    long_answer = (
        "In my last role our deploys failed weekly. I owned the fix: I wrote a checklist, "
        "I added automated tests to the pipeline and I trained two colleagues. As a result "
        "failed deploys fell from four a month to none in the next quarter, and I learned to "
        "measure before changing things."
    )
    saved = env.client.put(
        f"{PREP}/practice/{sid}/responses/1",
        headers=ada,
        json={"response": long_answer, "self_scores": {"structure": 3, "outcome": 2}},
    ).json()
    response = saved["responses"][1]
    assert response["self_scores"] == {"structure": 3, "outcome": 2}
    assert {n["criterion"] for n in response["feedback"]} >= {"ownership", "outcome"}
    assert saved["answered"] == 2
    bad = env.client.put(
        f"{PREP}/practice/{sid}/responses/1", headers=ada, json={"self_scores": {"charisma": 4}}
    )
    assert bad.status_code == 422
    assert (
        env.client.put(
            f"{PREP}/practice/{sid}/responses/1", headers=ada, json={"self_scores": {"outcome": 5}}
        ).status_code
        == 422
    )
    assert (
        env.client.put(
            f"{PREP}/practice/{sid}/responses/9", headers=ada, json={"response": "x"}
        ).status_code
        == 404
    )
    done = env.client.post(f"{PREP}/practice/{sid}/complete", headers=ada).json()
    assert done["status"] == "completed" and done["completed_at"]
    areas = done["summary"]["self_assessment"]
    assert [a["criterion"] for a in areas] == ["outcome", "structure"]  # lowest self-rating first
    history = env.client.get(f"{PREP}/practice", headers=ada).json()
    assert [h["id"] for h in history] == [sid] and history[0]["answered"] == 2
    # A single category, and a general session without a plan.
    technical = env.client.post(
        f"{PREP}/practice", headers=ada, json={"plan_id": plan["id"], "category": "technical"}
    ).json()
    assert {r["category"] for r in technical["responses"]} == {"technical"}
    general = env.client.post(f"{PREP}/practice", headers=ada, json={}).json()
    assert general["title"] == "General practice" and general["total"] >= 1
    # Deleting the plan keeps practice history (snapshots).
    env.client.delete(f"{PREP}/plans/{plan['id']}", headers=ada)
    kept = env.client.get(f"{PREP}/practice/{sid}", headers=ada).json()
    assert kept["plan_id"] is None and kept["responses"][1]["response"] == long_answer


# --- reminders and Telegram ------------------------------------------------------------------


def test_interview_reminder_carries_prep_progress_only(env: PrepEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada, company="Acme", title="Engineer")
    soon = env.clock() + timedelta(hours=3)
    iv = env.client.post(
        f"{ME}/applications/{app['id']}/interviews",
        headers=ada,
        json={"scheduled_at": soon.isoformat(), "kind": "video"},
    ).json()["interviews"][0]
    plan = env.plan(ada, interview_id=iv["id"])
    env.client.patch(f"{PREP}/plans/{plan['id']}", headers=ada, json={"notes": "SECRET NOTE"})
    env.client.patch(
        f"{PREP}/plans/{plan['id']}/tasks/{plan['tasks'][0]['id']}",
        headers=ada,
        json={"done": True},
    )
    result = env.deliver_reminders()
    assert result.sent == 1
    text = env.telegram.texts(1001)[-1]
    assert "Interview reminder" in text
    assert f"Preparation: 1 of {len(plan['tasks'])} checklist tasks done" in text
    assert f"start=prep_{plan['id']}" in str(env.telegram.sent[-1]["reply_markup"])
    assert "SECRET NOTE" not in text


def test_bot_prep_command_lists_plans_without_private_content(env: PrepEnv) -> None:
    ada = env.linked_user()
    env.message("/prep")
    assert "No preparation plans yet" in env.telegram.texts(1001)[-1]
    app = env.manual(ada, company="Acme", title="Platform Engineer")
    iv = env.client.post(
        f"{ME}/applications/{app['id']}/interviews",
        headers=ada,
        json={"scheduled_at": (env.clock() + timedelta(days=2)).isoformat()},
    ).json()["interviews"][0]
    plan = env.plan(ada, interview_id=iv["id"])
    env.client.patch(f"{PREP}/plans/{plan['id']}", headers=ada, json={"notes": "SECRET NOTE"})
    env.client.post(
        f"{PREP}/answers", headers=ada, json={"title": "Answer", "action": "SECRET ANSWER TEXT"}
    )
    env.message("/prep")
    text = env.telegram.texts(1001)[-1]
    assert "Upcoming interviews" in text and "Platform Engineer" in text
    assert f"0/{len(plan['tasks'])} tasks" in text
    assert "SECRET" not in text
    for q in plan["questions"]:
        assert q["text"][:40] not in text
    markup = str(env.telegram.sent[-1]["reply_markup"])
    assert f"/miniapp?start=prep_{plan['id']}" in markup and "web_app" in markup
    env.message("/prep", tg=2002)  # unlinked chat: nothing about the plans
    assert "Platform Engineer" not in env.telegram.texts(2002)[-1]


# --- isolation, export, deletion -------------------------------------------------------------


def test_users_cannot_reach_each_others_preparation(env: PrepEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    job = env.job_with_skills()
    plan = env.plan(ada, job_id=str(job.id))
    answer = env.client.post(f"{PREP}/answers", headers=ada, json={"title": "Mine"}).json()
    session = env.client.post(f"{PREP}/practice", headers=ada, json={"plan_id": plan["id"]}).json()
    pid, task, question = plan["id"], plan["tasks"][0]["id"], plan["questions"][0]["id"]
    for method, path, body in [
        ("GET", f"{PREP}/plans/{pid}", None),
        ("PATCH", f"{PREP}/plans/{pid}", {"notes": "x"}),
        ("DELETE", f"{PREP}/plans/{pid}", None),
        ("POST", f"{PREP}/plans/{pid}/refresh", None),
        ("POST", f"{PREP}/plans/{pid}/tasks", {"label": "x"}),
        ("PATCH", f"{PREP}/plans/{pid}/tasks/{task}", {"done": True}),
        (
            "POST",
            f"{PREP}/plans/{pid}/questions",
            {"category": "behavioural", "text": "Why us now?"},
        ),
        ("DELETE", f"{PREP}/questions/{question}", None),
        ("PUT", f"{PREP}/questions/{question}/answer", {"answer_id": None}),
        ("GET", f"{PREP}/answers/{answer['id']}", None),
        ("PATCH", f"{PREP}/answers/{answer['id']}", {"title": "x"}),
        ("DELETE", f"{PREP}/answers/{answer['id']}", None),
        ("POST", f"{PREP}/practice", {"plan_id": pid}),
        ("GET", f"{PREP}/practice/{session['id']}", None),
        ("PUT", f"{PREP}/practice/{session['id']}/responses/0", {"response": "x"}),
    ]:
        response = env.client.request(method, path, headers=bob, json=body)
        assert response.status_code == 404, (method, path, response.status_code)
    # Bob cannot link Ada's answer into his own plan, nor prepare from her application.
    bob_plan = env.plan(bob, job_id=str(job.id))
    stolen = env.client.put(
        f"{PREP}/questions/{bob_plan['questions'][0]['id']}/answer",
        headers=bob,
        json={"answer_id": answer["id"]},
    )
    assert stolen.status_code == 404
    ada_app = env.manual(ada)
    assert (
        env.client.post(
            f"{PREP}/plans", headers=bob, json={"application_id": ada_app["id"]}
        ).status_code
        == 404
    )
    assert env.client.get(PREP, headers=bob).json()["answers"] == 0
    assert env.client.get(PREP).status_code == 401


def test_export_audit_and_account_deletion(env: PrepEnv) -> None:
    ada = env.user("ada@example.com")
    job = env.job_with_skills()
    plan = env.plan(ada, job_id=str(job.id))
    env.client.patch(f"{PREP}/plans/{plan['id']}", headers=ada, json={"notes": "Private plan note"})
    env.client.post(
        f"{PREP}/answers", headers=ada, json={"title": "T", "action": "Private answer text"}
    )
    session = env.client.post(f"{PREP}/practice", headers=ada, json={"plan_id": plan["id"]}).json()
    env.client.put(
        f"{PREP}/practice/{session['id']}/responses/0",
        headers=ada,
        json={"response": "Private response"},
    )
    exported = env.client.get(f"{ME}/export", headers=ada).json()["interview_preparation"]
    assert exported["plans"][0]["notes"] == "Private plan note"
    assert exported["answers"][0]["action"] == "Private answer text"
    assert exported["practice_responses"][0]["response"] == "Private response"
    assert exported["tasks"] and exported["questions"] and exported["practice_sessions"]
    # The audit trail names fields, never their contents.
    log = repr(exported["change_log"])
    assert "notes" in log and "Private" not in log
    with env.factory() as s:
        assert "Private" not in repr([e.fields for e in s.scalars(select(PrepEvent))])
    gone = env.client.request("DELETE", ME, headers=ada, json={"password": PASSWORD})
    assert gone.status_code == 204
    for model in (
        PrepPlan,
        PrepTask,
        PrepQuestion,
        StarAnswer,
        PracticeSession,
        PracticeResponse,
        PrepEvent,
    ):
        assert env.count(model) == 0, model

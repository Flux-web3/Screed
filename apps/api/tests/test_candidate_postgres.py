"""Candidate profile: resume import and review, structured records, skills
with evidence, preferences integration, career fit, skill gaps, completeness,
application materials, isolation, export and deletion.

All resumes are synthetic and parsed in-process; jobs come from the fixture
boards. Nothing calls an external service.
"""

from __future__ import annotations

from typing import Any

import pytest
from resume_fixtures import SAMPLE_RESUME, make_docx, make_pdf
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker
from test_accounts_postgres import PASSWORD, Env
from test_search_api_postgres import ingest

from screed_api.models import (
    CandidateSkill,
    Job,
    ProfileChangeEvent,
    ProfileExperience,
    ResumeDocument,
    ResumeExtraction,
)

pytestmark = pytest.mark.postgres

ME = "/v1/me"
PDF = "application/pdf"


class CandidateEnv(Env):
    def upload(self, headers: dict[str, str], data: bytes, name: str = "cv.pdf") -> Any:
        return self.client.post(
            f"{ME}/resumes",
            headers={**headers, "X-Filename": name, "Content-Type": PDF},
            content=data,
        )

    def imported(self, headers: dict[str, str], text: str = SAMPLE_RESUME) -> dict[str, Any]:
        response = self.upload(headers, make_pdf(text))
        assert response.status_code == 201, response.text
        return response.json()

    def decide(
        self, headers: dict[str, str], resume: dict[str, Any], item: dict[str, Any], **body: Any
    ) -> Any:
        return self.client.post(
            f"{ME}/resumes/{resume['id']}/items/{item['id']}", headers=headers, json=body
        )

    def accept_all(self, headers: dict[str, str], resume: dict[str, Any], *sections: str) -> None:
        for item in resume["items"]:
            if item["section"] in sections and item["decision"] == "pending":
                response = self.decide(headers, resume, item, decision="accept")
                assert response.status_code == 200, (item, response.text)

    def count(self, model: Any) -> int:
        with self.factory() as session:
            return session.scalar(select(func.count()).select_from(model)) or 0


@pytest.fixture()
def env(pg_session_factory: sessionmaker[Session]) -> CandidateEnv:
    ingest(pg_session_factory, "fixture_board_a")
    ingest(pg_session_factory, "fixture_board_b")
    return CandidateEnv(pg_session_factory, resume_uploads_per_hour=0, fixture_sources_allowed=True)


def items_of(resume: dict[str, Any], section: str) -> list[dict[str, Any]]:
    return [i for i in resume["items"] if i["section"] == section]


# --- import ----------------------------------------------------------------------------------


def test_import_stores_items_for_review_and_nothing_else(env: CandidateEnv) -> None:
    ada = env.user("ada@example.com")
    resume = env.imported(ada)
    assert resume["status"] == "parsed" and resume["file_type"] == "pdf"
    assert resume["counts"]["pending"] == len(resume["items"]) > 10
    assert resume["filename"] == "cv.pdf" and resume["page_count"] == 1
    # Nothing entered the profile yet.
    assert env.client.get(f"{ME}/profile/experience", headers=ada).json() == []
    assert env.client.get(f"{ME}/profile/skills", headers=ada).json() == []
    # The file itself is not stored: only hashes and facts.
    with env.factory() as session:
        doc = session.get(ResumeDocument, resume["id"])
        assert len(doc.content_sha256) == 64 and not hasattr(doc, "content")
    # DOCX works the same way.
    docx = env.client.post(
        f"{ME}/resumes",
        headers={
            **ada,
            "X-Filename": "../../etc/cv.docx",
            "Content-Type": "application/octet-stream",
        },
        content=make_docx(SAMPLE_RESUME.replace("Alex", "Sam")),
    )
    assert docx.status_code == 201, docx.text
    assert docx.json()["file_type"] == "docx" and docx.json()["filename"] == "cv.docx"


def test_duplicates_and_bad_files(env: CandidateEnv) -> None:
    ada = env.user("ada@example.com")
    first = env.imported(ada)
    again = env.upload(ada, make_pdf(SAMPLE_RESUME))
    assert again.status_code == 409 and again.json()["code"] == "duplicate_resume"
    assert again.json()["existing_resume_id"] == first["id"]
    # Same text, different file bytes: accepted, flagged.
    same_text = env.client.post(
        f"{ME}/resumes",
        headers={**ada, "X-Filename": "cv.docx"},
        content=make_docx(SAMPLE_RESUME),
    )
    assert same_text.status_code == 201
    assert "same_text_as_earlier_import" in same_text.json()["warnings"]

    bad = env.upload(ada, b"GIF89a" + b"x" * 200, name="cv.pdf")
    assert bad.status_code == 415 and bad.json()["code"] == "unsupported_type"
    big = env.upload(ada, b"%PDF-" + b"0" * (env.settings.resume_max_bytes + 1))
    assert big.status_code == 413 and big.json()["code"] == "too_large"
    broken = env.upload(ada, b"%PDF-1.4 not a pdf at all")
    assert broken.status_code == 201
    assert broken.json()["status"] == "failed" and broken.json()["error_code"] == "malformed"
    assert broken.json()["error_message"] and broken.json()["items"] == []
    scanned = env.upload(ada, make_pdf(""))
    assert scanned.json()["error_code"] == "no_text"


def test_upload_rate_limit(pg_session_factory: sessionmaker[Session]) -> None:
    env = CandidateEnv(pg_session_factory, resume_uploads_per_hour=2)
    ada = env.user("ada@example.com")
    assert env.upload(ada, make_pdf(SAMPLE_RESUME)).status_code == 201
    assert env.upload(ada, make_pdf(SAMPLE_RESUME + "\nx")).status_code == 201
    assert env.upload(ada, make_pdf(SAMPLE_RESUME + "\ny")).status_code == 429


# --- review ------------------------------------------------------------------------------------


def test_accept_edit_reject_and_finish(env: CandidateEnv) -> None:
    ada = env.user("ada@example.com")
    resume = env.imported(ada)
    role = items_of(resume, "experience")[0]
    edited = env.decide(
        ada, resume, role, decision="accept", edits={"title": "Staff Backend Engineer"}
    )
    assert edited.status_code == 200 and edited.json()["decision"] == "accepted"
    assert env.decide(ada, resume, role, decision="accept").json()["code"] == "already_decided"
    experience = env.client.get(f"{ME}/profile/experience", headers=ada).json()
    assert experience[0]["data"]["title"] == "Staff Backend Engineer"
    assert experience[0]["source"] == "resume" and experience[0]["resume_id"] == resume["id"]

    env.decide(ada, resume, items_of(resume, "experience")[1], decision="reject")
    skills = {i["payload"]["name"]: i for i in items_of(resume, "skill")}
    assert env.decide(ada, resume, skills["python"], decision="accept").status_code == 200
    kept = env.decide(ada, resume, skills["kubernetes"], decision="accept", confirm=False)
    assert kept.status_code == 200
    listed = {s["name"]: s for s in env.client.get(f"{ME}/profile/skills", headers=ada).json()}
    assert (
        listed["python"]["verification"] == "confirmed" and listed["python"]["source"] == "resume"
    )
    assert listed["kubernetes"]["verification"] == "unconfirmed"
    # Evidence: the accepted role mentions Python.
    assert any(e["kind"] == "experience" for e in listed["python"]["evidence"])
    assert listed["python"]["proficiency"] is None and listed["python"]["years_experience"] is None
    # The flat profile list shows confirmed skills only.
    assert env.client.get(f"{ME}/profile", headers=ada).json()["skills"] == ["python"]

    summary = items_of(resume, "summary")[0]
    env.decide(ada, resume, summary, decision="accept")
    link = items_of(resume, "contact")[0]
    env.decide(ada, resume, link, decision="accept")
    profile = env.client.get(f"{ME}/profile", headers=ada).json()
    assert profile["summary"].startswith("Backend engineer")
    assert profile["profile_urls"] == ["https://github.com/alex-example"]

    finished = env.client.post(f"{ME}/resumes/{resume['id']}/finish", headers=ada)
    assert finished.json()["status"] == "reviewed" and finished.json()["items"] == []
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(ResumeExtraction)) == 0
    # Accepted records remain.
    assert len(env.client.get(f"{ME}/profile/experience", headers=ada).json()) == 1


def test_ambiguous_item_needs_edit_before_accepting(env: CandidateEnv) -> None:
    ada = env.user("ada@example.com")
    resume = env.imported(
        ada, "Ana Test\n\nEducation\nMSc Data Science 2020\n\nSkills\nSQL, Tableau\n"
    )
    item = items_of(resume, "education")[0]
    assert item["payload"]["institution"] is None
    refused = env.decide(ada, resume, item, decision="accept")
    assert refused.status_code == 422 and refused.json()["code"] == "needs_edit"
    assert "institution" in refused.json()["detail"]
    fixed = env.decide(
        ada, resume, item, decision="accept", edits={"institution": "Open University"}
    )
    assert fixed.status_code == 200
    education = env.client.get(f"{ME}/profile/education", headers=ada).json()
    assert education[0]["data"]["institution"] == "Open University"


def test_deleting_a_resume_optionally_removes_its_records(env: CandidateEnv) -> None:
    ada = env.user("ada@example.com")
    resume = env.imported(ada)
    env.accept_all(ada, resume, "experience", "skill")
    manual = env.client.post(f"{ME}/profile/experience", headers=ada, json={"title": "Volunteer"})
    assert manual.status_code == 201
    keep = env.client.delete(f"{ME}/resumes/{resume['id']}", headers=ada)
    assert keep.status_code == 204
    roles = env.client.get(f"{ME}/profile/experience", headers=ada).json()
    assert len(roles) == 3 and all(r["resume_id"] is None for r in roles)

    second = env.imported(ada, SAMPLE_RESUME + "\nextra line")
    env.accept_all(ada, second, "experience")
    gone = env.client.delete(
        f"{ME}/resumes/{second['id']}", headers=ada, params={"remove_records": "true"}
    )
    assert gone.status_code == 204
    assert len(env.client.get(f"{ME}/profile/experience", headers=ada).json()) == 3
    assert env.count(ResumeExtraction) == 0


# --- records and skills ------------------------------------------------------------------------


def test_record_crud_validation_and_incomplete_saves(env: CandidateEnv) -> None:
    ada = env.user("ada@example.com")
    # Incomplete is fine: only the title is required.
    created = env.client.post(f"{ME}/profile/experience", headers=ada, json={"title": "Analyst"})
    assert created.status_code == 201 and created.json()["data"]["company"] is None
    bad_dates = env.client.post(
        f"{ME}/profile/experience",
        headers=ada,
        json={"title": "X", "start_date": "2022-01-01", "end_date": "2021-01-01"},
    )
    assert bad_dates.status_code == 422
    unknown = env.client.post(
        f"{ME}/profile/experience", headers=ada, json={"title": "X", "salary": 1}
    )
    assert unknown.status_code == 422
    record_id = created.json()["id"]
    put = env.client.put(
        f"{ME}/profile/experience/{record_id}",
        headers=ada,
        json={"title": "Data Analyst", "company": "Fabrikam", "is_current": True},
    )
    assert put.status_code == 200 and put.json()["data"]["company"] == "Fabrikam"
    lang = env.client.post(f"{ME}/profile/languages", headers=ada, json={"language": "French"})
    assert lang.status_code == 201
    dup = env.client.post(
        f"{ME}/profile/languages",
        headers=ada,
        json={"language": " french ", "proficiency": "basic"},
    )
    assert dup.status_code == 409 and dup.json()["code"] == "duplicate_language"
    project = env.client.post(
        f"{ME}/profile/projects",
        headers=ada,
        json={"name": "Site", "url": "example.org/site", "skills": ["ReactJS", "react"]},
    )
    assert project.json()["data"]["url"] == "https://example.org/site"
    assert project.json()["data"]["skills"] == ["react"]
    assert env.client.delete(f"{ME}/profile/experience/{record_id}", headers=ada).status_code == 204
    with env.factory() as session:
        events = session.scalars(select(ProfileChangeEvent)).all()
        assert {e.action for e in events} >= {"create", "update", "delete"}
        # The audit names fields, never values.
        assert all("Fabrikam" not in repr(e.fields) for e in events)


def test_skills_normalize_merge_and_evidence(env: CandidateEnv) -> None:
    ada = env.user("ada@example.com")
    role = env.client.post(
        f"{ME}/profile/experience",
        headers=ada,
        json={"title": "Engineer", "achievements": ["Shipped a Postgres migration"]},
    ).json()
    added = env.client.post(f"{ME}/profile/skills", headers=ada, json={"name": "Postgres"})
    assert added.status_code == 201 and added.json()["name"] == "postgresql"
    assert added.json()["evidence"][0]["linked_by"] == "detected"
    # Same canonical skill folds in as an alias.
    again = env.client.post(f"{ME}/profile/skills", headers=ada, json={"name": "PostgreSQL"})
    assert again.json()["id"] == added.json()["id"]
    custom_a = env.client.post(
        f"{ME}/profile/skills", headers=ada, json={"name": "Data viz"}
    ).json()
    custom_b = env.client.post(
        f"{ME}/profile/skills",
        headers=ada,
        json={"name": "Data visualisation", "proficiency": "advanced", "years_experience": 3},
    ).json()
    assert custom_b["proficiency"] == "advanced"  # candidate-supplied only
    merged = env.client.post(
        f"{ME}/profile/skills/merge",
        headers=ada,
        json={"keep_id": custom_a["id"], "merge_ids": [custom_b["id"]]},
    ).json()
    assert merged["aliases"] == ["Data visualisation"] and merged["proficiency"] == "advanced"
    linked = env.client.patch(
        f"{ME}/profile/skills/{merged['id']}",
        headers=ada,
        json={"evidence": [{"kind": "experience", "id": role["id"]}]},
    ).json()
    assert linked["evidence"][0]["linked_by"] == "user"
    rename = env.client.patch(
        f"{ME}/profile/skills/{merged['id']}", headers=ada, json={"name": "postgres"}
    )
    assert rename.status_code == 409 and rename.json()["code"] == "duplicate_skill"
    bob = env.user("bob@example.com")
    foreign = env.client.patch(
        f"{ME}/profile/skills/{merged['id']}", headers=bob, json={"proficiency": "expert"}
    )
    assert foreign.status_code == 404
    foreign_evidence = env.client.post(
        f"{ME}/profile/skills",
        headers=bob,
        json={"name": "Go", "evidence": [{"kind": "experience", "id": role["id"]}]},
    )
    assert foreign_evidence.status_code == 422
    # Deleting the role removes the user's evidence link to it.
    env.client.delete(f"{ME}/profile/experience/{role['id']}", headers=ada)
    skills = {s["name"]: s for s in env.client.get(f"{ME}/profile/skills", headers=ada).json()}
    assert skills["Data viz"]["evidence"] == []


def test_flat_profile_skills_stay_one_system(env: CandidateEnv) -> None:
    ada = env.user("ada@example.com")
    patched = env.client.patch(f"{ME}/profile", headers=ada, json={"skills": ["Python", "k8s"]})
    assert patched.status_code == 200 and sorted(patched.json()["skills"]) == [
        "kubernetes",
        "python",
    ]
    structured = env.client.get(f"{ME}/profile/skills", headers=ada).json()
    assert sorted(s["name"] for s in structured) == ["kubernetes", "python"]
    env.client.patch(f"{ME}/profile", headers=ada, json={"skills": ["python"]})
    assert [s["name"] for s in env.client.get(f"{ME}/profile/skills", headers=ada).json()] == [
        "python"
    ]
    availability = env.client.patch(
        f"{ME}/profile",
        headers=ada,
        json={"availability": "one_month", "work_authorization_countries": ["gb", "GB", "ie"]},
    ).json()
    assert availability["availability"] == "one_month"
    assert availability["work_authorization_countries"] == ["GB", "IE"]
    assert availability["version"] > 1


# --- insights ------------------------------------------------------------------------------------


def _job_with_skills(env: CandidateEnv) -> Job:
    with env.factory() as session:
        job = session.scalars(
            select(Job).where(Job.status != "closed", func.jsonb_array_length(Job.skills) >= 2)
        ).first()
        assert job is not None
        session.expunge(job)
        return job


def test_career_fit_distinguishes_confirmed_unconfirmed_missing(env: CandidateEnv) -> None:
    ada = env.user("ada@example.com")
    job = _job_with_skills(env)
    first, second = job.skills[0], job.skills[1]
    env.client.post(f"{ME}/profile/skills", headers=ada, json={"name": first})
    env.client.post(
        f"{ME}/profile/skills", headers=ada, json={"name": second, "verification": "unconfirmed"}
    )
    fit = env.client.get(f"{ME}/career-fit/jobs/{job.id}", headers=ada)
    assert fit.status_code == 200, fit.text
    body = fit.json()
    statuses = {s["skill"]: s["status"] for s in body["skills"]}
    assert set(statuses.values()) <= {"confirmed", "unconfirmed", "missing"}
    assert body["counts"]["confirmed"] >= 1 and body["counts"]["unconfirmed"] >= 1
    assert "not an assessment" in body["note"]
    assert body["explanation"].startswith("Your profile shows")
    assert all(
        r["status"] in {"confirmed", "unconfirmed", "missing", "partial", "undetermined"}
        for r in body["requirements"]
    )
    counts = env.client.get(
        f"{ME}/career-fit", headers=ada, params={"job_ids": [str(job.id)]}
    ).json()
    assert counts[str(job.id)]["total"] == len(set(job.skills))
    # Pending resume skills count as unconfirmed, never as confirmed.
    bob = env.user("bob@example.com")
    env.imported(
        bob,
        "Bo Test\nA synthetic candidate for testing only.\n\nSkills\n"
        + ", ".join(job.skills)
        + "\n",
    )
    bob_fit = env.client.get(f"{ME}/career-fit/jobs/{job.id}", headers=bob).json()
    assert bob_fit["counts"]["confirmed"] == 0 and bob_fit["counts"]["unconfirmed"] >= 2
    assert (
        env.client.get(
            f"{ME}/career-fit/jobs/00000000-0000-0000-0000-000000000000", headers=ada
        ).status_code
        == 404
    )


def test_career_fit_uses_preferences_without_changing_matching(env: CandidateEnv) -> None:
    from screed_api.models import JobMatch

    ada = env.user("ada@example.com")
    job = _job_with_skills(env)
    created = env.client.post(
        f"{ME}/preferences",
        headers=ada,
        json={"name": "Main", "criteria": {"titles": [job.title], "work_modes": ["remote"]}},
    )
    assert created.status_code == 201, created.text
    matches_before = env.count(JobMatch)
    body = env.client.get(f"{ME}/career-fit/jobs/{job.id}", headers=ada).json()
    assert any(a["key"] == "work_mode" for a in body["alignment"])
    assert env.count(JobMatch) == matches_before  # read-only enrichment


def test_skill_gaps_report_demand_and_insufficient_data(env: CandidateEnv) -> None:
    ada = env.user("ada@example.com")
    empty = env.client.get(f"{ME}/skill-gaps", headers=ada).json()
    assert empty["basis"] == "none" and empty["insufficient_market_data"]
    job = _job_with_skills(env)
    env.client.post(f"{ME}/profile/experience", headers=ada, json={"title": job.title})
    gaps = env.client.get(f"{ME}/skill-gaps", headers=ada).json()
    assert gaps["basis"] == "latest_role" and gaps["jobs_considered"] >= 1
    assert gaps["insufficient_market_data"] is True  # fixture catalogue is small
    assert "not reliable" in gaps["note"] and "not an assessment" in gaps["note"]
    assert {s["status"] for s in gaps["skills"]} <= {"confirmed", "unconfirmed", "missing"}
    assert all(0 < s["share"] <= 1 for s in gaps["skills"])


def test_completeness_explains_itself(env: CandidateEnv) -> None:
    ada = env.user("ada@example.com")
    empty = env.client.get(f"{ME}/profile/completeness", headers=ada).json()
    assert empty["score"] == 0 and sum(s["weight"] for s in empty["sections"]) == 100
    assert "not your suitability" in empty["explanation"]
    resume = env.imported(ada)
    env.accept_all(
        ada, resume, "experience", "education", "skill", "summary", "headline", "language"
    )
    after = env.client.get(f"{ME}/profile/overview", headers=ada).json()
    done = {s["key"] for s in after["completeness"]["sections"] if s["done"]}
    assert {"intro", "experience", "education", "skills", "evidence", "languages"} <= done
    assert after["completeness"]["score"] == sum(
        s["weight"] for s in after["completeness"]["sections"] if s["done"]
    )
    assert after["counts"]["experience"] == 2 and after["resumes_pending_review"] == 1


# --- applications, isolation, export, deletion ----------------------------------------------------


def test_application_records_resume_and_profile_version(env: CandidateEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    resume = env.imported(ada)
    app = env.client.post(
        f"{ME}/applications", headers=ada, json={"company_name": "Acme", "job_title": "Engineer"}
    ).json()
    set_ = env.client.put(
        f"{ME}/applications/{app['id']}/materials",
        headers=ada,
        json={"resume_document_id": resume["id"]},
    )
    assert set_.status_code == 200, set_.text
    body = set_.json()
    assert body["resume_document_id"] == resume["id"] and body["resume_name"] == "cv.pdf"
    assert body["profile_version"] >= 1 and body["status"] == "applied"  # status untouched
    assert body["events"][0]["kind"] == "materials_updated"
    bob_resume = env.imported(bob)
    foreign = env.client.put(
        f"{ME}/applications/{app['id']}/materials",
        headers=ada,
        json={"resume_document_id": bob_resume["id"]},
    )
    assert foreign.status_code == 404
    # Deleting the resume keeps the application and clears the link.
    env.client.delete(f"{ME}/resumes/{resume['id']}", headers=ada)
    after = env.client.get(f"{ME}/applications/{app['id']}", headers=ada).json()
    assert after["resume_document_id"] is None and after["profile_version"] is not None


def test_users_cannot_see_each_others_profile_data(env: CandidateEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    resume = env.imported(ada)
    env.accept_all(ada, resume, "experience")
    role = env.client.get(f"{ME}/profile/experience", headers=ada).json()[0]
    item = resume["items"][0]
    assert env.client.get(f"{ME}/resumes/{resume['id']}", headers=bob).status_code == 404
    assert env.client.delete(f"{ME}/resumes/{resume['id']}", headers=bob).status_code == 404
    assert env.decide(bob, resume, item, decision="reject").status_code == 404
    assert (
        env.client.put(
            f"{ME}/profile/experience/{role['id']}", headers=bob, json={"title": "x"}
        ).status_code
        == 404
    )
    assert (
        env.client.delete(f"{ME}/profile/experience/{role['id']}", headers=bob).status_code == 404
    )
    assert env.client.get(f"{ME}/resumes", headers=bob).json() == []
    assert env.client.get(f"{ME}/profile/experience", headers=bob).json() == []
    assert env.client.get(f"{ME}/resumes").status_code == 401


def test_export_and_account_deletion(env: CandidateEnv) -> None:
    ada = env.user("ada@example.com")
    resume = env.imported(ada)
    env.accept_all(ada, resume, "experience", "skill")
    exported = env.client.get(f"{ME}/export", headers=ada).json()["candidate_profile"]
    assert len(exported["experience"]) == 2 and exported["skills"]
    assert exported["resumes"][0]["filename"] == "cv.pdf"
    assert exported["resumes"][0]["pending_items"]  # unreviewed items are the user's data too
    assert exported["change_log"] and "content_sha256" not in repr(exported)
    gone = env.client.request("DELETE", ME, headers=ada, json={"password": PASSWORD})
    assert gone.status_code == 204
    for model in (
        ResumeDocument,
        ResumeExtraction,
        ProfileExperience,
        CandidateSkill,
        ProfileChangeEvent,
    ):
        assert env.count(model) == 0, model


def test_bot_profile_command_shares_completeness_only(
    pg_session_factory: sessionmaker[Session],
) -> None:
    from test_applications_postgres import AppEnv

    env = AppEnv(pg_session_factory)
    ada = env.linked_user()
    env.client.patch(f"{ME}/profile", headers=ada, json={"headline": "Secret Headline Text"})
    env.message("/profile")
    text = env.telegram.texts(1001)[-1]
    assert "Profile completeness</b>: " in text and "not suitability" in text
    assert "Secret Headline Text" not in text
    opens = {"web_app": {"url": "https://screed.example/miniapp?start=profile"}}
    keyboard = env.telegram.sent[-1]["reply_markup"]["inline_keyboard"]
    assert keyboard == [[{"text": "Open profile", **opens}]]
    env.message("/profile", tg=2002)  # another Telegram user: their own empty account
    assert "Secret Headline Text" not in env.telegram.texts(2002)[-1]

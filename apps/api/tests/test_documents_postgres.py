"""Career documents: grounded generation, unsupported-claim checks, editing and
ordering, cover letters, job-to-resume comparison, versions, application
association, PDF/DOCX downloads, isolation, the /documents bot command,
export and deletion. Jobs come from the fixture boards; nothing external.
"""

from __future__ import annotations

import io
import zipfile
from typing import Any

import pytest
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from test_accounts_postgres import PASSWORD
from test_prep_postgres import PrepEnv
from test_search_api_postgres import ingest

from screed_api.models import (
    ApplicationDocument,
    CareerDocument,
    DocumentEvent,
    DocumentVersion,
)
from screed_api.telegram.client import BLOCKED, TelegramError

pytestmark = pytest.mark.postgres

ME = "/v1/me"
DOCS = "/v1/me/documents"


class DocEnv(PrepEnv):
    def doc(self, headers: dict[str, str], **body: Any) -> dict[str, Any]:
        response = self.client.post(DOCS, headers=headers, json=body)
        assert response.status_code == 201, response.text
        return response.json()

    def profile(self, headers: dict[str, str], skill: str) -> dict[str, Any]:
        self.client.patch(
            f"{ME}/profile",
            headers=headers,
            json={
                "display_name": "Ada Lovelace",
                "summary": "Engineer who ships reliable services.",
            },
        )
        role = self.add_role(
            headers,
            title="Software Engineer",
            company="Analytical Engines Ltd",
            start_date="2020-01-01",
            is_current=True,
            achievements=[f"Built the billing API in {skill}", "Mentored two new engineers"],
            description="Owned the payments platform. Ran the on-call rota.",
        )
        response = self.client.post(f"{ME}/profile/skills", headers=headers, json={"name": skill})
        assert response.status_code == 201, response.text
        return role


@pytest.fixture()
def env(pg_session_factory: sessionmaker[Session]) -> DocEnv:
    ingest(pg_session_factory, "fixture_board_a")
    ingest(pg_session_factory, "fixture_board_b")
    return DocEnv(pg_session_factory, application_reminders_enabled=True)


def lines(content: dict[str, Any], key: str) -> list[dict[str, Any]]:
    section = next(s for s in content["sections"] if s["key"] == key)
    return [item for e in section["entries"] for item in e["lines"]]


def content_in(content: dict[str, Any]) -> dict[str, Any]:
    """The editable shape the web client sends back."""
    return {
        "header": content["header"],
        "sections": [
            {
                "key": s["key"],
                "title": s["title"],
                "included": s["included"],
                "entries": [
                    {
                        "id": e["id"],
                        "heading": e["heading"],
                        "meta": e["meta"],
                        "included": e["included"],
                        "lines": [
                            {"id": i["id"], "text": i["text"], "included": i["included"]}
                            for i in e["lines"]
                        ],
                    }
                    for e in s["entries"]
                ],
            }
            for s in content["sections"]
        ],
    }


# --- generation and grounding ------------------------------------------------------------


def test_resume_is_built_only_from_the_profile_with_sources(env: DocEnv) -> None:
    ada = env.user("ada@example.com")
    job = env.job_with_skills()
    role = env.profile(ada, job.skills[0])
    doc = env.doc(ada, kind="resume", job_id=str(job.id))
    assert doc["generator"] == "documents-rules-1" and "not by AI" in doc["generator_note"]
    assert doc["job_title"] == job.title and doc["requirements"]["skills"]
    content = doc["current"]["content"]
    assert content["header"]["name"] == "Ada Lovelace"
    [entry] = next(s for s in content["sections"] if s["key"] == "experience")["entries"]
    assert entry["heading"] == "Software Engineer — Analytical Engines Ltd"
    assert entry["source"]["id"] == role["id"]
    # Every line names a record of Ada's and keeps its original wording.
    for key in ("summary", "skills", "experience"):
        for item in lines(content, key):
            assert item["source"] is not None and item["original"] == item["text"]
    # The job-relevant achievement comes first; nothing invented.
    assert lines(content, "experience")[0]["text"] == f"Built the billing API in {job.skills[0]}"
    texts = {i["text"] for key in ("experience",) for i in lines(content, key)}
    assert texts == {
        f"Built the billing API in {job.skills[0]}",
        "Mentored two new engineers",
        "Owned the payments platform.",
        "Ran the on-call rota.",
    }
    assert [i["text"] for i in lines(content, "skills")] == [job.skills[0]]
    assert doc["current"]["origin"] == "generated" and doc["claims"] == []
    # Empty sections are present but hidden, so the user can see what is missing.
    projects = next(s for s in content["sections"] if s["key"] == "projects")
    assert projects["entries"] == [] and projects["included"] is False


def test_edits_cannot_claim_sources_and_unsupported_claims_are_flagged(env: DocEnv) -> None:
    ada = env.user("ada@example.com")
    job = env.job_with_skills()
    env.profile(ada, job.skills[0])
    doc = env.doc(ada, kind="resume", job_id=str(job.id))
    body = content_in(doc["current"]["content"])
    exp = next(s for s in body["sections"] if s["key"] == "experience")
    first = exp["entries"][0]["lines"][0]
    first["text"] = first["text"] + ", cutting latency by 40%"
    # A new line, with a forged source the server must ignore.
    exp["entries"][0]["lines"].append(
        {"id": "forged", "text": "Led a team of 30 using Kubernetes", "included": True}
    )
    exp["entries"][0]["lines"][1]["included"] = False  # hide "Mentored…"
    saved = env.client.post(
        f"{DOCS}/{doc['id']}/versions", headers=ada, json={"content": body, "note": "Tailored"}
    )
    assert saved.status_code == 201, saved.text
    detail = saved.json()
    assert detail["current"]["number"] == 2 and detail["current"]["note"] == "Tailored"
    items = lines(detail["current"]["content"], "experience")
    added = next(i for i in items if i["text"].startswith("Led a team"))
    assert added["source"] is None and added["original"] is None and added["id"] != "forged"
    kinds = {(c["kind"], c["line_id"]) for c in detail["claims"]}
    assert ("figure", items[0]["id"]) in kinds  # 40% is not in the profile
    assert ("figure", added["id"]) in kinds
    assert any(
        c["kind"] == "skill" and "kubernetes" in c["message"].lower() for c in detail["claims"]
    )
    comp = detail["comparison"]
    assert [e["line_id"] for e in comp["edited"]] == [items[0]["id"]]
    assert [a["text"] for a in comp["added"]] == ["Led a team of 30 using Kubernetes"]
    assert [x["text"] for x in comp["excluded"]] == ["Mentored two new engineers"]
    # Extra fields (such as a source) are refused outright.
    bad = env.client.post(
        f"{DOCS}/{doc['id']}/versions",
        headers=ada,
        json={"content": {**body, "sections": [{**body["sections"][0], "source": "x"}]}},
    )
    assert bad.status_code == 422


def test_sections_reorder_hide_and_versions_are_immutable(env: DocEnv) -> None:
    ada = env.user("ada@example.com")
    job = env.job_with_skills()
    env.profile(ada, job.skills[0])
    doc = env.doc(ada, kind="resume", job_id=str(job.id))
    v1 = doc["current"]
    body = content_in(v1["content"])
    body["sections"].reverse()
    for s in body["sections"]:
        if s["key"] == "summary":
            s["included"] = False
    v2 = env.client.post(f"{DOCS}/{doc['id']}/versions", headers=ada, json={"content": body}).json()
    assert [s["key"] for s in v2["current"]["content"]["sections"]][0] == "languages"
    assert v2["comparison"]["hidden_sections"] == ["Summary"]
    assert v2["comparison"]["first_order"][0] == "summary"
    old = env.client.get(f"{DOCS}/{doc['id']}/versions/{v1['id']}", headers=ada).json()
    assert old["current"]["content"]["sections"][0]["key"] == "summary"
    assert [v["number"] for v in v2["versions"]] == [2, 1]
    # Regenerate from the profile: a new version, the old ones stay.
    regen = env.client.post(f"{DOCS}/{doc['id']}/regenerate", headers=ada).json()
    assert regen["current"]["number"] == 3 and regen["current"]["origin"] == "generated"
    assert env.count(DocumentVersion) == 3


def test_cover_letter_uses_listing_facts_and_flags_placeholders(env: DocEnv) -> None:
    ada = env.user("ada@example.com")
    job = env.job_with_skills()
    env.profile(ada, job.skills[0])
    app = env.create(ada, job_id=str(job.id)).json()
    letter = env.doc(ada, kind="cover_letter", application_id=app["id"])
    content = letter["current"]["content"]
    assert content["kind"] == "cover_letter"
    salutation, opening = lines(content, "opening")[:2]
    assert salutation["text"] == f"Dear {app['company_name']} hiring team,"
    assert opening["source"]["kind"] == "template"
    assert job.title in opening["text"] and app["company_name"] in opening["text"]
    relevance = lines(content, "relevance")
    assert any(job.skills[0] in i["text"] for i in relevance)
    placeholder = next(i for i in relevance if i["placeholder"])
    assert placeholder["text"].startswith("[")
    assert any(c["kind"] == "placeholder" for c in letter["claims"])
    examples = lines(content, "examples")
    assert examples[0]["text"] == f"Built the billing API in {job.skills[0]}"
    assert examples[0]["source"]["kind"] == "experience"
    # Filling the placeholder clears the flag.
    body = content_in(content)
    rel = next(s for s in body["sections"] if s["key"] == "relevance")
    for item in rel["entries"][0]["lines"]:
        if item["text"].startswith("["):
            item["text"] = "I enjoy building payment systems that people rely on."
    saved = env.client.post(f"{DOCS}/{letter['id']}/versions", headers=ada, json={"content": body})
    assert not any(c["kind"] == "placeholder" for c in saved.json()["claims"])


def test_analysis_separates_shown_partial_and_not_found(env: DocEnv) -> None:
    ada = env.user("ada@example.com")
    job = env.job_with_skills()
    env.profile(ada, job.skills[0])
    doc = env.doc(ada, kind="resume", job_id=str(job.id))
    result = env.client.get(f"{DOCS}/{doc['id']}/analysis", headers=ada).json()
    assert result["available"] is True and "missing information" in result["note"]
    by_name = {s["requirement"]: s for s in result["skills"]}
    assert by_name[job.skills[0]]["category"] == "supported"
    assert by_name[job.skills[0]]["evidence"]
    assert by_name[job.skills[1]]["category"] == "not_found"
    # Hide the skills section and the role: shown evidence drops, not the profile.
    body = content_in(doc["current"]["content"])
    for s in body["sections"]:
        if s["key"] in ("skills", "experience"):
            s["included"] = False
    env.client.post(f"{DOCS}/{doc['id']}/versions", headers=ada, json={"content": body})
    after = env.client.get(f"{DOCS}/{doc['id']}/analysis", headers=ada).json()
    assert {s["requirement"]: s for s in after["skills"]}[job.skills[0]]["category"] == "not_shown"
    assert any(r["section"] == "skills" for r in after["sections_to_review"])
    # A general resume has nothing to compare against.
    general = env.doc(ada, kind="resume")
    none = env.client.get(f"{DOCS}/{general['id']}/analysis", headers=ada).json()
    assert none["available"] is False


# --- applications, reuse, downloads --------------------------------------------------------


def test_application_records_submitted_versions_and_history_survives(env: DocEnv) -> None:
    ada = env.user("ada@example.com")
    job = env.job_with_skills()
    env.profile(ada, job.skills[0])
    app = env.create(ada, job_id=str(job.id)).json()
    doc = env.doc(ada, kind="resume", application_id=app["id"])
    assert doc["application_id"] == app["id"]
    listed = env.client.get(DOCS, headers=ada, params={"application_id": app["id"]}).json()
    assert [d["id"] for d in listed] == [doc["id"]]
    chosen = env.client.put(
        f"{DOCS}/applications/{app['id']}/resume",
        headers=ada,
        json={"version_id": doc["current"]["id"]},
    )
    assert chosen.status_code == 200, chosen.text
    [row] = chosen.json()
    assert (
        row["version_number"] == 1 and row["profile_version"] == doc["current"]["profile_version"]
    )
    # A later edit makes v2; the application still records v1.
    env.client.post(
        f"{DOCS}/{doc['id']}/versions",
        headers=ada,
        json={"content": content_in(doc["current"]["content"]), "note": "after submitting"},
    )
    [still] = env.client.get(f"{DOCS}/applications/{app['id']}", headers=ada).json()
    assert still["version_number"] == 1
    detail = env.client.get(f"{DOCS}/{doc['id']}", headers=ada).json()
    assert [v["submitted"] for v in detail["versions"]] == [False, True]
    # Wrong kind is refused; a submitted document cannot be deleted, only archived.
    wrong = env.client.put(
        f"{DOCS}/applications/{app['id']}/cover_letter",
        headers=ada,
        json={"version_id": doc["current"]["id"]},
    )
    assert wrong.status_code == 422 and wrong.json()["code"] == "wrong_kind"
    blocked = env.client.delete(f"{DOCS}/{doc['id']}", headers=ada)
    assert blocked.status_code == 409 and blocked.json()["code"] == "document_submitted"
    archived = env.client.patch(f"{DOCS}/{doc['id']}", headers=ada, json={"status": "archived"})
    assert archived.json()["status"] == "archived"
    assert env.client.get(DOCS, headers=ada).json() == []
    # The listing disappears: the document keeps its job snapshot.
    with env.factory() as s:
        row_doc = s.get(CareerDocument, doc["id"])
        assert row_doc is not None
        row_doc.job_id = None
        s.commit()
    kept = env.client.get(f"{DOCS}/{doc['id']}", headers=ada).json()
    assert kept["job_title"] == job.title and kept["requirements"]["skills"]
    # Reuse: a copy starts from the approved wording.
    copy = env.doc(ada, based_on_id=doc["id"], job_id=str(job.id))
    assert copy["based_on_id"] == doc["id"] and copy["current"]["note"] == "Copied"
    # Clearing the selection allows deletion.
    env.client.delete(f"{DOCS}/applications/{app['id']}/resume", headers=ada)
    assert env.client.delete(f"{DOCS}/{doc['id']}", headers=ada).status_code == 204


def test_pdf_and_docx_downloads_render_only_included_content(env: DocEnv) -> None:
    ada = env.user("ada@example.com")
    job = env.job_with_skills()
    env.profile(ada, job.skills[0])
    doc = env.doc(ada, kind="resume", job_id=str(job.id))
    body = content_in(doc["current"]["content"])
    exp = next(s for s in body["sections"] if s["key"] == "experience")
    exp["entries"][0]["lines"][1]["included"] = False
    v2 = env.client.post(f"{DOCS}/{doc['id']}/versions", headers=ada, json={"content": body}).json()
    vid = v2["current"]["id"]
    pdf = env.client.get(f"{DOCS}/{doc['id']}/versions/{vid}/export", headers=ada)
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    disposition = pdf.headers["content-disposition"]
    assert disposition.startswith('attachment; filename="Ada Lovelace - Resume - ')
    assert pdf.headers["cache-control"] == "private, no-store"
    reader = PdfReader(io.BytesIO(pdf.content))
    text = "\n".join(page.extract_text() for page in reader.pages)
    lines_out = text.splitlines()
    assert lines_out[0] == "Ada Lovelace"
    assert text.index("Summary") < text.index("Skills") < text.index("Experience")
    assert f"Built the billing API in {job.skills[0]}" in text
    assert "Mentored two new engineers" not in text  # excluded line
    assert "Page 1 of" in text
    docx = env.client.get(
        f"{DOCS}/{doc['id']}/versions/{vid}/export", headers=ada, params={"format": "docx"}
    )
    assert docx.status_code == 200
    assert docx.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert '.docx"; filename*=UTF-8' in docx.headers["content-disposition"]
    xml = zipfile.ZipFile(io.BytesIO(docx.content)).read("word/document.xml").decode()
    assert '<w:pStyle w:val="Heading1"/>' in xml and "Experience" in xml
    assert "Mentored two new engineers" not in xml
    # Exports are audited without content.
    with env.factory() as s:
        events = list(s.scalars(select(DocumentEvent).where(DocumentEvent.action == "export")))
        assert {e.detail for e in events} == {"pdf", "docx"}


# --- each application: resume and cover letter, two pages, PDF in the chat ---------------------


def test_prepare_makes_one_resume_and_one_letter_for_the_application(env: DocEnv) -> None:
    ada = env.user("ada@example.com")
    job = env.job_with_skills()
    env.profile(ada, job.skills[0])
    app = env.create(ada, job_id=str(job.id)).json()
    url = f"{DOCS}/applications/{app['id']}/prepare"
    made = env.client.post(url, headers=ada)
    assert made.status_code == 200, made.text
    assert [d["kind"] for d in made.json()] == ["resume", "cover_letter"]
    assert all(
        d["application_id"] == app["id"] and d["job_title"] == job.title for d in made.json()
    )
    again = env.client.post(url, headers=ada).json()
    assert [d["id"] for d in again] == [d["id"] for d in made.json()]
    letter = env.client.get(f"{DOCS}/{made.json()[1]['id']}", headers=ada).json()
    content = letter["current"]["content"]
    assert lines(content, "opening")[0]["text"] == f"Dear {app['company_name']} hiring team,"
    assert content["header"]["links"][0] == "ada@example.com"  # so employers can reply
    assert letter["pages"] == 1 and letter["max_pages"] == 2
    # Nothing is recorded as submitted: the user reviews first.
    assert env.client.get(f"{DOCS}/applications/{app['id']}", headers=ada).json() == []
    bob = env.user("bob@example.com")
    assert env.client.post(url, headers=bob).status_code == 404


def test_motivation_is_optional_and_yoruba_text_survives_in_both_files(env: DocEnv) -> None:
    ada = env.user("ada@example.com")
    job = env.job_with_skills()
    env.profile(ada, job.skills[0])
    name = "Adébáyọ̀ Ṣólá Ọlátúnjí"
    env.client.patch(f"{ME}/profile", headers=ada, json={"display_name": name})
    app = env.create(ada, job_id=str(job.id)).json()
    made = env.client.post(f"{DOCS}/applications/{app['id']}/prepare", headers=ada).json()
    letter = env.client.get(f"{DOCS}/{made[1]['id']}", headers=ada).json()

    def files(doc: dict[str, Any]) -> tuple[str, str]:
        url = f"{DOCS}/{doc['id']}/versions/{doc['current']['id']}/export"
        pdf = env.client.get(url, headers=ada, params={"format": "pdf"})
        word = env.client.get(url, headers=ada, params={"format": "docx"})
        assert pdf.status_code == word.status_code == 200
        reader = PdfReader(io.BytesIO(pdf.content))
        assert len(reader.pages) <= 2
        with zipfile.ZipFile(io.BytesIO(word.content)) as z:
            xml = z.read("word/document.xml").decode()
        return " ".join("".join(p.extract_text() for p in reader.pages).split()), xml

    # Not written: flagged in the app, and left out of the files altogether.
    assert "placeholder" in {c["kind"] for c in letter["claims"]}
    pdf, word = files(letter)
    assert "[" not in pdf and "in your own words" not in pdf + word
    # The PDF's built-in font has no dots below: plain letters, never "?".
    assert "Adébáyo Sólá Olátúnjí" in pdf and "?" not in pdf
    assert name in word  # Word keeps every mark

    # Written by the applicant: used exactly, and no longer flagged.
    body = content_in(letter["current"]["content"])
    [gap] = [
        i
        for s in body["sections"]
        for e in s["entries"]
        for i in e["lines"]
        if i["text"].startswith("[")
    ]
    gap["text"] = "I grew up in Ọ̀yọ́ and want to build payments that work there."
    saved = env.client.post(
        f"{DOCS}/{letter['id']}/versions", headers=ada, json={"content": body}
    ).json()
    assert "placeholder" not in {c["kind"] for c in saved["claims"]}
    pdf, word = files(saved)
    assert "I grew up in Oyo and want to build payments that work there." in pdf and "?" not in pdf
    assert gap["text"] in word


def test_no_pdf_is_longer_than_two_pages(env: DocEnv) -> None:
    ada = env.user("ada@example.com")
    env.profile(ada, "Python")
    for n in range(6):
        env.add_role(
            ada,
            title=f"Engineer {n}",
            company="Example Ltd",
            start_date=f"20{10 + n}-01-01",
            end_date=f"20{11 + n}-01-01",
            achievements=[f"Point {k} " + "word " * 25 for k in range(12)],
        )
    doc = env.doc(ada, kind="resume")
    assert doc["pages"] == 2  # generated to fit
    body = content_in(doc["current"]["content"])
    for section in body["sections"]:
        for e in section["entries"]:
            for item in e["lines"]:
                item["included"] = True
    long = env.client.post(
        f"{DOCS}/{doc['id']}/versions", headers=ada, json={"content": body}
    ).json()
    assert long["pages"] > 2
    export = f"{DOCS}/{doc['id']}/versions/{long['current']['id']}/export"
    for fmt in ("pdf", "docx"):
        refused = env.client.get(export, headers=ada, params={"format": fmt})
        assert refused.status_code == 422 and refused.json()["code"] == "too_long"
    fitted = env.client.post(f"{DOCS}/{doc['id']}/fit", headers=ada).json()
    assert fitted["pages"] == 2 and fitted["current"]["number"] == 3
    export = f"{DOCS}/{doc['id']}/versions/{fitted['current']['id']}/export"
    pdf = env.client.get(export, headers=ada)
    assert len(PdfReader(io.BytesIO(pdf.content)).pages) == 2
    # Already short enough: no needless version.
    same = env.client.post(f"{DOCS}/{doc['id']}/fit", headers=ada).json()
    assert same["current"]["number"] == 3


def test_a_pdf_is_sent_only_to_the_owners_chat_and_only_on_request(env: DocEnv) -> None:
    ada = env.linked_user()
    env.profile(ada, "Python")
    doc = env.doc(ada, kind="resume")
    url = f"{DOCS}/{doc['id']}/versions/{doc['current']['id']}/send"
    assert env.telegram.documents == []
    assert env.client.post(url, headers=ada).status_code == 204
    [(chat, name, content)] = env.telegram.documents
    assert (int(chat), name) == (1001, "Ada Lovelace - Resume.pdf")
    assert "Ada Lovelace" in PdfReader(io.BytesIO(content)).pages[0].extract_text()
    bob = env.user("bob@example.com")
    assert env.client.post(url, headers=bob).status_code == 404
    mine = env.doc(bob, kind="resume")
    unlinked = env.client.post(
        f"{DOCS}/{mine['id']}/versions/{mine['current']['id']}/send", headers=bob
    )
    assert unlinked.status_code == 409 and unlinked.json()["code"] == "no_active_channel"
    env.telegram.failures.append(TelegramError(BLOCKED, "bot was blocked by the user", status=403))
    failed = env.client.post(url, headers=ada)
    assert failed.status_code == 502 and "blocked" in failed.json()["detail"]
    for _ in range(18):
        assert env.client.post(url, headers=ada).status_code == 204
    assert env.client.post(url, headers=ada).status_code == 429
    with env.factory() as s:
        sent = s.scalars(select(DocumentEvent).where(DocumentEvent.action == "send"))
        assert {e.detail for e in sent} == {"telegram"}


# --- isolation, bot, export, deletion ----------------------------------------------------------


def test_users_cannot_reach_each_others_documents(env: DocEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    job = env.job_with_skills()
    doc = env.doc(ada, kind="resume", job_id=str(job.id))
    vid = doc["current"]["id"]
    app = env.create(ada, job_id=str(job.id)).json()
    for method, path, body in (
        ("GET", f"{DOCS}/{doc['id']}", None),
        ("PATCH", f"{DOCS}/{doc['id']}", {"title": "x"}),
        ("DELETE", f"{DOCS}/{doc['id']}", None),
        ("GET", f"{DOCS}/{doc['id']}/versions/{vid}", None),
        ("GET", f"{DOCS}/{doc['id']}/versions/{vid}/export", None),
        ("GET", f"{DOCS}/{doc['id']}/analysis", None),
        ("POST", f"{DOCS}/{doc['id']}/regenerate", None),
        (
            "POST",
            f"{DOCS}/{doc['id']}/versions",
            {"content": content_in(doc["current"]["content"])},
        ),
        ("GET", f"{DOCS}/applications/{app['id']}", None),
    ):
        response = env.client.request(method, path, headers=bob, json=body)
        assert response.status_code == 404, (method, path, response.text)
    assert env.client.get(DOCS, headers=bob).json() == []
    # Bob cannot attach Ada's version to his application, or copy her document.
    bob_app = env.create(bob, job_id=str(job.id)).json()
    stolen = env.client.put(
        f"{DOCS}/applications/{bob_app['id']}/resume", headers=bob, json={"version_id": vid}
    )
    assert stolen.status_code == 404
    copy = env.client.post(DOCS, headers=bob, json={"based_on_id": doc["id"]})
    assert copy.status_code == 404
    # Ada cannot create a document for Bob's application either.
    cross = env.client.post(DOCS, headers=ada, json={"application_id": bob_app["id"]})
    assert cross.status_code == 404
    assert env.client.get(f"{DOCS}/{doc['id']}", headers=ada).status_code == 200


def test_bot_documents_command_links_without_content(env: DocEnv) -> None:
    ada = env.linked_user()
    env.message("/documents")
    assert "No documents yet" in env.telegram.texts(1001)[-1]
    env.profile(ada, "Python")
    env.doc(ada, kind="resume", title="SECRET TITLE")
    env.doc(ada, kind="cover_letter")
    env.message("/documents")
    text = env.telegram.texts(1001)[-1]
    assert "1 resume(s) and 1 cover letter(s)" in text
    assert "SECRET" not in text and "billing" not in text and "Ada Lovelace" not in text
    markup = str(env.telegram.sent[-1]["reply_markup"])
    assert "/miniapp?start=documents" in markup and "web_app" in markup
    env.message("/help")
    assert "/documents" in env.telegram.texts(1001)[-1]
    env.message("/documents", tg=2002)  # unlinked chat sees nothing about Ada
    assert "resume(s)" not in env.telegram.texts(2002)[-1]


def test_export_audit_and_account_deletion(env: DocEnv) -> None:
    ada = env.user("ada@example.com")
    job = env.job_with_skills()
    env.profile(ada, job.skills[0])
    app = env.create(ada, job_id=str(job.id)).json()
    doc = env.doc(ada, kind="resume", application_id=app["id"])
    body = content_in(doc["current"]["content"])
    body["sections"][0]["entries"][0]["lines"][0]["text"] = "Private wording only in a version"
    v2 = env.client.post(f"{DOCS}/{doc['id']}/versions", headers=ada, json={"content": body}).json()
    env.client.put(
        f"{DOCS}/applications/{app['id']}/resume",
        headers=ada,
        json={"version_id": v2["current"]["id"]},
    )
    exported = env.client.get(f"{ME}/export", headers=ada).json()["career_documents"]
    assert len(exported["documents"]) == 1 and len(exported["versions"]) == 2
    assert "Private wording only in a version" in repr(exported["versions"])
    assert exported["application_documents"][0]["version_id"] == v2["current"]["id"]
    assert "Private" not in repr(exported["change_log"])
    gone = env.client.request("DELETE", ME, headers=ada, json={"password": PASSWORD})
    assert gone.status_code == 204
    for model in (CareerDocument, DocumentVersion, ApplicationDocument, DocumentEvent):
        assert env.count(model) == 0, model

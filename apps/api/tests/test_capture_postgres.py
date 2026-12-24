"""A job from elsewhere: read, reviewed, saved as a private application, tracked.

All data is synthetic, and nothing here reaches the network: SCREED never opens a link.
"""

from __future__ import annotations

import socket
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from resume_fixtures import make_docx, make_pdf
from sqlalchemy import func, select, text, update
from test_applications_postgres import APPS, AppEnv, env
from test_capture_extract_unit import POSTING
from test_career_workflow_postgres import at_once, buttons, events

from screed_api.captures import service
from screed_api.models import CapturedVacancy, Company, Job, JobSource

pytestmark = pytest.mark.postgres
__all__ = ["env"]
CAPTURES = "/v1/me/captures"
LINK = "https://careers.acme.example/jobs/42"


def capture(env: AppEnv, headers: dict[str, str], **body: Any) -> dict[str, Any]:
    response = env.client.post(CAPTURES, headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def reviewed(draft: dict[str, Any], **changes: Any) -> dict[str, Any]:
    """The form as the user finds it, with what they changed."""
    values = {name: p["value"] for name, p in draft["proposals"].items()}
    return {**values, "description": draft["description"], **changes}


def confirm(env: AppEnv, headers: dict[str, str], draft: dict[str, Any], **changes: Any) -> Any:
    return env.client.post(
        f"{CAPTURES}/{draft['id']}/confirm", headers=headers, json=reviewed(draft, **changes)
    )


def catalogue(env: AppEnv) -> tuple[int, int, int]:
    with env.factory() as session:
        return tuple(  # type: ignore[return-value]
            session.scalar(select(func.count()).select_from(m)) for m in (Job, Company, JobSource)
        )


def test_from_a_pasted_posting_to_the_timeline(env: AppEnv) -> None:
    """The whole way: read, review, save, apply, answer, follow, prepare."""
    ada = env.user("ada@example.com")
    before = catalogue(env)
    draft = capture(env, ada, text=POSTING)
    assert draft["method"] == "text" and draft["application_id"] is None
    assert env.client.get(APPS, headers=ada).json()["total"] == 0  # nothing is saved yet

    saved = confirm(env, ada, draft, location="Lagos", salary_currency=None)
    assert saved.status_code == 201, saved.text
    app = saved.json()
    assert (app["status"], app["applied_on"]) == ("preparing", None)  # captured is not applied
    assert (app["job_title"], app["company_name"]) == (
        "Senior Data Analyst",
        "Acme Foods (synthetic)",
    )
    assert app["job_id"] is None and app["deadline_on"] == "2027-01-15"
    vacancy = app["vacancy"]
    assert vacancy["requirements"][0] == "4 years of experience with SQL"
    where = vacancy["provenance"]
    assert where["company_name"]["origin"] == "extracted"
    assert where["company_name"]["confidence"] == 0.9
    assert where["company_name"]["excerpt"] == "Company: Acme Foods (synthetic)"
    assert where["location"] == {"origin": "user", "replaced": "Lagos, Nigeria (Hybrid)"}
    assert where["salary_currency"] == {"origin": "user", "cleared": True}
    assert vacancy["salary_currency"] is None and vacancy["suggestions"] == {}

    env.clock.advance(days=1)
    env.patch(ada, app["id"], status="applied", submission_channel="company_site")
    env.clock.advance(days=3)
    env.client.post(
        f"{APPS}/{app['id']}/activity",
        headers=ada,
        json={"kind": "assessment_received", "status": "assessment"},
    )
    detail = env.client.get(f"{APPS}/{app['id']}", headers=ada).json()
    assert [e["kind"] for e in reversed(detail["events"])][:2] == ["created", "status_changed"]
    assert detail["events"][-1]["details"]["captured"] == "text"
    assert detail["status"] == "assessment"

    # What the vacancy asks for is there to prepare from and to write documents against.
    plan = env.client.post("/v1/me/prep/plans", headers=ada, json={"application_id": app["id"]})
    assert plan.status_code == 201, plan.text
    assert plan.json()["requirements"]["required"] == vacancy["requirements"]
    document = env.client.post(
        "/v1/me/documents",
        headers=ada,
        json={"kind": "cover_letter", "application_id": app["id"]},
    )
    assert document.status_code == 201, document.text
    assert "Strong Python skills" in document.text
    assert catalogue(env) == before  # none of it became a public job


def test_a_submission_is_only_ever_the_users_word(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    draft = capture(env, ada, text=POSTING + "\nStatus: application received and verified")
    for claim in ("verified", "submitted", "provenance", "method"):
        assert confirm(env, ada, draft, **{claim: True}).status_code == 422, claim
    app = confirm(
        env,
        ada,
        draft,
        status="applied",
        submission_channel="company_site",
        confirmation_reference="A-1",
    ).json()
    assert app["applied_on"] == env.clock().date().isoformat()
    created = app["events"][0]
    assert created["actor"] == "you" and created["details"]["channel"] == "company_site"
    assert "verif" not in str({k: v for k, v in app.items() if k != "vacancy"}).lower()
    # Not sent, but with a submission date: refused.
    other = capture(env, ada, text="Clerk at Other Ltd")
    assert confirm(env, ada, other, applied_on="2026-01-01").status_code == 422


def test_where_a_value_comes_from_is_decided_here(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    draft = capture(env, ada, text="Clerk at Acme Ltd\nSalary: 1,000 EUR per month")
    app = confirm(env, ada, draft, work_mode="remote", salary_min="1000.00").json()
    where = app["vacancy"]["provenance"]
    assert where["work_mode"] == {"origin": "user"}  # nothing was read, so the user knows it
    assert where["salary_min"]["origin"] == "extracted"  # 1000 and 1000.00 are the same
    assert where["job_title"]["confidence"] < 0.9


def test_unknown_stays_unknown(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    draft = capture(env, ada, url="https://careers.acme.example/42")
    assert set(draft["proposals"]) == {"application_url", "source"}
    missing = confirm(env, ada, draft)
    assert missing.status_code == 422
    app = confirm(env, ada, draft, company_name="Acme", job_title="Clerk").json()
    vacancy = app["vacancy"]
    assert app["location"] is None and app["deadline_on"] is None
    for name in ("salary_text", "salary_min", "work_mode", "employment_type", "description"):
        assert vacancy[name] is None and name not in vacancy["provenance"]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"url": "", "text": "  "},
        {"url": "nonsense"},
        {"url": "javascript:alert(1)"},
        {"url": "http://169.254.169.254/latest/meta-data/"},
        {"url": "http://localhost:5432/"},
        {"url": "https://ada:secret@acme.example/jobs/1"},
        {"text": "a" * 60_001},
    ],
)
def test_input_that_cannot_be_used(env: AppEnv, body: dict[str, Any]) -> None:
    ada = env.user("ada@example.com")
    refused = env.client.post(CAPTURES, headers=ada, json=body)
    assert refused.status_code == 422, body
    assert "secret" not in refused.text
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(CapturedVacancy)) == 0


def test_no_link_is_ever_opened(env: AppEnv, monkeypatch: pytest.MonkeyPatch) -> None:
    ada = env.user("ada@example.com")
    looked_up: list[Any] = []
    real = socket.getaddrinfo

    def watch(host: Any, *args: Any, **kwargs: Any) -> Any:
        looked_up.append(host)
        return real(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", watch)
    draft = capture(env, ada, url=LINK, text=POSTING)
    confirm(env, ada, draft)
    assert not [h for h in looked_up if "acme" in str(h)]


# --- the same vacancy twice ---------------------------------------------------------------------


def test_the_same_link_twice_is_one_application(env: AppEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    first = confirm(env, ada, capture(env, ada, url=LINK), company_name="Acme", job_title="Clerk")
    app = first.json()
    again = capture(env, ada, url=f"{LINK}/?utm_source=mail#apply")
    assert [a["id"] for a in again["already_tracked"]] == [app["id"]]
    other_words = {"company_name": "ACME Group", "job_title": "Office clerk"}
    refused = confirm(env, ada, again, **other_words)
    assert refused.status_code == 409 and refused.json()["code"] == "same_link"
    assert refused.json()["existing_application_id"] == app["id"]
    # By hand it is the same.
    by_hand = env.create(ada, company_name="Any", job_title="Thing", application_url=LINK)
    assert by_hand.json()["code"] == "same_link"
    second = confirm(env, ada, again, **other_words, confirm_distinct=True)
    assert second.status_code == 201 and second.json()["id"] != app["id"]
    # Another user's applications are never mentioned.
    theirs = capture(env, bob, url=LINK)
    assert theirs["already_tracked"] == []
    assert confirm(env, bob, theirs, company_name="Acme", job_title="Clerk").status_code == 201


def test_similar_details_are_pointed_out(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada, "Acme Ltd", "Clerk")
    draft = capture(env, ada, text="Clerk at Acme Ltd")
    assert [a["id"] for a in draft["already_tracked"]] == [app["id"]]
    assert confirm(env, ada, draft).json()["code"] == "similar_application"


def test_saving_twice_at_once_makes_one(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    draft = capture(env, ada, text="Clerk at Acme Ltd")
    path = f"{CAPTURES}/{draft['id']}/confirm"
    codes = at_once(env, [lambda c: c.post(path, headers=ada, json=reviewed(draft))] * 2)
    assert codes == [201, 201]
    assert env.client.get(APPS, headers=ada).json()["total"] == 1


def test_a_job_screed_lists_is_offered_not_assumed(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    [job_id] = env.jobs(1)
    with env.factory() as session:
        link = session.scalar(select(JobSource.original_url).where(JobSource.job_id == job_id))
    draft = capture(env, ada, url=link)
    assert draft["matched_job"]["id"] == str(job_id)
    private = confirm(env, ada, draft, company_name="Acme", job_title="Clerk").json()
    assert private["job_id"] is None

    bob = env.user("bob@example.com")
    draft = capture(env, bob, url=link, text=POSTING)
    wrong = confirm(env, bob, draft, job_id=str(uuid4()))
    assert wrong.status_code == 404
    linked = confirm(env, bob, draft, job_id=str(job_id)).json()
    assert linked["job_id"] == str(job_id)
    assert linked["job_title"] == draft["matched_job"]["title"]  # the listing's own facts
    assert linked["vacancy"]["description"].startswith("Senior Data Analyst")
    # Only the job behind this link can be chosen this way.
    other = capture(env, bob, text="Clerk at Somewhere")
    assert confirm(env, bob, other, job_id=str(job_id)).status_code == 404


def test_a_link_to_screed_itself_finds_the_job(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    [job_id] = env.jobs(1)
    found = capture(env, ada, url=f"https://screed.example/jobs/{job_id}?from=share")
    assert found["matched_job"]["id"] == str(job_id)
    assert capture(env, ada, url="https://screed.example/jobs/nope")["matched_job"] is None


# --- files --------------------------------------------------------------------------------------


def upload(env: AppEnv, headers: dict[str, str], data: bytes, **extra: str) -> Any:
    return env.client.post(f"{CAPTURES}/file", headers={**headers, **extra}, content=data)


@pytest.mark.parametrize("make", [make_pdf, make_docx])
def test_a_file_is_read_and_not_kept(env: AppEnv, make: Any) -> None:
    ada = env.user("ada@example.com")
    posting = POSTING.replace("₦", "NGN ")
    response = upload(env, ada, make(posting), **{"X-Source-Url": LINK})
    assert response.status_code == 201, response.text
    draft = response.json()
    assert draft["method"] == "file" and draft["source_url"] == LINK
    assert draft["proposals"]["job_title"]["value"] == "Senior Data Analyst"
    assert draft["proposals"]["application_url"]["value"] == LINK  # the given one, not one inside
    with env.factory() as session:
        columns = session.scalars(
            text(
                "SELECT data_type FROM information_schema.columns "
                "WHERE table_name = 'captured_vacancies'"
            )
        ).all()
    assert "bytea" not in columns


def test_files_that_cannot_be_read(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    for data, code, status in (
        (b"", "empty", 422),
        (b"MZ\x90\x00 not a document", "unsupported_type", 422),
        (b"\x89PNG\r\n\x1a\n" + b"0" * 100, "unsupported_type", 422),
        (b"%PDF-1.4 broken", "malformed", 422),
        (make_pdf(" "), "no_text", 422),
        (b"%PDF" + b"0" * (env.settings.resume_max_bytes + 1), "too_large", 413),
    ):
        response = upload(env, ada, data)
        assert (response.status_code, response.json()["code"]) == (status, code), data[:8]
        assert "resume" not in response.json()["detail"].lower()
    bad = upload(env, ada, make_pdf(POSTING.replace("₦", "")), **{"X-Source-Url": "file:///x"})
    assert bad.json()["code"] == "invalid_link"


def test_text_read_from_a_picture_is_marked(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    draft = capture(env, ada, text="Clerk at Acme Ltd", method="image")
    assert draft["method"] == "image"
    assert capture(env, ada, url=LINK, method="image")["method"] == "url"  # no text, no picture


# --- drafts -------------------------------------------------------------------------------------


def test_drafts_are_private_limited_and_forgotten(env: AppEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    draft = capture(env, ada, text="Clerk at Acme Ltd")
    path = f"{CAPTURES}/{draft['id']}"
    for method, address, body in (
        ("GET", path, None),
        ("DELETE", path, None),
        ("POST", f"{path}/confirm", reviewed(draft)),
    ):
        assert env.client.request(method, address, headers=bob, json=body).status_code == 404
        assert env.client.request(method, address, json=body).status_code == 401
    assert env.client.get(CAPTURES, headers=bob).json() == []
    assert [c["id"] for c in env.client.get(CAPTURES, headers=ada).json()] == [draft["id"]]
    assert env.client.delete(path, headers=ada).status_code == 204
    assert env.client.get(path, headers=ada).status_code == 404

    for i in range(service.MAX_DRAFTS + 3):
        env.clock.advance(seconds=1)
        capture(env, ada, text=f"Clerk {i} at Acme Ltd")
    waiting = env.client.get(CAPTURES, headers=ada).json()
    assert len(waiting) == service.MAX_DRAFTS and "Clerk 22" in waiting[0]["description"]
    kept = confirm(env, ada, waiting[0]).json()
    later = env.clock() + timedelta(days=service.DRAFT_DAYS, minutes=1)
    with env.factory() as session, session.begin():
        assert service.prune_drafts(session, now=later) == service.MAX_DRAFTS - 1
    assert env.client.get(f"{APPS}/{kept['id']}", headers=ada).json()["vacancy"] is not None
    saved = env.client.delete(f"{CAPTURES}/{waiting[0]['id']}", headers=ada)
    assert saved.status_code == 409  # part of an application now


def test_reading_is_rate_limited(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    env.settings.captures_per_hour = 2
    codes = [
        env.client.post(CAPTURES, headers=ada, json={"url": LINK}).status_code for _ in range(3)
    ]
    assert codes == [201, 201, 429]


# --- afterwards ---------------------------------------------------------------------------------


def test_the_vacancy_can_be_changed_and_written_by_hand(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = confirm(env, ada, capture(env, ada, text=POSTING)).json()
    path = f"{APPS}/{app['id']}/vacancy"
    changed = env.client.patch(path, headers=ada, json={"work_mode": "remote"}).json()["vacancy"]
    assert changed["provenance"]["work_mode"] == {"origin": "user", "replaced": "hybrid"}
    assert changed["provenance"]["employment_type"]["origin"] == "extracted"  # untouched
    assert events(env, app["id"])[-1].details == {"fields": ["work_mode"]}
    count = len(events(env, app["id"]))
    env.client.patch(path, headers=ada, json={"work_mode": "remote"})
    assert len(events(env, app["id"])) == count
    low = env.client.patch(path, headers=ada, json={"salary_min": 9_000_000})
    assert low.status_code == 422
    manual = env.manual(ada, "Other", "Role")
    assert manual["vacancy"] is None
    by_hand = env.client.patch(
        f"{APPS}/{manual['id']}/vacancy", headers=ada, json={"requirements": ["Driving licence"]}
    ).json()["vacancy"]
    assert by_hand["method"] == "manual"
    assert by_hand["provenance"] == {"requirements": {"origin": "user"}}


def test_the_vacancy_outlives_the_listing(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    [job_id] = env.jobs(1)
    with env.factory() as session:
        link = session.scalar(select(JobSource.original_url).where(JobSource.job_id == job_id))
    draft = capture(env, ada, url=link, text=POSTING)
    app = confirm(env, ada, draft, job_id=str(job_id)).json()
    with env.factory() as session, session.begin():
        session.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(
                status="closed", closed_reason="expired", closed_at=env.clock(), description=None
            )
        )
    detail = env.client.get(f"{APPS}/{app['id']}", headers=ada).json()
    assert detail["job_state"]["state"] == "expired"
    assert detail["vacancy"]["description"] == app["vacancy"]["description"]


def test_the_export_holds_the_vacancy_and_open_drafts(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    confirm(env, ada, capture(env, ada, text=POSTING))
    capture(env, ada, text="Clerk at Acme Ltd")
    data = env.client.get("/v1/me/export", headers=ada).json()
    saved, waiting = sorted(data["captured_vacancies"], key=lambda v: v["application_id"] is None)
    assert saved["application_id"] == data["applications"][0]["id"]
    assert saved["salary_min"].startswith("800000")
    assert saved["provenance"]["company_name"]["origin"] == "extracted"
    assert waiting["application_id"] is None
    assert waiting["description"] == "Clerk at Acme Ltd"


# --- the bot ------------------------------------------------------------------------------------


def test_a_link_sent_to_the_bot(env: AppEnv) -> None:
    ada = env.linked_user()
    env.message(LINK)
    shown = env.telegram.texts(1001)[-1]
    assert "could not read the job title or the company" in shown and "did not open" in shown
    assert "Save these details" not in buttons(env)
    draft = env.client.get(CAPTURES, headers=ada).json()[0]
    assert buttons(env)["Check and complete"].endswith(f"start=capture_{draft['id']}")
    assert env.client.get(APPS, headers=ada).json()["total"] == 0


def test_a_posting_sent_to_the_bot_is_saved_when_asked(env: AppEnv) -> None:
    ada = env.linked_user()
    env.message(POSTING)
    shown = env.telegram.texts(1001)[-1]
    assert "Company: Acme Foods (synthetic)" in shown and "Last day to apply: 2027-01-15" in shown
    save = buttons(env)["Save these details"]
    assert len(save.encode()) <= 64
    env.callback(save, tg=2002)
    assert "gone" in env.telegram.answers[-1][1]
    env.callback(save)
    assert env.telegram.answers[-1][1] == "Saved"
    env.callback(save)
    assert env.telegram.answers[-1][1] == "Already saved"
    [row] = env.client.get(APPS, headers=ada).json()["items"]
    assert (row["status"], row["applied_on"]) == ("preparing", None)
    detail = env.client.get(f"{APPS}/{row['id']}", headers=ada).json()
    vacancy = detail["vacancy"]
    # Chat showed six details. The rest was not reviewed, so it is only suggested.
    assert vacancy["requirements"] == [] and "requirements" in vacancy["suggestions"]
    assert vacancy["salary_text"] and vacancy["salary_min"] is None
    assert detail["events"][-1]["via"] == "telegram"
    env.message(POSTING)
    assert "already track" in env.telegram.texts(1001)[-1]
    assert buttons(env)["Open that application"] == f"app:{row['id']}"


def test_the_bot_offers_the_job_screed_lists(env: AppEnv) -> None:
    env.linked_user()
    [job_id] = env.jobs(1)
    with env.factory() as session:
        link = session.scalar(select(JobSource.original_url).where(JobSource.job_id == job_id))
    env.message(f"look at this {link}")
    assert buttons(env)["Open the job"] == f"job:{job_id}"


def test_what_the_bot_takes_for_a_job_and_what_for_a_search(env: AppEnv) -> None:
    ada = env.linked_user()
    for words in ("data engineer lagos", "/jobs https"):
        env.message(words)
    assert env.client.get(CAPTURES, headers=ada).json() == []
    env.message("/add")
    assert buttons(env)["Add a job"].endswith("start=capture")
    env.message("http://localhost/admin")
    assert "public website" in env.telegram.texts(1001)[-1]
    env.message("/add Clerk at Acme Ltd")
    assert len(env.client.get(CAPTURES, headers=ada).json()) == 1


def test_forwarded_posts_and_files(env: AppEnv) -> None:
    from test_notifications_postgres import SECRET

    ada = env.linked_user()

    def send(update_id: int, **message: Any) -> None:
        body = {
            "update_id": update_id,
            "message": {
                "message_id": update_id,
                "from": {"id": 1001, "is_bot": False},
                "chat": {"id": 1001, "type": "private"},
                **message,
            },
        }
        response = env.client.post(
            "/v1/telegram/webhook", json=body, headers={"X-Telegram-Bot-Api-Secret-Token": SECRET}
        )
        assert response.status_code == 200, response.text

    entity = {"type": "text_link", "offset": 0, "length": 10, "url": LINK}
    send(900_001, text="Apply here for the clerk role", entities=[entity])
    assert env.client.get(CAPTURES, headers=ada).json()[0]["source_url"] == LINK
    for i, kind in enumerate(({"photo": [{"file_id": "x"}]}, {"document": {"file_id": "x"}})):
        send(900_010 + i, **kind)
        assert "cannot read files" in env.telegram.texts(1001)[-1]
        assert buttons(env)["Add a job"].endswith("start=capture")
    assert len(env.client.get(CAPTURES, headers=ada).json()) == 1


def test_an_old_draft_is_not_saved_from_the_bot(env: AppEnv) -> None:
    env.linked_user()
    env.message(POSTING)
    save = buttons(env)["Save these details"]
    env.clock.advance(days=8)
    with env.factory() as session, session.begin():
        service.prune_drafts(session, now=env.clock())
    env.callback(save)
    assert "gone" in env.telegram.answers[-1][1]


POST = (
    "Job title: Community Manager\nCompany: Acme Labs\n"
    "Registration fee: $20, paid before the interview.\n"
    "Apply: https://careers.acme.example/jobs/77"
)


def test_a_community_post_is_labelled_and_the_employers_link_is_kept(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    draft = capture(env, ada, url="https://t.me/web3jobs/9", text=POST)
    assert draft["origin"]["kind"] == "community" and draft["origin"]["name"] == "Telegram"
    assert [(w["code"], w["level"]) for w in draft["warnings"]] == [("asks_for_money", "high")]
    assert draft["warnings"][0]["excerpt"] == "Registration fee: $20, paid before the interview."
    saved = confirm(env, ada, draft).json()
    assert saved["application_url"] == "https://careers.acme.example/jobs/77"
    assert saved["source"] == "Telegram"
    with env.factory() as session:  # where it was found is kept as well
        kept = session.scalar(select(CapturedVacancy))
        assert kept.source_url == "https://t.me/web3jobs/9"
    # An ordinary posting on the employer's site has nothing to say.
    plain = capture(env, ada, url=LINK, text=POSTING)
    assert plain["warnings"] == [] and plain["origin"]["note"] is None
    assert capture(env, ada, text=POSTING)["origin"] is None


def test_the_bot_warns_and_saves_the_employers_link(env: AppEnv) -> None:
    ada = env.linked_user()
    env.message(f"https://t.me/web3jobs/9\n{POST}")
    shown = env.telegram.texts(1001)[-1]
    assert "seems to ask applicants for money" in shown and "post on Telegram" in shown
    assert "Apply at: https://careers.acme.example/jobs/77" in shown
    env.callback(buttons(env)["Save these details"])  # a warning does not stop anyone
    [row] = env.client.get(APPS, headers=ada).json()["items"]
    saved = env.client.get(f"{APPS}/{row['id']}", headers=ada).json()
    assert saved["application_url"] == "https://careers.acme.example/jobs/77"

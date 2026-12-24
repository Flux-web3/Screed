"""Contacts, logged activity, corrections and the calendar.

All data is synthetic: jobs come from the fixture boards, Telegram is a fake.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text, update
from test_applications_postgres import APPS, AppEnv, env, iso
from test_career_workflow_postgres import at_once, buttons, events

from screed_api.models import Application, ApplicationContact, ApplicationEvent, Job

pytestmark = pytest.mark.postgres
__all__ = ["env"]


def call(env: AppEnv, headers: dict[str, str], app_id: str, path: str, **body: Any) -> Any:
    return env.client.post(f"{APPS}/{app_id}/{path}", headers=headers, json=body)


def log(env: AppEnv, headers: dict[str, str], app_id: str, kind: str, **body: Any) -> Any:
    response = call(env, headers, app_id, "activity", kind=kind, **body)
    assert response.status_code == 201, response.text
    return response.json()


def entry(detail: dict[str, Any], kind: str) -> dict[str, Any]:
    return next(e for e in detail["events"] if e["kind"] == kind)


# --- contacts ---------------------------------------------------------------------------------


def test_an_application_has_several_contacts(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada, contacts=[{"name": "Grace", "role": "recruiter"}])
    assert [c["name"] for c in app["contacts"]] == ["Grace"]
    env.clock.advance(minutes=1)
    two = call(env, ada, app["id"], "contacts", email="hiring@acme.example", role="hiring_manager")
    assert two.status_code == 201
    assert [c["role"] for c in two.json()["contacts"]] == ["recruiter", "hiring_manager"]
    second = two.json()["contacts"][1]
    path = f"{APPS}/{app['id']}/contacts/{second['id']}"
    changed = env.client.patch(path, headers=ada, json={"name": "Alan", "phone": "+234 1"}).json()
    assert (changed["contacts"][1]["name"], changed["contacts"][1]["email"]) == (
        "Alan",
        "hiring@acme.example",
    )
    for body in ({}, {"note": "someone"}, {"name": "  "}, {"email": "not-an-address"}):
        assert call(env, ada, app["id"], "contacts", **body).status_code == 422, body
    nobody = {"name": None, "email": None, "phone": None}
    assert env.client.patch(path, headers=ada, json=nobody).status_code == 422
    # The history says that a contact was added, never who it is.
    with env.factory() as session:
        stored = str(session.execute(select(ApplicationEvent.details)).all())
    assert "Alan" not in stored and "acme.example" not in stored and "hiring_manager" in stored


def test_deleting_a_contact_leaves_no_trace_of_the_person(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada, contacts=[{"name": "Grace Hopper"}])
    contact = app["contacts"][0]["id"]
    with env.factory() as session, session.begin():  # as 0018 leaves an older application
        session.execute(update(Application).values(contact_name="Grace Hopper"))
    logged = log(env, ada, app["id"], "call", contact_id=contact, note="Asked about the start date")
    assert entry(logged, "call")["contact_id"] == contact
    gone = env.client.delete(f"{APPS}/{app['id']}/contacts/{contact}", headers=ada).json()
    assert gone["contacts"] == [] and entry(gone, "call")["contact_id"] is None
    assert entry(gone, "call")["note"] == "Asked about the start date"
    with env.factory() as session:
        assert session.scalar(select(ApplicationContact)) is None
        assert session.scalar(select(Application.contact_name)) is None
    assert "Grace" not in env.client.get("/v1/me/export", headers=ada).text


def test_contacts_have_a_limit(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada, contacts=[{"name": f"P{i}"} for i in range(10)])
    for i in range(10):
        assert call(env, ada, app["id"], "contacts", name=f"Q{i}").status_code == 201
    full = call(env, ada, app["id"], "contacts", name="One too many")
    assert full.status_code == 409 and full.json()["code"] == "contact_limit"


# --- activity ---------------------------------------------------------------------------------


def test_activity_is_kept_in_the_order_it_happened(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada)
    created = env.clock()
    env.clock.advance(days=6)
    log(env, ada, app["id"], "call", occurred_at=iso(created + timedelta(days=5)))
    env.clock.advance(minutes=1)
    log(env, ada, app["id"], "email", direction="received", occurred_at=iso(created + timedelta(2)))
    env.clock.advance(minutes=1)
    detail = log(env, ada, app["id"], "note", note="Thinking about it")
    assert [e["kind"] for e in detail["events"]] == ["note", "call", "email", "created"]
    email = entry(detail, "email")
    assert email["details"] == {"direction": "received"}
    assert email["occurred_at"][:10] == (created + timedelta(2)).date().isoformat()
    assert email["created_at"] > email["occurred_at"]  # both the day and when it was written down
    assert email["actor"] == "you" and email["via"] == "web"
    assert detail["status"] == "applied"  # recording something moves nothing by itself


def test_an_application_sent_earlier_is_filed_under_that_day(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    day = (env.clock() - timedelta(days=10)).date()
    app = env.manual(ada, applied_on=day.isoformat())
    late = env.manual(ada, "Other", "Role", status="preparing")
    call_day = iso(env.clock() - timedelta(days=4))
    for one in (app["id"], late["id"]):
        env.patch(ada, one, status="applied", applied_on=day.isoformat())
        detail = log(env, ada, one, "call", occurred_at=call_day)
        sent = next(e for e in detail["events"] if e["to_status"] == "applied")
        assert sent["occurred_at"][:10] == day.isoformat()
        assert sent["created_at"][:10] == env.clock().date().isoformat()
        kinds = [e["kind"] for e in detail["events"]]
        assert kinds.index("call") < kinds.index(sent["kind"])


def test_activity_can_move_the_application_in_the_same_step(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada)
    env.clock.advance(days=3)
    when = env.clock() - timedelta(days=1)
    detail = log(
        env, ada, app["id"], "assessment_received", occurred_at=iso(when), status="assessment"
    )
    assert detail["status"] == "assessment"
    assert detail["first_response_at"] == detail["status_changed_at"]
    assert (
        entry(detail, "status_changed")["occurred_at"]
        == entry(detail, "assessment_received")["occurred_at"]
    )
    for kind in ("assessment_started", "assessment_completed"):
        log(env, ada, app["id"], kind)
    offer = log(env, ada, app["id"], "offer_received", status="offer")
    assert offer["status"] == "offer"
    assert log(env, ada, app["id"], "offer_accepted")["status"] == "offer"


def test_activity_that_cannot_be_right_is_refused(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app, other = env.manual(ada), env.manual(ada, "Other", "Role", contacts=[{"name": "X"}])
    future = iso(env.clock() + timedelta(days=1))
    for body in (
        {"kind": "hired"},
        {"kind": "status_changed"},  # only SCREED writes these
        {"kind": "created"},
        {"kind": "note"},
        {"kind": "call", "occurred_at": future},
        {"kind": "call", "occurred_at": "2026-01-01T10:00:00"},
        {"kind": "offer_received", "direction": "sent"},
        {"kind": "call", "verified": True},
    ):
        assert call(env, ada, app["id"], "activity", **body).status_code == 422, body
    for link in (
        {"contact_id": other["contacts"][0]["id"]},  # of another application
        {"interview_id": str(uuid4())},
        {"document_id": str(uuid4())},
    ):
        assert call(env, ada, app["id"], "activity", kind="call", **link).status_code == 404, link
    assert len(events(env, app["id"])) == 1
    env.client.post(f"{APPS}/{app['id']}/archive", headers=ada)
    assert call(env, ada, app["id"], "activity", kind="call").json()["code"] == "archived"


def test_activity_links_to_an_interview_and_a_document(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada)
    soon = iso(env.clock() + timedelta(days=2))
    planned = call(env, ada, app["id"], "interviews", scheduled_at=soon).json()
    interview = planned["interviews"][0]["id"]
    document = env.client.post(
        "/v1/me/documents", headers=ada, json={"kind": "resume", "application_id": app["id"]}
    )
    assert document.status_code == 201, document.text
    detail = log(
        env,
        ada,
        app["id"],
        "email",
        direction="sent",
        interview_id=interview,
        document_id=document.json()["id"],
    )
    assert entry(detail, "email")["details"] == {
        "direction": "sent",
        "interview_id": interview,
        "document_id": document.json()["id"],
    }


def test_an_assessment_with_a_due_date_is_one_from_start_to_end(env: AppEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada, status="preparing")
    due = env.clock() + timedelta(days=2)
    body = {"scheduled_at": iso(due), "kind": "assessment"}
    planned = call(env, ada, app["id"], "interviews", **body).json()
    assert planned["status"] == "assessment"  # not "interview"
    assert entry(planned, "assessment_scheduled")["details"]["type"] == "assessment"
    env.clock.advance(days=1, minutes=5)
    assert env.deliver_reminders().sent == 1
    assert "Assessment reminder" in env.telegram.texts(1001)[-1]
    path = f"{APPS}/{app['id']}/interviews/{planned['interviews'][0]['id']}"
    done = env.client.patch(path, headers=ada, json={"status": "completed"}).json()
    assert done["events"][0]["kind"] == "assessment_completed"
    # An interview afterwards moves it on; an assessment never moves it back.
    later = {"scheduled_at": iso(due + timedelta(days=5))}
    assert call(env, ada, app["id"], "interviews", **later).json()["status"] == "interview"
    more = {"scheduled_at": iso(due + timedelta(days=6)), "kind": "assessment"}
    assert call(env, ada, app["id"], "interviews", **more).json()["status"] == "interview"


# --- corrections ------------------------------------------------------------------------------


def fix(env: AppEnv, headers: dict[str, str], app_id: str, event_id: str, **body: Any) -> Any:
    return call(env, headers, app_id, f"events/{event_id}/correct", **body)


def test_a_correction_keeps_what_was_said_before(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada, contacts=[{"name": "Grace"}])
    env.clock.advance(days=5)
    first_day, right_day = env.clock() - timedelta(days=1), env.clock() - timedelta(days=3)
    detail = log(env, ada, app["id"], "call", occurred_at=iso(first_day), note="Talked to HR")
    call_id = entry(detail, "call")["id"]
    raw = [(e.id, e.note, e.occurred_at, e.kind) for e in events(env, app["id"])]
    env.clock.advance(minutes=1)
    fixed = fix(
        env,
        ada,
        app["id"],
        call_id,
        occurred_at=iso(right_day),
        note="Talked to Grace",
        contact_id=app["contacts"][0]["id"],
    ).json()
    now = entry(fixed, "call")
    assert (now["note"], now["original_note"]) == ("Talked to Grace", "Talked to HR")
    assert now["occurred_at"][:10] == right_day.date().isoformat()
    assert now["original_occurred_at"][:10] == first_day.date().isoformat()
    assert now["contact_id"] == app["contacts"][0]["id"] and len(now["corrections"]) == 1
    assert "correction" not in [e["kind"] for e in fixed["events"]]  # shown with its entry
    # Only the given field changes, and the first row is untouched in the database.
    env.clock.advance(minutes=1)
    again = entry(fix(env, ada, app["id"], call_id, note=None).json(), "call")
    assert again["note"] is None and again["contact_id"] == app["contacts"][0]["id"]
    assert [c["note"] for c in again["corrections"]] == ["Talked to Grace", None]
    stored = [(e.id, e.note, e.occurred_at, e.kind) for e in events(env, app["id"])]
    assert stored[: len(raw)] == raw and [e[3] for e in stored[len(raw) :]] == ["correction"] * 2
    # Saying the same again adds nothing.
    fix(env, ada, app["id"], call_id, note=None)
    assert len(events(env, app["id"])) == len(stored)


def test_an_entry_can_be_taken_back_and_brought_back(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada)
    call_id = entry(log(env, ada, app["id"], "call", note="Wrong company"), "call")["id"]
    taken = entry(fix(env, ada, app["id"], call_id, retracted=True).json(), "call")
    assert taken["retracted"] is True and taken["note"] == "Wrong company"
    back = entry(fix(env, ada, app["id"], call_id, retracted=False).json(), "call")
    assert back["retracted"] is False and len(back["corrections"]) == 2


def test_correcting_the_date_of_a_status_change_corrects_the_application(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada)
    env.clock.advance(days=6)
    moved = env.patch(ada, app["id"], status="rejected", status_note="By email").json()
    change = entry(moved, "status_changed")["id"]
    real = env.clock() - timedelta(days=4)
    fixed = fix(env, ada, app["id"], change, occurred_at=iso(real)).json()
    assert fixed["status_changed_at"][:10] == real.date().isoformat()
    assert fixed["first_response_at"][:10] == real.date().isoformat()
    assert entry(fixed, "status_changed")["note"] == "By email"
    undo = fix(env, ada, app["id"], change, retracted=True)
    assert undo.status_code == 409 and undo.json()["code"] == "not_correctable"


def test_what_screed_recorded_itself_cannot_be_rewritten(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app, other = env.manual(ada), env.manual(ada, "Other", "Role")
    created = entry(app, "created")
    assert created["correctable"] is False
    refused = fix(env, ada, app["id"], created["id"], note="x")
    assert refused.status_code == 409 and refused.json()["code"] == "not_correctable"
    note = entry(log(env, ada, app["id"], "note", note="One"), "note")["id"]
    fix(env, ada, app["id"], note, note="Two")
    correction = events(env, app["id"])[-1]
    assert correction.kind == "correction"
    assert fix(env, ada, app["id"], str(correction.id), note="x").status_code == 404
    assert fix(env, ada, other["id"], note, note="x").status_code == 404  # another application's
    future = iso(env.clock() + timedelta(days=1))
    assert fix(env, ada, app["id"], note, occurred_at=future).status_code == 422
    assert fix(env, ada, app["id"], note, occurred_at=None).status_code == 422
    assert fix(env, ada, app["id"], note, kind="offer_received").status_code == 422


def test_simultaneous_corrections_run_one_after_the_other(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada)
    note = entry(log(env, ada, app["id"], "note", note="First"), "note")["id"]
    path = f"{APPS}/{app['id']}/events/{note}/correct"
    codes = at_once(env, [lambda c: c.post(path, headers=ada, json={"note": "Same"})] * 2)
    assert codes == [200, 200]
    assert [e.kind for e in events(env, app["id"])] == ["created", "note", "correction"]


def test_the_database_refuses_a_correction_of_nothing(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    env.manual(ada)
    with env.factory() as session, pytest.raises(Exception, match="correction_link"):
        session.execute(text("UPDATE application_events SET kind = 'correction'"))


# --- all applications together -----------------------------------------------------------------


def test_one_timeline_over_all_applications(env: AppEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    env.manual(bob, "Bob Ltd", "Secret")
    app = env.manual(ada, source="LinkedIn")
    other = env.manual(ada, "Globex", "Designer")
    start = env.clock()
    env.clock.advance(days=5)
    log(env, ada, app["id"], "call", occurred_at=iso(start + timedelta(days=1)), note="First")
    early = log(env, ada, other["id"], "email", occurred_at=iso(start + timedelta(days=2)))
    log(env, ada, app["id"], "note", note="Latest")

    def feed(**params: Any) -> dict[str, Any]:
        response = env.client.get(f"{APPS}/activity", headers=ada, params=params)
        assert response.status_code == 200, response.text
        return response.json()

    def shown(**params: Any) -> list[tuple[str, str]]:
        return [(i["kind"], i["company_name"]) for i in feed(**params)["items"]]

    assert shown(kind=["call", "email", "note"]) == [
        ("note", app["company_name"]),
        ("email", "Globex"),
        ("call", app["company_name"]),
    ]
    assert "Bob" not in str(feed()) and feed()["total"] == 5
    # A corrected date moves the entry, also across a filter and a page.
    email = entry(early, "email")["id"]
    fix(env, ada, other["id"], email, occurred_at=iso(start + timedelta(hours=2)))
    assert [k for k, _ in shown(kind=["call", "email"])] == ["call", "email"]
    assert shown(since=iso(start + timedelta(days=1)), kind=["call", "email"])[0][0] == "call"
    assert feed(since=iso(start + timedelta(days=1)), kind=["call", "email"])["total"] == 1
    assert [k for k, _ in shown(kind=["call", "email"], limit=1, offset=1)] == ["email"]
    assert len(feed(kind=["email"])["items"][0]["corrections"]) == 1
    assert {c for _, c in shown(q="globex")} == {"Globex"}
    assert {c for _, c in shown(source="linkedin")} == {app["company_name"]}
    env.client.post(f"{APPS}/{other['id']}/archive", headers=ada)
    assert "Globex" not in str(feed()) and "Globex" in str(feed(archived=True))
    for bad in ({"kind": "hired"}, {"since": "2026-01-01T00:00:00"}, {"limit": 101}):
        assert env.client.get(f"{APPS}/activity", headers=ada, params=bad).status_code == 422
    assert env.client.get(f"{APPS}/activity").status_code == 401


# --- the calendar -----------------------------------------------------------------------------


def month(env: AppEnv, headers: dict[str, str], days: int = 30, back: int = 5) -> list[Any]:
    response = env.client.get(
        f"{APPS}/calendar",
        headers=headers,
        params={
            "start": iso(env.clock() - timedelta(days=back)),
            "end": iso(env.clock() + timedelta(days=days)),
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_the_calendar_holds_everything_with_a_date(env: AppEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    now = env.clock()
    app = env.manual(ada, next_follow_up_at=iso(now + timedelta(days=3)), follow_up_note="Ask")
    call(env, ada, app["id"], "interviews", scheduled_at=iso(now + timedelta(days=5)))
    call(
        env,
        ada,
        app["id"],
        "interviews",
        scheduled_at=iso(now + timedelta(days=4)),
        kind="assessment",
    )
    call(env, ada, app["id"], "reminders", remind_at=iso(now + timedelta(days=6)), note="Read")
    last_day = (now + timedelta(days=2)).date().isoformat()
    plan = env.manual(ada, "Later Ltd", "Clerk", status="preparing", deadline_on=last_day)
    [listed, saved] = env.jobs(2)
    with env.factory() as session, session.begin():
        for job, days in ((listed, 7), (saved, 8)):
            closes = now + timedelta(days=days)
            session.execute(update(Job).where(Job.id == job).values(closes_at=closes))
    env.create(ada, job_id=str(listed), status="interested")
    env.client.put(f"/v1/me/saved-jobs/{saved}", headers=ada)

    found = month(env, ada)
    assert [i["kind"] for i in found] == [
        "deadline",
        "follow_up",
        "assessment",
        "interview",
        "reminder",
        "deadline",
        "saved_deadline",
    ]
    assert found[0]["on"] == last_day and found[0]["at"] is None
    assert found[1]["note"] == "Ask" and found[1]["application_id"] == app["id"]
    assert found[6]["application_id"] is None and found[6]["job_id"] == str(saved)
    assert month(env, bob) == []

    # Sent: the last day to apply is over. Closed: nothing is due any more.
    env.patch(ada, plan["id"], status="applied")
    env.patch(ada, app["id"], status="rejected")
    assert [i["kind"] for i in month(env, ada)] == ["deadline", "saved_deadline"]
    overview = env.client.get(f"{APPS}/overview", headers=ada).json()
    assert overview["deadlines"] == []  # the listing's own date is in the calendar only


def test_a_past_interview_stays_in_the_calendar(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada)
    when = iso(env.clock() + timedelta(days=1))
    planned = call(env, ada, app["id"], "interviews", scheduled_at=when).json()
    env.clock.advance(days=2)
    path = f"{APPS}/{app['id']}/interviews/{planned['interviews'][0]['id']}"
    env.client.patch(path, headers=ada, json={"status": "completed"})
    env.patch(ada, app["id"], status="rejected")
    [item] = month(env, ada)
    assert item["kind"] == "interview" and item["done"] is True


def test_the_calendar_takes_a_bounded_range(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    now = env.clock()
    for start, end in (
        (now, now),
        (now, now - timedelta(days=1)),
        (now, now + timedelta(days=63)),
        (now.replace(tzinfo=None), now + timedelta(days=1)),
    ):
        params = {"start": iso(start), "end": iso(end)}
        assert env.client.get(f"{APPS}/calendar", headers=ada, params=params).status_code == 422, (
            params
        )


def test_the_last_day_to_apply_is_in_the_overview(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    day = (env.clock() + timedelta(days=3)).date().isoformat()
    app = env.manual(ada, status="interested", deadline_on=day)
    overview = env.client.get(f"{APPS}/overview", headers=ada).json()
    assert [a["id"] for a in overview["deadlines"]] == [app["id"]]
    assert overview["deadlines"][0]["deadline_on"] == day


# --- ownership, export and the bot --------------------------------------------------------------


def test_another_user_reaches_none_of_it(env: AppEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    app = env.manual(ada, contacts=[{"name": "Grace"}])
    contact = app["contacts"][0]["id"]
    note = entry(log(env, ada, app["id"], "note", note="Mine"), "note")["id"]
    before = env.client.get(f"{APPS}/{app['id']}", headers=ada).json()
    base = f"{APPS}/{app['id']}"
    for method, path, body in (
        ("POST", "/contacts", {"name": "Eve"}),
        ("PATCH", f"/contacts/{contact}", {"name": "Eve"}),
        ("DELETE", f"/contacts/{contact}", None),
        ("POST", "/activity", {"kind": "call"}),
        ("POST", f"/events/{note}/correct", {"note": "x"}),
        ("PATCH", "/vacancy", {"description": "x"}),
    ):
        assert env.client.request(method, base + path, headers=bob, json=body).status_code == 404
        assert env.client.request(method, base + path, json=body).status_code == 401
    # Nor through an application of their own.
    own = env.manual(bob)
    theirs = f"{APPS}/{own['id']}"
    assert env.client.delete(f"{theirs}/contacts/{contact}", headers=bob).status_code == 404
    assert call(env, bob, own["id"], "activity", kind="call", contact_id=contact).status_code == 404
    assert fix(env, bob, own["id"], note, note="x").status_code == 404
    assert env.client.get(base, headers=ada).json() == before


def test_the_export_holds_contacts_activity_and_corrections(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada, contacts=[{"name": "Grace", "email": "g@acme.example"}])
    note = entry(log(env, ada, app["id"], "note", note="One"), "note")["id"]
    fix(env, ada, app["id"], note, note="Two")
    [exported] = env.client.get("/v1/me/export", headers=ada).json()["applications"]
    assert exported["contacts"][0]["email"] == "g@acme.example"
    assert [(e["kind"], e["note"]) for e in exported["events"]] == [
        ("created", None),
        ("note", "One"),
        ("correction", "Two"),
    ]
    assert exported["events"][2]["corrects_id"] == note


def test_deleting_the_application_deletes_all_of_it(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada, contacts=[{"name": "Grace"}])
    note = entry(log(env, ada, app["id"], "note", note="One"), "note")["id"]
    fix(env, ada, app["id"], note, note="Two")
    assert env.client.delete(f"{APPS}/{app['id']}", headers=ada).status_code == 204
    with env.factory() as session:
        for table in ("application_events", "application_contacts", "captured_vacancies"):
            assert session.scalar(text(f"SELECT count(*) FROM {table}")) == 0, table


def test_recording_from_the_bot(env: AppEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada, contacts=[{"name": "Grace"}])
    env.callback(f"app:{app['id']}")
    env.callback(buttons(env)["Something happened"])
    menu = buttons(env)
    assert menu["Open application"].endswith(f"start=app_{app['id']}")
    env.callback(menu["They replied"])
    env.callback(menu["They replied"])  # a double tap
    assert env.telegram.answers[-1][1] == "Already recorded"
    env.callback(menu["I got an offer"])
    env.clock.advance(minutes=5)
    env.callback(menu["I got an assessment"])  # late: recorded, but the offer stands
    detail = env.client.get(f"{APPS}/{app['id']}", headers=ada).json()
    assert detail["status"] == "offer"
    kinds = [e.kind for e in events(env, app["id"])]
    assert kinds == [
        "created",
        "message",
        "offer_received",
        "status_changed",
        "assessment_received",
    ]
    assert {e.via for e in events(env, app["id"])[1:]} == {"telegram"}
    assert "Grace" not in " ".join(env.telegram.texts(1001))
    env.callback(menu["They replied"], tg=2002)
    assert env.telegram.answers[-1][1] == "This application is no longer available."


def test_the_calendar_in_the_bot_matches_the_app(env: AppEnv) -> None:
    ada = env.linked_user()
    env.message("/calendar")
    assert "Nothing is planned" in env.telegram.texts(1001)[-1]
    day = (env.clock() + timedelta(days=3)).date().isoformat()
    env.manual(ada, "Acme <b>", "Clerk", status="preparing", deadline_on=day)
    app = env.manual(ada, next_follow_up_at=iso(env.clock() + timedelta(days=1)))
    call(env, ada, app["id"], "interviews", scheduled_at=iso(env.clock() + timedelta(days=2)))
    env.message("/calendar")
    shown = env.telegram.texts(1001)[-1]
    labels = ["Follow-up:", "Interview:", "Last day to apply: Clerk · Acme &lt;b&gt;"]
    positions = [shown.index(label) for label in labels]
    assert positions == sorted(positions)
    assert buttons(env)["Open calendar"].endswith("start=calendar")
    assert len(month(env, ada, days=14, back=0)) == 3


def test_history_ids_are_the_users_own(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada)
    log(env, ada, app["id"], "call")
    for row in events(env, app["id"]):
        assert row.actor_user_id == row.user_id and row.application_id == UUID(app["id"])


# --- the website before 0018 -------------------------------------------------------------------

EMPTY = dict.fromkeys(("contact_name", "contact_email", "contact_phone", "recruiter_name"))


def test_the_previous_website_can_still_add_an_application(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(
        ada, contact_name="Grace", contact_email="grace@acme.example", recruiter_name="Alan"
    )
    assert {(c["role"], c["name"], c["email"]) for c in app["contacts"]} == {
        ("other", "Grace", "grace@acme.example"),
        ("recruiter", "Alan", None),
    }
    assert env.manual(ada, company="Other", **EMPTY)["contacts"] == []
    bad = env.create(ada, company_name="C", job_title="T", contact_email="not-an-address")
    assert bad.status_code == 422


def test_the_previous_website_can_still_save_details(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada, contacts=[{"name": "Grace", "email": "grace@acme.example"}])
    # Loaded after the deploy, its contact fields are empty: nothing is lost.
    saved = env.patch(ada, app["id"], notes="Called", **EMPTY)
    assert saved.status_code == 200, saved.text
    assert saved.json()["notes"] == "Called"
    assert [c["name"] for c in saved.json()["contacts"]] == ["Grace"]
    # Loaded before it, they hold what is a contact by now: nothing is doubled.
    old = EMPTY | {"contact_name": "Grace", "contact_email": "grace@acme.example"}
    for _ in range(2):
        again = env.patch(ada, app["id"], notes="Twice", **(old | {"recruiter_name": "Alan"}))
        assert again.status_code == 200, again.text
    kept = sorted((c["role"], c["name"]) for c in again.json()["contacts"])
    assert kept == [("other", "Grace"), ("recruiter", "Alan")]
    assert env.patch(ada, app["id"], contact_email="not-an-address").status_code == 422
    assert env.patch(ada, app["id"], something_else="x").status_code == 422

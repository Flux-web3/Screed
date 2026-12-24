"""Follow-ups, reminders, interviews, reviews and offers on the application record.

All data is synthetic: jobs come from the fixture boards, Telegram is a fake.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, text
from test_applications_postgres import APPS, AppEnv, env, iso
from test_career_workflow_postgres import at_once, buttons, events
from test_notifications_postgres import tg_error

from screed_api.models import ApplicationEvent, ApplicationReminder
from screed_api.telegram.client import RETRYABLE

pytestmark = pytest.mark.postgres
__all__ = ["env"]


def day(env: AppEnv, days: int = 0) -> str:
    return (env.clock() + timedelta(days=days)).date().isoformat()


def send(env: AppEnv, headers: Any, method: str, app: Any, path: str, **body: Any) -> Any:
    url = f"{APPS}/{app['id']}/{path}"
    return env.client.request(method, url, headers=headers, json=body)


def ok(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json()


def show(env: AppEnv, headers: Any, app: Any) -> Any:
    return ok(env.client.get(f"{APPS}/{app['id']}", headers=headers))


def message(env: AppEnv, headers: Any, app: Any, **params: Any) -> Any:
    url = f"{APPS}/{app['id']}/follow-up/message"
    return env.client.get(url, headers=headers, params=params)


def meet(env: AppEnv, headers: Any, app: Any, days: float = 5, **body: Any) -> Any:
    moment = iso(env.clock() + timedelta(days=days))
    body = {"scheduled_at": moment} | body
    return ok(send(env, headers, "POST", app, "interviews", **body), 201)


def zone(env: AppEnv, headers: Any, name: str, **more: Any) -> None:
    ok(env.alerts(headers, timezone=name, **more))


# --- suggested follow-ups -----------------------------------------------------------------------


def test_a_suggestion_is_explained_accepted_and_moved(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada)
    plan = app["follow_up"]
    assert plan["state"] == "suggested" and plan["suggestion"]["general"]
    assert {e["source"] for e in plan["suggestion"]["evidence"]} == {"history", "guidance"}
    accepted = env.patch(ada, app["id"], next_follow_up_at=plan["suggestion"]["at"]).json()
    assert accepted["follow_up"]["state"] == "planned"
    later = iso(env.clock() + timedelta(days=20))
    env.clock.advance(minutes=1)
    moved = env.patch(ada, app["id"], next_follow_up_at=later, follow_up_reason="On leave").json()
    assert moved["events"][0]["kind"] == "follow_up_set"
    assert moved["events"][0]["note"] == "On leave"
    pending = [r for r in moved["reminders"] if r["status"] == "pending"]
    assert [r["kind"] for r in pending] == ["follow_up"]  # the old date has no reminder left


def test_a_date_before_the_employers_own_is_never_suggested(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada)
    logged = ok(
        send(
            env, ada, "POST", app, "activity",
            kind="email", direction="received", reply_by=day(env, 30),
        ),
        201,
    )  # fmt: skip
    assert logged["employer_reply_by"] == day(env, 30)
    suggestion = logged["follow_up"]["suggestion"]
    assert suggestion["on"] > day(env, 30) and not suggestion["general"]
    overview = ok(env.client.get(f"{APPS}/overview", headers=ada))
    assert overview["suggested_follow_ups"] == []  # not within a week
    early = env.patch(ada, app["id"], next_follow_up_at=iso(env.clock() + timedelta(days=2)))
    assert ok(early)["follow_up"]["warnings"]  # the user decides, knowing it


def test_no_contact_clears_the_plan_and_refuses_a_new_one(env: AppEnv) -> None:
    ada = env.linked_user()
    due = iso(env.clock() + timedelta(days=1))
    app = env.manual(ada, next_follow_up_at=due)
    blocked = ok(env.patch(ada, app["id"], no_follow_up=True))
    assert blocked["next_follow_up_at"] is None and blocked["follow_up"]["state"] == "blocked"
    assert [r["status"] for r in blocked["reminders"]] == ["cancelled"]
    assert env.patch(ada, app["id"], next_follow_up_at=due).status_code == 422
    env.callback(f"fuin3:{app['id']}")
    assert show(env, ada, app)["next_follow_up_at"] is None
    again = ok(env.patch(ada, app["id"], no_follow_up=None, next_follow_up_at=due))
    assert again["next_follow_up_at"] is not None


def test_a_suggestion_is_dismissed_until_something_new_happens(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada)
    for _ in range(2):  # tapped twice
        path = "follow-up/dismiss-suggestion"
        gone = ok(send(env, ada, "POST", app, path, reason="They call me"))
        assert gone["follow_up"]["state"] == "dismissed"
    dismissed = [e for e in gone["events"] if e["kind"] == "follow_up_dismissed"]
    assert len(dismissed) == 1 and dismissed[0]["note"] == "They call me"
    env.clock.advance(days=1)
    heard = ok(send(env, ada, "POST", app, "activity", kind="call"), 201)
    assert heard["follow_up"]["state"] == "suggested"
    closed = env.manual(ada, "Other", status="rejected")
    refused = send(env, ada, "POST", closed, "follow-up/dismiss-suggestion")
    assert refused.status_code == 409 and refused.json()["code"] == "no_suggestion"


def test_the_overview_lists_only_the_users_own_suggestions(env: AppEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    app = env.manual(ada, applied_on=day(env, -12))
    env.manual(ada, "Fresh", applied_on=day(env))
    mine = ok(env.client.get(f"{APPS}/overview", headers=ada))["suggested_follow_ups"]
    assert [s["application_id"] for s in mine] == [app["id"]] and mine[0]["due"]
    assert ok(env.client.get(f"{APPS}/overview", headers=bob))["suggested_follow_ups"] == []


# --- the message, and what came of it -------------------------------------------------------------


def test_a_message_uses_recorded_facts_only(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada, confirmation_reference="REF-7", notes="They seem desperate")
    bare = ok(message(env, ada, app))
    assert bare["purpose"] == "application" and "Dear hiring team" in bare["body"]
    assert "REF-7" in bare["body"] and "[your name]" in bare["body"] and len(bare["missing"]) == 2
    assert "desperate" not in bare["body"]
    ok(send(env, ada, "POST", app, "contacts", name="Grace Hopper", role="recruiter"), 201)
    named = ok(message(env, ada, app))
    assert "Dear Grace Hopper" in named["body"] and named["contact_name"] == "Grace Hopper"
    # A message about something that did not happen is refused, not made up.
    assert message(env, ada, app, purpose="thank_you").status_code == 422
    assert message(env, ada, app, contact_id=str(uuid4())).status_code == 404
    assert message(env, ada, env.manual(ada, "Later", status="preparing")).status_code == 422
    before = len(show(env, ada, app)["events"])
    message(env, ada, app)
    assert len(show(env, ada, app)["events"]) == before  # reading it records nothing


def test_after_an_interview_the_message_thanks_and_names_the_day(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    zone(env, ada, "Africa/Lagos")
    app = env.manual(ada, contacts=[{"name": "Alan Turing", "role": "other"}])
    met = meet(env, ada, app, 1, contact_id=app["contacts"][0]["id"])
    when = datetime.fromisoformat(met["interviews"][0]["scheduled_at"])
    local = when.astimezone(ZoneInfo("Africa/Lagos"))
    env.clock.advance(days=1, hours=2)
    thanks = ok(message(env, ada, app))
    assert thanks["purpose"] == "thank_you" and "Dear Alan Turing" in thanks["body"]
    assert f"{local.day} {local.strftime('%B %Y')}" in thanks["body"]
    env.clock.advance(days=4)
    assert ok(message(env, ada, app))["purpose"] == "interview"


def test_a_draft_is_kept_changed_and_dropped_with_its_person(env: AppEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    app = env.manual(ada, contacts=[{"name": "Grace Hopper"}])
    draft = {"subject": "Hello", "body": "Dear Grace Hopper, any news?"}
    saved = ok(send(env, ada, "PUT", app, "follow-up/draft", **draft))
    assert saved["follow_up"]["draft"]["body"] == draft["body"]
    ok(send(env, ada, "PUT", app, "follow-up/draft", subject="Hi", body=draft["body"]))
    kinds = [e.kind for e in events(env, app["id"])]
    assert kinds.count("follow_up_drafted") == 1  # one draft, however often it is edited
    with env.factory() as session:  # the history never holds the text
        assert "Grace" not in str(session.scalars(select(ApplicationEvent.details)).all())
    for method, body in (("PUT", draft), ("DELETE", {})):
        assert send(env, bob, method, app, "follow-up/draft", **body).status_code == 404
    path = f"{APPS}/{app['id']}/contacts/{app['contacts'][0]['id']}"
    assert ok(env.client.delete(path, headers=ada))["follow_up"]["draft"] is None
    ok(send(env, ada, "PUT", app, "follow-up/draft", body="Any news?"))
    assert ok(send(env, ada, "DELETE", app, "follow-up/draft"))["follow_up"]["draft"] is None


def test_a_sent_follow_up_and_its_answer_are_tracked(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada, contacts=[{"name": "Grace"}], applied_on=day(env, -20))
    ok(send(env, ada, "PUT", app, "follow-up/draft", body="Any news?"))
    body = {
        "outcome": "sent",
        "channel": "email",
        "unplanned": True,
        "sent_at": iso(env.clock() - timedelta(days=2)),
        "contact_id": app["contacts"][0]["id"],
    }
    sent = ok(send(env, ada, "POST", app, "follow-up", **body))
    [record] = sent["follow_up"]["sent"]
    assert record["channel"] == "email" and record["answered_at"] is None
    assert record["sent_at"][:10] == day(env, -2) and sent["follow_up"]["draft"] is None
    again = send(env, ada, "POST", app, "follow-up", **body)
    assert again.status_code == 409 and again.json()["code"] == "already_recorded"
    env.clock.advance(hours=1)
    replied = ok(send(env, ada, "POST", app, "activity", kind="email", direction="received"), 201)
    assert replied["follow_up"]["sent"][0]["answered_by"] == "email"
    # Taken back, it is no answer any more.
    entry = next(e for e in replied["events"] if e["kind"] == "email")
    back = ok(send(env, ada, "POST", app, f"events/{entry['id']}/correct", retracted=True))
    assert back["follow_up"]["sent"][0]["answered_at"] is None
    future = {"outcome": "sent", "unplanned": True, "sent_at": iso(env.clock() + timedelta(1))}
    assert send(env, ada, "POST", app, "follow-up", **future).status_code == 422
    plain = send(env, ada, "POST", app, "follow-up", outcome="dismissed")
    assert plain.status_code == 409 and plain.json()["code"] == "no_follow_up"


def test_two_recordings_at_once_leave_one(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada)
    path, body = f"{APPS}/{app['id']}/follow-up", {"outcome": "sent", "unplanned": True}
    call = lambda client: client.post(path, headers=ada, json=body)  # noqa: E731
    assert at_once(env, [call, call]) == [200, 409]


# --- reminders ------------------------------------------------------------------------------------


def test_reminders_due_together_are_one_message(env: AppEnv) -> None:
    ada, bob = env.linked_user(), env.linked_user("bob@example.com", 1002)
    for i in range(3):
        env.manual(ada, f"Acme {i}", notes="secret", next_follow_up_at=iso(env.clock()))
    env.manual(bob, "Globex", next_follow_up_at=iso(env.clock()))
    result = env.deliver_reminders()
    assert (result.claimed, result.sent, result.messages) == (4, 4, 2)
    by_chat = {str(m["chat_id"]): m["text"] for m in env.telegram.sent}
    assert "3 reminders" in by_chat["1001"] and "Globex" not in by_chat["1001"]
    assert "Globex" in by_chat["1002"] and "Acme" not in by_chat["1002"]
    assert "secret" not in str(env.telegram.sent)
    assert env.deliver_reminders().claimed == 0  # nothing goes out twice


def test_a_long_batch_is_split_and_never_capped(env: AppEnv) -> None:
    ada = env.linked_user()
    for i in range(23):
        env.manual(ada, f"C{i}" + "x" * 150, "T" * 280, next_follow_up_at=iso(env.clock()))
    result = env.deliver_reminders()
    assert result.sent == 23 and result.messages >= 3
    assert all(len(m["text"]) < 4096 for m in env.telegram.sent)
    assert sum(m["text"].count("· C") + 0 for m in env.telegram.sent) >= 23


def test_a_failed_message_retries_all_of_it_and_only_it(env: AppEnv) -> None:
    ada = env.linked_user()
    for i in range(2):
        env.manual(ada, f"Acme {i}", next_follow_up_at=iso(env.clock()))
    env.telegram.failures = [tg_error(RETRYABLE, 502, "Bad Gateway")]
    failed = env.deliver_reminders()
    assert failed.sent == 0 and failed.messages == 0
    rows = env.reminder_rows()
    assert {r.status for r in rows} == {"retrying"} and all(r.sent_at is None for r in rows)
    env.clock.value = max(r.deliver_at for r in rows)
    assert env.deliver_reminders().sent == 2
    assert len(env.telegram.sent) == 1


def test_a_reminder_that_failed_is_visible_and_can_be_sent_again(env: AppEnv) -> None:
    ada, bob = env.linked_user(), env.user("bob@example.com")
    app = env.manual(ada, next_follow_up_at=iso(env.clock()))
    while env.reminder_rows()[0].status in ("pending", "retrying"):
        env.telegram.failures = [tg_error(RETRYABLE, 502, "Bad Gateway")]
        env.clock.value = max(env.clock(), env.reminder_rows()[0].deliver_at)
        env.deliver_reminders()
    [shown] = show(env, ada, app)["reminders"]
    assert shown["status"] == "failed" and shown["undelivered"] and shown["sent_at"] is None
    overview = ok(env.client.get(f"{APPS}/overview", headers=ada))
    assert [r["id"] for r in overview["undelivered_reminders"]] == [shown["id"]]
    path = f"reminders/{shown['id']}/retry"
    assert send(env, bob, "POST", app, path).status_code == 404
    env.clock.advance(days=3)  # long after its time: the user asked for it now
    env.telegram.failures = []
    for _ in range(2):
        assert ok(send(env, ada, "POST", app, path))["reminders"][0]["status"] == "pending"
    assert env.deliver_reminders().sent == 1
    done = send(env, ada, "POST", app, path)
    assert done.status_code == 409 and done.json()["code"] == "reminder_not_failed"
    assert ok(env.client.get(f"{APPS}/overview", headers=ada))["undelivered_reminders"] == []


def test_a_retry_needs_telegram_and_respects_quiet_hours(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    assert env.alerts(ada, reminders_enabled=True).status_code == 200
    app = env.manual(ada, next_follow_up_at=iso(env.clock()))
    env.deliver_reminders()
    [row] = env.reminder_rows()
    assert (row.status, row.status_reason) == ("cancelled", "no_active_channel")
    path = f"reminders/{row.id}/retry"
    refused = send(env, ada, "POST", app, path)
    assert refused.status_code == 409 and refused.json()["code"] == "telegram_unavailable"
    env.link(ada, 1001)
    now = env.clock()
    start, end = (now - timedelta(hours=1)), (now + timedelta(hours=2))
    zone(
        env, ada, "UTC",
        quiet_hours_start=start.strftime("%H:%M"), quiet_hours_end=end.strftime("%H:%M"),
    )  # fmt: skip
    ok(send(env, ada, "POST", app, path))
    assert env.deliver_reminders().sent == 0
    env.clock.advance(hours=2, minutes=1)
    assert env.deliver_reminders().sent == 1


def test_a_last_day_to_apply_is_reminded_the_day_before(env: AppEnv) -> None:
    ada = env.linked_user()
    zone(env, ada, "Africa/Lagos")
    app = env.manual(ada, status="preparing", deadline_on=day(env, 4))
    [reminder] = [r for r in app["reminders"] if r["kind"] == "deadline"]
    local = datetime.fromisoformat(reminder["remind_at"]).astimezone(ZoneInfo("Africa/Lagos"))
    assert (local.date().isoformat(), local.hour) == (day(env, 3), 9)
    moved = ok(env.patch(ada, app["id"], deadline_on=day(env, 5)))
    assert sorted(r["status"] for r in moved["reminders"]) == ["cancelled", "pending"]
    env.clock.value = env.reminder_rows(status="pending")[0].remind_at + timedelta(minutes=1)
    env.telegram.sent.clear()
    assert env.deliver_reminders().sent == 1
    assert "Last day to apply" in env.telegram.sent[0]["text"]
    zone(env, ada, "Africa/Nairobi")  # another zone does not send it again
    ok(env.patch(ada, app["id"], notes="x"))
    ok(env.patch(ada, app["id"], next_follow_up_at=iso(env.clock() + timedelta(days=9))))
    assert env.deliver_reminders().sent == 0


def test_applying_ends_the_deadline_reminder(env: AppEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada, status="preparing", deadline_on=day(env, 4))
    sent = ok(env.patch(ada, app["id"], status="applied"))
    assert [r["status"] for r in sent["reminders"] if r["kind"] == "deadline"] == ["cancelled"]


def test_preparing_is_reminded_unless_it_is_done(env: AppEnv) -> None:
    ada = env.linked_user()
    first, second = env.manual(ada, "Acme"), env.manual(ada, "Globex")
    for app in (first, second):
        met = meet(env, ada, app, 5)
        assert {r["kind"] for r in met["reminders"]} == {"interview", "preparation"}
        body = {"application_id": app["id"], "interview_id": met["interviews"][0]["id"]}
        plan = ok(env.client.post("/v1/me/prep/plans", headers=ada, json=body), 201)
    for task in plan["tasks"]:
        path = f"/v1/me/prep/plans/{plan['id']}/tasks/{task['id']}"
        ok(env.client.patch(path, headers=ada, json={"done": True}))
    env.clock.advance(days=2, minutes=1)
    result = env.deliver_reminders()
    assert (result.sent, result.cancelled) == (1, 1)
    assert "Prepare for your interview" in env.telegram.sent[-1]["text"]
    assert "Acme" in env.telegram.sent[-1]["text"]
    # Booked for tomorrow, there is no time for a separate nudge.
    soon = meet(env, ada, env.manual(ada, "Initech"), 1)
    assert [r["kind"] for r in soon["reminders"]] == ["interview"]


# --- interviews -------------------------------------------------------------------------------------


def test_an_interview_keeps_its_round_zone_contact_and_history(env: AppEnv) -> None:
    ada = env.linked_user()
    zone(env, ada, "Africa/Lagos")
    app = env.manual(ada, contacts=[{"name": "Grace"}])
    contact = app["contacts"][0]["id"]
    met = meet(
        env, ada, app, 5,
        round=2, label="Panel", timezone="America/New_York", contact_id=contact,
        instructions="Bring ID", location="https://meet.example/abc",
    )  # fmt: skip
    [one] = met["interviews"]
    assert (one["round"], one["label"], one["timezone"]) == (2, "Panel", "America/New_York")
    assert one["scheduled_at"].endswith(("Z", "+00:00"))  # stored and served in UTC
    path = f"interviews/{one['id']}"
    later = env.clock() + timedelta(days=6)
    moved = ok(send(env, ada, "PATCH", app, path, scheduled_at=iso(later), reason="Panel ill"))
    entry = next(e for e in moved["events"] if e["kind"] == "interview_updated")
    assert entry["note"] == "Panel ill"
    assert datetime.fromisoformat(entry["details"]["was"]) == datetime.fromisoformat(
        one["scheduled_at"]
    )
    env.clock.value = later - timedelta(hours=23)
    env.deliver_reminders()
    said = "\n".join(m["text"] for m in env.telegram.sent)
    assert "round 2, Panel" in said and "Africa/Lagos" in said and "America/New_York" in said
    for private in ("Bring ID", "Grace"):
        assert private not in said
    gone = env.client.delete(f"{APPS}/{app['id']}/contacts/{contact}", headers=ada).json()
    assert gone["interviews"][0]["contact_id"] is None
    assert send(env, ada, "PATCH", app, path, timezone="Mars/Base").status_code == 422
    assert send(env, ada, "PATCH", app, path, contact_id=str(uuid4())).status_code == 404
    off = ok(send(env, ada, "PATCH", app, path, status="cancelled", reason="Role filled"))
    assert "Role filled" in [e["note"] for e in off["events"]]
    assert not any(r["status"] in ("pending", "retrying") for r in off["reminders"])


def test_a_review_waits_for_the_interview_and_stays_private(env: AppEnv) -> None:
    ada, bob = env.linked_user(), env.user("bob@example.com")
    app = env.manual(ada)
    one = meet(env, ada, app, 1)["interviews"][0]
    path = f"interviews/{one['id']}/review"
    review = {"rating": 4, "to_improve": "Shorter answers", "questions": "Why us?"}
    early = send(env, ada, "PUT", app, path, **review)
    assert early.status_code == 409 and early.json()["code"] == "interview_not_over"
    env.clock.advance(days=1, hours=1)
    overview = ok(env.client.get(f"{APPS}/overview", headers=ada))
    assert [i["id"] for i in overview["interviews_to_review"]] == [one["id"]]
    assert send(env, bob, "PUT", app, path, **review).status_code == 404
    assert send(env, ada, "PUT", app, path).status_code == 422
    assert send(env, ada, "PUT", app, path, rating=6).status_code == 422
    for _ in range(2):
        done = ok(send(env, ada, "PUT", app, path, **review))
    [kept] = done["interviews"]
    assert kept["status"] == "completed" and kept["review"]["to_improve"] == "Shorter answers"
    assert [e["kind"] for e in done["events"]].count("interview_reviewed") == 1
    with env.factory() as session:
        assert "Shorter" not in str(session.scalars(select(ApplicationEvent.details)).all())
    assert ok(env.client.get(f"{APPS}/overview", headers=ada))["interviews_to_review"] == []
    env.message("/applications")
    env.callback(f"app:{app['id']}")
    assert "Shorter" not in str(env.telegram.sent)


# --- offers -----------------------------------------------------------------------------------------


def test_an_offer_goes_from_open_to_accepted(env: AppEnv) -> None:
    ada, bob = env.linked_user(), env.user("bob@example.com")
    app = env.manual(ada, status="interview")
    offer = {
        "amount": "850000.00",
        "currency": "NGN",
        "pay_period": "month",
        "respond_by": day(env, 6),
        "notes": "Ask about leave",
    }
    assert send(env, bob, "PUT", app, "offer", **offer).status_code == 404
    first = ok(send(env, ada, "PUT", app, "offer", **offer))
    assert first["status"] == "offer" and first["offer"]["received_on"] == day(env)
    assert first["offer"]["yearly"] == "10200000.00"
    assert first["follow_up"]["state"] == "answer_offer"
    assert [e["kind"] for e in first["events"]].count("offer_received") == 1
    [reminder] = [r for r in first["reminders"] if r["kind"] == "offer"]
    assert reminder["remind_at"][:10] == day(env, 4)
    same = ok(send(env, ada, "PUT", app, "offer", **offer))
    assert len(same["events"]) == len(first["events"])
    calendar = ok(
        env.client.get(
            f"{APPS}/calendar",
            headers=ada,
            params={"start": iso(env.clock()), "end": iso(env.clock() + timedelta(days=10))},
        )
    )
    assert {"offer_deadline"} <= {i["kind"] for i in calendar["items"]}
    env.clock.advance(days=4, hours=12)
    assert env.deliver_reminders().sent == 1
    env.callback(f"app:{app['id']}")
    said = str(env.telegram.sent)
    assert "Answer the offer" in said and "answer by" in said
    assert "850" not in said and "leave" not in said
    talks = ok(send(env, ada, "PUT", app, "offer", status="negotiating"))
    assert talks["events"][0]["kind"] == "offer_negotiated" and talks["offer"]["currency"] == "NGN"
    env.clock.advance(minutes=1)
    taken = ok(send(env, ada, "PUT", app, "offer", status="accepted"))
    assert taken["events"][0]["kind"] == "offer_accepted"
    assert all(r["status"] != "pending" for r in taken["reminders"] if r["kind"] == "offer")
    with env.factory() as session:  # the history names what changed, never the figures
        assert "850000" not in str(session.scalars(select(ApplicationEvent.details)).all())


def test_an_offer_recorded_in_chat_gets_its_details_later(env: AppEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada)
    env.callback(f"applog:{app['id']}:offer")
    kept = ok(send(env, ada, "PUT", app, "offer", respond_by=day(env, 9)))
    assert [e["kind"] for e in kept["events"]].count("offer_received") == 1
    gone = ok(send(env, ada, "DELETE", app, "offer"))
    assert gone["offer"] is None and gone["status"] == "offer"
    assert send(env, ada, "DELETE", app, "offer").status_code == 404
    assert all(r["status"] == "cancelled" for r in gone["reminders"] if r["kind"] == "offer")


@pytest.mark.parametrize(
    "body",
    [
        {"amount": "100"},
        {"amount": "-1", "currency": "USD", "pay_period": "year"},
        {"currency": "usd"},
        {"received_on": "2999-01-01"},
        {"received_on": "2026-01-02", "respond_by": "2026-01-01"},
        {"status": "maybe"},
        {"salary": 5},
    ],
)
def test_an_offer_that_makes_no_sense_is_refused(env: AppEnv, body: dict[str, Any]) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada)
    assert send(env, ada, "PUT", app, "offer", **body).status_code == 422
    shown = show(env, ada, app)
    assert shown["offer"] is None and shown["status"] == "applied"
    closed = env.manual(ada, "Closed", status="rejected")
    refused = send(env, ada, "PUT", closed, "offer", status="open")
    assert refused.status_code == 409


def test_offers_are_compared_without_converting_anything(env: AppEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    pay = [
        ("Acme", "50000.00", "USD", "year", day(env, 9)),
        ("Globex", "40.00", "EUR", "hour", day(env, 3)),
    ]
    for company, amount, currency, period, respond_by in pay:
        app = env.manual(ada, company)
        body = {"amount": amount, "currency": currency, "pay_period": period}
        ok(send(env, ada, "PUT", app, "offer", respond_by=respond_by, **body))
    listed = ok(env.client.get(f"{APPS}/offers", headers=ada))
    assert [(o["company_name"], o["yearly"]) for o in listed] == [
        ("Globex", None),  # an hour says nothing about a year; first, as its day is sooner
        ("Acme", "50000.00"),
    ]
    assert ok(env.client.get(f"{APPS}/offers", headers=bob)) == []
    assert len(ok(env.client.get(f"{APPS}/overview", headers=ada))["offers_to_answer"]) == 2


# --- chat, export and deletion ------------------------------------------------------------------------


def test_a_suggestion_can_be_taken_or_put_away_in_chat(env: AppEnv) -> None:
    ada, bob = env.linked_user(), env.linked_user("bob@example.com", 1002)
    app = env.manual(ada, applied_on=day(env, -12))
    env.message("/followups")
    assert "Suggested" in env.telegram.sent[-1]["text"]
    env.callback(f"app:{app['id']}")
    offered = buttons(env)
    assert f"furec:{app['id']}" in offered.values() and "Not now" in offered
    assert "Suggested follow-up" in env.telegram.sent[-1]["text"]
    env.callback(f"furec:{app['id']}", tg=1002)  # someone else's button does nothing
    assert show(env, ada, app)["next_follow_up_at"] is None
    for _ in range(2):
        env.callback(f"furec:{app['id']}")
    planned = show(env, ada, app)
    assert planned["follow_up"]["state"] == "planned"
    assert [e["kind"] for e in planned["events"]].count("follow_up_set") == 1
    other = env.manual(ada, "Globex", applied_on=day(env, -12))
    env.callback(f"fudis:{other['id']}")
    assert show(env, ada, other)["follow_up"]["state"] == "dismissed"
    assert ok(env.client.get(APPS, headers=bob))["total"] == 0


def test_everything_new_is_exported_and_deleted_with_the_application(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada, status="interview")
    one = meet(env, ada, app, 1, label="Panel", instructions="Bring ID")["interviews"][0]
    ok(send(env, ada, "PUT", app, "follow-up/draft", body="Any news?"))
    ok(send(env, ada, "PUT", app, "offer", benefits="Health cover"))
    env.clock.advance(days=1, hours=1)
    ok(send(env, ada, "PUT", app, f"interviews/{one['id']}/review", went_well="Good rapport"))
    export = env.client.get("/v1/me/export", headers=ada).text
    for text_ in ("Panel", "Bring ID", "Any news?", "Health cover", "Good rapport"):
        assert text_ in export
    assert env.client.delete(f"{APPS}/{app['id']}", headers=ada).status_code == 204
    with env.factory() as session:
        for table in ("application_offers", "application_interviews", "application_reminders"):
            assert session.scalar(text(f"SELECT count(*) FROM {table}")) == 0


def test_the_reminder_rules_hold_in_the_database(env: AppEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada, status="preparing", deadline_on=day(env, 4))
    path = f"{APPS}/{app['id']}"
    call = lambda client: client.patch(path, headers=ada, json={"notes": str(uuid4())})  # noqa: E731
    assert at_once(env, [call, call]) == [200, 200]
    with env.factory() as session:
        rows = session.scalars(select(ApplicationReminder)).all()
    assert len([r for r in rows if r.status == "pending"]) == 1
    assert rows[0].remind_at.astimezone(UTC).date() == date.fromisoformat(day(env, 3))

"""The candidate workflow across surfaces: applications stay private and apart
from the catalogue, a reminder is sent once, follow-ups have an outcome, and
the bot can track, update and open an application.

All data is synthetic: jobs come from the fixture boards, Telegram is a fake.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from starlette.testclient import TestClient
from test_applications_postgres import APPS, AppEnv, env, iso
from test_notifications_postgres import SECRET, tg_error

from screed_api.applications import reminders
from screed_api.catalogue import retention
from screed_api.models import (
    Application,
    ApplicationEvent,
    ApplicationReminder,
    Company,
    Job,
    SavedJob,
    TelegramUpdate,
    User,
)
from screed_api.telegram.client import UNKNOWN_OUTCOME, TelegramError

pytestmark = pytest.mark.postgres
__all__ = ["env"]


def buttons(env: AppEnv, index: int = -1) -> dict[str, str]:
    """Label -> callback data or Mini App address of a sent message's buttons."""
    markup = env.telegram.sent[index]["reply_markup"] or {"inline_keyboard": []}
    return {
        b["text"]: b.get("callback_data") or b.get("url") or b["web_app"]["url"]
        for row in markup["inline_keyboard"]
        for b in row
    }


def events(env: AppEnv, app_id: str) -> list[ApplicationEvent]:
    with env.factory() as session:
        return list(
            session.scalars(
                select(ApplicationEvent)
                .where(ApplicationEvent.application_id == UUID(app_id))
                .order_by(ApplicationEvent.seq)
            )
        )


# --- the catalogue and private records stay apart ---------------------------------------------


def test_an_external_application_never_enters_the_catalogue(env: AppEnv) -> None:
    ada = env.user("ada@example.com")

    def catalogue() -> tuple[Any, Any]:
        with env.factory() as session:
            return (
                session.scalar(select(func.count()).select_from(Job)),
                session.scalar(select(func.count()).select_from(Company)),
            )

    before = catalogue()
    app = env.manual(
        ada, "Private Prospect Ltd", "Secret Role", application_url="https://employer.example/1"
    )
    assert app["job_id"] is None and catalogue() == before
    assert env.client.get("/v1/jobs", params={"q": "Secret Role"}).json()["items"] == []
    assert "Private Prospect" not in env.client.get("/v1/companies?q=Private").text


def test_tracking_changes_nothing_about_the_public_job(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    [job] = env.jobs(1)
    before = env.client.get(f"/v1/jobs/{job}").json()
    app = env.create(ada, job_id=str(job), notes="Asked for 90k").json()
    env.patch(ada, app["id"], company_name="My own label", status="offer")
    assert env.client.get(f"/v1/jobs/{job}").json() == before
    assert env.client.get(f"/v1/jobs/{job}", headers=ada).json() == before


def test_a_tracked_job_cannot_be_deleted_under_its_application(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    [job] = env.jobs(1)
    app = env.create(ada, job_id=str(job)).json()
    with env.factory() as session, pytest.raises(IntegrityError):
        session.execute(delete(Job).where(Job.id == job))
    with env.factory() as session, session.begin():
        row = session.get(Job, job)
        assert row is not None
        row.status, row.closed_reason = "closed", "expired"
        row.closed_at = row.last_seen_at = env.clock() - timedelta(days=365)
    with env.factory() as session, session.begin():
        retention.remove_batch(session, now=env.clock(), keep=timedelta(days=30))
        assert session.get(Job, job) is not None
    kept = env.client.get(f"{APPS}/{app['id']}", headers=ada).json()
    assert kept["job_title"] == app["job_title"] and kept["job_state"]["state"] == "expired"


#: Under /v1/me but the same published text for everyone; no user data.
PUBLIC_TEXT = {("get", "/v1/me/prep/rubric")}


def test_every_private_route_needs_a_session(env: AppEnv) -> None:
    schema = env.client.get("/openapi.json").json()["paths"]
    private = [
        (method, path)
        for path, methods in schema.items()
        if path == "/v1/me" or path.startswith("/v1/me/")
        for method in methods
        if (method, path) not in PUBLIC_TEXT
    ]
    assert len(private) > 90
    for method, path in private:
        url = path
        while "{" in url:
            start, end = url.index("{"), url.index("}")
            url = url[:start] + str(uuid4()) + url[end + 1 :]
        response = env.client.request(method, url)
        assert response.status_code == 401, (method, path, response.status_code)


# --- reminders are sent once ------------------------------------------------------------------


def test_a_sent_follow_up_reminder_is_not_repeated_by_an_edit(env: AppEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada, next_follow_up_at=iso(env.clock()))
    assert env.deliver_reminders().sent == 1
    env.clock.advance(minutes=10)
    env.patch(ada, app["id"], notes="They replied", follow_up_note="Ask about pay")
    env.patch(ada, app["id"], status="interview")
    env.alerts(ada, reminders_enabled=False)
    env.alerts(ada, reminders_enabled=True)
    assert env.deliver_reminders().claimed == 0
    # A new time is a new reminder.
    env.patch(ada, app["id"], next_follow_up_at=iso(env.clock() + timedelta(hours=1)))
    env.clock.advance(hours=1)
    assert env.deliver_reminders().sent == 1


def test_an_interview_reminder_is_repeated_only_when_the_interview_moves(env: AppEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada)
    detail = env.client.post(
        f"{APPS}/{app['id']}/interviews",
        headers=ada,
        json={"scheduled_at": iso(env.clock() + timedelta(hours=5))},
    ).json()
    env.clock.advance(minutes=1)
    env.patch(ada, app["id"], notes="Before it is sent")
    assert len(env.reminder_rows(kind="interview")) == 1  # an edit does not replace it
    assert env.deliver_reminders().sent == 1
    env.clock.advance(minutes=30)
    env.patch(ada, app["id"], notes="Bring the portfolio")
    interview = f"{APPS}/{app['id']}/interviews/{detail['interviews'][0]['id']}"
    env.client.patch(interview, headers=ada, json={"interviewer": "Grace"})
    assert env.deliver_reminders().claimed == 0
    env.client.patch(
        interview, headers=ada, json={"scheduled_at": iso(env.clock() + timedelta(hours=8))}
    )
    assert env.deliver_reminders().sent == 1
    env.patch(ada, app["id"], notes="Again")
    assert env.deliver_reminders().claimed == 0


def test_moving_a_follow_up_back_to_a_sent_time_leaves_nothing_queued(env: AppEnv) -> None:
    ada = env.linked_user()
    first = env.clock()
    app = env.manual(ada, next_follow_up_at=iso(first))
    env.deliver_reminders()
    env.patch(ada, app["id"], next_follow_up_at=iso(first + timedelta(days=2)))
    env.patch(ada, app["id"], next_follow_up_at=iso(first))
    assert env.reminder_rows(status="pending") == []


def test_a_cancelled_reminder_stays_cancelled_until_asked_for_again(env: AppEnv) -> None:
    ada = env.linked_user()
    due = iso(env.clock() + timedelta(days=1))
    app = env.manual(ada, next_follow_up_at=due)
    [row] = env.reminder_rows()
    env.client.delete(f"{APPS}/{app['id']}/reminders/{row.id}", headers=ada)
    env.patch(ada, app["id"], notes="Unrelated")
    assert env.reminder_rows(status="pending") == []
    env.patch(ada, app["id"], next_follow_up_at=None)
    env.patch(ada, app["id"], next_follow_up_at=due)
    assert len(env.reminder_rows(status="pending")) == 1
    # The same for one the user set themselves: it can be added again.
    custom = {"remind_at": iso(env.clock() + timedelta(days=3)), "note": "Portal"}
    env.client.post(f"{APPS}/{app['id']}/reminders", headers=ada, json=custom)
    [row] = env.reminder_rows(kind="custom")
    env.client.delete(f"{APPS}/{app['id']}/reminders/{row.id}", headers=ada)
    env.patch(ada, app["id"], notes="Unrelated again")
    assert env.reminder_rows(kind="custom")[0].status == "cancelled"
    env.client.post(f"{APPS}/{app['id']}/reminders", headers=ada, json=custom)
    assert [r.status for r in env.reminder_rows(kind="custom")] == ["pending"]


def test_own_reminders_return_when_what_stopped_them_is_over(env: AppEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada)
    env.client.post(
        f"{APPS}/{app['id']}/reminders",
        headers=ada,
        json={"remind_at": iso(env.clock() + timedelta(days=2))},
    )
    env.alerts(ada, reminders_enabled=False)
    env.patch(ada, app["id"], notes="Reminders are off")
    assert env.reminder_rows(status="pending") == []
    env.alerts(ada, reminders_enabled=True)
    assert len(env.reminder_rows(status="pending")) == 1
    env.patch(ada, app["id"], status="withdrawn")
    assert env.reminder_rows(status="pending") == []
    env.patch(ada, app["id"], status="applied")
    assert len(env.reminder_rows(status="pending")) == 1


# --- a follow-up has an outcome -----------------------------------------------------------------


def test_finishing_a_follow_up_is_recorded_and_can_set_the_next(env: AppEnv) -> None:
    ada, bob = env.linked_user(), env.user("bob@example.com")
    due = env.clock() + timedelta(days=1)
    app = env.manual(ada, next_follow_up_at=iso(due), follow_up_note="Email Grace")
    url = f"{APPS}/{app['id']}/follow-up"
    assert env.client.post(url, headers=bob, json={"outcome": "sent"}).status_code == 404
    assert env.client.post(url, headers=ada, json={"outcome": "ghosted"}).status_code == 422
    past = {"outcome": "sent", "next_follow_up_at": iso(env.clock() - timedelta(days=1))}
    assert env.client.post(url, headers=ada, json=past).status_code == 422
    following = env.clock() + timedelta(days=8)
    detail = env.client.post(
        url,
        headers=ada,
        json={"outcome": "sent", "channel": "email", "next_follow_up_at": iso(following)},
    ).json()
    assert detail["next_follow_up_at"][:16] == iso(following)[:16]
    assert detail["follow_up_note"] is None
    assert [r.remind_at for r in env.reminder_rows(status="pending")] == [following]
    done, following_event = events(env, app["id"])[-2:]
    assert (done.kind, done.details) == (
        "follow_up_cleared",
        {"outcome": "sent", "channel": "email", "at": iso(due)},
    )
    assert following_event.kind == "follow_up_set"
    skipped = env.client.post(url, headers=ada, json={"outcome": "dismissed"}).json()
    assert skipped["next_follow_up_at"] is None and env.reminder_rows(status="pending") == []
    again = env.client.post(url, headers=ada, json={"outcome": "sent"})
    assert again.status_code == 409 and again.json()["code"] == "no_follow_up"


def test_export_names_the_materials_used(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    env.manual(ada, status="interview")
    [row] = env.client.get("/v1/me/export", headers=ada).json()["applications"]
    assert row["reached_interview"] is True
    assert row["resume_document_id"] is None and row["profile_version"] is None


# --- the bot -----------------------------------------------------------------------------------


def test_track_update_and_follow_up_from_the_bot(env: AppEnv) -> None:
    ada = env.linked_user()
    [job] = env.jobs(1)
    env.callback(f"save:{job}")
    env.callback(f"job:{job}")
    env.callback(buttons(env)["I applied"])
    text = env.telegram.texts(1001)[-1]
    assert "Status: Applied" in text and "does not apply for you" in text
    [app] = env.client.get(APPS, headers=ada).json()["items"]
    assert (app["job_id"], app["source"]) == (str(job), "SCREED")
    assert buttons(env)["Open application"] == (
        f"https://screed.example/miniapp?start=app_{app['id']}"
    )
    with env.factory() as session:  # saving and applying stay separate facts
        assert session.scalar(select(SavedJob.unsaved_at)) is None
    # A second tap opens the same application instead of adding another.
    env.callback(f"track:{job}")
    assert env.telegram.answers[-1][1] == "You already track this one"
    env.callback(f"job:{job}")
    assert buttons(env)["Application: Applied"] == f"app:{app['id']}"

    env.callback(buttons(env)["Application: Applied"])
    env.callback(buttons(env)["Follow up in a week"])
    detail = env.client.get(f"{APPS}/{app['id']}", headers=ada).json()
    assert detail["next_follow_up_at"][:16] == iso(env.clock() + timedelta(days=7))[:16]
    env.clock.advance(days=7)
    assert env.deliver_reminders().sent == 1
    reminder = buttons(env)
    assert reminder["Open application"].endswith(f"/miniapp?start=app_{app['id']}")
    env.callback(reminder["Follow-up sent"])
    assert env.telegram.answers[-1][1] == "Follow-up recorded"
    env.callback(reminder["Follow-up sent"])  # the old message is tapped again
    assert env.telegram.answers[-1][1] == "No follow-up is due on this application."
    env.callback(reminder["In 3 days"])
    env.clock.advance(minutes=1)
    assert env.deliver_reminders().claimed == 0

    env.callback(f"appmove:{app['id']}")
    options = buttons(env)
    assert set(options) == {
        "Interested",
        "Preparing",
        "Assessment",
        "Interview",
        "Offer",
        "Rejected",
        "Withdrawn",
    }
    env.callback(options["Rejected"])
    assert "Status: Rejected" in env.telegram.texts(1001)[-1]
    assert env.reminder_rows(status="pending") == []
    env.callback(reminder["In 3 days"])
    assert env.telegram.answers[-1][1] == "This application is rejected."
    recorded = events(env, app["id"])
    assert {e.via for e in recorded} == {"telegram"}
    assert [e.kind for e in recorded] == [
        "created",
        "follow_up_set",
        "follow_up_cleared",
        "follow_up_set",
        "status_changed",
    ]


def test_bot_buttons_reach_only_their_owner_and_show_nothing_private(env: AppEnv) -> None:
    ada = env.linked_user()
    app = env.manual(
        ada,
        "Acme <b>",
        "Engineer",
        notes="SECRET NOTE",
        contacts=[{"name": "Grace Hopper", "email": "grace@acme.example"}],
        next_follow_up_at=iso(env.clock() - timedelta(hours=1)),
        follow_up_note="SECRET REASON",
    )
    env.callback(f"app:{app['id']}")
    text = env.telegram.texts(1001)[-1]
    assert "Acme &lt;b&gt;" in text and "overdue" in text
    assert "SECRET" not in text and "Grace" not in text
    before = env.client.get(f"{APPS}/{app['id']}", headers=ada).json()
    for data in (
        f"app:{app['id']}",
        f"appmove:{app['id']}",
        f"appset:{app['id']}:rejected",
        f"fusent:{app['id']}",
        f"fuin3:{app['id']}",
    ):
        assert len(data.encode()) <= 64
        env.callback(data, tg=2002)
        assert env.telegram.answers[-1][1] == "This application is no longer available."
    assert env.telegram.texts(2002) == []
    env.callback(f"appset:{app['id']}:hired")
    env.callback("app:not-an-id")
    assert env.client.get(f"{APPS}/{app['id']}", headers=ada).json() == before


def test_bot_lists_open_applications_in_the_mini_app(env: AppEnv) -> None:
    ada = env.linked_user()
    env.message("/applications")
    assert buttons(env)["Add application"].endswith("/miniapp?start=new_application")
    app = env.manual(ada, next_follow_up_at=iso(env.clock()))
    env.client.post(
        f"{APPS}/{app['id']}/interviews",
        headers=ada,
        json={"scheduled_at": iso(env.clock() + timedelta(days=2))},
    )
    for command in ("/applications", "/interviews", "/followups"):
        env.message(command)
        assert buttons(env)["1"] == f"app:{app['id']}", command
        assert buttons(env)["Open workspace"].endswith("/miniapp?start=applications")
    for sent in env.telegram.sent:
        assert '"url": "https://screed.example/applications' not in str(sent["reply_markup"])


def test_a_date_without_reminders_is_not_called_a_reminder(env: AppEnv) -> None:
    ada = env.linked_user()
    env.settings.application_reminders_enabled = False
    app = env.manual(ada)
    env.callback(f"fuin7:{app['id']}")
    assert "listed under /followups" in env.telegram.texts(1001)[-1]


@pytest.mark.parametrize("alerts", [False, True], ids=["nothing chosen", "job alerts only"])
def test_the_bot_promises_no_reminder_to_someone_who_did_not_ask_for_them(
    env: AppEnv, alerts: bool
) -> None:
    ada = env.linked_user(reminders=False)
    if alerts:
        env.alerts(ada, enabled=True)
    app = env.manual(ada)
    env.callback(f"fuin7:{app['id']}")
    assert "reminders are off in your alert settings" in env.telegram.texts(1001)[-1]
    shown = env.client.get(f"{APPS}/{app['id']}", headers=ada).json()
    assert shown["reminders_active"] is False
    env.patch(ada, app["id"], next_follow_up_at=iso(env.clock()))
    assert env.deliver_reminders().sent == 0
    assert env.alerts(ada, reminders_enabled=True).status_code == 200
    env.callback(f"fuin3:{app['id']}")
    assert "off in your alert settings" not in env.telegram.texts(1001)[-1]
    env.clock.advance(days=3)
    assert env.deliver_reminders().sent == 1


@pytest.mark.parametrize("answer", ["sent", "lost"])
def test_archive_and_edits_never_renew_a_reminder(env: AppEnv, answer: str) -> None:
    """One due time gets one message, or one marked repeat when the answer was lost,
    whatever is done to the application meanwhile (D-097)."""
    ada = env.linked_user()
    app = env.manual(ada, next_follow_up_at=iso(env.clock()))
    if answer == "lost":
        env.telegram.failures = [tg_error(UNKNOWN_OUTCOME, 0, "ReadTimeout")]
    url = f"{APPS}/{app['id']}"
    for n in range(4):
        env.deliver_reminders(worker=f"w{n}")
        env.client.post(f"{url}/archive", headers=ada)
        env.deliver_reminders(worker=f"w{n}")
        env.client.post(f"{url}/restore", headers=ada)
        env.patch(ada, app["id"], notes=f"Edit {n}", follow_up_note=f"Note {n}")
        env.clock.advance(hours=2)
    [message] = env.telegram.sent  # after a lost answer this is the repeat, and says so
    assert ("may have this reminder already" in message["text"]) is (answer == "lost")
    assert env.reminder_rows(kind="follow_up")[0].status == "sent"


def test_archived_applications_take_no_place_in_the_repair(
    env: AppEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The worker looks at a limited number of applications whose reminder is missing.
    An archived one gets none, so it must not be looked at instead of one that does."""
    monkeypatch.setattr(reminders, "RESTORE_LIMIT", 1)
    ada = env.linked_user()
    apps = [env.manual(ada, f"Corp{n}", next_follow_up_at=iso(env.clock())) for n in range(4)]
    for app in apps[:3]:
        assert env.client.post(f"{APPS}/{app['id']}/archive", headers=ada).status_code == 200
    with env.factory() as session, session.begin():  # as code before D-097 left them
        session.execute(delete(ApplicationReminder))
    for _ in range(2):
        env.deliver_reminders()
    [message] = env.telegram.sent
    assert "Corp3" in message["text"]


def test_history_says_where_a_change_was_made(env: AppEnv) -> None:
    ada = env.linked_user()
    [job] = env.jobs(1)
    app = env.create(ada, job_id=str(job)).json()
    with env.factory() as session, session.begin():
        from screed_api.models import AuthSession

        for row in session.scalars(select(AuthSession)):
            row.client_label = "telegram-miniapp"
    env.patch(ada, app["id"], status="assessment")
    assert [e.via for e in events(env, app["id"])] == ["web", "miniapp"]
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(Application)) == 1


# --- the button contract -----------------------------------------------------------------------


def at_once(env: AppEnv, calls: list[Callable[[TestClient], Any]]) -> list[int]:
    """Statuses of requests sent at the same moment, each on its own client."""
    barrier, codes = threading.Barrier(len(calls)), []

    def run(call: Callable[[TestClient], Any]) -> None:
        client = TestClient(env.client.app, raise_server_exceptions=False)
        barrier.wait()
        codes.append(call(client).status_code)

    threads = [threading.Thread(target=run, args=(call,)) for call in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return sorted(codes)


def tap(data: str, update_id: int, *, tg: int = 1001, chat_type: str = "private") -> dict[str, Any]:
    return {
        "update_id": update_id,
        "callback_query": {
            "id": f"q{update_id}",
            "from": {"id": tg, "is_bot": False, "first_name": "Test"},
            "message": {"message_id": 5, "chat": {"id": tg, "type": chat_type}},
            "data": data,
        },
    }


def test_simultaneous_taps_track_a_job_once(env: AppEnv) -> None:
    ada = env.linked_user()
    first, second = env.jobs(2)
    headers = {"X-Telegram-Bot-Api-Secret-Token": SECRET}
    taps = [
        lambda c, n=n: c.post(
            "/v1/telegram/webhook", json=tap(f"track:{first}", 9000 + n), headers=headers
        )
        for n in range(4)
    ]
    assert at_once(env, taps) == [200] * 4
    posts = [lambda c: c.post(APPS, headers=ada, json={"job_id": str(second)})] * 4
    assert at_once(env, posts) == [201, 409, 409, 409]
    assert env.client.get(APPS, headers=ada).json()["total"] == 2


def test_simultaneous_changes_are_recorded_once(env: AppEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada, next_follow_up_at=iso(env.clock() + timedelta(days=1)))
    url = f"{APPS}/{app['id']}"
    done = [lambda c: c.post(f"{url}/follow-up", headers=ada, json={"outcome": "sent"})] * 4
    assert at_once(env, done) == [200, 409, 409, 409]
    due = iso(env.clock() + timedelta(days=3))
    moves = [
        lambda c: c.patch(url, headers=ada, json={"status": "interview", "next_follow_up_at": due})
    ] * 4
    assert at_once(env, moves) == [200] * 4
    kinds = [e.kind for e in events(env, app["id"])]
    assert kinds.count("status_changed") == 1 and kinds.count("follow_up_set") == 2
    assert len(env.reminder_rows(status="pending")) == 1


def test_repeated_and_redelivered_taps_change_nothing_more(env: AppEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada)
    env.callback(f"fuin7:{app['id']}")
    env.clock.advance(seconds=3)
    env.callback(f"fuin7:{app['id']}")
    assert env.telegram.answers[-1][1] == "Already set"
    env.callback(f"appset:{app['id']}:offer")
    env.callback(f"appset:{app['id']}:offer")
    assert env.telegram.answers[-1][1] == "Already Offer"
    sent = len(env.telegram.sent)
    update = tap(f"appset:{app['id']}:rejected", 9100)
    assert env.post_update(update).json() == {"ok": True}
    assert env.post_update(update).json() == {"ok": True, "duplicate": True}
    assert len(env.telegram.sent) == sent + 1
    assert [e.kind for e in events(env, app["id"])] == [
        "created",
        "follow_up_set",
        "status_changed",
        "status_changed",
    ]


def test_taps_that_must_not_act(env: AppEnv) -> None:
    ada = env.linked_user()
    [job] = env.jobs(1)
    app = env.manual(ada)
    data = f"appset:{app['id']}:rejected"
    before = env.client.get(f"{APPS}/{app['id']}", headers=ada).json()
    # Not from Telegram, and not from a private chat.
    assert env.post_update(tap(data, 9200), secret="wrong").status_code == 401
    assert env.post_update(tap(data, 9201), secret=None).status_code == 401
    env.post_update(tap(data, 9202, chat_type="group"))
    assert env.client.get(f"{APPS}/{app['id']}", headers=ada).json() == before
    # Gone, unknown or malformed targets are answered and leave no trace.
    env.client.delete(f"{APPS}/{app['id']}", headers=ada)
    for bad in (data, f"fusent:{app['id']}", f"app:{uuid4()}", "appmove:", "fuin3:x:y"):
        env.callback(bad)
        assert env.telegram.answers[-1][1] == "This application is no longer available.", bad
    env.callback(f"track:{uuid4()}")
    assert env.telegram.answers[-1][1] == "This job is no longer available."
    # A disabled account cannot act.
    with env.factory() as session, session.begin():
        for user in session.scalars(select(User)):
            user.status = "disabled"
    env.callback(f"track:{job}")
    assert env.telegram.answers[-1][1] == "This SCREED account is disabled."
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(Application)) == 0


def test_a_failed_reply_keeps_the_change(env: AppEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada)
    env.telegram.failures = [TelegramError("retryable", "synthetic outage")]
    env.callback(f"appset:{app['id']}:assessment")  # asserts that Telegram gets its 200
    assert env.client.get(f"{APPS}/{app['id']}", headers=ada).json()["status"] == "assessment"


def test_every_button_is_valid_and_has_a_handler(env: AppEnv) -> None:
    """Follow every button the bot can show from the career commands, and check
    it against Telegram's limits and the pages the Mini App knows."""
    ada = env.linked_user()
    [job] = env.jobs(1)
    app = env.manual(ada, next_follow_up_at=iso(env.clock()))
    env.client.post(
        f"{APPS}/{app['id']}/interviews",
        headers=ada,
        json={"scheduled_at": iso(env.clock() + timedelta(hours=5))},
    )
    assert env.deliver_reminders().sent == 2
    for command in ("/applications", "/interviews", "/followups", "/workspace"):
        env.message(command)
    env.callback(f"job:{job}")
    seen: set[str] = set()
    starts: set[str] = set()
    checked = 0
    while checked < len(env.telegram.sent):
        markup = env.telegram.sent[checked]["reply_markup"]
        checked += 1
        for row in (markup or {"inline_keyboard": []})["inline_keyboard"]:
            assert 1 <= len(row) <= 8
            for button in row:
                assert button["text"] and len(button) == 2, button
                if "web_app" in button:
                    address = button["web_app"]["url"]
                    assert address.startswith("https://screed.example/miniapp?start=")
                    starts.add(address.split("start=")[1].split("_" + app["id"])[0])
                elif "callback_data" in button:
                    data = button["callback_data"]
                    assert len(data.encode()) <= 64
                    if data not in seen and data.split(":")[0] != "menu":
                        seen.add(data)
                        env.callback(data)
                        with env.factory() as session:
                            outcome = session.scalar(
                                select(TelegramUpdate.outcome)
                                .order_by(TelegramUpdate.update_id.desc())
                                .limit(1)
                            )
                        assert outcome not in (None, "unknown_callback"), data
        assert checked < 200
    actions = {data.split(":")[0] for data in seen}
    assert {"app", "appmove", "appset", "fusent", "fuin3", "fuin7", "track", "save"} <= actions
    assert {"plan", "again", "apparch", "appback"} <= actions
    assert "app" in starts and "applications" in starts

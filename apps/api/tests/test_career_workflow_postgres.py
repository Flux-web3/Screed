"""The candidate workflow across surfaces: applications stay private and apart
from the catalogue, a reminder is sent once, follow-ups have an outcome, and
the bot can track, update and open an application.

All data is synthetic: jobs come from the fixture boards, Telegram is a fake.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from test_applications_postgres import APPS, AppEnv, env, iso

from screed_api.catalogue import retention
from screed_api.models import Application, ApplicationEvent, Company, Job, SavedJob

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
    env.callback(buttons(env)["I applied to this job"])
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
    assert set(options) == {"Assessment", "Interview", "Offer", "Rejected", "Withdrawn"}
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
        contact_name="Grace Hopper",
        contact_email="grace@acme.example",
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

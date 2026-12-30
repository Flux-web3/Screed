"""Corrections of the application workspace: a delivered reminder is not sent again, a stage
set by mistake leaves the figures, a closed application has nothing coming up, merging two
adverts loses nothing the user made, and the calendar.

All data is synthetic: jobs come from the fixture boards, Telegram is a fake.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker
from test_applications_postgres import APPS, AppEnv, iso
from test_search_api_postgres import ingest

from screed_api.catalogue import duplicates
from screed_api.models import CareerDocument, Job, JobSource, PrepPlan, SavedJob

pytestmark = pytest.mark.postgres


@pytest.fixture()
def env(pg_session_factory: sessionmaker[Session]) -> AppEnv:
    ingest(pg_session_factory, "fixture_board_a")
    ingest(pg_session_factory, "fixture_board_b")
    return AppEnv(pg_session_factory, application_reminders_enabled=True)


def interview(env: AppEnv, headers: dict[str, str], app: str, at: datetime, **body: Any) -> str:
    before = env.client.get(f"{APPS}/{app}", headers=headers).json()["interviews"]
    response = env.client.post(
        f"{APPS}/{app}/interviews", headers=headers, json={"scheduled_at": iso(at), **body}
    )
    assert response.status_code == 201, response.text
    known = {i["id"] for i in before}
    return next(i["id"] for i in response.json()["interviews"] if i["id"] not in known)


def change(env: AppEnv, headers: dict[str, str], app: str, item: str, **body: Any) -> None:
    response = env.client.patch(f"{APPS}/{app}/interviews/{item}", headers=headers, json=body)
    assert response.status_code == 200, response.text


# --- a delivered reminder stays delivered ----------------------------------------------------


def test_editing_an_application_does_not_repeat_a_delivered_follow_up(env: AppEnv) -> None:
    ada = env.linked_user()
    due = env.clock() + timedelta(hours=1)
    app = env.manual(ada, next_follow_up_at=iso(due), follow_up_note="Email Grace")
    env.clock.advance(hours=2)
    assert env.deliver_reminders().sent == 1
    env.patch(ada, app["id"], notes="They answered the phone")
    env.patch(ada, app["id"], status="assessment", follow_up_note="Email Grace again")
    assert env.deliver_reminders().sent == 0
    assert len(env.reminder_rows(kind="follow_up")) == 1
    # Another time is another reminder.
    env.patch(ada, app["id"], next_follow_up_at=iso(env.clock() + timedelta(hours=1)))
    env.clock.advance(hours=2)
    assert env.deliver_reminders().sent == 1


def test_editing_an_interview_does_not_repeat_its_reminder_but_moving_it_does(env: AppEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada)["id"]
    # Inside the last 24 hours, where the reminder is due at once.
    item = interview(env, ada, app, env.clock() + timedelta(hours=10))
    assert env.deliver_reminders().sent == 1
    env.clock.advance(minutes=10)
    change(env, ada, app, item, notes="Ask about the team")
    env.patch(ada, app, notes="Bring the certificate")
    assert env.deliver_reminders().sent == 0
    env.clock.advance(minutes=10)
    change(env, ada, app, item, scheduled_at=iso(env.clock() + timedelta(hours=8)))
    assert env.deliver_reminders().sent == 1
    env.clock.advance(minutes=10)
    env.patch(ada, app, notes="Ready")
    assert env.deliver_reminders().sent == 0


def test_a_reminder_the_user_cancelled_stays_cancelled(env: AppEnv) -> None:
    ada = env.linked_user()
    due = env.clock() + timedelta(days=1)
    app = env.manual(ada, next_follow_up_at=iso(due))["id"]
    [reminder] = env.reminder_rows(kind="follow_up")
    env.clock.advance(minutes=1)
    path = f"{APPS}/{app}/reminders/{reminder.id}"
    assert env.client.delete(path, headers=ada).status_code < 300
    env.patch(ada, app, notes="No reminder needed")
    assert env.reminder_rows(status="pending") == []
    # Asking for it again works.
    env.clock.advance(minutes=1)
    env.patch(ada, app, next_follow_up_at=None)
    env.patch(ada, app, next_follow_up_at=iso(due))
    assert len(env.reminder_rows(status="pending")) == 1


def test_an_application_opened_again_gets_its_undelivered_reminder_back(env: AppEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada, next_follow_up_at=iso(env.clock() + timedelta(days=1)))["id"]
    env.patch(ada, app, status="rejected")
    assert env.reminder_rows(status="pending") == []
    env.patch(ada, app, status="applied")
    assert len(env.reminder_rows(status="pending")) == 1


# --- a closed application has nothing coming up ----------------------------------------------


def test_interviews_of_closed_applications_are_not_coming_up(env: AppEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada)["id"]
    interview(env, ada, app, env.clock() + timedelta(days=2))
    assert len(env.client.get(f"{APPS}/interviews", headers=ada).json()) == 1
    env.patch(ada, app, status="rejected")
    assert env.client.get(f"{APPS}/interviews", headers=ada).json() == []
    assert env.client.get(f"{APPS}/overview", headers=ada).json()["upcoming_interviews"] == []
    assert env.client.get("/v1/me/prep", headers=ada).json()["upcoming"] == []
    assert env.client.get(f"{APPS}/{app}", headers=ada).json()["next_interview_at"] is None
    env.telegram.sent.clear()
    env.message("/interviews")
    assert "No upcoming interviews" in env.telegram.sent[-1]["text"]


# --- figures ---------------------------------------------------------------------------------


def figures(env: AppEnv, headers: dict[str, str]) -> dict[str, Any]:
    return env.client.get(f"{APPS}/analytics", headers=headers).json()


def test_a_stage_set_by_mistake_leaves_the_figures(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    ids = [env.manual(ada, c, "Role")["id"] for c in "ABCDEF"]
    for stage in ("interview", "offer"):
        env.patch(ada, ids[0], status=stage)
        env.patch(ada, ids[0], status="applied")
    data = figures(env, ada)
    assert data["interview_rate"]["numerator"] == 0
    assert data["offer_rate"]["numerator"] == 0
    assert data["responses_measured"] == 0
    # An interview that took place is not undone by the stage.
    item = interview(env, ada, ids[1], env.clock() + timedelta(hours=1))
    change(env, ada, ids[1], item, status="completed")
    env.patch(ada, ids[1], status="applied")
    assert figures(env, ada)["interview_rate"]["numerator"] == 1


@pytest.mark.parametrize("end", ["withdrawn", "rejected"])
def test_an_offer_counts_after_it_ended(env: AppEnv, end: str) -> None:
    ada = env.user("ada@example.com")
    ids = [env.manual(ada, c, "Role")["id"] for c in "ABCDE"]
    env.patch(ada, ids[0], status="offer")
    env.patch(ada, ids[0], status=end)
    env.patch(ada, ids[1], status=end)
    env.create(ada, company_name="Z", job_title="Offered at once", status="offer")
    assert figures(env, ada)["offer_rate"]["numerator"] == 2


# --- merging two adverts of one vacancy ------------------------------------------------------


def two_adverts(env: AppEnv) -> tuple[UUID, UUID]:
    with env.factory() as session:
        pairs = session.execute(select(Job.id, JobSource.source_id).join(JobSource)).all()
    sources: dict[UUID, set[Any]] = {}
    for job_id, source_id in pairs:
        sources.setdefault(job_id, set()).add(source_id)
    order = sorted(sources, key=str)
    return next((a, b) for a in order for b in order if not sources[a] & sources[b])


def merge(env: AppEnv, canonical: UUID, duplicate: UUID) -> None:
    with env.factory() as session, session.begin():
        duplicates.merge_jobs(
            session, canonical_id=canonical, duplicate_id=duplicate, now=env.clock()
        )


def saved(env: AppEnv, headers: dict[str, str]) -> list[str]:
    page = env.client.get("/v1/me/saved-jobs", headers=headers).json()
    return [item["job"]["id"] for item in page["items"]]


def test_a_saved_copy_stays_saved_and_is_listed_once(env: AppEnv) -> None:
    kept, copy = two_adverts(env)
    users = {name: env.user(f"{name}@example.com") for name in ("both", "removed", "gone")}

    def put(who: str, job: UUID, on: bool = True) -> None:
        path = f"/v1/me/saved-jobs/{job}"
        response = (env.client.put if on else env.client.delete)(path, headers=users[who])
        assert response.status_code < 300, response.text

    put("both", kept), put("both", copy)
    put("removed", kept), put("removed", kept, on=False), put("removed", copy)
    put("gone", kept), put("gone", kept, on=False)
    put("gone", copy), put("gone", copy, on=False)
    merge(env, kept, copy)
    assert saved(env, users["both"]) == [str(kept)]
    assert saved(env, users["removed"]) == [str(kept)]
    assert saved(env, users["gone"]) == []
    with env.factory() as session:  # nothing is deleted
        assert len(session.scalars(select(SavedJob.id)).all()) == 6


def test_plans_and_documents_follow_the_vacancy(env: AppEnv) -> None:
    kept, copy = two_adverts(env)
    ada = env.user("ada@example.com")
    env.create(ada, job_id=str(kept))
    on_copy = env.create(ada, job_id=str(copy)).json()["id"]
    now = env.clock()
    with env.factory() as session, session.begin():
        user = session.scalar(select(PrepPlan.user_id)) or UUID(
            env.client.get("/v1/me", headers=ada).json()["id"]
        )
        for app in (None, UUID(on_copy)):
            session.add(
                PrepPlan(
                    user_id=user, job_id=copy, application_id=app, title="P", job_title="T",
                    created_at=now, updated_at=now,
                )
            )  # fmt: skip
            session.add(
                CareerDocument(
                    user_id=user, job_id=copy, application_id=app, title="D", kind="resume",
                    created_at=now, updated_at=now,
                )
            )  # fmt: skip
    merge(env, kept, copy)
    with env.factory() as session:
        for made in (PrepPlan, CareerDocument):
            found = {r.application_id: r.job_id for r in session.scalars(select(made))}
            # The application on the copy stays there, because the user tracks both.
            assert found == {None: kept, UUID(on_copy): copy}


# --- the calendar ----------------------------------------------------------------------------


def month(env: AppEnv, headers: dict[str, str]) -> list[Any]:
    span = {
        "start": iso(env.clock() - timedelta(days=5)),
        "end": iso(env.clock() + timedelta(days=30)),
    }
    response = env.client.get(f"{APPS}/calendar", headers=headers, params=span)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_the_calendar_holds_everything_with_a_date(env: AppEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    now = env.clock()
    app = env.manual(ada, next_follow_up_at=iso(now + timedelta(days=3)), follow_up_note="Ask")
    interview(env, ada, app["id"], now + timedelta(days=5))
    interview(env, ada, app["id"], now + timedelta(days=4), kind="assessment")
    env.client.post(
        f"{APPS}/{app['id']}/reminders",
        headers=ada,
        json={"remind_at": iso(now + timedelta(days=6)), "note": "Read"},
    )
    [listed, kept] = env.jobs(2)
    with env.factory() as session, session.begin():
        for job, days in ((listed, 7), (kept, 8)):
            closes = now + timedelta(days=days)
            session.execute(update(Job).where(Job.id == job).values(closes_at=closes))
    started = env.client.post(f"{APPS}/start", headers=ada, json={"job_id": str(listed)})
    assert started.status_code < 300, started.text
    for job in (listed, kept):  # the tracked one is listed once, as an application
        env.client.put(f"/v1/me/saved-jobs/{job}", headers=ada)

    found = month(env, ada)
    assert [i["kind"] for i in found] == [
        "follow_up",
        "assessment",
        "interview",
        "reminder",
        "deadline",
        "saved_deadline",
    ]
    assert found[0]["note"] == "Ask" and found[0]["application_id"] == app["id"]
    assert found[4]["on"] == (now + timedelta(days=7)).date().isoformat()
    assert found[4]["at"] is None and found[4]["job_id"] == str(listed)
    assert found[5]["application_id"] is None and found[5]["job_id"] == str(kept)
    assert month(env, bob) == []

    # Sent: the last day to apply is over. Closed: nothing is due any more.
    env.patch(ada, found[4]["application_id"], status="applied")
    env.patch(ada, app["id"], status="rejected")
    assert [i["kind"] for i in month(env, ada)] == ["saved_deadline"]


def test_a_past_interview_stays_in_the_calendar(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada)["id"]
    item = interview(env, ada, app, env.clock() + timedelta(days=1))
    env.clock.advance(days=2)
    change(env, ada, app, item, status="completed")
    env.patch(ada, app, status="rejected")
    [entry] = month(env, ada)
    assert entry["kind"] == "interview" and entry["done"] is True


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
        response = env.client.get(f"{APPS}/calendar", headers=ada, params=params)
        assert response.status_code == 422, params

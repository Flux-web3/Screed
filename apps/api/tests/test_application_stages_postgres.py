"""From interested to applied again: stages before applying, how and when an
application was sent, notes on a change, the archive, and repeat attempts.

All data is synthetic: jobs come from the fixture boards, Telegram is a fake.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, update
from test_applications_postgres import APPS, AppEnv, env, iso
from test_career_workflow_postgres import at_once, buttons, events

from screed_api.catalogue import duplicates
from screed_api.models import Application, Job, JobSource, PrepPlan, SavedJob

pytestmark = pytest.mark.postgres
__all__ = ["env"]


def get(env: AppEnv, headers: dict[str, str], app_id: str) -> dict[str, Any]:
    response = env.client.get(f"{APPS}/{app_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def post(env: AppEnv, headers: dict[str, str], app_id: str, action: str) -> Any:
    return env.client.post(f"{APPS}/{app_id}/{action}", headers=headers)


def analytics(env: AppEnv, headers: dict[str, str]) -> dict[str, Any]:
    return env.client.get(f"{APPS}/analytics", headers=headers).json()


# --- before applying --------------------------------------------------------------------------


def test_an_unsent_application_has_no_date_and_is_not_counted(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    [job] = env.jobs(1)
    app = env.create(ada, job_id=str(job), status="interested").json()
    assert (app["status"], app["applied_on"]) == ("interested", None)
    moved = env.patch(ada, app["id"], status="preparing").json()
    assert (moved["status"], moved["applied_on"]) == ("preparing", None)
    assert analytics(env, ada)["total"] == 0
    overview = env.client.get(f"{APPS}/overview", headers=ada).json()
    assert overview["total"] == 1 and overview["by_status"] == {"preparing": 1}
    for body in (
        {"applied_on": "2026-01-05"},
        {"submission_channel": "email"},
        {"confirmation_reference": "R-1"},
    ):
        assert env.patch(ada, app["id"], **body).status_code == 422, body
        refused = env.create(ada, company_name="B", job_title="C", status="preparing", **body)
        assert refused.status_code == 422, body


def test_marking_as_applied_records_when_how_and_the_reference(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    [job] = env.jobs(1)
    app = env.create(ada, job_id=str(job), status="preparing").json()
    day = (env.clock() - timedelta(days=2)).date().isoformat()
    sent = env.patch(
        ada,
        app["id"],
        status="applied",
        applied_on=day,
        submission_channel="company_site",
        confirmation_reference="ABC-123",
        status_note="Sent with the short cover letter",
    ).json()
    assert (sent["applied_on"], sent["submission_channel"], sent["confirmation_reference"]) == (
        day,
        "company_site",
        "ABC-123",
    )
    # One change is one entry in the history, filed under the day it was sent.
    [latest] = [e for e in sent["events"] if e["kind"] == "status_changed"]
    assert len(sent["events"]) == 2 and latest["occurred_at"][:10] == day
    assert (latest["from_status"], latest["to_status"]) == ("preparing", "applied")
    assert latest["note"] == "Sent with the short cover letter"
    assert latest["details"] == {"applied_on": day, "channel": "company_site"}
    assert "ABC-123" not in str(latest)
    assert analytics(env, ada)["total"] == 1
    assert env.patch(ada, app["id"], applied_on=None).status_code == 422
    assert env.patch(ada, app["id"], submission_channel="carrier_pigeon").status_code == 422

    # A correction: it was not sent after all. The history still says what was recorded.
    back = env.patch(ada, app["id"], status="preparing").json()
    assert (
        back["applied_on"] is back["submission_channel"] is back["confirmation_reference"] is None
    )
    assert back["events"][0]["details"] == {"not_sent": day}
    assert analytics(env, ada)["total"] == 0


def test_the_default_date_is_the_users_own_day(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    settings = "/v1/me/notifications/settings"
    changed = env.client.patch(settings, headers=ada, json={"timezone": "Pacific/Kiritimati"})
    assert changed.status_code == 200, changed.text
    env.clock.now = env.clock().replace(hour=20)
    app = env.manual(ada)
    assert app["applied_on"] == (env.clock() + timedelta(hours=14)).date().isoformat()


def test_a_change_can_be_recorded_for_the_moment_it_happened(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada, applied_on=(env.clock() - timedelta(days=10)).date().isoformat())
    then = env.clock() - timedelta(days=4)
    moved = env.patch(ada, app["id"], status="interview", occurred_at=iso(then)).json()
    assert moved["status_changed_at"][:19] == iso(then)[:19] == moved["first_response_at"][:19]
    assert moved["events"][0]["occurred_at"][:19] == iso(then)[:19]
    assert moved["events"][0]["created_at"][:19] == iso(env.clock())[:19]
    for body, code in (
        ({"status": "offer", "occurred_at": iso(env.clock() + timedelta(days=1))}, 422),
        ({"status": "offer", "occurred_at": "2026-01-01T10:00:00"}, 422),  # no time zone
        ({"status_note": "no change to describe"}, 409),
        ({"status": "interview", "status_note": "same status"}, 409),
        ({"status": "offer", "status_note": "x" * 501}, 422),
    ):
        assert env.patch(ada, app["id"], **body).status_code == code, body
    assert get(env, ada, app["id"])["status"] == "interview"


def test_withdrawing_before_applying_counts_nowhere(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = env.manual(ada, status="interested")
    gone = env.patch(ada, app["id"], status="withdrawn").json()
    assert (gone["applied_on"], gone["first_response_at"]) == (None, None)
    assert analytics(env, ada)["total"] == 0
    # Reopened as applied, it gets today's date.
    again = env.patch(ada, app["id"], status="applied").json()
    assert again["applied_on"] == env.clock().date().isoformat()


def test_similar_manual_records_are_flagged_before_they_are_sent(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    env.manual(ada, "Acme Ltd", "Data Engineer", status="interested")
    second = env.create(ada, company_name="ACME ltd.", job_title="data engineer")
    assert second.status_code == 409 and second.json()["code"] == "similar_application"


# --- archive ----------------------------------------------------------------------------------


def test_archive_sets_aside_without_losing_anything(env: AppEnv) -> None:
    ada = env.linked_user()
    due = env.clock() + timedelta(days=1)
    app = env.manual(ada, notes="keep me", next_follow_up_at=iso(due))
    env.manual(ada, "Globex", "Designer")
    archived = post(env, ada, app["id"], "archive").json()
    assert archived["archived_at"] and archived["notes"] == "keep me"
    assert post(env, ada, app["id"], "archive").status_code == 200  # repeating it is harmless
    assert [e.kind for e in events(env, app["id"])].count("archived") == 1

    listed = env.client.get(APPS, headers=ada).json()
    assert [a["company_name"] for a in listed["items"]] == ["Globex"]
    aside = env.client.get(APPS, headers=ada, params={"archived": "true"}).json()
    assert [a["id"] for a in aside["items"]] == [app["id"]]
    overview = env.client.get(f"{APPS}/overview", headers=ada).json()
    assert (overview["total"], overview["archived"]) == (1, 1)
    assert overview["follow_ups_due_soon"] == []
    assert analytics(env, ada)["total"] == 2  # it was still an application

    # Read-only until it is restored; nothing is sent about it.
    assert env.patch(ada, app["id"], notes="x").json()["code"] == "archived"
    for path, body in (
        ("interviews", {"scheduled_at": iso(due)}),
        ("reminders", {"remind_at": iso(due)}),
        ("follow-up", {"outcome": "sent"}),
    ):
        refused = env.client.post(f"{APPS}/{app['id']}/{path}", headers=ada, json=body)
        assert refused.status_code == 409, path
    env.clock.advance(days=1)
    assert env.deliver_reminders().sent == 0
    restored = post(env, ada, app["id"], "restore").json()
    assert restored["archived_at"] is None and restored["next_follow_up_at"]
    assert env.deliver_reminders().sent == 1


def test_a_reminder_already_queued_is_not_sent_after_archiving(env: AppEnv) -> None:
    ada = env.linked_user()
    app = env.manual(ada, next_follow_up_at=iso(env.clock()))
    with env.factory() as session, session.begin():  # archived with the reminder left queued
        session.execute(update(Application).values(archived_at=env.clock()))
    assert env.deliver_reminders().sent == 0
    [row] = env.reminder_rows()
    assert (row.status, row.status_reason) == ("cancelled", "application_archived"), app


# --- more than one attempt --------------------------------------------------------------------


def test_apply_again_keeps_both_attempts(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    [job] = env.jobs(1)
    first = env.create(ada, job_id=str(job)).json()
    refused = env.create(ada, job_id=str(job), confirm_distinct=True)
    assert refused.json()["code"] == "already_tracked"  # one open attempt at a time
    env.patch(ada, first["id"], status="rejected")
    asked = env.create(ada, job_id=str(job))
    assert (asked.status_code, asked.json()["code"]) == (409, "previous_attempt")
    assert asked.json()["existing_application_id"] == first["id"]
    second = env.create(ada, job_id=str(job), confirm_distinct=True)
    assert second.status_code == 201
    second = second.json()
    assert [a["id"] for a in second["other_attempts"]] == [first["id"]]
    assert get(env, ada, first["id"])["other_attempts"][0]["id"] == second["id"]
    assert get(env, ada, first["id"])["status"] == "rejected"
    [state] = env.client.get(f"{APPS}/by-job", headers=ada, params={"job_id": str(job)}).json()
    assert state["application_id"] == second["id"] and state["archived"] is False

    # Reopening the first would make two open attempts.
    reopened = env.patch(ada, first["id"], status="interview")
    assert (reopened.status_code, reopened.json()["code"]) == (409, "already_tracked")
    assert get(env, ada, first["id"])["status"] == "rejected"
    post(env, ada, second["id"], "archive")
    assert env.patch(ada, first["id"], status="interview").status_code == 200
    clash = post(env, ada, second["id"], "restore")
    assert (clash.status_code, clash.json()["existing_application_id"]) == (409, first["id"])
    assert get(env, ada, second["id"])["archived_at"] is not None


def test_simultaneous_second_attempts_make_one(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    [job] = env.jobs(1)
    first = env.create(ada, job_id=str(job), status="rejected").json()
    old = [env.create(ada, job_id=str(job), confirm_distinct=True).json()]
    env.patch(ada, old[0]["id"], status="withdrawn")
    again = [
        lambda c: c.post(APPS, headers=ada, json={"job_id": str(job), "confirm_distinct": True})
    ] * 3
    # Reopening an old one at the same moment competes for the same place.
    reopen = [
        lambda c: c.patch(f"{APPS}/{first['id']}", headers=ada, json={"status": "applied"}),
        lambda c: c.patch(f"{APPS}/{old[0]['id']}", headers=ada, json={"status": "applied"}),
    ]
    codes = at_once(env, again + reopen)
    assert len([c for c in codes if c in (200, 201)]) == 1 and codes.count(409) == 4, codes


def test_saved_job_starts_as_preparing_and_a_later_attempt_is_confirmed(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    [job] = env.jobs(1)
    env.client.put(f"/v1/me/saved-jobs/{job}", headers=ada)
    body = {"job_id": str(job), "from_saved": True}
    app = env.create(ada, **body, status="preparing").json()
    assert (app["status"], app["applied_on"]) == ("preparing", None)
    env.patch(ada, app["id"], status="withdrawn")
    assert env.create(ada, **body).json()["code"] == "previous_attempt"
    assert env.create(ada, **body, confirm_distinct=True).status_code == 201


def test_another_user_can_do_none_of_this(env: AppEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    [job] = env.jobs(1)
    app = env.create(ada, job_id=str(job), status="preparing").json()
    for action in ("archive", "restore"):
        assert post(env, bob, app["id"], action).status_code == 404
        assert env.client.post(f"{APPS}/{app['id']}/{action}").status_code == 401
        assert post(env, bob, str(uuid4()), action).status_code == 404
    assert env.patch(bob, app["id"], status="applied").status_code == 404
    mine = env.create(bob, job_id=str(job)).json()  # bob's own attempt is his first
    assert mine["other_attempts"] == []
    assert get(env, ada, app["id"])["other_attempts"] == []


def test_export_holds_every_attempt_and_what_was_written(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    [job] = env.jobs(1)
    app = env.create(ada, job_id=str(job), submission_channel="referral").json()
    env.patch(ada, app["id"], status="rejected", status_note="They hired internally")
    env.create(ada, job_id=str(job), status="interested", confirm_distinct=True)
    post(env, ada, app["id"], "archive")
    exported = env.client.get("/v1/me/export", headers=ada).json()["applications"]
    assert {a["status"] for a in exported} == {"rejected", "interested"}
    [old] = [a for a in exported if a["status"] == "rejected"]
    assert old["submission_channel"] == "referral" and old["archived_at"]
    assert "They hired internally" in [e["note"] for e in old["events"]]


# --- the same journey from the bot ------------------------------------------------------------


def test_the_whole_journey_from_the_bot(env: AppEnv) -> None:
    ada = env.linked_user()
    [job] = env.jobs(1)
    env.callback(f"job:{job}")
    env.callback(buttons(env)["Preparing to apply"])
    text = env.telegram.texts(1001)[-1]
    assert "Status: Preparing" in text and "Not sent" in text and "does not apply for you" in text
    env.callback(f"job:{job}")
    env.callback(buttons(env)["Application: Preparing"])
    env.callback(buttons(env)["In 3 days"])
    env.clock.advance(days=3)
    assert env.deliver_reminders().sent == 1
    assert "Not sent yet" in env.telegram.texts(1001)[-1]
    env.callback(buttons(env)["I applied"])  # from the reminder itself
    [app] = env.client.get(APPS, headers=ada).json()["items"]
    assert (app["status"], app["applied_on"]) == ("applied", env.clock().date().isoformat())
    env.callback(f"appset:{app['id']}:rejected")
    card = buttons(env)
    assert "I applied again" in card
    env.callback(f"track:{job}")  # the first button never adds a second attempt
    assert env.telegram.answers[-1][1] == "You applied before"
    env.callback(card["Archive"])
    assert "(archived)" in env.telegram.texts(1001)[-1]
    env.callback(card["Archive"])
    env.message("/applications")
    assert "no applications in progress" in env.telegram.texts(1001)[-1]
    env.callback(f"appset:{app['id']}:offer")
    assert env.telegram.answers[-1][1] == "Restore this application to change it."

    env.callback(card["I applied again"])
    assert "Other attempts at this job: 1" in env.telegram.texts(1001)[-1]
    env.callback(card["I applied again"])  # tapped again on the old message
    assert env.telegram.answers[-1][1] == "You already track this one"
    env.callback(f"appback:{app['id']}")  # a closed attempt can come back beside it
    assert env.telegram.answers[-1][1] == "Restored"
    assert "I applied again" not in buttons(env)
    env.callback(f"appset:{app['id']}:interview")
    assert env.telegram.answers[-1][1] == "You already track an application for this job."
    listed = env.client.get(APPS, headers=ada).json()
    assert sorted(a["status"] for a in listed["items"]) == ["applied", "rejected"]


# --- merged listings --------------------------------------------------------------------------


def mergeable(env: AppEnv) -> tuple[UUID, UUID]:
    with env.factory() as session:
        pairs = session.execute(
            select(Job.id, JobSource.source_id).join(JobSource).order_by(Job.id)
        ).all()
    sources: dict[UUID, set[Any]] = {}
    for job_id, source_id in pairs:
        sources.setdefault(job_id, set()).add(source_id)
    return next((c, d) for c in sources for d in sources if c != d and not sources[c] & sources[d])


def test_a_merge_carries_every_private_record_over(env: AppEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    canonical, duplicate = mergeable(env)
    # Ada: rejected on one listing, open on the other; both belong to the vacancy.
    closed = env.create(ada, job_id=str(canonical), status="rejected").json()
    active = env.create(ada, job_id=str(duplicate)).json()
    # Bob unsaved the listing that survives and saved the one that goes.
    env.client.put(f"/v1/me/saved-jobs/{canonical}", headers=bob)
    env.client.delete(f"/v1/me/saved-jobs/{canonical}", headers=bob)
    env.client.put(f"/v1/me/saved-jobs/{duplicate}", headers=bob)
    plan = env.client.post("/v1/me/prep/plans", headers=ada, json={"job_id": str(duplicate)})
    assert plan.status_code == 201, plan.text
    with env.factory() as session, session.begin():
        duplicates.merge_jobs(
            session, canonical_id=canonical, duplicate_id=duplicate, now=env.clock()
        )
    with env.factory() as session:
        jobs = dict(session.execute(select(Application.id, Application.job_id)).all())
        assert jobs == {UUID(closed["id"]): canonical, UUID(active["id"]): canonical}
        assert set(session.scalars(select(PrepPlan.job_id))) == {canonical}
        kept = session.scalar(select(SavedJob.unsaved_at).where(SavedJob.job_id == canonical))
        assert kept is None
    assert [a["id"] for a in get(env, ada, active["id"])["other_attempts"]] == [closed["id"]]
    saved = env.client.get("/v1/me/saved-jobs", headers=bob).json()
    assert str(canonical) in str(saved)

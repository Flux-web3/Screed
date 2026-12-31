"""Screening, the archive, contacts and offers of applications (D-179)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker
from test_accounts_postgres import PASSWORD
from test_applications_postgres import APPS, AppEnv
from test_search_api_postgres import ingest

from screed_api.applications import details
from screed_api.models import ApplicationContact, ApplicationOffer, ApplicationReminder

pytestmark = pytest.mark.postgres


Headers = dict[str, str]


@pytest.fixture()
def env(pg_session_factory: sessionmaker[Session]) -> AppEnv:
    ingest(pg_session_factory, "fixture_board_a")
    ingest(pg_session_factory, "fixture_board_b")
    return AppEnv(pg_session_factory, application_reminders_enabled=True)


def manual(env: AppEnv, headers: Headers, **body: Any) -> dict[str, Any]:
    return env.manual(headers, body.pop("company_name", "Acme"), **body)


def detail(env: AppEnv, headers: Headers, app: str) -> dict[str, Any]:
    return env.client.get(f"{APPS}/{app}", headers=headers).json()


def patch(env: AppEnv, headers: Headers, app: str, **changes: Any) -> dict[str, Any]:
    response = env.client.patch(f"{APPS}/{app}", headers=headers, json=changes)
    assert response.status_code == 200, response.text
    return response.json()


def listed(env: AppEnv, headers: Headers, **params: Any) -> dict[str, Any]:
    return env.client.get(APPS, headers=headers, params=params).json()


def reminders(env: AppEnv) -> list[tuple[str, str | None]]:
    with env.factory() as session:
        rows = session.scalars(select(ApplicationReminder).order_by(ApplicationReminder.created_at))
        return [(r.status, r.status_reason) for r in rows]


def test_screening_counts_as_an_answer_and_can_be_corrected(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = manual(env, ada)["id"]
    seen = patch(env, ada, app, status="screening")
    assert seen["status"] == "screening" and seen["first_response_at"]
    assert listed(env, ada, status="screening")["total"] == 1
    # An interview moves it on; setting it back to "applied" takes the answer back.
    at = (env.clock() + timedelta(days=2)).isoformat()
    booked = env.client.post(f"{APPS}/{app}/interviews", headers=ada, json={"scheduled_at": at})
    assert booked.json()["status"] == "interview"
    assert patch(env, ada, app, status="applied")["first_response_at"] is None


def test_archiving_takes_it_off_the_board_and_stops_what_was_planned(env: AppEnv) -> None:
    ada = env.linked_user()
    soon = (env.clock() + timedelta(days=2)).isoformat()
    app = manual(env, ada, status="interview", next_follow_up_at=soon)["id"]
    other = manual(env, ada, company_name="Other", title="Nurse")["id"]
    env.client.post(f"{APPS}/{app}/interviews", headers=ada, json={"scheduled_at": soon})
    assert {s for s, _ in reminders(env)} == {"pending"}

    away = patch(env, ada, app, archived=True)
    assert away["archived_at"] and away["status"] == "interview"
    assert away["next_interview_at"] is None
    assert away["events"][0]["kind"] == "archived"
    assert {r for r in reminders(env)} == {("cancelled", "application_archived")}
    board, archive = listed(env, ada), listed(env, ada, archived=True)
    assert [a["id"] for a in board["items"]] == [other] and board["elsewhere"] == 1
    assert [a["id"] for a in archive["items"]] == [app] and archive["elsewhere"] == 1
    assert board["counts"] == {"applied": 1} and archive["counts"] == {"interview": 1}
    seen = env.client.get(f"{APPS}/overview", headers=ada).json()
    assert (seen["total"], seen["archived"], seen["by_status"]) == (2, 1, {"applied": 1})
    assert seen["upcoming_interviews"] == seen["follow_ups_due_soon"] == []
    assert env.client.get(f"{APPS}/interviews", headers=ada).json() == []
    window = {
        "start": env.clock().isoformat(),
        "end": (env.clock() + timedelta(days=9)).isoformat(),
    }
    assert env.client.get(f"{APPS}/calendar", headers=ada, params=window).json()["items"] == []
    refused = env.client.post(f"{APPS}/{app}/reminders", headers=ada, json={"remind_at": soon})
    assert refused.status_code == 409
    # The figures of the search do not change.
    assert env.client.get(f"{APPS}/analytics", headers=ada).json()["total"] == 2

    back = patch(env, ada, app, archived=False)
    assert back["archived_at"] is None and back["next_interview_at"]
    assert [s for s, _ in reminders(env)].count("pending") == 2
    # Doing it again changes nothing.
    assert len(patch(env, ada, app, archived=False)["events"]) == len(back["events"])


def test_going_on_with_an_archived_application_brings_it_back(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = manual(env, ada)["id"]
    patch(env, ada, app, archived=True)
    # A note does not.
    assert patch(env, ada, app, notes="Asked again")["archived_at"]
    moved = patch(env, ada, app, status="offer")
    assert moved["archived_at"] is None
    assert [e["kind"] for e in moved["events"][:2]] == ["status_changed", "unarchived"]
    patch(env, ada, app, archived=True)
    at = (env.clock() + timedelta(days=2)).isoformat()
    booked = env.client.post(f"{APPS}/{app}/interviews", headers=ada, json={"scheduled_at": at})
    assert booked.json()["archived_at"] is None


def test_only_opened_adverts_nobody_touched_are_archived(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    jobs = [j["id"] for j in env.client.get("/v1/jobs", params={"limit": 4}).json()["items"]]
    started = [
        env.client.post(f"{APPS}/start", headers=ada, json={"job_id": j}).json()["application_id"]
        for j in jobs
    ]
    sent = manual(env, ada)["id"]
    patch(env, ada, started[1], notes="Ask Chidi first")
    later = (env.clock() + timedelta(days=60)).isoformat()
    patch(env, ada, started[2], next_follow_up_at=later)
    env.clock.advance(days=29)
    with env.factory() as session, session.begin():
        assert details.archive_untouched(session, env.clock()) == 0
    # The session has run out by now.
    token = env.login("ada@example.com").json()["access_token"]
    ada = {"Authorization": f"Bearer {token}"}
    patch(env, ada, started[3], location="Lagos")
    env.clock.advance(days=2)
    with env.factory() as session, session.begin():
        assert details.archive_untouched(session, env.clock()) == 1
    with env.factory() as session, session.begin():
        assert details.archive_untouched(session, env.clock()) == 0
    (gone,) = listed(env, ada, archived=True)["items"]
    assert gone["id"] == started[0] and gone["status"] == "started"
    assert {a["id"] for a in listed(env, ada)["items"]} == {*started[1:], sent}
    entry = detail(env, ada, started[0])["events"][0]
    assert (entry["kind"], entry["actor"], entry["details"]) == (
        "archived", "system", {"reason": "untouched"},
    )  # fmt: skip
    # Opening the advert again brings it back, and it is not put away at once.
    env.client.post(f"{APPS}/start", headers=ada, json={"job_id": jobs[0]})
    assert detail(env, ada, started[0])["archived_at"] is None
    with env.factory() as session, session.begin():
        assert details.archive_untouched(session, env.clock()) == 0


def test_contacts(env: AppEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    app = manual(env, ada)["id"]
    url = f"{APPS}/{app}/contacts"
    first = {"name": "Ngozi", "role": "Recruiter", "email": "ngozi@example.com"}
    env.client.post(url, headers=ada, json=first)
    env.clock.advance(seconds=1)
    made = env.client.post(url, headers=ada, json={"name": "Tunde", "phone": "+234 1"})
    assert made.status_code == 201
    assert [c["name"] for c in made.json()["contacts"]] == ["Ngozi", "Tunde"]
    ngozi = made.json()["contacts"][0]["id"]
    changed = env.client.patch(f"{url}/{ngozi}", headers=ada, json={"role": None, "note": "Kind"})
    assert changed.json()["contacts"][0] == {
        "id": ngozi, "name": "Ngozi", "role": None, "email": "ngozi@example.com",
        "phone": None, "note": "Kind",
    }  # fmt: skip
    # The history says what changed, not who the person is.
    assert "Ngozi" not in str(changed.json()["events"])
    assert changed.json()["events"][0]["details"] == {"fields": ["note", "role"]}
    for bad in ({"name": ""}, {"name": "X", "email": "nobody"}, {"role": "CTO"}):
        assert env.client.post(url, headers=ada, json=bad).status_code == 422
    assert env.client.patch(f"{url}/{ngozi}", headers=ada, json={"name": None}).status_code == 422
    # Another user sees neither the application nor its contacts.
    theirs = manual(env, bob)["id"]
    for path in (f"{url}/{ngozi}", f"{APPS}/{theirs}/contacts/{ngozi}"):
        assert env.client.patch(path, headers=bob, json={"name": "Me"}).status_code == 404
        assert env.client.delete(path, headers=bob).status_code == 404
    left = env.client.delete(f"{url}/{ngozi}", headers=ada).json()["contacts"]
    assert [c["name"] for c in left] == ["Tunde"]
    for n in range(details.MAX_CONTACTS - 1):
        assert env.client.post(url, headers=ada, json={"name": f"P{n}"}).status_code == 201
    full = env.client.post(url, headers=ada, json={"name": "One more"})
    assert (full.status_code, full.json()["code"]) == (409, "too_many_contacts")


def test_an_offer_and_its_decision(env: AppEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    app = manual(env, ada, status="interview")["id"]
    url = f"{APPS}/{app}/offer"
    assert detail(env, ada, app)["offer"] is None
    today = env.clock().date()
    body = {
        "amount": "450000.50", "currency": "NGN", "pay_period": "month", "benefits": "HMO",
        "received_on": today.isoformat(), "respond_by": (today + timedelta(days=5)).isoformat(),
    }  # fmt: skip
    saved = env.client.put(url, headers=ada, json=body)
    assert saved.status_code == 200, saved.text
    offer = saved.json()["offer"]
    assert (offer["amount"], offer["currency"]) == (450000.5, "NGN")
    assert offer["amount_per_year"] == 5_400_006
    assert (offer["decision"], offer["decided_on"]) == ("open", None)
    # The stage is the user's to set, and the history holds no amount.
    assert saved.json()["status"] == "interview"
    assert "450000" not in str(saved.json()["events"])
    assert len(env.client.put(url, headers=ada, json=body).json()["events"]) == len(
        saved.json()["events"]
    )
    window = {
        "start": env.clock().isoformat(),
        "end": (env.clock() + timedelta(days=9)).isoformat(),
    }

    def deadlines() -> list[str]:
        found = env.client.get(f"{APPS}/calendar", headers=ada, params=window).json()["items"]
        return [i["on"] for i in found if i["kind"] == "offer_deadline"]

    assert deadlines() == [body["respond_by"]]
    accepted = env.client.put(url, headers=ada, json={**body, "decision": "accepted"}).json()
    assert accepted["offer"]["decided_on"] == today.isoformat()
    assert accepted["events"][0]["details"] == {"fields": ["decision"], "decision": "accepted"}
    assert deadlines() == []
    reopened = env.client.put(url, headers=ada, json={**body, "decision": "negotiating"}).json()
    assert reopened["offer"]["decided_on"] is None
    for bad in (
        {"amount": "100"},
        {"amount": "-1", "currency": "NGN", "pay_period": "month"},
        {"amount": "100", "currency": "naira", "pay_period": "month"},
        {"received_on": "2026-12-02", "respond_by": "2026-12-01"},
        {"decision": "maybe"},
    ):
        assert env.client.put(url, headers=ada, json=bad).status_code == 422, bad
    # A daily rate has no yearly amount: it depends on the days.
    daily = {"amount": 100, "currency": "USD", "pay_period": "day"}
    assert env.client.put(url, headers=ada, json=daily).json()["offer"]["amount_per_year"] is None
    assert env.client.put(url, headers=bob, json=daily).status_code == 404
    assert env.client.delete(url, headers=ada).json()["offer"] is None
    assert env.client.delete(url, headers=ada).status_code == 404


def test_offers_side_by_side(env: AppEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    today = env.clock().date()
    offers = {
        "Later": {"respond_by": (today + timedelta(days=9)).isoformat()},
        "Declined": {"decision": "declined", "respond_by": today.isoformat()},
        "Undated": {},
        "Soon": {"respond_by": (today + timedelta(days=1)).isoformat()},
    }
    for company, body in offers.items():
        app = manual(env, ada, company_name=company)["id"]
        assert env.client.put(f"{APPS}/{app}/offer", headers=ada, json=body).status_code == 200
    found = env.client.get(f"{APPS}/offers", headers=ada).json()
    assert [o["company_name"] for o in found] == ["Soon", "Later", "Undated", "Declined"]
    assert env.client.get(f"{APPS}/offers", headers=bob).json() == []
    assert env.client.get(f"{APPS}/offers").status_code == 401


def test_deleting_takes_everything_with_it(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    for company in ("One", "Two"):
        app = manual(env, ada, company_name=company)["id"]
        env.client.post(f"{APPS}/{app}/contacts", headers=ada, json={"name": "N"})
        env.client.put(f"{APPS}/{app}/offer", headers=ada, json={"notes": "x"})
    export = env.client.get("/v1/me/export", headers=ada).json()["applications"]
    assert [(len(a["contacts"]), len(a["offers"])) for a in export] == [(1, 1), (1, 1)]

    def left() -> tuple[int | None, int | None]:
        with env.factory() as session:
            return tuple(  # type: ignore[return-value]
                session.scalar(select(func.count()).select_from(model))
                for model in (ApplicationContact, ApplicationOffer)
            )

    env.client.delete(f"{APPS}/{app}", headers=ada)
    assert left() == (1, 1)
    gone = env.client.request("DELETE", "/v1/me", headers=ada, json={"password": PASSWORD})
    assert gone.status_code == 204
    assert left() == (0, 0)


def test_the_bot_leaves_archived_ones_out(env: AppEnv) -> None:
    ada = env.linked_user()
    soon = (env.clock() + timedelta(days=2)).isoformat()
    app = manual(env, ada, company_name="Zed", next_follow_up_at=soon)["id"]
    patch(env, ada, app, archived=True)
    for command in ("/applications", "/followups"):
        env.message(command)
        assert "Zed" not in env.telegram.texts()[-1]


def test_the_database_refuses_half_an_amount(env: AppEnv) -> None:
    ada = env.user("ada@example.com")
    app = manual(env, ada)["id"]
    env.client.put(f"{APPS}/{app}/offer", headers=ada, json={"notes": "x"})
    with (
        pytest.raises(Exception, match="whole_amount"),
        env.factory() as session,
        session.begin(),
    ):
        session.execute(text("UPDATE application_offers SET amount = 5"))

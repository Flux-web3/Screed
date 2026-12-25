"""The owner's dashboard: who may see it, what is counted, and that the numbers are right."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session, sessionmaker
from test_accounts_postgres import ADMIN_TOKEN, PASSWORD, Env
from test_search_api_postgres import ingest

from screed_api.models import ApplyClick, JobSource, SecurityAuditEvent, Source, User, UserRole
from screed_api.owner import stats
from screed_api.owner.clicks import visitor_day_key

pytestmark = pytest.mark.postgres

ADMIN = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
LAGOS = ZoneInfo("Africa/Lagos")


@pytest.fixture()
def env(pg_session_factory: sessionmaker[Session]) -> Env:
    return Env(pg_session_factory)


def verified(env: Env, email: str) -> dict[str, str]:
    headers = env.user(email)
    token = env.mailer.token("email_verification", email)
    response = env.client.post("/v1/auth/email-verification/confirm", json={"token": token})
    assert response.status_code in (200, 204), response.text
    return headers


def grant(env: Env, email: str) -> Any:
    return env.client.post(
        "/v1/admin/owners", headers=ADMIN, json={"provider": "email", "subject": email}
    )


def owner(env: Env, email: str = "owner@example.com") -> dict[str, str]:
    headers = verified(env, email)
    assert grant(env, email).status_code == 200
    return headers


def dashboard(env: Env, headers: dict[str, str], **params: Any) -> dict[str, Any]:
    response = env.client.get("/v1/owner/dashboard", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def listing(env: Env, index: int = 0) -> tuple[str, str]:
    """(job id, source key) of one imported listing."""
    with env.factory() as session:
        row = session.execute(
            select(JobSource.job_id, Source.source_key)
            .join(Source, Source.id == JobSource.source_id)
            .order_by(JobSource.external_job_id)
            .offset(index)
            .limit(1)
        ).one()
    return str(row.job_id), row.source_key


def click(env: Env, job: tuple[str, str], headers: dict[str, str] | None = None) -> int:
    return env.client.post(
        f"/v1/jobs/{job[0]}/clicks", headers=headers or {}, json={"source_key": job[1]}
    ).status_code


# --- who may see it ----------------------------------------------------------------------


def test_only_a_stored_role_opens_the_dashboard(env: Env) -> None:
    ada = verified(env, "ada@example.com")
    path = "/v1/owner/dashboard"
    assert env.client.get(path).status_code == 401
    # Not advertised: the same answer as for a path that does not exist.
    refused, missing = env.client.get(path, headers=ada), env.client.get("/v1/nope", headers=ada)
    assert (refused.status_code, refused.json()) == (missing.status_code, missing.json())
    # Nothing a caller sends makes them the owner, and the admin token is not an account.
    assert env.client.get(path, headers={**ada, "X-Role": "owner"}).status_code == 404
    assert env.client.get(path, headers=ADMIN).status_code == 401
    assert env.client.get("/v1/me", headers=ada).json()["roles"] == []

    assert grant(env, " ADA@example.com ").status_code == 200
    assert env.client.get(path, headers=ada).status_code == 200
    assert env.client.get("/v1/me", headers=ada).json()["roles"] == ["owner"]
    assert "owner_role_granted" in env.audit_types("ada@example.com")

    user_id = str(env.user_id("ada@example.com"))
    assert env.client.delete(f"/v1/admin/owners/{user_id}", headers=ADMIN).status_code == 204
    # At once, in the session that is already open.
    assert env.client.get(path, headers=ada).status_code == 404
    assert env.client.delete(f"/v1/admin/owners/{user_id}", headers=ADMIN).status_code == 404


def test_the_role_needs_an_operator_and_a_confirmed_address(env: Env) -> None:
    ada = env.user("ada@example.com")  # registered, never confirmed
    body = {"provider": "email", "subject": "ada@example.com"}
    for headers in ({}, ada, {"Authorization": "Bearer wrong"}):
        response = env.client.post("/v1/admin/owners", headers=headers, json=body)
        assert response.status_code == 401
    assert grant(env, "ada@example.com").status_code == 404
    assert grant(env, "nobody@example.com").status_code == 404
    assert env.client.get("/v1/admin/owners", headers=ADMIN).json() == []


def test_granting_twice_is_one_role_and_a_disabled_or_deleted_owner_has_none(env: Env) -> None:
    ada = owner(env, "ada@example.com")
    first = env.client.get("/v1/admin/owners", headers=ADMIN).json()
    env.clock.advance(minutes=1)
    assert grant(env, "ada@example.com").json() == first[0]
    user_id = env.user_id("ada@example.com")
    with env.factory() as session, session.begin():
        assert (
            session.scalar(
                select(func.count()).where(SecurityAuditEvent.event_type == "owner_role_granted")
            )
            == 1
        )
        session.execute(update(User).where(User.id == user_id).values(status="disabled"))
    assert env.client.get("/v1/owner/dashboard", headers=ada).status_code in (401, 403, 404)
    with env.factory() as session, session.begin():
        session.execute(update(User).where(User.id == user_id).values(status="active"))
    assert (
        env.client.request("DELETE", "/v1/me", headers=ada, json={"password": PASSWORD}).status_code
        == 204
    )
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(UserRole)) == 0


# --- counting ------------------------------------------------------------------------------


def test_presses_are_counted_once_and_name_nobody(env: Env) -> None:
    ingest(env.factory, "fixture_board_a")
    ada = env.user("ada@example.com")
    first, second = listing(env, 0), listing(env, 3)
    assert click(env, first, ada) == 204
    assert click(env, first, ada) == 204  # a double press
    env.clock.advance(seconds=11)
    assert click(env, first, ada) == 204  # came back
    assert click(env, second, ada) == 204
    assert click(env, first) == 204  # a visitor who is not signed in
    with env.factory() as session:
        rows = session.scalars(select(ApplyClick)).all()
        assert len(rows) == 4
        assert len({r.visitor_day_key for r in rows}) == 2
        columns = session.execute(text("SELECT row_to_json(c)::text FROM apply_clicks c")).scalars()
        stored = " ".join(columns)
    assert str(env.user_id("ada@example.com")) not in stored
    assert "testclient" not in stored and "ada@" not in stored


def test_only_a_link_the_job_has_is_counted(env: Env) -> None:
    ingest(env.factory, "fixture_board_a")
    job = listing(env)
    assert click(env, (job[0], "another-board")) == 404
    assert click(env, (str(uuid4()), job[1])) == 404
    assert env.client.post(f"/v1/jobs/{job[0]}/clicks", json={}).status_code == 422
    assert env.client.get(f"/v1/jobs/{job[0]}").status_code == 200  # reading counts nothing
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(ApplyClick)) == 0


def test_one_visitor_cannot_flood_the_count(env: Env) -> None:
    ingest(env.factory, "fixture_board_a")
    ada = env.user("ada@example.com")
    answers = []
    for _ in range(35):
        answers.append(click(env, listing(env), ada))
        env.clock.advance(seconds=1)
    assert 429 in answers
    assert click(env, listing(env)) == 204  # others are not affected


def test_a_visitor_key_changes_every_day_and_needs_the_secret() -> None:
    noon = datetime(2026, 12, 1, 12, tzinfo=UTC)
    key = visitor_day_key(b"secret", "user:1", noon)
    assert key == visitor_day_key(b"secret", "user:1", noon + timedelta(hours=11))
    assert key != visitor_day_key(b"secret", "user:1", noon + timedelta(hours=12))
    assert key != visitor_day_key(b"other", "user:1", noon)
    assert key != visitor_day_key(b"secret", "user:2", noon)


# --- numbers -------------------------------------------------------------------------------


def press(session: Session, at: datetime, visitor: str, job: UUID, source: str = "a") -> None:
    session.add(
        ApplyClick(
            clicked_at=at,
            visitor_day_key=visitor,
            job_id=job,
            job_title=f"Title at {at:%d}",
            company_name=None,
            source_key=source,
            source_name=f"Board {source}",
        )
    )


def test_numbers_for_every_period(env: Env) -> None:
    headers = owner(env)
    now = env.clock()
    today = now.astimezone(LAGOS).date()
    noon = datetime(today.year, today.month, today.day, 0, 5, tzinfo=LAGOS)
    one, two = uuid4(), uuid4()
    with env.factory() as session, session.begin():
        session.execute(update(User).values(created_at=noon - timedelta(days=400)))
        for age in (0, 3, 3, 20, 45, 200):
            session.add(User(created_at=noon - timedelta(days=age)))
        press(session, noon, "v1", one)
        press(session, noon + timedelta(minutes=1), "v1", one)
        press(session, noon, "v2", two, "b")
        press(session, noon - timedelta(days=2), "v3", one)
        press(session, noon - timedelta(days=40), "v4", two, "b")
    found = {days: dashboard(env, headers, days=days) for days in ("1", "7", "30", "90")}
    assert [found[d]["users"]["registered"] for d in found] == [1, 3, 4, 5]
    assert [found[d]["users"]["total"] for d in found] == [7, 7, 7, 7]
    assert [found[d]["users"]["total_before"] for d in found] == [6, 4, 3, 2]
    assert found["30"]["users"]["registered_previous"] == 1
    assert [found[d]["clicks"]["total"] for d in found] == [3, 4, 4, 5]
    assert [found[d]["clicks"]["visitors"] for d in found] == [2, 3, 3, 4]
    for days, page in found.items():
        assert len(page["days"]) == int(days)
        assert page["days"][-1] == {
            "day": today.isoformat(),
            "registered": 1,
            "clicks": 3,
            "visitors": 2,
        }
        assert sum(d["clicks"] for d in page["days"]) == page["clicks"]["total"]
        assert sum(d["visitors"] for d in page["days"]) == page["clicks"]["visitors"]
        assert sum(d["registered"] for d in page["days"]) == page["users"]["registered"]
        assert sum(s["clicks"] for s in page["clicks"]["by_source"]) == page["clicks"]["total"]
    week = found["7"]["clicks"]
    assert [(j["job_id"], j["clicks"], j["visitors"]) for j in week["by_job"]] == [
        (str(one), 3, 2),
        (str(two), 1, 1),
    ]
    assert week["by_job"][0]["title"] == f"Title at {noon:%d}"  # the latest name
    assert [(s["source_key"], s["clicks"]) for s in week["by_source"]] == [("a", 3), ("b", 1)]
    # Counting began 40 days ago: there is no honest earlier figure for 30 or 90 days.
    assert [found[d]["clicks"]["total_previous"] for d in found] == [0, 0, None, None]

    day = (today - timedelta(days=2)).isoformat()
    chosen = dashboard(env, headers, first_day=day, last_day=day)
    assert (chosen["clicks"]["total"], len(chosen["days"])) == (1, 1)


def test_nothing_is_invented_before_the_first_press(env: Env) -> None:
    clicks = dashboard(env, owner(env))["clicks"]
    assert clicks == {
        "counted_since": None,
        "total": 0,
        "total_previous": None,
        "visitors": 0,
        "jobs": 0,
        "by_source": [],
        "by_job": [],
    }


@pytest.mark.parametrize(
    "params",
    [
        {"days": "5"},
        {"first_day": "2026-01-01"},
        {"first_day": "2026-02-02", "last_day": "2026-02-01"},
        {"first_day": "2026-01-01", "last_day": "2099-01-01"},
        {"first_day": "2020-01-01", "last_day": "2025-01-01"},
        {"first_day": "nonsense", "last_day": "2026-01-01"},
    ],
)
def test_impossible_periods_are_refused(env: Env, params: dict[str, str]) -> None:
    headers = owner(env)
    response = env.client.get("/v1/owner/dashboard", headers=headers, params=params)
    assert response.status_code == 422


def test_a_day_that_is_not_over_is_compared_with_the_same_part_of_the_day_before() -> None:
    now = datetime(2026, 12, 25, 9, 30, tzinfo=UTC)  # 10:30 in Lagos
    today = stats.period(date(2026, 12, 25), date(2026, 12, 25), LAGOS, now)
    assert today.start == datetime(2026, 12, 24, 23, tzinfo=UTC)
    assert today.end == now
    assert today.previous_start == datetime(2026, 12, 23, 23, tzinfo=UTC)
    assert today.previous_end == now - timedelta(days=1)
    past = stats.period(date(2026, 12, 1), date(2026, 12, 7), LAGOS, now)
    assert past.end == datetime(2026, 12, 7, 23, tzinfo=UTC)
    assert past.previous_end == past.start


def test_the_dashboard_holds_no_personal_data(env: Env) -> None:
    headers = owner(env)
    env.user("private.person@example.com")
    body = env.client.get("/v1/owner/dashboard", headers=headers).text
    assert "private" not in body.lower() and "@" not in body
    assert str(env.user_id("private.person@example.com")) not in body

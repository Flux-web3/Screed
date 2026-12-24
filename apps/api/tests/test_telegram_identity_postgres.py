"""Telegram-first identity against PostgreSQL: website sign-in approved in the
bot, and moving a Telegram identity from an empty Telegram-only account to a
website account (synthetic updates; no Telegram API is contacted)."""

from __future__ import annotations

import threading
from typing import Any

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from test_notifications_postgres import NotifyEnv
from test_search_api_postgres import ingest

from screed_api.models import (
    Job,
    PreferenceProfile,
    SavedJob,
    TelegramLoginRequest,
    User,
    UserIdentity,
)
from screed_api.telegram import identity


@pytest.fixture()
def env(pg_session_factory: sessionmaker[Session]) -> NotifyEnv:
    return NotifyEnv(pg_session_factory)


def start_login(env: NotifyEnv) -> dict[str, Any]:
    response = env.client.post("/v1/auth/telegram/login")
    assert response.status_code == 201, response.text
    return response.json()


def poll(env: NotifyEnv, token: str) -> Any:
    return env.client.post("/v1/auth/telegram/login/poll", json={"poll_token": token})


def approve_button(env: NotifyEnv, tg: int) -> str:
    markup = env.telegram.sent[-1]["reply_markup"]
    assert markup is not None and int(env.telegram.sent[-1]["chat_id"]) == tg
    return markup["inline_keyboard"][0][0]["callback_data"]


def test_website_sign_in_approved_in_telegram(env: NotifyEnv) -> None:
    login = start_login(env)
    assert login["deep_link"].startswith("https://t.me/screed_test_bot?start=login_")
    code = login["deep_link"].split("start=", 1)[1]
    assert poll(env, login["poll_token"]).status_code == 202  # not approved yet

    env.message(f"/start {code}", tg=555)
    prompt = env.telegram.texts(555)[-1]
    assert "Sign in to the SCREED website?" in prompt and login["confirm_word"] in prompt
    env.callback(approve_button(env, 555), tg=555)
    assert "Approved" in env.telegram.texts(555)[-1]

    session = poll(env, login["poll_token"])
    assert session.status_code == 200, session.text
    token = session.json()["access_token"]
    assert env.client.get("/v1/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    # The poll token works once; the code cannot be replayed.
    assert poll(env, login["poll_token"]).status_code == 410
    env.message(f"/start {code}", tg=555)
    assert "expired or was already used" in env.telegram.texts(555)[-1]
    with env.factory() as db:
        assert len(db.scalars(select(User)).all()) == 1  # bot and website share one account


def test_the_same_telegram_user_signs_in_to_the_same_account(env: NotifyEnv) -> None:
    env.message("/start", tg=555)  # account created by the bot
    login = start_login(env)
    env.message("/start " + login["deep_link"].split("start=", 1)[1], tg=555)
    env.callback(approve_button(env, 555), tg=555)
    token = poll(env, login["poll_token"]).json()["access_token"]
    with env.factory() as db:
        identity = db.scalar(select(UserIdentity).where(UserIdentity.provider_subject == "555"))
        assert identity is not None
        users = db.scalars(select(User)).all()
        assert [u.id for u in users] == [identity.user_id]
    assert env.client.get("/v1/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_declined_and_expired_sign_ins_issue_nothing(env: NotifyEnv) -> None:
    login = start_login(env)
    env.message("/start " + login["deep_link"].split("start=", 1)[1], tg=555)
    decline = env.telegram.sent[-1]["reply_markup"]["inline_keyboard"][0][1]["callback_data"]
    env.callback(decline, tg=555)
    assert poll(env, login["poll_token"]).status_code == 403

    late = start_login(env)
    env.clock.advance(minutes=6)
    assert poll(env, late["poll_token"]).status_code == 410
    env.message("/start " + late["deep_link"].split("start=", 1)[1], tg=555)
    assert "expired or was already used" in env.telegram.texts(555)[-1]

    assert poll(env, "scr_t_not-a-real-token").status_code == 410
    assert poll(env, "garbage").status_code == 410


def test_approval_is_bound_to_the_approving_telegram_user(env: NotifyEnv) -> None:
    login = start_login(env)
    env.message("/start " + login["deep_link"].split("start=", 1)[1], tg=555)
    button = approve_button(env, 555)
    env.callback(button, tg=777)  # someone else presses the forwarded button
    token = poll(env, login["poll_token"]).json()["access_token"]
    with env.factory() as db:
        request = db.scalar(select(TelegramLoginRequest))
        approver = db.scalar(select(UserIdentity).where(UserIdentity.provider_subject == "777"))
        assert request is not None and approver is not None
        assert request.user_id == approver.user_id  # signs in as the approver, never as 555
    assert env.client.get("/v1/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_linking_moves_identity_from_an_empty_telegram_account(env: NotifyEnv) -> None:
    env.message("/start", tg=1001)  # empty Telegram-first account
    headers = env.user("ada@example.com")
    env.link(headers, 1001)
    with env.factory() as db:
        assert len(db.scalars(select(User)).all()) == 1  # the empty account was released


def test_linking_never_discards_a_telegram_account_with_data(env: NotifyEnv) -> None:
    env.message("/start", tg=1001)
    login = start_login(env)
    env.message("/start " + login["deep_link"].split("start=", 1)[1], tg=1001)
    env.callback(approve_button(env, 1001), tg=1001)
    token = poll(env, login["poll_token"]).json()["access_token"]
    auth = {"Authorization": f"Bearer {token}"}
    created = env.client.post("/v1/me/preferences", headers=auth, json={"name": "Mine"})
    assert created.status_code in (200, 201), created.text

    headers = env.user("ada@example.com")
    env.message(f"/start {env.link_code(headers)}", tg=1001)
    assert "its own SCREED account" in env.telegram.texts(1001)[-1]
    with env.factory() as db:
        assert len(db.scalars(select(User)).all()) == 2


def test_an_approved_sign_in_that_is_never_collected_lapses(env: NotifyEnv) -> None:
    login = start_login(env)
    env.message("/start " + login["deep_link"].split("start=", 1)[1], tg=555)
    env.callback(approve_button(env, 555), tg=555)
    env.clock.advance(minutes=7)  # past expiry and the collection grace
    assert poll(env, login["poll_token"]).status_code == 410
    assert poll(env, login["poll_token"]).status_code == 410  # and it stays spent


def test_a_refused_link_releases_nothing(env: NotifyEnv) -> None:
    """A stale code is superseded today; the service also refuses before releasing
    anything (defence in depth), so either way Telegram 1001 keeps its account."""
    headers = env.user("ada@example.com")
    early_code = env.link_code(headers)  # taken before Ada linked another Telegram
    env.link(headers, tg=2002)  # Ada now has Telegram 2002
    env.message("/start", tg=1001)  # an empty Telegram-first account for 1001
    env.message(f"/start {early_code}", tg=1001)  # must be refused without side effects
    assert env.client.get("/v1/me/telegram", headers=headers).json()["linked"] is True
    with env.factory() as db:
        owner = db.scalar(select(UserIdentity).where(UserIdentity.provider_subject == "1001"))
        assert owner is not None, "the refused link deleted Telegram 1001's account"
        assert len(db.scalars(select(User)).all()) == 2


def test_the_emptiness_check_blocks_new_records_until_release(
    env: NotifyEnv, pg_session_factory: sessionmaker[Session]
) -> None:
    """No row can be added to an account between ``is_disposable`` and its release."""
    env.message("/start", tg=1001)
    with env.factory() as db:
        user_id = db.scalar(
            select(UserIdentity.user_id).where(UserIdentity.provider_subject == "1001")
        )
    assert user_id is not None
    checker, writer = pg_session_factory(), pg_session_factory()
    try:
        assert identity.is_disposable(checker, user_id)  # holds the row lock
        writer.execute(text("SET LOCAL lock_timeout = '300ms'"))
        writer.add(
            PreferenceProfile(
                user_id=user_id, name="Raced",
                criteria={},
                notifications={},
                fingerprint="raced", is_active=True, created_at=env.clock(),
                updated_at=env.clock(),
            )
        )  # fmt: skip
        with pytest.raises(OperationalError):
            writer.flush()  # blocked by the lock, so it cannot slip in before the release
    finally:
        writer.rollback()
        checker.rollback()
        writer.close()
        checker.close()


def test_concurrent_first_contact_creates_one_account(
    env: NotifyEnv, pg_session_factory: sessionmaker[Session]
) -> None:
    barrier = threading.Barrier(2)
    ids: list[str] = []

    def contact() -> None:
        with pg_session_factory() as db:
            barrier.wait()
            account = identity.ensure_account(
                db, telegram_user_id=4242, now=env.clock(), via="test"
            )
            db.commit()
            ids.append(str(account.user.id))

    threads = [threading.Thread(target=contact) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert len(ids) == 2 and len(set(ids)) == 1
    with env.factory() as db:
        assert len(db.scalars(select(User)).all()) == 1


def test_saved_jobs_belong_to_the_telegram_user_who_saved_them(
    pg_session_factory: sessionmaker[Session],
) -> None:
    """Search, open and save in the bot: two people share a catalogue, never a list."""
    env = NotifyEnv(pg_session_factory)
    ingest(pg_session_factory, "fixture_board_a")
    with pg_session_factory() as db, db.begin():
        db.execute(update(Job).values(is_synthetic=False))  # test database only
    for tg in (555, 777):
        env.message("/jobs engineer", tg=tg)
    first, second = (m["reply_markup"]["inline_keyboard"][0][0] for m in env.telegram.sent[-2:])
    assert first == second  # the same search gives both the same results
    job = first["callback_data"].removeprefix("job:")

    env.callback(f"job:{job}", tg=555)
    detail = env.telegram.sent[-1]
    assert int(detail["chat_id"]) == 555
    buttons = [b for row in detail["reply_markup"]["inline_keyboard"] for b in row]
    assert f"save:{job}" in [b.get("callback_data") for b in buttons]
    env.callback(f"save:{job}", tg=555)

    env.message("/saved", tg=555)
    assert "Saved jobs" in env.telegram.texts(555)[-1]
    env.message("/saved", tg=777)
    assert env.telegram.texts(777)[-1] == "You have no saved jobs."
    env.callback(f"job:{job}", tg=777)  # still offered: 555's save is not theirs
    buttons = [b for row in env.telegram.sent[-1]["reply_markup"]["inline_keyboard"] for b in row]
    assert f"save:{job}" in [b.get("callback_data") for b in buttons]
    with pg_session_factory() as db:
        saved = db.scalars(select(SavedJob)).all()
        owner = db.scalar(select(UserIdentity).where(UserIdentity.provider_subject == "555"))
        assert owner is not None and [s.user_id for s in saved] == [owner.user_id]

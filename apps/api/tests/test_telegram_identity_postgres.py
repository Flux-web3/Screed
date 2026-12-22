"""Telegram-first identity against PostgreSQL: website sign-in approved in the
bot, and moving a Telegram identity from an empty Telegram-only account to a
website account (synthetic updates; no Telegram API is contacted)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from test_notifications_postgres import NotifyEnv

from screed_api.models import TelegramLoginRequest, User, UserIdentity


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

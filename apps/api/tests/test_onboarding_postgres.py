"""Telegram-first onboarding, end to end against PostgreSQL.

A new account registers, links Telegram through the existing single-use
challenge, and is then the *same* account on the website and in the Mini App.
Alerts reach only the linked chat of the matching user, and unlinking/relinking
keeps every piece of the user's data. Synthetic fixture data; fake Telegram.
"""

from __future__ import annotations

import pytest
from test_miniapp_auth_postgres import exchange, init_data
from test_notifications_postgres import NotifyEnv
from test_notifications_postgres import env as notify_env
from test_saved_searches_postgres import DESIGN, backdate

pytestmark = pytest.mark.postgres

env = pytest.fixture(name="env")(notify_env.__wrapped__)


def status(env: NotifyEnv, headers: dict[str, str]) -> dict:
    response = env.client.get("/v1/me/telegram", headers=headers)
    assert response.status_code == 200
    return response.json()


def test_registration_then_telegram_connection_then_alerts(env: NotifyEnv) -> None:
    headers = env.user("new@example.com")
    # A fresh account starts unlinked: the website sends it to onboarding.
    assert status(env, headers) == {**status(env, headers), "configured": True, "linked": False}
    # It can already prepare a saved search, but nothing is alerted while unlinked.
    assert env.client.post("/v1/me/saved-searches", headers=headers, json=DESIGN).status_code == 201
    # Alerts cannot even be switched on without a linked Telegram channel.
    assert env.alerts(headers, enabled=True).status_code >= 400
    backdate(env)
    assert env.generate().created == 0
    # Link through the existing challenge; usernames play no part in identity.
    env.link(headers, tg=4242)
    assert status(env, headers)["linked"] is True
    assert env.alerts(headers, enabled=True).status_code == 200
    env.telegram.sent.clear()
    backdate(env)
    assert env.generate().created >= 1
    env.deliver()
    assert env.telegram.texts(4242) and all(int(m["chat_id"]) == 4242 for m in env.telegram.sent)


def test_website_and_mini_app_resolve_to_the_same_account(env: NotifyEnv) -> None:
    web = env.user("ada@example.com")
    env.link(web, tg=1001)
    response = exchange(env, init_data(env, 1001))
    assert response.status_code == 200, response.text
    mini = {"Authorization": f"Bearer {response.json()['access_token']}"}
    assert (
        env.client.get("/v1/me", headers=mini).json()["id"]
        == env.client.get("/v1/me", headers=web).json()["id"]
    )
    # Data written in one surface is visible in the other.
    env.client.post("/v1/me/saved-searches", headers=mini, json=DESIGN)
    names = [s["name"] for s in env.client.get("/v1/me/saved-searches", headers=web).json()]
    assert names == ["Design"]


def test_login_with_an_already_linked_identity_keeps_the_link(env: NotifyEnv) -> None:
    headers = env.user("ada@example.com")
    env.link(headers, tg=1001)
    again = env.login("ada@example.com")
    assert again.status_code == 200
    fresh = {"Authorization": f"Bearer {again.json()['access_token']}"}
    assert status(env, fresh)["linked"] is True


def test_a_linked_account_cannot_be_linked_to_a_second_telegram(env: NotifyEnv) -> None:
    headers = env.user("ada@example.com")
    env.link(headers, tg=1001)
    # No second challenge is issued while linked...
    refused = env.client.post("/v1/me/telegram/link", headers=headers)
    assert refused.status_code == 409 and refused.json()["code"] == "already_linked"
    # ...and a second Telegram identity cannot attach itself by any other route.
    env.message("/start", tg=2002)
    # Telegram-first: the second Telegram user gets a separate account of its
    # own; it is never attached to Ada's account.
    other = exchange(env, init_data(env, 2002)).json()["access_token"]
    mine = exchange(env, init_data(env, 1001)).json()["access_token"]
    me = env.client.get("/v1/me", headers={"Authorization": f"Bearer {mine}"}).json()
    them = env.client.get("/v1/me", headers={"Authorization": f"Bearer {other}"}).json()
    assert me["id"] != them["id"] and me.get("email") == "ada@example.com"


def test_unlink_and_reconnect_keeps_data_and_resumes_alerts(env: NotifyEnv) -> None:
    headers = env.user("ada@example.com")
    env.link(headers, tg=1001)
    env.client.post("/v1/me/saved-searches", headers=headers, json=DESIGN)
    assert env.alerts(headers, enabled=True, min_score=55).status_code == 200
    assert env.client.delete("/v1/me/telegram", headers=headers).status_code in (200, 204)
    assert status(env, headers)["linked"] is False
    backdate(env)
    assert env.generate().created == 0  # unlinked users get no alerts
    # Reconnect, even from a different Telegram account; nothing was lost.
    env.link(headers, tg=3003)
    assert [s["name"] for s in env.client.get("/v1/me/saved-searches", headers=headers).json()] == [
        "Design"
    ]
    settings = env.client.get("/v1/me/notifications/settings", headers=headers).json()
    assert settings["min_score"] == 55
    env.alerts(headers, enabled=True)
    env.telegram.sent.clear()
    backdate(env)
    assert env.generate().created >= 1
    env.deliver()
    assert env.telegram.texts(3003) and not env.telegram.texts(1001)


def test_saved_search_alerts_go_only_to_the_matching_users_chat(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    env.link(ada, tg=1001)
    bob = env.user("bob@example.com")
    env.link(bob, tg=2002)
    for headers in (ada, bob):
        env.alerts(headers, enabled=True)
    env.client.post("/v1/me/saved-searches", headers=ada, json=DESIGN)
    env.client.post(
        "/v1/me/saved-searches", headers=bob, json={"name": "None", "query": {"q": "zzqqxx"}}
    )
    env.telegram.sent.clear()
    backdate(env)
    env.generate()
    env.deliver()
    assert env.telegram.texts(1001)
    assert not env.telegram.texts(2002)
    bob_history = env.client.get("/v1/me/notifications", headers=bob).json()["items"]
    assert bob_history == []

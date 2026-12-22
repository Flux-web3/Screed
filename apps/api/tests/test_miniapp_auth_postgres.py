"""Mini App sign-in endpoint against PostgreSQL (synthetic signed init data,
test-only bot token; no Telegram API is contacted)."""

from __future__ import annotations

import json
import logging
from datetime import timedelta
from urllib.parse import quote, urlencode

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker
from test_accounts_postgres import Env
from test_notifications_postgres import TOKEN, NotifyEnv

from screed_api.auth.errors import InvalidInitData
from screed_api.models import (
    AuthSession,
    NotificationChannel,
    SecurityAuditEvent,
    User,
    UserIdentity,
)
from screed_api.telegram import initdata

ENDPOINT = "/v1/auth/telegram/miniapp"


@pytest.fixture()
def env(pg_session_factory: sessionmaker[Session]) -> NotifyEnv:
    return NotifyEnv(pg_session_factory)


def init_data(
    env: Env,
    tg: int = 1001,
    *,
    token: str = TOKEN,
    age: timedelta = timedelta(minutes=1),
    **extra: str,
) -> str:
    data = {
        "query_id": "AAH-test",
        "user": json.dumps({"id": tg, "first_name": "Ada", "username": "ada_dev"}),
        "auth_date": str(int((env.clock() - age).timestamp())),
        **extra,
    }
    data["hash"] = initdata.sign(data, token)
    return urlencode(data, quote_via=quote)


def exchange(env: Env, raw: str) -> object:
    return env.client.post(ENDPOINT, json={"init_data": raw})


def audit_reasons(env: Env, event: str) -> list[str | None]:
    with env.factory() as session:
        return [
            (row.details or {}).get("reason")
            for row in session.scalars(
                select(SecurityAuditEvent)
                .where(SecurityAuditEvent.event_type == event)
                .order_by(SecurityAuditEvent.created_at)
            )
        ]


def test_linked_account_gets_a_working_session(env: NotifyEnv) -> None:
    headers = env.user("ada@example.com")
    env.link(headers, 1001)
    response = exchange(env, init_data(env, 1001))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["token_type"] == "bearer" and body["access_token"]
    me = env.client.get("/v1/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    with env.factory() as session:
        record = session.get(AuthSession, body["session_id"])
        assert record is not None and record.client_label == "telegram-miniapp"
    assert "miniapp_login_succeeded" in env.audit_types("ada@example.com")


def test_new_telegram_user_gets_an_account_once(env: NotifyEnv) -> None:
    first = exchange(env, init_data(env, 4242))
    assert first.status_code == 200, first.text
    second = exchange(env, init_data(env, 4242))
    assert second.status_code == 200
    with env.factory() as session:
        users = session.scalars(select(User)).all()
        assert len(users) == 1  # the same identity never creates a second account
        identity = session.scalar(select(UserIdentity))
        assert identity is not None and identity.provider_subject == "4242"
        # No delivery channel yet: Telegram only allows messages after /start.
        assert session.scalar(select(NotificationChannel.id)) is None
    me = env.client.get(
        "/v1/me", headers={"Authorization": f"Bearer {first.json()['access_token']}"}
    )
    assert me.status_code == 200


@pytest.mark.parametrize(
    ("make", "reason"),
    [
        (lambda env: init_data(env, token="654321:another-test-token"), "bad_signature"),
        (
            lambda env: init_data(env).replace("%22id%22%3A%201001", "%22id%22%3A%202002"),
            "bad_signature",
        ),
        (lambda env: init_data(env, age=timedelta(hours=2)), "expired"),
        (lambda env: init_data(env, age=-timedelta(hours=1)), "future"),
        (lambda env: "user=%7B%22id%22%3A1001%7D&auth_date=1", "missing_hash"),
        (lambda env: "garbage", "malformed"),
    ],
)
def test_invalid_init_data_is_rejected_without_detail(env: NotifyEnv, make, reason: str) -> None:  # noqa: ANN001
    headers = env.user("ada@example.com")
    env.link(headers, 1001)
    raw = make(env)
    response = exchange(env, raw)
    assert response.status_code == 401, response.text
    body = response.json()
    assert body["code"] == "invalid_init_data"
    # One generic message for every failure; the reason is only in the audit log.
    assert body == {"detail": InvalidInitData.default_message, "code": "invalid_init_data"}
    assert audit_reasons(env, "miniapp_login_failed") == [reason]


def test_tampering_with_the_user_id_cannot_switch_accounts(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    env.link(ada, 1001)
    bob = env.user("bob@example.com")
    env.link(bob, 2002)
    raw = init_data(env, 1001)
    forged = raw.replace("1001", "2002")
    assert forged != raw
    assert exchange(env, forged).status_code == 401


def test_request_body_is_strict(env: NotifyEnv) -> None:
    assert env.client.post(ENDPOINT, json={}).status_code == 422
    assert env.client.post(ENDPOINT, json={"init_data": ""}).status_code == 422
    assert env.client.post(ENDPOINT, json={"init_data": "x" * 5000}).status_code == 422
    # initDataUnsafe-style user objects are not accepted.
    unsafe = {"init_data": "a=1", "user": {"id": 1001}}
    assert env.client.post(ENDPOINT, json=unsafe).status_code == 422


def test_disabled_account_is_refused(env: NotifyEnv) -> None:
    headers = env.user("ada@example.com")
    env.link(headers, 1001)
    with env.factory() as session, session.begin():
        session.execute(update(User).values(status="disabled"))
    response = exchange(env, init_data(env, 1001))
    assert response.status_code == 403 and response.json()["code"] == "account_disabled"


def test_unlinking_revokes_mini_app_sign_in(env: NotifyEnv) -> None:
    headers = env.user("ada@example.com")
    env.link(headers, 1001)
    assert exchange(env, init_data(env, 1001)).status_code == 200
    assert env.client.delete("/v1/me/telegram", headers=headers).status_code == 204
    # The Telegram identity no longer opens the email account; it gets its own.
    token = exchange(env, init_data(env, 1001)).json()["access_token"]
    me = env.client.get("/v1/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me.get("email") != "ada@example.com"


def test_not_configured_without_a_bot_token(pg_session_factory: sessionmaker[Session]) -> None:
    plain = Env(pg_session_factory)
    data = {"auth_date": str(int(plain.clock().timestamp())), "user": '{"id":1}'}
    data["hash"] = initdata.sign(data, TOKEN)
    response = plain.client.post(ENDPOINT, json={"init_data": urlencode(data)})
    assert response.status_code == 503 and response.json()["code"] == "telegram_not_configured"


def test_token_and_init_data_never_reach_the_logs(
    env: NotifyEnv, caplog: pytest.LogCaptureFixture
) -> None:
    headers = env.user("ada@example.com")
    env.link(headers, 1001)
    raw = init_data(env, 1001)
    with caplog.at_level(logging.DEBUG):
        exchange(env, raw)
        exchange(env, init_data(env, 1001, token="654321:another-test-token"))
    text = caplog.text
    assert TOKEN not in text and raw not in text and "ada_dev" not in text


def test_mini_app_sign_in_is_rate_limited(pg_session_factory: sessionmaker[Session]) -> None:
    env = NotifyEnv(pg_session_factory, auth_rate_limit_per_minute=3)
    codes = [exchange(env, "garbage").status_code for _ in range(5)]
    assert codes[:3] == [401, 401, 401] and codes[-1] == 429

"""PostgreSQL integration tests for accounts, authentication and the /v1/me API.

All jobs here come from the synthetic fixture boards (``is_synthetic``); no
real listings, employers or users are involved.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from test_search_api_postgres import ingest

from screed_api.auth import service
from screed_api.auth.mailer import OutboundEmail
from screed_api.auth.tokens import digest
from screed_api.config import Settings
from screed_api.main import create_app
from screed_api.models import (
    AuthSession,
    AuthToken,
    SavedJob,
    SecurityAuditEvent,
    User,
    UserCredential,
    UserIdentity,
)

pytestmark = pytest.mark.postgres

T0 = datetime(2026, 12, 2, 9, tzinfo=UTC)
PASSWORD = "correct horse battery staple"
ADMIN_TOKEN = "test-admin-token"


class MutableClock:
    def __init__(self, start: datetime) -> None:
        self.value = start

    def __call__(self) -> datetime:
        return self.value

    def advance(self, **kwargs: float) -> None:
        self.value += timedelta(**kwargs)


class RecordingMailer:
    def __init__(self) -> None:
        self.messages: list[OutboundEmail] = []

    def send(self, message: OutboundEmail) -> None:
        self.messages.append(message)

    def last(self, kind: str, to: str | None = None) -> OutboundEmail:
        found = [m for m in self.messages if m.kind == kind and (to is None or m.to == to)]
        assert found, f"no {kind} email sent"
        return found[-1]

    def token(self, kind: str, to: str | None = None) -> str:
        return self.last(kind, to).data["url"].split("token=", 1)[1]


class Env:
    def __init__(self, factory: sessionmaker[Session], **overrides: Any) -> None:
        values: dict[str, Any] = {
            "environment": "test",
            "api_rate_limit_per_minute": 0,
            "auth_rate_limit_per_minute": 0,
            "admin_api_token": ADMIN_TOKEN,
            "app_base_url": "https://app.screed.test",
        }
        values.update(overrides)
        self.settings = Settings(_env_file=None, **values)
        self.factory = factory
        self.clock = MutableClock(T0)
        self.mailer = RecordingMailer()
        app = create_app(self.settings)
        app.state.session_factory = factory
        app.state.clock = self.clock
        app.state.mailer = self.mailer
        self.client = TestClient(app)

    # -- helpers -------------------------------------------------------------------------

    def register(self, email: str, password: str = PASSWORD, **extra: Any) -> Any:
        return self.client.post(
            "/v1/auth/register", json={"email": email, "password": password, **extra}
        )

    def login(self, email: str, password: str = PASSWORD) -> Any:
        return self.client.post("/v1/auth/login", json={"email": email, "password": password})

    def user(self, email: str, password: str = PASSWORD) -> dict[str, str]:
        """Register and sign in; returns auth headers."""
        assert self.register(email, password).status_code == 202
        response = self.login(email, password)
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def user_id(self, email: str) -> UUID:
        with self.factory() as session:
            return session.scalar(
                select(UserIdentity.user_id).where(UserIdentity.provider_subject == email.lower())
            )

    def audit_types(self, email: str | None = None) -> list[str]:
        with self.factory() as session:
            statement = select(SecurityAuditEvent.event_type).order_by(
                SecurityAuditEvent.created_at, SecurityAuditEvent.id
            )
            if email is not None:
                statement = statement.where(SecurityAuditEvent.user_id == self.user_id(email))
            return list(session.scalars(statement))


@pytest.fixture()
def env(pg_session_factory: sessionmaker[Session]) -> Env:
    return Env(pg_session_factory)


# --- registration and login --------------------------------------------------------------


def test_register_login_and_me(env: Env) -> None:
    response = env.register("Ada@Example.com", display_name="Ada")
    assert response.status_code == 202
    login = env.login("ada@example.COM")  # emails are case-insensitive
    assert login.status_code == 200
    body = login.json()
    assert body["token_type"] == "bearer" and body["access_token"].startswith("scr_s_")
    me = env.client.get("/v1/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    account = me.json()
    assert account["email"] == "ada@example.com"
    assert account["email_verified"] is False
    profile = env.client.get(
        "/v1/me/profile", headers={"Authorization": f"Bearer {body['access_token']}"}
    )
    assert profile.json()["display_name"] == "Ada"
    assert {i["provider"] for i in account["identities"]} == {"email"}
    assert {"account_registered", "login_succeeded"} <= set(env.audit_types("ada@example.com"))


def test_passwords_and_tokens_are_stored_only_as_hashes(env: Env) -> None:
    headers = env.user("ada@example.com")
    session_token = headers["Authorization"].split()[1]
    verification = env.mailer.token("email_verification")
    with env.factory() as session:
        credential = session.scalar(select(UserCredential))
        assert credential.password_hash.startswith("$argon2id$")
        assert PASSWORD not in credential.password_hash
        stored_sessions = list(session.scalars(select(AuthSession.token_hash)))
        stored_tokens = list(session.scalars(select(AuthToken.token_hash)))
    assert stored_sessions == [digest(session_token)]
    assert session_token not in stored_sessions
    assert stored_tokens == [digest(verification)]


def test_duplicate_registration_is_indistinguishable_and_creates_nothing(env: Env) -> None:
    first = env.register("ada@example.com")
    second = env.register("ADA@example.com", password="a different password 123")
    assert (first.status_code, first.json()) == (second.status_code, second.json())
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(User)) == 1
    # The existing owner is told, by email, that someone tried to register.
    assert env.mailer.last("account_exists").to == "ada@example.com"
    assert env.login("ada@example.com").status_code == 200
    assert env.login("ada@example.com", "a different password 123").status_code == 401
    assert "registration_duplicate" in env.audit_types("ada@example.com")


def test_identity_uniqueness_is_enforced_by_the_database(env: Env) -> None:
    env.user("ada@example.com")
    with env.factory() as session, pytest.raises(IntegrityError):
        user = User(status="active", created_at=T0, updated_at=T0, status_changed_at=T0)
        session.add(user)
        session.flush()
        session.add(
            UserIdentity(
                user_id=user.id, provider="email", provider_subject="ada@example.com", created_at=T0
            )
        )
        session.flush()


@pytest.mark.parametrize(
    ("email", "password"),
    [
        ("not-an-email", PASSWORD),
        ("ada@example.com", "short"),
        ("ada@example.com", "ada@example.com is mine"),
        ("ada@example.com", " " * 20),
        ("ada@example.com", "x" * 129),
    ],
)
def test_registration_validation(env: Env, email: str, password: str) -> None:
    response = env.register(email, password)
    assert response.status_code == 422
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(User)) == 0


def test_invalid_credentials_do_not_reveal_whether_an_account_exists(env: Env) -> None:
    env.user("ada@example.com")
    wrong_password = env.login("ada@example.com", "wrong password value")
    unknown = env.login("nobody@example.com", "wrong password value")
    assert wrong_password.status_code == unknown.status_code == 401
    assert wrong_password.json() == unknown.json()
    assert wrong_password.json()["code"] == "invalid_credentials"


def test_lockout_after_repeated_failures_then_recovers(env: Env) -> None:
    env.user("ada@example.com")
    for _ in range(env.settings.auth_max_failed_logins):
        assert env.login("ada@example.com", "wrong password value").status_code == 401
    locked = env.login("ada@example.com")  # correct password, still refused
    assert locked.status_code == 401
    assert locked.json()["code"] == "invalid_credentials"  # no lockout oracle
    assert "login_blocked" in env.audit_types("ada@example.com")
    env.clock.advance(minutes=env.settings.auth_lockout_minutes + 1)
    assert env.login("ada@example.com").status_code == 200
    with env.factory() as session:
        assert session.scalar(select(UserCredential.failed_login_count)) == 0


def test_auth_endpoints_are_rate_limited(pg_session_factory) -> None:
    env = Env(pg_session_factory, auth_rate_limit_per_minute=3)
    codes = [env.login("nobody@example.com", "whatever pass").status_code for _ in range(4)]
    assert codes == [401, 401, 401, 429]
    blocked = env.register("ada@example.com")
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) >= 1


# --- sessions ------------------------------------------------------------------------------


def test_protected_routes_require_a_valid_bearer_token(env: Env) -> None:
    for path in ("/v1/me", "/v1/me/preferences", "/v1/me/saved-jobs", "/v1/me/recommendations"):
        missing = env.client.get(path)
        assert missing.status_code == 401 and missing.headers["www-authenticate"] == "Bearer"
        forged = env.client.get(path, headers={"Authorization": "Bearer scr_s_forged"})
        assert forged.status_code == 401
        wrong_scheme = env.client.get(path, headers={"Authorization": "Basic abc"})
        assert wrong_scheme.status_code == 401


def test_session_absolute_expiry(env: Env) -> None:
    headers = env.user("ada@example.com")
    for _ in range(5):  # stay active: the idle timeout never applies
        env.clock.advance(hours=120)
        assert env.client.get("/v1/me", headers=headers).status_code == 200
    env.clock.advance(hours=env.settings.auth_session_ttl_hours - 600 + 1)
    assert env.client.get("/v1/me", headers=headers).status_code == 401


def test_session_idle_timeout(env: Env) -> None:
    headers = env.user("ada@example.com")
    env.clock.advance(hours=env.settings.auth_session_idle_timeout_hours + 1)
    assert env.client.get("/v1/me", headers=headers).status_code == 401


def test_logout_and_logout_all(env: Env) -> None:
    first = env.user("ada@example.com")
    second = {"Authorization": f"Bearer {env.login('ada@example.com').json()['access_token']}"}
    third = {"Authorization": f"Bearer {env.login('ada@example.com').json()['access_token']}"}
    assert len(env.client.get("/v1/me/sessions", headers=first).json()) == 3
    assert env.client.post("/v1/auth/logout", headers=first).status_code == 204
    assert env.client.get("/v1/me", headers=first).status_code == 401
    assert env.client.get("/v1/me", headers=second).status_code == 200
    assert env.client.post("/v1/auth/logout-all", headers=second).status_code == 204
    assert env.client.get("/v1/me", headers=second).status_code == 401
    assert env.client.get("/v1/me", headers=third).status_code == 401


def test_session_limit_revokes_oldest(pg_session_factory) -> None:
    env = Env(pg_session_factory, auth_max_sessions_per_user=2)
    oldest = env.user("ada@example.com")
    env.clock.advance(seconds=1)
    env.login("ada@example.com")
    env.clock.advance(seconds=1)
    env.login("ada@example.com")
    assert env.client.get("/v1/me", headers=oldest).status_code == 401


def test_users_cannot_revoke_each_others_sessions(env: Env) -> None:
    ada = env.user("ada@example.com")
    bob = env.user("bob@example.com")
    bob_session = env.client.get("/v1/me/sessions", headers=bob).json()[0]["id"]
    assert env.client.delete(f"/v1/me/sessions/{bob_session}", headers=ada).status_code == 404
    assert env.client.get("/v1/me", headers=bob).status_code == 200
    assert env.client.delete(f"/v1/me/sessions/{bob_session}", headers=bob).status_code == 204
    assert env.client.get("/v1/me", headers=bob).status_code == 401


# --- password reset and change ----------------------------------------------------------------


def test_password_reset_flow(env: Env) -> None:
    old_session = env.user("ada@example.com")
    known = env.client.post("/v1/auth/password-reset/request", json={"email": "ada@example.com"})
    unknown = env.client.post("/v1/auth/password-reset/request", json={"email": "no@example.com"})
    malformed = env.client.post("/v1/auth/password-reset/request", json={"email": "nope"})
    assert known.status_code == unknown.status_code == malformed.status_code == 202
    assert known.json() == unknown.json() == malformed.json()
    assert [m.to for m in env.mailer.messages if m.kind == "password_reset"] == ["ada@example.com"]

    token = env.mailer.token("password_reset")
    new_password = "a brand new passphrase"
    confirm = env.client.post(
        "/v1/auth/password-reset/confirm", json={"token": token, "new_password": new_password}
    )
    assert confirm.status_code == 204
    assert env.client.get("/v1/me", headers=old_session).status_code == 401  # all revoked
    assert env.login("ada@example.com").status_code == 401
    assert env.login("ada@example.com", new_password).status_code == 200
    # Single use.
    again = env.client.post(
        "/v1/auth/password-reset/confirm", json={"token": token, "new_password": "yet another one!"}
    )
    assert again.status_code == 400 and again.json()["code"] == "invalid_token"
    assert env.mailer.last("password_changed").to == "ada@example.com"


def test_password_reset_token_expires_and_is_superseded(env: Env) -> None:
    env.user("ada@example.com")
    env.client.post("/v1/auth/password-reset/request", json={"email": "ada@example.com"})
    first = env.mailer.token("password_reset")
    env.client.post("/v1/auth/password-reset/request", json={"email": "ada@example.com"})
    second = env.mailer.token("password_reset")
    body = {"token": first, "new_password": "a brand new passphrase"}
    assert env.client.post("/v1/auth/password-reset/confirm", json=body).status_code == 400
    env.clock.advance(minutes=env.settings.auth_password_reset_ttl_minutes + 1)
    body["token"] = second
    assert env.client.post("/v1/auth/password-reset/confirm", json=body).status_code == 400
    body["token"] = "not-a-token"
    assert env.client.post("/v1/auth/password-reset/confirm", json=body).status_code == 400


def test_change_password(env: Env) -> None:
    current = env.user("ada@example.com")
    other = {"Authorization": f"Bearer {env.login('ada@example.com').json()['access_token']}"}
    wrong = env.client.post(
        "/v1/me/password",
        headers=current,
        json={"current_password": "not my password", "new_password": "a brand new passphrase"},
    )
    assert wrong.status_code == 403 and wrong.json()["code"] == "wrong_password"
    assert env.client.get("/v1/me", headers=current).status_code == 200  # token still valid
    ok = env.client.post(
        "/v1/me/password",
        headers=current,
        json={"current_password": PASSWORD, "new_password": "a brand new passphrase"},
    )
    assert ok.status_code == 204
    assert env.client.get("/v1/me", headers=current).status_code == 200
    assert env.client.get("/v1/me", headers=other).status_code == 401
    assert env.login("ada@example.com", "a brand new passphrase").status_code == 200


# --- email verification and account status -------------------------------------------------------


def test_email_verification(env: Env) -> None:
    headers = env.user("ada@example.com")
    token = env.mailer.token("email_verification")
    assert (
        env.client.post("/v1/auth/email-verification/confirm", json={"token": token}).status_code
        == 204
    )
    assert env.client.get("/v1/me", headers=headers).json()["email_verified"] is True
    assert (
        env.client.post("/v1/auth/email-verification/confirm", json={"token": token}).status_code
        == 400
    )


def test_verified_email_can_be_required(pg_session_factory) -> None:
    env = Env(pg_session_factory, auth_require_verified_email=True)
    env.register("ada@example.com")
    blocked = env.login("ada@example.com")
    assert blocked.status_code == 403 and blocked.json()["code"] == "email_not_verified"
    token = env.mailer.token("email_verification")
    env.client.post("/v1/auth/email-verification/confirm", json={"token": token})
    assert env.login("ada@example.com").status_code == 200


def test_operator_can_disable_and_enable_an_account(env: Env) -> None:
    headers = env.user("ada@example.com")
    user_id = env.user_id("ada@example.com")
    admin = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
    path = f"/v1/admin/users/{user_id}/status"
    assert env.client.post(path, json={"status": "disabled"}).status_code == 401
    assert env.client.post(path, headers=headers, json={"status": "disabled"}).status_code == 401
    assert env.client.post(path, headers=admin, json={"status": "disabled"}).status_code == 200
    assert env.client.get("/v1/me", headers=headers).status_code == 401
    disabled = env.login("ada@example.com")
    assert disabled.status_code == 403 and disabled.json()["code"] == "account_disabled"
    assert env.login("ada@example.com", "wrong password value").status_code == 401
    env.client.post(path, headers=admin, json={"status": "active"})
    assert env.login("ada@example.com").status_code == 200
    missing = f"/v1/admin/users/{UUID(int=1)}/status"
    assert env.client.post(missing, headers=admin, json={"status": "disabled"}).status_code == 404


def test_telegram_identity_linking_contract(env: Env) -> None:
    env.user("ada@example.com")
    env.user("bob@example.com")
    ada, bob = env.user_id("ada@example.com"), env.user_id("bob@example.com")
    with env.factory() as session, session.begin():
        service.link_identity(
            session, user_id=ada, provider="telegram", subject="12345", now=T0, verified_at=T0
        )
    with env.factory() as session, session.begin():  # idempotent for the same user
        service.link_identity(
            session, user_id=ada, provider="telegram", subject="12345", now=T0, verified_at=T0
        )
    with env.factory() as session, pytest.raises(service.IdentityAlreadyLinked):
        with session.begin():
            service.link_identity(
                session, user_id=bob, provider="telegram", subject="12345", now=T0, verified_at=T0
            )
    with env.factory() as session:
        assert session.scalar(select(func.count()).where(UserIdentity.provider == "telegram")) == 1


# --- profile -------------------------------------------------------------------------------


def test_profile_read_update_and_validation(env: Env) -> None:
    headers = env.user("ada@example.com")
    update = {
        "headline": "Backend engineer",
        "summary": "Builds APIs.",
        "years_experience": 6,
        "country_code": "ng",
        "preferred_locations": ["Lagos", "lagos", "Remote"],
        "skills": ["Python", "Postgres"],
        "industries": ["Fintech"],
        "education_level": "bachelor",
        "profile_urls": ["https://portfolio.example/ada"],
    }
    response = env.client.patch("/v1/me/profile", headers=headers, json=update)
    assert response.status_code == 200, response.text
    profile = response.json()
    assert profile["country_code"] == "NG"
    assert profile["preferred_locations"] == ["Lagos", "Remote"]
    assert profile["skills"] == ["python", "postgresql"]
    assert (
        env.client.patch("/v1/me/profile", headers=headers, json={"headline": None}).json()[
            "headline"
        ]
        is None
    )
    for bad in (
        {"years_experience": 61},
        {"country_code": "Nigeria"},
        {"education_level": "wizardry"},
        {"profile_urls": ["javascript:alert(1)"]},
        {"profile_urls": ["https://user:pass@example.com"]},
        {"unexpected": 1},
    ):
        assert env.client.patch("/v1/me/profile", headers=headers, json=bad).status_code == 422


# --- preferences -----------------------------------------------------------------------------

CRITERIA = {
    "titles": ["Backend Engineer"],
    "job_functions": ["engineering"],
    "required_skills": ["python"],
    "work_modes": ["remote"],
    "countries": ["GB"],
}


def test_preference_profiles_crud_default_and_limits(env: Env) -> None:
    headers = env.user("ada@example.com")
    first = env.client.post(
        "/v1/me/preferences", headers=headers, json={"name": "Main", "criteria": CRITERIA}
    )
    assert first.status_code == 201, first.text
    main = first.json()
    assert main["is_default"] is True and main["version"] == 1
    assert main["matching"]["status"] == "never_calculated"
    duplicate = env.client.post("/v1/me/preferences", headers=headers, json={"name": "main "})
    assert duplicate.status_code in (201, 409)
    second = env.client.post(
        "/v1/me/preferences", headers=headers, json={"name": "Side", "make_default": True}
    ).json()
    listed = env.client.get("/v1/me/preferences", headers=headers).json()
    assert [p["is_default"] for p in listed if p["id"] == second["id"]] == [True]
    assert sum(p["is_default"] for p in listed) == 1
    conflict = env.client.post("/v1/me/preferences", headers=headers, json={"name": "Side"})
    assert conflict.status_code == 409

    while len(env.client.get("/v1/me/preferences", headers=headers).json()) < 5:
        n = len(env.client.get("/v1/me/preferences", headers=headers).json())
        env.client.post("/v1/me/preferences", headers=headers, json={"name": f"P{n}"})
    over = env.client.post("/v1/me/preferences", headers=headers, json={"name": "Too many"})
    assert over.status_code == 409

    # Deleting the default promotes another profile.
    assert (
        env.client.delete(f"/v1/me/preferences/{second['id']}", headers=headers).status_code == 204
    )
    remaining = env.client.get("/v1/me/preferences", headers=headers).json()
    assert sum(p["is_default"] for p in remaining) == 1


def test_preference_update_versioning_and_reset(env: Env) -> None:
    headers = env.user("ada@example.com")
    created = env.client.post(
        "/v1/me/preferences", headers=headers, json={"criteria": CRITERIA}
    ).json()
    path = f"/v1/me/preferences/{created['id']}"
    updated = env.client.put(
        path,
        headers=headers,
        json={
            "name": "Default",
            "criteria": dict(CRITERIA, titles=["Platform Engineer"]),
            "expected_version": 1,
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == 2
    stale_write = env.client.put(
        path, headers=headers, json={"name": "Default", "criteria": CRITERIA, "expected_version": 1}
    )
    assert stale_write.status_code == 409
    reset = env.client.post(f"{path}/reset", headers=headers).json()
    assert reset["criteria"]["titles"] == [] and reset["version"] == 3
    deactivated = env.client.post(f"{path}/deactivate", headers=headers).json()
    assert deactivated["is_active"] is False and deactivated["matching"]["status"] == "inactive"
    assert env.client.post(f"{path}/activate", headers=headers).json()["is_active"] is True


@pytest.mark.parametrize(
    "body",
    [
        {"criteria": {"countries": ["GBR"]}},
        {"criteria": {"salary": {"minimum": 5, "maximum": 1, "currency": "USD"}}},
        {"criteria": {"required_skills": ["go"], "excluded_skills": ["Go"]}},
        {"notifications": {"enabled": True}},  # delivery controls are account-level now
        {"notifications": {"min_score": 101}},
        {"name": ""},
        {"name": "x" * 81},
    ],
)
def test_invalid_preferences_are_rejected(env: Env, body: dict[str, Any]) -> None:
    headers = env.user("ada@example.com")
    assert env.client.post("/v1/me/preferences", headers=headers, json=body).status_code == 422


def test_preferences_are_isolated_between_users(env: Env) -> None:
    ada = env.user("ada@example.com")
    bob = env.user("bob@example.com")
    created = env.client.post("/v1/me/preferences", headers=ada, json={"criteria": CRITERIA}).json()
    path = f"/v1/me/preferences/{created['id']}"
    assert env.client.get(path, headers=bob).status_code == 404
    put = env.client.put(path, headers=bob, json={"name": "Mine", "criteria": {}})
    assert put.status_code == 404
    assert env.client.delete(path, headers=bob).status_code == 404
    assert env.client.post(f"{path}/recalculate", headers=bob).status_code == 404
    assert env.client.get("/v1/me/preferences", headers=bob).json() == []
    assert env.client.get(path, headers=ada).status_code == 200


def test_sql_metacharacters_are_stored_as_data(env: Env) -> None:
    headers = env.user("ada@example.com")
    name = "x'); DROP TABLE users; --"
    created = env.client.post(
        "/v1/me/preferences",
        headers=headers,
        json={"name": name, "criteria": {"titles": ["' OR 1=1 --"]}},
    )
    assert created.status_code == 201
    assert created.json()["name"] == name
    assert env.login("' OR '1'='1", "' OR '1'='1' --").status_code in (401, 422)
    assert env.client.get("/v1/me", headers=headers).status_code == 200


# --- logging ---------------------------------------------------------------------------------


def test_secrets_never_reach_the_logs(env: Env, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    env.client.app.state.mailer = None  # fall back to NullMailer, which logs
    del env.client.app.state.mailer
    headers = env.user("ada@example.com")
    env.client.post("/v1/auth/password-reset/request", json={"email": "ada@example.com"})
    env.login("ada@example.com", "wrong password value")
    session_token = headers["Authorization"].split()[1]
    with env.factory() as session:
        token_hashes = list(session.scalars(select(AuthToken.token_hash)))
    logged = "\n".join(f"{record.getMessage()} {record.__dict__}" for record in caplog.records)
    assert "email_verification" in logged  # the NullMailer did log the kinds
    for secret in (PASSWORD, "wrong password value", session_token, "token=", *token_hashes):
        assert secret not in logged


# --- export and deletion ----------------------------------------------------------------------


@pytest.fixture()
def catalogue_env(pg_session_factory: sessionmaker[Session]) -> Env:
    ingest(pg_session_factory, "fixture_board_a")
    ingest(pg_session_factory, "fixture_board_b")
    return Env(pg_session_factory)


def any_job_id(env: Env) -> str:
    response = env.client.get("/v1/jobs", params={"q": "backend"})
    return response.json()["items"][0]["id"]


def test_export_contains_personal_data_and_no_secrets(catalogue_env: Env) -> None:
    env = catalogue_env
    headers = env.user("ada@example.com")
    env.client.patch("/v1/me/profile", headers=headers, json={"headline": "Engineer"})
    env.client.post("/v1/me/preferences", headers=headers, json={"criteria": CRITERIA})
    env.client.put(f"/v1/me/saved-jobs/{any_job_id(env)}", headers=headers)
    export = env.client.get("/v1/me/export", headers=headers)
    assert export.status_code == 200
    data = export.json()
    assert data["account"]["email"] == "ada@example.com"
    assert data["profile"]["headline"] == "Engineer"
    assert len(data["preference_profiles"]) == 1
    assert len(data["saved_jobs"]) == 1
    assert data["security_events"]
    text = export.text
    with env.factory() as session:
        password_hash = session.scalar(select(UserCredential.password_hash))
        token_hashes = list(session.scalars(select(AuthSession.token_hash)))
    for secret in (password_hash, *token_hashes, headers["Authorization"].split()[1]):
        assert secret not in text
    assert "password_hash" not in text and "token_hash" not in text


def test_account_deletion_cascades_and_keeps_anonymous_audit(catalogue_env: Env) -> None:
    env = catalogue_env
    headers = env.user("ada@example.com")
    bob = env.user("bob@example.com")
    job_id = any_job_id(env)
    profile = env.client.post(
        "/v1/me/preferences", headers=headers, json={"criteria": CRITERIA}
    ).json()
    env.client.post(f"/v1/me/preferences/{profile['id']}/recalculate", headers=headers)
    env.client.put(f"/v1/me/saved-jobs/{job_id}", headers=headers)
    env.client.put(f"/v1/me/saved-jobs/{job_id}", headers=bob)
    user_id = env.user_id("ada@example.com")

    wrong = env.client.request(
        "DELETE", "/v1/me", headers=headers, json={"password": "not my password"}
    )
    assert wrong.status_code == 403
    assert "account_deletion_failed" in env.audit_types("ada@example.com")
    ok = env.client.request("DELETE", "/v1/me", headers=headers, json={"password": PASSWORD})
    assert ok.status_code == 204
    assert env.client.get("/v1/me", headers=headers).status_code == 401
    assert env.login("ada@example.com").status_code == 401

    with env.factory() as session:
        assert session.get(User, user_id) is None
        for model in (UserIdentity, UserCredential, AuthSession):
            assert (
                session.scalar(
                    select(func.count()).select_from(model).where(model.user_id == user_id)
                )
                == 0
            )
        assert (
            session.scalar(
                select(func.count()).select_from(SavedJob).where(SavedJob.user_id == user_id)
            )
            == 0
        )
        # Bob's data and the catalogue are untouched.
        assert session.scalar(select(func.count()).select_from(SavedJob)) == 1
        deleted = session.scalar(
            select(SecurityAuditEvent).where(SecurityAuditEvent.event_type == "account_deleted")
        )
        assert deleted is not None and deleted.user_id is None
    assert env.client.get(f"/v1/jobs/{job_id}").status_code == 200
    # The email can register again as a new account.
    assert env.register("ada@example.com").status_code == 202
    assert env.login("ada@example.com").status_code == 200


def test_auth_records_are_pruned(env: Env) -> None:
    headers = env.user("ada@example.com")
    env.client.post("/v1/auth/logout", headers=headers)
    with env.factory() as session, session.begin():
        result = service.prune_auth_records(
            session, now=T0 + timedelta(days=400), audit_retention=timedelta(days=365)
        )
    assert result["auth_sessions_deleted"] == 1
    assert result["auth_tokens_deleted"] == 1
    assert result["audit_events_deleted"] >= 3

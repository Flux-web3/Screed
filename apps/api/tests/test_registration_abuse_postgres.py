"""A-1: dedicated registration limit (5 attempts per client IP per rolling hour)
on the shared PostgreSQL limiter. Registration stays publicly open."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select
from test_shared_rate_limit_postgres import T0, Clock, instance

from screed_api.models import User

pytestmark = pytest.mark.postgres

PASSWORD = "correct horse battery staple"
RELAY = "relay-secret-for-tests-only-0123456789"


def register(client, email: str, headers: dict[str, str] | None = None, password: str = PASSWORD):
    return client.post(
        "/v1/auth/register", json={"email": email, "password": password}, headers=headers or {}
    )


def users(factory) -> int:
    with factory() as session:
        return session.scalar(select(func.count()).select_from(User))


def test_sixth_registration_in_an_hour_is_refused_then_recovers(pg_session_factory) -> None:
    clock = Clock(T0)
    client = instance(pg_session_factory, clock, auth_register_limit_per_hour=5)
    codes = [register(client, f"user{n}@example.com").status_code for n in range(5)]
    assert codes == [202] * 5
    blocked = register(client, "user5@example.com")
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1
    assert "example.com" not in blocked.text and "exist" not in blocked.text.lower()
    assert users(pg_session_factory) == 5  # the refused attempt created nothing
    # Login is a separate budget: the registration limit does not lock users out.
    login = client.post("/v1/auth/login", json={"email": "user0@example.com", "password": PASSWORD})
    assert login.status_code == 200
    clock.value = T0 + timedelta(hours=2)  # rolling window has passed
    assert register(client, "user5@example.com").status_code == 202


def test_duplicate_and_invalid_attempts_count_and_stay_indistinguishable(
    pg_session_factory,
) -> None:
    clock = Clock(T0)
    client = instance(pg_session_factory, clock, auth_register_limit_per_hour=5)
    assert register(client, "ada@example.com").status_code == 202
    assert register(client, "ada@example.com").status_code == 202  # duplicate: same answer
    assert register(client, "bad-email").status_code == 422
    assert register(client, "bob@example.com", password="short").status_code == 422
    assert register(client, "ada@example.com").status_code == 202
    assert register(client, "carol@example.com").status_code == 429
    assert users(pg_session_factory) == 1


def test_limit_is_shared_across_instances(pg_session_factory) -> None:
    clock = Clock(T0)
    first = instance(pg_session_factory, clock, auth_register_limit_per_hour=5)
    second = instance(pg_session_factory, clock, auth_register_limit_per_hour=5)
    codes = [register((first, second)[n % 2], f"u{n}@example.com").status_code for n in range(6)]
    assert codes == [202] * 5 + [429]


def test_spoofed_forwarded_headers_are_ignored_without_trust(pg_session_factory) -> None:
    clock = Clock(T0)
    client = instance(pg_session_factory, clock, auth_register_limit_per_hour=5)
    codes = [
        register(
            client,
            f"u{n}@example.com",
            {"X-Forwarded-For": f"203.0.113.{n}", "Forwarded": f"for=203.0.113.{n}"},
        ).status_code
        for n in range(6)
    ]
    assert codes == [202] * 5 + [429]  # one budget: the real peer address


def test_relayed_visitors_get_their_own_budget_and_forged_relay_does_not(
    pg_session_factory,
) -> None:
    clock = Clock(T0)
    client = instance(
        pg_session_factory,
        clock,
        auth_register_limit_per_hour=5,
        api_trust_proxy_headers=True,
        api_client_ip_relay_secret=RELAY,
    )

    def attempt(n: int, visitor: str, secret: str) -> int:
        headers = {
            "X-Forwarded-For": "10.9.9.9",
            "X-Screed-Client-IP": visitor,
            "X-Screed-Relay-Secret": secret,
        }
        return register(client, f"{visitor}-{n}@example.com", headers).status_code

    assert [attempt(n, "198.51.100.1", RELAY) for n in range(6)] == [202] * 5 + [429]
    assert attempt(0, "198.51.100.2", RELAY) == 202
    forged = [attempt(n, f"203.0.113.{n}", "forged") for n in range(6)]
    assert forged == [202] * 5 + [429]  # all fall back to the proxy address


def test_zero_disables_outside_production(pg_session_factory) -> None:
    clock = Clock(T0)
    client = instance(pg_session_factory, clock, auth_register_limit_per_hour=0)
    assert all(register(client, f"u{n}@example.com").status_code == 202 for n in range(7))

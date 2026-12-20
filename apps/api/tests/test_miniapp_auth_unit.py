"""Telegram Mini App init-data validation (synthetic data, test-only token)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from urllib.parse import quote, urlencode

import pytest

from screed_api.telegram import initdata

TOKEN = "123456:TEST-token-not-real"
NOW = datetime(2026, 12, 19, 9, 0, tzinfo=UTC)


def fields(**overrides: str) -> dict[str, str]:
    values = {
        "query_id": "AAH-test",
        "user": json.dumps(
            {"id": 1001, "first_name": "Ada", "username": "ada_dev", "language_code": "en"},
            separators=(",", ":"),
        ),
        "auth_date": str(int((NOW - timedelta(minutes=5)).timestamp())),
        "chat_type": "private",
        "start_param": "jobs",
    }
    values.update(overrides)
    return values


def signed(token: str = TOKEN, **overrides: str) -> str:
    data = fields(**overrides)
    data["hash"] = initdata.sign(data, token)
    return urlencode(data, quote_via=quote)


def check(raw: str | None, max_age: int = 3600, now: datetime = NOW) -> initdata.InitData:
    return initdata.validate(raw, bot_token=TOKEN, now=now, max_age_seconds=max_age)


def reason(raw: str | None, **kwargs: object) -> str:
    with pytest.raises(initdata.InitDataError) as error:
        check(raw, **kwargs)  # type: ignore[arg-type]
    return error.value.reason


def test_valid_init_data_yields_the_signed_user() -> None:
    result = check(signed())
    assert result.user.id == 1001 and result.user.username == "ada_dev"
    assert result.auth_date == NOW - timedelta(minutes=5)
    assert result.start_param == "jobs" and result.chat_type == "private"


def test_known_vector_matches_telegram_algorithm() -> None:
    import hashlib
    import hmac

    data = {"auth_date": "1700000000", "user": '{"id":1}'}
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, b'auth_date=1700000000\nuser={"id":1}', hashlib.sha256).hexdigest()
    assert initdata.sign(data, TOKEN) == expected


@pytest.mark.parametrize("raw", [None, ""])
def test_missing_init_data_is_rejected(raw: str | None) -> None:
    assert reason(raw) == "missing"


def test_oversized_init_data_is_rejected() -> None:
    assert reason("a=" + "x" * 5000) == "too_long"


@pytest.mark.parametrize("raw", ["a=%FF&hash=" + "0" * 64, "user&&hash=1", "=1&hash=2"])
def test_malformed_init_data_is_rejected(raw: str) -> None:
    assert reason(raw) == "malformed"


def test_duplicate_keys_are_rejected() -> None:
    assert reason(signed() + "&user=%7B%22id%22%3A2%7D") == "malformed"


def test_missing_or_badly_formed_hash_is_rejected() -> None:
    data = fields()
    assert reason(urlencode(data)) == "missing_hash"
    assert reason(urlencode({**data, "hash": "ABC"})) == "missing_hash"


def test_tampered_fields_fail_the_signature() -> None:
    raw = signed()
    tampered = raw.replace("%22id%22%3A1001", "%22id%22%3A2002")
    assert tampered != raw
    assert reason(tampered) == "bad_signature"


def test_added_field_fails_the_signature() -> None:
    assert reason(signed() + "&extra=1") == "bad_signature"


def test_data_signed_with_another_token_fails() -> None:
    assert reason(signed("654321:another-test-token")) == "bad_signature"


def test_unsafe_user_without_signature_is_never_trusted() -> None:
    # A browser-supplied user with a hash computed by someone without the token.
    data = fields(user='{"id":42}')
    data["hash"] = "f" * 64
    assert reason(urlencode(data)) == "bad_signature"


def test_expired_and_future_auth_dates_are_rejected() -> None:
    old = str(int((NOW - timedelta(hours=2)).timestamp()))
    assert reason(signed(auth_date=old)) == "expired"
    assert reason(signed(), max_age=60) == "expired"
    future = str(int((NOW + timedelta(minutes=10)).timestamp()))
    assert reason(signed(auth_date=future)) == "future"
    skew = str(int((NOW + timedelta(seconds=30)).timestamp()))
    assert check(signed(auth_date=skew)).user.id == 1001


@pytest.mark.parametrize("value", ["", "abc", "-5", "1.5", "9" * 20])
def test_missing_or_invalid_auth_date_is_rejected(value: str) -> None:
    assert reason(signed(auth_date=value)) == "missing_auth_date"


@pytest.mark.parametrize(
    "user",
    [
        "not json",
        "[]",
        '{"first_name":"x"}',
        '{"id":"1001"}',
        '{"id":0}',
        '{"id":-1}',
        '{"id":true}',
        '{"id":1001,"is_bot":true}',
    ],
)
def test_wrongly_structured_user_is_rejected(user: str) -> None:
    assert reason(signed(user=user)) == "invalid_user"


def test_missing_user_is_rejected() -> None:
    data = fields()
    del data["user"]
    data["hash"] = initdata.sign(data, TOKEN)
    assert reason(urlencode(data)) == "invalid_user"


def test_errors_never_contain_the_input_or_token() -> None:
    raw = signed("654321:another-test-token")
    with pytest.raises(initdata.InitDataError) as error:
        check(raw)
    assert str(error.value) == "bad_signature"
    assert TOKEN not in repr(error.value) and "ada_dev" not in repr(error.value)

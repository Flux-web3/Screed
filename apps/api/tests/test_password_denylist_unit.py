"""A-6: offline common/breached-password denylist."""

from __future__ import annotations

import logging

import pytest

from screed_api.auth import passwords
from screed_api.auth.passwords import BREACHED_MESSAGE, PasswordPolicyError, check_policy


def test_denylist_is_bundled_and_sizeable() -> None:
    entries = passwords._denylist()
    assert len(entries) > 40_000
    assert all(entry == entry.strip().casefold() and len(entry) >= 8 for entry in entries)


@pytest.mark.parametrize(
    "password",
    ["qwertyuiopasdfghjkl", "QwertyuiopASDFGHJKL", "  qwertyuiopasdfghjkl  ", "123456789012"],
)
def test_common_passwords_are_rejected_case_and_space_insensitively(password: str) -> None:
    assert passwords.is_denylisted(password)
    with pytest.raises(PasswordPolicyError, match="too common"):
        check_policy(password, min_length=12)


@pytest.mark.parametrize(
    "password", ["correct horse battery staple", "violet-anchor-47-ledger", "Zq8!mW2#rT5$"]
)
def test_uncommon_passwords_are_accepted(password: str) -> None:
    assert not passwords.is_denylisted(password)
    check_policy(password, min_length=12)


def test_length_is_still_checked_first_and_empty_is_not_listed() -> None:
    assert not passwords.is_denylisted("")
    with pytest.raises(PasswordPolicyError, match="at least 12"):
        check_policy("password", min_length=12)


def test_rejection_message_and_logs_never_contain_the_password(caplog) -> None:
    caplog.set_level(logging.DEBUG)
    with pytest.raises(PasswordPolicyError) as raised:
        check_policy("qwertyuiopasdfghjkl", min_length=12)
    assert str(raised.value) == BREACHED_MESSAGE
    assert "qwertyuiop" not in caplog.text

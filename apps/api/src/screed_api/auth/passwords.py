"""Password hashing (Argon2id via argon2-cffi) and password policy.

Policy follows NIST SP 800-63B: a minimum length, a generous maximum, no
composition rules, rejection of passwords that contain the account's own
email address, and rejection of passwords on an offline common/breached-password
denylist (docs/PASSWORD_DENYLIST.md). No custom cryptography: hashing, salting and parameter encoding
are delegated to argon2-cffi's ``PasswordHasher`` (RFC 9106 parameters).
"""

from __future__ import annotations

import functools
import gzip
from importlib import resources

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MAX_PASSWORD_LENGTH = 128

_hasher = PasswordHasher()
# Verified against when no account exists, so unknown and known emails take
# comparable time (account-enumeration resistance).
_DUMMY_HASH = _hasher.hash("screed-dummy-password-for-timing-equalisation")


_DENYLIST_RESOURCE = "common-passwords.txt.gz"
BREACHED_MESSAGE = "this password is too common or has appeared in a data breach; choose another"


@functools.cache
def _denylist() -> frozenset[str]:
    """Offline denylist (see docs/PASSWORD_DENYLIST.md). Loaded once; never logged."""
    raw = resources.files("screed_api.auth.data").joinpath(_DENYLIST_RESOURCE).read_bytes()
    return frozenset(gzip.decompress(raw).decode("utf-8").split("\n")) - {""}


def is_denylisted(password: str) -> bool:
    return password.strip().casefold() in _denylist()


class PasswordPolicyError(ValueError):
    pass


def check_policy(password: str, *, min_length: int, email: str | None = None) -> None:
    if len(password) < min_length:
        raise PasswordPolicyError(f"password must be at least {min_length} characters")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise PasswordPolicyError(f"password must be at most {MAX_PASSWORD_LENGTH} characters")
    if not password.strip():
        raise PasswordPolicyError("password must not be blank")
    if email and email.casefold() in password.casefold():
        raise PasswordPolicyError("password must not contain your email address")
    if is_denylisted(password):
        raise PasswordPolicyError(BREACHED_MESSAGE)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    """Constant-work verification; ``None`` verifies against a dummy hash."""
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)

"""Password hashing (Argon2id via argon2-cffi) and password policy.

Policy follows NIST SP 800-63B: a minimum length, a generous maximum, no
composition rules, and rejection of passwords that contain the account's own
email address. No custom cryptography: hashing, salting and parameter encoding
are delegated to argon2-cffi's ``PasswordHasher`` (RFC 9106 parameters).
"""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MAX_PASSWORD_LENGTH = 128

_hasher = PasswordHasher()
# Verified against when no account exists, so unknown and known emails take
# comparable time (account-enumeration resistance).
_DUMMY_HASH = _hasher.hash("screed-dummy-password-for-timing-equalisation")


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

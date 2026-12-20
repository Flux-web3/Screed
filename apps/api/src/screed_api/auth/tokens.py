"""Opaque bearer and one-time tokens.

Tokens are 256-bit values from ``secrets`` with a short type prefix (useful
for secret scanners and support). Only the SHA-256 digest is stored: the
tokens are high-entropy, so a fast digest is appropriate (unlike passwords)
and lookups stay indexable.
"""

from __future__ import annotations

import hashlib
import secrets

SESSION_PREFIX = "scr_s_"
ONE_TIME_PREFIX = "scr_t_"
MAX_TOKEN_LENGTH = 128


def new_token(prefix: str) -> tuple[str, str]:
    """Return ``(plaintext, digest)``. The plaintext is shown to its owner once."""
    token = prefix + secrets.token_urlsafe(32)
    return token, digest(token)


def digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def plausible(token: str | None, prefix: str) -> bool:
    """Cheap shape check before touching the database."""
    return bool(token) and len(token) <= MAX_TOKEN_LENGTH and token.startswith(prefix)

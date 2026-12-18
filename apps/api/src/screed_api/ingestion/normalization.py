"""Deterministic normalization helpers: URLs, company names, text and fingerprints."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

MAX_URL_LENGTH = 2048

# Query parameters that only carry marketing/click attribution. They never
# identify a job, so removing them lets the same listing URL compare equal.
_TRACKING_PARAMS = frozenset(
    {"gclid", "fbclid", "msclkid", "dclid", "mc_cid", "mc_eid", "_hsenc", "_hsmi", "yclid"}
)
_TRACKING_PREFIXES = ("utm_",)
_DEFAULT_PORTS = {"http": 80, "https": 443}
_WHITESPACE = re.compile(r"\s+")
_COMPANY_PUNCTUATION = re.compile(r"[^\w&+ ]+", re.UNICODE)


def clean_text(value: str | None) -> str | None:
    """Collapse whitespace in single-line text; empty strings become ``None``."""
    if value is None:
        return None
    text = _WHITESPACE.sub(" ", unicodedata.normalize("NFKC", value)).strip()
    return text or None


def canonicalize_url(url: str) -> str:
    """Return a canonical absolute http(s) URL used for deduplication.

    Lower-cases scheme and host, drops default ports, fragments, credentials and
    tracking parameters, sorts the remaining query parameters and removes a
    trailing slash from non-root paths. Path case is preserved because many
    servers treat paths case-sensitively.
    """
    if not isinstance(url, str):
        raise ValueError("URL must be a string")
    raw = url.strip()
    if not raw or len(raw) > MAX_URL_LENGTH:
        raise ValueError("URL must be 1-2048 characters")
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError as exc:
        raise ValueError(f"invalid URL: {exc}") from None
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS:
        raise ValueError("URL scheme must be http or https")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host or any(ch.isspace() for ch in host):
        raise ValueError("URL must include a valid host")
    netloc = host if port in (None, _DEFAULT_PORTS[scheme]) else f"{host}:{port}"
    path = parts.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/") or "/"
    query_pairs = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key.lower() not in _TRACKING_PARAMS and not key.lower().startswith(_TRACKING_PREFIXES)
    ]
    query = urlencode(sorted(query_pairs), doseq=True)
    canonical = urlunsplit((scheme, netloc, path, query, ""))
    if len(canonical) > MAX_URL_LENGTH:
        raise ValueError("URL must be 1-2048 characters")
    return canonical


def normalize_company_name(name: str) -> str | None:
    """Conservative company identity key.

    Case, Unicode form, punctuation and whitespace are normalized. Legal
    suffixes (Ltd, Inc, GmbH...) are deliberately *kept*: "Acme Ltd" and
    "Acme Inc" may be unrelated employers, and an incorrect merge is worse
    than a duplicate company row.
    """
    text = unicodedata.normalize("NFKC", name).casefold()
    text = _COMPANY_PUNCTUATION.sub(" ", text)
    text = _WHITESPACE.sub(" ", text).strip()
    return text[:240] or None


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def content_fingerprint(fields: dict[str, Any]) -> str:
    """Stable SHA-256 of normalized content, used to detect material changes."""
    encoded = json.dumps(
        fields, sort_keys=True, separators=(",", ":"), default=_json_default, ensure_ascii=False
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

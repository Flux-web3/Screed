"""Bounded JSON/XML-over-HTTP helper for live connectors.

Maps transport and HTTP failures onto :class:`ConnectorError` codes so the
shared retry policy can decide what to retry. Error messages never include
query strings, because provider credentials are often passed there.
"""

from __future__ import annotations

import json
import re
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.entities import name2codepoint
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from xml.etree import ElementTree

import httpx

from screed_api.ingestion.contracts import ConnectorError

USER_AGENT = "SCREED-ingestion/0.2"
#: A CDATA section (left alone), or an ``&`` that starts no XML entity.
_CDATA_OR_AMPERSAND = re.compile(
    rb"<!\[CDATA\[.*?\]\]>|&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", re.DOTALL
)
#: A CDATA section (left alone), or an entity by name, such as ``&mdash;``.
_CDATA_OR_NAME = re.compile(rb"<!\[CDATA\[.*?\]\]>|&([A-Za-z][A-Za-z0-9]*);", re.DOTALL)
_XML_NAMES = frozenset({"amp", "lt", "gt", "quot", "apos"})


def _html_entity_as_number(match: re.Match[bytes]) -> bytes:
    """HTML names many characters that XML does not know. Without this, one ``&mdash;``
    in one advert makes the whole feed unreadable. An unknown name stays an error."""
    name = (match[1] or b"").decode("ascii")
    if name in _XML_NAMES or name not in name2codepoint:
        return match[0]
    return b"&#%d;" % name2codepoint[name]


def redact_url(url: str) -> str:
    """Drop query string, fragment and credentials from a URL for logs/errors."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    return urlunsplit((parts.scheme, host, parts.path, "", ""))


def parse_retry_after(value: str | None, now: datetime | None = None) -> float | None:
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        moment = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    delta = (moment - (now or datetime.now(UTC))).total_seconds()
    return max(0.0, delta)


def requested_wait(value: str, now: datetime) -> float | None:
    """Seconds a ``Retry-After`` value asks for; ``None`` when it cannot be read.

    Of a repeated header (joined with commas) the longest wait counts."""
    parts = [part.strip() for part in value.split(",")]
    if all(part.isascii() and part.isdigit() for part in parts):
        return max(float(part) for part in parts)
    if any(character.isdigit() and not character.isascii() for character in value):
        return None
    return parse_retry_after(value, now)


class HttpJsonClient:
    def __init__(
        self,
        *,
        timeout_seconds: float = 20.0,
        max_response_bytes: int = 10_000_000,
        max_download_seconds: float = 120.0,
        transport: httpx.BaseTransport | None = None,
        headers: dict[str, str] | None = None,
        allowed_hosts: frozenset[str] | None = None,
    ) -> None:
        """``allowed_hosts`` restricts every request, including redirects, to the
        provider's documented API hosts (SSRF protection). Live connectors should
        always set it."""
        self.max_response_bytes = max_response_bytes
        # ``timeout_seconds`` is per read: a server that sends a byte now and then never
        # reaches it.
        self.max_download_seconds = max_download_seconds
        self.allowed_hosts = (
            frozenset(host.lower() for host in allowed_hosts) if allowed_hosts else None
        )
        self._client = httpx.Client(
            timeout=httpx.Timeout(timeout_seconds, connect=min(timeout_seconds, 10.0)),
            transport=transport,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})},
            follow_redirects=True,
            max_redirects=5,
            event_hooks={"request": [self._check_host]},
        )

    def _check_host(self, request: httpx.Request) -> None:
        host = (request.url.host or "").lower()
        if request.url.scheme != "https" and self.allowed_hosts is not None:
            raise ConnectorError("host_not_allowed", "only https is allowed", retryable=False)
        if self.allowed_hosts is not None and host not in self.allowed_hosts:
            raise ConnectorError(
                "host_not_allowed", f"request to {host!r} is not allowed", retryable=False
            )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> HttpJsonClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def get_json(self, url: str, params: dict[str, Any] | None = None) -> Any:
        try:
            return json.loads(self._get(url, params))
        except ValueError:
            raise ConnectorError(
                "invalid_response", f"{redact_url(url)} returned invalid JSON", retryable=False
            ) from None

    def get_xml(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        *,
        repair_ampersands: bool = False,
        accept: str = "application/rss+xml, application/xml, text/xml",
    ) -> ElementTree.Element:
        """Parsed RSS/XML. Documents that declare a DTD are refused, so no entity
        can be defined (expansion attacks) and nothing external is loaded.
        ``repair_ampersands`` accepts a feed that writes a bare ``&`` in its URLs."""
        body = self._get(url, params, accept=accept)
        try:
            if b"<!DOCTYPE" in body or b"<!ENTITY" in body or b"\x00" in body:
                raise ValueError("DTDs are not accepted")
            body = _CDATA_OR_NAME.sub(_html_entity_as_number, body)
            if repair_ampersands:
                body = _CDATA_OR_AMPERSAND.sub(
                    lambda m: b"&amp;" if m.group() == b"&" else m.group(), body
                )
            return ElementTree.fromstring(body)
        except (ValueError, ElementTree.ParseError):
            raise ConnectorError(
                "invalid_response", f"{redact_url(url)} returned invalid XML", retryable=False
            ) from None

    def get_text(self, url: str, params: dict[str, Any] | None = None) -> str:
        """An HTML page, for a publisher whose listings exist in no other form."""
        return self._get(url, params, accept="text/html").decode("utf-8", errors="replace")

    def _get(self, url: str, params: dict[str, Any] | None, accept: str | None = None) -> bytes:
        safe_url = redact_url(url)
        headers = {"Accept": accept} if accept else None
        try:
            with self._client.stream("GET", url, params=params, headers=headers) as response:
                self._raise_for_status(response, safe_url)
                declared = response.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > self.max_response_bytes:
                    raise ConnectorError(
                        "response_too_large", f"{safe_url} exceeds size limit", retryable=False
                    )
                body = bytearray()
                deadline = time.monotonic() + self.max_download_seconds
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > self.max_response_bytes:
                        raise ConnectorError(
                            "response_too_large", f"{safe_url} exceeds size limit", retryable=False
                        )
                    if time.monotonic() > deadline:
                        raise ConnectorError(
                            "timeout", f"{safe_url} took too long to download", retryable=True
                        )
        except httpx.TimeoutException:
            raise ConnectorError(
                "timeout", f"timed out fetching {safe_url}", retryable=True
            ) from None
        except httpx.TransportError as error:
            raise ConnectorError(
                "network_error", f"{type(error).__name__} fetching {safe_url}", retryable=True
            ) from None
        return bytes(body)

    @staticmethod
    def _asked_seconds(asked: str | None) -> float | None:
        """``parse_retry_after``, whose failure must not hide that a wait was asked for."""
        try:
            return parse_retry_after(asked)
        except ValueError as error:
            raise ConnectorError(
                "connector_bug",
                f"unexpected {type(error).__name__} in connector",
                retryable=False,
                retry_after=asked,
            ) from error

    @staticmethod
    def _raise_for_status(response: httpx.Response, safe_url: str) -> None:
        status = response.status_code
        if status < 400:
            return
        asked = response.headers.get("retry-after")
        if status == 429:
            raise ConnectorError(
                "rate_limited",
                f"{safe_url} returned 429",
                retryable=True,
                retry_after_seconds=HttpJsonClient._asked_seconds(asked),
                retry_after=asked,
            )
        if status in (401, 403):
            raise ConnectorError(
                "unauthorized", f"{safe_url} returned {status}", retryable=False, retry_after=asked
            )
        if status == 404:
            raise ConnectorError(
                "not_found", f"{safe_url} returned 404", retryable=False, retry_after=asked
            )
        if status in (408, 425) or status >= 500:
            raise ConnectorError(
                "upstream_unavailable",
                f"{safe_url} returned {status}",
                retryable=True,
                retry_after_seconds=HttpJsonClient._asked_seconds(asked),
                retry_after=asked,
            )
        raise ConnectorError(
            "http_error", f"{safe_url} returned {status}", retryable=False, retry_after=asked
        )

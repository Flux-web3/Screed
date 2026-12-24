"""Shared helpers for live connectors.

Every helper maps an explicit source value or returns ``None``: nothing here
guesses a fact the source did not state.
"""

from __future__ import annotations

import dataclasses
import html
import re
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any
from xml.etree import ElementTree

import httpx

from screed_api import geo
from screed_api.config import Settings
from screed_api.ingestion.approvals import authorization_for
from screed_api.ingestion.contracts import (
    CandidateRejected,
    ConnectorDescriptor,
    ConnectorError,
    RawListing,
    RejectionReason,
    SourceConnector,
    WorkMode,
)
from screed_api.ingestion.http import HttpJsonClient

ClientFactory = Callable[[], HttpJsonClient]
Registration = tuple[ConnectorDescriptor, Callable[[], SourceConnector]]

_BLOCK_TAGS = frozenset(
    {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section"}
)
_SKIP_TAGS = frozenset({"script", "style", "noscript", "template"})
_SPACES = re.compile(r"[ \t\r\f\v]+")
_BLANK_LINES = re.compile(r"\n\s*\n+")


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif tag == "li":
            self.parts.append("\n• ")
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK_TAGS and tag != "li":
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def html_to_text(value: Any, *, unescape_first: bool = False) -> str | None:
    """Plain text from source HTML (scripts/styles dropped, block structure kept).

    ``unescape_first`` handles providers that HTML-escape their HTML (Greenhouse).
    The result is stored and rendered as text, never as HTML.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    source = html.unescape(value) if unescape_first else value
    parser = _TextExtractor()
    parser.feed(source)
    parser.close()
    lines = [_SPACES.sub(" ", line).strip() for line in "".join(parser.parts).split("\n")]
    text = _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()
    return text[:100_000] or None


_EMAIL = re.compile(
    r"[\w.+-]+(?:@|\s?[(\[](?:at|snabel-?a)[)\]]\s?)[\w-]+(?:\.[\w-]+)+", re.IGNORECASE
)
#: Swedish and international numbers as adverts write them: a leading 0 or +,
#: then 7-13 more digits on the same line.
_PHONE = re.compile(
    r"(?<![\w/-])(?<!\d[.,:])(?:\+\d|00?[1-9])(?:[^\S\n]?[-–/()]?[^\S\n]?\d){6,12}(?!\d)"
)
CONTACT_REMOVED = "[contact details: see the original posting]"


def without_contacts(text: str | None, *, note: str, phones: bool = False) -> str | None:
    """Remove the e-mail addresses (and phone numbers) people wrote into an advert.

    They are personal data SCREED has no use for; applicants find them on the
    original posting. Runs before anything is stored.
    """
    if not text:
        return text
    text = _EMAIL.sub(note, text)
    return _PHONE.sub(note, text) if phones else text


def advert_text(*parts: Any) -> str | None:
    """An advert's HTML parts as one text, without the contact details in it."""
    text = "\n\n".join(filter(None, map(html_to_text, parts)))
    return without_contacts(text, note=CONTACT_REMOVED, phones=True) or None


def single_line(value: Any, limit: int = 300) -> str | None:
    text = html_to_text(value)
    if text is None:
        return None
    return " ".join(text.split())[:limit] or None


_REMOTE = re.compile(r"\bremote\b", re.IGNORECASE)
_HYBRID = re.compile(r"\bhybrid\b", re.IGNORECASE)


def work_mode_from_label(label: str | None) -> WorkMode | None:
    """Work mode only when a location label says so explicitly.

    "Remote" or "Hybrid" as a whole word in the provider's own location label is
    the employer's statement; anything else (a city name) stays unknown rather
    than being assumed on-site.
    """
    if not label:
        return None
    if _HYBRID.search(label):
        return WorkMode.HYBRID
    if _REMOTE.search(label):
        return WorkMode.REMOTE
    return None


_EMPLOYMENT = {
    "full-time": "full_time",
    "full time": "full_time",
    "fulltime": "full_time",
    "full_time": "full_time",
    "permanent full-time": "full_time",
    "part-time": "part_time",
    "part time": "part_time",
    "part_time": "part_time",
    "parttime": "part_time",
    "contract": "contract",
    "contractor": "contract",
    "fixed-term contract": "contract",
    "temporary": "temporary",
    "temp": "temporary",
    "internship": "internship",
    "intern": "internship",
    "freelance": "freelance",
    "freelancer": "freelance",
}


def employment_type(label: Any) -> str | None:
    """Map a provider's employment label; unknown labels stay unmapped."""
    if not isinstance(label, str):
        return None
    return _EMPLOYMENT.get(" ".join(label.casefold().split()))


def parse_timestamp(value: Any, *, field_name: str) -> datetime | None:
    """ISO-8601 with an explicit offset (naive timestamps are rejected)."""
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise CandidateRejected(RejectionReason.INVALID_DATE, f"{field_name} is not a string")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise CandidateRejected(
            RejectionReason.INVALID_DATE, f"{field_name} is not ISO-8601"
        ) from None
    if moment.tzinfo is None:
        raise CandidateRejected(RejectionReason.INVALID_DATE, f"{field_name} has no time zone")
    return moment.astimezone(UTC)


def amount(value: Any, *, field_name: str) -> Decimal | None:
    """A non-negative salary amount, or None when absent."""
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        raise CandidateRejected(RejectionReason.INVALID_SALARY, f"{field_name} is not a number")
    try:
        number = Decimal(str(value).replace(",", "").strip())
    except InvalidOperation:
        raise CandidateRejected(
            RejectionReason.INVALID_SALARY, f"{field_name} is not a number"
        ) from None
    if not number.is_finite() or number < 0:
        raise CandidateRejected(RejectionReason.INVALID_SALARY, f"{field_name} is invalid")
    if number == 0:
        return None  # providers use 0 for "not disclosed"
    return number.quantize(Decimal("0.01"))


def require_dict(payload: Any, what: str) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ConnectorError("invalid_response", f"{what} is not a JSON object", retryable=False)
    return payload


def require_list(value: Any, what: str) -> list[Any]:
    if not isinstance(value, list):
        raise ConnectorError("invalid_response", f"{what} is not a JSON array", retryable=False)
    return value


def default_client_factory(
    settings: Settings,
    allowed_hosts: frozenset[str],
    *,
    transport: httpx.BaseTransport | None = None,
) -> ClientFactory:
    def factory() -> HttpJsonClient:
        return HttpJsonClient(
            timeout_seconds=settings.ingestion_http_timeout_seconds,
            max_response_bytes=settings.ingestion_http_max_response_bytes,
            transport=transport,
            allowed_hosts=allowed_hosts,
        )

    return factory


def register(
    descriptor: ConnectorDescriptor,
    make: Callable[[ConnectorDescriptor], SourceConnector],
    *,
    credentials: bool = True,
) -> Registration:
    """Registry entry with the source's current authorization and whether the
    credentials it needs are configured."""
    current = dataclasses.replace(
        descriptor,
        authorization_status=authorization_for(descriptor.source_key),
        credentials_configured=credentials,
    )
    return current, lambda: make(current)


def provenance(**fields: str) -> dict[str, str]:
    """Field-level provenance: SCREED field → provider field it came from."""
    return dict(sorted(fields.items()))


def parse_http_date(value: Any, *, field_name: str) -> datetime | None:
    """RSS (RFC 822) date with an explicit offset."""
    if value in (None, ""):
        return None
    try:
        moment = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        raise CandidateRejected(
            RejectionReason.INVALID_DATE, f"{field_name} is not an RFC 822 date"
        ) from None
    if moment.tzinfo is None:
        raise CandidateRejected(RejectionReason.INVALID_DATE, f"{field_name} has no time zone")
    return moment.astimezone(UTC)


def text_id(value: Any) -> str | None:
    if isinstance(value, bool) or not isinstance(value, int | str):
        return None
    return str(value).strip()[:300] or None


def xml_items(root: ElementTree.Element, tag: str) -> list[dict[str, str]]:
    """Each ``tag`` element as ``{child tag: text}`` (first occurrence wins)."""
    items: list[dict[str, str]] = []
    for element in root.iter(tag):
        item: dict[str, str] = {}
        for child in element:
            if isinstance(child.tag, str) and child.text and child.tag not in item:
                item[child.tag] = child.text
        items.append(item)
    return items


def own_page(value: Any, host: str) -> str:
    """The listing's page on the board itself; anything else is refused."""
    url = value if isinstance(value, str) else ""
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL:
        parsed = httpx.URL("")
    if parsed.scheme != "https" or parsed.host.lower() != host:
        raise CandidateRejected(RejectionReason.INVALID_URL, f"not a page on {host}")
    return url


def single_country(eligibility: geo.Eligibility) -> str | None:
    """A single eligible country is also the job's country; lists are not."""
    if eligibility.scope == geo.COUNTRIES and len(eligibility.countries) == 1:
        return eligibility.countries[0]
    return None


def raw_listings(items: list[Any], id_field: str) -> list[RawListing]:
    """Records with their own ID; anything that is not a record is kept for the
    rejection log."""
    return [
        RawListing(payload=item, external_id=text_id(item.get(id_field)))
        if isinstance(item, dict)
        else RawListing(payload={"_invalid": repr(item)[:200]})
        for item in items
    ]

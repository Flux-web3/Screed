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


#: An advert's HTML beyond this is not read. The longest real advert has about 21,000
#: characters of text, and 100,000 are kept.
_MAX_SOURCE = 1_000_000
_MAX_TEXT = 100_000
_OPENING_TAG = re.compile(r"<(p|div|ul|ol|li|h[1-6]|strong|span)(?:\s[^<>]*)?>")


def html_to_text(value: Any, *, unescape_first: bool = False) -> str | None:
    """Plain text from source HTML (scripts/styles dropped, block structure kept).

    ``unescape_first`` handles providers that HTML-escape their HTML (Greenhouse).
    A feed that does so only in some adverts is recognised by the tags left over.
    The result is stored and rendered as text, never as HTML.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    if len(value) > _MAX_SOURCE:
        value = value[:_MAX_SOURCE]
        # Never end inside a tag: the rest of it would be read as text.
        value = value[: value.rfind("<")] if value.rfind("<") > value.rfind(">") else value
    text = _plain(html.unescape(value) if unescape_first else value)
    if _still_html(text):
        text = _plain(text)
    return text[:_MAX_TEXT] or None


def _still_html(text: str) -> bool:
    """Whether text that should have no tags holds a pair: the feed encoded its HTML twice.

    Each tag name is looked up once, so the time grows with the length of the text only.
    """
    seen: set[str] = set()
    for tag in _OPENING_TAG.finditer(text):
        name = tag.group(1)
        if name not in seen:
            if text.rfind(f"</{name}>") >= tag.end():
                return True
            seen.add(name)  # a later one of the same name has no end either
    return False


def _plain(source: str) -> str:
    parser = _TextExtractor()
    parser.feed(source)
    parser.close()
    lines = [_SPACES.sub(" ", line).strip() for line in "".join(parser.parts).split("\n")]
    return _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()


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


#: Employers' words for working from home, in the location's own label.
_AT_HOME = re.compile(
    r"\bremote(?:\s+locations?)?\b|\bhome[ -]based\b|^\s*distributed\s*$", re.IGNORECASE
)


def open_area(label: str) -> geo.Eligibility:
    """The area a remote job's label names, without the words for working from home:
    "Remote, EMEA", "Remote in USA", "Global"."""
    rest = _AT_HOME.sub(" ", label).replace("(", " ").replace(")", " ").strip(" ,:.-–—")
    rest = re.sub(r"^in\s+", "", rest, flags=re.IGNORECASE)
    if rest.casefold() in ("global", "worldwide", "anywhere"):
        return geo.Eligibility(geo.WORLDWIDE)
    if rest.casefold() in ("americas", "amer"):
        return geo.Eligibility(geo.REGIONS, (), ("latam", "north_america"))
    names = [n.strip() for n in re.split(r",|\band\b", rest) if n.strip()]
    found = geo.country_list(names)
    if found.scope == geo.UNSPECIFIED:
        found = geo.parse_label(rest)
    if found.scope == geo.UNSPECIFIED and (country := geo.country_of_place(rest)):
        found = geo.Eligibility(geo.COUNTRIES, (country,))
    return found


def any_of(areas: list[geo.Eligibility]) -> geo.Eligibility:
    """Open to all of ``areas``. One that is not understood leaves the whole unspecified:
    a partial reading could wrongly exclude someone the employer meant to include."""
    scopes = {area.scope for area in areas}
    if geo.WORLDWIDE in scopes:
        return geo.Eligibility(geo.WORLDWIDE)
    if not areas or geo.UNSPECIFIED in scopes:
        return geo.Eligibility(geo.UNSPECIFIED)
    countries = tuple(sorted({c for area in areas for c in area.countries}))
    regions = tuple(sorted({r for area in areas for r in area.regions}))
    return geo.Eligibility(geo.REGIONS if regions else geo.COUNTRIES, countries, regions)


def who_may_apply(label: str) -> geo.Eligibility | None:
    """Who a label is open to: "Home based - EMEA", "Remote Sweden; Berlin", "Canada (Remote)".

    ``None`` when no part says remote. Office parts beside a remote one add nothing."""
    homes = [part for part in label.split(";") if _AT_HOME.search(part)]
    return any_of([open_area(home) for home in homes]) if homes else None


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

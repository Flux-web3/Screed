"""Read a vacancy a user pasted, uploaded or linked to, and propose its details.

Nothing is fetched: a link is only parsed, and never opened by SCREED. Each proposal
says how sure the rule is and which words it read, and the user reviews all of them.
What the text does not say stays empty; an ambiguous date or currency is not guessed.
Skills, requirements, work mode and employment type come from the same rules that read
the catalogue's own listings (``intelligence.enrichment``).
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any
from urllib.parse import unquote, urlsplit

from screed_api.captures import checks
from screed_api.ingestion.normalization import canonicalize_url
from screed_api.intelligence import taxonomy
from screed_api.intelligence.enrichment import EnrichmentInput, description_to_text, enrich

VERSION = "capture-2"
MAX_TEXT_CHARS = 60_000
MAX_ITEMS = 20
MAX_SKILLS = 30

# How sure a rule is. A label ("Location: Lagos") is read as written; the rest is a reading.
LABELLED = 0.9
NEXT_LINE = 0.75
IN_SENTENCE = 0.7
PATTERN = 0.6
GUESS = 0.4
POST_LINK = 0.3


@dataclass
class Reading:
    #: field -> {"value", "confidence", "rule", "excerpt"}
    proposals: dict[str, dict[str, Any]] = field(default_factory=dict)

    def add(self, name: str, value: Any, confidence: float, rule: str, excerpt: str = "") -> None:
        """Keep the surest reading of each field; the first one wins a tie."""
        if value in (None, "", []):
            return
        current = self.proposals.get(name)
        if current is None or confidence > current["confidence"]:
            self.proposals[name] = {
                "value": value,
                "confidence": confidence,
                "rule": rule,
                "excerpt": excerpt.strip()[:160],
            }

    def value(self, name: str) -> Any:
        return self.proposals.get(name, {}).get("value")


# --- links -----------------------------------------------------------------------------------

#: Where a link leads, by host. Used as the name of the source only.
SITES = {
    "linkedin.com": "LinkedIn",
    "indeed.com": "Indeed",
    "glassdoor.com": "Glassdoor",
    "jobberman.com": "Jobberman",
    "myjobmag.com": "MyJobMag",
    "brightermonday.co.ke": "BrighterMonday",
    "careers24.com": "Careers24",
    "pnet.co.za": "PNet",
    "jobicy.com": "Jobicy",
    "himalayas.app": "Himalayas",
    "remoteok.com": "Remote OK",
    "weworkremotely.com": "We Work Remotely",
    "wellfound.com": "Wellfound",
    "stepstone.de": "StepStone",
    "xing.com": "XING",
    "reed.co.uk": "Reed",
    "totaljobs.com": "Totaljobs",
    "greenhouse.io": "Greenhouse",
    "lever.co": "Lever",
    "ashbyhq.com": "Ashby",
    "workable.com": "Workable",
    "smartrecruiters.com": "SmartRecruiters",
}
#: Hosted career pages that name the employer in the first part of the path.
_EMPLOYER_IN_PATH = ("greenhouse.io", "lever.co", "ashbyhq.com", "smartrecruiters.com")
_HOST = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$")
_BARE_HOST = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+(/|$)", re.I)


class LinkError(ValueError):
    """The link cannot be used. The message is shown to the user."""


def check_link(raw: str) -> str:
    """The link as given, if it is a web address someone could open in public."""
    link = raw.strip()
    if "://" not in link and _BARE_HOST.match(link):
        link = f"https://{link}"
    if re.search(r"[\s<>\"\\\x00-\x1f\x7f]", link):
        raise LinkError("This is not a valid link. Copy the whole address, starting with https://")
    try:
        canonicalize_url(link)
        parts = urlsplit(link)
        host = (parts.hostname or "").rstrip(".").encode("idna").decode()
    except (ValueError, UnicodeError):
        raise LinkError(
            "This is not a valid link. Copy the whole address, starting with https://"
        ) from None
    if parts.username is not None or parts.password is not None:
        raise LinkError("This link contains a sign-in name or password. Remove it and try again.")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if _HOST.match(host):
            return link
    raise LinkError("This link does not lead to a public website.")


def same_link(one: str | None, other: str | None) -> bool:
    """Whether two links lead to the same page, tracking parameters aside."""
    if not one or not other:
        return False
    try:
        return canonicalize_url(one) == canonicalize_url(other)
    except ValueError:
        return False


def _site(host: str) -> str | None:
    host = host.removeprefix("www.")
    return next((s for s in SITES if host == s or host.endswith(f".{s}")), None)


def _words(slug: str) -> str:
    text = re.sub(r"[-_+]+", " ", unquote(slug)).strip()
    return text[:1].upper() + text[1:]


def read_link(link: str, into: Reading) -> None:
    parts = urlsplit(link)
    host = (parts.hostname or "").lower()
    site = _site(host)
    post = checks.community(link)
    # A post says where to apply; it is rarely the place to apply. A link to an employer
    # or a job board in its text is preferred.
    into.add("application_url", link, POST_LINK if post else 1.0, "link_given")
    name = post or (SITES[site] if site else host.removeprefix("www."))
    into.add("source", name, LABELLED, "link_host", host)
    segments = [s for s in parts.path.split("/") if s]
    if site in _EMPLOYER_IN_PATH and len(segments) >= 2 and not segments[0].isdigit():
        into.add("company_name", _words(segments[0]), GUESS, "link_path", segments[0])
    if site == "linkedin.com" and segments[:2] == ["jobs", "view"] and len(segments) > 2:
        found = re.match(r"(.+)-at-(.+?)-\d{6,}$", segments[2])
        if found:
            into.add("job_title", _words(found[1]), GUESS, "link_path", segments[2])
            into.add("company_name", _words(found[2]), GUESS, "link_path", segments[2])


# --- pay -------------------------------------------------------------------------------------

_SYMBOLS = {"€": "EUR", "£": "GBP", "₦": "NGN", "₹": "INR", "us$": "USD", "ca$": "CAD"}
_CODES = (
    "USD EUR GBP NGN KES GHS ZAR EGP MAD XOF XAF UGX TZS RWF ETB CAD AUD NZD CHF SEK NOK DKK "
    "PLN CZK INR SGD AED SAR BRL MXN JPY"
).split()
_AMOUNT = r"(\d{1,3}(?:[.,\u00a0 ]\d{3})+|\d+(?:[.,]\d{1,2})?)\s*([km]\b)?"
_CURRENCY = rf"(?:US\$|CA\$|[€£₦₹$]|\b(?:{'|'.join(_CODES)})\b)"
_MONEY = re.compile(
    rf"({_CURRENCY})?\s*{_AMOUNT}\s*({_CURRENCY})?"
    rf"(?:\s*(?:-|–|—|to|bis|and)\s*({_CURRENCY})?\s*{_AMOUNT}\s*({_CURRENCY})?)?",
    re.I,
)
_PERIODS = (
    (
        "year",
        re.compile(
            r"\b(per|a|each)\s+(year|annum)\b|\bp\.?\s?a\b|/\s?(yr|year)|\b(yearly|annual(ly)?)\b",
            re.I,
        ),
    ),
    ("month", re.compile(r"\b(per|a|each)\s+month\b|/\s?(mo|month)\b|\bmonthly\b", re.I)),
    ("week", re.compile(r"\b(per|a|each)\s+week\b|/\s?(wk|week)\b|\bweekly\b", re.I)),
    ("day", re.compile(r"\b(per|a|each)\s+day\b|/\s?day\b|\bdaily\b", re.I)),
    ("hour", re.compile(r"\b(per|an|each)\s+hour\b|/\s?(hr|hour|h)\b|\bhourly\b", re.I)),
)
_PAY_WORDS = re.compile(r"\b(salary|compensation|remuneration|pay|gross|net|stipend|wage)\b", re.I)


def _amount(digits: str, scale: str | None) -> Decimal:
    if re.fullmatch(r"\d{1,3}(?:[.,\u00a0 ]\d{3})+", digits) and not scale:
        value = Decimal(re.sub(r"\D", "", digits))
    else:
        value = Decimal(digits.replace(",", ".").replace(" ", "").replace("\u00a0", ""))
    return value * {"k": 1000, "m": 1_000_000}.get((scale or "").lower(), 1)


def _currency(*found: str | None) -> str | None:
    """A lone "$" is several currencies, so it names none."""
    for raw in found:
        if raw and raw.strip() != "$":
            key = raw.strip().lower()
            return _SYMBOLS.get(key, key.upper())
    return None


def read_pay(text: str) -> dict[str, Any] | None:
    """The parts of a pay statement that are unambiguous, or None if it states no amount."""
    for m in _MONEY.finditer(text):
        before, low, low_scale, after, before2, high, high_scale, after2 = m.groups()
        currency = before or after or before2 or after2
        if not (currency or low_scale or len(re.sub(r"\D", "", low)) >= 4):
            continue
        try:
            # "60-80k" means 60k to 80k.
            top = _amount(high, high_scale) if high else None
            bottom = _amount(low, low_scale)
            if top is not None and high_scale and not low_scale and bottom < 1000:
                bottom = _amount(low, high_scale)
        except ArithmeticError:
            continue
        if top is not None and top < bottom or max(bottom, top or bottom) >= Decimal(10) ** 12:
            continue
        period = next((name for name, pattern in _PERIODS if pattern.search(text)), None)
        up_to = re.search(r"\b(up to|max(imum)?)\W*$", text[: m.start()], re.I)
        return {
            "salary_min": None if up_to and top is None else str(bottom),
            "salary_max": str(top) if top is not None else (str(bottom) if up_to else None),
            "salary_currency": _currency(before, after, before2, after2),
            "salary_period": period,
        }
    return None


# --- dates -----------------------------------------------------------------------------------

_MONTHS = {
    name: number
    for number, names in enumerate(
        (
            "january jan januar",
            "february feb februar",
            "march mar märz",
            "april apr",
            "may mai",
            "june jun juni",
            "july jul juli",
            "august aug",
            "september sep sept",
            "october oct oktober",
            "november nov",
            "december dec dezember",
        ),
        start=1,
    )
    for name in names.split()
}
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATES = (
    re.compile(r"\b(?P<y>20\d\d)-(?P<m>\d\d)-(?P<d>\d\d)\b"),
    re.compile(
        rf"\b(?P<d>\d{{1,2}})(?:st|nd|rd|th|\.)?\s+(?:of\s+)?(?P<n>{_MONTH})\.?,?\s+(?P<y>20\d\d)\b",
        re.I,
    ),
    re.compile(
        rf"\b(?P<n>{_MONTH})\.?\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<y>20\d\d)\b", re.I
    ),
    re.compile(r"\b(?P<a>\d{1,2})[./](?P<b>\d{1,2})[./](?P<y>20\d\d)\b"),
)


def read_date(text: str) -> date | None:
    """A full date. One without a year, or 03/04/2027 that could be two days, is not read."""
    for pattern in _DATES:
        m = pattern.search(text)
        if m is None:
            continue
        parts = m.groupdict()
        if "a" in parts:
            a, b = int(parts["a"]), int(parts["b"])
            if a <= 12 and b <= 12 and a != b and "." not in m[0]:
                return None
            day, month = (a, b) if b <= 12 else (b, a)
        else:
            day = int(parts["d"])
            month = int(parts["m"]) if parts.get("m") else _MONTHS[parts["n"].lower()]
        try:
            return date(int(parts["y"]), month, day)
        except ValueError:
            return None
    return None


# --- text ------------------------------------------------------------------------------------

_LABELS = {
    "job_title": "job title|position title|position|role|vacancy|job|title",
    "company_name": "company name|company|employer|organi[sz]ation|hiring company|about the company",
    "location": "job location|work location|location|duty station|based in|office location",
    "work_mode": "work mode|workplace type|workplace|work arrangement|working model|remote policy",
    "employment_type": "employment type|job type|contract type|type of employment|engagement",
    "salary": "salary range|pay range|gross salary|salary|compensation|remuneration|pay|stipend",
    "deadline_on": "application deadline|closing date|deadline|applications? close[sd]?(?: on)?|"
    "apply by|apply before|last day to apply",
}
_LABEL = {
    name: re.compile(
        rf"^\W{{0,4}}(?:{words})\W{{0,3}}?\s*[:–—][\s*_]{{0,4}}(?P<value>[^\s*_].*)$", re.I
    )
    for name, words in _LABELS.items()
}
_ALONE = {
    name: re.compile(rf"^\W{{0,4}}(?:{words})\s*[:?]?\W{{0,3}}$", re.I)
    for name, words in _LABELS.items()
}
_ANY_LABEL = tuple(_ALONE.values()) + tuple(p for _, p in taxonomy.SECTION_HEADERS)
_WORK_MODES = (
    ("hybrid", re.compile(r"\bhybrid\b", re.I)),
    ("on_site", re.compile(r"\b(on[- ]?site|in[- ]office|in[- ]person|office[- ]based)\b", re.I)),
    ("remote", re.compile(r"\b(fully\s+)?remote\b|\bwork from home\b", re.I)),
)
_DEADLINE = re.compile(
    r"\b(deadline|clos(?:es|ing)|apply (?:by|before|no later than|until)|applications? "
    r"(?:must|should|will|are|close)[^.]{0,40}?(?:by|before|until|on))\b[^.\n]{0,40}",
    re.I,
)
_HIRING = re.compile(
    r"(?:^|[.!]\s+)(?:At\s+)?(?P<company>[A-Z][\w&.'’-]*(?:\s+[A-Z0-9&][\w&.'’-]*){0,5})\s+is\s+"
    r"(?:currently\s+|now\s+)?(?:hiring|looking\s+for|seeking|recruiting)\s+(?:for\s+)?"
    r"(?:an?|the|our\s+next)\s+(?P<title>[A-Z][^.,;:!\n]{2,80}?)"
    r"(?=\s+(?:to|who|with|in|for|based|at|on|that)\b|[.,;:!]|$)"
)
_WE_NEED = re.compile(
    r"\b[Ww]e(?:\s+are|['’]re)\s+(?:currently\s+|now\s+)?(?:hiring|looking\s+for|seeking|recruiting)\s+"
    r"(?:an?|our\s+next)\s+(?P<title>[A-Z][^.,;:!\n]{2,80}?)"
    r"(?=\s+(?:to|who|with|in|for|based|at|on|that)\b|[.,;:!]|$)"
)
_AT = re.compile(
    r"^(?P<title>[^.!?:]{3,100}?)\s+(?:at|@|bei)\s+(?P<company>[A-Z0-9][^.!?:,|]{1,80})$"
)
_ABOUT = re.compile(r"^\W{0,4}About\s+(?P<company>[A-Z0-9][\w&.'’ -]{1,60}?)\W{0,3}$")
_NOT_A_COMPANY = re.compile(
    r"^(we|our\b.*|the\b.*|this\b.*|us|you|it|he|she|they|role|job|position|team|company)$", re.I
)
_URL = re.compile(r"https?://[^\s<>\"')\]]+", re.I)


def clean(text: str) -> str:
    text = description_to_text(text) if re.search(r"<\s*(p|br|li|div|h\d)\b", text, re.I) else text
    text = re.sub(
        r"[\x00-\x08\x0b-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060\ufeff]",
        "",
        text.replace("\r", "\n"),
    )
    return re.sub(r"\n{3,}", "\n\n", text).strip()[:MAX_TEXT_CHARS]


def _label_values(lines: list[str]) -> Iterator[tuple[str, str, float, str]]:
    """(field, value, confidence, the words read) for "Label: value" and a label on its own."""
    for i, line in enumerate(lines):
        for name, pattern in _LABEL.items():
            if len(line) <= 240 and (m := pattern.match(line)):
                yield name, m["value"].strip(" *_"), LABELLED, line
                break
        else:
            following = lines[i + 1] if i + 1 < len(lines) else ""
            if not following or any(p.match(following) for p in _ANY_LABEL):
                continue
            for name, pattern in _ALONE.items():
                # "Role" or "About the company" above a paragraph is a heading, not a label.
                if len(following) <= 120 and not following.endswith(".") and pattern.match(line):
                    yield name, following.strip(" *_"), NEXT_LINE, f"{line} {following}"
                    break


def _add_label(name: str, value: str, confidence: float, excerpt: str, into: Reading) -> None:
    rule = "label" if confidence == LABELLED else "label_line_above"
    if name == "salary":
        _add_pay(value, confidence, rule, excerpt, into)
    elif name == "deadline_on":
        found = read_date(value)
        into.add(name, found.isoformat() if found else None, confidence, rule, excerpt)
    elif name == "work_mode":
        mode = next((mode for mode, pattern in _WORK_MODES if pattern.search(value)), None)
        into.add(name, mode, confidence, rule, excerpt)
    elif name == "employment_type":
        known = taxonomy.normalize_alias(value, taxonomy.EMPLOYMENT_TYPE_ALIASES)
        if known is None:
            first = re.split(r"[,/(|·]", value)[0]
            known = taxonomy.normalize_alias(first, taxonomy.EMPLOYMENT_TYPE_ALIASES)
        into.add(name, known, confidence, rule, excerpt)
    else:
        limit = {"job_title": 300, "company_name": 200, "location": 200}[name]
        if len(value) <= min(limit, 160):
            into.add(name, value, confidence, rule, excerpt)


def _add_pay(text: str, confidence: float, rule: str, excerpt: str, into: Reading) -> None:
    pay = read_pay(text)
    if pay is None or "salary_text" in into.proposals:
        return  # one statement only: parts of two would make a third that nobody wrote
    into.add("salary_text", text.strip()[:200], confidence, rule, excerpt)
    for name, value in pay.items():
        into.add(name, value, confidence, rule, excerpt)


def read_text(text: str, into: Reading) -> None:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for name, value, confidence, excerpt in _label_values(lines):
        _add_label(name, value, confidence, excerpt, into)

    for line in lines[:12]:
        if m := _HIRING.search(line):
            if not _NOT_A_COMPANY.match(m["company"]):
                into.add("company_name", m["company"], PATTERN, "company_is_hiring", line)
            into.add("job_title", m["title"], PATTERN, "company_is_hiring", line)
            break
        if m := _WE_NEED.search(line):
            into.add("job_title", m["title"], PATTERN, "we_are_hiring", line)
            break
    if lines:
        first = re.sub(r"^\W+|\s*\W+$", "", lines[0]) if ":" not in lines[0] else ""
        if (m := _AT.match(first)) and not _NOT_A_COMPANY.match(m["company"]):
            into.add("job_title", m["title"], PATTERN, "title_at_company", first)
            into.add("company_name", m["company"], PATTERN, "title_at_company", first)
        elif 3 <= len(first) <= 100 and not re.search(r"https?://|[.!?](\s|$)", lines[0]):
            if not first.lower().startswith("about ") and not any(
                p.match(first) for p in _ANY_LABEL
            ):
                into.add("job_title", first, GUESS, "first_line", first)
    for line in lines:
        if (m := _ABOUT.match(line)) and not _NOT_A_COMPANY.match(m["company"]):
            into.add("company_name", m["company"], PATTERN - 0.1, "about_heading", line)
            break
    for line in lines:
        money = read_pay(line) if len(line) <= 300 else None
        if money and (_PAY_WORDS.search(line) or (money["salary_max"] and money["salary_period"])):
            _add_pay(line, PATTERN, "pay_in_text", line, into)
            break
    for line in lines:
        if (m := _DEADLINE.search(line)) and (found := read_date(m[0])):
            into.add("deadline_on", found.isoformat(), IN_SENTENCE, "deadline_in_text", m[0])
            break
    links = [(line, m[0].rstrip(".,;")) for line in lines for m in _URL.finditer(line)]
    links.sort(
        key=lambda item: (checks.community(item[1]) is not None, "apply" not in item[0].lower())
    )
    for line, link in links[:5]:
        try:
            if checks.community(link) and into.value("application_url"):
                break
            apply_here = "apply" in line.lower()
            into.add(
                "application_url",
                check_link(link),
                IN_SENTENCE if apply_here else GUESS,
                "link_in_text",
                line,
            )
            break
        except LinkError:
            continue

    found_details = enrich(
        EnrichmentInput(
            title=into.value("job_title") or "",
            description=text,
            location_text=into.value("location"),
        )
    )
    for name, source, limit in (
        ("work_mode", "work_mode", None),
        ("employment_type", "employment_type", None),
        ("responsibilities", "responsibilities", MAX_ITEMS),
        ("requirements", "required_qualifications", MAX_ITEMS),
        ("preferred", "preferred_qualifications", MAX_ITEMS),
        ("skills", "skills", MAX_SKILLS),
    ):
        value = getattr(found_details, source)
        origin = found_details.field_provenance.get(source)
        if value and origin:
            into.add(
                name,
                [str(v)[:500] for v in value[:limit]] if limit else value,
                origin["confidence"],
                origin.get("rule", "text"),
            )


def read(link: str | None, text: str | None) -> dict[str, dict[str, Any]]:
    """Every proposal for a vacancy given as a link, as text, or both."""
    reading = Reading()
    if link:
        read_link(link, reading)
    if text:
        read_text(text, reading)
    return reading.proposals

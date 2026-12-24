"""Contact details inside adverts: what is kept and what is removed.

Runs in the pipeline for **every** source, before a record is stored.

* **Kept:** shared mailboxes such as ``accommodations@``, ``careers@`` or
  ``recruiting@``. They name no person, and people need them: most are how an
  applicant with a disability asks for help. American numbers next to such words
  stay for the same reason.
* **Removed:** every other e-mail address (also "name at company dot com"),
  anything at a private mail provider, phone numbers written with a country code
  or a leading 0 or in the American way, and WhatsApp or Telegram contacts. A person may
  stand behind them. A number right after "Ref", "Job ID" and the like stays. The applicant finds them on the original posting, which
  every job links to.

The links of a listing are never touched. Inside a link in the text, digits stay as they are:
they are far more often the number of a job than of a person, and without them the link is
broken. Chat links and personal e-mail addresses are removed there as well.

``PERSONAL_EMAIL`` uses only syntax that PostgreSQL reads the same way, for looking at stored
jobs. ``contact_cleanup.py`` applies these rules to them.
"""

from __future__ import annotations

import re

from screed_api.ingestion.contracts import JobCandidate

CONTACT_REMOVED = "[contact details: see the original posting]"

#: Whole words of a shared mailbox that may also be written together.
_WORDS = (
    "accommodations?|accessib(?:ility|le)|interview(?:s|ing)?|coordination|ops|ext|adjustments?|disabilit(?:y|ies)|reasonable|assistance"
    "|recruit(?:ing|ments?|ers?)?|talent|acquisition|careers?|jobs?|hiring|staffing|people"
    "|human|resources|applications?|applicants?|apply|candidates?|resumes?|vacanc(?:y|ies)"
    "|employment|employees?|workplace|benefits|leave|privacy|legal|compliance|security|fraud"
    "|abuse|report(?:ing)?|protection|support|helpdesk|help|service|services|contact|info"
    "|information|hello|enquir(?:y|ies)|inquir(?:y|ies)|questions|office|admin|team|requests?"
    "|global|operations|communications|media|press|sales|customer|care|joinus|workwithus"
    "|rekrytering|bemanning|kontakt|kommun|registrator|jobba?|kundtj[aä]nst"
)
#: Short ones count only on their own: together they could spell a name.
_SHORT = "hr|ta|us|usa|uk|eu|emea|apac|na|ada|eeo|eoe|cv|cvs|dpo|gdpr|data|it"
_TOKEN = f"(?:(?:{_WORDS})+|{_SHORT})"
_PRIVATE_MAIL = (
    "(?:gmail|googlemail|yahoo|ymail|outlook|hotmail|live|msn|icloud|me|aol|gmx|proton|protonmail"
    "|mail|zoho|yandex|telia|comhem)[.]"
)
_SHARED = f"{_TOKEN}(?:[._+-]{_TOKEN})*"

#: One pattern for Python and PostgreSQL (flags: ignore case).
PERSONAL_EMAIL = rf"(?<![\w.+-])(?!{_SHARED}@(?!{_PRIVATE_MAIL}))[\w.+-]+@[\w-]+(?:[.][\w-]+)+"
_PERSONAL_EMAIL = re.compile(PERSONAL_EMAIL, re.IGNORECASE)
#: "name (at) example.com": written that way by a person, so always removed.
_SPELLED_OUT = re.compile(
    r"(?<![\w.+-])[\w.+-]+\s?[(\[{](?:at|snabel-?a)[)\]}]\s?[\w-]+(?:\.[\w-]+)+", re.IGNORECASE
)
#: "name at example dot com". A shared mailbox and "work at example dot com" stay.
_IN_WORDS = re.compile(
    rf"(?<![\w.+-])(?!(?:{_SHARED}|work\w*|roles?|positions?|join|start\w*|[\w-]*engineers?)\s)"
    r"[\w.+-]+\s(?:at|[(\[{]at[)\]}])\s[\w-]+(?:(?:\s(?:dot|[(\[{]dot[)\]}])\s|\.)[\w-]+){0,2}"
    r"\s(?:dot|[(\[{]dot[)\]}])\s(?:com|org|net|io|co|ai|info|uk|za|ng|ke|gh|se|de|eu)\b",
    re.IGNORECASE,
)
#: A chat with one person. Links to a group or a channel of WhatsApp stay.
_CHAT = re.compile(
    r"(?:https?://)?(?:www\.)?(?:wa\.me/\+?\d+|(?:api|web)\.whatsapp\.com/send\S*"
    r"|(?:t|telegram)\.me/\+?\w[\w/+-]*)"
    r"|(?<=telegram)(\W{1,3}(?:(?:me|us|id|handle|username|on|at)\W{1,3}){0,2})@\w{4,}",
    re.IGNORECASE,
)
#: A web address. One without a scheme counts only with a query, so that "Thanks.Tel/SMS:"
#: is not taken for one. Punctuation ends a path, unless a query follows; "(1)" inside it
#: does not. The lengths are limited to keep the search quick in any text.
_LINK = re.compile(
    r"(?:https?://|(?<![\w.])www\.)"
    r"(?:[^\s<>\"'|?#]{0,1000}[?#][\w/!%][^\s<>\"'|]*|(?:[^\s<>\"'|?#,;()]|\(\w{0,7}\))*)"
    r"|(?<![\w@.-])(?:[\w-]{1,63}\.){1,8}[a-z]{2,24}(?::\d{1,5})?/?[^\s<>\"'|?#]{0,500}[?#]"
    r"[\w.\[\]%-]{1,60}=[^\s<>\"'|]*",
    re.IGNORECASE,
)
#: Stands for one link while phone numbers are looked for.
_LINK_MARK = "\ue000"
_LINK_OR_MARK = re.compile(f"{_LINK.pattern}|{_LINK_MARK}", re.IGNORECASE)
_PHONE = re.compile(
    r"(?<![\w/+-])(?<!\d[\s.,:])(?:\+\d|0\d)(?:[^\S\n]?[-–.()/]{0,2}[^\S\n]?\d){6,13}(?!\d)"
)
#: "212-555-0101": the American way, without a country code. The lines for people who
#: need an accommodation or report discrimination stay: they are how such a person applies.
_PHONE_US = re.compile(
    r"(?<![\d/+.-])(?<!\d\s)(?:1[-. ])?(?:\(\d{3}\)\s?|\d{3}[-. ])\d{3}[-. ]\d{4}(?![\d-])"
)
_SERVICE_LINE = re.compile(
    r"accommodat|accessib|disab|equal employment|application or interview process|toll.?free",
    re.IGNORECASE,
)
_TOLL_FREE = re.compile(r"(?:1[-. ])?\(?8(?:00|33|44|55|66|77|88)")
#: "Whatsapp 9123 4567": eight digits are a number only next to such a word.
_PHONE_SHORT = re.compile(
    r"(?<=\W)((?:whats ?app|mobile|hp|call|text|tel|phone)\b[^\d\n]{0,20})[89]\d{3} ?\d{4}(?!\d)",
    re.IGNORECASE,
)
#: Dates (24/12/2026), hours (0900-1700), grouped amounts (+10 000 000), free
#: numbers of a company (+1 800 ..., 0800 ...).
_NOT_A_PHONE = re.compile(
    r"\d\d[-/.]\d\d[-/.]\d{2,4}$|\d{4}\s?[-–]\s?\d{4}$|\+?\d{1,3}(?:[\s.]000)+$"
    r"|\+1[\s.(-]*8(?:00|33|44|55|66|77|88)|00?800"
)
#: "Ref 0123456789", "Job ID: 123-456-7890": the label right before a number says what it is.
_REFERENCE = re.compile(
    r"\b(?:ref(?:erence|nr)?|(?:job|vacancy|posting|position|requisition|req|application)"
    r"[ -]?(?:ref(?:erence)?|id|no|nr|number|code)|requisition|req|referensnummer|diarienummer)"
    r"(?:\.|\b)[ ]?(?:id|no|nr|number|code)?[.:#)]{0,2}[ ]?#?$",
    re.IGNORECASE,
)


def _is_reference(match: re.Match[str]) -> bool:
    before = match.string[max(0, match.start() - 40) : match.start()]
    return match.group()[0] != "+" and _REFERENCE.search(before) is not None


def _phone(match: re.Match[str]) -> str:
    text = match.group()
    digits = re.sub(r"\D", "", text)
    if _NOT_A_PHONE.match(text) or _is_reference(match):
        return text
    # A bare run of digits is a phone number only at the usual lengths; others
    # are reference numbers.
    if text.isdigit() and len(digits) not in ((12, 13, 14) if text[:2] == "00" else (10, 11)):
        return text
    return CONTACT_REMOVED


def without_personal_contacts(text: str | None) -> str | None:
    if not text:
        return text
    text = _PERSONAL_EMAIL.sub(CONTACT_REMOVED, text)
    text = _IN_WORDS.sub(CONTACT_REMOVED, text)
    text = _SPELLED_OUT.sub(CONTACT_REMOVED, text)
    text = _CHAT.sub(lambda m: (m.group(1) or "") + CONTACT_REMOVED, text)
    # A mark that is already in the text is put back like a link.
    links: list[str] = []

    def aside(match: re.Match[str]) -> str:
        links.append(match.group())
        return _LINK_MARK

    text = _LINK_OR_MARK.sub(aside, text)
    text = _PHONE.sub(_phone, text)
    text = _PHONE_SHORT.sub(lambda m: m.group(1) + CONTACT_REMOVED, text)

    def american(match: re.Match[str]) -> str:
        before = match.string[max(0, match.start() - 300) : match.start()]
        keep = (
            _TOLL_FREE.match(match.group()) or _SERVICE_LINE.search(before) or _is_reference(match)
        )
        return match.group() if keep else CONTACT_REMOVED

    text = _PHONE_US.sub(american, text)
    if not links:
        return text
    put_back = iter(links)
    return re.sub(_LINK_MARK, lambda _: next(put_back), text)


def protect_contacts(candidate: JobCandidate) -> JobCandidate:
    """The candidate without personal contact details in any free text."""
    changed = {
        name: cleaned
        for name in ("title", "description", "location_text")
        if (cleaned := without_personal_contacts(getattr(candidate, name)))
        != getattr(candidate, name)
    }
    return candidate.model_copy(update=changed) if changed else candidate

"""What an advert's whole text says beyond its title: sponsorship, relocation, the work.

Many boards may only be kept as a short extract (``ingestion.approvals``). Their whole text
is read once, in memory, while it is imported, and only the facts are kept (D-177).
Everything here is a list somebody wrote. A sentence that could mean either, and silence,
leave a fact unknown: "sponsorship may be considered" is no offer.
"""

from __future__ import annotations

import re
from functools import lru_cache

from screed_api.intelligence import roles

OFFERED, NOT_OFFERED = "offered", "not_offered"
#: What a quotation of the advert may hold.
MAX_QUOTE = 200

_SENTENCE = re.compile(r"[^.!?;\n•]+")
_NO = (
    r"(?:\b(?:no|not|never|without|unable|cannot|won['’]t|can['’]t|don['’]t|doesn['’]t"
    r"|isn['’]t|aren['’]t|neither|unfortunately|ineligible)\b)"
)
#: Asked of the applicant, or left open: no statement about what the employer does.
_OPEN = re.compile(
    r"\b(?:do|will|would|if|whether|may|might|case[- ]by[- ]case|considered|depending|require"
    r"|requires|requiring|need|needs|needing|selected|certain|some|willing to|willingness)\b",
    re.I,
)
#: "Visa sponsorship is not required": about the applicant's need, not the offer.
_NO_NEED = re.compile(
    r"\bnot (?:required|needed|necessary)\b|\b(?:do|does)(?: not|n['’]t) (?:need|require)\b", re.I
)
_GIVES = (
    r"(?:offer(?:s|ed|ing)?|provid(?:e|es|ed|ing)|available|includ(?:e|es|ed|ing)|support(?:s|ed)?"
    r"|cover(?:s|ed)?|possible|assist(?:s|ance)?|can|able to|happy to|will)"
)


def _facts(subject: str, benefit: str) -> tuple[re.Pattern[str], ...]:
    return (
        re.compile(subject, re.I),
        re.compile(rf"{_NO}[^.\n]{{0,80}}(?:{subject})|(?:{subject})[^.\n]{{0,60}}{_NO}", re.I),
        re.compile(
            rf"\b{_GIVES}\b[^.\n]{{0,60}}(?:{subject})|(?:{subject})[^.\n]{{0,40}}\b{_GIVES}\b"
            rf"|^\W*(?:{benefit})\W*$|\bwe(?:['’]ll)? (?:can |will )?help you (?:to )?relocat",
            re.I,
        ),
    )


_VISA = _facts(
    r"\b(?:visas?|work permits?|immigration|h-?1b|skilled worker)\b[^.\n]{0,20}\bsponsor\w*"
    r"|\bsponsor\w*[^.\n]{0,25}\b(?:visas?|work permits?|h-?1b)\b",
    r"(?:full )?(?:work )?(?:visa|work permit) sponsorship(?: (?:and|&|\+) relocation[\w ]*)?",
)
_RELOCATION = _facts(
    r"\brelocation (?:package|assistance|support|allowance|bonus|benefits?|costs?|expenses"
    r"|reimbursement|help)\b|\bhelp (?:you )?(?:to )?relocat\w+",
    r"(?:(?:visa|work permit) sponsorship (?:and|&|\+) )?(?:generous |full )?relocation"
    r" (?:package|assistance|support|allowance|bonus|benefits?)",
)
_BARE_RELOCATION = re.compile(
    r"\b(?P<no>no) relocation\b|\brelocation\b[^.\n]{0,20}\b(?P<not>not)\b[^.\n]{0,15}"
    r"\b(?:offered|provided|available|covered)\b",
    re.I,
)


def _stated(text: str, patterns: tuple[re.Pattern[str], ...]) -> tuple[str, str] | None:
    """(value, the sentence that says so), or nothing when it is silent or says both."""
    subject, denied, given = patterns
    found: dict[str, str] = {}
    for sentence in (m.group().strip() for m in _SENTENCE.finditer(text)):
        if not subject.search(sentence) or _NO_NEED.search(sentence):
            continue
        if denied.search(sentence):
            found.setdefault(NOT_OFFERED, sentence)
        elif not _OPEN.search(sentence) and given.search(sentence):
            found.setdefault(OFFERED, sentence)
    if len(found) != 1:
        return None
    [(value, sentence)] = found.items()
    return value, " ".join(sentence.split())[:MAX_QUOTE]


def visa_sponsorship(text: str) -> tuple[str, str] | None:
    return _stated(text, _VISA)


def relocation_support(text: str) -> tuple[str, str] | None:
    stated = _stated(text, _RELOCATION)
    if stated is None and not _RELOCATION[0].search(text):
        for sentence in (m.group() for m in _SENTENCE.finditer(text)):
            if _BARE_RELOCATION.search(sentence):
                return NOT_OFFERED, " ".join(sentence.split())[:MAX_QUOTE]
    return stated


@lru_cache(maxsize=1)
def _duties() -> dict[str, tuple[re.Pattern[str], ...]]:
    def phrase(words: str) -> re.Pattern[str]:
        *first, last = words.split()
        one = roles.singular(last)
        ending = f"{one[:-1]}(?:y|ies)" if one.endswith("y") else f"{one}s?"
        return re.compile(r"\b" + r"[\W_]+".join([*first, ending]) + r"\b", re.I)

    return {role: tuple(phrase(d) for d in duties) for role, duties in roles.DUTIES.items()}


def described_roles(text: str) -> list[str]:
    """The roles whose work the text describes: enough different duties (D-168, level 3)."""
    return [
        role
        for role, duties in _duties().items()
        if sum(1 for duty in duties if duty.search(text)) >= roles.DUTIES_NEEDED
    ]

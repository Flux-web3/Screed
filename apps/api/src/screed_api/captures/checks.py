"""What to know about a vacancy from elsewhere before trusting it.

Says where a link leads (an employer's recruiting system, a job board, a post in a
community, a shortened address) and points at wording that dishonest offers often use.
Nothing is fetched and nothing is blocked: each finding quotes the words it is about and
the user decides. No finding is not a promise that a vacancy is genuine, and the texts
shown to the user say so. Computed when a draft is shown; nothing is stored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

#: Places where anyone can post. A post is a lead, not a vacancy page.
COMMUNITIES = {
    "t.me": "Telegram",
    "telegram.me": "Telegram",
    "reddit.com": "Reddit",
    "redd.it": "Reddit",
    "x.com": "X",
    "twitter.com": "X",
    "facebook.com": "Facebook",
    "fb.com": "Facebook",
    "instagram.com": "Instagram",
    "threads.net": "Threads",
    "threads.com": "Threads",
    "whatsapp.com": "WhatsApp",
    "wa.me": "WhatsApp",
    "discord.com": "Discord",
    "discord.gg": "Discord",
    "nairaland.com": "Nairaland",
}
#: Recruiting systems: a page here was published by someone with an employer account.
EMPLOYER_SYSTEMS = {
    "greenhouse.io": "Greenhouse",
    "lever.co": "Lever",
    "ashbyhq.com": "Ashby",
    "workable.com": "Workable",
    "smartrecruiters.com": "SmartRecruiters",
    "recruitee.com": "Recruitee",
    "teamtailor.com": "Teamtailor",
    "personio.de": "Personio",
    "personio.com": "Personio",
    "pinpointhq.com": "Pinpoint",
    "breezy.hr": "Breezy",
    "bamboohr.com": "BambooHR",
    "myworkdayjobs.com": "Workday",
    "icims.com": "iCIMS",
    "successfactors.com": "SAP SuccessFactors",
    "successfactors.eu": "SAP SuccessFactors",
    "oraclecloud.com": "Oracle Recruiting",
    "zohorecruit.com": "Zoho Recruit",
    "seamlesshiring.com": "SeamlessHiring",
}
SHORTENERS = {
    "bit.ly", "tinyurl.com", "t.co", "lnkd.in", "cutt.ly", "rebrand.ly", "is.gd", "ow.ly",
    "shorturl.at", "rb.gy", "t.ly", "goo.gl",
}  # fmt: skip
FORMS = {"forms.gle", "forms.office.com", "typeform.com", "jotform.com", "tally.so"}
FREE_MAIL = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.uk", "ymail.com", "hotmail.com",
    "outlook.com", "live.com", "aol.com", "proton.me", "protonmail.com", "mail.ru", "gmx.com",
}  # fmt: skip
#: Names that imitations like to borrow. Only words that are not also ordinary ones.
_BRANDS = ("linkedin", "glassdoor", "jobberman", "myjobmag", "brightermonday", "smartrecruiters")
_SECOND_LEVEL = {"co", "com", "org", "net", "ac", "gov"}

HIGH, CAUTION, INFO = "high", "caution", "info"


@dataclass(frozen=True)
class Origin:
    kind: str  # employer_system | community | short_link | form | website
    name: str
    note: str | None = None


@dataclass(frozen=True)
class Finding:
    code: str
    level: str
    message: str
    excerpt: str = ""


def host_of(link: str) -> str:
    try:
        return (urlsplit(link).hostname or "").lower().rstrip(".").removeprefix("www.")
    except ValueError:
        return ""


def _known(host: str, names: object) -> str | None:
    return next((n for n in names if host == n or host.endswith(f".{n}")), None)  # type: ignore[attr-defined]


def community(link: str) -> str | None:
    """The community a link belongs to, or None. LinkedIn's job pages are listings; the
    rest of LinkedIn is posts and people."""
    host = host_of(link)
    if _known(host, ("linkedin.com",)):
        path = urlsplit(link).path
        return None if re.match(r"/(jobs|company/[^/]+/jobs)(/|$)", path) else "LinkedIn"
    found = _known(host, COMMUNITIES)
    return COMMUNITIES[found] if found else None


def origin(link: str | None) -> Origin | None:
    if not link:
        return None
    host = host_of(link)
    if name := community(link):
        return Origin(
            "community",
            name,
            f"This is a post on {name}, not the employer's own page. Anyone can write one. "
            "Look for the same job on the employer's website before you apply.",
        )
    if found := _known(host, EMPLOYER_SYSTEMS):
        return Origin("employer_system", EMPLOYER_SYSTEMS[found])
    if _known(host, SHORTENERS):
        return Origin(
            "short_link",
            host,
            "This is a shortened link, so it does not show where it leads. Check the full "
            "address in your browser before you enter anything there.",
        )
    if _known(host, FORMS) or (
        host == "docs.google.com" and urlsplit(link).path.startswith("/forms")
    ):
        return Origin(
            "form",
            host,
            "This is a public form. Anyone can create one, so check with the employer that "
            "it is theirs before you send personal details.",
        )
    return Origin("website", host)


def _imitates(host: str) -> str | None:
    """A host that carries a well-known name without being that site."""
    labels = host.split(".")
    if _known(host, EMPLOYER_SYSTEMS) or len(labels) < 2:
        return None
    own = labels[-3] if len(labels) > 2 and labels[-2] in _SECOND_LEVEL else labels[-2]
    return next((b for b in _BRANDS if b in host and own != b), None)


# --- wording ---------------------------------------------------------------------------------

#: "We never ask for a fee" is the opposite of asking for one.
_DENIED = re.compile(
    r"\b(no|not|never|don['’]?t|doesn['’]?t|won['’]?t|without|free of|beware|avoid|nobody|"
    r"scam(mer)?s?|fraud(ulent|sters?)?|kostenlos)\b",
    re.I,
)
_FEE = (
    r"(?:registration|application|processing|training|onboarding|form|agency|interview|"
    r"verification|clearance|documentation|admin(?:istrative)?|commitment|security|medical|visa)"
)
_PAYMENT = re.compile(
    rf"\b{_FEE}\s+(?:fees?|deposit|charges?)\s*(?:is|are|of|:|=|–|-)?\s*"
    r"(?:only\s+)?(?:[₦$€£]|NGN|N(?=\d)|KES|KSH|GHS|ZAR|R(?=\d)|USD|EUR|GBP|\d)"
    rf"|\b(?:pay|send|transfer|deposit)\s+(?:a|an|the|your|our)?\s*(?:\w+\s+){{0,3}}?"
    rf"(?:{_FEE}\s+(?:fee|deposit|charge)|refundable (?:fee|deposit))"
    r"|\b(?:non-?refundable|refundable)\s+(?:registration\s+|application\s+)?(?:fee|deposit)\b"
    r"|\bpay\s+(?:for\s+)?(?:your\s+)?(?:own\s+)?(?:uniform|starter (?:kit|pack)|id card)\b",
    re.I,
)
_SECRETS = re.compile(
    r"\b(?:send|provide|share|submit|give|enter|forward|need|require)\b[^.!?\n]{0,60}?"
    r"\b(?:BVN|bank verification number|card number|CVV|OTP|one[- ]time (?:code|password)|"
    r"(?:ATM|card|bank) pin|your password|online banking|private key|seed phrase|"
    r"recovery phrase|secret phrase|bank (?:login|log-in))\b",
    re.I,
)
_WALLET = re.compile(r"\bconnect\s+(?:your\s+|a\s+)?(?:crypto\s+)?wallet\b", re.I)
_CHEQUE = re.compile(
    r"\b(?:deposit|cash)\s+(?:the|a|our|this)\s+(?:check|cheque)\b"
    r"|\b(?:receive|forward)\s+(?:payments?|funds|parcels?|packages?)\s+(?:on our behalf|from "
    r"(?:our )?(?:clients|customers)|to your (?:home|account))",
    re.I,
)
_INSTANT = re.compile(
    r"\bno interviews?\b(?:\s+(?:is\s+)?(?:required|needed|necessary))?"
    r"|\bwithout (?:an |any )?interviews?\b|\b(?:guaranteed|instant) (?:job|employment|hire)\b",
    re.I,
)
_CHAT = re.compile(
    r"\b(?:apply|contact|send|text|message|dm|chat|reach|write|join|call)\b[^.!?\n]{0,60}?"
    r"(?:\bwhats\s?app\b|\btelegram\b|\bt\.me/|\bwa\.me/)",
    re.I,
)
_SEEKS_WORK = re.compile(
    r"#open_?to_?work\b|^\W*(?:\[\s*for hire\s*\]|for hire\b)"
    r"|\b(?:I am|I['’]m)\b[^.!?\n]{0,80}?\b(?:looking for|seeking|searching for|open to)\s+"
    r"(?:(?:a|an|any|my|new|next|remote|entry[- ]level|full[- ]time|part[- ]time|freelance|"
    r"internship)\s+)*(?:jobs?|roles?|positions?|opportunit\w+|work|employment|internships?)\b"
    r"(?!\s+(?:candidates?|applicants?))",
    re.I | re.M,
)
_EMAIL = re.compile(r"\b[\w.+-]+@([a-z0-9-]+(?:\.[a-z0-9-]+)+)\b", re.I)
_URL = re.compile(r"https?://[^\s<>\"')\]]+", re.I)
_PROGRAM = re.compile(r"\.(?:exe|msi|scr|bat|apk|dmg|zip|rar|7z|iso)$", re.I)
_SENTENCES = re.compile(r"(?<=[.!?])\s+|\n+")


def _first(pattern: re.Pattern[str], sentences: list[str], *, denied: bool = True) -> str | None:
    """The first sentence that says it, unless it says the opposite."""
    for sentence in sentences:
        if pattern.search(sentence) and not (denied and _DENIED.search(sentence)):
            return sentence.strip()[:200]
    return None


def findings(link: str | None, text: str | None) -> list[Finding]:
    """The most serious first. Quotes the posting's own words."""
    out: list[Finding] = []

    def add(code: str, level: str, message: str, excerpt: str | None) -> None:
        if excerpt is not None:
            out.append(Finding(code, level, message, excerpt[:200]))

    body = text or ""
    sentences = [s for s in _SENTENCES.split(body) if s.strip()]
    links = [m.rstrip(".,;") for m in _URL.findall(body)]
    hosts = [host_of(url) for url in ([link] if link else []) + links]

    add(
        "asks_for_money",
        HIGH,
        "It seems to ask applicants for money. A genuine employer does not charge you to "
        "apply, train or start.",
        _first(_PAYMENT, sentences),
    )
    add(
        "asks_for_secrets",
        HIGH,
        "It seems to ask for bank, card or sign-in details. Nobody needs these to consider "
        "an application.",
        _first(_SECRETS, sentences),
    )
    add(
        "handles_money",
        HIGH,
        "It seems to ask you to pass on money or parcels through your own account or home. "
        "This is a common way to make people carry out a crime without knowing it.",
        _first(_CHEQUE, sentences),
    )
    fake = next((h for h in hosts if _imitates(h)), None)
    add(
        "imitated_site",
        HIGH,
        "This address uses the name of a well-known site but does not belong to it.",
        fake,
    )
    add(
        "connects_wallet",
        CAUTION,
        "It asks you to connect a crypto wallet. Applying for a job does not need one.",
        _first(_WALLET, sentences),
    )
    add(
        "sends_a_program",
        CAUTION,
        "It links to a program or an archive to download. Do not open one from someone you "
        "do not know.",
        next((u for u in links if _PROGRAM.search(urlsplit(u).path)), None),
    )
    add(
        "no_interview",
        CAUTION,
        "It promises work without an interview, which genuine employers rarely do.",
        _first(_INSTANT, sentences, denied=False),
    )
    mail = _EMAIL.search(body)
    free = next((m for m in _EMAIL.finditer(body) if m[1].lower() in FREE_MAIL), None)
    add(
        "free_mail_address",
        CAUTION,
        "The contact address is a free one that anyone can open. Small employers do use "
        "them, so check with the company in another way.",
        free[0] if free else None,
    )
    elsewhere = [u for u in links if not community(u)]
    if not mail and not elsewhere:
        add(
            "chat_only",
            CAUTION,
            "You can only apply through a private chat. Ask for the job on the employer's "
            "own website first.",
            _first(_CHAT, sentences),
        )
    add(
        "seeks_work",
        INFO,
        "This looks like someone looking for work, not a vacancy.",
        _first(_SEEKS_WORK, sentences, denied=False),
    )
    order = {HIGH: 0, CAUTION: 1, INFO: 2}
    return sorted(out, key=lambda f: order[f.level])

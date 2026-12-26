"""What counts as the same role: one vocabulary for searching and for matching (D-168).

A role is recognised by the words of a job's **title**. An advert's text mentions many
other professions ("you will work with product managers"), so it says little about what
the job is. Words that name the same thing ("developer" and "engineer", "HR" and "human
resources") are read alike; a stem is not enough, because "accountant" would then find
every "Account Executive" and "product" every "Production Supervisor".
"""

from __future__ import annotations

import re
from functools import lru_cache

from screed_api.intelligence import taxonomy

#: Each line is one meaning; the first word names it. More than one word is a phrase.
FAMILIES: tuple[tuple[str, ...], ...] = (
    ("engineer", "engineering"),
    ("developer", "programmer"),
    ("manager", "management", "managing"),
    ("accountant", "accounting"),
    ("designer", "design"),
    ("consultant", "consulting"),
    ("administrator", "administration", "administrative", "admin"),
    ("operations", "ops"),
    ("marketing", "marketer"),
    ("recruiter", "recruitment", "recruiting"),
    ("nurse", "nursing"),
    ("doctor", "physician"),
    ("teacher", "teaching"),
    ("driver", "driving"),
    ("writer", "writing"),
    ("cleaner", "cleaning", "housekeeper", "housekeeping"),
    ("cook", "chef"),
    ("lawyer", "attorney", "solicitor"),
    ("intern", "internship"),
    ("hr", "human resource", "human resources"),
    ("ml", "machine learning"),
    ("ai", "artificial intelligence"),
    ("qa", "quality assurance"),
    ("ux", "user experience"),
    ("ui", "user interface"),
    ("bi", "business intelligence"),
    ("vp", "vice president"),
    ("pr", "public relations"),
    ("frontend", "front end"),
    ("backend", "back end"),
    ("fullstack", "full stack"),
    ("devops", "dev ops"),
    ("cybersecurity", "cyber security"),
    ("ecommerce", "e commerce"),
    ("senior", "sr"),
    ("junior", "jr"),
)
_BY_WORD = {word: family for family in FAMILIES for word in family}
_PHRASES = sorted((w for w in _BY_WORD if " " in w), key=len, reverse=True)

#: Kinds of work that a target title "software engineer" includes.
_SOFTWARE = frozenset({"backend", "frontend", "fullstack", "web", "mobile", "ios", "android"})

#: The position, not the field: "manager" alone does not connect a product manager with a
#: marketing manager.
POSITIONS = frozenset(
    "manager engineer developer analyst officer specialist associate assistant director executive "
    "coordinator consultant administrator representative technician supervisor expert advisor "
    "adviser agent designer architect scientist trainer owner operator strategist writer editor "
    "partner planner researcher tester controller clerk".split()
)

#: Words that say nothing about the role itself.
FILLER = frozenset(
    "a an and the of for to in with at on or as job role vacancy position opening hiring".split()
)
_RANKS = frozenset(
    "remote senior junior lead principal staff head intern mid level i ii iii iv hybrid onsite site "
    "m f d x".split()
)

#: Skills that name a field of work. A tag from the advert's text is no sign of the role.
_FIELDS = frozenset(
    {"accounting", "agile", "copywriting", "customer support", "deep learning", "machine learning",
     "project management", "seo", "user research"}
)  # fmt: skip

_WORD = re.compile(r"[^\W_]+(?:[+#]+)?")


def singular(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def join_phrases(text: str) -> str:
    """The text in lower case, with "front end" and "front-end" written as "frontend"."""
    text = text.casefold()
    for phrase in _PHRASES:
        pattern = r"(?<!\w)" + r"[\s-]+".join(map(re.escape, phrase.split())) + r"(?!\w)"
        text = re.sub(pattern, _BY_WORD[phrase][0], text)
    return text


def _name(word: str) -> str:
    """The word that stands for everything with this meaning."""
    family = _BY_WORD.get(word) or _BY_WORD.get(singular(word))
    return family[0] if family else singular(word)


@lru_cache(maxsize=8192)
def role_words(title: str) -> frozenset[str]:
    names = {_name(word) for word in _WORD.findall(join_phrases(title))}
    return frozenset(names - FILLER - _RANKS)


@lru_cache(maxsize=8192)
def similarity(preferred: str, job_title: str) -> float:
    """How well a job's title fits a target title: 0 when it is another role, 1 when it is
    the same one. Discounted when the job's title has many words of its own."""
    wanted, have = role_words(preferred), role_words(job_title)
    if not wanted or not have:
        return 0.0
    field = wanted - POSITIONS
    if field:  # "web developer" is "web engineer"; a "developer" is not any engineer.
        same = {"engineer", "developer"}
        if wanted & same and have & same:
            have = (have - same) | (wanted & same)
    if "software" in wanted and have & _SOFTWARE:
        have |= {"software"}
    if 2 * len(field & have) < len(field):
        return 0.0
    if wanted & POSITIONS and have & POSITIONS and not wanted & have & POSITIONS:
        return 0.0
    common = wanted & have
    if not common:
        return 0.0
    return len(common) / len(wanted) * (0.7 + 0.3 * len(common) / len(have))


# --- searching: the same words as patterns for PostgreSQL ---------------------------------

_BEFORE, _AFTER = r"(^|[^[:alnum:]])", r"($|[^[:alnum:]])"


def _spelled(word: str) -> str:
    """One word or phrase, singular and plural, as part of a regular expression."""
    parts = word.split()
    last = parts[-1]
    one = singular(last)
    if not last[-1].isalnum():
        ending = re.escape(last)
    elif re.search(r"[^aeiou]y$", one):
        ending = f"{re.escape(one[:-1])}(y|ies)"
    else:
        ending = f"{re.escape(one)}s?"
    return r"[^[:alnum:]]*".join([*map(re.escape, parts[:-1]), ending])


def spellings(word: str, *, alone: bool) -> str:
    """Everything that means the same as this word of a search, as a regular expression.
    ``alone``: it is the whole search, so "developer" must not find every engineer."""
    family = _BY_WORD.get(word) or _BY_WORD.get(singular(word)) or (word,)
    if not alone and family[0] in ("engineer", "developer"):
        family = _BY_WORD["engineer"] + _BY_WORD["developer"]
    return "(" + "|".join(_spelled(each) for each in family) + ")"


def whole(pattern: str) -> str:
    return f"{_BEFORE}{pattern}{_AFTER}"


def in_order(patterns: list[str]) -> str:
    return whole("[^[:alnum:]]+".join(patterns))


def search_words(text: str) -> list[str]:
    """The words of a search that must fit, without what says nothing about the role."""
    words = re.findall(r"[^\s,;/|()\"“”&]+", join_phrases(text))
    words = [w.strip(".-–—:'’!?") if w not in taxonomy.SKILL_ALIAS_INDEX else w for w in words]
    words = [w for w in dict.fromkeys(words) if w]
    return [w for w in words if w not in FILLER and singular(w) not in FILLER] or words


def tool(word: str) -> str | None:
    """The skill this word names, when it is a tool or technology and not a field of work."""
    skill = taxonomy.SKILL_ALIAS_INDEX.get(word)
    return None if skill in _FIELDS else skill


# --- related roles ------------------------------------------------------------------------

#: People who look for one role of a line also want to see the others.
_GROUPS: tuple[tuple[str, ...], ...] = (
    ("product manager", "project manager", "program manager", "programme manager",
     "product owner", "product lead", "project lead", "project coordinator", "scrum master",
     "delivery manager"),
    ("executive assistant", "personal assistant", "administrator assistant", "virtual assistant",
     "office assistant", "office manager", "administrator officer", "secretary",
     "chief of staff"),
    ("receptionist", "front desk", "office assistant", "administrator assistant"),
    ("customer service", "customer support", "customer success", "customer care",
     "customer experience", "client service", "client support", "call center", "call centre"),
    ("data analyst", "bi analyst", "bi developer", "reporting analyst", "data specialist",
     "insight analyst", "business analyst", "analytics engineer"),
    ("business analyst", "system analyst", "product analyst", "process analyst",
     "operations analyst"),
    ("data scientist", "ml engineer", "ai engineer", "applied scientist", "ml scientist"),
    ("data engineer", "analytics engineer", "data architect", "database administrator",
     "etl developer", "bi developer"),
    ("software engineer", "backend engineer", "frontend engineer", "fullstack engineer",
     "web engineer", "mobile engineer", "application engineer"),
    ("web engineer", "frontend engineer", "fullstack engineer", "web designer"),
    ("mobile engineer", "android engineer", "ios engineer", "flutter engineer"),
    ("devops engineer", "site reliability engineer", "sre", "platform engineer",
     "cloud engineer", "infrastructure engineer"),
    ("system administrator", "network administrator", "network engineer", "system engineer",
     "infrastructure engineer"),
    ("it support", "help desk", "helpdesk", "service desk", "desktop support",
     "technical support", "it technician", "support technician", "support engineer"),
    ("security engineer", "cybersecurity", "security analyst", "soc analyst",
     "information security"),
    ("qa engineer", "test engineer", "software tester", "qa tester", "qa analyst",
     "test automation"),
    ("accountant", "bookkeeper", "auditor", "account officer", "account assistant",
     "finance officer", "financial controller", "finance manager", "tax analyst",
     "payroll officer", "payroll specialist"),
    ("financial analyst", "finance analyst", "investment analyst", "budget analyst",
     "credit analyst", "finance manager"),
    ("sales representative", "sales executive", "sales associate", "sales manager",
     "sales consultant", "account executive", "account manager", "business development",
     "sales development"),
    ("marketing manager", "marketing specialist", "marketing executive", "marketing officer",
     "digital marketing", "growth marketing", "content marketing", "product marketing",
     "brand manager", "social media", "seo specialist"),
    ("social media", "community manager", "content creator", "digital marketing"),
    ("content writer", "copywriter", "technical writer", "editor", "content creator",
     "content strategist"),
    ("graphic designer", "visual designer", "brand designer", "ui designer", "motion designer",
     "illustrator"),
    ("product designer", "ux designer", "ui designer", "ux researcher", "interaction designer",
     "web designer"),
    ("recruiter", "talent acquisition", "hr manager", "hr officer", "hr generalist",
     "hr specialist", "hr assistant", "hr business partner", "people operations"),
    ("nurse", "midwife", "caregiver", "care assistant", "healthcare assistant"),
    ("doctor", "medical officer"),
    ("pharmacist", "pharmacy technician", "pharmacy assistant"),
    ("teacher", "tutor", "instructor", "lecturer", "educator", "teaching assistant"),
    ("driver", "dispatch rider", "delivery rider", "courier"),
    ("lawyer", "legal counsel", "legal officer", "paralegal", "compliance officer"),
    ("operations manager", "operations coordinator", "operations specialist",
     "operations analyst", "operations officer", "operations lead"),
    ("logistics", "supply chain", "procurement", "warehouse", "inventory"),
    ("cook", "kitchen assistant", "baker"),
    ("waiter", "waitress", "bartender", "barista"),
    ("cashier", "store assistant", "shop assistant", "retail assistant", "store manager",
     "sales associate"),
    ("security guard", "security officer"),
    ("civil engineer", "structural engineer", "site engineer", "construction manager",
     "quantity surveyor"),
    ("mechanical engineer", "maintenance engineer", "maintenance technician"),
    ("electrical engineer", "electrician", "electrical technician"),
)  # fmt: skip
#: In one direction only: the owner's example. Who looks for work as an executive assistant
#: does not look for product management.
_ALSO: dict[str, tuple[str, ...]] = {
    "product manager": ("executive assistant", "chief of staff"),
    "project manager": ("executive assistant", "chief of staff"),
}


def _pattern(role: str) -> str:
    return "[^[:alnum:]]+".join(spellings(w, alone=False) for w in join_phrases(role).split())


def _compiled(role_patterns: list[str]) -> re.Pattern[str]:
    joined = whole("(" + "|".join(role_patterns) + ")")
    joined = joined.replace("[^[:alnum:]]", r"[\W_]")
    return re.compile(joined, re.I)


_NEAR: dict[str, tuple[str, ...]] = {}
for _group in _GROUPS:
    for _role in _group:
        _others = (*_group, *_ALSO.get(_role, ()))
        _known = _NEAR.get(_role, ())
        _NEAR[_role] = tuple(dict.fromkeys((*_known, *(r for r in _others if r != _role))))
_AS_TYPED = {role: _compiled([_pattern(role)]) for role in _NEAR}


@lru_cache(maxsize=4096)
def related_roles(text: str) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """The known roles named in a title or a search, each with the roles close to it."""
    text = join_phrases(text)
    named = [role for role, pattern in _AS_TYPED.items() if pattern.search(text)]
    parts = [set(role.split()) for role in named]
    return tuple(
        (role, _NEAR[role])
        for role, words in zip(named, parts, strict=True)
        if not any(words < other for other in parts)
    )


def title_pattern(related: tuple[str, ...]) -> str:
    """A PostgreSQL pattern for titles that name any of these roles."""
    return whole("(" + "|".join(_pattern(role) for role in related) + ")")


@lru_cache(maxsize=2048)
def _related_pattern(preferred: str) -> re.Pattern[str] | None:
    near = [_pattern(role) for _, others in related_roles(preferred) for role in others]
    return _compiled(near) if near else None


def is_related(preferred: str, job_title: str) -> bool:
    """Whether the job's title names a role close to the target title."""
    pattern = _related_pattern(preferred)
    return pattern is not None and pattern.search(job_title) is not None

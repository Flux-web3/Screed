"""What counts as the same role: one vocabulary for searching and for matching (D-168).

A role is recognised by the words of a job's **title**. An advert's text mentions many
other professions ("you will work with product managers"), so it says little about what
the job is. Words that name the same thing ("developer" and "engineer", "HR" and "human
resources") are read alike; a stem is not enough, because "accountant" would then find
every "Account Executive" and "product" every "Production Supervisor".

A job counts on one of three levels, always in this order:

1. the role itself, in the title;
2. a closely related role in the title (``_GROUPS``);
3. another title whose advert describes the role's work (``DUTIES``).

Both tables are lists somebody wrote and reviewed. Nothing is inferred from similar words.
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
    ("nurse", "nursing", "lpn", "lvn"),
    ("doctor", "physician"),
    ("teacher", "teaching"),
    ("driver", "driving", "chauffeur"),
    ("writer", "writing"),
    ("cleaner", "cleaning", "housekeeper", "housekeeping"),
    ("cook", "chef"),
    ("storekeeper", "store keeper", "stores officer", "store officer"),
    ("lawyer", "attorney", "solicitor"),
    ("intern", "internship"),
    ("representative", "rep"),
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
    ("datacentre", "data center", "data centre", "datacenter"),
    ("cybersecurity", "cyber security"),
    ("ecommerce", "e commerce"),
    ("ceo", "chief executive officer"),
    ("cto", "chief technology officer", "chief technical officer"),
    ("cfo", "chief financial officer", "chief finance officer"),
    ("coo", "chief operating officer", "chief operations officer"),
    ("senior", "sr"),
    ("junior", "jr"),
)
_BY_WORD = {word: family for family in FAMILIES for word in family}
_PHRASES = sorted((w for w in _BY_WORD if " " in w), key=len, reverse=True)

#: Kinds of software work that a title can name. Who builds one was not asked for another;
#: "web" and "fullstack" work includes the first two.
_KINDS = ({"backend"}, {"frontend"}, {"mobile", "ios", "android", "flutter"}, {"devops", "sre"})

#: The position, not the field: "manager" alone does not connect a product manager with a
#: marketing manager.
POSITIONS = frozenset(
    "manager engineer developer analyst officer specialist associate assistant director executive "
    "coordinator consultant administrator representative technician supervisor expert advisor "
    "adviser agent designer architect scientist trainer owner operator strategist writer editor "
    "partner planner researcher tester controller clerk counsel photographer guard".split()
)

#: What kind of the role, or in which trade. "Technical Product Manager" and "Healthcare
#: Project Manager" are about product and project: sharing only such a word is no match.
#: Where a title has no other word ("Construction Manager"), it names the field.
QUALIFIERS = frozenset(
    "technical ai ml digital growth global regional international corporate web3 blockchain "
    "crypto fintech healthcare health medical pharmaceutical bank banking insurance construction "
    "retail ecommerce telecom energy oil gas agriculture agritech hospitality hotel real estate "
    "education manufacturing automotive government ngo business support service".split()
)
#: Occupations whose name is no position: with one of these positions it is other work.
#: "Business Driver Analyst", "Nurse Recruiter".
_PRACTISED = frozenset({"cleaner", "cook", "doctor", "driver", "lawyer", "nurse", "teacher"})
_OTHER_WORK = frozenset({"analyst", "architect", "designer", "developer", "engineer", "recruiter",
                         "scientist"})  # fmt: skip
#: Two words that together name another occupation than the first one alone.
_ANOTHER = re.compile(
    r"\bproduct (?:marketing|support|sales|operations|partnerships?|compliance|engineering|design)\b"
    r"|\bproject (?:accounting|finance)\b|\bteach(?:er|ing)s? assistant\b"
)
_LEADS = re.compile(r"\b(?:lead|head|vp|vice president)\b", re.I)
#: Employers use these for the same work: "IT Support Officer", "IT Support Specialist".
#: Such titles are related when they name the same field, and only then.
_STAFF = frozenset("officer specialist executive representative associate agent".split())
#: The most such a title gets: shown as a partial match, never as the role itself.
_ANOTHER_AT_MOST = 0.4
#: Administers computers or a programme, not an office.
_SYSTEMS = re.compile(
    r"\b(?:systems?|databases?|network|server|salesforce|cloud|programs?|programmes?) administrat"
)

#: What a "project manager" builds or installs. That one is a construction manager (O*NET
#: 11-9021) and manages no product. Without such a word the two names are often one job.
_TRADES = re.compile(
    r"\b(?:construction|contractor|main con|buildings?|civil|electrical|mechanical|m ?& ?e|e ?& ?m"
    r"|acmv|hvac|plumbing|hdb|bto|condo|landed|fit[ -]?out|renovation|interiors?|estates?|housing"
    r"|multifamily|rental|bridges|viaduct|tunnel|mrt|geotechnical|mining|quarry|oil|gas|pipeline"
    r"|solar|lighting|surveillance|cctv|low voltage|clean ?room|industrial|manufacturing"
    r"|relocation|reinstatement|resident engineer|project engineer|site manager|capital development|data ?cent(?:er|re)s?|clinical"
    r"|safety|maintenances?)\b",
    re.I,
)
#: "Accounts Executive" keeps the books; "Account Executive" sells. The plural decides, unless
#: the title says that the accounts are customers.
_BOOKS = re.compile(
    r"\baccounts (?=(?:executive|officer|assistant)s?\b)|\baccounts?(?= cum\b)|(?<=\bcum )accounts?\b"
)
_CUSTOMERS = re.compile(
    r"\b(?:key|strategic|major|global|national|named|enterprise|commercial|corporate) accounts\b"
    r"|\b(?:sales|saas|b2b|clients?|customers?|business development)\b"
)
_BOSS = (
    r"(?:md|ceo|coo|cfo|chair(?:man|woman|person)?|managing director|director|president|principal"
    r"|founder|registrar|head ?teacher|minister|partner)"
)
#: Who works for one person at the top is an executive assistant under another name (O*NET
#: 43-6011). A company, legal or medical secretary is not.
_SECRETARY = re.compile(
    rf"\bsecretary to (?:the |our )?{_BOSS}\b|\b{_BOSS}['’]?s secretary\b"
    r"|\b(?:confidential|private|personal|management) secretary\b"
)
#: "PA" is also a state and a physician assistant.
_PA = re.compile(r"\bpa(?= (?:to|cum)\b)|(?<=assistant / )pa\b|(?<=['’]s )pa\b")
_COMPANY_SECRETARY = re.compile(r"\b(?:company|corporate) secretar")
_GUESTS = re.compile(r"\b(?:butler|guests?|hotel|concierge)\b.*\bservice desk\b")
#: How somebody is hired, not what they do.
_HIRING = re.compile(r"\bblind recruitment\b|\brecruitment (?:of|board)\b")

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


@lru_cache(maxsize=8192)
def _read(title: str) -> str:
    """The title for matching, with the names that only their context explains written out."""
    text = _HIRING.sub(" ", title.casefold())
    if not _CUSTOMERS.search(text):
        text = _BOOKS.sub(lambda m: "bookkeeper" + " " * m[0].endswith(" "), text)
    text = _PA.sub("personal assistant", _SECRETARY.sub("executive secretary", text))
    return text.replace("service desk", "") if _GUESTS.search(text) else text


def _named_first(wanted: frozenset[str], job_title: str) -> str:
    """The part of the title that names the role. In "Sales Representative - Digital
    Marketing Services" that is what stands before the dash: the rest names no position."""
    first, *rest = re.split(r"\s[-–—]\s|:\s", job_title, maxsplit=1)
    role = role_words(first)
    if not rest or not role & POSITIONS or not role - POSITIONS - QUALIFIERS:
        return job_title
    return job_title if role & wanted or role_words(rest[0]) & POSITIONS else first


def _name(word: str) -> str:
    """The word that stands for everything with this meaning."""
    family = _BY_WORD.get(word) or _BY_WORD.get(singular(word))
    return family[0] if family else singular(word)


@lru_cache(maxsize=8192)
def role_words(title: str) -> frozenset[str]:
    names = {_name(word) for word in _WORD.findall(join_phrases(title))}
    return frozenset(names - FILLER - _RANKS)


def _manages_something_else(wanted: frozenset[str], job_title: str) -> bool:
    """ "Customer Success Manager, Product" for a product manager: the word before "manager"
    says what is managed. "Manager, Product" and "Regional Manager, Sales" leave it open."""
    field = wanted - POSITIONS
    if "manager" not in wanted or not field:
        return False
    names = [_name(w) for w in _WORD.findall(join_phrases(job_title))]
    names = [n for n in names if n not in FILLER | _RANKS]
    found = False
    for at, name in enumerate(names):
        if name == "manager":
            before = names[:at]
            if field & set(before) or not set(before) - (QUALIFIERS - {"business"}) - {
                "assistant",
                "associate",
            }:
                return False
            found = True
    return found


@lru_cache(maxsize=8192)
def similarity(preferred: str, job_title: str) -> float:
    """How well a job's title fits a target title: 0 when it is another role, 1 when it is
    the same one. Discounted when the job's title has many words of its own."""
    if preferred.strip() and preferred.strip().casefold() == job_title.strip().casefold():
        return 1.0
    preferred, job_title = _read(preferred), _read(job_title)
    wanted, have = role_words(preferred), role_words(job_title)
    if not wanted or not have:
        return 0.0
    field = wanted - POSITIONS
    if field:  # "web developer" is "web engineer"; a "developer" is not any engineer.
        same = {"engineer", "developer"}
        if wanted & same and have & same:
            have = (have - same) | (wanted & same)
    if 2 * len(field & have) < len(field):
        return 0.0
    # "Product Lead" names who leads: the product's designer or counsel does not.
    if not wanted & POSITIONS and _LEADS.search(preferred) and have & POSITIONS:
        if not have & {"manager", "director", "owner"}:
            return 0.0
    core = field - QUALIFIERS
    if core and not core & have:
        return 0.0
    here, there = wanted & POSITIONS, have & POSITIONS
    # A director is a manager at another level; how far apart the levels are counts elsewhere.
    leads = {"manager", "director"}
    if here and there and not here & there and not (field and here & leads and there & leads):
        return 0.0
    if "administrator" in wanted and _SYSTEMS.search(job_title.casefold()):
        if not _SYSTEMS.search(preferred.casefold()):
            return 0.0
    if "manager" in wanted and not there and re.search(r"\bintern(?:ship)?s?\b", job_title):
        return 0.0
    if "secretary" in wanted and _COMPANY_SECRETARY.search(job_title):
        if not _COMPANY_SECRETARY.search(preferred):
            return 0.0  # Answers for the company's legal duties.
    if not wanted & role_words(_named_first(wanted, job_title)):
        return 0.0
    if _manages_something_else(wanted, job_title):
        return 0.0
    if wanted & _PRACTISED and (have - wanted) & _OTHER_WORK:
        return 0.0
    common = wanted & have
    if not common or (common < wanted and not field and common <= _STAFF | {"assistant"}):
        return 0.0  # A "Library Officer" is no "Administrative Officer".
    if len(wanted) > 1 and wanted <= _STAFF | {"assistant"}:
        # An "Executive Assistant" is no "Sales Executive" and no "Assistant Executive Officer".
        words = r"[\s-]+".join(map(re.escape, _WORD.findall(preferred.casefold())))
        if not re.search(rf"\b{words}s?\b", job_title.casefold()):
            return 0.0
    # "Sales Director" for a "Sales Manager": the position counts half, whatever else is there.
    fit = float(len(common))
    if here & leads and there & leads and not here & there:
        fit += 0.5 if field & role_words(job_title.partition("(")[0]) else 0.0
    score = fit / len(wanted) * (0.7 + 0.3 * fit / len(have))
    shift = _ANOTHER.search(join_phrases(job_title))
    if shift and not role_words(shift[0]) <= wanted:
        return min(score, _ANOTHER_AT_MOST)
    return score


def different_kinds(one: str, other: str) -> bool:
    """Whether both titles name a kind of software work, and not the same."""
    here, there = role_words(one), role_words(other)
    named = [
        {i for i, kind in enumerate(_KINDS) if words & kind} if "fullstack" not in words else set()
        for words in (here, there)
    ]
    return all(named) and not named[0] & named[1]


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


# --- level 2: closely related roles --------------------------------------------------------

#: Level 2. Each line is one occupation under the titles employers use for it, so whoever
#: does one can apply for the others as they are. Working beside a role, reporting to it, in
#: the same department, more senior or in need of another licence is not enough.
_GROUPS: tuple[tuple[str, ...], ...] = (
    ("product manager", "product owner", "product lead"),
    ("product manager", "project manager"),  # named by the owner
    ("project manager", "program manager", "programme manager", "project lead",
     "delivery manager"),
    ("executive assistant", "personal assistant", "virtual assistant", "executive secretary",
     "executive administrator assistant"),
    ("office manager", "administrator manager"),
    ("supply chain manager", "logistics manager"),
    ("supply chain officer", "logistics officer"),
    ("procurement officer", "procurement specialist", "purchasing officer",
     "purchasing specialist", "purchaser"),
    ("procurement manager", "purchasing manager"),
    ("administrator assistant", "administrator officer", "office assistant",
     "administrator secretary", "administrator coordinator", "administrator support",
     "clerical officer", "clerical assistant"),
    ("receptionist", "front desk"),
    ("customer service", "customer support", "customer care", "client service",
     "client support", "call center", "call centre", "customer experience associate",
     "customer experience officer", "customer experience representative", "customer experience specialist"),
    ("data analyst", "bi analyst", "reporting analyst", "insight analyst",
     "analytics specialist"),
    ("ml engineer", "ai engineer"),
    ("applied scientist", "ml scientist", "data scientist"),
    ("data engineer", "etl developer"),
    ("web engineer", "frontend engineer"),
    ("frontend engineer", "ui engineer"),
    ("blockchain engineer", "web3 engineer", "smart contract engineer", "solidity engineer"),
    ("mobile engineer", "android engineer"),
    ("mobile engineer", "ios engineer"),
    ("mobile engineer", "flutter engineer"),
    ("devops engineer", "site reliability engineer", "sre", "platform engineer"),
    ("cloud engineer", "infrastructure engineer"),
    ("network administrator", "network engineer"),
    ("it support", "help desk", "helpdesk", "service desk", "desktop support",
     "technical support", "it technician", "support technician"),
    ("security engineer", "cybersecurity engineer", "information security engineer"),
    ("security analyst", "cybersecurity analyst", "soc analyst", "information security analyst"),
    ("qa engineer", "qa analyst", "qa tester", "test engineer", "software tester",
     "test automation"),
    ("accountant", "bookkeeper"),
    ("bookkeeper", "accounts clerk", "accounting clerk"),
    ("finance manager", "financial controller"),
    ("payroll officer", "payroll specialist"),
    ("financial analyst", "finance analyst"),
    ("sales representative", "sales executive", "sales consultant", "account executive",
     "sales development representative", "sales agent",
     "sales marketing officer", "sales and marketing officer", "sales marketing executive",
     "sales and marketing executive"),
    ("sales executive", "business development executive", "business development representative",
     "business development officer", "business development associate"),
    ("sales manager", "business development manager"),
    ("marketing specialist", "marketing executive", "marketing officer"),
    ("social media manager", "social media specialist", "social media officer",
     "social media strategist", "social media executive", "social media coordinator",
     "community manager"),
    ("digital marketing", "performance marketing", "paid media", "ppc"),
    ("content writer", "copywriter"),
    ("technical writer", "documentation specialist", "documentation writer"),
    ("graphic designer", "visual designer"),
    ("product designer", "ux designer", "interaction designer"),
    ("ui designer", "ux designer"),
    ("recruiter", "talent acquisition"),
    ("hr officer", "hr generalist", "hr specialist", "people officer",
     "people operations specialist"),
    ("hr manager", "people manager", "people operations manager", "people and culture manager"),
    ("caregiver", "care assistant", "healthcare assistant"),
    ("doctor", "medical officer"),
    ("pharmacy technician", "pharmacy assistant"),
    ("teacher", "educator", "tutor"),
    ("dispatch rider", "delivery rider", "courier"),
    ("lawyer", "legal counsel", "legal officer"),
    ("waiter", "waitress"),
    ("store assistant", "shop assistant", "retail assistant", "sales associate"),
    ("security guard", "security officer"),
    ("electrician", "electrical technician"),
)  # fmt: skip

#: Kinds of work a "software engineer" does. Each is close to the general title, not to the
#: others: who looks for backend work did not ask for frontend jobs.
_GROUPS += tuple(
    ("software engineer", f"{kind} engineer")
    for kind in ("backend", "frontend", "fullstack", "web", "mobile", "application")
)
#: The owner's example: Python Developer is related to Software Engineer.
_GROUPS += tuple(
    ("software engineer", f"{language} engineer")
    for language in ("python", "java", "javascript", "typescript", "golang", "php", "ruby",
                     "rust", "kotlin", "react", "node")
)  # fmt: skip

# --- level 3: another title, but the advert describes the role's work ----------------------

#: Level 3. What the holder of the role answers for, in the words adverts use. A role is
#: listed only once its duties were checked against real adverts; for all others there is no
#: level 3. The name of the role itself is no duty: "you support our product manager".
DUTIES: dict[str, tuple[str, ...]] = {
    "product manager": (
        "product roadmap", "product strategy", "product vision", "product requirements",
        "product backlog", "product discovery", "product lifecycle", "user stories",
    ),
    "project manager": (
        "project plan", "project scope", "project schedule", "project timeline",
        "project budget", "project deliverables", "project risks", "project status",
        "project milestones", "project governance",
    ),
}  # fmt: skip
#: So many different duties of the role must be in the advert.
DUTIES_NEEDED = 3


def described_roles(text: str) -> tuple[str, ...]:
    """The roles named in a title or a search whose work can be recognised in an advert."""
    return tuple(role for role, _ in related_roles(text) if role in DUTIES)


def _pattern(role: str) -> str:
    return "[^[:alnum:]]+".join(spellings(w, alone=False) for w in join_phrases(role).split())


def _compiled(role_patterns: list[str]) -> re.Pattern[str]:
    joined = whole("(" + "|".join(role_patterns) + ")")
    joined = joined.replace("[^[:alnum:]]", r"[\W_]")
    return re.compile(joined, re.I)


_NEAR: dict[str, tuple[str, ...]] = {}
for _group in _GROUPS:
    for _role in _group:
        _known = _NEAR.get(_role, ())
        _NEAR[_role] = tuple(dict.fromkeys((*_known, *(r for r in _group if r != _role))))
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


@lru_cache(maxsize=8192)
def _staff_fields(title: str) -> frozenset[tuple[str, ...]]:
    """What stands before "officer", "specialist" and the like: the field of the work."""
    fields = set[tuple[str, ...]]()
    for part in re.split(r"[^\w\s'’+#.-]+|\s[-–—]\s", join_phrases(title)):
        field = list[str]()
        for name in map(_name, _WORD.findall(part)):
            if name in _STAFF:
                if set(field) - QUALIFIERS:
                    fields.add(tuple(field))
                field = []
            elif name not in _RANKS:
                field.append(name)
    return frozenset(fields)


@lru_cache(maxsize=2048)
def _related_pattern(preferred: str) -> re.Pattern[str] | None:
    near = [_pattern(role) for _, others in related_roles(preferred) for role in others]
    # "IT Support Officer" and "IT Support Engineer": the known name, which has no position.
    near += [
        _pattern(role)
        for role, _ in related_roles(preferred)
        if " " in role and not role_words(role) & POSITIONS
    ]
    return _compiled(near) if near else None


def is_related(preferred: str, job_title: str) -> bool:
    """Whether the job's title names a role close to the target title."""
    preferred, job_title = _read(preferred), _read(job_title)
    wanted_words, have = role_words(preferred), role_words(job_title)
    for product, project, title in (
        (wanted_words, have, job_title),
        (have, wanted_words, preferred),
    ):
        if "product" in product - project and "project" in project - product:
            if _TRADES.search(title):
                return False
    pattern = _related_pattern(preferred)
    if pattern is not None and pattern.search(_named_first(wanted_words, job_title)):
        return True
    wanted = _staff_fields(preferred)
    return bool(wanted) and not wanted.isdisjoint(_staff_fields(job_title))

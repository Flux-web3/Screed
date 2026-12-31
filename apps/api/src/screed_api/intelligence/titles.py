"""What a job title says about the kind of work and the level (D-176).

Pure functions over a throw-away, normalised copy of the title. The title itself is
never changed or stored a second time. Three questions, kept apart:

* :func:`read_function` — which of our job functions the work belongs to;
* :func:`read_seniority` — which level the title *states*. Nothing is concluded from
  years of experience, pay or a bare "Manager", which names a role and not a level;
* :func:`role_fields` — which narrower field ("software", "civil", …) a title names, so
  that matching can tell related work from work that only shares the word "engineer".

"Not one of our functions" and "cannot tell" are both answers, and different ones.

Changing a rule changes stored results: bump ``CLASSIFIER_VERSION``.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

from screed_api.intelligence.taxonomy import SENIORITY_LEVELS

#: Why a value is missing (``field_provenance.<field>.reason``).
NOT_STATED = "not_stated"
OUTSIDE_VOCABULARY = "outside_vocabulary"
SOURCE_NOT_SUPPORTED = "source_label_not_supported"


@dataclass(frozen=True)
class Reading:
    value: str | None = None
    #: Further values the title states just as plainly.
    also: tuple[str, ...] = ()
    confidence: float = 0.0
    rule: str = ""
    reason: str = NOT_STATED


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.X)


def normalise(title: str) -> str:
    """Lower case, without accents, with plain dashes and single spaces."""
    text = unicodedata.normalize("NFKD", title)
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    text = re.sub(r"[\u2010-\u2015\u2212]", "-", text)
    return re.sub(r"\s+", " ", text).strip()


_BRACKETS = re.compile(r"\([^()]*\)|\[[^\[\]]*\]")
_PART = re.compile(r"\s+-+\s+|\s*[,|•]\s*|\s+-+$|:\s+")


def _parts(text: str) -> list[str]:
    """The role first, then what follows a spaced dash, comma or bar. No brackets."""
    return [p for p in (p.strip(" -") for p in _PART.split(_BRACKETS.sub(" ", text))) if p]


# --- work that is none of our functions ------------------------------------------------

#: Roles outside our functions whatever else the title names: a "Software Engineering
#: Trainer" teaches. Tested on the last word of the role, so "Nurse Recruiter" is not one.
_OUTSIDE_NOUN = _rx(
    r"""\b(teachers?|lecturers?|professors?|professur|tutors?|instructors?|trainers?|coach(es)?
    |nurses?|midwi(fe|ves)|doctors?|physicians?|surgeons?|dentists?|therapists?|pharmacists?
    |psychologists?|counsell?ors?|drivers?|riders?|chefs?|cooks?|waiters?|waitress(es)?
    |bar(man|tenders?)|cleaners?|janitors?|housekeepers?|guards?|gate(man|men)|technologists?
    |librarians?|presenters?|receptionists?|secretar(y|ies)|rn|lpn|carers?|caregivers?)$"""
)
_OUTSIDE_PHRASE = _rx(
    r"""\b(teacher\ of|professor\ (of|in)|lecturer\ in|residency\ training
    |sales\ drivers?
    |data\ (entry|collectors?|capturers?|encoders?)
    |(teaching|graduate|personal|executive|admin|administrative|virtual|office|class|nursery
      |laboratory|library|learning\ support|special)\ (assistants?|assiastants?)
    |(health\ ?care|care|learning)\ support\ (worker|assistant)s?
    |(video|audio|graphic|film|photo)\ editors?)\b"""
)
#: The role is said; what follows ("Assistant - Bookkeeping Support") is only its setting.
_NO_FURTHER = _rx(r"\bassistants?$|\b(adviser|advisor|general\ manager)\b")
#: "Lecturer in Marketing", "Driver for Sales": the role stands before the small word.
_SMALL_WORD = re.compile(r"\s(?:in|of|for|to|with|at|till|mit|cum|and|&)\s")
_GRADE = re.compile(r"(?:\s+(?:[ivx]+|\d+|#\S+))+$")


def _head(role: str) -> str:
    # A slash joins two roles ("Secretary / Legal Adviser"): the last one counts.
    return _GRADE.sub("", _SMALL_WORD.split(role)[0]).strip(" /")


def _outside(role: str) -> bool:
    """The role itself is none of the office and technology functions below."""
    return bool(_OUTSIDE_NOUN.search(_head(role)) or _OUTSIDE_PHRASE.search(role))


#: Which function such a role has, when it has one (D-181). Tested on the last word of the
#: role first, then on the whole of it. A presenter or a librarian has none.
_BY_ROLE: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "education",
        _rx(
            r"""\b(teachers?|lecturers?|professors?|professur|tutors?|instructors?
            |(?<!\bai\ )trainers?)$
            |\b(teacher\ of|professor\ (of|in)|lecturer\ in
               |(teaching|graduate|class|nursery|learning\ support)\ (assistants?|assiastants?)
               |learning\ support\ (worker|assistant)s?)\b"""
        ),
    ),
    (
        "healthcare",
        _rx(
            r"""\b(nurses?|midwi(fe|ves)|doctors?|physicians?|surgeons?|dentists?|therapists?
            |pharmacists?|psychologists?|rn|lpn|carers?|caregivers?)$
            |\b(residency\ training|(health\ ?care|care)\ support\ (worker|assistant)s?)\b"""
        ),
    ),
    ("transport", _rx(r"\b(drivers?|riders?)$|\bsales\ drivers?\b")),
    (
        "hospitality",
        _rx(r"\b(chefs?|cooks?|waiters?|waitress(es)?|bar(man|tenders?)|housekeepers?)$"),
    ),
    ("facilities", _rx(r"\b(cleaners?|janitors?|guards?|gate(man|men))$")),
    (
        "administration",
        _rx(
            r"""\b(receptionists?|secretar(y|ies))$
            |\b(data\ (entry|capturers?|encoders?)
               |(personal|executive|admin|administrative|virtual|office)\ (assistants?|assiastants?))\b"""
        ),
    ),
)


def _function_by_role(role: str) -> str | None:
    head = _head(role)
    for value, pattern in _BY_ROLE:
        if pattern.search(head):
            return value
    return next((value for value, pattern in _BY_ROLE if pattern.search(role)), None)


# --- functions -------------------------------------------------------------------------

#: First match wins: names of whole roles before single words.
_FUNCTIONS: tuple[tuple[str, str, float, re.Pattern[str]], ...] = (
    (
        "people",
        "title:people",
        0.7,
        _rx(
            r"""\b(recruit(er|ers|ment|ing)|talent\ (acquisition|partner|manager|specialist)
            |(?<![/\d])(?<!\d-)(?<!\d\ )hr|human\ (resources?|capital)|people\ (operations|partner|ops|manager|lead)
            |people\ and|head\ of\ (people|talent)|payroll|benefits\ manager)\b
            |\bpeople\ &"""
        ),
    ),
    ("marketing", "title:marketing", 0.7, _rx(r"\bproduct\ marketing\b")),
    ("sales", "title:sales_engineer", 0.7, _rx(r"\b(pre-?)?sales\ engineers?\b")),
    ("sales", "title:sales", 0.7, _rx(r"\b(business|sales)\ develop(er|ment)\b")),
    (
        "product",
        "title:product",
        0.75,
        _rx(r"\bproduct\ (manager|owner|lead|management)s?\b|\bhead\ of\ product\b"),
    ),
    (
        "legal",
        "title:legal",
        0.7,
        _rx(
            r"""\b(legal|counsel|lawyers?|paralegal|attorney|solicitor|litigation|compliance
            |data\ (protection|privacy))\b|\b\w*jurist(er|en)?\b"""
        ),
    ),
    (
        "data",
        "title:data_role",
        0.75,
        _rx(
            r"""\bdata\ (?:(?!cent(?:er|re))\w+\ )?
                (engineer|scientist|analyst|architect|modell?er|science)\w*
            |\b(machine\ learning|ml|mlops|analytics\ engineer|business\ intelligence|bi)\b
            |\b(datos|datenanalyst\w*|dataingenjor)\b"""
        ),
    ),
    ("engineering", "title:design_engineer", 0.7, _rx(r"\bdesign\ (engineer|architect)s?\b")),
    ("design", "title:design", 0.7, _rx(r"\b(designers?|ux|ui|disenador\w*)\b")),
    (
        "engineering",
        "title:engineering",
        0.7,
        _rx(
            r"""\b(engineers?|engineering|developers?|devops|devsecops|sre|qa|programmers?
            |architects?|software|sysops|abap|full-?\ ?stack|front-?\ ?end|back-?\ ?end)\b
            |\b(software|web|hardware|java|system)-?(entwickl|utveckl|architekt|ingenieur)\w*
            |\b(entwickler|desarrollador|desenvolvedor|developpeu|programador|\w*utvecklare|ingenier[oa]
               |ingenieur|fachinformatik|wirtschaftsinformatik|systemadministrat)\w*
            |\b\w+ingenjor\w*
            |\b(systems?|network|database|cloud|azure|linux|windows|jira|atlassian|application|it)
               \ administrat\w+
            |\bit-?\ ?(support|security|sicherheit|consultant|specialist|technician|techniker
               |service|servicetechniker|system)\w*
            |\b((cyber|information)\ ?security|it-infrastruktur|penetration\ test\w*|pentest\w*|chief\ technology\ officer|cto
               |sap|dynamics\ 365|erp\ systems|enterprise\ security|robotics|soporte\ de\ redes
               |workload\ operations)\b"""
        ),
    ),
    (
        "data",
        "title:data",
        0.65,
        _rx(r"\bdata\b(?!\ (cent(er|re)|management\ and\ evaluation))|\banalytics\b"),
    ),
    ("design", "title:design_word", 0.65, _rx(r"\bdesign\b")),
    (
        "marketing",
        "title:marketing",
        0.7,
        _rx(
            r"""\b(marketing|(digital|field)\ marketers?|marketers?|seo|ppc|growth|brand
            |social\ media|paid\ (media|search|social)|meta\ ads)\b"""
        ),
    ),
    (
        "customer_success",
        "title:customer_success",
        0.7,
        _rx(
            r"""\b(customer|client)\ (success|support|service|services|care|experience|relations?
               |relationship)\b"""
        ),
    ),
    (
        "sales",
        "title:sales",
        0.7,
        _rx(
            r"""\b(sales|telesales|account\ (executive|manager|director|development)
            |territory\ manager)\b"""
        ),
    ),
    (
        "finance",
        "title:finance",
        0.7,
        _rx(
            r"""\b(finance|financial|accountants?|accounting|accounts?\ (payable|receivable)
            |accounts\ (executive|officer|assistant)|bookkeep\w*|audit|auditors?|tax|treasury
            |budget\ analyst|sox|internal\ controls?|(finance|financial|group|cost|credit)
               \ controller|fp&a|ekonom)\b"""
        ),
    ),
    (
        "writing",
        "title:writing",
        0.65,
        _rx(r"\b(writers?|copywrit\w+|editors?|content|journalists?|reporters?|redakt\w+)\b"),
    ),
    (
        "customer_success",
        "title:support",
        0.6,
        _rx(
            r"""\b(help|service|support)\ ?desk\b
            |\b(email|chat|product|technical|field|call\ cent(er|re))\ support\b
            |\bsupport\ (specialist|agent|representative|advocate|associate|executive|manager
               |lead|team|technician|consultant)s?\b"""
        ),
    ),
    (
        "operations",
        "title:operations",
        0.65,
        _rx(r"\b(operations?|logistics|supply\ chain|ops|procurement)\b"),
    ),
)
#: Work that only a word in the title places, tried after everything above, so that a
#: "Medical Sales Representative" stays in sales (D-181).
_BY_WORD: tuple[tuple[str, str, float, re.Pattern[str]], ...] = (
    (
        "trades",
        "title:trades",
        0.65,
        _rx(
            r"""\b(electricians?|plumbers?|welders?|carpenters?|masons?|bricklayers?|tilers?
            |mechanics?|machinists?|painters?|fitters?|tailors?|handym(an|en)
            |(ac|hvac|refrigeration|maintenance|mechanical|electrical|mechatronics?|automotive
              |aircraft|generator|instrumentation|field\ service)\ technicians?
            |maintenance\ (officer|personnel|supervisor|specialist|worker|engineer)s?)\b"""
        ),
    ),
    (
        "healthcare",
        "title:healthcare",
        0.65,
        _rx(
            r"""\b(nurs(e|es|ing)|medical\ (officers?|directors?|laborator\w+|imaging|specialists?|assistants?)
            |clinical|clinicians?|pharmac(y|ists?)|physiotherap\w+|optometrists?|opticians?
            |radiograph\w+|dental|audiologists?|dieti(c|t)ians?|paediatric\w*|pediatric\w*
            |gynaecologist|ophthalmologist|health\ (assistant|attendant|extension\ worker)s?
            |chew|phlebotomists?|psycholog\w*|psykolog\w*|nutritionists?
            |(dental|ophthalmic|optical|medical\ laboratory)\ (technologist|technician)s?
            |patient\ care|care\ (assistant|worker|home)s?)\b"""
        ),
    ),
    (
        "education",
        "title:education",
        0.65,
        _rx(
            r"""\b(teaching|teachers?|head\ ?teachers?|school|schools|academics?|montessori|eyfs
            |vice\ principal|kindergarten)\b"""
        ),
    ),
    (
        "hospitality",
        "title:hospitality",
        0.65,
        _rx(
            r"""\b(chefs?|baristas?|mixologists?|bakers?|kitchen|restaurants?|catering|hotels?
            |wait\ staff|lounge\ manager|f&b|porters?|housekeeping|food\ and\ beverage)\b"""
        ),
    ),
    (
        "transport",
        "title:transport",
        0.65,
        _rx(r"\b(drivers?|couriers?|dispatch\ (rider|driver)s?|forklift|truck|messengers?)\b"),
    ),
    (
        "facilities",
        "title:facilities",
        0.65,
        _rx(
            r"""\b(cleaners?|cleaning|janitorial|facilit(y|ies)\ (manager|officer|technician|supervisor)s?
           |fumigat\w+|caretakers?
            |security\ (guard|officer|supervisor)s?)\b"""
        ),
    ),
    (
        "administration",
        "title:administration",
        0.65,
        _rx(
            r"""\b(admin|administrative|administration|receptionists?|clerks?|clerical
            |front\ (office|desk)|office\ (manager|administrator|coordinator|assistant)s?
            |(executive|personal)\ assistants?|secretar(y|ies)|store\ ?keepers?|registrar)\b"""
        ),
    ),
)
#: "Sales & Marketing", "Digital Marketer / Content Creator": both, equally.
_JOINT = re.compile(r"\s*(?:/|&|\+|\band\b|\bund\b)\s*")
#: Roles that belong to two functions by what they are.
_BOTH = {"title:data_role": ("engineering", re.compile(r"\bengineer(?:ing|s)?\b"))}


def _first(text: str) -> tuple[str, str, float] | None:
    for value, rule, confidence, pattern in _FUNCTIONS:
        if pattern.search(text):
            return value, rule, confidence
    return None


def read_function(title: str) -> Reading:
    text = normalise(title)
    parts = _parts(text) or [text]
    for index, part in enumerate(parts):
        if _outside(part):
            if field := _function_by_role(part):
                # "Administrative Assistant / Accountant" is the second one too.
                pieces = (p for p in _JOINT.split(part) if not _outside(p))
                also = dict.fromkeys(f[0] for f in map(_first, pieces) if f)
                return Reading(field, tuple(also)[:2], 0.7, "title:role")
            return Reading(rule="title:outside", reason=OUTSIDE_VOCABULARY)
        found = _first(part)
        if found is None:
            if _NO_FURTHER.search(part):
                break
            continue
        value, rule, confidence = found
        also = []
        for piece in _JOINT.split(part):
            other = _first(piece)
            if other and other[0] != value and other[0] not in also and not _outside(piece):
                also.append(other[0])
        if rule in _BOTH and _BOTH[rule][1].search(part) and _BOTH[rule][0] not in also:
            also.append(_BOTH[rule][0])
        # What follows the role is weaker evidence than the role itself.
        return Reading(value, tuple(also[:2]), confidence - (0.1 if index else 0.0), rule)
    for index, part in enumerate(parts):
        for value, rule, confidence, pattern in _BY_WORD:
            if pattern.search(part):
                return Reading(value, (), confidence - (0.1 if index else 0.0), rule)
    return Reading()


# --- seniority -------------------------------------------------------------------------

#: Someone else's level, or a word that is no level here.
_NOT_A_LEVEL = _rx(
    r"""\b(assistant|secretary|adviser|advisor|pa)\ (to|of)\ .*
    |\boffice\ of\ .*
    |\bnon-?\ ?executive\ director\b
    |\blead\ gen(eration)?\b
    |\bsenior\ (living|care|citizens?|secondary|home)\b
    |\bgraduate\ (school|studies|admissions?|recruit\w*|program\w*\ manager)\b
    |\b(vice|school)[\ -]principal\b"""
)
_TECHNICAL = r"(engineer|developer|scientist|designer|architect|researcher|programmer|sre|analyst)"
#: Highest level first: next to each other the higher one counts ("Senior Director").
_LEVELS: tuple[tuple[str, float, re.Pattern[str]], ...] = (
    (
        "executive",
        0.8,
        _rx(
            r"""\b(head\ of|directors?|s?vp|evp|vice\ president|chief\ (of|executive)
            |chief\ (\w+\ ){1,2}officer|(ceo|cfo|coo|cto|cmo|cio|chro)(?!-\w))\b|^head$|\bunit\ head\b"""
        ),
    ),
    (
        "principal",
        0.8,
        _rx(
            rf"""\bprincipal(\(e\))?\ (?!at\b|of\b|in\b)\w|\bprincipal\(e\)
            |^principal(?=/)|^staff(?=/)
            |\bstaff\ ([\w+#.&/-]+\ ){{0,4}}?(product\ manager|{_TECHNICAL})"""
        ),
    ),
    (
        "lead",
        0.75,
        _rx(
            r"""\blead\b|\bteam-?\ ?lead(er)?s?\b|\b(team|gruppen|abteilungs)-?leit(er|ung|erin)\b
            |^leiter(in)?\b|\b(software\ )?engineering\ manager\b"""
        ),
    ),
    ("mid", 0.8, _rx(r"\bsemi-?\ ?senior\b|\bmid(dle)?-?\ ?level\b|\bintermediate\b|\bpleno\b")),
    ("senior", 0.85, _rx(r"\b(senior|snr|sr)\b")),
    (
        "junior",
        0.8,
        _rx(
            r"""\b(junior|jnr|jr|entry-?\ ?level|graduate|trainee|apprentice|no\ experience
            |ausbildung|duales\ studium|nysc)\b"""
        ),
    ),
    (
        "intern",
        0.9,
        _rx(r"\b(intern|interns|internship|praktik\w+|practicante|werkstudent\w*|siwes)\b"),
    ),
)
#: "Senior/Principal", "Senior - Lead", "Mid to Senior": a range, not one level.
_LEVEL_WORD = r"(?:mid|intermediate|senior|sr\.?|staff|lead|principal|junior|jr\.?|intern)"
_RANGE_DASH = re.compile(rf"\b({_LEVEL_WORD})\s*(?:-+|\bto\b|\bor\b)\s*(?={_LEVEL_WORD}\b)")
_ALTERNATIVE = re.compile(r"\s*/\s*|\s+or\s+")


def _level(text: str) -> tuple[str, float] | None:
    if "intern" in text or "prakti" in text or "werkstudent" in text or "siwes" in text:
        if _LEVELS[-1][2].search(text):  # "Senior Living Intern", "Executive Intern"
            return "intern", _LEVELS[-1][1]
    for value, confidence, pattern in _LEVELS:
        if pattern.search(text):
            return value, confidence
    return None


def _read_level(text: str) -> Reading | None:
    ranged = _RANGE_DASH.sub(r"\1/", text)
    ranged = re.sub(r"^(mid|senior|sr\.?|lead)/", r"\1 level/", ranged)
    found = [level for piece in _ALTERNATIVE.split(ranged) if (level := _level(piece))]
    if not found:
        return None
    levels = sorted({value for value, _ in found}, key=SENIORITY_LEVELS.index)
    if len(levels) == 1:
        return Reading(levels[0], (), found[0][1], f"title:{levels[0]}")
    # The advert takes people from the lower level on.
    return Reading(levels[0], tuple(levels[1:]), 0.6, "title:level_range")


def read_seniority(title: str) -> Reading:
    text = normalise(title)
    plain = _NOT_A_LEVEL.sub(" ", text)
    parts = _parts(plain)
    if len(parts) > 1 and re.fullmatch(_LEVEL_WORD, parts[0]):  # "Senior - Lead ABAP Engineer"
        parts[:2] = [f"{parts[0]}/{parts[1]}"]
    # The role first; then the brackets and what follows, for "(Entry-Level)" and the like.
    for piece in (*parts, *_BRACKETS.findall(plain)):
        if reading := _read_level(piece.strip("()[] ")):
            return reading
    return Reading()


_EXECUTIVE_ROLE = re.compile(r"\bexecutives?\b")


def contradicts_source(title: str, label: str) -> bool:
    """An "executive" label for a "Sales Executive" comes from the word, not the level."""
    return label == "executive" and _EXECUTIVE_ROLE.search(normalise(title)) is not None


# --- fields, for matching --------------------------------------------------------------

_FIELDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "software",
        _rx(
            r"""\b(software|programmers?|devops|full-?\ ?stack|front-?\ ?end|back-?\ ?end|web
               |mobile\ app|android|ios|python|java|javascript|typescript|golang|rust|php|ruby
               |kotlin|scala|react|vue|angular|node|django|laravel|flutter|\.net|c\#|c\+\+)
               (?=\W|$)(?!.*\b(sales|trainer|teacher|lecturer|recruiter|designer|tutor)\b)
            |\b(?<!business\ )(?<!sales\ )(?<!property\ )(?<!curriculum\ )developers?\b
            |\b(software|web|java)-?(entwickl|utveckl|architekt)\w*
            |\b(systemutvecklare|entwickler|desarrollador|desenvolvedor|developpeu)\w*"""
        ),
    ),
    (
        "civil",
        _rx(
            r"\b(civil|structural|construction|site(?!\ reliability)|highway|geotechnical)\ .*engineers?\b"
        ),
    ),
    ("electrical", _rx(r"\b(electrical|electronics?|instrumentation|power)\b.*\bengineers?\b")),
    ("mechanical", _rx(r"\b(mechanical|hvac|rotating|automotive|marine)\b.*\bengineers?\b")),
    ("assistance", _rx(r"\b(personal|executive|administrative|admin)\ assistants?\b")),
)
#: Fields of engineering other than software. ISCO-08 keeps them apart (25 and 214/215).
PHYSICAL_FIELDS = frozenset({"civil", "electrical", "mechanical"})


@lru_cache(maxsize=4096)
def role_fields(title: str) -> frozenset[str]:
    """The fields a title names; empty when it does not say ("Systems Engineer")."""
    role = (_parts(normalise(title)) or [""])[0]
    return frozenset(name for name, pattern in _FIELDS if pattern.search(role))

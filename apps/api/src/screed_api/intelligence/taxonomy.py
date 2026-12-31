"""Controlled vocabularies and deterministic classification rules.

Changing any rule here changes classifier output, so bump
``screed_api.intelligence.CLASSIFIER_VERSION``; the worker then reclassifies
jobs whose stored version differs.
"""

from __future__ import annotations

import re

SENIORITY_LEVELS = ("intern", "junior", "mid", "senior", "lead", "principal", "executive")
EMPLOYMENT_TYPES = ("full_time", "part_time", "contract", "temporary", "internship", "freelance")
WORK_MODES = ("remote", "hybrid", "on_site")
JOB_FUNCTIONS = (
    "engineering",
    "data",
    "design",
    "product",
    "marketing",
    "sales",
    "customer_success",
    "operations",
    "finance",
    "people",
    "legal",
    "writing",
    "healthcare",
    "education",
    "administration",
    "hospitality",
    "transport",
    "trades",
    "facilities",
)
SALARY_PERIODS = ("year", "month", "week", "day", "hour")

# --- explicit value normalization (source-supplied strings) ---------------


def _key(value: str) -> str:
    return re.sub(r"[\s_\-]+", " ", value.strip().casefold())


SENIORITY_ALIASES: dict[str, str] = {
    "intern": "intern",
    "internship": "intern",
    "entry": "junior",
    "entry level": "junior",
    "graduate": "junior",
    "junior": "junior",
    "jr": "junior",
    "associate": "junior",
    "mid": "mid",
    "mid level": "mid",
    "intermediate": "mid",
    "middle": "mid",
    "senior": "senior",
    "sr": "senior",
    "lead": "lead",
    "team lead": "lead",
    "staff": "principal",
    "principal": "principal",
    "director": "executive",
    "head": "executive",
    "vp": "executive",
    "executive": "executive",
    "c level": "executive",
}

EMPLOYMENT_TYPE_ALIASES: dict[str, str] = {
    "full time": "full_time",
    "fulltime": "full_time",
    "permanent": "full_time",
    "part time": "part_time",
    "parttime": "part_time",
    "contract": "contract",
    "contractor": "contract",
    "fixed term": "contract",
    "temporary": "temporary",
    "temp": "temporary",
    "seasonal": "temporary",
    "internship": "internship",
    "intern": "internship",
    "freelance": "freelance",
    "freelancer": "freelance",
}

SALARY_PERIOD_ALIASES: dict[str, str] = {
    "year": "year",
    "yearly": "year",
    "annual": "year",
    "annually": "year",
    "per year": "year",
    "yr": "year",
    "month": "month",
    "monthly": "month",
    "per month": "month",
    "week": "week",
    "weekly": "week",
    "day": "day",
    "daily": "day",
    "hour": "hour",
    "hourly": "hour",
    "per hour": "hour",
}

#: Deterministic annualization multipliers (documented in docs/DATABASE.md).
ANNUALIZATION = {"year": 1, "month": 12, "week": 52, "day": 260, "hour": 2080}


def normalize_alias(value: str | None, aliases: dict[str, str]) -> str | None:
    if not value:
        return None
    return aliases.get(_key(value))


# --- title/location inference rules ----------------------------------------
# (pattern, value, confidence, rule id). First match wins. Seniority and job function
# are read by ``titles.py``.

EMPLOYMENT_RULES: tuple[tuple[re.Pattern[str], str, float, str], ...] = (
    (re.compile(r"\b(intern|internship)\b", re.I), "internship", 0.7, "title:internship"),
    (re.compile(r"\bpart[- ]?time\b", re.I), "part_time", 0.7, "title:part_time"),
    (
        re.compile(r"\b(contract|contractor|fixed[- ]term)\b", re.I),
        "contract",
        0.6,
        "title:contract",
    ),
    (re.compile(r"\b(freelance|freelancer)\b", re.I), "freelance", 0.6, "title:freelance"),
    (re.compile(r"\bfull[- ]?time\b", re.I), "full_time", 0.6, "title:full_time"),
)

WORK_MODE_RULES: tuple[tuple[re.Pattern[str], str, float, str], ...] = (
    (re.compile(r"\bhybrid\b", re.I), "hybrid", 0.7, "text:hybrid"),
    (re.compile(r"\b(remote|work from home|wfh)\b", re.I), "remote", 0.7, "text:remote"),
    (re.compile(r"\b(on[- ]?site|in[- ]office)\b", re.I), "on_site", 0.6, "text:on_site"),
)

# --- skills ------------------------------------------------------------------
# canonical skill -> aliases (matched case-insensitively on word-like boundaries)

SKILLS: dict[str, tuple[str, ...]] = {
    "python": ("python",),
    "java": ("java",),
    "javascript": ("javascript",),
    "typescript": ("typescript",),
    "go": ("golang",),
    "rust": ("rust",),
    "c++": ("c++",),
    "c#": ("c#",),
    ".net": (".net", "dotnet"),
    "php": ("php",),
    "ruby": ("ruby",),
    "kotlin": ("kotlin",),
    "swift": ("swiftui", "swift programming"),
    "scala": ("scala",),
    "r": ("r programming",),
    "sql": ("sql",),
    "postgresql": ("postgresql", "postgres"),
    "mysql": ("mysql",),
    "mongodb": ("mongodb",),
    "redis": ("redis",),
    "react": ("react", "react.js", "reactjs"),
    "vue": ("vue", "vue.js"),
    "angular": ("angular",),
    "next.js": ("next.js", "nextjs"),
    "node.js": ("node.js", "nodejs"),
    "django": ("django",),
    "fastapi": ("fastapi",),
    "flask": ("flask",),
    "spring": ("spring boot", "spring framework"),
    "aws": ("aws", "amazon web services"),
    "gcp": ("gcp", "google cloud"),
    "azure": ("azure",),
    "docker": ("docker",),
    "kubernetes": ("kubernetes", "k8s"),
    "terraform": ("terraform",),
    "linux": ("linux",),
    "git": ("git",),
    "ci/cd": ("ci/cd",),
    "graphql": ("graphql",),
    "rest apis": ("rest api", "rest apis", "restful"),
    "machine learning": ("machine learning",),
    "deep learning": ("deep learning",),
    "pandas": ("pandas",),
    "spark": ("apache spark", "pyspark"),
    "tableau": ("tableau",),
    "power bi": ("power bi",),
    "excel": ("microsoft excel", "ms excel"),
    "figma": ("figma",),
    "user research": ("user research",),
    "seo": ("seo",),
    "salesforce": ("salesforce",),
    "hubspot": ("hubspot",),
    "jira": ("jira",),
    "agile": ("agile", "scrum"),
    "project management": ("project management",),
    "accounting": ("accounting",),
    "copywriting": ("copywriting",),
    "customer support": ("customer support",),
}


def skill_pattern(alias: str) -> re.Pattern[str]:
    return re.compile(r"(?<![\w+#.])" + re.escape(alias) + r"(?![\w+#])", re.I)


SKILL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (canonical, skill_pattern(alias)) for canonical, aliases in SKILLS.items() for alias in aliases
)

SKILL_ALIAS_INDEX: dict[str, str] = {
    alias.casefold(): canonical for canonical, aliases in SKILLS.items() for alias in aliases
} | {canonical.casefold(): canonical for canonical in SKILLS}

# --- description sections ----------------------------------------------------

SECTION_HEADERS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "preferred_qualifications",
        re.compile(r"^(nice[- ]to[- ]have|preferred|bonus|desirable|pluses?|good to have)\b", re.I),
    ),
    (
        "responsibilities",
        re.compile(
            r"^((key|main|job|core|primary|major|specific)?\s*(roles?\s*(and|&|/)\s*)?(responsibilities"
            r"|duties|accountabilities|tasks)|what you[’']?( wi)?ll (do|be doing)|your role|the role)\b",
            re.I,
        ),
    ),
    (
        "required_qualifications",
        re.compile(
            r"^((job|key|minimum|basic|essential|candidate|position|educational?|academic)?\s*"
            r"(requirements?|qualifications?)|required|must[- ]haves?|what you([’']ll)? (need|bring)"
            r"|who you are|what we([’']re| are) looking for|(skills|education|experience)( required)?"
            r"\s*((and|&|/|,)\s*(skills|experience|qualifications?|competenc(y|ies)|education))+"
            r"|person specifications?|candidate profile)\b",
            re.I,
        ),
    ),
)

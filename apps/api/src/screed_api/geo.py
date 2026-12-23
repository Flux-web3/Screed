"""Where a remote job's candidates may be based.

A source that states eligibility gives a label such as ``USA``, ``EMEA``,
``LATAM, Canada, USA`` or ``Anywhere``. :func:`parse_label` turns it into a
*scope* without guessing:

* ``worldwide``   — open to candidates anywhere;
* ``countries``   — only the listed countries;
* ``regions``     — the listed regions, plus any listed countries;
* ``unspecified`` — nothing stated, or a label SCREED does not fully
  recognise. Never treated as open to everyone or as a refusal.

Region membership is deliberately broad (Europe is the continent, not the EU):
a borderline country is shown the job rather than wrongly told it cannot apply.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

WORLDWIDE = "worldwide"
COUNTRIES = "countries"
REGIONS = "regions"
UNSPECIFIED = "unspecified"
SCOPES = (WORLDWIDE, COUNTRIES, REGIONS, UNSPECIFIED)

_EUROPE = frozenset(
    "AL AD AM AT AZ BY BE BA BG HR CY CZ DK EE FI FR GE DE GR HU IS IE IT XK LV LI LT LU MT "
    "MD MC ME NL MK NO PL PT RO RU SM RS SK SI ES SE CH TR UA GB VA GI GG JE IM FO AX".split()
)
_MIDDLE_EAST = frozenset("AE BH EG IL IQ IR JO KW LB OM PS QA SA SY TR YE".split())
_AFRICA = frozenset(
    "DZ AO BJ BW BF BI CV CM CF TD KM CG CD CI DJ EG GQ ER SZ ET GA GM GH GN GW KE LS LR LY MG "
    "MW ML MR MU MA MZ NA NE NG RW ST SN SC SL SO ZA SS SD TZ TG TN UG ZM ZW EH RE YT".split()
)
_LATAM = frozenset(
    "AR BO BR CL CO CR CU DO EC SV GT HN MX NI PA PY PE PR UY VE BZ GY SR GF HT JM TT BB BS".split()
)
_APAC = frozenset(
    "AU NZ JP KR KP CN HK MO TW MN IN PK BD LK NP BT MV AF SG MY ID PH TH VN KH LA MM BN TL PG FJ "
    "SB VU WS TO KI TV NR PW FM MH NC PF GU KZ KG TJ TM UZ".split()
)
#: region code → (label, member countries)
REGION_COUNTRIES: dict[str, tuple[str, frozenset[str]]] = {
    "africa": ("Africa", _AFRICA),
    "apac": ("APAC", _APAC),
    "emea": ("EMEA", _EUROPE | _MIDDLE_EAST | _AFRICA),
    "europe": ("Europe", _EUROPE),
    "latam": ("LATAM", _LATAM),
}

#: Country labels as job sources write them (casefolded) → ISO 3166-1 alpha-2.
#: Names that also mean something else (e.g. Georgia) are left out on purpose.
COUNTRY_LABELS: dict[str, str] = {
    "argentina": "AR", "australia": "AU", "austria": "AT", "belgium": "BE",
    "brazil": "BR", "bulgaria": "BG", "canada": "CA", "chile": "CL", "china": "CN",
    "colombia": "CO", "costa rica": "CR", "croatia": "HR", "cyprus": "CY",
    "czechia": "CZ", "denmark": "DK", "egypt": "EG", "estonia": "EE", "finland": "FI",
    "france": "FR", "germany": "DE", "ghana": "GH", "greece": "GR", "hong kong": "HK",
    "hungary": "HU", "india": "IN", "indonesia": "ID", "ireland": "IE", "israel": "IL",
    "italy": "IT", "japan": "JP", "kenya": "KE", "latvia": "LV", "lithuania": "LT",
    "malaysia": "MY", "mexico": "MX", "morocco": "MA", "netherlands": "NL",
    "new zealand": "NZ", "nigeria": "NG", "norway": "NO", "pakistan": "PK", "peru": "PE",
    "philippines": "PH", "poland": "PL", "portugal": "PT", "romania": "RO",
    "serbia": "RS", "singapore": "SG", "slovakia": "SK", "slovenia": "SI",
    "south africa": "ZA", "south korea": "KR", "spain": "ES", "sweden": "SE",
    "switzerland": "CH", "thailand": "TH", "türkiye": "TR", "turkey": "TR", "uae": "AE",
    "uk": "GB", "ukraine": "UA", "usa": "US", "vietnam": "VN",
}  # fmt: skip
_COUNTRY_NAMES = {
    code: label.upper() if label in ("uae", "uk", "usa") else label.title()
    for label, code in reversed(COUNTRY_LABELS.items())
}
_WORLDWIDE_LABELS = frozenset({"anywhere", "worldwide"})


@dataclass(frozen=True)
class Eligibility:
    scope: str
    countries: tuple[str, ...] = ()
    regions: tuple[str, ...] = ()


def parse_label(label: str | None) -> Eligibility:
    """The scope a comma-separated eligibility label states. One unrecognised
    part makes the whole label ``unspecified``: a partial reading could wrongly
    exclude someone the source meant to include."""
    parts = [" ".join(p.split()).casefold() for p in (label or "").split(",")]
    parts = [p for p in parts if p]
    if not parts:
        return Eligibility(UNSPECIFIED)
    countries: list[str] = []
    regions: list[str] = []
    worldwide = False
    for part in parts:
        if part in _WORLDWIDE_LABELS:
            worldwide = True
        elif part in REGION_COUNTRIES:
            regions.append(part)
        elif part in COUNTRY_LABELS:
            countries.append(COUNTRY_LABELS[part])
        else:
            return Eligibility(UNSPECIFIED)
    if worldwide:
        return Eligibility(WORLDWIDE)
    return Eligibility(
        REGIONS if regions else COUNTRIES,
        tuple(sorted(set(countries))),
        tuple(sorted(set(regions))),
    )


def country_name(code: str) -> str:
    return _COUNTRY_NAMES.get(code, code)


def regions_containing(countries: Iterable[str]) -> list[str]:
    wanted = set(countries)
    return sorted(key for key, (_, members) in REGION_COUNTRIES.items() if members & wanted)


def places(countries: Sequence[str], regions: Sequence[str], limit: int = 6) -> str:
    """Readable list of places, regions first ("LATAM, Canada, USA")."""
    names = [REGION_COUNTRIES[r][0] for r in regions if r in REGION_COUNTRIES]
    names += sorted(country_name(c) for c in countries)
    if len(names) > limit:
        return ", ".join(names[:limit]) + f" and {len(names) - limit} more"
    return ", ".join(names)


UNSPECIFIED_SUMMARY = "The listing does not say which countries it hires in"


def summary(
    work_mode: str | None,
    scope: str | None,
    countries: Sequence[str] | None,
    regions: Sequence[str] | None,
) -> str | None:
    """One line on who may apply to a remote job; ``None`` when not remote or
    not assessed for this job."""
    if work_mode != "remote" or scope is None:
        return None
    if scope == WORLDWIDE:
        return "Open to candidates worldwide"
    if scope in (COUNTRIES, REGIONS):
        return f"Only for candidates in {places(countries or (), regions or ())}"
    return UNSPECIFIED_SUMMARY


def is_restricted(job: Any) -> bool:
    return job.work_mode == "remote" and job.remote_scope in (COUNTRIES, REGIONS)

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

import re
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
_OCEANIA = frozenset(
    "AU NZ PG FJ SB VU WS TO KI TV NR PW FM MH NC PF GU AS CK NU TK WF MP NF PN".split()
)
_ASIA = (_APAC - _OCEANIA) | _MIDDLE_EAST - {"EG"} | {"AM", "AZ", "GE", "CY"}
_NORTH_AMERICA = frozenset({"US", "CA", "MX"})
#: region code → (label, member countries)
REGION_COUNTRIES: dict[str, tuple[str, frozenset[str]]] = {
    "africa": ("Africa", _AFRICA),
    "apac": ("APAC", _APAC),
    "asia": ("Asia", _ASIA),
    "emea": ("EMEA", _EUROPE | _MIDDLE_EAST | _AFRICA),
    "europe": ("Europe", _EUROPE),
    "latam": ("LATAM", _LATAM),
    "middle_east": ("Middle East", _MIDDLE_EAST),
    "north_america": ("North America", _NORTH_AMERICA),
    "oceania": ("Oceania", _OCEANIA),
}
#: Other spellings job sources use for the regions above.
_REGION_ALIASES = {
    "asia pacific": "apac",
    "asia-pacific": "apac",
    "eu": "europe",
    "european union": "europe",
    "latin america": "latam",
    "middle east": "middle_east",
    "north america": "north_america",
}

#: An area → the larger one it belongs to. A job for all of EMEA is open to all of Africa.
_WIDER = {
    "africa": "emea",
    "asia": "apac",
    "europe": "emea",
    "middle_east": "emea",
    "oceania": "apac",
}
#: Where a remote job may take candidates from, as a user chooses it.
AREAS = (
    WORLDWIDE,
    "emea",
    "africa",
    "europe",
    "middle_east",
    "apac",
    "asia",
    "oceania",
    "north_america",
    "latam",
)


def regions_covering(areas: Iterable[str]) -> list[str]:
    """The regions whose jobs are open to all of at least one of ``areas``."""
    chosen = {area for area in areas if area in REGION_COUNTRIES}
    return sorted(chosen | {_WIDER[area] for area in chosen if area in _WIDER})


def regions_within(area: str) -> list[str]:
    """The regions that lie entirely in ``area``, itself included."""
    members = REGION_COUNTRIES[area][1]
    return sorted(key for key, (_, inside) in REGION_COUNTRIES.items() if inside <= members)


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
#: Official (ISO 3166-1) short names, for sources that name countries in a field
#: that can only hold countries. Used by :func:`country_code`, not by
#: :func:`parse_label`, because some names are ambiguous in free text.
_ISO_NAMES = (
    "AF Afghanistan|AX Åland Islands|AL Albania|DZ Algeria|AS American Samoa|AD Andorra|AO Angola|"
    "AI Anguilla|AQ Antarctica|AG Antigua and Barbuda|AR Argentina|AM Armenia|AW Aruba|"
    "AU Australia|AT Austria|AZ Azerbaijan|BS Bahamas|BH Bahrain|BD Bangladesh|BB Barbados|"
    "BY Belarus|BE Belgium|BZ Belize|BJ Benin|BM Bermuda|BT Bhutan|BO Bolivia|"
    "BQ Bonaire, Sint Eustatius and Saba|BA Bosnia and Herzegovina|BW Botswana|BV Bouvet Island|"
    "BR Brazil|IO British Indian Ocean Territory|BN Brunei Darussalam|BG Bulgaria|"
    "BF Burkina Faso|BI Burundi|CV Cabo Verde|KH Cambodia|CM Cameroon|CA Canada|"
    "KY Cayman Islands|CF Central African Republic|TD Chad|CL Chile|CN China|CX Christmas Island|"
    "CC Cocos (Keeling) Islands|CO Colombia|KM Comoros|CG Congo|"
    "CD Congo, The Democratic Republic of the|CK Cook Islands|CR Costa Rica|CI Côte d'Ivoire|"
    "HR Croatia|CU Cuba|CW Curaçao|CY Cyprus|CZ Czechia|DK Denmark|DJ Djibouti|DM Dominica|"
    "DO Dominican Republic|EC Ecuador|EG Egypt|SV El Salvador|GQ Equatorial Guinea|ER Eritrea|"
    "EE Estonia|SZ Eswatini|ET Ethiopia|FK Falkland Islands (Malvinas)|FO Faroe Islands|FJ Fiji|"
    "FI Finland|FR France|GF French Guiana|PF French Polynesia|TF French Southern Territories|"
    "GA Gabon|GM Gambia|GE Georgia|DE Germany|GH Ghana|GI Gibraltar|GR Greece|GL Greenland|"
    "GD Grenada|GP Guadeloupe|GU Guam|GT Guatemala|GG Guernsey|GN Guinea|GW Guinea-Bissau|"
    "GY Guyana|HT Haiti|HM Heard Island and McDonald Islands|VA Holy See (Vatican City State)|"
    "HN Honduras|HK Hong Kong|HU Hungary|IS Iceland|IN India|ID Indonesia|IR Iran|IQ Iraq|"
    "IE Ireland|IM Isle of Man|IL Israel|IT Italy|JM Jamaica|JP Japan|JE Jersey|JO Jordan|"
    "KZ Kazakhstan|KE Kenya|KI Kiribati|XK Kosovo|KW Kuwait|KG Kyrgyzstan|"
    "LA Lao People's Democratic Republic|LV Latvia|LB Lebanon|LS Lesotho|LR Liberia|LY Libya|"
    "LI Liechtenstein|LT Lithuania|LU Luxembourg|MO Macao|MG Madagascar|MW Malawi|MY Malaysia|"
    "MV Maldives|ML Mali|MT Malta|MH Marshall Islands|MQ Martinique|MR Mauritania|MU Mauritius|"
    "YT Mayotte|MX Mexico|FM Micronesia, Federated States of|MD Moldova|MC Monaco|MN Mongolia|"
    "ME Montenegro|MS Montserrat|MA Morocco|MZ Mozambique|MM Myanmar|NA Namibia|NR Nauru|"
    "NP Nepal|NL Netherlands|NC New Caledonia|NZ New Zealand|NI Nicaragua|NE Niger|NG Nigeria|"
    "NU Niue|NF Norfolk Island|KP North Korea|MK North Macedonia|MP Northern Mariana Islands|"
    "NO Norway|OM Oman|PK Pakistan|PW Palau|PS Palestine, State of|PA Panama|PG Papua New Guinea|"
    "PY Paraguay|PE Peru|PH Philippines|PN Pitcairn|PL Poland|PT Portugal|PR Puerto Rico|"
    "QA Qatar|RE Réunion|RO Romania|RU Russian Federation|RW Rwanda|BL Saint Barthélemy|"
    "SH Saint Helena, Ascension and Tristan da Cunha|KN Saint Kitts and Nevis|LC Saint Lucia|"
    "MF Saint Martin (French part)|PM Saint Pierre and Miquelon|"
    "VC Saint Vincent and the Grenadines|WS Samoa|SM San Marino|ST Sao Tome and Principe|"
    "SA Saudi Arabia|SN Senegal|RS Serbia|SC Seychelles|SL Sierra Leone|SG Singapore|"
    "SX Sint Maarten (Dutch part)|SK Slovakia|SI Slovenia|SB Solomon Islands|SO Somalia|"
    "ZA South Africa|GS South Georgia and the South Sandwich Islands|KR South Korea|"
    "SS South Sudan|ES Spain|LK Sri Lanka|SD Sudan|SR Suriname|SJ Svalbard and Jan Mayen|"
    "SE Sweden|CH Switzerland|SY Syrian Arab Republic|TW Taiwan|TJ Tajikistan|TZ Tanzania|"
    "TH Thailand|TL Timor-Leste|TG Togo|TK Tokelau|TO Tonga|TT Trinidad and Tobago|TN Tunisia|"
    "TR Turkey|TM Turkmenistan|TC Turks and Caicos Islands|TV Tuvalu|UG Uganda|UA Ukraine|"
    "AE United Arab Emirates|GB United Kingdom|US United States|"
    "UM United States Minor Outlying Islands|UY Uruguay|UZ Uzbekistan|VU Vanuatu|VE Venezuela|"
    "VN Vietnam|VG Virgin Islands, British|VI Virgin Islands, U.S.|WF Wallis and Futuna|"
    "EH Western Sahara|YE Yemen|ZM Zambia|ZW Zimbabwe"
)
_ISO = {item[:2]: item[3:] for item in _ISO_NAMES.split("|")}
_ISO_ALIASES = {
    "benin republic": "BJ", "brunei": "BN", "cape verde": "CV", "cote d'ivoire": "CI",
    "hong kong sar": "HK", "republic of ireland": "IE", "czech republic": "CZ", "east timor": "TL",
    "democratic republic of the congo": "CD", "dr congo": "CD", "ivory coast": "CI",
    "congo (democratic republic of the)": "CD", "iran (islamic republic of)": "IR",
    "korea (democratic people's republic of)": "KP", "korea (republic of)": "KR",
    "laos": "LA", "macau": "MO", "macedonia": "MK", "palestine": "PS", "russia": "RU",
    "swaziland": "SZ", "syria": "SY", "tanzania, united republic of": "TZ", "u.s.": "US",
    "u.k.": "GB", "us": "US", "united states of america": "US", "viet nam": "VN",
    "united kingdom of great britain and northern ireland": "GB",
    "virgin islands (british)": "VG", "virgin islands (u.s.)": "VI",
}  # fmt: skip
#: Names left out of free-text labels: also a US state, a river, a first name…
_AMBIGUOUS_LABELS = frozenset({"georgia", "jersey", "jordan", "chad", "congo", "guinea", "niger"})
_BY_NAME = {name.casefold(): code for code, name in _ISO.items()} | _ISO_ALIASES | COUNTRY_LABELS
for _name, _code in _BY_NAME.items():
    if _name not in _AMBIGUOUS_LABELS:
        COUNTRY_LABELS.setdefault(_name, _code)
_COUNTRY_NAMES = dict(_ISO) | {"AE": "UAE", "GB": "UK", "TR": "Türkiye", "US": "USA"}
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
        elif part in REGION_COUNTRIES or part in _REGION_ALIASES:
            regions.append(_REGION_ALIASES.get(part, part))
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


def country_code(name: str) -> str | None:
    """ISO code for a value known to be a country name (never a guess)."""
    text = " ".join(name.split()).casefold()
    return _BY_NAME.get(text) or _BY_NAME.get(re.sub(r"\s*\([^)]*\)", "", text))


#: Codes of states of the USA that are no country's code.
_US_ONLY = frozenset(
    "AK AP CT DC FL HI IA KS MI NH NJ NM NV NY OH OK OR RI TX UT VT WA WI WV WY".split()
)
#: Large cities of states whose code is also a country's: "Nashville, TN" is not in Tunisia.
#: Where the city is not listed, the code is read as the country it stands for.
_US_CITIES = {
    "AL": "birmingham, montgomery, huntsville, mobile",
    "AR": "little rock, bentonville, fayetteville",
    "AZ": "phoenix, tucson, scottsdale, tempe, chandler, mesa",
    "CA": "los angeles, san francisco, san diego, san jose, sacramento, oakland, palo alto, "
    "irvine, mountain view, sunnyvale, santa clara, santa monica, berkeley, fremont, "
    "long beach, menlo park, redwood city, san mateo, pasadena, burbank, el segundo, "
    "fresno, cupertino, culver city",
    "CO": "denver, boulder, colorado springs, aurora, fort collins",
    "DE": "wilmington, dover, newark",
    "GA": "atlanta, savannah, alpharetta, augusta",
    "ID": "boise",
    "IL": "chicago, springfield, evanston, naperville, schaumburg",
    "IN": "indianapolis, bloomington, fort wayne",
    "KY": "louisville, lexington, frankfort",
    "LA": "new orleans, baton rouge",
    "MA": "boston, cambridge, somerville, waltham, worcester",
    "MD": "baltimore, bethesda, rockville, annapolis, columbia, silver spring, fort meade",
    "ME": "portland, augusta",
    "MN": "minneapolis, saint paul, st. paul, rochester",
    "MO": "saint louis, st. louis, kansas city, jefferson city",
    "MS": "jackson",
    "MT": "billings, bozeman, missoula, helena",
    "NC": "charlotte, raleigh, durham, greensboro, cary",
    "NE": "omaha, lincoln",
    "PA": "philadelphia, pittsburgh, harrisburg",
    "SC": "charleston, columbia, greenville",
    "SD": "sioux falls",
    "TN": "nashville, memphis, knoxville, chattanooga, franklin",
    "VA": "arlington, chantilly, reston, mclean, richmond, alexandria, herndon, sterling, "
    "fairfax, vienna, norfolk, virginia beach, ashburn",
}  # fmt: skip
_US_PLACES = frozenset(
    (city.strip(), state) for state, cities in _US_CITIES.items() for city in cities.split(",")
)


def is_us_place(city: str, code: str) -> bool:
    """Whether "city, code" names a city and state of the USA rather than a country."""
    return code in _US_ONLY or (city.strip().casefold(), code) in _US_PLACES


#: States of Nigeria whose name alone means nothing else to a job board. The others
#: (Delta, Edo, Imo, Niger, Plateau, Rivers) need "State" or one of their towns.
_NG_STATES = frozenset(
    "abia, adamawa, akwa ibom, anambra, bauchi, bayelsa, benue, borno, cross river, ebonyi, "
    "ekiti, enugu, gombe, jigawa, kaduna, kano, katsina, kebbi, kogi, kwara, lagos, nasarawa, "
    "ogun, ondo, osun, oyo, sokoto, taraba, yobe, zamfara, fct, federal capital territory".split(
        ", "
    )
)
_NG_STATES_WITH_WORD = _NG_STATES | {"delta", "edo", "imo", "niger", "plateau", "rivers"}
#: Towns by country, to read "Asaba, DE" and "Minna, Niger" as Nigeria, not as Germany and
#: Niger. Only towns without a well-known namesake.
_AFRICAN_TOWNS = {
    town: code
    for code, towns in {
        "NG": "lagos, abuja, ikeja, lekki, ikorodu, victoria island, ibadan, ogbomoso, abeokuta, "
        "ijebu ode, sagamu, sango ota, akure, ado ekiti, ado-ekiti, osogbo, ile-ife, ile ife, "
        "ilesa, ilorin, lokoja, benin city, auchi, asaba, warri, ughelli, sapele, "
        "port harcourt, bonny island, yenagoa, uyo, eket, calabar, owerri, umuahia, awka, "
        "onitsha, nnewi, enugu, nsukka, abakaliki, makurdi, gboko, jos, lafia, keffi, minna, "
        "bida, suleja, kontagora, kaduna, zaria, kano, katsina, dutse, birnin kebbi, sokoto, "
        "gusau, bauchi, gombe, yola, jalingo, maiduguri, damaturu",
        "GH": "accra, kumasi, tema, takoradi, sekondi, tamale, cape coast, koforidua, sunyani",
        "KE": "nairobi, mombasa, kisumu, nakuru, eldoret, thika, kiambu, machakos",
        "ZA": "johannesburg, cape town, durban, pretoria, sandton, midrand, centurion, "
        "gqeberha, port elizabeth, bloemfontein, stellenbosch, polokwane, mbombela",
        "UG": "kampala, entebbe, mbarara, gulu, jinja",
        "TZ": "dar es salaam, dodoma, arusha, mwanza",
        "RW": "kigali",
        "ET": "addis ababa",
        "ZM": "lusaka, ndola, kitwe",
        "ZW": "harare, bulawayo",
        "SN": "dakar",
        "CI": "abidjan",
        "CM": "douala, yaounde, yaoundé",
        "EG": "cairo, giza",
        "BJ": "cotonou, porto-novo",
        "NE": "niamey, agadez, zinder",
    }.items()
    for town in towns.split(", ")
}
_TOWN_AREA = re.compile(r"\s+(?:state|island|mainland|metropolis)$")


def country_of_place(text: str | None) -> str | None:
    """The country that "City, Region, Country" names, or ``None`` when it is not certain.

    A country written out counts, except where the town shows that a state is meant
    ("Minna, Niger"). A town counts before a two-letter code, because boards also
    shorten states ("Lagos, LA", "Asaba, DE"). Several places count when all of them
    are in one country."""
    places_named = [
        p
        for p in re.split(r"\s*[;|/]\s*|\s+or\s+", text or "")
        if p.strip() and p.strip().casefold() not in ("remote", "hybrid", "on-site", "onsite")
    ]
    if len(places_named) > 1:
        found = {country_of_place(p) for p in places_named}
        return found.pop() if len(found) == 1 else None
    text = places_named[0] if places_named else ""
    parts = [" ".join(p.split()) for p in text.split(",") if p.strip()]
    if not parts:
        return None
    names = [p.casefold() for p in parts]
    towns = {
        code
        for name in names
        if (code := _AFRICAN_TOWNS.get(name) or _AFRICAN_TOWNS.get(_TOWN_AREA.sub("", name)))
    }
    town = towns.pop() if len(towns) == 1 else None
    if town == "NG" and names[-1] == "niger":
        return town
    if names[-1] == "georgia" and names[0] not in ("tbilisi", "batumi", "kutaisi"):
        return "US" if (names[0], "GA") in _US_PLACES else None
    if code := country_code(parts[-1]):
        return code
    if town:
        return town
    if names[-1] in _NG_STATES or (
        names[-1].endswith(" state") and names[-1].removesuffix(" state") in _NG_STATES_WITH_WORD
    ):
        return "NG"
    if re.fullmatch(r"[A-Z]{2}", parts[-1]):
        if len(parts) == 2 and is_us_place(*parts):
            return "US"
        if parts[-1] in _COUNTRY_NAMES:
            return parts[-1]
    return None


def area_code(name: str) -> str | None:
    """The region a text names as a whole, or ``worldwide``."""
    text = " ".join(name.split()).casefold()
    if text in _WORLDWIDE_LABELS:
        return WORLDWIDE
    code = _REGION_ALIASES.get(text, text)
    return code if code in REGION_COUNTRIES else None


def is_ambiguous(name: str) -> bool:
    """A country's name that is also a state's or a river's, such as Georgia."""
    return " ".join(name.split()).casefold() in _AMBIGUOUS_LABELS


def spellings(countries: Iterable[str]) -> list[str]:
    """The names that say one of ``countries`` wherever they stand in a text."""
    wanted = set(countries)
    return sorted(
        name
        for name, code in _BY_NAME.items()
        if code in wanted and name not in _AMBIGUOUS_LABELS and name[-1].isalnum()
    )


def area_spellings(area: str) -> list[str]:
    if area == WORLDWIDE:
        return sorted(_WORLDWIDE_LABELS)
    return sorted({area.replace("_", " ")} | {k for k, v in _REGION_ALIASES.items() if v == area})


def known_place_names() -> list[str]:
    """Every name that stands for a country or a region by itself (casefolded)."""
    return sorted(
        {*_BY_NAME, *REGION_COUNTRIES, *_REGION_ALIASES, *_WORLDWIDE_LABELS}
        - {key for key in REGION_COUNTRIES if "_" in key}
    )


def split_places(text: str) -> list[str]:
    """The places a text lists. "Nigeria, Ghana" is two; "Lagos, Nigeria" and "Austin, TX"
    are one, a town in its country or state. The website splits by the same rules
    (``lib/search-terms.ts``); both are tested on the same examples."""
    found: list[str] = []
    for chunk in re.split(r"[;\n]", text):
        waiting: list[str] = []
        for part in (" ".join(p.split()) for p in chunk.split(",")):
            if not part:
                continue
            closes = area_code(part) or country_code(part) or re.fullmatch(r"[A-Z]{2}", part)
            if closes and waiting:
                found += [*waiting[:-1], f"{waiting[-1]}, {part}"]
                waiting = []
            elif closes:
                found.append(part)
            else:
                waiting.append(part)
        found += waiting
    return list({place.casefold(): place for place in reversed(found)}.values())[::-1]


def country_list(names: Iterable[str]) -> Eligibility:
    """Scope for a source field that lists eligible countries by name. A name
    SCREED does not know makes it ``unspecified``, as in :func:`parse_label`."""
    codes = [country_code(name) for name in names]
    if not codes or None in codes:
        return Eligibility(UNSPECIFIED)
    return Eligibility(COUNTRIES, tuple(sorted({code for code in codes if code})))


def country_name(code: str) -> str:
    return _COUNTRY_NAMES.get(code, code)


def country_names() -> dict[str, str]:
    """Code → official name of every country."""
    return dict(_ISO)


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

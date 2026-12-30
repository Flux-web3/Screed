"""Material job facts for update alerts (D-033).

A job update alert is sent only when one of these normalized facts changed
since the user's last delivered alert for that job:

* salary: amount (min/max), currency or period;
* location: country, city or location text;
* work arrangement (remote / hybrid / on-site);
* employment type;
* closing date;
* skills, required qualifications and preferred qualifications.

Everything else — description wording, whitespace, formatting, letter case,
list order, URLs and their tracking parameters — is ignored, because it is not
part of the snapshot or is normalized away. ``material_facts`` is stored on
every notification at claim time (``notifications.job_facts``), so the
baseline is exactly what the user was shown.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Protocol

#: Bump when normalization changes; snapshots of another version are not
#: compared (no update alert rather than a spurious one).
FACTS_VERSION = 1

LABELS = {
    "salary": "salary",
    "location": "location",
    "work_mode": "work arrangement",
    "employment_type": "employment type",
    "closes_at": "closing date",
    "skills": "skills",
    "required_qualifications": "required qualifications",
    "preferred_qualifications": "preferred qualifications",
}

#: Worked out from the advert's text. When SCREED's rules have changed, or read more of the
#: text than before, a difference is not the employer's doing.
READ_BY_RULES = ("skills", "required_qualifications", "preferred_qualifications")

_SPACE = re.compile(r"\s+")
_TRAILING = re.compile(r"[\s.;:,!·•-]+$")
_LEADING = re.compile(r"^[\s•*·-]+")


class FactSource(Protocol):
    salary_min: Decimal | None
    salary_max: Decimal | None
    salary_currency: str | None
    salary_period: str | None
    country_code: str | None
    city: str | None
    location_text: str | None
    work_mode: str | None
    employment_type: str | None
    closes_at: datetime | None
    skills: list[str]
    required_qualifications: list[str]
    preferred_qualifications: list[str]


def _text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = _SPACE.sub(" ", value).strip().casefold()
    return cleaned or None


def _item(value: str) -> str:
    return _TRAILING.sub("", _LEADING.sub("", _text(value) or ""))


def _items(values: Iterable[str] | None) -> list[str]:
    return sorted({item for item in (_item(v) for v in values or ()) if item})


def _amount(value: Decimal | None) -> str | None:
    if value is None:
        return None
    normalized = Decimal(value).normalize()
    return format(normalized, "f")


def _code(value: str | None) -> str | None:
    cleaned = _text(value)
    return cleaned.upper() if cleaned else None


def _when(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).replace(microsecond=0).isoformat()


def material_facts(job: FactSource) -> dict[str, Any]:
    """The normalized, JSON-serializable facts an update alert compares."""
    return {
        "v": FACTS_VERSION,
        #: Which rules read the facts in ``READ_BY_RULES``, and whether from the whole text.
        "read_by": [
            getattr(job, "classifier_version", None),
            ((getattr(job, "field_provenance", None) or {}).get("advert") or {}).get("by"),
        ],
        "salary": {
            "min": _amount(job.salary_min),
            "max": _amount(job.salary_max),
            "currency": _code(job.salary_currency),
            "period": _text(job.salary_period),
        },
        "location": {
            "country": _code(job.country_code),
            "city": _text(job.city),
            "text": _text(job.location_text),
        },
        "work_mode": _text(job.work_mode),
        "employment_type": _text(job.employment_type),
        "closes_at": _when(job.closes_at),
        "skills": _items(job.skills),
        "required_qualifications": _items(job.required_qualifications),
        "preferred_qualifications": _items(job.preferred_qualifications),
    }


def changes(old: Mapping[str, Any] | None, new: Mapping[str, Any]) -> list[str]:
    """Labels of the material facts that differ, in a stable order.

    Returns nothing when there is no comparable baseline (missing, or a
    different ``FACTS_VERSION``): no update alert rather than a guess.
    """
    if not old or old.get("v") != new.get("v"):
        return []
    skipped = () if old.get("read_by") == new.get("read_by") else READ_BY_RULES
    return [
        label
        for key, label in LABELS.items()
        if key not in skipped and old.get(key) != new.get(key)
    ]

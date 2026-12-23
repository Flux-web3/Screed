"""Keeps a resume or cover letter within two pages (D-091).

``fit`` hides the least useful lines, never deletes them: they stay in the
document, switched off, and the user can switch any of them back on. What goes
first: details beyond the strongest few of each role and project, then older
roles before recent ones. Within a role the lines are already in order of
relevance to the job. The name, contact links, summary and each recent role
itself are kept as long as possible.
"""

from __future__ import annotations

import copy
from typing import Any

from screed_api.documents.render import fits

#: Entries of a section that may be hidden whole, and how many to keep first.
_KEEP_ENTRIES = {"projects": 3, "certifications": 6, "education": 4, "experience": 8}
KEEP_SKILLS = 24


def _shown(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [i for i in items if i.get("included", True)]


def _order(content: dict[str, Any]) -> list[dict[str, Any]]:
    """Every line or entry that may be hidden, least useful first."""
    entries = {
        s["key"]: _shown(s.get("entries", []))
        for s in content.get("sections", [])
        if s.get("included", True)
    }
    lines = {key: [_shown(e.get("lines", [])) for e in found] for key, found in entries.items()}
    out: list[dict[str, Any]] = []

    def beyond(key: str, keep: int) -> None:
        # Older entries (listed last) give up their details first.
        for found in reversed(lines.get(key, [])):
            out.extend(reversed(found[keep:]))

    def whole(key: str, keep: int) -> None:
        out.extend(reversed(entries.get(key, [])[keep:]))

    beyond("experience", 6)
    beyond("projects", 2)
    beyond("skills", KEEP_SKILLS)
    for key, keep in _KEEP_ENTRIES.items():
        whole(key, keep)
    beyond("experience", 3)
    beyond("projects", 1)
    beyond("experience", 1)
    for section in reversed(content.get("sections", [])):
        # Last resort, for unusually long content: from the end, everything else.
        if section["key"] not in ("summary", "opening"):
            beyond(section["key"], 0)
            whole(section["key"], 0)
    first: dict[int, dict[str, Any]] = {}
    for item in out:
        first.setdefault(id(item), item)
    return list(first.values())


def fit(content: dict[str, Any]) -> dict[str, Any]:
    """``content``, with as few lines hidden as needed to fit in two pages."""
    if fits(content):
        return content

    def hiding(count: int) -> dict[str, Any]:
        draft = copy.deepcopy(content)
        for item in _order(draft)[:count]:
            item["included"] = False
        return draft

    low, high = 0, len(_order(content))
    while low < high:  # fewest hidden lines that fit
        middle = (low + high) // 2
        if fits(hiding(middle)):
            high = middle
        else:
            low = middle + 1
    return hiding(low)

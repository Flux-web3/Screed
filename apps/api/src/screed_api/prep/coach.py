"""Rule-based coaching for STAR answers and practice responses.

Every note is computed from the user's own text with simple, documented checks
(``RUBRIC`` below is shown to the user verbatim). Notes never add content: a
suggestion says what kind of detail is missing, never what the detail is, and
never proposes numbers or achievements. Nothing here is a score of the
candidate; self-assessment is done by the user against the same rubric.
"""

from __future__ import annotations

import re
from typing import Any

COACH_VERSION = "coach-rules-1"

RUBRIC: list[dict[str, Any]] = [
    {
        "key": "relevance",
        "label": "Relevance",
        "question": "Does the answer address the question and the competency it tests?",
        "levels": [
            "Off topic",
            "Partly related",
            "Answers the question",
            "Answers it and connects to the role",
        ],
    },
    {
        "key": "structure",
        "label": "Structure",
        "question": "Is there a clear situation, task, action and result?",
        "levels": ["No structure", "Some parts missing", "All parts present", "Clear and concise"],
    },
    {
        "key": "specificity",
        "label": "Specificity",
        "question": "Does it describe one real example with concrete details?",
        "levels": [
            "General statements",
            "Vague example",
            "Specific example",
            "Specific, with tools, scale or dates",
        ],
    },
    {
        "key": "ownership",
        "label": "Ownership",
        "question": "Is your own contribution clear, distinct from the team's?",
        "levels": ["Unclear", "Mostly 'we'", "Your part is clear", "Clear part and decisions"],
    },
    {
        "key": "outcome",
        "label": "Outcome",
        "question": "Does it say what happened as a result and what you learned?",
        "levels": ["No result", "Vague result", "Clear result", "Result with evidence or learning"],
    },
]
RUBRIC_KEYS = tuple(c["key"] for c in RUBRIC)

_I = re.compile(r"\b(i|i'm|i've|i'd|me|my)\b", re.I)
_WE = re.compile(r"\b(we|we're|we've|our|us|the team)\b", re.I)
_NUMBER = re.compile(r"\d")
_OUTCOME = re.compile(
    r"\b(result|resulted|outcome|so that|which meant|led to|reduced|increased|improved|saved|"
    r"cut|grew|dropped|fell|rose|fixed|resolved|launched|shipped|delivered|learned|learnt|feedback)\b",
    re.I,
)
_HEDGE = re.compile(r"\b(usually|always|generally|normally|typically|i would|i tend to)\b", re.I)


def _words(text: str | None) -> int:
    return len((text or "").split())


def _note(criterion: str, status: str, message: str) -> dict[str, Any]:
    return {"criterion": criterion, "status": status, "message": message, "source": "rules"}


def star_feedback(
    answer: dict[str, str | None],
    *,
    links: int,
    focus_terms: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Notes on a STAR answer. ``focus_terms`` are job skills or competencies
    to check relevance against (from the plan or the linked question)."""
    notes: list[dict[str, Any]] = []
    missing = [p for p in ("situation", "task", "action", "result") if _words(answer.get(p)) < 3]
    if missing:
        notes.append(
            _note(
                "structure",
                "improve",
                "Still to write: " + ", ".join(missing) + ". Drafts can be saved as they are.",
            )
        )
    else:
        notes.append(_note("structure", "good", "All four STAR parts are written."))

    action = answer.get("action") or ""
    mine, ours = len(_I.findall(action)), len(_WE.findall(action))
    if _words(action) >= 3:
        if ours > mine:
            notes.append(
                _note(
                    "ownership",
                    "improve",
                    "The action mostly says “we”. Say which steps you took and which decisions"
                    " you made.",
                )
            )
        elif mine:
            notes.append(
                _note("ownership", "good", "Your own actions are described in first person.")
            )

    whole = " ".join(filter(None, answer.values()))
    if _words(whole) >= 20:
        if _HEDGE.search(answer.get("situation") or "") or _HEDGE.search(action):
            notes.append(
                _note(
                    "specificity",
                    "improve",
                    "Some sentences describe what you usually do. Interviewers look for one"
                    " specific occasion.",
                )
            )
        elif _words(action) < 25:
            notes.append(
                _note(
                    "specificity",
                    "improve",
                    "The action is short. Add the steps you took, the tools you used or the"
                    " people involved, as they happened.",
                )
            )
        else:
            notes.append(_note("specificity", "good", "The action describes concrete steps."))

    result = answer.get("result") or ""
    if _words(result) >= 3:
        if _NUMBER.search(result):
            notes.append(_note("outcome", "good", "The result includes a figure you provided."))
        elif _OUTCOME.search(result):
            notes.append(
                _note(
                    "outcome",
                    "improve",
                    "The result is described. If you have a real measure of it (time, volume,"
                    " feedback), add it; leave it out if you do not.",
                )
            )
        else:
            notes.append(_note("outcome", "improve", "Say what changed because of your actions."))

    if links:
        notes.append(_note("evidence", "good", f"Linked to {links} item(s) in your profile."))
    else:
        notes.append(
            _note(
                "evidence",
                "improve",
                "Link the role, project or skill this example comes from, so it stays tied to"
                " your profile.",
            )
        )

    terms = [t for t in (focus_terms or []) if t]
    if terms and _words(whole) >= 10:
        hits = [t for t in terms if re.search(rf"\b{re.escape(t)}\b", whole, re.I)]
        if hits:
            notes.append(
                _note("relevance", "good", "Mentions " + ", ".join(hits[:5]) + " from the role.")
            )
        else:
            notes.append(
                _note(
                    "relevance",
                    "improve",
                    "Does not mention any of: " + ", ".join(terms[:5]) + ". Only add them if"
                    " they were really part of this example.",
                )
            )
    return notes


def response_feedback(text: str | None, focus_terms: list[str]) -> list[dict[str, Any]]:
    """Notes on a free-text practice response, using the same checks."""
    body = text or ""
    if _words(body) < 15:
        return [
            _note(
                "structure",
                "improve",
                "Short answer. Aim for the situation, what you did and the result, in about"
                " one to two minutes of speech (150–300 words).",
            )
        ]
    return star_feedback(
        {"situation": body, "task": body, "action": body, "result": body},
        links=1,
        focus_terms=focus_terms,
    )[1:-1] + _length_note(body)


def _length_note(body: str) -> list[dict[str, Any]]:
    words = _words(body)
    if words > 400:
        return [
            _note("structure", "improve", f"{words} words: consider trimming to the key points.")
        ]
    return []


def improvement_areas(scores: list[dict[str, int]]) -> list[dict[str, Any]]:
    """Average self-assessment per criterion across responses (the user's own
    ratings), lowest first. Returns nothing when nothing was rated."""
    totals: dict[str, list[int]] = {k: [] for k in RUBRIC_KEYS}
    for entry in scores:
        for key, value in entry.items():
            if key in totals and isinstance(value, int) and 1 <= value <= 4:
                totals[key].append(value)
    out = [
        {
            "criterion": key,
            "label": next(c["label"] for c in RUBRIC if c["key"] == key),
            "average": round(sum(vals) / len(vals), 2),
            "rated": len(vals),
        }
        for key, vals in totals.items()
        if vals
    ]
    return sorted(out, key=lambda e: e["average"])

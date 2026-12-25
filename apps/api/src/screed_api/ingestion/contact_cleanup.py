"""Remove personal contact details from jobs stored before imports did so.

    python -m screed_api.ingestion.contact_cleanup check  jobicy
    python -m screed_api.ingestion.contact_cleanup apply  jobicy --expect 85
    python -m screed_api.ingestion.contact_cleanup undo   jobicy
    python -m screed_api.ingestion.contact_cleanup forget jobicy

It applies the rules of :mod:`.contacts`, the same ones an import uses. ``check`` only
reads. ``apply`` needs the number of jobs that ``check`` found, keeps the old values in the
table ``contact_cleanup_undo`` and is one transaction: it commits only if every other job
has the same checksum as before. ``undo`` puts the old values back, except in a job that was
imported again since. ``forget`` deletes the kept values. The output holds numbers and
checksums only, never a contact. See ``docs/OPERATIONS.md``.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from screed_api.db.session import get_session_factory
from screed_api.ingestion.contacts import without_personal_contacts

FIELDS = ("title", "description", "location_text")
#: Worked out from the text; the worker does it again where ``classifier_version`` is empty.
DERIVED = ("responsibilities", "required_qualifications", "preferred_qualifications", "skills")
UNDO = "contact_cleanup_undo"


class CleanupRefused(Exception):
    """Nothing was changed."""


def _jobs(session: Session, source_key: str) -> list[dict[str, Any]]:
    columns = ", ".join(("id", "classifier_version", *FIELDS, *DERIVED))
    rows = session.execute(
        text(
            f"SELECT {columns} FROM jobs j WHERE EXISTS (SELECT 1 FROM job_sources js "
            "JOIN sources s ON s.id = js.source_id WHERE js.job_id = j.id AND s.source_key = :key)"
            " ORDER BY id"
        ),
        {"key": source_key},
    )
    return [dict(row) for row in rows.mappings()]


def _affected(session: Session, source_key: str) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Each job to change, with its new values."""
    found = []
    for job in _jobs(session, source_key):
        new = {name: without_personal_contacts(job[name]) for name in FIELDS}
        if any(new[name] != job[name] for name in FIELDS):
            new["classifier_version"] = job["classifier_version"]
            words = [str(item) for name in DERIVED for item in job[name] or ()]
            if any(without_personal_contacts(word) != word for word in words):
                new["classifier_version"] = None
            found.append((job, new))
    return found


def _checksum(session: Session, *, without: list[Any] | None = None) -> str:
    """Of every column of every job, or of the jobs not in ``without``."""
    return str(
        session.scalar(
            text(
                "SELECT md5(coalesce(string_agg(md5(j::text), '' ORDER BY id), '')) FROM jobs j "
                "WHERE NOT (id = ANY(CAST(:ids AS uuid[])))"
            ),
            {"ids": without or []},
        )
    )


def _has_undo(session: Session) -> bool:
    return session.scalar(text("SELECT to_regclass(:name)"), {"name": UNDO}) is not None


def _lock(session: Session) -> None:
    session.execute(text("SET LOCAL lock_timeout = '10s'"))
    session.execute(text("LOCK TABLE jobs IN SHARE ROW EXCLUSIVE MODE"))


def check(session: Session, source_key: str) -> dict[str, Any]:
    found = _affected(session, source_key)
    return {"affected": len(found), "checksum": _checksum(session)}


def apply(session: Session, source_key: str, expect: int) -> dict[str, Any]:
    _lock(session)
    if _has_undo(session):
        raise CleanupRefused(f"{UNDO} exists: undo or forget the earlier clean-up first")
    found = _affected(session, source_key)
    if len(found) != expect:
        raise CleanupRefused(f"{len(found)} jobs hold a contact detail, not {expect}: check again")
    ids = [job["id"] for job, _ in found]
    before, others = _checksum(session), _checksum(session, without=ids)
    session.execute(
        text(
            f"CREATE TABLE {UNDO} AS SELECT CAST(:key AS text) AS source_key, id, "
            "classifier_version, title, description, location_text, "
            "CAST(NULL AS text) AS cleaned FROM jobs WHERE id = ANY(CAST(:ids AS uuid[]))"
        ),
        {"key": source_key, "ids": ids},
    )
    session.execute(text(f"REVOKE ALL ON {UNDO} FROM PUBLIC"))
    for job, new in found:
        session.execute(
            text(
                "UPDATE jobs SET title = :title, description = :description, "
                "location_text = :location_text, classifier_version = :classifier_version "
                "WHERE id = :id"
            ),
            {"id": job["id"], **new},
        )
    session.execute(
        text(
            f"UPDATE {UNDO} u SET cleaned = md5(concat_ws(chr(31), j.title, j.description, "
            "j.location_text)) FROM jobs j WHERE j.id = u.id"
        )
    )
    if _affected(session, source_key):
        raise CleanupRefused("a contact detail is left after the clean-up")
    if _checksum(session, without=ids) != others:
        raise CleanupRefused("another job changed")
    return {
        "changed": len(found),
        "checksum_before": before,
        "checksum_after": _checksum(session),
        "other_jobs_unchanged": True,
    }


def undo(session: Session, source_key: str) -> dict[str, Any]:
    _lock(session)
    if not _has_undo(session):
        raise CleanupRefused("there is nothing to undo")
    kept = session.scalar(text(f"SELECT count(*) FROM {UNDO} WHERE source_key = :key"), {
        "key": source_key
    })  # fmt: skip
    if not kept:
        raise CleanupRefused(f"the kept values are not of {source_key}")
    restored = session.execute(
        text(
            "UPDATE jobs j SET title = u.title, description = u.description, "
            "location_text = u.location_text, classifier_version = u.classifier_version "
            f"FROM {UNDO} u WHERE u.id = j.id AND u.source_key = :key AND u.cleaned = "
            "md5(concat_ws(chr(31), j.title, j.description, j.location_text)) RETURNING j.id"
        ),
        {"key": source_key},
    ).all()
    session.execute(text(f"DROP TABLE {UNDO}"))
    return {
        "restored": len(restored),
        "imported_again_or_gone": int(kept) - len(restored),
        "checksum": _checksum(session),
    }


def forget(session: Session, source_key: str) -> dict[str, Any]:
    if not _has_undo(session):
        raise CleanupRefused("there is nothing to forget")
    session.execute(text(f"DROP TABLE {UNDO}"))
    return {"forgotten": True}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="contact_cleanup", description=__doc__.split("\n")[0])
    parser.add_argument("command", choices=("check", "apply", "undo", "forget"))
    parser.add_argument("source_key")
    parser.add_argument("--expect", type=int, help="apply: the number of jobs check found")
    args = parser.parse_args(argv)
    if args.command == "apply" and args.expect is None:
        parser.error("apply needs --expect, the number that check printed")
    try:
        with get_session_factory()() as session, session.begin():
            if args.command == "apply":
                result = apply(session, args.source_key, args.expect)
            else:
                action = {"check": check, "undo": undo, "forget": forget}[args.command]
                result = action(session, args.source_key)
    except CleanupRefused as refused:
        print(json.dumps({"refused": str(refused)}), file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

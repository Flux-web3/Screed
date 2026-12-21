"""Resume import and review.

Import: extract text in-process, detect fields, store only file facts, two
hashes (duplicate detection) and the extracted items. The file itself is
discarded. Review: each item is accepted (optionally edited) or rejected; an
accepted item becomes a profile record marked ``source=resume``. Finishing a
review deletes every remaining item, so only what the user approved is kept.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from typing import Any
from urllib.parse import unquote
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from screed_api.candidate import records
from screed_api.models import ResumeDocument, ResumeExtraction
from screed_api.resume import documents, parser

MAX_RESUMES = 10


class ResumeError(Exception):
    def __init__(
        self, message: str, code: str, status: int = 422, existing_id: UUID | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.existing_id = existing_id


def safe_filename(value: str | None) -> str:
    name = unquote(value or "resume").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    name = re.sub(r"[^\w.\- ()]+", "_", name).strip(" ._") or "resume"
    return name[:200]


def import_resume(
    db: Session,
    user_id: UUID,
    data: bytes,
    filename: str | None,
    now: datetime,
    *,
    max_bytes: int,
) -> ResumeDocument:
    content_sha = hashlib.sha256(data).hexdigest()
    existing = db.scalar(
        select(ResumeDocument).where(
            ResumeDocument.user_id == user_id, ResumeDocument.content_sha256 == content_sha
        )
    )
    if existing is not None:
        raise ResumeError(
            "You already imported this file.", "duplicate_resume", 409, existing_id=existing.id
        )
    count = (
        db.scalar(
            select(func.count())
            .select_from(ResumeDocument)
            .where(ResumeDocument.user_id == user_id)
        )
        or 0
    )
    if count >= MAX_RESUMES:
        raise ResumeError(
            f"You can keep at most {MAX_RESUMES} imported resumes. Delete one first.",
            "limit_reached",
            409,
        )
    name = safe_filename(filename)
    try:
        extracted = documents.extract(data, max_bytes=max_bytes)
    except documents.DocumentError as exc:
        if exc.code in ("unsupported_type", "too_large", "empty"):
            status = (
                413 if exc.code == "too_large" else 415 if exc.code == "unsupported_type" else 422
            )
            raise ResumeError(str(exc), exc.code, status) from None
        # Readable type but no usable text: keep a failed record (no content)
        # so the user sees what happened; they can delete it.
        document = ResumeDocument(
            user_id=user_id,
            filename=name,
            file_type=documents.sniff(data),
            size_bytes=len(data),
            content_sha256=content_sha,
            status="failed",
            error_code=exc.code,
            parser_version=parser.PARSER_VERSION,
            warnings=[],
            created_at=now,
        )
        db.add(document)
        db.flush()
        return document

    text_sha = hashlib.sha256(re.sub(r"\s+", " ", extracted.text).casefold().encode()).hexdigest()
    result = parser.parse(extracted.text)
    warnings = list(result.warnings)
    same_text = db.scalar(
        select(ResumeDocument.id).where(
            ResumeDocument.user_id == user_id, ResumeDocument.text_sha256 == text_sha
        )
    )
    if same_text is not None:
        warnings.append("same_text_as_earlier_import")
    document = ResumeDocument(
        user_id=user_id,
        filename=name,
        file_type=extracted.file_type,
        size_bytes=len(data),
        content_sha256=content_sha,
        text_sha256=text_sha,
        page_count=extracted.page_count,
        status="parsed",
        parser_version=parser.PARSER_VERSION,
        warnings=warnings,
        created_at=now,
    )
    db.add(document)
    db.flush()
    for position, item in enumerate(result.items):
        db.add(
            ResumeExtraction(
                resume_id=document.id,
                user_id=user_id,
                position=position,
                section=item.section,
                payload=item.payload,
                confidence=round(item.confidence, 2),
                rule=item.rule,
                source_excerpt=item.excerpt,
                decision="pending",
            )
        )
    db.flush()
    return document


def owned_resume(db: Session, user_id: UUID, resume_id: UUID) -> ResumeDocument | None:
    row = db.get(ResumeDocument, resume_id)
    return row if row is not None and row.user_id == user_id else None


def items(db: Session, resume_id: UUID) -> list[ResumeExtraction]:
    return list(
        db.scalars(
            select(ResumeExtraction)
            .where(ResumeExtraction.resume_id == resume_id)
            .order_by(ResumeExtraction.position)
        )
    )


def counts(db: Session, user_id: UUID) -> dict[UUID, dict[str, int]]:
    rows = db.execute(
        select(ResumeExtraction.resume_id, ResumeExtraction.decision, func.count())
        .where(ResumeExtraction.user_id == user_id)
        .group_by(ResumeExtraction.resume_id, ResumeExtraction.decision)
    )
    out: dict[UUID, dict[str, int]] = {}
    for resume_id, decision, n in rows:
        out.setdefault(resume_id, {"pending": 0, "accepted": 0, "rejected": 0})[decision] = n
    return out


def pending_skill_names(db: Session, user_id: UUID) -> dict[str, str]:
    """Skills found in resumes and not yet reviewed: canonical key → name."""
    out: dict[str, str] = {}
    for payload in db.scalars(
        select(ResumeExtraction.payload).where(
            ResumeExtraction.user_id == user_id,
            ResumeExtraction.section == "skill",
            ResumeExtraction.decision == "pending",
        )
    ):
        name = str(payload.get("name") or "")
        if name:
            out.setdefault(records.skill_key(name), name)
    return out


_RECORD_SECTIONS = {
    "experience": "experience",
    "education": "education",
    "certification": "certifications",
    "project": "projects",
    "language": "languages",
}


def _record_input(section: str, payload: dict[str, Any]) -> records._Strict:
    kind = _RECORD_SECTIONS[section]
    schema = records.KINDS[kind][1]
    fields = set(schema.model_fields)
    return schema.model_validate({k: v for k, v in payload.items() if k in fields})


def decide(
    db: Session,
    item: ResumeExtraction,
    decision: str,
    now: datetime,
    *,
    edits: dict[str, Any] | None = None,
    confirm: bool = True,
) -> ResumeExtraction:
    """Accept (optionally with edits) or reject one extracted item."""
    if item.decision != "pending":
        raise ResumeError("This item was already reviewed.", "already_decided", 409)
    user_id = item.user_id
    if decision == "reject":
        item.decision = "rejected"
        item.decided_at = now
        return item
    payload = {**item.payload, **(edits or {})}
    try:
        if item.section in _RECORD_SECTIONS:
            data = _record_input(item.section, payload)
            kind = _RECORD_SECTIONS[item.section]
            record = records.create_record(
                db, user_id, kind, data, now, source="resume", resume_id=item.resume_id
            )
            item.applied_record_id = record.id
        elif item.section == "skill":
            data = records.SkillIn(
                name=payload.get("name"),
                verification="confirmed" if confirm else "unconfirmed",
            )
            skill, _ = records.add_skill(
                db, user_id, data, now, source="resume", resume_id=item.resume_id
            )
            item.applied_record_id = skill.id
        else:
            _apply_profile_field(db, user_id, item.section, payload, now)
    except ValidationError as exc:
        missing = sorted({str(e["loc"][0]) for e in exc.errors() if e.get("loc")})
        raise ResumeError(
            "Fill in the missing or invalid fields before accepting: " + ", ".join(missing),
            "needs_edit",
            422,
        ) from None
    except records.RecordError as exc:
        raise ResumeError(str(exc), exc.code, exc.status) from None
    item.decision = "accepted"
    item.decided_at = now
    if edits:
        item.payload = payload
    return item


def _apply_profile_field(
    db: Session, user_id: UUID, section: str, payload: dict[str, Any], now: datetime
) -> None:
    profile = records.get_or_create_profile(db, user_id)
    if section == "headline":
        value = str(payload.get("headline") or "").strip()[:160]
        if not value:
            raise records.RecordError("A headline cannot be empty.", "needs_edit", 422)
        profile.headline = value
    elif section == "summary":
        value = str(payload.get("summary") or "").strip()[:4000]
        if not value:
            raise records.RecordError("A summary cannot be empty.", "needs_edit", 422)
        profile.summary = value
    elif section == "contact":
        url = records._url(str(payload.get("value") or "").strip() or None)
        if not url:
            raise records.RecordError("The link is empty.", "needs_edit", 422)
        urls = list(profile.profile_urls or [])
        if url not in urls:
            if len(urls) >= 5:
                raise records.RecordError(
                    "Your profile already has 5 links. Remove one first.", "links_full"
                )
            profile.profile_urls = [*urls, url]
    records.audit(db, user_id, "update", "profile", None, [section], now)


def finish(db: Session, document: ResumeDocument, now: datetime) -> int:
    """End the review: pending items count as rejected and every item is
    deleted, so only the records the user accepted remain."""
    result = db.execute(delete(ResumeExtraction).where(ResumeExtraction.resume_id == document.id))
    document.status = "reviewed"
    document.reviewed_at = now
    return result.rowcount or 0


def delete_resume(
    db: Session, document: ResumeDocument, now: datetime, *, remove_records: bool
) -> int:
    removed = 0
    if remove_records:
        removed = records.clear_resume_records(db, document.user_id, document.id, now)
    db.delete(document)  # extractions cascade; kept records get resume_id = NULL
    return removed

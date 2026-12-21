"""Structured profile records and skills: validation, CRUD, evidence, audit.

``candidate_skills`` is the one skill list: ``user_profiles.skills`` (the
original flat list) is kept in step with it so existing readers keep working,
and a write to that flat list is applied here (see ``replace_skill_names``).
Proficiency, years and last use are only ever what the candidate supplied.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from screed_api.intelligence import taxonomy
from screed_api.models import (
    CandidateSkill,
    ProfileCertification,
    ProfileChangeEvent,
    ProfileEducation,
    ProfileExperience,
    ProfileLanguage,
    ProfileProject,
    UserProfile,
)
from screed_api.preferences import canonical_skill, clean_text

MAX_RECORDS = 50
MAX_SKILLS = 150

Text200 = Annotated[str, Field(min_length=1, max_length=200)]


class RecordError(Exception):
    def __init__(self, message: str, code: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("*", mode="before")
    @classmethod
    def _blank(cls, value: Any) -> Any:
        if isinstance(value, str):
            value = clean_text(value) if "\n" not in value else value.strip()
            return value or None
        return value


def _url(value: str | None) -> str | None:
    if value is None:
        return None
    return str(HttpUrl(value if re.match(r"^https?://", value, re.I) else f"https://{value}"))[
        :2048
    ]


class ExperienceIn(_Strict):
    title: Text200
    company: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    start_date: date | None = None
    end_date: date | None = None
    is_current: bool = False
    description: str | None = Field(default=None, max_length=4000)
    achievements: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(
        default_factory=list, max_length=20
    )

    @model_validator(mode="after")
    def _dates(self) -> ExperienceIn:
        if self.is_current:
            self.end_date = None
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        return self


class EducationIn(_Strict):
    institution: Text200
    qualification: str | None = Field(default=None, max_length=200)
    field_of_study: str | None = Field(default=None, max_length=200)
    start_date: date | None = None
    end_date: date | None = None
    grade: str | None = Field(default=None, max_length=80)

    @model_validator(mode="after")
    def _dates(self) -> EducationIn:
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        return self


class CertificationIn(_Strict):
    name: Text200
    issuer: str | None = Field(default=None, max_length=200)
    issued_on: date | None = None
    expires_on: date | None = None
    credential_url: str | None = Field(default=None, max_length=2048)

    @field_validator("credential_url")
    @classmethod
    def _check_url(cls, value: str | None) -> str | None:
        return _url(value)


class ProjectIn(_Strict):
    name: Text200
    description: str | None = Field(default=None, max_length=4000)
    url: str | None = Field(default=None, max_length=2048)
    skills: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(
        default_factory=list, max_length=30
    )

    @field_validator("url")
    @classmethod
    def _check_url(cls, value: str | None) -> str | None:
        return _url(value)

    @field_validator("skills")
    @classmethod
    def _skills(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(canonical_skill(v) for v in value if v.strip()))


class LanguageIn(_Strict):
    language: Annotated[str, Field(min_length=2, max_length=80)]
    proficiency: Literal["basic", "conversational", "professional", "native"] | None = None


class EvidenceLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["experience", "education", "project", "certification"]
    id: UUID


class SkillIn(_Strict):
    name: Annotated[str, Field(min_length=1, max_length=80)]
    proficiency: Literal["beginner", "intermediate", "advanced", "expert"] | None = None
    years_experience: float | None = Field(default=None, ge=0, le=60)
    last_used_on: date | None = None
    evidence: list[EvidenceLink] = Field(default_factory=list, max_length=20)
    verification: Literal["confirmed", "unconfirmed"] = "confirmed"


class SkillUpdate(_Strict):
    """PATCH: omitted fields unchanged, ``null`` clears."""

    name: str | None = Field(default=None, min_length=1, max_length=80)
    proficiency: Literal["beginner", "intermediate", "advanced", "expert"] | None = None
    years_experience: float | None = Field(default=None, ge=0, le=60)
    last_used_on: date | None = None
    evidence: list[EvidenceLink] | None = Field(default=None, max_length=20)
    verification: Literal["confirmed", "unconfirmed"] | None = None


KINDS: dict[str, tuple[type, type[_Strict]]] = {
    "experience": (ProfileExperience, ExperienceIn),
    "education": (ProfileEducation, EducationIn),
    "certifications": (ProfileCertification, CertificationIn),
    "projects": (ProfileProject, ProjectIn),
    "languages": (ProfileLanguage, LanguageIn),
}
EVIDENCE_MODELS = {
    "experience": ProfileExperience,
    "education": ProfileEducation,
    "project": ProfileProject,
    "certification": ProfileCertification,
}
ORDER = {
    "experience": (
        ProfileExperience.is_current.desc(),
        ProfileExperience.start_date.desc().nulls_last(),
    ),
    "education": (ProfileEducation.end_date.desc().nulls_first(),),
    "certifications": (ProfileCertification.issued_on.desc().nulls_last(),),
    "projects": (ProfileProject.created_at.desc(),),
    "languages": (ProfileLanguage.language,),
}


# --- profile row, version and audit ----------------------------------------------


def get_or_create_profile(db: Session, user_id: UUID) -> UserProfile:
    profile = db.get(UserProfile, user_id)
    if profile is None:
        profile = UserProfile(user_id=user_id)
        db.add(profile)
        db.flush()
        db.refresh(profile)
    return profile


def audit(
    db: Session,
    user_id: UUID,
    action: str,
    entity: str,
    entity_id: UUID | None,
    fields: list[str],
    now: datetime,
    via: str = "web",
) -> None:
    """Record what changed (field names only) and bump the profile version."""
    db.add(
        ProfileChangeEvent(
            user_id=user_id,
            action=action,
            entity=entity,
            entity_id=entity_id,
            fields=sorted(fields),
            via=via,
            created_at=now,
        )
    )
    profile = get_or_create_profile(db, user_id)
    profile.version = (profile.version or 1) + 1
    profile.updated_at = now


# --- generic records -------------------------------------------------------------


def _language_key(name: str) -> str:
    return clean_text(name).casefold()


def list_records(db: Session, user_id: UUID, kind: str) -> list[Any]:
    model, _ = KINDS[kind]
    return list(db.scalars(select(model).where(model.user_id == user_id).order_by(*ORDER[kind])))


def get_record(db: Session, user_id: UUID, kind: str, record_id: UUID) -> Any | None:
    model, _ = KINDS[kind]
    row = db.get(model, record_id)
    return row if row is not None and row.user_id == user_id else None


def create_record(
    db: Session,
    user_id: UUID,
    kind: str,
    data: _Strict,
    now: datetime,
    *,
    source: str = "manual",
    resume_id: UUID | None = None,
    via: str = "web",
) -> Any:
    model, _ = KINDS[kind]
    count = db.scalar(select(func.count()).select_from(model).where(model.user_id == user_id)) or 0
    if count >= MAX_RECORDS:
        raise RecordError(f"You can keep at most {MAX_RECORDS} {kind} records.", "limit_reached")
    values = data.model_dump()
    if kind == "languages":
        key = _language_key(values["language"])
        existing = db.scalar(
            select(ProfileLanguage).where(
                ProfileLanguage.user_id == user_id, ProfileLanguage.language_key == key
            )
        )
        if existing is not None:
            raise RecordError("This language is already in your profile.", "duplicate_language")
        values["language_key"] = key
    row = model(
        user_id=user_id,
        source=source,
        resume_id=resume_id,
        created_at=now,
        updated_at=now,
        **values,
    )
    db.add(row)
    db.flush()
    audit(db, user_id, "create", kind, row.id, list(values), now, via)
    return row


def update_record(db: Session, row: Any, kind: str, data: _Strict, now: datetime) -> Any:
    values = data.model_dump()
    changed = [name for name, value in values.items() if getattr(row, name) != value]
    if kind == "languages":
        key = _language_key(values["language"])
        clash = db.scalar(
            select(ProfileLanguage.id).where(
                ProfileLanguage.user_id == row.user_id,
                ProfileLanguage.language_key == key,
                ProfileLanguage.id != row.id,
            )
        )
        if clash is not None:
            raise RecordError("This language is already in your profile.", "duplicate_language")
        values["language_key"] = key
    for name, value in values.items():
        setattr(row, name, value)
    if changed:
        row.updated_at = now
        audit(db, row.user_id, "update", kind, row.id, changed, now)
    return row


def delete_record(db: Session, row: Any, kind: str, now: datetime) -> None:
    user_id, record_id = row.user_id, row.id
    db.delete(row)
    db.flush()
    # Drop links that pointed at it from skills' evidence.
    singular = {"certifications": "certification", "projects": "project"}.get(kind, kind)
    for skill in db.scalars(select(CandidateSkill).where(CandidateSkill.user_id == user_id)):
        kept = [
            e
            for e in skill.evidence or []
            if not (e.get("kind") == singular and e.get("id") == str(record_id))
        ]
        if len(kept) != len(skill.evidence or []):
            skill.evidence = kept
    audit(db, user_id, "delete", kind, record_id, [], now)


# --- skills ------------------------------------------------------------------------


def skill_key(name: str) -> str:
    return canonical_skill(name)


def display_name(name: str) -> str:
    key = skill_key(name)
    return key if key in taxonomy.SKILLS else clean_text(name)


def _validate_evidence(
    db: Session, user_id: UUID, links: list[EvidenceLink]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for link in links:
        model = EVIDENCE_MODELS[link.kind]
        row = db.get(model, link.id)
        if row is None or row.user_id != user_id:
            raise RecordError(
                "Evidence must be one of your own profile records.", "invalid_evidence", 422
            )
        label = (
            getattr(row, "title", None)
            or getattr(row, "name", None)
            or getattr(row, "institution", "")
        )
        entry = {"kind": link.kind, "id": str(link.id), "label": label[:200]}
        if entry not in out:
            out.append(entry)
    return out


def list_skills(db: Session, user_id: UUID) -> list[CandidateSkill]:
    return list(
        db.scalars(
            select(CandidateSkill)
            .where(CandidateSkill.user_id == user_id)
            .order_by(CandidateSkill.verification, CandidateSkill.name)
        )
    )


def sync_profile_skills(db: Session, user_id: UUID) -> None:
    """Keep the original flat list (confirmed skills, by name) in step,
    preserving its existing order and appending new skills."""
    db.flush()
    confirmed = list(
        db.scalars(
            select(CandidateSkill.name)
            .where(CandidateSkill.user_id == user_id, CandidateSkill.verification == "confirmed")
            .order_by(CandidateSkill.created_at, CandidateSkill.name)
        )
    )
    profile = get_or_create_profile(db, user_id)
    alive = set(confirmed)
    ordered = [name for name in profile.skills or [] if name in alive]
    profile.skills = ordered + [name for name in confirmed if name not in ordered]


def find_skill(db: Session, user_id: UUID, name: str) -> CandidateSkill | None:
    return db.scalar(
        select(CandidateSkill).where(
            CandidateSkill.user_id == user_id, CandidateSkill.skill_key == skill_key(name)
        )
    )


def add_skill(
    db: Session,
    user_id: UUID,
    data: SkillIn,
    now: datetime,
    *,
    source: str = "manual",
    resume_id: UUID | None = None,
    via: str = "web",
) -> tuple[CandidateSkill, bool]:
    """Add a skill, or fold into the existing one with the same canonical key.
    Returns (skill, created)."""
    existing = find_skill(db, user_id, data.name)
    evidence = _validate_evidence(db, user_id, data.evidence)
    if existing is not None:
        alias = clean_text(data.name)
        if alias.casefold() != existing.name.casefold() and alias not in (existing.aliases or []):
            existing.aliases = [*(existing.aliases or []), alias][:10]
        for entry in evidence:
            if entry not in (existing.evidence or []):
                existing.evidence = [*(existing.evidence or []), entry]
        if data.verification == "confirmed" and existing.verification != "confirmed":
            existing.verification = "confirmed"
        existing.updated_at = now
        audit(db, user_id, "update", "skills", existing.id, ["aliases", "evidence"], now, via)
        sync_profile_skills(db, user_id)
        return existing, False
    count = (
        db.scalar(
            select(func.count())
            .select_from(CandidateSkill)
            .where(CandidateSkill.user_id == user_id)
        )
        or 0
    )
    if count >= MAX_SKILLS:
        raise RecordError(f"You can keep at most {MAX_SKILLS} skills.", "limit_reached")
    skill = CandidateSkill(
        user_id=user_id,
        name=display_name(data.name),
        skill_key=skill_key(data.name),
        aliases=[],
        proficiency=data.proficiency,
        years_experience=data.years_experience,
        last_used_on=data.last_used_on,
        evidence=evidence,
        source=source,
        verification=data.verification,
        resume_id=resume_id,
        created_at=now,
        updated_at=now,
    )
    db.add(skill)
    db.flush()
    audit(db, user_id, "create", "skills", skill.id, ["name"], now, via)
    sync_profile_skills(db, user_id)
    return skill, True


def update_skill(
    db: Session, skill: CandidateSkill, data: SkillUpdate, now: datetime
) -> CandidateSkill:
    fields = data.model_fields_set
    if "name" in fields and data.name:
        key = skill_key(data.name)
        if key != skill.skill_key:
            clash = find_skill(db, skill.user_id, data.name)
            if clash is not None:
                raise RecordError(
                    "You already have this skill; merge the two instead.", "duplicate_skill"
                )
            skill.skill_key = key
        skill.name = display_name(data.name)
    for name in ("proficiency", "years_experience", "last_used_on"):
        if name in fields:
            setattr(skill, name, getattr(data, name))
    if "verification" in fields and data.verification:
        skill.verification = data.verification
    if "evidence" in fields:
        skill.evidence = _validate_evidence(db, skill.user_id, data.evidence or [])
    skill.updated_at = now
    audit(db, skill.user_id, "update", "skills", skill.id, sorted(fields), now)
    sync_profile_skills(db, skill.user_id)
    return skill


def delete_skill(db: Session, skill: CandidateSkill, now: datetime) -> None:
    user_id, skill_id = skill.user_id, skill.id
    db.delete(skill)
    audit(db, user_id, "delete", "skills", skill_id, [], now)
    sync_profile_skills(db, user_id)


def merge_skills(
    db: Session, keep: CandidateSkill, others: list[CandidateSkill], now: datetime
) -> CandidateSkill:
    """Fold duplicates into ``keep``: names become aliases, evidence is united,
    candidate-supplied values are kept from ``keep`` first, then the others."""
    for other in others:
        if other.id == keep.id:
            continue
        aliases = [*(keep.aliases or []), other.name, *(other.aliases or [])]
        keep.aliases = [a for a in dict.fromkeys(aliases) if a.casefold() != keep.name.casefold()][
            :10
        ]
        for entry in other.evidence or []:
            if entry not in (keep.evidence or []):
                keep.evidence = [*(keep.evidence or []), entry]
        for name in ("proficiency", "years_experience", "last_used_on"):
            if getattr(keep, name) is None and getattr(other, name) is not None:
                setattr(keep, name, getattr(other, name))
        if other.verification == "confirmed":
            keep.verification = "confirmed"
        db.delete(other)
    keep.updated_at = now
    audit(db, keep.user_id, "merge", "skills", keep.id, ["aliases", "evidence"], now)
    sync_profile_skills(db, keep.user_id)
    return keep


def replace_skill_names(db: Session, user_id: UUID, names: list[str], now: datetime) -> None:
    """Apply a write to the flat ``user_profiles.skills`` list: add the listed
    skills (confirmed, manual) and remove confirmed skills not listed."""
    wanted = {skill_key(n): n for n in names if n.strip()}
    for skill in list_skills(db, user_id):
        if skill.verification == "confirmed" and skill.skill_key not in wanted:
            db.delete(skill)
    db.flush()
    for name in wanted.values():
        existing = find_skill(db, user_id, name)
        if existing is None:
            add_skill(db, user_id, SkillIn(name=name), now)
        elif existing.verification != "confirmed":
            existing.verification = "confirmed"
    audit(db, user_id, "replace", "skills", None, ["skills"], now)
    get_or_create_profile(db, user_id).skills = []
    db.flush()
    sync_profile_skills(db, user_id)
    # The caller's order wins for the flat list.
    names = {skill_key(n): display_name(n) for n in wanted.values()}
    current = get_or_create_profile(db, user_id).skills
    get_or_create_profile(db, user_id).skills = [names[k] for k in names if names[k] in current]


def adopt_legacy_skills(db: Session, user_id: UUID, now: datetime) -> None:
    """One-time: a profile written before structured skills existed."""
    profile = db.get(UserProfile, user_id)
    if profile is None or not profile.skills:
        return
    exists = db.scalar(select(CandidateSkill.id).where(CandidateSkill.user_id == user_id).limit(1))
    if exists is not None:
        return
    for name in profile.skills:
        if name.strip() and find_skill(db, user_id, name) is None:
            db.add(
                CandidateSkill(
                    user_id=user_id,
                    name=display_name(name),
                    skill_key=skill_key(name),
                    aliases=[],
                    evidence=[],
                    source="manual",
                    verification="confirmed",
                    created_at=now,
                    updated_at=now,
                )
            )
            db.flush()


# --- evidence detected in the candidate's own records --------------------------------


def _patterns(skill: CandidateSkill) -> list[re.Pattern[str]]:
    aliases = list(taxonomy.SKILLS.get(skill.skill_key, ())) + [skill.name, *(skill.aliases or [])]
    return [taxonomy.skill_pattern(a) for a in dict.fromkeys(a.casefold() for a in aliases) if a]


def record_texts(db: Session, user_id: UUID) -> list[tuple[str, UUID, str, str]]:
    """(kind, id, label, searchable text) for each of the user's records."""
    out: list[tuple[str, UUID, str, str]] = []
    for row in list_records(db, user_id, "experience"):
        text = " ".join([row.title, row.description or "", *(row.achievements or [])])
        out.append(
            (
                "experience",
                row.id,
                f"{row.title}" + (f" at {row.company}" if row.company else ""),
                text,
            )
        )
    for row in list_records(db, user_id, "projects"):
        out.append(
            ("project", row.id, row.name, " ".join([row.name, row.description or "", *row.skills]))
        )
    for row in list_records(db, user_id, "education"):
        text = " ".join(filter(None, [row.qualification, row.field_of_study]))
        out.append(("education", row.id, row.institution, text))
    for row in list_records(db, user_id, "certifications"):
        out.append(("certification", row.id, row.name, row.name))
    return out


def evidence_for(
    skill: CandidateSkill, texts: list[tuple[str, UUID, str, str]]
) -> list[dict[str, Any]]:
    """User-linked evidence first, then records whose text names the skill."""
    out = [dict(entry, linked_by="user") for entry in skill.evidence or []]
    linked = {(e["kind"], e["id"]) for e in out}
    patterns = _patterns(skill)
    for kind, record_id, label, text in texts:
        if (kind, str(record_id)) in linked:
            continue
        if any(p.search(text) for p in patterns):
            out.append(
                {"kind": kind, "id": str(record_id), "label": label[:200], "linked_by": "detected"}
            )
    return out


def clear_resume_records(db: Session, user_id: UUID, resume_id: UUID, now: datetime) -> int:
    """Remove every record and skill that came from one resume."""
    removed = 0
    for model in (*{m for m, _ in KINDS.values()}, CandidateSkill):
        result = db.execute(
            delete(model).where(model.user_id == user_id, model.resume_id == resume_id)
        )
        removed += result.rowcount or 0
    if removed:
        prune_evidence(db, user_id)
        audit(db, user_id, "delete", "resume_records", resume_id, [], now)
        sync_profile_skills(db, user_id)
    return removed


def prune_evidence(db: Session, user_id: UUID) -> None:
    """Drop skill evidence links whose record no longer exists."""
    db.flush()
    alive = {(kind, str(rid)) for kind, rid, _, _ in record_texts(db, user_id)}
    for skill in list_skills(db, user_id):
        kept = [e for e in skill.evidence or [] if (e.get("kind"), e.get("id")) in alive]
        if len(kept) != len(skill.evidence or []):
            skill.evidence = kept

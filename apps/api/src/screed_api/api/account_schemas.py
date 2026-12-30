"""Request/response schemas for accounts, profiles, preferences, saved jobs and
matches. Database models are never returned directly."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from screed_api.api.schemas import JobSummary
from screed_api.models.account import EDUCATION_LEVELS
from screed_api.preferences import Criteria, NotificationSettings, canonical_skill, dedupe_text

EducationLevel = Literal[
    "secondary", "vocational", "associate", "bachelor", "master", "doctorate", "other"
]
assert set(EducationLevel.__args__) == set(EDUCATION_LEVELS)  # type: ignore[attr-defined]

# Passwords are bounded generously here; the policy (min/max) is enforced by
# the auth service so its message is consistent.
Password = Field(min_length=1, max_length=1024)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- auth ---------------------------------------------------------------------------


class RegisterRequest(_Strict):
    email: str = Field(max_length=320, examples=["ada@example.com"])
    password: str = Password
    display_name: str | None = Field(default=None, min_length=1, max_length=80)


class Accepted(BaseModel):
    status: Literal["accepted"] = "accepted"
    message: str
    #: "available": a real email provider is configured; "unavailable": no
    #: email was sent because delivery is not configured; "development": sent to
    #: a local test/development sink, not to an inbox.
    email_delivery: Literal["available", "unavailable", "development"] = "available"


class LoginRequest(_Strict):
    email: str = Field(max_length=320)
    password: str = Password
    client_label: str | None = Field(default=None, max_length=60, examples=["web"])


class SessionToken(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    session_id: UUID
    expires_at: datetime


class MiniAppLoginRequest(_Strict):
    #: The raw, signed ``Telegram.WebApp.initData`` string — never initDataUnsafe.
    init_data: str = Field(min_length=1, max_length=4096)


class EmailRequest(_Strict):
    email: str = Field(max_length=320)


class TokenRequest(_Strict):
    token: str = Field(min_length=1, max_length=200)


class PasswordResetConfirm(_Strict):
    token: str = Field(min_length=1, max_length=200)
    new_password: str = Password


class PasswordChange(_Strict):
    current_password: str = Password
    new_password: str = Password


class AccountDeletion(_Strict):
    #: Required when the account has a password (``AccountOut.has_password``).
    password: str | None = Field(default=None, min_length=1, max_length=1024)
    #: Required instead when it has none, with a sign-in from the last 15 minutes.
    confirm: Literal["DELETE"] | None = None


# --- account ------------------------------------------------------------------------


class IdentityOut(BaseModel):
    provider: str
    #: Shown for email identities only; other providers' identifiers are opaque.
    email: str | None = None
    verified: bool
    linked_at: datetime


class AccountOut(BaseModel):
    id: UUID
    status: str
    email: str | None
    email_verified: bool
    created_at: datetime
    last_login_at: datetime | None
    #: False for accounts created from Telegram: they confirm deletion differently.
    has_password: bool
    identities: list[IdentityOut]
    #: Roles an operator gave to this account, e.g. ``owner``. Almost always empty.
    roles: list[str] = []


class SessionOut(BaseModel):
    id: UUID
    created_at: datetime
    last_used_at: datetime
    expires_at: datetime
    client_label: str | None
    current: bool


# --- profile ------------------------------------------------------------------------


class ProfileOut(BaseModel):
    display_name: str | None
    headline: str | None
    summary: str | None
    years_experience: int | None
    country_code: str | None
    preferred_locations: list[str]
    skills: list[str]
    industries: list[str]
    education_level: str | None
    profile_urls: list[str]
    availability: str | None = None
    available_from: date | None = None
    work_authorization_countries: list[str] = []
    version: int = 1
    updated_at: datetime


class ProfileUpdate(_Strict):
    """Partial update: omitted fields are unchanged; ``null`` clears a field."""

    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    headline: str | None = Field(default=None, min_length=1, max_length=160)
    summary: str | None = Field(default=None, min_length=1, max_length=4000)
    years_experience: int | None = Field(default=None, ge=0, le=60)
    country_code: str | None = Field(default=None, pattern=r"^[A-Za-z]{2}$")
    preferred_locations: list[str] | None = Field(default=None, max_length=20)
    skills: list[str] | None = Field(default=None, max_length=50)
    industries: list[str] | None = Field(default=None, max_length=20)
    education_level: EducationLevel | None = None
    profile_urls: list[str] | None = Field(default=None, max_length=5)
    #: Voluntary: when the candidate could start and where they may work.
    availability: (
        Literal["immediately", "two_weeks", "one_month", "three_months", "not_looking"] | None
    ) = None
    available_from: date | None = None
    work_authorization_countries: list[Annotated[str, Field(pattern=r"^[A-Za-z]{2}$")]] | None = (
        Field(default=None, max_length=30)
    )

    @field_validator("work_authorization_countries")
    @classmethod
    def _countries(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else list(dict.fromkeys(v.upper() for v in value))

    @field_validator("display_name", "headline", "summary")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value

    @field_validator("country_code")
    @classmethod
    def _upper(cls, value: str | None) -> str | None:
        return value.upper() if value else value

    @field_validator("preferred_locations")
    @classmethod
    def _locations(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        if any(len(v.strip()) > 100 for v in value):
            raise ValueError("locations must be at most 100 characters")
        return dedupe_text(value)

    @field_validator("industries")
    @classmethod
    def _industries(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        if any(len(v.strip()) > 80 for v in value):
            raise ValueError("industries must be at most 80 characters")
        return dedupe_text(value, casefold=True)

    @field_validator("skills")
    @classmethod
    def _skills(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        out: list[str] = []
        for skill in value:
            if len(skill.strip()) > 80:
                raise ValueError("skills must be at most 80 characters")
            canonical = canonical_skill(skill)
            if canonical and canonical not in out:
                out.append(canonical)
        return out

    @field_validator("profile_urls")
    @classmethod
    def _urls(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        out: list[str] = []
        for url in value:
            url = url.strip()
            parts = urlsplit(url)
            if len(url) > 500 or parts.scheme not in ("http", "https") or not parts.netloc:
                raise ValueError(
                    "profile URLs must be absolute http(s) URLs of at most 500 characters"
                )
            if parts.username or parts.password:
                raise ValueError("profile URLs must not contain credentials")
            if url not in out:
                out.append(url)
        return out


# --- preferences -----------------------------------------------------------------------


class PreferenceCreate(_Strict):
    name: str = Field(default="Default", min_length=1, max_length=80)
    criteria: Criteria = Field(default_factory=Criteria)
    notifications: NotificationSettings = Field(default_factory=NotificationSettings)
    is_active: bool = True
    make_default: bool = False

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("name must not be blank")
        return value


class PreferenceReplace(_Strict):
    name: str = Field(min_length=1, max_length=80)
    criteria: Criteria
    #: Full replacement: omitted notification settings reset to the defaults (off).
    notifications: NotificationSettings = Field(default_factory=NotificationSettings)
    #: Optimistic concurrency: rejected with 409 if the stored version differs.
    expected_version: int | None = Field(default=None, ge=1)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return PreferenceCreate._name(value)


class MatchingState(BaseModel):
    status: Literal["current", "stale", "never_calculated", "inactive"]
    computed_at: datetime | None
    model_version: str


class PreferenceOut(BaseModel):
    id: UUID
    name: str
    is_default: bool
    is_active: bool
    version: int
    criteria: dict[str, Any]
    notifications: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    matching: MatchingState


class ProfilePlacesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    places: list[Annotated[str, Field(max_length=20)]] = Field(
        min_length=1, max_length=40, description="Country codes and remote areas"
    )


# --- saved jobs ---------------------------------------------------------------------


class SavedJobOut(BaseModel):
    job: JobSummary
    saved_at: datetime


class SavedJobPage(BaseModel):
    items: list[SavedJobOut]
    next_cursor: str | None
    limit: int


# --- marks on jobs ------------------------------------------------------------------


class MarkedJob(BaseModel):
    """A job on one of the lists of marks. The marks are independent of each other."""

    job_id: UUID
    title: str
    company_name: str | None
    location_text: str | None
    #: False when the job page no longer exists.
    available: bool
    viewed: bool
    #: This job or a copy of it, like ``not_interested``.
    hidden: bool
    not_interested: bool


class HiddenJobOut(MarkedJob):
    hidden_at: datetime


class HiddenJobPage(BaseModel):
    items: list[HiddenJobOut]
    next_cursor: str | None
    limit: int
    total: int


class HiddenJobState(BaseModel):
    hidden: bool


class NotInterestedJobOut(MarkedJob):
    not_interested_at: datetime


class NotInterestedJobPage(BaseModel):
    items: list[NotInterestedJobOut]
    next_cursor: str | None
    limit: int
    total: int


class NotInterestedState(BaseModel):
    not_interested: bool


class ViewedJobOut(MarkedJob):
    #: The last time it was opened.
    viewed_at: datetime


class ViewedJobPage(BaseModel):
    items: list[ViewedJobOut]
    next_cursor: str | None
    limit: int
    total: int


# --- matches ------------------------------------------------------------------------


class MatchSummary(BaseModel):
    job: JobSummary
    score: int
    category: str
    summary: str
    matched: list[str]
    unmatched: list[str]
    missing_information: list[str]
    first_matched_at: datetime
    computed_at: datetime
    previous_score: int | None
    score_changed_at: datetime | None


class RecommendationPage(BaseModel):
    preference_id: UUID
    matching: MatchingState
    items: list[MatchSummary]
    next_cursor: str | None
    sort: str
    limit: int


class MatchPlace(BaseModel):
    """One choice of the location filter. ``value`` goes into ``place``."""

    value: str
    label: str
    #: The official name, when the label is short for it.
    name: str
    kind: Literal["area", "country"]
    count: int = Field(description="Current matches this choice finds")
    in_profile: bool


class MatchPlaces(BaseModel):
    places: list[MatchPlace]


class NewMatches(BaseModel):
    """Matches the user has not had the chance to see. ``since`` is the end of the previous
    visit; it is empty for a first visit, and then nothing is called new."""

    since: datetime | None
    total: int
    items: list[MatchSummary]
    next_cursor: str | None
    limit: int
    #: Send this back with ``POST /v1/me/matches/visit`` once the list is on the screen.
    seen_through: datetime | None


class MatchVisitIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preference_id: UUID
    seen_through: AwareDatetime | None = None


class StoredMatch(BaseModel):
    score: int
    category: str
    model_version: str
    is_current: bool
    first_matched_at: datetime
    computed_at: datetime
    previous_score: int | None
    score_changed_at: datetime | None


class EducationFit(BaseModel):
    """What the advert asks for beside the profile. It is not part of the score."""

    level: str
    status: Literal["met", "not_met", "unknown"]
    asks: str
    message: str
    #: The advert's own words.
    quote: str


class MatchDetail(BaseModel):
    job: JobSummary
    preference_id: UUID
    #: Evaluated now against the live job and preference profile.
    evaluation: dict[str, Any]
    #: The persisted result, if one exists (with its history fields).
    stored: StoredMatch | None
    #: None when the advert asks for no education, or does not say.
    education: EducationFit | None = None


class RecalculationOut(BaseModel):
    preference_id: UUID
    mode: str
    evaluated: int
    stored: int
    removed: int
    #: Current matches this user sees: hidden jobs are left out.
    shown: int
    matching: MatchingState

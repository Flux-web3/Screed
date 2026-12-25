"""Support contacts: the public list, and the owner's editing of it."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import Response
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from screed_api.api.deps import DbDep, NowDep, SettingsDep, commit
from screed_api.api.owner import OwnerDep
from screed_api.auth.service import audit
from screed_api.models import SupportContact
from screed_api.support.contacts import MOST_CONTACTS, InvalidContact, Kind, clean_value, href

router = APIRouter(tags=["support"])

#: One writer at a time, so that the limit and the order hold.
_LOCK = text("SELECT pg_advisory_xact_lock(hashtext('support_contacts'))")


def _one_line(value: str) -> str:
    line = " ".join(value.split())
    if not line.isprintable():
        raise ValueError("must be plain text")
    return line


Line = Annotated[str, AfterValidator(_one_line)]


class SupportContactPublic(BaseModel):
    id: UUID
    kind: Kind
    label: str
    value: str
    href: str = Field(description="Made by the server from the checked value")
    note: str | None


class SupportContactOut(SupportContactPublic):
    active: bool
    updated_at: datetime


class SupportContactIn(BaseModel):
    kind: Kind
    label: Line = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=500)
    note: Line | None = Field(default=None, max_length=200)
    active: bool


class SupportOrder(BaseModel):
    ids: list[UUID] = Field(max_length=MOST_CONTACTS)


def _ordered(db: Session) -> list[SupportContact]:
    return list(
        db.scalars(
            select(SupportContact).order_by(SupportContact.position, SupportContact.created_at)
        )
    )


def _public(contact: SupportContact) -> dict[str, object]:
    return {
        "id": contact.id,
        "kind": contact.kind,
        "label": contact.label,
        "value": contact.value,
        "href": href(contact.kind, contact.value),
        "note": contact.note,
    }


def _out(contact: SupportContact) -> SupportContactOut:
    return SupportContactOut(
        **_public(contact), active=contact.active, updated_at=contact.updated_at
    )


def _write(contact: SupportContact, body: SupportContactIn, now: datetime) -> None:
    if not body.label:
        raise HTTPException(422, "Enter a name for this contact")
    try:
        contact.value = clean_value(body.kind, body.value)
    except InvalidContact as error:
        raise HTTPException(422, str(error)) from None
    contact.kind = body.kind
    contact.label = body.label
    contact.note = body.note or None
    contact.active = body.active
    contact.updated_at = now


@router.get(
    "/v1/support",
    response_model=list[SupportContactPublic],
    summary="Ways to reach SCREED's support",
)
def support(db: DbDep) -> list[SupportContactPublic]:
    return [SupportContactPublic(**_public(c)) for c in _ordered(db) if c.active]


@router.get(
    "/v1/owner/contacts",
    response_model=list[SupportContactOut],
    summary="Every support contact, also those switched off",
)
def list_contacts(owner: OwnerDep, db: DbDep) -> list[SupportContactOut]:
    return [_out(c) for c in _ordered(db)]


@router.post(
    "/v1/owner/contacts",
    response_model=SupportContactOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add a support contact at the end of the list",
)
def add_contact(
    body: SupportContactIn, owner: OwnerDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> SupportContactOut:
    db.execute(_LOCK)
    count, last = db.execute(
        select(func.count(SupportContact.id), func.max(SupportContact.position))
    ).one()
    if count >= MOST_CONTACTS:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"There can be {MOST_CONTACTS} contacts. Delete one first"
        )
    contact = SupportContact(position=0 if last is None else last + 1, created_at=now)
    _write(contact, body, now)
    db.add(contact)
    audit(db, "support_contact_added", owner.user_id, now, kind=contact.kind)
    db.flush()
    out = _out(contact)
    commit(db, settings)
    return out


@router.put(
    "/v1/owner/contacts/order",
    response_model=list[SupportContactOut],
    summary="Put the contacts in a new order",
)
def order_contacts(
    body: SupportOrder, owner: OwnerDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> list[SupportContactOut]:
    db.execute(_LOCK)
    contacts = {c.id: c for c in _ordered(db)}
    if len(body.ids) != len(contacts) or set(body.ids) != set(contacts):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The contacts have changed. Reload the page and try again"
        )
    for position, contact_id in enumerate(body.ids):
        contacts[contact_id].position = position
    out = [_out(contacts[i]) for i in body.ids]
    commit(db, settings)
    return out


def _find(db: Session, contact_id: UUID) -> SupportContact:
    contact = db.get(SupportContact, contact_id)
    if contact is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found")
    return contact


@router.put(
    "/v1/owner/contacts/{contact_id}",
    response_model=SupportContactOut,
    summary="Change a support contact, or switch it on or off",
)
def change_contact(
    contact_id: UUID,
    body: SupportContactIn,
    owner: OwnerDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> SupportContactOut:
    contact = _find(db, contact_id)
    _write(contact, body, now)
    audit(db, "support_contact_changed", owner.user_id, now, kind=contact.kind)
    out = _out(contact)
    commit(db, settings)
    return out


@router.delete(
    "/v1/owner/contacts/{contact_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a support contact",
)
def delete_contact(
    contact_id: UUID, owner: OwnerDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Response:
    contact = _find(db, contact_id)
    audit(db, "support_contact_deleted", owner.user_id, now, kind=contact.kind)
    db.delete(contact)
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

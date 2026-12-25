"""Support contacts: what the owner may write, and what everyone may read."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker
from test_accounts_postgres import Env
from test_owner_postgres import owner, verified

from screed_api.support.contacts import MOST_CONTACTS, InvalidContact, clean_value, href

PATH = "/v1/owner/contacts"
Headers = dict[str, str]


@pytest.fixture()
def env(pg_session_factory: sessionmaker[Session]) -> Env:
    return Env(pg_session_factory)


def contact(**changes: Any) -> dict[str, Any]:
    return {
        "kind": "email",
        "label": "Help desk",
        "value": "help@example.com",
        "note": None,
        "active": True,
        **changes,
    }


def add(env: Env, headers: Headers, **changes: Any) -> dict[str, Any]:
    response = env.client.post(PATH, headers=headers, json=contact(**changes))
    assert response.status_code == 201, response.text
    return response.json()


def public(env: Env) -> list[str]:
    response = env.client.get("/v1/support")
    assert response.status_code == 200
    return [c["label"] for c in response.json()]


@pytest.mark.postgres
def test_the_owner_adds_changes_orders_switches_and_deletes(env: Env) -> None:
    headers = owner(env)
    assert public(env) == []
    mail = add(env, headers)
    chat = add(env, headers, kind="whatsapp", label="Chat", value="+234 (801) 234-5678")
    off = add(env, headers, kind="telegram", label="Later", value="@screed_help", active=False)
    assert public(env) == ["Help desk", "Chat"]
    assert set(env.client.get("/v1/support").json()[0]) == {
        "id", "kind", "label", "value", "href", "note",
    }  # fmt: skip

    order = [chat["id"], off["id"], mail["id"]]
    assert env.client.put(f"{PATH}/order", headers=headers, json={"ids": order}).status_code == 200
    assert public(env) == ["Chat", "Help desk"]

    changed = contact(kind="telegram", label=" Later  on ", value="t.me/screed_help", note=" ")
    response = env.client.put(f"{PATH}/{off['id']}", headers=headers, json=changed)
    assert response.status_code == 200, response.text
    assert (response.json()["label"], response.json()["value"], response.json()["note"]) == (
        "Later on",
        "@screed_help",
        None,
    )
    assert public(env) == ["Chat", "Later on", "Help desk"]

    changed["active"] = False
    env.client.put(f"{PATH}/{off['id']}", headers=headers, json=changed)
    assert public(env) == ["Chat", "Help desk"]
    assert env.client.delete(f"{PATH}/{chat['id']}", headers=headers).status_code == 204
    assert public(env) == ["Help desk"]
    assert [c["label"] for c in env.client.get(PATH, headers=headers).json()] == [
        "Later on",
        "Help desk",
    ]
    assert {"support_contact_added", "support_contact_changed", "support_contact_deleted"} <= set(
        env.audit_types("owner@example.com")
    )


@pytest.mark.postgres
def test_nobody_else_can_read_or_change_them(env: Env) -> None:
    first = add(env, owner(env), active=False)
    ada = verified(env, "ada@example.com")
    calls = [
        ("GET", PATH, None),
        ("POST", PATH, contact()),
        ("PUT", f"{PATH}/order", {"ids": [first["id"]]}),
        ("PUT", f"{PATH}/{first['id']}", contact()),
        ("DELETE", f"{PATH}/{first['id']}", None),
    ]
    for method, path, body in calls:
        assert env.client.request(method, path, json=body).status_code == 401
        assert env.client.request(method, path, headers=ada, json=body).status_code == 404
    assert public(env) == []


@pytest.mark.postgres
def test_bad_contacts_unknown_ids_and_a_stale_order_are_refused(env: Env) -> None:
    headers = owner(env)
    first = add(env, headers)
    for bad in (
        contact(value="nonsense"),
        contact(kind="fax"),
        contact(label="   "),
        contact(label="x" * 81),
        contact(label="a\u202eb"),
        contact(note="x" * 201),
        contact(kind="other", value="javascript:alert(1)"),
    ):
        assert env.client.post(PATH, headers=headers, json=bad).status_code == 422, bad
    missing = f"{PATH}/{uuid4()}"
    assert env.client.put(missing, headers=headers, json=contact()).status_code == 404
    assert env.client.delete(missing, headers=headers).status_code == 404
    for ids in ([], [first["id"], first["id"]], [first["id"], str(uuid4())]):
        response = env.client.put(f"{PATH}/order", headers=headers, json={"ids": ids})
        assert response.status_code == 409
    for index in range(MOST_CONTACTS - 1):
        add(env, headers, label=f"Contact {index}")
    assert env.client.post(PATH, headers=headers, json=contact()).status_code == 409


@pytest.mark.parametrize(
    ("kind", "raw", "value", "link"),
    [
        ("email", " Help@Example.com ", "help@example.com", "mailto:help@example.com"),
        ("whatsapp", "+234 801-234 5678", "+2348012345678", "https://wa.me/2348012345678"),
        ("phone", "+1 (415) 555.0100", "+14155550100", "tel:+14155550100"),
        ("telegram", "https://t.me/screed_help", "@screed_help", "https://t.me/screed_help"),
        ("telegram", "screed_help", "@screed_help", "https://t.me/screed_help"),
        ("other", "https://example.com/help?a=1", "https://example.com/help?a=1", None),
    ],
)
def test_a_value_is_tidied_and_becomes_a_link(
    kind: str, raw: str, value: str, link: str | None
) -> None:
    assert clean_value(kind, raw) == value
    assert href(kind, value) == (link or value)


@pytest.mark.parametrize(
    ("kind", "raw"),
    [
        ("email", "help"),
        ("email", "a@example.com?bcc=b@example.com"),
        ("email", "a@example.com\nBcc: b@example.com"),
        ("phone", "0801 234 5678"),
        ("phone", "+234 call me"),
        ("whatsapp", "+0123456789"),
        ("telegram", "@no spaces"),
        ("telegram", "t.me/joinchat/abc"),
        ("other", "http://example.com"),
        ("other", "javascript:alert(1)"),
        ("other", "https://user@example.com"),
        ("other", "https://localhost/x"),
        ("other", "https://example.com:8443/"),
        ("other", 'https://example.com/"onclick'),
        ("other", "https://example.com/a b"),
        ("other", "//example.com"),
    ],
)
def test_values_that_are_not_safe_contacts_are_refused(kind: str, raw: str) -> None:
    with pytest.raises(InvalidContact):
        clean_value(kind, raw)

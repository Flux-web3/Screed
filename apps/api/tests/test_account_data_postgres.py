"""Export and deletion checked against the real user-data model.

``fill`` writes one row, with every column set, into every table that belongs
to a user. The tables and columns come from ``Base.metadata``, so a table added
later is covered here without editing this file. All data is synthetic.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    Integer,
    Numeric,
    String,
    Table,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.types import Uuid
from test_accounts_postgres import PASSWORD, T0
from test_miniapp_auth_postgres import exchange, init_data
from test_notifications_postgres import NotifyEnv
from test_search_api_postgres import ingest

from screed_api import account_export
from screed_api.auth import service
from screed_api.auth.tokens import digest
from screed_api.models import (
    AuthSession,
    Base,
    Job,
    SecurityAuditEvent,
    TelegramUpdate,
    User,
    UserIdentity,
)

pytestmark = pytest.mark.postgres

TABLES = Base.metadata.tables
#: Values the check constraints need; everything else is generated from the column type.
VALUES: dict[str, dict[str, Any]] = {
    "resume_documents": {"status": "parsed"},
    "telegram_link_challenges": {"status": "consumed"},
    "telegram_login_requests": {"status": "consumed"},
    "user_identities": {"provider": "telegram"},
    "user_notification_settings": {"frequency": "daily"},
    "user_profiles": {"availability": "one_month", "education_level": "master"},
    "application_link_visits": {"expires_at": T0 + timedelta(hours=72)},
    "applications": {"status": "applied", "submission_channel": "email"},
    "auth_tokens": {"purpose": "password_reset"},
    "candidate_skills": {
        "source": "manual",
        "proficiency": "expert",
        "verification": "confirmed",
    },
    "job_matches": {"category": "strong"},
    "job_reports": {"status": "open", "reason": "other"},
    "notification_channels": {"channel": "telegram", "status": "active"},
    "profile_certifications": {"source": "manual"},
    "profile_education": {"source": "manual"},
    "profile_experiences": {"source": "manual"},
    "profile_languages": {"source": "manual", "proficiency": "native"},
    "profile_projects": {"source": "manual"},
    "resume_extractions": {"section": "skill", "decision": "pending"},
    "application_contacts": {"role": "recruiter"},
    "application_events": {"kind": "created"},
    "application_interviews": {"status": "scheduled", "kind": "video", "duration_minutes": 30},
    "captured_vacancies": {"method": "text"},
    "application_offers": {
        "status": "open",
        "pay_period": "month",
        "work_mode": "remote",
        "employment_type": "contract",
    },
    "career_documents": {"status": "active", "kind": "resume"},
    "notifications": {"channel": "telegram", "status": "sent", "kind": "new_match"},
    "application_reminders": {"kind": "interview", "status": "sent"},
    "prep_plans": {"status": "active"},
    "application_documents": {"kind": "resume"},
    "practice_sessions": {"category": "mixed", "status": "completed"},
    "prep_notes": {"kind": "research", "source": "user"},
    "prep_tasks": {"source": "user", "priority": "high"},
    "prep_questions": {"category": "technical", "source": "user"},
}


def user_tables() -> list[Table]:
    """Tables holding a user's rows: a ``user_id``, a parent that has one, or a
    Telegram user id. Parents come before children."""
    owned = {"users"} | {t.name for t in TABLES.values() if "user_id" in t.c}
    owned |= {t.name for t in TABLES.values() if "telegram_user_id" in t.c}
    grew = True
    while grew:
        more = {
            t.name
            for t in TABLES.values()
            if t.name not in owned
            and any(fk.column.table.name in owned for c in t.c for fk in c.foreign_keys)
        }
        owned |= more
        grew = bool(more)
    return [t for t in Base.metadata.sorted_tables if t.name in owned]


def sample(table: Table, column: Any, tag: str) -> Any:
    kind = column.type
    if isinstance(kind, Uuid):
        return uuid4()
    if isinstance(kind, String):
        text = f"{tag}:{table.name}.{column.name}"
        return (
            text if kind.length is None or len(text) <= kind.length else uuid4().hex[: kind.length]
        )
    if isinstance(kind, DateTime):
        return T0
    if isinstance(kind, Date):
        return date(2026, 1, 2)
    if isinstance(kind, Boolean):
        return True
    if isinstance(kind, (Integer, Float, Numeric)):
        return 1
    if isinstance(kind, (JSON, JSONB)):
        return [f"{tag}:{table.name}.{column.name}"]
    raise AssertionError(f"no sample value for {table.name}.{column.name}: {kind!r}")


def fill(session: Session, user_id: UUID, telegram_id: str, tag: str) -> None:
    """One fully populated row per user table (existing sign-in rows are kept)."""
    ids: dict[str, Any] = {"users": user_id, "jobs": session.scalar(select(Job.id).limit(1))}
    for table in user_tables():
        name = table.name
        if name in ("users", "user_credentials"):
            continue
        row: dict[str, Any] = {}
        for column in table.c:
            target = next((fk.column.table.name for fk in column.foreign_keys), None)
            if column.name == "user_id":
                row["user_id"] = user_id
            elif column.name in VALUES.get(name, {}):
                row[column.name] = VALUES[name][column.name]
            elif (name, column.name) in (
                ("telegram_updates", "telegram_user_id"),
                ("user_identities", "provider_subject"),
            ):
                row[column.name] = telegram_id
            elif target == name:
                continue  # "based on" links to another row of the same table
            elif target is not None:
                row[column.name] = ids[target]
            elif column.identity is not None or (
                column.primary_key
                and isinstance(column.type, Integer)
                and name != "telegram_updates"
            ):
                continue  # numbered by the database
            else:
                row[column.name] = sample(table, column, tag)
        if name == "telegram_updates":
            row["update_id"] = int(telegram_id) * 1000
        key = next(iter(table.primary_key.columns))
        existing = None
        if key.name == "user_id":
            existing = session.scalar(select(key).where(key == user_id))
        elif name == "user_identities":
            existing = session.scalar(
                select(key).where(
                    table.c.provider == "telegram", table.c.provider_subject == telegram_id
                )
            )
        if existing is None:
            ids[name] = session.scalar(insert(table).values(row).returning(key))
        else:
            row.pop(key.name, None)
            session.execute(update(table).where(key == existing).values(row))
            ids[name] = existing


def owned_rows(session: Session, table: Table, user_id: UUID, telegram_id: str) -> int:
    count = select(func.count()).select_from(table)
    if table.name == "users":
        count = count.where(table.c.id == user_id)
    elif "user_id" in table.c:
        count = count.where(table.c.user_id == user_id)
    elif "telegram_user_id" in table.c:
        count = count.where(table.c.telegram_user_id == telegram_id)
    else:
        parent = TABLES["notifications"]
        assert table.name == "notification_transitions", f"teach this test about {table.name}"
        count = count.join(parent, parent.c.id == table.c.notification_id).where(
            parent.c.user_id == user_id
        )
    return session.scalar(count) or 0


def section(export: dict[str, Any], path: str) -> list[dict[str, Any]]:
    """The records at ``a.b[].c``; a single object counts as one record."""
    found: list[Any] = [export]
    for part in path.split("."):
        many = part.endswith("[]")
        values = [item[part.removesuffix("[]")] for item in found]
        found = [v for value in values for v in value] if many else values
    if len(found) == 1 and isinstance(found[0], list):
        return found[0]
    flat: list[dict[str, Any]] = []
    for item in found:
        flat.extend(item if isinstance(item, list) else [item])
    return flat


@pytest.fixture()
def env(pg_session_factory: sessionmaker[Session]) -> NotifyEnv:
    ingest(pg_session_factory, "fixture_board_a")
    return NotifyEnv(pg_session_factory)


def telegram_account(env: NotifyEnv, tg: int) -> tuple[dict[str, str], UUID]:
    """An account created from Telegram: it has no email and no password."""
    response = exchange(env, init_data(env, tg))
    assert response.status_code == 200, response.text
    with env.factory() as session:
        user_id = session.scalar(
            select(UserIdentity.user_id).where(UserIdentity.provider_subject == str(tg))
        )
    return {"Authorization": f"Bearer {response.json()['access_token']}"}, user_id


def delete_me(env: NotifyEnv, headers: dict[str, str], **body: Any) -> Any:
    return env.client.request("DELETE", "/v1/me", headers=headers, json=body)


# --- export --------------------------------------------------------------------------------


def test_every_user_table_and_column_is_exported_or_has_a_reason() -> None:
    tables = {t.name: t for t in user_tables()}
    assert set(account_export.SECTIONS) == set(tables)
    assert len(set(account_export.SECTIONS.values())) == len(tables)
    for name, columns in account_export.OMITTED.items():
        assert set(columns) <= set(tables[name].c.keys()), name
        assert all(reason.strip() for reason in columns.values()), name
    # Anything that looks like a secret must be left out.
    for name, table in tables.items():
        for column in table.c.keys():
            if column.endswith("_hash") or "secret" in column:
                assert column in account_export.OMITTED.get(name, {}), f"{name}.{column}"


def test_export_returns_every_stored_field(env: NotifyEnv) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    with env.factory() as session, session.begin():
        fill(session, env.user_id("ada@example.com"), "7001", "ada")
        fill(session, env.user_id("bob@example.com"), "7002", "bob")
    response = env.client.get("/v1/me/export", headers=ada)
    assert response.status_code == 200, response.text
    # Streamed: a response sent in one piece has a size limit on Vercel.
    assert "content-length" not in response.headers
    export = response.json()
    for table in user_tables():
        records = section(export, account_export.SECTIONS[table.name])
        assert records, f"{table.name} is missing from the export"
        expected = (
            set(table.c.keys()) - {"user_id"} - set(account_export.OMITTED.get(table.name, {}))
        )
        for record in records:
            assert expected <= set(record), (table.name, expected - set(record))
        # The values, not only the names: each generated text appears.
        for column in expected:
            marker = f"ada:{table.name}.{column}"
            if table.name not in ("users", "user_credentials") and _has_marker(table, column):
                assert marker in response.text, marker
    # Nothing of the other user's. (Not a search for "7002": random ids can contain it.)
    assert "bob" not in response.text
    assert {i["provider_subject"] for i in export["sign_in"]["identities"]} == {
        "ada@example.com",
        "7001",
    }
    assert [u["telegram_user_id"] for u in export["sign_in"]["telegram_bot_messages"]] == ["7001"]
    assert "bob" in env.client.get("/v1/me/export", headers=bob).text
    for table_name, columns in account_export.OMITTED.items():
        for column in columns:
            assert f"ada:{table_name}.{column}" not in response.text


def _has_marker(table: Table, column: str) -> bool:
    value = sample(table, table.c[column], "ada")
    value = value[0] if isinstance(value, list) else value
    return (
        isinstance(value, str)
        and value.startswith("ada:")
        and column not in VALUES.get(table.name, {})
        and (table.name, column)
        not in (("telegram_updates", "telegram_user_id"), ("user_identities", "provider_subject"))
        and not table.c[column].foreign_keys
    )


def test_export_of_a_telegram_account_includes_its_telegram_identity(env: NotifyEnv) -> None:
    env.message("/start", tg=4242)
    headers, _ = telegram_account(env, 4242)
    export = env.client.get("/v1/me/export", headers=headers).json()
    assert export["account"]["has_password"] is False
    assert export["sign_in"]["password"] is None
    [identity] = export["sign_in"]["identities"]
    assert (identity["provider"], identity["provider_subject"]) == ("telegram", "4242")
    assert [u["telegram_user_id"] for u in export["sign_in"]["telegram_bot_messages"]] == ["4242"]


# --- deletion ------------------------------------------------------------------------------


def test_telegram_only_account_can_be_deleted_completely(env: NotifyEnv) -> None:
    phone, ada_id = telegram_account(env, 4242)
    laptop, _ = telegram_account(env, 4242)
    bob, bob_id = telegram_account(env, 5151)
    with env.factory() as session, session.begin():
        fill(session, ada_id, "4242", "ada")
        fill(session, bob_id, "5151", "bob")
        before = {
            t.name: owned_rows(session, t, bob_id, "5151")
            for t in user_tables()
            if t.name != "user_credentials"
        }
    assert all(before.values()), before
    assert env.client.get("/v1/me", headers=phone).json()["has_password"] is False

    assert delete_me(env, phone, confirm="DELETE").status_code == 204

    # Every device is signed out, not only the one that asked.
    for headers in (phone, laptop):
        assert env.client.get("/v1/me", headers=headers).status_code == 401
        assert delete_me(env, headers, confirm="DELETE").status_code == 401
    with env.factory() as session:
        for table in user_tables():
            assert owned_rows(session, table, ada_id, "4242") == 0, table.name
            if table.name in before:
                assert owned_rows(session, table, bob_id, "5151") == before[table.name], table.name
        # Kept without an owner: the webhook's replay guard and the audit trail.
        assert session.get(TelegramUpdate, 4242 * 1000).telegram_user_id is None
        audit = session.scalar(
            select(SecurityAuditEvent).where(SecurityAuditEvent.event_type == "account_deleted")
        )
        assert audit is not None and audit.user_id is None
    assert env.client.get("/v1/me", headers=bob).status_code == 200

    # The same person can start again, with a new and empty account.
    again, new_id = telegram_account(env, 4242)
    assert new_id != ada_id
    export = env.client.get("/v1/me/export", headers=again).json()
    assert export["applications"] == [] and export["saved_jobs"] == []


@pytest.mark.parametrize("body", [{}, {"password": "anything at all"}])
def test_telegram_only_deletion_must_be_confirmed(env: NotifyEnv, body: dict[str, str]) -> None:
    headers, user_id = telegram_account(env, 4242)
    response = delete_me(env, headers, **body)
    assert (response.status_code, response.json()["code"]) == (422, "confirmation_required")
    assert delete_me(env, headers, confirm="delete").status_code == 422
    with env.factory() as session:
        assert session.get(User, user_id) is not None


def test_telegram_only_deletion_needs_a_recent_sign_in(env: NotifyEnv) -> None:
    old, user_id = telegram_account(env, 4242)
    env.clock.advance(minutes=15, seconds=1)
    refused = delete_me(env, old, confirm="DELETE")
    assert (refused.status_code, refused.json()["code"]) == (403, "reauthentication_required")
    # Using the old session, or signing in somewhere else, does not refresh it.
    assert env.client.get("/v1/me", headers=old).status_code == 200
    fresh, _ = telegram_account(env, 4242)
    assert delete_me(env, old, confirm="DELETE").status_code == 403
    with env.factory() as session:
        assert session.get(User, user_id) is not None
        reasons = [
            e.details["reason"]
            for e in session.scalars(
                select(SecurityAuditEvent).where(
                    SecurityAuditEvent.event_type == "account_deletion_failed"
                )
            )
        ]
        assert reasons == ["sign_in_too_old", "sign_in_too_old"]
    assert delete_me(env, fresh, confirm="DELETE").status_code == 204
    assert env.client.get("/v1/me", headers=old).status_code == 401


def test_password_account_cannot_skip_its_password(env: NotifyEnv) -> None:
    """Linking Telegram must not open the password-free path."""
    headers = env.user("ada@example.com")
    env.link(headers, 1001)
    miniapp, _ = telegram_account(env, 1001)
    assert env.client.get("/v1/me", headers=miniapp).json()["has_password"] is True
    for session_headers in (headers, miniapp):
        for body in ({"confirm": "DELETE"}, {"confirm": "DELETE", "password": "wrong password"}):
            refused = delete_me(env, session_headers, **body)
            assert (refused.status_code, refused.json()["code"]) == (403, "wrong_password")
    assert delete_me(env, miniapp, password=PASSWORD).status_code == 204
    assert env.client.get("/v1/me", headers=headers).status_code == 401


def test_a_second_delete_that_lost_the_race_is_harmless(env: NotifyEnv) -> None:
    headers, user_id = telegram_account(env, 4242)
    token = headers["Authorization"].split()[1]
    with env.factory() as session, session.begin():
        principal = service.resolve_session(session, env.settings, token, env.clock())
        assert principal is not None and principal.user_id == user_id
        assert session.scalar(select(AuthSession.id).where(AuthSession.token_hash == digest(token)))
    assert delete_me(env, headers, confirm="DELETE").status_code == 204
    with env.factory() as session, session.begin():
        now: datetime = env.clock() + timedelta(seconds=1)
        service.delete_account(session, principal, password=None, confirm="DELETE", now=now)
        assert session.scalar(select(func.count()).select_from(User)) == 0


# --- unlinking Telegram --------------------------------------------------------------------


def test_telegram_cannot_be_unlinked_when_it_is_the_only_way_in(env: NotifyEnv) -> None:
    """Otherwise the next Telegram sign-in opens a new account, and nobody can
    reach, export or delete the old one."""
    env.message("/start", tg=4242)
    headers, user_id = telegram_account(env, 4242)
    refused = env.client.delete("/v1/me/telegram", headers=headers)
    assert (refused.status_code, refused.json()["code"]) == (409, "only_sign_in_method")
    env.telegram.sent.clear()
    env.message("/unlink", tg=4242)
    env.callback("unlink:confirm", tg=4242)  # a button from an older message
    assert [("only way to sign in" in t) for t in env.telegram.texts(4242)] == [True, True]
    again, same_id = telegram_account(env, 4242)
    assert same_id == user_id
    assert delete_me(env, again, confirm="DELETE").status_code == 204


@pytest.mark.parametrize("via", ["website", "bot"])
def test_unlinking_forgets_the_telegram_id_in_webhook_records(env: NotifyEnv, via: str) -> None:
    headers = env.user("ada@example.com")
    env.link(headers, 1001)
    env.message("/settings", tg=1001)
    env.message("/start", tg=2002)
    with env.factory() as session:
        assert owned_rows(session, TABLES["telegram_updates"], uuid4(), "1001") >= 2
    if via == "bot":
        env.callback("unlink:confirm", tg=1001)
    else:
        assert env.client.delete("/v1/me/telegram", headers=headers).status_code == 204
    assert env.client.get("/v1/me/telegram", headers=headers).json()["linked"] is False
    with env.factory() as session:
        assert owned_rows(session, TABLES["telegram_updates"], uuid4(), "1001") == 0
        assert owned_rows(session, TABLES["telegram_updates"], uuid4(), "2002") == 1

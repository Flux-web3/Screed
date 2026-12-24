"""Make a restored database safe to use, before anything connects to it (D-099).

    export SCREED_RESTORE_TARGET_URL=...    # the restored database, as its owner
    export SCREED_PREVIOUS_URL=...          # the database from before the restore
    python -m screed_api.after_restore secure
    python -m screed_api.after_restore secure --previous-lost   # when it cannot be read
    python -m screed_api.after_restore account ID --open        # or --erase
    python -m screed_api.after_restore alerts                   # after the first imports

A backup is the past: it brings back sessions that were signed out, old passwords,
alerts that were turned off, sources that were switched off and accounts that were
deleted. ``secure`` undoes that in one transaction:

* Every session, one-time link and Telegram sign-in or linking request ends.
* Every alert and reminder is off, and nothing that was queued is sent.
* Every source is off until an operator confirms it, and Jobicy is held as well.
* With the previous database: accounts deleted since the backup are deleted again, and
  passwords, sign-in methods, account status and alert choices are taken from it. It is
  only read. A missing account is deleted only if the previous database's own log has as
  many deletions as there are missing accounts. Otherwise (it may be damaged) those
  accounts are disabled, for the operator to decide.
* Without it nobody can know what was revoked. Every account is disabled and every
  password removed. The operator confirms each person, and ``account ID --open`` prints a
  link with which that person sets a new password.

The full procedure is in docs/RECOVERY.md. Output holds account ids, never an address.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Table, create_engine, delete, event, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from screed_api import recovery
from screed_api.auth import service as auth
from screed_api.config import Settings, get_settings
from screed_api.db.migration_state import expected_migration_head
from screed_api.db.session import normalize_postgres_url
from screed_api.models import (
    ApplicationReminder,
    AuthSession,
    AuthToken,
    Notification,
    NotificationChannel,
    PreferenceProfile,
    SavedSearch,
    SecurityAuditEvent,
    Source,
    TelegramLinkChallenge,
    TelegramLoginRequest,
    User,
    UserCredential,
    UserIdentity,
    UserNotificationSettings,
)
from screed_api.models.notification import IN_FLIGHT_STATUSES
from screed_api.notifications.service import log_transitions, reminders_on, wants_reminders

EVENT = "database_restored"
SOURCE_REASON = "Database restored: confirm this source before switching it on (docs/RECOVERY.md)."
#: Held by ``secure`` on the restored database. PostgreSQL counts it per database, so the
#: previous database refusing it means that both addresses are the same one.
LOCK_KEY = 0x5343524545445253  # "SCREEDRS"

#: The same hold as in docs/RECOVERY.md, "Jobicy after a restore", step 2.
HOLD_JOBICY = """
UPDATE sources
SET sync_state = sync_state || jsonb_build_object(
      'unanswered_run', 'restored-backup',
      'not_before',
      to_char(
        greatest(now() + interval '61 minutes', (sync_state ->> 'not_before')::timestamptz)
          AT TIME ZONE 'UTC',
        'YYYY-MM-DD"T"HH24:MI:SS.US"+00:00"'
      )
    )
WHERE source_key = 'jobicy'
RETURNING sync_state;
"""


class AfterRestoreError(RuntimeError):
    """The step cannot be done safely; nothing was changed."""


@contextmanager
def _restored(url: str) -> Iterator[Session]:
    """One transaction on the restored database, which is read-only for others."""
    engine = create_engine(normalize_postgres_url(url))

    @event.listens_for(engine, "connect")
    def writable(connection: Any, _record: Any) -> None:
        connection.execute(f"SET {recovery.READ_ONLY} = off")
        connection.commit()

    try:
        with Session(engine, autoflush=False) as session, session.begin():
            revision = session.scalar(text("SELECT version_num FROM alembic_version"))
            if revision != expected_migration_head():
                raise AfterRestoreError(
                    "the restored database is not at this code's schema: run"
                    " 'alembic upgrade head' on it first"
                )
            yield session
    finally:
        engine.dispose()


@contextmanager
def _previous(url: str) -> Iterator[Connection]:
    engine = create_engine(normalize_postgres_url(url))
    try:
        with engine.connect() as connection:
            connection.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
            if not connection.scalar(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": LOCK_KEY}):
                raise AfterRestoreError(
                    "SCREED_PREVIOUS_URL is the restored database itself, not the one before it"
                )
            if not connection.scalar(select(func.count()).select_from(User.__table__)):
                raise AfterRestoreError(
                    "the previous database has no accounts, so it cannot tell what was revoked:"
                    " use --previous-lost"
                )
            yield connection
    finally:
        engine.dispose()


# -- what is always done -----------------------------------------------------------------


def _end_access(session: Session, now: datetime) -> int:
    ended = session.execute(
        update(AuthSession)
        .where(AuthSession.revoked_at.is_(None))
        .values(revoked_at=now, revoked_reason=EVENT)
    ).rowcount
    session.execute(
        update(AuthToken).where(AuthToken.consumed_at.is_(None)).values(consumed_at=now)
    )
    session.execute(
        update(TelegramLinkChallenge)
        .where(TelegramLinkChallenge.status == "pending")
        .values(status="superseded", resolved_at=now)
    )
    session.execute(
        update(TelegramLoginRequest)
        .where(TelegramLoginRequest.status.in_(("pending", "approved")))
        .values(status="refused", resolved_at=now)
    )
    return ended


def _silence(session: Session, now: datetime) -> dict[str, int]:
    """Everything off, for accounts without a settings row too. What people chose
    (times, scores, frequency) stays."""
    # Everybody gets a row, so that 'alerts' can tell who changed something afterwards.
    settings = UserNotificationSettings
    session.execute(
        upsert(settings)
        .from_select(["user_id"], select(User.id))
        .on_conflict_do_nothing(index_elements=[settings.user_id])
    )
    session.execute(
        update(settings).values(
            enabled=False,
            reminders_enabled=False,
            generated_through=None,
            version=settings.version + 1,
            updated_at=now,
        )
    )
    queued = session.execute(
        select(Notification.id, Notification.status, Notification.attempt_count).where(
            Notification.status.in_(IN_FLIGHT_STATUSES)
        )
    ).all()
    session.execute(
        update(Notification)
        .where(Notification.id.in_([row.id for row in queued]))
        .values(
            status="cancelled",
            status_reason=EVENT,
            lease_owner=None,
            lease_expires_at=None,
            updated_at=now,
        )
    )
    log_transitions(
        session,
        [
            {
                "notification_id": row.id,
                "from_status": row.status,
                "to_status": "cancelled",
                "reason": EVENT,
                "attempt": row.attempt_count,
                "at": now,
            }
            for row in queued
        ],
    )
    # Due already: it was probably sent after the backup.
    reminder = ApplicationReminder
    reminders = session.execute(
        update(reminder)
        .where(reminder.status.in_(IN_FLIGHT_STATUSES), reminder.deliver_at <= now)
        .values(
            status="cancelled",
            status_reason=EVENT,
            lease_owner=None,
            lease_expires_at=None,
            updated_at=now,
        )
    ).rowcount
    return {"queued_alerts_cancelled": len(queued), "due_reminders_cancelled": reminders}


def _stop_sources(
    session: Session, previous: Connection | None, now: datetime
) -> list[dict[str, Any]]:
    before = {}
    if previous is not None:
        columns = (Source.source_key, Source.is_enabled, Source.disabled_reason)
        before = {row.source_key: row for row in previous.execute(select(*columns))}
    report = []
    for source in session.scalars(select(Source).order_by(Source.source_key)):
        last = before.get(source.source_key)
        report.append(
            {
                "source_key": source.source_key,
                "on_in_backup": source.is_enabled,
                "on_before_restore": last.is_enabled if last else None,
                "reason_before_restore": last.disabled_reason if last else None,
            }
        )
        if last is not None and not last.is_enabled and last.disabled_reason:
            source.disabled_reason = last.disabled_reason
        elif source.is_enabled or not source.disabled_reason:
            source.disabled_reason = SOURCE_REASON
        source.is_enabled = False
        source.enabled_changed_at = source.updated_at = now
    session.flush()
    session.connection().exec_driver_sql(HOLD_JOBICY)
    return report


# -- with the previous database ------------------------------------------------------------


def _ids(connection: Connection | Session, column: Any, *where: Any) -> set[UUID]:
    return set(connection.execute(select(column).where(*where)).scalars())


def _put(session: Session, table: Table, rows: list[dict[str, Any]]) -> None:
    """Insert ``rows``, or make the stored ones like them."""
    keys = list(table.primary_key.columns)
    for row in rows:
        statement = upsert(table).values(row)
        session.execute(
            statement.on_conflict_do_update(
                index_elements=keys, set_={k: v for k, v in row.items() if table.c[k] not in keys}
            )
        )


def _rows(previous: Connection, table: Table, users: set[UUID]) -> list[dict[str, Any]]:
    found = previous.execute(select(table).where(table.c.user_id.in_(users))).mappings()
    return [dict(row) for row in found]


def _follow(session: Session, previous: Connection, now: datetime) -> dict[str, Any]:
    """Make accounts and access as they were just before the restore."""
    backup_users = _ids(session, User.id)
    missing = backup_users - _ids(previous, User.id)
    known = backup_users - missing
    deletion = SecurityAuditEvent.event_type == "account_deleted"
    logged = _ids(previous, SecurityAuditEvent.id, deletion) - _ids(
        session, SecurityAuditEvent.id, deletion
    )
    undecided: set[UUID] = set()
    already = _ids(session, User.id, User.status == "disabled")
    if len(missing) == len(logged):
        for user_id in missing:
            auth.erase_account(session, user_id=user_id, now=now, reason=EVENT)
    else:
        undecided = missing
        _disable(session, undecided, now)

    for user_id, status in previous.execute(
        select(User.id, User.status).where(User.id.in_(known))
    ).all():
        auth.set_account_status(session, user_id=user_id, status=status, now=now)
    session.flush()

    # Sign-in methods: exactly those of the previous database.
    identities = _rows(previous, UserIdentity.__table__, known)
    session.execute(
        delete(UserIdentity).where(
            UserIdentity.user_id.in_(known), UserIdentity.id.not_in([i["id"] for i in identities])
        )
    )
    for identity in identities:  # one that a disabled, undecided account still holds
        session.execute(
            delete(UserIdentity).where(
                UserIdentity.provider == identity["provider"],
                UserIdentity.provider_subject == identity["provider_subject"],
                UserIdentity.id != identity["id"],
            )
        )
    _put(session, UserIdentity.__table__, identities)
    credentials = _rows(previous, UserCredential.__table__, known)
    session.execute(delete(UserCredential).where(UserCredential.user_id.in_(known)))
    if credentials:
        session.execute(insert(UserCredential.__table__), credentials)

    # Where alerts go, and what people chose about them.
    channel = NotificationChannel
    session.execute(
        update(channel)
        .where(channel.status == "active")
        .values(status="revoked", status_reason=EVENT, status_changed_at=now)
    )
    _put(session, channel.__table__, _rows(previous, channel.__table__, known))
    settings = UserNotificationSettings.__table__
    _put(session, settings, _rows(previous, settings, known))
    for model, column in (
        (PreferenceProfile, PreferenceProfile.notifications),
        (SavedSearch, SavedSearch.alerts_enabled),
    ):
        chosen = select(model.id, column.label("value")).where(model.user_id.in_(known))
        for row in previous.execute(chosen).all():
            session.execute(update(model).where(model.id == row.id).values({column: row.value}))
    return {
        "accounts": len(known),
        "accounts_deleted_again": len(missing - undecided),
        **_to_decide(undecided, already),
        "accounts_created_since_backup": len(_ids(previous, User.id) - backup_users),
    }


# -- without it ----------------------------------------------------------------------------


def _disable(session: Session, users: set[UUID], now: datetime) -> None:
    for user_id in users:
        auth.set_account_status(session, user_id=user_id, status="disabled", now=now)
    session.flush()
    session.execute(delete(UserCredential).where(UserCredential.user_id.in_(users)))


def _to_decide(users: set[UUID], already_disabled: set[UUID]) -> dict[str, list[str]]:
    return {
        "accounts_to_decide": sorted(map(str, users)),
        # An operator had disabled these before the backup. Opening one lets it in again.
        "of_these_disabled_before_backup": sorted(map(str, users & already_disabled)),
    }


def secure(url: str, previous_url: str | None, now: datetime | None = None) -> dict[str, Any]:
    """Everything a restored database needs before SCREED may use it, or nothing."""
    now = now or datetime.now(UTC)
    with _restored(url) as session:
        if not session.scalar(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": LOCK_KEY}):
            raise AfterRestoreError("this command is already running on the restored database")
        ended = _end_access(session, now)
        if previous_url is None:
            users = _ids(session, User.id)
            accounts = {
                "accounts": len(users),
                **_to_decide(users, _ids(session, User.id, User.status == "disabled")),
            }
            _disable(session, users, now)
            sources = _stop_sources(session, None, now)
        else:
            with _previous(previous_url) as previous:
                accounts = _follow(session, previous, now)
                sources = _stop_sources(session, previous, now)
        silenced = _silence(session, now)
        auth.audit(session, EVENT, None, now, previous=previous_url is not None)
        session.flush()
        # Only now may others write.
        name = session.scalar(text("SELECT current_database()"))
        session.connection().exec_driver_sql(
            f"ALTER DATABASE {recovery._ident(name)} RESET {recovery.READ_ONLY}"
        )
    return {
        "ok": True,
        "sessions_ended": ended,
        **accounts,
        **silenced,
        "sources": sources,
    }


def account(
    url: str, user_id: UUID, *, open_: bool, settings: Settings, now: datetime | None = None
) -> dict[str, Any]:
    """The operator's decision about one disabled account."""
    now = now or datetime.now(UTC)
    with _restored(url) as session:
        user = session.get(User, user_id, with_for_update=True)
        if user is None:
            raise AfterRestoreError("there is no account with this id")
        if user.status != "disabled":
            raise AfterRestoreError("this account is in use: only a disabled one can be decided")
        if not open_:
            auth.erase_account(session, user_id=user_id, now=now, reason=EVENT)
            return {"ok": True, "erased": str(user_id)}
        auth.set_account_status(session, user_id=user_id, status="active", now=now)
        session.flush()
        ways = dict(
            session.execute(
                select(UserIdentity.provider, UserIdentity.provider_subject).where(
                    UserIdentity.user_id == user_id
                )
            ).all()
        )
        if not ways:
            raise AfterRestoreError("nothing is left to sign in with: this account can be erased")
        email = ways.get("email")
        result: dict[str, Any] = {"ok": True, "opened": str(user_id)}
        if email is None:
            return result | {"sign_in": "Telegram"}  # the only way, so it was never unlinked
        # The password, and the Telegram link, may have been revoked since the backup.
        session.execute(delete(UserCredential).where(UserCredential.user_id == user_id))
        session.execute(
            update(NotificationChannel)
            .where(NotificationChannel.user_id == user_id, NotificationChannel.status == "active")
            .values(status="revoked", status_reason=EVENT, status_changed_at=now)
        )
        session.execute(
            delete(UserIdentity).where(
                UserIdentity.user_id == user_id, UserIdentity.provider == "telegram"
            )
        )
        outcome = auth.request_password_reset(session, settings, email=email, now=now)
        return result | {
            "send_this_link_to_the_person": outcome.emails[0].data["url"],
            "valid_for_minutes": settings.auth_password_reset_ttl_minutes,
        }


def alerts(url: str, previous_url: str, now: datetime | None = None) -> dict[str, Any]:
    """Turn alerts back on for those who had them on just before the restore.

    Only for settings nobody touched since ``secure``: a choice made afterwards wins. Alerts
    begin now, so nothing found or sent earlier is sent (D-089).
    """
    now = now or datetime.now(UTC)
    settings = UserNotificationSettings
    with _restored(url) as session:
        session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK_KEY})
        secured = session.scalar(
            select(func.max(SecurityAuditEvent.created_at)).where(
                SecurityAuditEvent.event_type == EVENT
            )
        )
        if secured is None:
            raise AfterRestoreError("run 'secure' first")
        with _previous(previous_url) as previous:
            chosen = previous.execute(
                # Only reminders that the user really chose count (D-097).
                select(
                    settings.user_id,
                    settings.enabled,
                    reminders_on().label("reminders_enabled"),
                )
            ).all()
        restored = 0
        for row in chosen:
            if not (row.enabled or row.reminders_enabled):
                continue
            values: dict[str, Any] = {
                "enabled": row.enabled,
                "reminders_enabled": row.reminders_enabled,
                "version": settings.version + 1,
                "updated_at": now,
            }
            if row.enabled:
                values["created_at"] = now
            changed = session.execute(
                update(settings)
                .where(settings.user_id == row.user_id, settings.updated_at == secured)
                .where(settings.user_id.in_(select(User.id).where(User.status == "active")))
                .values(values)
            ).rowcount
            restored += changed
            if (
                changed and row.reminders_enabled and not wants_reminders(session, [row.user_id])
            ):  # chosen after the backup, so the record of it is not in there
                auth.audit(session, auth.REMINDERS_CHOSEN, row.user_id, now, restored=True)
    return {"ok": True, "accounts_as_before": restored}


def _url(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise AfterRestoreError(f"set {name}")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m screed_api.after_restore")
    commands = parser.add_subparsers(dest="command", required=True)
    secure_cmd = commands.add_parser("secure", help="end old access before anything connects")
    secure_cmd.add_argument(
        "--previous-lost",
        action="store_true",
        help="the database from before the restore cannot be read: disable every account",
    )
    account_cmd = commands.add_parser("account", help="decide about one disabled account")
    account_cmd.add_argument("id", type=UUID)
    decision = account_cmd.add_mutually_exclusive_group(required=True)
    decision.add_argument("--open", action="store_true", help="the person wants to keep it")
    decision.add_argument("--erase", action="store_true", help="it had been deleted")
    commands.add_parser("alerts", help="turn alerts on again for those who had them on")
    args = parser.parse_args(argv)
    try:
        url = _url("SCREED_RESTORE_TARGET_URL")
        if args.command == "secure":
            if args.previous_lost and os.environ.get("SCREED_PREVIOUS_URL", "").strip():
                raise AfterRestoreError("SCREED_PREVIOUS_URL is set: unset it or drop the option")
            previous = None if args.previous_lost else _url("SCREED_PREVIOUS_URL")
            result = secure(url, previous)
        elif args.command == "account":
            result = account(url, args.id, open_=args.open, settings=get_settings())
        else:
            result = alerts(url, _url("SCREED_PREVIOUS_URL"))
    except AfterRestoreError as error:
        print(json.dumps({"ok": False, "error": str(error)}), file=sys.stderr)
        return 2
    except SQLAlchemyError as error:  # its text can quote a row or the address
        cause = type(getattr(error, "orig", None) or error).__name__
        print(json.dumps({"ok": False, "error": f"database: {cause}"}), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

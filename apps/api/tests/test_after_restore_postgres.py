"""What a restore must not bring back: ended sessions, old passwords, alerts that were
turned off, deleted accounts and sources that were switched off (docs/RECOVERY.md).

Every test takes a real daily backup, changes "production" afterwards, restores the
backup into another database and uses it through the real API. All data is synthetic.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from recovery_support import alembic, scratch_database
from sqlalchemy import create_engine, delete, func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker
from test_accounts_postgres import PASSWORD
from test_applications_postgres import AppEnv
from test_search_api_postgres import ingest

from screed_api import after_restore, recovery
from screed_api.auth import service as auth
from screed_api.ingestion.runs import answer_unknown
from screed_api.models import (
    ApplicationReminder,
    AuthSession,
    AuthToken,
    Job,
    Notification,
    NotificationChannel,
    SavedJob,
    SecurityAuditEvent,
    Source,
    TelegramLinkChallenge,
    TelegramLoginRequest,
    User,
    UserIdentity,
    UserNotificationSettings,
)
from screed_api.notifications.service import wants_reminders

pytestmark = pytest.mark.postgres

ADA, GRACE, LINUS = "ada@example.com", "grace@example.com", "linus@example.com"
NEW_PASSWORD = "another horse battery staple"
RUNBOOK = Path(__file__).resolve().parents[3] / "docs" / "RECOVERY.md"


def url_of(env: AppEnv) -> str:
    return env.factory.kw["bind"].url.render_as_string(hide_password=False)


@pytest.fixture
def production(pg_session_factory: sessionmaker[Session]) -> AppEnv:
    ingest(pg_session_factory, "fixture_board_a")
    with pg_session_factory() as session, session.begin():
        session.execute(update(Job).values(is_synthetic=False))  # test database only
    return AppEnv(pg_session_factory)


Restore = Callable[..., AppEnv]


@pytest.fixture
def back_up(production: AppEnv, tmp_path: Path) -> Iterator[Callable[[], Restore]]:
    """``back_up()`` takes the daily backup now. What it returns restores it and runs
    ``secure``, whatever happened in production since."""
    engines = []
    with scratch_database("screed_restored") as target:

        def take(full: bool = False) -> Restore:
            dump = tmp_path / "screed.dump"
            recovery.backup(url_of(production), dump, user_data_only=not full)

            def restore(previous: str | None = "production", *, secure: bool = True) -> AppEnv:
                recovery.restore(dump, target)
                assert recovery.verify(target, recovery.manifest_path(dump))["matches_backup"]
                recovery.lock(target)
                production.clock.advance(hours=1)
                engine = create_engine(target)
                engines.append(engine)
                new = AppEnv(sessionmaker(engine, autoflush=False, expire_on_commit=False))
                new.clock = production.clock
                new.client.app.state.clock = production.clock
                if secure:
                    before = url_of(production) if previous == "production" else previous
                    new.report = after_restore.secure(target, before, production.clock())
                return new

            return restore

        yield take
        for engine in engines:
            engine.dispose()


def me(env: AppEnv, headers: dict[str, str]) -> int:
    return env.client.get("/v1/me", headers=headers).status_code


def rows(env: AppEnv, statement: Any) -> list[Any]:
    with env.factory() as session:
        return list(session.scalars(statement))


# -- sessions, passwords and sign-in methods -------------------------------------------------


def test_no_session_or_one_time_link_from_the_backup_works(production, back_up) -> None:
    stolen = production.user(ADA)
    kept = production.user(GRACE)
    production.client.post("/v1/auth/password-reset/request", json={"email": ADA})
    link = production.mailer.token("password_reset", ADA)
    code = production.link_code(kept)
    with production.factory() as session, session.begin():
        session.add(
            TelegramLoginRequest(
                code_hash="c" * 64,
                poll_hash="p" * 64,
                confirm_word="word",
                status="approved",
                user_id=production.user_id(ADA),
                created_at=production.clock(),
                expires_at=production.clock() + timedelta(days=1),
            )
        )
    restore = back_up()
    assert me(production, stolen) == 200
    assert production.client.post("/v1/auth/logout", headers=stolen).status_code in (200, 204)
    assert me(production, stolen) == 401  # signed out after the backup

    unsafe = restore(secure=False)
    assert me(unsafe, stolen) == 500  # read-only: not even an old session works yet
    now = production.clock()
    after_restore.secure(url_of(unsafe), url_of(production), now)
    unsafe.factory.kw["bind"].dispose()
    assert me(unsafe, stolen) == 401 and me(unsafe, kept) == 401
    assert rows(unsafe, select(AuthSession.id).where(AuthSession.revoked_at.is_(None))) == []
    reset = unsafe.client.post(
        "/v1/auth/password-reset/confirm", json={"token": link, "new_password": NEW_PASSWORD}
    )
    assert reset.status_code == 400
    assert rows(unsafe, select(AuthToken.id).where(AuthToken.consumed_at.is_(None))) == []
    unsafe.message(f"/start {code}", tg=5005)
    assert rows(unsafe, select(UserIdentity.id).where(UserIdentity.provider == "telegram")) == []
    assert rows(unsafe, select(TelegramLinkChallenge.status)) == ["superseded"]
    assert rows(unsafe, select(TelegramLoginRequest.status)) == ["refused"]
    assert unsafe.login(GRACE).status_code == 200  # people can sign in again


def test_a_password_changed_since_the_backup_stays_changed(production, back_up) -> None:
    ada = production.user(ADA)
    production.user(GRACE)
    restore = back_up()
    changed = production.client.post(
        "/v1/me/password",
        headers=ada,
        json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
    )
    assert changed.status_code in (200, 204), changed.text

    new = restore()
    assert new.login(ADA).status_code == 401  # the old one, perhaps known to somebody else
    assert new.login(ADA, NEW_PASSWORD).status_code == 200
    assert new.login(GRACE).status_code == 200
    assert new.report["accounts"] == 2 and new.report["accounts_to_decide"] == []


def test_a_telegram_account_disconnected_since_the_backup_stays_disconnected(
    production, back_up
) -> None:
    ada, grace = production.subscriber(ADA, 1001), production.subscriber(GRACE, 2002)
    restore = back_up()
    assert production.client.delete("/v1/me/telegram", headers=ada).status_code in (200, 204)
    # The same Telegram account then became somebody else's, and Grace moved to a new one.
    production.link(production.user(LINUS), 1001)
    assert production.client.delete("/v1/me/telegram", headers=grace).status_code in (200, 204)
    production.link(grace, 3003)

    new = restore()
    telegram = select(UserIdentity.provider_subject).where(UserIdentity.provider == "telegram")
    assert rows(new, telegram) == ["3003"]
    active = select(NotificationChannel.address).where(NotificationChannel.status == "active")
    assert rows(new, active) == ["3003"]
    assert new.report["accounts_created_since_backup"] == 1  # Linus: lost, and said so


def test_account_status_follows_the_latest_decision(production, back_up) -> None:
    for email in (ADA, GRACE):
        production.user(email)
    ids = {email: production.user_id(email) for email in (ADA, GRACE)}
    admin = {"Authorization": "Bearer test-admin-token"}

    def status(email: str, value: str) -> None:
        path = f"/v1/admin/users/{ids[email]}/status"
        done = production.client.post(path, headers=admin, json={"status": value})
        assert done.status_code == 200, done.text

    status(GRACE, "disabled")
    restore = back_up()
    status(ADA, "disabled")
    status(GRACE, "active")
    new = restore()
    assert new.login(ADA).status_code in (401, 403)
    assert new.login(GRACE).status_code == 200


# -- deleted accounts --------------------------------------------------------------------------


def delete_account(env: AppEnv, headers: dict[str, str]) -> None:
    done = env.client.request("DELETE", "/v1/me", headers=headers, json={"password": PASSWORD})
    assert done.status_code in (200, 204), done.text


def test_an_account_deleted_since_the_backup_is_deleted_again(production, back_up) -> None:
    ada, grace = production.subscriber(ADA), production.user(GRACE)
    for headers in (ada, grace):
        path = f"/v1/me/saved-jobs/{production.jobs(1)[0]}"
        assert production.client.put(path, headers=headers).status_code in (200, 201)
    ada_id = production.user_id(ADA)
    restore = back_up()
    delete_account(production, ada)

    new = restore()
    assert new.report["accounts_deleted_again"] == 1 and new.report["accounts_to_decide"] == []
    assert new.login(ADA).status_code == 401 and new.login(GRACE).status_code == 200
    engine = new.factory.kw["bind"]
    with engine.connect() as connection:  # no table still knows the account
        columns = connection.execute(
            text(
                "SELECT table_name, column_name FROM information_schema.columns"
                " WHERE table_schema = 'public' AND data_type = 'uuid'"
            )
        ).all()
        for table, column in columns:
            found = connection.scalar(
                text(f'SELECT count(*) FROM "{table}" WHERE "{column}" = :id'), {"id": ada_id}
            )
            assert found == 0, table
    deletions = rows(
        new,
        select(SecurityAuditEvent.details).where(
            SecurityAuditEvent.event_type == "account_deleted"
        ),
    )
    assert deletions == [{"reason": "database_restored"}]


def test_accounts_the_damage_removed_are_kept_but_closed_until_somebody_decides(
    production, back_up
) -> None:
    """The previous database lost rows without anybody deleting an account."""
    ada = production.user(ADA)
    for email in (GRACE, LINUS):
        production.user(email)
    ids = {email: production.user_id(email) for email in (ADA, GRACE, LINUS)}
    restore = back_up()
    delete_account(production, ada)  # one real deletion
    with production.factory() as session, session.begin():  # and one accident
        session.execute(delete(User).where(User.id == ids[GRACE]))

    new = restore()
    assert new.report["accounts_deleted_again"] == 0
    assert new.report["accounts_to_decide"] == sorted([str(ids[ADA]), str(ids[GRACE])])
    assert [new.login(e).status_code for e in (ADA, GRACE, LINUS)] == [401, 401, 200]

    url = url_of(new)
    after_restore.account(url, ids[ADA], open_=False, settings=new.settings, now=new.clock())
    opened = after_restore.account(
        url, ids[GRACE], open_=True, settings=new.settings, now=new.clock()
    )
    assert production.user_id(LINUS) == ids[LINUS]
    assert rows(new, select(User.id).where(User.id == ids[ADA])) == []
    link = opened["send_this_link_to_the_person"]
    assert link.startswith("https://app.screed.test/auth/reset-password?token=")
    assert new.login(GRACE).status_code == 401  # the password of the backup is not trusted
    body = {"token": link.split("token=")[1], "new_password": NEW_PASSWORD}
    done = new.client.post("/v1/auth/password-reset/confirm", json=body)
    assert done.status_code in (200, 204), done.text
    assert new.login(GRACE, NEW_PASSWORD).status_code == 200
    with pytest.raises(after_restore.AfterRestoreError, match="only a disabled one"):
        after_restore.account(url, ids[GRACE], open_=False, settings=new.settings)


def test_without_the_previous_database_nobody_gets_in_unconfirmed(production, back_up) -> None:
    production.subscriber(ADA, 1001)
    production.user(GRACE)
    production.link(production.user(LINUS), 3003)
    ids = {email: production.user_id(email) for email in (ADA, GRACE, LINUS)}
    with production.factory() as session, session.begin():
        # Linus only ever used Telegram; an operator had closed Grace's account.
        session.execute(delete(UserIdentity).where(UserIdentity.provider_subject == LINUS))
        session.execute(update(User).where(User.id == ids[GRACE]).values(status="disabled"))
    new = back_up()(None)

    assert new.report["accounts_to_decide"] == sorted(map(str, ids.values()))
    assert new.report["of_these_disabled_before_backup"] == [str(ids[GRACE])]
    assert new.login(ADA).status_code == 401
    assert set(rows(new, select(User.status))) == {"disabled"}

    url, settings, now = url_of(new), new.settings, new.clock()
    opened = after_restore.account(url, ids[ADA], open_=True, settings=settings, now=now)
    assert "send_this_link_to_the_person" in opened
    # Ada may have disconnected Telegram since. It was Linus's only way in, so he cannot have.
    assert after_restore.account(url, ids[LINUS], open_=True, settings=settings, now=now) == {
        "ok": True,
        "opened": str(ids[LINUS]),
        "sign_in": "Telegram",
    }
    telegram = select(UserIdentity.provider_subject).where(UserIdentity.provider == "telegram")
    assert rows(new, telegram) == ["3003"]
    assert rows(new, select(UserNotificationSettings.enabled)) == [False] * 3


# -- alerts --------------------------------------------------------------------------------------


def settings_of(env: AppEnv, email: str) -> UserNotificationSettings:
    with env.factory() as session:
        return session.get(UserNotificationSettings, env.user_id(email))


def test_alerts_stay_off_until_they_are_reconciled_and_then_follow_the_latest_choice(
    production, back_up
) -> None:
    ada = production.subscriber(ADA, 1001, min_score=55)
    production.subscriber(GRACE, 2002, min_score=55)
    linus = production.subscriber(LINUS, 3003, min_score=55)
    production.user("no-settings@example.com")
    production.generate()
    assert production.deliver().sent > 0
    restore = back_up()
    # Since the backup Ada opted out of alerts, but chose reminders.
    assert production.alerts(ada, enabled=False, reminders_enabled=True).status_code == 200
    assert production.alerts(linus, min_score=90).status_code == 200

    new = restore()
    with new.factory() as session:
        assert session.scalar(select(func.count()).select_from(UserNotificationSettings)) == 4
    for email in (ADA, GRACE, LINUS, "no-settings@example.com"):
        assert not settings_of(new, email).enabled and not settings_of(new, email).reminders_enabled
    new.generate()
    assert new.deliver().sent == 0

    # Before the operator finishes, Linus decides again for himself.
    new.clock.advance(minutes=5)
    login = new.login(LINUS).json()["access_token"]
    headers = {"Authorization": f"Bearer {login}"}
    assert new.alerts(headers, reminders_enabled=True).status_code == 200
    new.clock.advance(hours=2)
    done = after_restore.alerts(url_of(new), url_of(production), new.clock())
    assert done["accounts_as_before"] == 2  # Grace, and Ada's reminders
    grace = settings_of(new, GRACE)
    assert grace.enabled and grace.min_score == 55 and grace.created_at == new.clock()
    assert not settings_of(new, ADA).enabled
    assert not settings_of(new, LINUS).enabled and settings_of(new, LINUS).min_score == 90
    new.generate()
    assert new.deliver().sent == 0  # alerts begin now: nothing from before is sent again


def test_what_was_waiting_to_be_sent_is_not_sent_again(production, back_up) -> None:
    """A full backup also holds the queue. By now it may have been delivered."""
    ada = production.subscriber(ADA)
    created = production.create(ada, job_id=str(production.jobs(1)[0]), status="applied")
    assert created.status_code == 201, created.text
    due, later = production.clock() + timedelta(minutes=5), production.clock() + timedelta(days=9)
    for moment in (due, later):
        added = production.client.post(
            f"/v1/me/applications/{created.json()['id']}/reminders",
            headers=ada,
            json={"remind_at": moment.isoformat()},
        )
        assert added.status_code == 201, added.text
    production.generate()
    restore = back_up(full=True)
    assert production.deliver().sent > 0

    new = restore()
    assert new.report["queued_alerts_cancelled"] > 0 and new.report["due_reminders_cancelled"] == 1
    assert set(rows(new, select(Notification.status))) == {"cancelled"}
    assert new.deliver().sent == 0
    states = select(ApplicationReminder.status).order_by(ApplicationReminder.remind_at)
    assert rows(new, states) == ["cancelled", "pending"]


def test_a_reminder_that_was_due_is_not_put_back_after_the_restore(production, back_up) -> None:
    """The worker puts back reminders that SCREED stopped itself. This one was probably
    sent after the backup was made, so turning reminders on again must not repeat it."""
    ada = production.linked_user(ADA)
    due = production.clock() + timedelta(minutes=5)
    app = production.manual(ada, next_follow_up_at=due.isoformat())
    restore = back_up()
    production.clock.advance(minutes=10)
    assert production.deliver_reminders().sent == 1

    new = restore()
    assert new.report["due_reminders_cancelled"] == 1
    after_restore.alerts(url_of(new), url_of(production), new.clock())
    headers = {"Authorization": f"Bearer {new.login(ADA).json()['access_token']}"}
    assert new.alerts(headers, reminders_enabled=True).status_code == 200
    assert new.patch(headers, app["id"], notes="edited").status_code == 200
    result = new.deliver_reminders()
    assert (result.restored, result.sent) == (0, 0) and new.telegram.sent == []
    # A new date is a new reminder.
    later = (new.clock() + timedelta(minutes=5)).isoformat()
    assert new.patch(headers, app["id"], next_follow_up_at=later).status_code == 200
    new.clock.advance(minutes=6)
    assert new.deliver_reminders().sent == 1


def test_only_a_real_choice_of_reminders_survives_a_restore(production, back_up) -> None:
    """Ada chose reminders after the backup; Linus never did, but older code had
    switched them on for him."""
    ada = production.linked_user(ADA, reminders=False)
    production.subscriber(LINUS, 3003, min_score=55)
    restore = back_up()
    assert production.alerts(ada, reminders_enabled=True).status_code == 200
    with production.factory() as session, session.begin():
        session.execute(update(UserNotificationSettings).values(reminders_enabled=True))

    new = restore()
    with new.factory() as session:
        assert wants_reminders(session, {new.user_id(ADA), new.user_id(LINUS)}) == set()
    for again in (1, 0):  # the second time changes nothing
        new.clock.advance(minutes=1)
        done = after_restore.alerts(url_of(new), url_of(production), new.clock())
        assert done["accounts_as_before"] == 2 * again
    with new.factory() as session:
        assert wants_reminders(session, {new.user_id(ADA), new.user_id(LINUS)}) == {
            new.user_id(ADA)
        }
    assert settings_of(new, LINUS).enabled and not settings_of(new, LINUS).reminders_enabled
    chosen = select(SecurityAuditEvent.user_id).where(
        SecurityAuditEvent.event_type == auth.REMINDERS_CHOSEN
    )
    assert rows(new, chosen) == [new.user_id(ADA)]


# -- sources -------------------------------------------------------------------------------------


def test_every_source_is_off_until_it_is_confirmed(production, back_up) -> None:
    production.user(ADA)
    ingest(production.factory, "fixture_board_b")
    with production.factory() as session, session.begin():
        session.execute(update(Source).values(is_enabled=True, disabled_reason=None))
    restore = back_up()
    with production.factory() as session, session.begin():
        session.execute(
            update(Source)
            .where(Source.source_key == "fixture_board_a")
            .values(is_enabled=False, disabled_reason="The board asked us to stop.")
        )
    new = restore()
    states = {s["source_key"]: s for s in new.report["sources"]}
    assert states["fixture_board_a"] == {
        "source_key": "fixture_board_a",
        "on_in_backup": True,
        "on_before_restore": False,
        "reason_before_restore": "The board asked us to stop.",
    }
    assert states["fixture_board_b"]["on_before_restore"] is True
    stored = {s.source_key: s for s in rows(new, select(Source))}
    assert not any(s.is_enabled for s in stored.values())
    assert stored["fixture_board_a"].disabled_reason == "The board asked us to stop."
    assert "confirm this source" in stored["fixture_board_b"].disabled_reason


def test_secure_applies_the_runbooks_own_jobicy_hold() -> None:
    section = RUNBOOK.read_text().split("#### Jobicy after a restore")[1]
    written = re.search(r"```sql\n(.*?)```", section, re.S).group(1)
    assert written.split() == after_restore.HOLD_JOBICY.split()


@pytest.mark.parametrize("wait", [None, timedelta(days=3)], ids=["no-wait", "in-a-wait"])
@pytest.mark.parametrize("previous_lost", [False, True], ids=["previous", "previous-lost"])
def test_secure_puts_jobicy_on_hold_and_shortens_no_wait(
    production, back_up, previous_lost, wait
) -> None:
    production.user(ADA)
    now = datetime.now(UTC)
    state = {"cursor": "kept"} | ({"not_before": (now + wait).isoformat()} if wait else {})
    with production.factory() as session, session.begin():
        session.add(
            Source(
                source_key="jobicy",
                display_name="Jobicy",
                base_url="https://jobicy.example",
                source_kind="live",
                authorization_status="approved",
                is_enabled=True,
                sync_state=state,
            )
        )
    new = back_up()(None if previous_lost else "production")
    with new.factory() as session:
        jobicy = session.scalars(select(Source).where(Source.source_key == "jobicy")).one()
        assert answer_unknown(session, jobicy)  # so every import is refused
        until = datetime.fromisoformat(jobicy.sync_state["not_before"])
        assert until >= now + (wait or timedelta(minutes=61))
        assert jobicy.sync_state["cursor"] == "kept" and not jobicy.is_enabled


# -- the command itself ----------------------------------------------------------------------------


def test_it_changes_nothing_when_it_cannot_finish(production, back_up, monkeypatch) -> None:
    headers = production.user(ADA)
    new = back_up()(secure=False)
    before = recovery.fingerprint(url_of(new))["tables"]

    def refused(previous: str | None, message: str) -> None:
        with pytest.raises(after_restore.AfterRestoreError, match=message):
            after_restore.secure(url_of(new), previous)
        assert recovery.fingerprint(url_of(new))["tables"] == before
        with new.factory.kw["bind"].connect() as connection:
            assert connection.scalar(text("SHOW transaction_read_only")) == "on"

    refused(url_of(new), "is the restored database itself")
    with scratch_database("empty") as empty:
        alembic(empty, "upgrade", "head")
        refused(empty, "has no accounts")
        with pytest.raises(after_restore.AfterRestoreError, match="run 'secure' first"):
            after_restore.alerts(url_of(new), url_of(production))

    def interrupted(*_args: Any) -> None:
        raise after_restore.AfterRestoreError("connection lost")

    with monkeypatch.context() as patch:
        patch.setattr(after_restore, "_silence", interrupted)  # the last step but one
        refused(url_of(production), "connection lost")
    assert me(production, headers) == 200  # and production was only read
    assert after_restore.secure(url_of(new), url_of(production))["ok"]


def test_a_backup_of_an_older_release_is_migrated_first(tmp_path) -> None:
    dump = tmp_path / "old.dump"
    with scratch_database("old_release") as old, scratch_database("old_restored") as target:
        alembic(old, "upgrade", "0015_telegram_login")
        with create_engine(old).begin() as connection:
            connection.execute(text("INSERT INTO users DEFAULT VALUES"))
        recovery.backup(old, dump, user_data_only=True)
        recovery.restore(dump, target)
        recovery.lock(target)
        alembic(old, "upgrade", "head")  # production went on
        with pytest.raises(after_restore.AfterRestoreError, match="alembic upgrade head"):
            after_restore.secure(target, old)
        assert alembic(target, "upgrade", "head").returncode == 0  # read-only does not stop it
        with pytest.raises(DBAPIError), create_engine(target).begin() as connection:
            connection.execute(text("DELETE FROM users"))  # but still stops the service
        assert after_restore.secure(target, old)["accounts"] == 1
        with create_engine(target).begin() as connection:
            assert connection.execute(text("DELETE FROM users")).rowcount == 1


def test_the_command_needs_a_clear_choice_and_prints_nothing_personal(
    production, back_up, monkeypatch, capsys
) -> None:
    production.subscriber(ADA)
    new = back_up()(secure=False)
    monkeypatch.setenv("SCREED_RESTORE_TARGET_URL", url_of(new))
    monkeypatch.delenv("SCREED_PREVIOUS_URL", raising=False)
    assert after_restore.main(["secure"]) == 2  # going without the old database is explicit
    assert "set SCREED_PREVIOUS_URL" in capsys.readouterr().err
    monkeypatch.setenv("SCREED_PREVIOUS_URL", url_of(production))
    assert after_restore.main(["secure", "--previous-lost"]) == 2
    assert "is set" in capsys.readouterr().err
    monkeypatch.setenv("SCREED_PREVIOUS_URL", url_of(production) + "_gone")
    assert after_restore.main(["secure"]) == 1
    assert capsys.readouterr().err.strip() == (
        '{"ok": false, "error": "database: OperationalError"}'
    )
    monkeypatch.setenv("SCREED_PREVIOUS_URL", url_of(production))
    assert after_restore.main(["secure"]) == 0
    out = capsys.readouterr().out
    assert json.loads(out)["ok"] and ADA not in out and "1001" not in out
    assert after_restore.main(["account", str(uuid4()), "--open"]) == 2
    assert rows(new, select(SavedJob.id)) == []

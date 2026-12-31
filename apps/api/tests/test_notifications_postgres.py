"""PostgreSQL integration tests: Telegram linking, webhook, bot, alert
generation, scheduling, delivery, recovery, history and admin endpoints.

Telegram is never contacted: a recording fake (or ``httpx.MockTransport`` in
the end-to-end test) stands in for the Bot API, and no real token is used.

Jobs come from the synthetic fixture boards. Alert eligibility excludes
synthetic jobs by design, so the ``env`` fixture marks the *test database's*
copies as non-synthetic to exercise the pipeline; this never happens outside
tests, and one test checks that synthetic jobs are never alerted.
"""

from __future__ import annotations

import itertools
import re
import threading
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, sessionmaker
from support import FakeClock
from test_accounts_postgres import ADMIN_TOKEN, Env
from test_matching_postgres import create_profile, recalc
from test_search_api_postgres import ingest

from screed_api.models import (
    Job,
    JobMatch,
    Notification,
    NotificationChannel,
    NotificationTransition,
    PreferenceProfile,
    SavedJob,
    SecurityAuditEvent,
    SupportContact,
    TelegramLinkChallenge,
    TelegramUpdate,
    User,
    UserIdentity,
    UserNotificationSettings,
)
from screed_api.notifications import delivery
from screed_api.notifications.generation import _eligible_users, generate, generate_batch
from screed_api.notifications.maintenance import run_maintenance
from screed_api.telegram.client import (
    BLOCKED,
    INVALID_FORMAT,
    RATE_LIMITED,
    RETRYABLE,
    SendThrottle,
    SentMessage,
    TelegramClient,
    TelegramError,
)
from screed_api.worker.tasks import TaskContext, notifications_deliver

pytestmark = pytest.mark.postgres

TOKEN = "123456:TEST-token-not-real"
SECRET = "test-webhook-secret_123"
BROAD = {"job_functions": ["engineering"], "titles": ["Engineer"]}
TELEGRAM = {
    "telegram_bot_token": TOKEN,
    "telegram_webhook_secret": SECRET,
    "telegram_bot_username": "screed_test_bot",
    "public_web_url": "https://screed.example",
    "notify_max_job_age_days": 60,
}


class FakeTelegram:
    """Records outgoing calls; ``failures`` are raised by the next sends."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.answers: list[tuple[str, str | None]] = []
        self.edits: list[dict[str, Any]] = []
        self.documents: list[tuple[Any, str, bytes]] = []
        self.failures: list[TelegramError] = []
        self.next_id = itertools.count(100)

    def send_message(
        self, chat_id: Any, text: str, *, reply_markup: Any = None, **_: Any
    ) -> SentMessage:
        if self.failures:
            raise self.failures.pop(0)
        self.sent.append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})
        return SentMessage(message_id=next(self.next_id), chat_id=chat_id)

    def answer_callback_query(self, callback_query_id: str, text: str | None = None) -> None:
        self.answers.append((callback_query_id, text))

    def send_document(self, chat_id: Any, filename: str, content: bytes) -> None:
        if self.failures:
            raise self.failures.pop(0)
        self.documents.append((chat_id, filename, content))

    def edit_message_text(
        self, chat_id: Any, message_id: int, text: str, *, reply_markup: Any = None
    ) -> None:
        self.edits.append(
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text,
                "reply_markup": reply_markup,
            }
        )

    def texts(self, chat_id: int | None = None) -> list[str]:
        return [m["text"] for m in self.sent if chat_id is None or int(m["chat_id"]) == chat_id]


class NotifyEnv(Env):
    def __init__(self, factory: sessionmaker[Session], **overrides: Any) -> None:
        super().__init__(factory, **{**TELEGRAM, **overrides})
        self.telegram = FakeTelegram()
        self.client.app.state.telegram_client = self.telegram
        self.update_ids = itertools.count(1)
        self.ticks = FakeClock()

    # -- Telegram updates -------------------------------------------------------------------

    def post_update(self, update: dict[str, Any], secret: str | None = SECRET) -> httpx.Response:
        headers = {"X-Telegram-Bot-Api-Secret-Token": secret} if secret is not None else {}
        return self.client.post("/v1/telegram/webhook", json=update, headers=headers)

    def message(
        self,
        text: str,
        *,
        tg: int = 1001,
        chat: int | None = None,
        chat_type: str = "private",
        update_id: int | None = None,
    ) -> httpx.Response:
        update = {
            "update_id": update_id if update_id is not None else next(self.update_ids),
            "message": {
                "message_id": 1,
                "date": 0,
                "from": {"id": tg, "is_bot": False, "first_name": "Test", "username": f"user{tg}"},
                "chat": {"id": chat if chat is not None else tg, "type": chat_type},
                "text": text,
            },
        }
        response = self.post_update(update)
        assert response.status_code == 200, response.text
        return response

    def callback(self, data: str, *, tg: int = 1001) -> httpx.Response:
        update = {
            "update_id": next(self.update_ids),
            "callback_query": {
                "id": f"cb{tg}",
                "from": {"id": tg, "is_bot": False, "first_name": "Test"},
                "message": {"message_id": 5, "chat": {"id": tg, "type": "private"}},
                "data": data,
            },
        }
        response = self.post_update(update)
        assert response.status_code == 200, response.text
        return response

    # -- account helpers --------------------------------------------------------------------

    def link_code(self, headers: dict[str, str]) -> str:
        response = self.client.post("/v1/me/telegram/link", headers=headers)
        assert response.status_code == 201, response.text
        return response.json()["code"]

    def link(self, headers: dict[str, str], tg: int = 1001) -> None:
        self.message(f"/start {self.link_code(headers)}", tg=tg)
        assert self.client.get("/v1/me/telegram", headers=headers).json()["linked"] is True

    def alerts(self, headers: dict[str, str], **values: Any) -> httpx.Response:
        return self.client.patch("/v1/me/notifications/settings", headers=headers, json=values)

    def subscriber(
        self, email: str = "ada@example.com", tg: int = 1001, **alert_settings: Any
    ) -> dict[str, str]:
        """A user with a broad profile, current matches, Telegram and alerts on."""
        headers = self.user(email)
        profile = create_profile(self, headers, BROAD)
        recalc(self, headers, profile["id"])
        self.link(headers, tg)
        response = self.alerts(headers, enabled=True, **alert_settings)
        assert response.status_code == 200, response.text
        self.turned_on_long_ago(headers)
        self.telegram.sent.clear()  # only alerts from here on
        return headers

    def turned_on_long_ago(self, headers: dict[str, str]) -> None:
        """Alerts cover jobs found after they were turned on: make the fixture
        jobs newer than that."""
        user_id = UUID(self.client.get("/v1/me", headers=headers).json()["id"])
        with self.factory() as session, session.begin():
            session.execute(
                update(UserNotificationSettings)
                .where(UserNotificationSettings.user_id == user_id)
                .values(created_at=self.clock() - timedelta(days=30))
            )

    # -- pipeline ---------------------------------------------------------------------------

    def generate(self) -> Any:
        return generate(self.factory, self.settings, self.clock())

    def deliver(
        self, *, worker: str = "w1", remaining: float = 1000.0, factory: Any = None
    ) -> delivery.DeliveryResult:
        throttle = SendThrottle(
            self.settings.telegram_global_messages_per_second,
            self.settings.telegram_per_chat_interval_seconds,
            monotonic=self.ticks.monotonic,
            sleep=self.ticks.sleep,
        )
        return delivery.deliver(
            factory or self.factory,
            self.settings,
            self.telegram,  # type: ignore[arg-type]
            clock=self.clock,
            worker_id=worker,
            throttle=throttle,
            remaining=lambda: remaining,
        )

    def notifications(self, **where: Any) -> list[Notification]:
        with self.factory() as session:
            statement = select(Notification).order_by(Notification.score.desc(), Notification.id)
            for key, value in where.items():
                statement = statement.where(getattr(Notification, key) == value)
            return list(session.scalars(statement))

    def statuses(self) -> dict[str, int]:
        with self.factory() as session:
            return dict(
                session.execute(
                    select(Notification.status, func.count()).group_by(Notification.status)
                ).all()
            )


@pytest.fixture()
def env(pg_session_factory: sessionmaker[Session]) -> NotifyEnv:
    ingest(pg_session_factory, "fixture_board_a")
    ingest(pg_session_factory, "fixture_board_b")
    with pg_session_factory() as session, session.begin():
        session.execute(update(Job).values(is_synthetic=False))  # test database only
    return NotifyEnv(pg_session_factory)


def tg_error(
    kind: str, status: int, description: str, retry_after: float | None = None
) -> TelegramError:
    return TelegramError(kind, description, status=status, retry_after=retry_after)


# --- linking ------------------------------------------------------------------------------------


def test_link_flow_stores_only_a_digest_and_creates_an_active_channel(env: NotifyEnv) -> None:
    headers = env.user("ada@example.com")
    status = env.client.get("/v1/me/telegram", headers=headers).json()
    assert status["configured"] is True and status["linked"] is False
    response = env.client.post("/v1/me/telegram/link", headers=headers)
    body = response.json()
    assert response.status_code == 201
    assert body["deep_link"] == f"https://t.me/screed_test_bot?start={body['code']}"
    assert len(body["code"]) >= 32 and len(body["code"]) <= 64
    with env.factory() as session:
        challenge = session.scalar(select(TelegramLinkChallenge))
        assert challenge.code_hash != body["code"] and body["code"] not in challenge.code_hash
        assert challenge.expires_at == env.clock() + timedelta(minutes=10)
    assert env.client.get("/v1/me/telegram", headers=headers).json()["pending_link_expires_at"]

    env.message(f"/start {body['code']}", tg=4242)
    assert "linked" in env.telegram.texts(4242)[-1]
    status = env.client.get("/v1/me/telegram", headers=headers).json()
    assert status["linked"] is True and status["channel_status"] == "active"
    assert status["username"] == "user4242"
    with env.factory() as session:
        identity = session.scalar(select(UserIdentity).where(UserIdentity.provider == "telegram"))
        assert identity.provider_subject == "4242" and identity.user_id == env.user_id(
            "ada@example.com"
        )
        channel = session.scalar(select(NotificationChannel))
        assert (channel.address, channel.status, channel.identity_id) == (
            "4242",
            "active",
            identity.id,
        )
        assert session.scalar(select(TelegramLinkChallenge.status)) == "consumed"
    assert {"telegram_link_requested", "telegram_linked"} <= set(env.audit_types("ada@example.com"))
    # A new link request while linked is refused.
    again = env.client.post("/v1/me/telegram/link", headers=headers)
    assert again.status_code == 409 and again.json()["code"] == "already_linked"


def test_link_codes_are_single_use_and_expire(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    code = env.link_code(ada)
    env.message(f"/start {code}", tg=1)
    env.message(f"/start {code}", tg=2)  # reuse by another Telegram account
    assert "already used" in env.telegram.texts(2)[-1]
    with env.factory() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(UserIdentity)
                .where(UserIdentity.provider == "telegram")
            )
            == 1
        )

    bob = env.user("bob@example.com")
    expired = env.link_code(bob)
    env.clock.advance(minutes=11)
    env.message(f"/start {expired}", tg=3)
    assert "expired" in env.telegram.texts(3)[-1]
    env.message("/start not-a-real-code", tg=3)
    assert "not valid" in env.telegram.texts(3)[-1]
    # A newer code supersedes the older one.
    first, second = env.link_code(bob), env.link_code(bob)
    env.message(f"/start {first}", tg=3)
    assert "already used or replaced" in env.telegram.texts(3)[-1]
    env.message(f"/start {second}", tg=3)
    assert env.client.get("/v1/me/telegram", headers=bob).json()["linked"] is True


def test_one_telegram_account_cannot_link_two_users_and_attempts_are_limited(
    env: NotifyEnv,
) -> None:
    ada = env.user("ada@example.com")
    env.link(ada, tg=77)
    bob = env.user("bob@example.com")
    code = env.link_code(bob)
    for _ in range(3):
        env.message(f"/start {code}", tg=77)
        assert "its own SCREED account" in env.telegram.texts(77)[-1]
    env.message(f"/start {code}", tg=77)
    assert "already used or replaced" in env.telegram.texts(77)[-1]  # refused after 3 failures
    with env.factory() as session:
        challenge = session.scalar(
            select(TelegramLinkChallenge).where(
                TelegramLinkChallenge.user_id == env.user_id("bob@example.com")
            )
        )
        assert (challenge.status, challenge.failed_attempts) == ("refused", 3)
    assert env.client.get("/v1/me/telegram", headers=bob).json()["linked"] is False
    assert "telegram_link_refused" in env.audit_types("bob@example.com")


def test_link_code_in_a_group_chat_is_refused(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    code = env.link_code(ada)
    env.message(f"/start {code}", tg=5, chat=-100123, chat_type="group")
    assert "private chat" in env.telegram.texts(-100123)[-1]
    assert env.client.get("/v1/me/telegram", headers=ada).json()["linked"] is False
    env.message(f"/start {code}", tg=5)  # still valid in a private chat
    assert env.client.get("/v1/me/telegram", headers=ada).json()["linked"] is True


def test_linking_is_unavailable_without_telegram_configuration(
    pg_session_factory: sessionmaker[Session],
) -> None:
    plain = Env(pg_session_factory)
    headers = plain.user("ada@example.com")
    assert plain.client.get("/v1/me/telegram", headers=headers).json()["configured"] is False
    response = plain.client.post("/v1/me/telegram/link", headers=headers)
    assert response.status_code == 503 and response.json()["code"] == "telegram_unavailable"
    assert plain.client.post("/v1/telegram/webhook", json={"update_id": 1}).status_code == 404


def test_unlink_keeps_account_and_data_and_cancels_queued_alerts(env: NotifyEnv) -> None:
    headers = env.subscriber()
    target = env.notifications()
    assert target == []
    env.generate()
    assert env.statuses() == {"pending": 6}
    job = env.notifications()[0].job_id
    env.client.put(f"/v1/me/saved-jobs/{job}", headers=headers)
    response = env.client.delete("/v1/me/telegram", headers=headers)
    assert response.status_code == 204
    assert env.client.delete("/v1/me/telegram", headers=headers).status_code == 404
    assert env.statuses() == {"cancelled": 6}
    assert {n.status_reason for n in env.notifications()} == {"channel_revoked"}
    status = env.client.get("/v1/me/telegram", headers=headers).json()
    assert status["linked"] is False
    # Account, preferences, saved jobs and history remain.
    assert env.client.get("/v1/me", headers=headers).status_code == 200
    assert len(env.client.get("/v1/me/preferences", headers=headers).json()) == 1
    assert len(env.client.get("/v1/me/saved-jobs", headers=headers).json()["items"]) == 1
    assert len(env.client.get("/v1/me/notifications", headers=headers).json()["items"]) == 6
    with env.factory() as session:
        assert session.scalar(select(NotificationChannel.status)) == "revoked"
    # Telegram-first: messaging the bot again starts a fresh, empty Telegram
    # account; the original account and its data are untouched, and relinking
    # moves the Telegram identity back (the empty account is released).
    env.message("/settings")
    assert "Account" in env.telegram.texts(1001)[-1]
    env.link(headers)
    with env.factory() as session:
        assert (
            session.scalar(select(func.count()).where(NotificationChannel.status == "active")) == 1
        )


# --- webhook -----------------------------------------------------------------------------------


def test_webhook_requires_the_secret_and_valid_updates(env: NotifyEnv) -> None:
    update = {"update_id": 1, "message": {"text": "/help"}}
    assert env.post_update(update, secret=None).status_code == 401
    assert env.post_update(update, secret="wrong").status_code == 401
    bad = env.client.post(
        "/v1/telegram/webhook",
        content=b"{not json",
        headers={"X-Telegram-Bot-Api-Secret-Token": SECRET},
    )
    assert bad.status_code == 400
    assert env.post_update({"no": "update_id"}).status_code == 400
    huge = {"update_id": 2, "message": {"text": "x" * 70_000}}
    assert env.post_update(huge).status_code == 413
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(TelegramUpdate)) == 0


def test_duplicate_updates_are_acknowledged_but_handled_once(env: NotifyEnv) -> None:
    ada = env.user("ada@example.com")
    code = env.link_code(ada)
    first = env.message(f"/start {code}", update_id=500)
    again = env.message(f"/start {code}", update_id=500)
    assert first.json() == {"ok": True} and again.json() == {"ok": True, "duplicate": True}
    assert len(env.telegram.texts(1001)) == 1  # one reply only
    with env.factory() as session:
        row = session.get(TelegramUpdate, 500)
        assert (row.kind, row.outcome, row.telegram_user_id) == ("message", "linked", "1001")


def test_unknown_update_types_and_bot_senders_are_ignored(env: NotifyEnv) -> None:
    assert env.post_update({"update_id": 9, "edited_message": {}}).json() == {"ok": True}
    env.post_update(
        {
            "update_id": 10,
            "message": {
                "from": {"id": 3, "is_bot": True},
                "chat": {"id": 3, "type": "private"},
                "text": "/help",
            },
        }
    )
    assert env.telegram.sent == []


# --- bot --------------------------------------------------------------------------------------


def test_bot_creates_a_telegram_first_account(env: NotifyEnv) -> None:
    env.message("/start")
    assert "Your account is ready" in env.telegram.texts()[-1]
    with env.factory() as session:
        identities = session.scalars(select(UserIdentity)).all()
        assert [(i.provider, i.provider_subject) for i in identities] == [("telegram", "1001")]
        assert session.scalar(select(NotificationChannel.address)) == "1001"
    env.message("/start")
    assert "Welcome back" in env.telegram.texts()[-1]
    with env.factory() as session:
        assert len(session.scalars(select(User)).all()) == 1  # no duplicate account
    env.message("/help")
    assert "/recommendations" in env.telegram.texts()[-1]
    assert "Support" not in env.telegram.texts()[-1]
    with env.factory() as session:
        for position, (kind, value, active) in enumerate(
            [
                ("telegram", "@screed_help", True),
                ("email", "help@example.com", True),
                ("phone", "+2348012345678", False),
            ]
        ):
            session.add(
                SupportContact(
                    kind=kind,
                    label=f"Desk <{position}>",
                    value=value,
                    position=position,
                    active=active,
                    created_at=env.clock(),
                    updated_at=env.clock(),
                )
            )
        session.commit()
    env.message("/help")
    assert env.telegram.texts()[-1].endswith(
        "<b>Support</b>\n"
        'Desk &lt;0&gt;: <a href="https://t.me/screed_help">@screed_help</a>\n'
        "Desk &lt;1&gt;: help@example.com"
    )
    env.message("/recommendations")
    assert "No current recommendations" in env.telegram.texts()[-1]
    env.callback("save:00000000-0000-0000-0000-000000000001")
    assert env.telegram.answers[-1][1] == "This job is no longer available."


def test_bot_settings_commands_are_validated_server_side(env: NotifyEnv) -> None:
    headers = env.user("ada@example.com")
    env.link(headers)
    env.message("/settings")
    assert "<b>Alerts</b>: off" in env.telegram.texts()[-1]
    env.message("/alerts on")
    assert "Alerts are on" in env.telegram.texts()[-1]
    env.message("/minscore 101")
    assert "⚠️" in env.telegram.texts()[-1]
    env.message("/minscore 60")
    env.message("/frequency daily")
    env.message("/quiet 22:00-07:00")
    env.message("/timezone Not/AZone")
    assert "IANA" in env.telegram.texts()[-1]
    env.message("/timezone Africa/Lagos")
    env.message("/pause 2d")
    assert "paused until" in env.telegram.texts()[-1]
    settings = env.client.get("/v1/me/notifications/settings", headers=headers).json()
    assert {
        k: settings[k]
        for k in (
            "enabled",
            "min_score",
            "frequency",
            "quiet_hours_start",
            "quiet_hours_end",
            "timezone",
        )
    } == {
        "enabled": True,
        "min_score": 60,
        "frequency": "daily",
        "quiet_hours_start": "22:00",
        "quiet_hours_end": "07:00",
        "timezone": "Africa/Lagos",
    }
    assert settings["paused_until"] is not None
    env.message("/resume")
    env.message("/quiet off")
    env.message("/pause 400d")
    assert "⚠️" in env.telegram.texts()[-1]
    settings = env.client.get("/v1/me/notifications/settings", headers=headers).json()
    assert settings["paused_until"] is None and settings["quiet_hours_start"] is None
    env.message("/nonsense")
    assert "Unknown command" in env.telegram.texts()[-1]


def test_bot_discovery_commands_and_callbacks(env: NotifyEnv) -> None:
    headers = env.subscriber()
    env.message("/recommendations")
    listing = env.telegram.sent[-1]
    assert "Latest recommendations" in listing["text"]
    job_button = listing["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
    job = job_button.split(":", 1)[1]
    env.message("/top")
    assert "Highest matches" in env.telegram.texts()[-1]
    env.callback(f"job:{job}")
    detail = env.telegram.sent[-1]
    assert "🎯 Match" in detail["text"]
    env.callback(f"save:{job}")
    assert env.telegram.answers[-1][1] == "Saved to your SCREED jobs"
    env.callback(f"save:{job}")  # idempotent
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(SavedJob)) == 1
    env.message("/saved")
    assert "Saved jobs" in env.telegram.texts()[-1]
    env.callback(f"why:{job}")
    assert "Why" in env.telegram.texts()[-1] and "Matched" in env.telegram.texts()[-1]
    env.callback("why:not-a-uuid")
    assert env.telegram.answers[-1][1] == "This job is no longer available."
    env.message("/history")
    assert "No alerts yet" in env.telegram.texts()[-1]
    # Unlink needs an explicit confirmation.
    env.message("/unlink")
    assert (
        env.telegram.sent[-1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        == "unlink:confirm"
    )
    env.callback("unlink:cancel")
    assert env.client.get("/v1/me/telegram", headers=headers).json()["linked"] is True
    env.callback("unlink:confirm")
    assert env.client.get("/v1/me/telegram", headers=headers).json()["linked"] is False
    assert "telegram_unlinked" in env.audit_types("ada@example.com")


# --- generation ----------------------------------------------------------------------------------


def test_generation_applies_eligibility_and_is_idempotent(env: NotifyEnv) -> None:
    env.subscriber()
    result = env.generate()
    assert (result.created, result.duplicates) == (6, 0)
    rows = env.notifications()
    assert {n.status for n in rows} == {"pending"} and {n.kind for n in rows} == {"new_match"}
    top = rows[0]
    assert top.eligibility["category"] == "strong" and top.eligibility["threshold"] == 50
    assert top.eligibility["threshold_source"] == "account" and top.eligibility["reasons"]
    assert top.template_version == "tg-alert-1" and top.episode_key == "first"
    assert top.expires_at == env.clock() + timedelta(hours=72)
    with env.factory() as session:
        log = session.execute(
            select(
                NotificationTransition.from_status,
                NotificationTransition.to_status,
                NotificationTransition.reason,
            ).where(NotificationTransition.notification_id == top.id)
        ).all()
        assert log == [(None, "pending", "created:new_match")]
    # Running again (even after the watermark is reset) creates nothing new.
    assert env.generate().created == 0
    assert env.alerts({}, enabled=True).status_code == 401  # settings need a session
    # The database itself rejects a second notification for the same episode.
    with env.factory() as session, pytest.raises(IntegrityError):
        copy = {
            c.name: getattr(top, c.name) for c in Notification.__table__.columns if c.name != "id"
        }
        session.add(Notification(**copy))
        session.flush()


def test_ineligible_jobs_and_users_are_not_alerted(env: NotifyEnv) -> None:
    headers = env.subscriber(min_score=79)
    with env.factory() as session, session.begin():
        jobs = {title: job_id for title, job_id in session.execute(select(Job.title, Job.id))}
        session.execute(update(Job).where(Job.title == "DevOps Engineer").values(is_synthetic=True))
        session.execute(
            update(Job).where(Job.title == "Site Reliability Engineer").values(status="closed")
        )
    env.generate()
    titles = {n.job_id for n in env.notifications()}
    assert jobs["DevOps Engineer"] not in titles  # synthetic, never alerted
    assert jobs["Site Reliability Engineer"] not in titles  # closed
    assert all(n.score >= 79 for n in env.notifications())
    assert len(env.notifications()) >= 1

    # Paused, disabled or unlinked users get nothing new.
    bob = env.subscriber("bob@example.com", tg=2002)
    env.client.post(
        "/v1/me/notifications/pause",
        headers=bob,
        json={"until": (env.clock() + timedelta(days=1)).isoformat()},
    )
    cara = env.subscriber("cara@example.com", tg=3003)
    env.alerts(cara, enabled=False)
    dan = env.subscriber("dan@example.com", tg=4004)
    env.client.delete("/v1/me/telegram", headers=dan)
    env.generate()
    for email in ("bob@example.com", "cara@example.com", "dan@example.com"):
        assert env.notifications(user_id=env.user_id(email)) == []
    # A profile can opt out of alerts entirely.
    profile = env.client.get("/v1/me/preferences", headers=headers).json()[0]
    assert profile["notifications"]["include_in_alerts"] is True


def test_profile_threshold_and_function_filter(env: NotifyEnv) -> None:
    headers = env.user("ada@example.com")
    profile = create_profile(env, headers, BROAD, notifications={"min_score": 85})
    recalc(env, headers, profile["id"])
    env.link(headers)
    env.alerts(headers, enabled=True, min_score=50)
    env.turned_on_long_ago(headers)
    env.generate()
    rows = env.notifications()
    assert [n.score for n in rows] == [89]  # only the DevOps job reaches 85
    assert rows[0].eligibility["threshold_source"] == "profile"


def test_settings_change_finds_newly_eligible_matches(env: NotifyEnv) -> None:
    headers = env.subscriber(min_score=85)
    env.generate()
    assert len(env.notifications()) == 1
    env.clock.advance(hours=2)
    assert env.generate().created == 0  # watermark: nothing new
    env.alerts(headers, min_score=75)  # resets the watermark
    assert env.generate().created == 5
    assert len(env.notifications()) == 6


def test_reopened_job_starts_a_new_episode(env: NotifyEnv) -> None:
    headers = env.subscriber(min_score=85)
    env.generate()
    first = env.notifications()[0]
    env.deliver()
    with env.factory() as session, session.begin():
        session.execute(
            update(Job)
            .where(Job.id == first.job_id)
            .values(status="closed", closed_reason="delisted")
        )
    env.clock.advance(days=1)
    env.generate()
    assert len(env.notifications()) == 1  # closed: nothing
    # The same listing is seen again: ingestion reopens the job.
    ingest(env.factory, "fixture_board_a", at=env.clock())
    ingest(env.factory, "fixture_board_b", at=env.clock())
    with env.factory() as session:
        job = session.get(Job, first.job_id)
        assert job.status == "open" and job.reopened_at == env.clock()
    with env.factory() as session, session.begin():
        session.execute(update(Job).values(is_synthetic=False))  # test database only
    # Reopening is a content change: the matching worker re-scores the job.
    profile = env.client.get("/v1/me/preferences", headers=headers).json()[0]
    recalc(env, headers, profile["id"])
    env.generate()
    rows = env.notifications(job_id=first.job_id)
    assert sorted(n.kind for n in rows) == ["job_reopened", "new_match"]
    reopened = next(n for n in rows if n.kind == "job_reopened")
    assert reopened.episode_key.startswith("reopen:")
    assert env.generate().created == 0


# --- scheduling ----------------------------------------------------------------------------------


def test_quiet_hours_and_digests_schedule_delivery(env: NotifyEnv) -> None:
    # T0 is 09:00 UTC (10:00 in Lagos).
    env.subscriber(quiet_hours_start="09:30", quiet_hours_end="12:00", timezone="Africa/Lagos")
    bob = env.subscriber("bob@example.com", tg=2002, frequency="daily", timezone="Africa/Lagos")
    env.generate()
    ada_rows = env.notifications(user_id=env.user_id("ada@example.com"))
    assert {n.status for n in ada_rows} == {"scheduled"}
    assert {n.scheduled_at for n in ada_rows} == {env.clock().replace(hour=11)}
    bob_rows = env.notifications(user_id=env.user_id("bob@example.com"))
    next_digest = (env.clock() + timedelta(days=1)).replace(hour=8)  # 09:00 Lagos tomorrow
    assert {n.scheduled_at for n in bob_rows} == {next_digest}
    assert env.deliver().claimed == 0  # nothing due yet
    env.clock.value = next_digest
    result = env.deliver()
    assert result.sent == 12 and result.messages == 2  # one consolidated message each
    digest = env.telegram.texts(2002)
    assert len(digest) == 1 and "Daily job digest · 6 job matches" in digest[0]
    (immediate,) = env.telegram.texts(1001)
    assert immediate.startswith("<b>📬 6 job matches</b>")
    assert bob is not None


def test_quiet_hours_set_after_queueing_are_respected_at_delivery(env: NotifyEnv) -> None:
    headers = env.subscriber()
    env.generate()
    with env.factory() as session, session.begin():
        session.execute(update(Notification).values(status="retrying"))  # simulate retries
    env.alerts(headers, quiet_hours_start="08:00", quiet_hours_end="10:00")
    result = env.deliver()
    assert result.sent == 0 and result.rescheduled == 6
    assert {n.scheduled_at for n in env.notifications()} == {env.clock().replace(hour=10)}


def test_no_daily_cap_and_everything_due_arrives_in_one_message(env: NotifyEnv) -> None:
    headers = env.subscriber()
    # Even a limit stored before the cap was removed (D-074) has no effect.
    with env.factory() as session, session.begin():
        session.execute(update(UserNotificationSettings).values(max_per_day=1))
    env.generate()
    result = env.deliver()
    assert (result.sent, result.rescheduled, result.messages) == (6, 0, 1)
    (text,) = env.telegram.texts()
    assert text.startswith("<b>📬 6 job matches</b>")
    titles = [n.eligibility for n in env.notifications()]
    assert len(titles) == 6 and text.count(">Details</a>") == 6
    scores = [int(m) for m in re.findall(r"· (\d+)/100", text)]
    assert scores == sorted(scores, reverse=True) and len(set(scores)) > 1  # best first
    # Pages opened before the change still send the old field: accepted, ignored.
    saved = env.alerts(headers, max_per_day=1, min_score=40)
    assert saved.status_code == 200 and "max_per_day" not in saved.json()


def test_longest_waiting_user_is_served_first_and_never_split(env: NotifyEnv) -> None:
    env.subscriber()
    env.subscriber("bob@example.com", tg=2002)
    env.generate()
    bob = env.user_id("bob@example.com")
    with env.factory() as session, session.begin():
        one = select(Notification.id).where(Notification.user_id == bob)
        session.execute(
            update(Notification)
            .where(Notification.id == one.order_by(Notification.score).limit(1).scalar_subquery())
            .values(scheduled_at=env.clock() - timedelta(hours=1))
        )
    with env.factory() as session:
        batch = delivery.claim(
            session, env.settings, env.clock(), "w1", 6, delivery.DeliveryResult()
        )
        session.commit()
    assert [(out.user_id, len(out.message.notification_ids)) for out in batch] == [(bob, 6)]


def test_claim_batch_size_never_splits_a_users_alerts(env: NotifyEnv) -> None:
    env.settings = env.settings.model_copy(update={"notify_claim_batch_size": 2})
    env.subscriber()
    env.subscriber("bob@example.com", tg=2002)
    env.generate()
    result = env.deliver()
    assert (result.sent, result.messages) == (12, 2)
    assert all(t.startswith("<b>📬 6 job matches</b>") for t in env.telegram.texts())
    assert env.deliver().messages == 0  # nothing is sent twice


def test_each_part_of_a_split_alert_records_its_own_outcome(env: NotifyEnv) -> None:
    env.subscriber()
    with env.factory() as session, session.begin():
        for job in session.scalars(select(Job)):
            job.title = (job.title + " " + "é" * 300)[:300]
            job.location_text = "Somewhere " + "x" * 480
            job.city = None
    env.generate()
    for n in env.notifications():
        assert n.status == "pending"
    env.telegram.failures = [tg_error(RETRYABLE, 502, "Bad Gateway")]
    result = env.deliver()
    assert result.messages >= 2 and result.sent > 0 and result.retrying > 0
    rows = env.notifications()
    assert len(rows) == 6 == result.sent + result.retrying
    assert all((n.sent_at is not None) == (n.status == "sent") for n in rows)
    delivered = env.telegram.texts()
    env.clock.advance(hours=1)
    assert env.deliver().sent == result.retrying
    assert env.statuses() == {"sent": 6}
    everything = "".join(delivered + env.telegram.texts()[len(delivered) :])
    assert everything.count(">Details</a>") + everything.count("🆕") == 6  # each job exactly once


def test_alerts_expire_when_not_deliverable_in_time(env: NotifyEnv) -> None:
    env.subscriber()
    env.generate()
    env.clock.advance(hours=73)
    with env.factory() as session, session.begin():
        details = run_maintenance(session, env.settings, env.clock())
    assert details["expired"] == 6
    assert env.statuses() == {"expired": 6}
    assert env.deliver().sent == 0


# --- delivery ------------------------------------------------------------------------------------


def test_successful_delivery_records_the_telegram_message_id(env: NotifyEnv) -> None:
    env.subscriber(min_score=85)
    env.generate()
    result = env.deliver()
    assert (result.claimed, result.sent, result.messages) == (1, 1, 1)
    rows = env.notifications()
    assert {n.status for n in rows} == {"sent"}
    assert all(
        n.provider_message_id and n.sent_at == env.clock() and n.attempt_count == 1 for n in rows
    )
    assert all(n.lease_owner is None for n in rows)
    message = env.telegram.sent[0]
    assert message["chat_id"] == 1001 and "Job match" in message["text"]
    assert "Apply" in str(message["reply_markup"]) and "https://screed.example/jobs/" in str(
        message["reply_markup"]
    )
    with env.factory() as session:
        reasons = session.scalars(
            select(NotificationTransition.to_status)
            .where(NotificationTransition.notification_id == rows[0].id)
            .order_by(NotificationTransition.id)
        ).all()
        assert reasons == ["pending", "processing", "sent"]
        assert session.scalar(select(NotificationChannel.last_delivered_at)) == env.clock()
    assert env.deliver().claimed == 0  # nothing sent twice


def test_temporary_failures_retry_with_backoff(env: NotifyEnv) -> None:
    env.subscriber(min_score=85)
    env.generate()
    env.telegram.failures = [
        tg_error(RETRYABLE, 502, "Bad Gateway"),
        tg_error(RETRYABLE, 0, "timeout (ReadTimeout)"),
    ]
    first = env.deliver()
    assert first.retrying == 1
    row = env.notifications()[0]
    assert (row.status, row.attempt_count, row.last_error_code) == ("retrying", 1, RETRYABLE)
    assert row.scheduled_at == env.clock() + timedelta(seconds=60)
    assert env.deliver().claimed == 0  # not yet due
    env.clock.advance(seconds=60)
    env.deliver()
    row = env.notifications()[0]
    assert row.scheduled_at == env.clock() + timedelta(seconds=120)  # doubled
    env.clock.advance(seconds=120)
    assert env.deliver().sent == 1
    row = env.notifications()[0]
    assert (row.status, row.attempt_count, row.last_error_code) == ("sent", 3, None)


def test_rate_limits_honour_retry_after_without_consuming_attempts(env: NotifyEnv) -> None:
    env.subscriber()
    env.subscriber("bob@example.com", tg=2002)
    env.generate()
    env.telegram.failures = [tg_error(RATE_LIMITED, 429, "Too Many Requests", retry_after=30)]
    result = env.deliver(remaining=20)
    # The 30 s pause exceeds the remaining budget: the other user's message is handed back.
    assert result.errors == {RATE_LIMITED: 1} and result.stopped == "backpressure"
    limited = [n for n in env.notifications() if n.last_error_code == RATE_LIMITED]
    assert len(limited) == 6 and len({n.user_id for n in limited}) == 1
    for n in limited:
        assert n.status == "retrying" and n.attempt_count == 0
        assert n.scheduled_at >= env.clock() + timedelta(seconds=60)
    released = env.notifications(status="pending")
    assert len(released) == 6 and all(
        n.attempt_count == 0 and n.lease_owner is None for n in released
    )
    assert env.telegram.sent == []
    env.clock.advance(minutes=2)
    assert env.deliver().sent == 12


def test_blocked_bot_fails_permanently_and_stops_the_channel(env: NotifyEnv) -> None:
    headers = env.subscriber()
    env.generate()
    env.telegram.failures = [tg_error(BLOCKED, 403, "Forbidden: bot was blocked by the user")]
    result = env.deliver()
    assert result.failed == 6 and result.sent == 0
    statuses = env.statuses()
    assert statuses == {"failed": 6}
    with env.factory() as session:
        channel = session.scalar(select(NotificationChannel))
        assert (channel.status, channel.status_reason) == ("blocked", BLOCKED)
    status = env.client.get("/v1/me/telegram", headers=headers).json()
    assert status["linked"] is True and status["channel_status"] == "blocked"
    env.generate()
    assert env.statuses() == statuses  # no new alerts while blocked
    # Writing to the bot again reactivates delivery.
    env.message("/settings")
    assert "active again" in env.telegram.texts(1001)[0]
    with env.factory() as session:
        assert session.scalar(select(NotificationChannel.status)) == "active"


def test_invalid_formatting_is_a_permanent_failure(env: NotifyEnv) -> None:
    env.subscriber(min_score=85)
    env.generate()
    env.telegram.failures = [tg_error(INVALID_FORMAT, 400, "Bad Request: can't parse entities")]
    env.deliver()
    row = env.notifications()[0]
    assert (row.status, row.status_reason, row.last_error_code) == (
        "failed",
        INVALID_FORMAT,
        INVALID_FORMAT,
    )
    env.clock.advance(hours=2)
    assert env.deliver().claimed == 0  # never retried


def test_attempts_are_bounded(pg_session_factory: sessionmaker[Session]) -> None:
    ingest(pg_session_factory, "fixture_board_a")
    ingest(pg_session_factory, "fixture_board_b")
    with pg_session_factory() as session, session.begin():
        session.execute(update(Job).values(is_synthetic=False))
    env = NotifyEnv(pg_session_factory, notify_max_attempts=2)
    env.subscriber(min_score=85)
    env.generate()
    env.telegram.failures = [tg_error(RETRYABLE, 500, "error")] * 3
    env.deliver()
    env.clock.advance(minutes=5)
    env.deliver()
    row = env.notifications()[0]
    assert (row.status, row.status_reason, row.attempt_count) == ("failed", "attempts_exhausted", 2)


def test_unlink_or_disable_between_claim_and_send_prevents_delivery(env: NotifyEnv) -> None:
    headers = env.subscriber(min_score=85)
    env.generate()
    result = delivery.DeliveryResult()
    with env.factory() as session:
        batch = delivery.claim(session, env.settings, env.clock(), "w1", 10, result)
        session.commit()
    assert len(batch) == 1
    env.client.delete("/v1/me/telegram", headers=headers)  # while the row is leased
    throttle = SendThrottle(20, 1, monotonic=env.ticks.monotonic, sleep=env.ticks.sleep)
    delivery._send_batch(
        env.factory,
        env.settings,
        env.telegram,
        batch,
        env.clock,
        "w1",
        throttle,
        lambda: 100,
        result,
    )  # type: ignore[arg-type]
    assert env.telegram.sent == []
    row = env.notifications()[0]
    assert (row.status, row.status_reason) == ("cancelled", "channel_inactive")


def test_queued_alerts_are_cancelled_when_account_or_job_state_changes(env: NotifyEnv) -> None:
    env.subscriber(min_score=79)
    env.generate()
    rows = env.notifications()
    with env.factory() as session, session.begin():
        session.execute(update(Job).where(Job.id == rows[0].job_id).values(status="closed"))
    env.client.post(
        f"/v1/admin/users/{env.user_id('ada@example.com')}/status",
        json={"status": "disabled"},
        headers={"Authorization": f"Bearer {ADMIN_TOKEN}"},
    )
    env.deliver()
    reasons = {n.job_id: n.status_reason for n in env.notifications()}
    assert set(reasons.values()) <= {"job_closed", "account_inactive"}
    assert env.statuses() == {"cancelled": len(rows)}
    assert env.telegram.sent == []


def test_worker_crash_mid_delivery_is_recovered_by_lease_expiry(env: NotifyEnv) -> None:
    env.subscriber(min_score=85)
    env.generate()
    with env.factory() as session:
        delivery.claim(session, env.settings, env.clock(), "crashed", 10, delivery.DeliveryResult())
        session.commit()  # the worker dies here, before sending or recording
    assert env.deliver(worker="w2").claimed == 0  # leased: not touched
    env.clock.advance(seconds=env.settings.notify_lease_seconds + 1)
    result = env.deliver(worker="w2")
    assert (result.recovered_leases, result.sent) == (1, 1)
    row = env.notifications()[0]
    assert (row.status, row.attempt_count) == ("sent", 2)
    with env.factory() as session:
        reasons = session.scalars(
            select(NotificationTransition.reason)
            .where(NotificationTransition.notification_id == row.id)
            .order_by(NotificationTransition.id)
        ).all()
        assert "lease_expired" in reasons


def test_database_failure_while_recording_leaves_a_recoverable_lease(env: NotifyEnv) -> None:
    env.subscriber(min_score=85)
    env.generate()
    calls = itertools.count()

    def flaky_factory() -> Session:
        # Session 1: lease recovery, 2: claim, 3: pre-send check, 4: record → fails.
        if next(calls) == 3:
            raise OperationalError("SELECT 1", {}, Exception("connection lost"))
        return env.factory()

    with pytest.raises(OperationalError):
        env.deliver(factory=flaky_factory)
    assert len(env.telegram.sent) == 1  # Telegram accepted the message
    row = env.notifications()[0]
    assert row.status == "processing"  # never marked sent without a recorded confirmation
    env.clock.advance(seconds=env.settings.notify_lease_seconds + 1)
    env.deliver()
    # At-least-once: the message is sent again (documented limitation).
    assert len(env.telegram.sent) == 2 and env.notifications()[0].status == "sent"


def test_concurrent_workers_never_claim_the_same_notification(env: NotifyEnv) -> None:
    env.subscriber()
    bob = env.subscriber("bob@example.com", tg=2002)
    assert bob
    env.generate()
    claimed: dict[str, list[UUID]] = {}
    barrier = threading.Barrier(2)

    def worker(name: str) -> None:
        with env.factory() as session:
            barrier.wait()
            batch = delivery.claim(
                session, env.settings, env.clock(), name, 8, delivery.DeliveryResult()
            )
            claimed[name] = [i for out in batch for i in out.message.notification_ids]
            session.commit()

    threads = [threading.Thread(target=worker, args=(name,)) for name in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not set(claimed["a"]) & set(claimed["b"])
    assert len(claimed["a"]) + len(claimed["b"]) == 12


def test_end_to_end_through_the_worker_task_and_http_client(env: NotifyEnv) -> None:
    env.subscriber(min_score=85)
    env.generate()
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200, json={"ok": True, "result": {"message_id": 777, "chat": {"id": 1001}}}
        )

    client = TelegramClient(TOKEN, transport=httpx.MockTransport(handler))
    ctx = TaskContext(
        session_factory=env.factory,
        settings=env.settings,
        registry=None,  # type: ignore[arg-type]
        now=env.clock,
        pipeline_factory=None,  # type: ignore[arg-type]
        worker_id="w-e2e",
        telegram_factory=lambda: client,
        monotonic=env.ticks.monotonic,
        sleep=env.ticks.sleep,
    )
    details = notifications_deliver(ctx, {})
    assert details["sent"] == 1 and len(requests) == 1
    assert requests[0].url.path.endswith("/sendMessage")
    row = env.notifications()[0]
    assert (row.status, row.provider_message_id) == ("sent", "777")


# --- history, settings and admin API --------------------------------------------------------------


def test_history_is_private_paginated_and_markable(env: NotifyEnv) -> None:
    ada = env.subscriber()
    bob = env.subscriber("bob@example.com", tg=2002)
    env.generate()
    env.deliver()
    seen: list[str] = []
    cursor = None
    while True:
        params = {"limit": 4, **({"cursor": cursor} if cursor else {})}
        page = env.client.get("/v1/me/notifications", headers=ada, params=params).json()
        seen += [item["id"] for item in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert len(seen) == len(set(seen)) == 6
    target = seen[0]
    detail = env.client.get(f"/v1/me/notifications/{target}", headers=ada).json()
    assert detail["status"] == "sent" and [t["to_status"] for t in detail["transitions"]] == [
        "pending",
        "processing",
        "sent",
    ]
    assert detail["job_title"] and detail["eligibility"]["category"] == "strong"
    # Bob cannot see or modify Ada's notification.
    assert env.client.get(f"/v1/me/notifications/{target}", headers=bob).status_code == 404
    assert env.client.post(f"/v1/me/notifications/{target}/read", headers=bob).status_code == 404
    assert {
        i["id"]
        for i in env.client.get("/v1/me/notifications", headers=bob, params={"limit": 100}).json()[
            "items"
        ]
    }.isdisjoint(seen)
    assert env.client.post(f"/v1/me/notifications/{target}/read", headers=ada).status_code == 204
    assert env.client.post(f"/v1/me/notifications/{target}/read", headers=ada).status_code == 204
    unread = env.client.get("/v1/me/notifications", headers=ada, params={"unread": True}).json()[
        "items"
    ]
    assert len(unread) == 5 and target not in {i["id"] for i in unread}
    assert (
        env.client.get("/v1/me/notifications", headers=ada, params={"cursor": "junk"}).status_code
        == 422
    )
    assert env.client.get("/v1/me/notifications").status_code == 401


def test_settings_api_defaults_validation_pause_and_disable(env: NotifyEnv) -> None:
    headers = env.user("ada@example.com")
    settings = env.client.get("/v1/me/notifications/settings", headers=headers).json()
    assert (
        settings["enabled"] is False
        and settings["min_score"] == 50
        and settings["timezone"] == "UTC"
    )
    assert set(settings["defaults"]) == {"frequency", "min_score", "timezone"}
    refused = env.alerts(headers, enabled=True)
    assert refused.status_code == 409 and refused.json()["code"] == "no_active_channel"
    for bad in (
        {"min_score": 101},
        {"timezone": "Nowhere/City"},
        {"quiet_hours_start": "22:00"},
        {"frequency": "hourly"},
        {"enabled": None},
        {"unknown": 1},
        {"quiet_hours_start": "25:00", "quiet_hours_end": "07:00"},
    ):
        assert env.alerts(headers, **bad).status_code == 422, bad
    env.link(headers)
    assert env.alerts(headers, enabled=True, min_score=60).json()["min_score"] == 60
    assert "min_score" not in env.alerts(headers, frequency="daily").json()["defaults"]
    assert env.alerts(headers, min_score=None).json()["min_score"] == 50  # back to the default
    past = env.client.post(
        "/v1/me/notifications/pause", headers=headers, json={"until": env.clock().isoformat()}
    )
    assert past.status_code == 422
    too_far = (env.clock() + timedelta(days=91)).isoformat()
    assert (
        env.client.post(
            "/v1/me/notifications/pause", headers=headers, json={"until": too_far}
        ).status_code
        == 422
    )
    until = (env.clock() + timedelta(days=2)).isoformat()
    paused = env.client.post(
        "/v1/me/notifications/pause", headers=headers, json={"until": until}
    ).json()
    assert datetime.fromisoformat(paused["paused_until"]) == env.clock() + timedelta(days=2)
    assert (
        env.client.post("/v1/me/notifications/resume", headers=headers).json()["paused_until"]
        is None
    )


def test_disabling_alerts_cancels_queued_notifications(env: NotifyEnv) -> None:
    headers = env.subscriber()
    env.generate()
    env.alerts(headers, enabled=False)
    assert env.statuses() == {"cancelled": 6}
    assert {n.status_reason for n in env.notifications()} == {"alerts_disabled"}


def test_admin_notification_endpoints(env: NotifyEnv) -> None:
    admin = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
    assert env.client.get("/v1/admin/notifications/health").status_code == 401
    env.subscriber(min_score=85)
    env.generate()
    env.telegram.failures = [tg_error(INVALID_FORMAT, 400, "Bad Request: can't parse entities")]
    env.deliver()
    health = env.client.get("/v1/admin/notifications/health", headers=admin).json()
    assert health["telegram_configured"] is True and health["by_status"] == {"failed": 1}
    assert health["failed_last_24h_by_error"] == {INVALID_FORMAT: 1}
    failed = env.client.get("/v1/admin/notifications/failed", headers=admin).json()
    assert len(failed) == 1 and failed[0]["last_error_code"] == INVALID_FORMAT
    assert "text" not in failed[0] and "address" not in failed[0]
    target = failed[0]["id"]
    retried = env.client.post(f"/v1/admin/notifications/{target}/retry", headers=admin)
    assert retried.status_code == 200 and retried.json()["status"] == "pending"
    again = env.client.post(f"/v1/admin/notifications/{target}/retry", headers=admin)
    assert again.status_code == 409
    assert env.deliver().sent == 1
    with env.factory() as session:
        reasons = session.scalars(
            select(NotificationTransition.reason)
            .where(NotificationTransition.notification_id == UUID(target))
            .order_by(NotificationTransition.id)
        ).all()
        assert "admin_retry" in reasons


def test_maintenance_prunes_bounded_logs(env: NotifyEnv) -> None:
    env.message("/help", update_id=1)
    headers = env.user("ada@example.com")
    env.link_code(headers)
    env.clock.advance(days=40)
    with env.factory() as session, session.begin():
        details = run_maintenance(session, env.settings, env.clock())
    assert details["pruned_telegram_updates"] == 1 and details["pruned_link_challenges"] == 1
    assert "by_status" in details["health"]
    with env.factory() as session:
        assert (
            session.scalar(select(func.count()).select_from(SecurityAuditEvent)) > 0
        )  # audit kept


# --- update alerts (D-033) -------------------------------------------------------------------------


def devops_subscriber(env: NotifyEnv, **settings: Any) -> tuple[dict[str, str], Notification]:
    """Ada, alerted (and delivered) for the DevOps job only."""
    headers = env.subscriber(min_score=85, **settings)
    env.generate()
    env.deliver()
    (first,) = env.notifications()
    assert first.status == "sent" and first.job_facts is not None
    env.telegram.sent.clear()
    return headers, first


def change_job(env: NotifyEnv, job_id: UUID, **values: Any) -> None:
    """An edit at the source, as ingestion records it: new content version."""
    with env.factory() as session, session.begin():
        session.execute(
            update(Job).where(Job.id == job_id).values(content_changed_at=env.clock(), **values)
        )


def rescore(env: NotifyEnv, headers: dict[str, str]) -> None:
    for profile in env.client.get("/v1/me/preferences", headers=headers).json():
        recalc(env, headers, profile["id"])


def updates(env: NotifyEnv) -> list[Notification]:
    return env.notifications(kind="job_updated")


def test_material_change_alerts_once_after_the_match_is_recalculated(env: NotifyEnv) -> None:
    headers, first = devops_subscriber(env)
    env.clock.advance(hours=1)
    change_job(env, first.job_id, closes_at=env.clock() + timedelta(days=30))
    # The stored match is for the previous content: never alert on a stale match.
    assert env.generate().created == 0 and updates(env) == []
    rescore(env, headers)
    result = env.generate()
    assert result.by_kind == {"job_updated": 1}
    (alert,) = updates(env)
    assert alert.eligibility["changes"] == ["closing date"]
    assert alert.episode_key.startswith("update:") and alert.score >= 85
    assert env.generate().created == 0  # idempotent: one in flight at most
    assert env.deliver().sent == 1
    (text,) = env.telegram.texts()
    assert "✏️ Updated job" in text and "<b>Changed:</b> closing date" in text
    with env.factory() as session:
        sent = session.get(Notification, alert.id)
        assert sent.status == "sent" and sent.job_facts["closes_at"] is not None
    history = env.client.get("/v1/me/notifications", headers=headers).json()["items"]
    assert [(i["kind"], i["changes"]) for i in history] == [
        ("job_updated", ["closing date"]),
        ("new_match", []),
    ]
    env.clock.advance(days=3)
    assert env.generate().created == 0  # nothing changed since the update was delivered


def test_cosmetic_edits_never_alert(env: NotifyEnv) -> None:
    headers, first = devops_subscriber(env)
    with env.factory() as session:
        job = session.get(Job, first.job_id)
        assert job is not None
        description = job.description or ""
        url = job.canonical_url
        skills = list(job.skills)
        location = job.location_text
    env.clock.advance(hours=1)
    change_job(
        env,
        first.job_id,
        description="  " + description.replace(" ", "  ") + "\n\n",
        canonical_url=url + ("&" if "?" in url else "?") + "utm_source=newsletter",
        skills=[s.upper() for s in reversed(skills)],
        location_text=f"  {location}  " if location else None,
    )
    rescore(env, headers)
    result = env.generate()
    assert result.created == 0 and result.unchanged_facts == 1
    assert updates(env) == []


def test_only_users_who_received_an_alert_get_updates(env: NotifyEnv) -> None:
    ada, first = devops_subscriber(env)
    # Bob is subscribed, but his alert for the job is still queued (not received).
    bob = env.subscriber("bob@example.com", tg=2002, min_score=85, frequency="daily")
    env.generate()
    with env.factory() as session:
        sre = session.scalar(select(Job.id).where(Job.title.ilike("%reliability%")))
    assert sre is not None
    env.clock.advance(hours=1)
    change_job(env, first.job_id, salary_max=Decimal("999999"), salary_currency="USD")
    change_job(env, sre, closes_at=env.clock() + timedelta(days=20))  # never alerted to Ada
    rescore(env, ada)
    rescore(env, bob)
    env.generate()
    rows = updates(env)
    assert [(n.user_id, n.job_id) for n in rows] == [(env.user_id("ada@example.com"), first.job_id)]
    assert rows[0].eligibility["changes"] == ["salary"]


def test_rows_without_a_facts_snapshot_are_not_a_baseline(env: NotifyEnv) -> None:
    headers, first = devops_subscriber(env)
    with env.factory() as session, session.begin():  # as delivered before migration 0006
        session.execute(update(Notification).values(job_facts=None))
    env.clock.advance(hours=1)
    change_job(env, first.job_id, work_mode="hybrid")
    rescore(env, headers)
    assert env.generate().created == 0


def test_cooldown_coalesces_changes_into_one_update(env: NotifyEnv) -> None:
    headers, first = devops_subscriber(env)
    env.clock.advance(hours=1)
    change_job(env, first.job_id, employment_type="contract")
    rescore(env, headers)
    env.generate()
    assert env.deliver().sent == 1
    sent_at = env.clock()
    # Two more edits within the 24-hour cooldown: nothing yet.
    env.clock.advance(hours=2)
    change_job(env, first.job_id, salary_min=Decimal("1000"), salary_currency="EUR")
    rescore(env, headers)
    assert env.generate().created == 0
    env.clock.advance(hours=3)
    change_job(env, first.job_id, city="Nairobi", country_code="KE", location_text="Nairobi")
    rescore(env, headers)
    assert env.generate().created == 0
    env.clock.value = sent_at + timedelta(hours=24, minutes=1)
    env.generate()
    pending = [n for n in updates(env) if n.status != "sent"]
    assert len(pending) == 1
    assert pending[0].eligibility["changes"] == ["salary", "location"]
    env.telegram.sent.clear()
    assert env.deliver().sent == 1
    assert "<b>Changed:</b> salary, location" in env.telegram.texts()[0]


def test_queued_update_shows_latest_changes_or_is_cancelled_when_reverted(
    env: NotifyEnv,
) -> None:
    headers, first = devops_subscriber(env)
    env.alerts(headers, quiet_hours_start="00:00", quiet_hours_end="23:59")
    with env.factory() as session:
        original = session.get(Job, first.job_id)
        assert original is not None
        original_mode = original.work_mode
    env.clock.advance(hours=1)
    change_job(env, first.job_id, work_mode="on_site" if original_mode != "on_site" else "remote")
    rescore(env, headers)
    env.generate()
    (queued,) = updates(env)
    assert queued.status == "scheduled"  # quiet hours
    # A later edit while queued: no second alert, the queued one is refreshed.
    env.clock.advance(minutes=10)
    change_job(env, first.job_id, employment_type="part_time")
    rescore(env, headers)
    assert env.generate().created == 0
    env.alerts(headers, quiet_hours_start=None, quiet_hours_end=None)
    env.clock.advance(minutes=5)
    assert env.deliver().sent == 1
    assert "<b>Changed:</b> work arrangement, employment type" in env.telegram.texts()[0]
    # Reverting everything before the next update is delivered cancels it.
    env.clock.advance(hours=25)
    change_job(env, first.job_id, closes_at=env.clock() + timedelta(days=9))
    rescore(env, headers)
    env.generate()
    assert len([n for n in updates(env) if n.status == "pending"]) == 1
    change_job(env, first.job_id, closes_at=None)  # back to what was delivered
    rescore(env, headers)
    env.telegram.sent.clear()
    result = env.deliver()
    assert result.sent == 0 and result.cancelled == 1
    reverted = [n for n in updates(env) if n.status == "cancelled"]
    assert len(reverted) == 1 and reverted[0].status_reason == "change_reverted"


def test_update_waits_for_a_current_match_and_respects_thresholds(env: NotifyEnv) -> None:
    headers, first = devops_subscriber(env)
    env.clock.advance(hours=1)
    change_job(env, first.job_id, closes_at=env.clock() + timedelta(days=40))
    rescore(env, headers)
    env.generate()
    # Another edit after generation, not yet re-scored: the alert waits.
    env.clock.advance(minutes=1)
    change_job(env, first.job_id, closes_at=env.clock() + timedelta(days=41))
    result = env.deliver()
    assert result.sent == 0 and result.rescheduled == 1
    (waiting,) = updates(env)
    assert waiting.status_reason == "awaiting_rescore"
    assert waiting.scheduled_at == env.clock() + timedelta(minutes=15)
    rescore(env, headers)
    env.clock.advance(minutes=15)
    assert env.deliver().sent == 1
    # A later update below the user's (raised) threshold is cancelled at claim.
    env.clock.advance(hours=25)
    change_job(env, first.job_id, closes_at=env.clock() + timedelta(days=50))
    rescore(env, headers)
    env.generate()
    profile = env.client.get("/v1/me/preferences", headers=headers).json()[0]
    with env.factory() as session, session.begin():
        session.execute(
            update(PreferenceProfile)
            .where(PreferenceProfile.id == UUID(profile["id"]))
            .values(notifications={"include_in_alerts": True, "min_score": 99})
        )
    result = env.deliver()
    assert result.sent == 0 and result.cancelled == 1
    cancelled = [n for n in updates(env) if n.status == "cancelled"]
    assert len(cancelled) == 1 and cancelled[0].status_reason == "no_longer_matching"


def test_concurrent_generation_creates_one_update(env: NotifyEnv) -> None:
    headers, first = devops_subscriber(env)
    env.clock.advance(hours=1)
    change_job(env, first.job_id, employment_type="contract")
    rescore(env, headers)
    now = env.clock()
    holder = env.factory()
    users = _eligible_users(holder, now, None, 100)
    held = generate_batch(holder, env.settings, users, now, 100)
    assert held.created == 1  # not committed yet
    outcome: dict[str, Any] = {}

    def other() -> None:
        outcome["result"] = generate(env.factory, env.settings, now + timedelta(seconds=1))

    thread = threading.Thread(target=other)
    thread.start()
    thread.join(timeout=1.0)
    assert thread.is_alive()  # blocked on the in-flight-update index
    holder.commit()
    holder.close()
    thread.join(timeout=30)
    assert outcome["result"].created == 0
    assert len(updates(env)) == 1


def test_alerts_are_opt_in_and_linking_does_not_enable_them(env: NotifyEnv) -> None:
    headers = env.user("ada@example.com")
    env.link(headers)
    assert "Job alerts are off" in env.telegram.texts()[-1]
    settings = env.client.get("/v1/me/notifications/settings", headers=headers).json()
    assert settings["enabled"] is False
    assert (settings["frequency"], settings["min_score"]) == ("immediate", 50)
    assert "max_per_day" not in settings
    assert settings["timezone"] == "UTC" and settings["quiet_hours_start"] is None
    profile = create_profile(env, headers, BROAD)
    recalc(env, headers, profile["id"])
    assert env.generate().created == 0


def test_starting_the_bot_never_turns_alerts_on(env: NotifyEnv) -> None:
    def enabled() -> list[bool]:
        with env.factory() as session:
            return list(session.scalars(select(UserNotificationSettings.enabled)))

    env.message("/start", tg=77)  # a new account created from the bot
    assert "Job alerts are off" in env.telegram.texts()[-1]
    # Nor does using it, opening the panel or changing another setting.
    for text_ in ("/start", "/settings", "/alerts", "/minscore 60", "/pause 1d", "/resume"):
        env.message(text_, tg=77)
        assert True not in enabled()
    env.message("/alerts on", tg=77)
    assert enabled() == [True]
    env.message("/alerts off", tg=77)
    env.message("/start", tg=77)
    assert enabled() == [False]


# --- no backlog (D-089) ------------------------------------------------------------------


def _found(env: NotifyEnv, when: datetime, *job_ids: UUID) -> None:
    """Pretend SCREED first found these jobs (or all of them) at ``when``."""
    with env.factory() as session, session.begin():
        statement = update(Job).values(first_seen_at=when)
        session.execute(statement.where(Job.id.in_(job_ids)) if job_ids else statement)


def _by_score(env: NotifyEnv) -> list[UUID]:
    with env.factory() as session:
        rows = session.execute(select(JobMatch.job_id, JobMatch.score)).all()
    best = sorted((r for r in rows if r.score >= 50), key=lambda r: -r.score)
    assert len(best) >= 2
    return [r.job_id for r in best]


def _with_matches(env: NotifyEnv, **alert_settings: Any) -> tuple[dict[str, str], str]:
    """A connected user with current matches found an hour ago, alerts off."""
    headers = env.user("ada@example.com")
    profile = create_profile(env, headers, BROAD)
    recalc(env, headers, profile["id"])
    _found(env, env.clock() - timedelta(hours=1))
    env.link(headers)
    return headers, profile["id"]


def test_turning_alerts_on_sends_no_backlog_only_jobs_found_afterwards(env: NotifyEnv) -> None:
    headers, profile_id = _with_matches(env)
    env.message("/alerts on")
    assert "Jobs found from now on that match you 50% or better" in env.telegram.texts()[-1]
    assert "stay in the app" in env.telegram.texts()[-1]
    env.telegram.sent.clear()
    assert env.generate().created == 0
    # Not on a later run, a recalculation or a repeated opt-in either.
    env.clock.advance(minutes=5)
    recalc(env, headers, profile_id)
    env.message("/alerts on")
    env.telegram.sent.clear()
    assert env.generate().created == 0
    # A job found from now on is sent.
    job_id = _by_score(env)[0]
    _found(env, env.clock(), job_id)
    assert env.generate().created == 1
    env.deliver()
    assert len(env.telegram.texts(1001)) == 1
    assert [n.job_id for n in env.notifications(status="sent")] == [job_id]


def test_turning_alerts_on_again_starts_from_that_moment(env: NotifyEnv) -> None:
    headers, _ = _with_matches(env)
    env.alerts(headers, enabled=True)
    env.alerts(headers, enabled=False)
    env.clock.advance(minutes=30)
    _found(env, env.clock())  # found while alerts were off
    env.clock.advance(minutes=30)
    env.alerts(headers, enabled=True)
    assert env.generate().created == 0
    # Saving other settings while on is not a new activation: nothing is lost.
    env.clock.advance(minutes=5)
    job_id = _by_score(env)[0]
    _found(env, env.clock(), job_id)
    env.clock.advance(minutes=5)
    env.alerts(headers, enabled=True, min_score=50)
    assert env.generate().created == 1


@pytest.mark.parametrize("route", ["pause ends", "lower minimum", "edited profile", "late switch"])
def test_nothing_releases_jobs_found_more_than_a_day_ago(env: NotifyEnv, route: str) -> None:
    headers = env.subscriber(min_score=100 if route == "lower minimum" else 50)
    profile_id = env.client.get("/v1/me/preferences", headers=headers).json()[0]["id"]

    def edit(**notifications: Any) -> None:
        changed = env.client.put(
            f"/v1/me/preferences/{profile_id}",
            headers=headers,
            json={"name": "Search", "criteria": BROAD, "notifications": notifications},
        )
        assert changed.status_code == 200, changed.text

    if route == "pause ends":
        env.message("/pause 3d")
    if route == "edited profile":
        edit(include_in_alerts=False)
    if route != "late switch":  # there, no worker run happens until delivery is switched on
        assert env.generate().created == 0
    old, recent = _by_score(env)[:2]
    env.clock.advance(days=3, minutes=1)
    _found(env, env.clock() - timedelta(hours=25))
    _found(env, env.clock() - timedelta(hours=23), recent)
    if route == "lower minimum":
        env.alerts(headers, min_score=50)
    if route == "edited profile":
        edit(include_in_alerts=True)
    recalc(env, headers, profile_id)
    env.generate()
    sent = {n.job_id for n in env.notifications()}
    assert sent == {recent} and old not in sent


def test_alerts_are_edited_with_buttons_in_the_chat(env: NotifyEnv) -> None:
    env.message("/start", tg=77)
    env.callback("alerts:on", tg=77)

    def offered(markup: dict[str, Any]) -> dict[str, str]:
        return {
            b["callback_data"]: b["text"]
            for row in markup["inline_keyboard"]
            for b in row
            if "callback_data" in b
        }

    def saved() -> UserNotificationSettings:
        with env.factory() as session:
            return session.scalar(select(UserNotificationSettings))

    env.message("/alerts", tg=77)
    panel = env.telegram.sent[-1]
    assert "<b>Minimum score</b>: 50" in panel["text"]
    assert offered(panel["reply_markup"])["alerts:min:50"].startswith("✓")
    assert "start=alerts" in str(panel["reply_markup"])
    count = len(env.telegram.sent)

    env.callback("alerts:min:70", tg=77)
    edit = env.telegram.edits[-1]
    assert (edit["message_id"], saved().min_score) == (5, 70)
    assert "<b>Minimum score</b>: 70" in edit["text"]
    assert offered(edit["reply_markup"])["alerts:min:70"].startswith("✓")
    env.callback("alerts:freq:daily", tg=77)
    assert saved().frequency == "daily"
    env.callback("alerts:quiet:on", tg=77)
    assert (saved().quiet_hours_start, saved().quiet_hours_end) == ("22:00", "07:00")
    env.callback("alerts:quiet:off", tg=77)
    assert saved().quiet_hours_start is None
    env.callback("alerts:pause:7", tg=77)
    assert saved().paused_until == env.clock() + timedelta(days=7)
    assert "alerts:resume" in offered(env.telegram.edits[-1]["reply_markup"])
    env.callback("alerts:resume", tg=77)
    assert saved().paused_until is None
    env.callback("alerts:off", tg=77)
    assert saved().enabled is False
    assert set(offered(env.telegram.edits[-1]["reply_markup"])) == {"alerts:on"}
    env.callback("alerts:on", tg=77)
    assert saved().enabled is True
    assert len(env.telegram.sent) == count  # the panel is updated in place

    # Only the offered choices are accepted, whatever a client sends.
    before = saved().version
    for bad in ("min:101", "min:x", "freq:hourly", "pause:9999", "quiet:maybe", "", "nope"):
        env.callback(f"alerts:{bad}", tg=77)
    assert saved().version == before


def test_every_alert_message_can_open_the_settings(env: NotifyEnv) -> None:
    env.subscriber(min_score=0)
    env.generate()
    env.deliver()
    [digest] = env.telegram.sent
    assert "alerts:open" in str(digest["reply_markup"])
    assert "/miniapp?start=matches" in str(digest["reply_markup"])
    env.callback("alerts:open")
    assert "alerts:min:60" in str(env.telegram.sent[-1]["reply_markup"])


def test_users_can_change_every_alert_default(env: NotifyEnv) -> None:
    headers = env.user("ada@example.com")
    env.link(headers)
    # Users can change every default.
    changed = env.alerts(
        headers,
        enabled=True,
        frequency="weekly",
        min_score=70,
        timezone="Africa/Lagos",
        quiet_hours_start="22:00",
        quiet_hours_end="07:00",
    ).json()
    assert (changed["frequency"], changed["min_score"]) == ("weekly", 70)
    assert changed["timezone"] == "Africa/Lagos" and changed["quiet_hours_start"] == "22:00"


def test_export_includes_alert_settings_channels_and_history(env: NotifyEnv) -> None:
    """Regression (Batch 7): the account export predates Batch 4 and left out
    notification data."""
    headers = env.subscriber(min_score=60)
    env.generate()
    env.deliver()
    export = env.client.get("/v1/me/export", headers=headers).json()
    assert export["notification_settings"]["enabled"] is True
    assert export["notification_settings"]["min_score"] == 60
    [channel] = export["notification_channels"]
    assert (channel["channel"], channel["address"], channel["status"]) == (
        "telegram",
        "1001",
        "active",
    )
    assert export["notifications"] and {n["status"] for n in export["notifications"]} == {"sent"}
    text = str(export)
    for internal in ("lease_owner", "provider_message_id", "last_error", "episode_key"):
        assert internal not in text


def test_bot_discovery_works_inside_telegram(env: NotifyEnv) -> None:
    """Search, results with actions, and the menu work in the chat itself;
    links into the Mini App are offered alongside, not instead."""
    env.message("/start")
    start_markup = str(env.telegram.sent[-1]["reply_markup"])
    assert "web_app" in start_markup and "/miniapp?start=home" in start_markup
    assert "menu:jobs" in start_markup and "menu:saved" in start_markup

    env.message("/menu")
    assert "menu:applications" in str(env.telegram.sent[-1]["reply_markup"])

    env.message("/jobs")
    assert "Type what you are looking for" in env.telegram.texts()[-1]

    env.message("/jobs data analyst")
    reply = env.telegram.texts()[-1]
    assert "Data Analyst" in reply and "Senior Backend Engineer" not in reply
    assert "job:" in str(env.telegram.sent[-1]["reply_markup"])  # numbered result buttons

    env.message("/search designer")
    assert "Product Designer" in env.telegram.texts()[-1]

    env.message("backend engineer")  # plain text is a search
    assert "Senior Backend Engineer" in env.telegram.texts()[-1]

    env.message("zzqx nonexistent role")
    assert "No open jobs match" in env.telegram.texts()[-1]

    env.message("backend engineer")
    first = env.telegram.sent[-1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
    env.callback(first)  # job details in the chat
    assert "Senior Backend Engineer" in env.telegram.texts()[-1]
    save = next(
        b["callback_data"]
        for row in env.telegram.sent[-1]["reply_markup"]["inline_keyboard"]
        for b in row
        if b.get("callback_data", "").startswith("save:")
    )
    env.callback(save)
    env.message("/saved")
    assert "Senior Backend Engineer" in env.telegram.texts()[-1]

    env.callback("menu:jobs")
    assert "Type what you are looking for" in env.telegram.texts()[-1]

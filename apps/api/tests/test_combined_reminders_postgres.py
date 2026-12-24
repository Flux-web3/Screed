"""Several reminders in one Telegram message, and sending one again by hand, under the
delivery rules of D-097: each reminder keeps a state of its own, a lost answer is
repeated once and says so, and nobody gets a reminder they did not ask for."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from test_applications_postgres import APPS, iso
from test_delivery_safety_postgres import catalogue
from test_notifications_postgres import BLOCKED, RETRYABLE, tg_error
from test_reminder_hardening_postgres import REPEAT, HardEnv, env

from screed_api.applications import reminders
from screed_api.telegram.client import UNKNOWN_OUTCOME

pytestmark = pytest.mark.postgres
__all__ = ["catalogue", "env"]


def day(env: HardEnv, ahead: int) -> str:
    return (env.clock() + timedelta(days=ahead)).date().isoformat()


def corps(message: str) -> list[str]:
    """The companies in a message, in order."""
    return [part.split("\n")[0] for part in message.split(" · Corp")[1:]]


def by_note(env: HardEnv) -> dict[str | None, tuple[str, str | None]]:
    return {r.note: (r.status, r.status_reason) for r in env.reminder_rows()}


def queue(env: HardEnv, headers: dict[str, str], count: int) -> list[str]:
    return [
        env.manual(headers, f"Corp{n}", next_follow_up_at=iso(env.clock()), follow_up_note=f"n{n}")[
            "id"
        ]
        for n in range(count)
    ]


def test_what_changes_after_the_claim_leaves_the_message_alone(env: HardEnv) -> None:
    """One reminder is moved, one application archived and one closed while a worker
    holds all of them: the message goes out with the others only."""
    ada = env.linked_user()
    apps = queue(env, ada, 5)
    held = env.claimed()
    assert [len(out.reminder_ids) for out in held] == [5]
    env.patch(ada, apps[0], next_follow_up_at=iso(env.clock() + timedelta(days=2)))
    assert env.client.post(f"{APPS}/{apps[1]}/archive", headers=ada).status_code == 200
    env.sql("UPDATE applications SET status = 'rejected' WHERE id = :id", id=apps[2])
    result = env.send(held)
    assert (result.sent, result.messages, result.lost_leases, result.cancelled) == (2, 1, 2, 1)
    [message] = env.telegram.texts()
    assert sorted(corps(message)) == ["3", "4"] and message.startswith("<b>2 reminders</b>")
    assert env.run_reminders().claimed == 0


def test_a_lost_answer_repeats_each_reminder_of_the_message_once(env: HardEnv) -> None:
    ada = env.linked_user()
    queue(env, ada, 3)
    env.telegram.script = ["lost", "lost", "lost"]
    assert env.run_reminders().unknown == 1
    env.clock.advance(minutes=1)
    env.manual(ada, "Corp9", next_follow_up_at=iso(env.clock()), follow_up_note="n9")
    env.clock.advance(minutes=30)
    env.run_reminders()  # the repeat, together with a new one
    second = env.telegram.texts()[1]
    assert sorted(corps(second)) == ["0", "1", "2", "9"]
    assert second.count(REPEAT) == 3 and REPEAT not in second.split("Corp9")[1].split("\n\n")[0]
    env.clock.advance(hours=1)
    env.run_reminders()  # only the new one still has its repeat
    third = env.telegram.texts()[2]
    assert corps(third) == ["9"] and REPEAT in third
    for _ in range(3):
        env.clock.advance(hours=1)
        env.run_reminders()
    assert len(env.telegram.texts()) == 3
    assert set(by_note(env).values()) == {("failed", UNKNOWN_OUTCOME)}


def test_a_worker_that_dies_while_sending_leaves_all_of_it_unknown(env: HardEnv) -> None:
    ada = env.linked_user()
    queue(env, ada, 2)
    [out] = env.claimed()
    with env.factory() as session, session.begin():
        sending = reminders.begin_send(
            session, env.settings, out, "w0", env.clock(), reminders.ReminderResult()
        )
    assert sending is not None and len(sending.reminder_ids) == 2
    env.lease_runs_out()
    assert env.run_reminders(worker="w1").sent == 2
    [message] = env.telegram.texts()
    assert message.count(REPEAT) == 2
    env.lease_runs_out()
    assert env.run_reminders(worker="w2").claimed == 0


def test_what_does_not_fit_goes_out_next_and_is_not_taken_for_sent(
    env: HardEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both may be repeats. The first message says nothing about the second."""
    ada = env.linked_user()
    queue(env, ada, 2)
    env.telegram.script = ["lost"]
    env.run_reminders()
    monkeypatch.setattr(reminders, "MAX_MESSAGE", 100)
    env.clock.advance(hours=1)
    held = env.claimed()
    result = env.send(held)
    assert (result.sent, result.messages, result.released) == (1, 1, 1)
    assert sorted(s for s, _ in env.states()) == ["pending", "sent"]
    assert env.run_reminders().sent == 1
    assert sorted(corps("".join(env.telegram.texts()[1:]))) == ["0", "1"]
    assert all(REPEAT in text for text in env.telegram.texts()[1:])


@pytest.mark.parametrize("answer", ["ok", "lost"])
def test_sending_again_by_hand_keeps_the_record_and_the_limit(env: HardEnv, answer: str) -> None:
    """The user may ask again after an unknown outcome. Each time it is one message that
    says it may be a repeat, and another lost answer ends it at once."""
    ada = env.linked_user()
    [app] = queue(env, ada, 1)
    env.telegram.script = ["lost", "lost"]
    for _ in range(3):
        env.run_reminders()
        env.clock.advance(hours=1)
    [row] = env.reminder_rows()
    assert (row.status, row.status_reason, len(env.telegram.texts())) == (
        "failed",
        UNKNOWN_OUTCOME,
        2,
    )
    url = f"{APPS}/{app}/reminders/{row.id}/retry"
    env.telegram.script = [answer] * 9
    for _ in range(2):  # a second tap changes nothing
        assert env.client.post(url, headers=ada).status_code == 200
    for _ in range(3):
        env.run_reminders()
        env.clock.advance(hours=1)
    assert len(env.telegram.texts()) == 3 and REPEAT in env.telegram.texts()[2]
    expected = ("sent", "delivered") if answer == "ok" else ("failed", UNKNOWN_OUTCOME)
    assert env.states() == [expected]
    if answer == "ok":
        assert env.client.post(url, headers=ada).json()["code"] == "reminder_not_failed"


def test_sending_again_by_hand_has_limited_attempts_and_needs_consent(env: HardEnv) -> None:
    ada = env.linked_user()
    [app] = queue(env, ada, 1)
    limit = env.settings.notify_max_attempts

    def exhaust() -> None:
        env.telegram.script = [tg_error(RETRYABLE, 0, "ConnectError")] * 50
        for _ in range(limit + 3):
            env.run_reminders()
            env.clock.advance(hours=3)

    exhaust()
    [row] = env.reminder_rows()
    assert (row.status, row.attempt_count) == ("failed", limit)
    url = f"{APPS}/{app}/reminders/{row.id}/retry"
    env.alerts(ada, reminders_enabled=False)
    refused = env.client.post(url, headers=ada)
    assert (refused.status_code, refused.json()["code"]) == (409, "reminders_disabled")
    assert env.states() == [("failed", "attempts_exhausted")]
    env.alerts(ada, reminders_enabled=True)
    assert env.client.post(url, headers=ada).status_code == 200
    exhaust()
    [row] = env.reminder_rows()
    assert (row.status, row.attempt_count, env.telegram.texts()) == ("failed", limit, [])


def test_blocked_telegram_fails_or_stops_all_and_brings_all_back(env: HardEnv) -> None:
    ada = env.linked_user()
    queue(env, ada, 3)
    env.telegram.script = [tg_error(BLOCKED, 403, "Forbidden: bot was blocked by the user")]
    assert env.run_reminders().failed == 3
    env.message("/start")
    env.telegram.sent.clear()
    result = env.run_reminders()
    assert (result.restored, result.sent, result.messages) == (3, 3, 1)


OTHER_KINDS = ("preparation", "interview", "deadline", "offer")


def _with_every_kind(env: HardEnv, headers: dict[str, str]) -> dict[str, str]:
    planned = env.manual(headers, "Corp1")["id"]
    env.interview(headers, planned, days=5)
    unsent = env.manual(headers, "Corp2", status="preparing", deadline_on=day(env, 5))["id"]
    offered = env.manual(headers, "Corp3")["id"]
    body = {"respond_by": day(env, 5)}
    assert env.client.put(f"{APPS}/{offered}/offer", headers=headers, json=body).status_code == 200
    return {"interview": planned, "deadline": unsent, "offer": offered}


@pytest.mark.parametrize("alerts", [False, True], ids=["nothing chosen", "job alerts only"])
def test_no_kind_of_reminder_goes_out_without_the_users_choice(env: HardEnv, alerts: bool) -> None:
    ada = env.linked_user(reminders=False)
    if alerts:
        env.alerts(ada, enabled=True)
    _with_every_kind(env, ada)
    assert {r.kind for r in env.reminder_rows()} == set(OTHER_KINDS)
    for _ in range(10):
        env.clock.advance(hours=12)
        assert env.run_reminders().sent == 0
    assert env.telegram.texts() == []


def test_every_kind_is_sent_once_whatever_is_edited(env: HardEnv) -> None:
    ada = env.linked_user()
    apps = _with_every_kind(env, ada)
    env.telegram.sent.clear()
    for n in range(16):
        env.clock.advance(hours=8)
        env.run_reminders(worker=f"w{n}")
        for app in apps.values():
            env.client.patch(f"{APPS}/{app}", headers=ada, json={"notes": f"edit {n}"})
            env.client.post(f"{APPS}/{app}/archive", headers=ada)
            env.client.post(f"{APPS}/{app}/restore", headers=ada)
        env.toggle(ada)
    texts = "".join(env.telegram.texts())
    for heading in ("Prepare for your", "Interview reminder", "Last day to apply", "Answer the"):
        assert texts.count(heading) == 1, heading


def test_a_last_day_that_moves_by_a_day_is_reminded_again(env: HardEnv) -> None:
    """Also when the first reminder was made late, on the last day itself."""
    ada = env.linked_user()
    app = env.manual(ada, "Corp1", status="preparing", deadline_on=day(env, 0))["id"]
    env.clock.value = max(env.clock(), datetime.fromisoformat(f"{day(env, 0)}T10:00:00+00:00"))
    assert env.run_reminders().sent == 1
    env.clock.advance(minutes=5)
    env.patch(ada, app, notes="x")
    assert env.run_reminders().sent == 0
    env.patch(ada, app, deadline_on=day(env, 1))
    assert env.run_reminders().sent == 1 and REPEAT not in env.telegram.texts()[-1]
    env.patch(ada, app, notes="y")
    env.clock.advance(hours=1)
    assert env.run_reminders().sent == 0


def test_buttons_of_one_and_of_several(env: HardEnv) -> None:
    ada = env.linked_user()
    [first] = queue(env, ada, 1)
    env.run_reminders()
    env.clock.advance(minutes=1)
    for company in ("Corp8", "Corp9"):
        env.manual(ada, company, next_follow_up_at=iso(env.clock()))
    env.run_reminders()

    def data(message: dict[str, Any]) -> list[str]:
        rows = message["reply_markup"]["inline_keyboard"]
        return [b["callback_data"] for row in rows for b in row if "callback_data" in b]

    one, several = env.telegram.sent
    assert data(one) == [f"fusent:{first}", f"fuin3:{first}"]
    assert len(data(several)) == 2 and all(d.startswith("app:") for d in data(several))

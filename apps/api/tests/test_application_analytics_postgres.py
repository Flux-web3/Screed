"""Personal analytics are worked out from the history as it now reads: offers that ended,
mistaken stages, corrected dates, time in each stage, sources, channels, follow-ups.
All data is synthetic; Telegram is a fake.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from test_applications_postgres import APPS, AppEnv, env, iso

pytestmark = pytest.mark.postgres
__all__ = ["env"]

Headers = dict[str, str]


@pytest.fixture
def ada(env: AppEnv) -> Headers:
    return env.user("ada@example.com")


def ago(env: AppEnv, days: float) -> str:
    return iso(env.clock() - timedelta(days=days))


def sent(env: AppEnv, who: Headers, name: str, days: int, **more: Any) -> str:
    """An application sent ``days`` ago."""
    day = (env.clock() - timedelta(days=days)).date().isoformat()
    body = {"company_name": name, "job_title": "Engineer", "applied_on": day} | more
    made = env.create(who, **body)
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


def move(env: AppEnv, who: Headers, app: str, status: str, days: float | None = None) -> None:
    body = {"status": status} | ({"occurred_at": ago(env, days)} if days is not None else {})
    done = env.patch(who, app, **body)
    assert done.status_code == 200, done.text


def read(env: AppEnv, who: Headers, **params: str) -> dict[str, Any]:
    response = env.client.get(f"{APPS}/analytics", headers=who, params=params)
    assert response.status_code == 200, response.text
    return dict(response.json())


def stage(data: dict[str, Any], name: str) -> dict[str, Any]:
    return next(s for s in data["time_in_stage"] if s["stage"] == name)


def test_an_offer_still_counts_after_it_ended(env: AppEnv, ada: Headers) -> None:
    ids = [sent(env, ada, f"Company {n}", 30) for n in range(5)]
    for app, ending in ((ids[0], "rejected"), (ids[1], "withdrawn")):
        move(env, ada, app, "offer", 10)
        move(env, ada, app, ending, 5)
    # An offer noted in the history alone is one as well, until the user takes it back.
    logged = env.client.post(
        f"{APPS}/{ids[2]}/activity", headers=ada, json={"kind": "offer_received"}
    )
    assert logged.status_code in (200, 201), logged.text
    assert read(env, ada)["offer_rate"]["numerator"] == 3
    entry = next(
        e
        for e in env.client.get(f"{APPS}/{ids[2]}", headers=ada).json()["events"]
        if e["kind"] == "offer_received"
    )
    fixed = env.client.post(
        f"{APPS}/{ids[2]}/events/{entry['id']}/correct", headers=ada, json={"retracted": True}
    )
    assert fixed.status_code in (200, 201), fixed.text
    data = read(env, ada)
    assert (data["offer_rate"]["numerator"], data["interview_rate"]["numerator"]) == (2, 2)


def test_a_stage_taken_back_does_not_count(env: AppEnv, ada: Headers) -> None:
    ids = [sent(env, ada, f"Company {n}", 30) for n in range(5)]
    move(env, ada, ids[0], "interview")
    move(env, ada, ids[0], "applied")
    move(env, ada, ids[1], "interview", 12)
    move(env, ada, ids[1], "offer")
    move(env, ada, ids[1], "interview")
    move(env, ada, ids[2], "rejected")
    move(env, ada, ids[2], "applied")
    data = read(env, ada)
    assert data["interview_rate"]["numerator"] == 1
    assert data["offer_rate"]["numerator"] == 0
    assert data["response_rate"]["numerator"] == 1
    # The application itself says the same.
    back = env.client.get(f"{APPS}/{ids[0]}", headers=ada).json()
    assert (back["status"], back["first_response_at"]) == ("applied", None)
    # It has been waiting since it was sent, not since the mistake was put right.
    assert stage(data, "applied")["longest_now_days"] == 30
    # A real answer afterwards is recorded again.
    move(env, ada, ids[0], "rejected", 3)
    assert read(env, ada)["responses_measured"] == 2


def test_an_answer_of_unknown_date_is_not_measured(env: AppEnv, ada: Headers) -> None:
    """Adding an application that was rejected long ago is not an answer received today."""
    for n in range(3):
        sent(env, ada, f"Old {n}", 60, status="rejected")
    data = read(env, ada)
    assert data["response_rate"]["numerator"] == 3
    assert (data["responses_measured"], data["average_days_to_response"]) == (0, None)
    assert stage(data, "applied")["measured"] == 0


def test_time_in_stage_uses_corrected_dates(env: AppEnv, ada: Headers) -> None:
    ids = [sent(env, ada, f"Company {n}", 30) for n in range(4)]
    for app, days in zip(ids, (26, 24, 10), strict=False):
        move(env, ada, app, "interview", days)
    applied = stage(read(env, ada), "applied")
    assert (applied["measured"], applied["there_now"]) == (3, 1)
    assert applied["median_days"] == pytest.approx(6, abs=0.6)
    detail = env.client.get(f"{APPS}/{ids[1]}", headers=ada).json()
    wrong = next(e for e in detail["events"] if e["kind"] == "status_changed")
    fixed = env.client.post(
        f"{APPS}/{ids[1]}/events/{wrong['id']}/correct",
        headers=ada,
        json={"occurred_at": ago(env, 12)},
    )
    assert fixed.status_code in (200, 201), fixed.text
    data = read(env, ada)
    assert stage(data, "applied")["median_days"] == pytest.approx(18, abs=0.6)
    interview = stage(data, "interview")
    # Two finished stays would be too few; none has finished here.
    assert (interview["measured"], interview["median_days"]) == (0, None)
    assert (interview["there_now"], interview["longest_now_days"]) == (3, 26)
    archived = env.client.post(f"{APPS}/{ids[0]}/archive", headers=ada)
    assert archived.status_code == 200, archived.text
    assert stage(read(env, ada), "interview")["there_now"] == 2


def test_results_by_source_and_channel(env: AppEnv, ada: Headers) -> None:
    for n in range(5):
        app = sent(
            env,
            ada,
            f"L{n}",
            30,
            source="LinkedIn" if n else " linkedin ",
            submission_channel="email",
        )
        if n < 2:
            move(env, ada, app, "interview", 20)
    sent(env, ada, "Friend", 30, source="A friend", submission_channel="referral")
    sent(env, ada, "Unknown", 30)
    data = read(env, ada)
    first = data["by_source"][0]
    assert (first["name"], first["total"]) == ("LinkedIn", 5)
    assert first["interview_rate"]["value"] == 0.4
    friend = next(s for s in data["by_source"] if s["name"] == "A friend")
    assert friend["interview_rate"]["value"] is None  # one application proves nothing
    assert {s["name"]: s["total"] for s in data["by_source"]} == {
        "LinkedIn": 5,
        "A friend": 1,
        None: 1,
    }
    assert [(c["name"], c["total"]) for c in data["by_channel"]] == [
        ("email", 5),
        (None, 1),
        ("referral", 1),
    ]
    for n in range(10):
        sent(env, ada, f"S{n}", 30, source=f"Site {n}")
    data = read(env, ada)
    assert len(data["by_source"]) == 8
    assert sum(s["total"] for s in data["by_source"]) + data["other_sources"] == data["total"] == 17


def test_follow_ups_and_what_came_after(env: AppEnv, ada: Headers) -> None:
    def followed_up(app: str, days: float) -> None:
        response = env.client.post(
            f"{APPS}/{app}/follow-up",
            headers=ada,
            json={"outcome": "sent", "sent_at": ago(env, days), "unplanned": True},
        )
        assert response.status_code == 200, response.text

    answered, silent, recent, late, gone = (sent(env, ada, c, 40) for c in "ABCDE")
    followed_up(answered, 30)
    move(env, ada, answered, "interview", 25)
    followed_up(silent, 30)
    followed_up(recent, 3)  # too early to say
    move(env, ada, late, "interview", 30)
    followed_up(late, 20)  # after the answer: not what this measures
    followed_up(gone, 30)
    move(env, ada, gone, "withdrawn", 20)
    result = read(env, ada)["follow_ups"]
    assert result["applications"] == 4
    assert (result["answered"]["numerator"], result["answered"]["denominator"]) == (1, 2)
    assert result["answered"]["value"] is None


def test_counts_are_not_cut_off_and_belong_to_one_user(env: AppEnv, ada: Headers) -> None:
    due = iso(env.clock() + timedelta(days=2))
    for n in range(23):
        sent(env, ada, f"Company {n}", 5, next_follow_up_at=due)
    far = sent(env, ada, "Far", 5)
    booked = env.client.post(
        f"{APPS}/{far}/interviews",
        headers=ada,
        json={"scheduled_at": iso(env.clock() + timedelta(days=45))},
    )
    assert booked.status_code == 201, booked.text
    data = read(env, ada)
    assert (data["outstanding_follow_ups"], data["upcoming_interviews"]) == (23, 1)
    bob = read(env, env.user("bob@example.com"))
    assert (bob["total"], bob["by_source"], bob["outstanding_follow_ups"]) == (0, [], 0)


def test_days_are_the_users_own(env: AppEnv, ada: Headers) -> None:
    """20:00 UTC is the next day in Kiritimati: applied and answered on the same day."""
    changed = env.client.patch(
        "/v1/me/notifications/settings", headers=ada, json={"timezone": "Pacific/Kiritimati"}
    )
    assert changed.status_code == 200, changed.text
    env.clock.now = env.clock().replace(hour=20)
    for n in range(3):
        app = env.manual(ada, f"Company {n}", "Engineer")
        move(env, ada, app["id"], "rejected")
    data = read(env, ada)
    assert (data["responses_measured"], data["average_days_to_response"]) == (3, 0)

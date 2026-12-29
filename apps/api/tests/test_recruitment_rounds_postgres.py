"""One recruitment round brings one alert per user, and a withdrawn one brings none (D-175)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select
from test_accounts_postgres import PASSWORD
from test_hidden_jobs_postgres import by_external, change
from test_job_freshness_postgres import ADMIN, DAY, dated, new_round, record
from test_matching_postgres import recalc, recommendations
from test_notifications_postgres import NotifyEnv, tg_error
from test_notifications_postgres import env as notify_env
from test_saved_searches_postgres import backdate, linked_user
from test_search_api_postgres import ingest

from screed_api.catalogue import freshness
from screed_api.catalogue.duplicates import merge_jobs
from screed_api.models import Job, JobSource, Notification
from screed_api.telegram.client import RETRYABLE

pytestmark = pytest.mark.postgres
env = pytest.fixture(name="env")(notify_env.__wrapped__)
Headers = dict[str, str]


def withdraw(env: NotifyEnv, answer: Any) -> None:
    url = f"/v1/admin/recruitment-evidence/{answer.json()['id']}/withdraw"
    body = {"operator": "ada", "reason": "Recorded wrongly"}
    assert env.client.post(url, headers=ADMIN, json=body).status_code == 200


def round_(env: NotifyEnv, job_id: str, **values: Any) -> Any:
    answer = new_round(env, job_id, **values)
    assert answer.status_code == 201, answer.text
    return answer


def about(env: NotifyEnv, job_id: str) -> list[Notification]:
    rows = env.notifications(job_id=UUID(job_id))
    return sorted(rows, key=lambda n: (n.created_at, n.id))


def reopened_at(env: NotifyEnv, job_id: str) -> Any:
    with env.factory() as session:
        return session.get(Job, UUID(job_id)).reopened_at


def run(env: NotifyEnv, ada: Headers) -> None:
    """What the worker does: matches again, then alerts."""
    recalc(env, ada, env.client.get("/v1/me/preferences", headers=ada).json()[0]["id"])
    env.generate()


def published(env: NotifyEnv, job_id: str, days: int) -> None:
    date = env.clock() - days * DAY
    found = env.clock() - 40 * DAY  # not news in itself
    change(env, job_id, published_at=date, listed_at=date, first_seen_at=found)


@pytest.fixture
def ada(env: NotifyEnv) -> Headers:
    env.settings = env.settings.model_copy(update={"notify_max_job_age_days": 7})
    return env.subscriber()


@pytest.fixture
def old(env: NotifyEnv, ada: Headers) -> str:
    """Matches, and was published 60 days ago: only a round can bring an alert about it."""
    job_id = recommendations(env, ada)["items"][0]["job"]["id"]
    published(env, job_id, 60)
    return job_id


# --- withdrawn and recorded again ---------------------------------------------------------------


@pytest.mark.parametrize(
    "correction",
    [
        {},
        {"round_label": "Graduate intake 2027"},  # the same start
        {"round_label": " 2027  INTAKE ", "round_started_at": 3},  # the same name
    ],
    ids=["unchanged", "other label", "other start"],
)
@pytest.mark.parametrize("delivered", [True, False])
def test_a_round_recorded_again_brings_no_second_alert(
    env: NotifyEnv, ada: Headers, old: str, correction: dict[str, Any], delivered: bool
) -> None:
    first = round_(env, old)
    started = env.clock() - 2 * DAY
    run(env, ada)
    assert len(about(env, old)) == 1
    if delivered:
        env.deliver()
        assert about(env, old)[0].status == "sent"
    env.clock.advance(minutes=20)
    withdraw(env, first)
    env.clock.advance(minutes=20)
    values = {"round_started_at": started, **correction}
    if values["round_started_at"] == 3:
        values["round_started_at"] = started - DAY
    round_(env, old, **values)
    for _ in range(2):
        run(env, ada)
        env.deliver()
        env.clock.advance(minutes=20)
    (only,) = about(env, old)
    assert only.status == "sent"
    # The original date never moves, whatever is recorded.
    assert "Published" in "\n".join(env.telegram.texts(1001))


def test_a_second_record_of_the_same_round_brings_no_second_alert(
    env: NotifyEnv, ada: Headers, old: str
) -> None:
    """The careers page confirms what a letter said: one round, two records."""
    started = env.clock() - 2 * DAY
    round_(env, old)
    run(env, ada)
    env.deliver()
    env.clock.advance(hours=1)
    second = round_(env, old, round_started_at=started, basis="employer_careers_page")
    run(env, ada)
    withdraw(env, second)  # the first still stands
    run(env, ada)
    assert [n.status for n in about(env, old)] == ["sent"]


def test_changes_are_still_announced_after_a_correction(
    env: NotifyEnv, ada: Headers, old: str
) -> None:
    first = round_(env, old)
    run(env, ada)
    env.deliver()
    env.clock.advance(hours=1)
    withdraw(env, first)
    round_(env, old, round_started_at=env.clock() - 2 * DAY)
    env.clock.advance(hours=1)
    change(env, old, closes_at=env.clock() + 5 * DAY, content_changed_at=env.clock())
    run(env, ada)
    assert [n.kind for n in about(env, old)] == ["new_match", "job_updated"]


def test_another_round_still_alerts(env: NotifyEnv, ada: Headers, old: str) -> None:
    first = round_(env, old)
    run(env, ada)
    env.deliver()
    env.clock.advance(days=1)
    withdraw(env, first)
    round_(env, old, round_label="Night shift", round_started_at=env.clock() - DAY / 2)
    run(env, ada)
    assert [n.kind for n in about(env, old)] == ["new_match", "job_reopened"]


def test_the_same_name_a_year_later_is_another_round(
    env: NotifyEnv, ada: Headers, old: str
) -> None:
    first = round_(env, old, round_label="Yearly intake")
    run(env, ada)
    env.deliver()
    env.clock.advance(days=31)
    withdraw(env, first)
    ingest(env.factory, "fixture_board_a", at=env.clock())
    change(env, old, is_synthetic=False)
    round_(env, old, round_label="Yearly intake", round_started_at=env.clock() - DAY)
    token = env.login("ada@example.com", PASSWORD).json()["access_token"]  # the first expired
    run(env, {"Authorization": f"Bearer {token}"})
    assert len(about(env, old)) == 2


def test_a_corrected_round_still_reaches_who_was_never_told(
    env: NotifyEnv, ada: Headers, old: str
) -> None:
    """Withdrawn before the alert went out, corrected days later: that is the first news."""
    first = round_(env, old)
    run(env, ada)
    withdraw(env, first)
    env.deliver()
    (waiting,) = about(env, old)
    assert (waiting.status, waiting.status_reason) == ("cancelled", "round_withdrawn")
    env.clock.advance(days=2)
    round_(env, old)
    run(env, ada)
    env.deliver()
    assert [n.status for n in about(env, old)] == ["cancelled", "sent"]
    assert about(env, old)[1].kind == "new_match"  # nothing was heard about it before


def test_an_alert_that_may_have_arrived_counts_as_told(
    env: NotifyEnv, ada: Headers, old: str
) -> None:
    first = round_(env, old)
    run(env, ada)
    env.telegram.failures = [tg_error(RETRYABLE, 502, "Bad Gateway")]
    env.deliver()
    assert about(env, old)[0].attempt_count == 1
    withdraw(env, first)
    env.clock.advance(minutes=30)
    env.deliver()
    assert about(env, old)[0].status_reason == "round_withdrawn"
    round_(env, old, round_started_at=env.clock() - 2 * DAY)
    run(env, ada)
    assert len(about(env, old)) == 1


# --- withdrawn for good -------------------------------------------------------------------------


@pytest.mark.parametrize("age", [2, 10, 60])
def test_a_withdrawn_round_brings_no_alert(env: NotifyEnv, ada: Headers, age: int) -> None:
    """Whether the advert is recent, or only young enough to be offered, or old."""
    job_id = recommendations(env, ada)["items"][0]["job"]["id"]
    env.generate()
    env.deliver()
    assert [n.kind for n in about(env, job_id)] == ["new_match"]
    env.telegram.sent.clear()
    published(env, job_id, age)
    env.clock.advance(hours=1)
    entry = round_(env, job_id, round_started_at=env.clock() - DAY)
    withdraw(env, entry)
    assert reopened_at(env, job_id) is None
    run(env, ada)
    env.deliver()
    assert len(about(env, job_id)) == 1
    assert env.telegram.texts(1001) == []


@pytest.mark.parametrize("age", [2, 10, 60])
def test_a_waiting_alert_about_a_withdrawn_round_is_not_sent(
    env: NotifyEnv, ada: Headers, age: int
) -> None:
    job_id = recommendations(env, ada)["items"][0]["job"]["id"]
    env.generate()
    env.deliver()
    env.telegram.sent.clear()
    published(env, job_id, age)
    env.clock.advance(hours=1)
    entry = round_(env, job_id, round_started_at=env.clock() - DAY)
    run(env, ada)
    assert [n.kind for n in about(env, job_id)] == ["new_match", "job_reopened"]
    withdraw(env, entry)
    env.deliver()
    last = about(env, job_id)[-1]
    assert (last.status, last.status_reason) == ("cancelled", "round_withdrawn")
    assert env.telegram.texts(1001) == []


def test_after_a_delivered_round_is_withdrawn_a_recent_job_is_not_alerted_again(
    env: NotifyEnv, ada: Headers
) -> None:
    job_id = recommendations(env, ada)["items"][0]["job"]["id"]
    date = env.clock() - 2 * DAY
    change(env, job_id, published_at=date, listed_at=date, first_seen_at=env.clock())
    entry = round_(env, job_id, round_started_at=env.clock() - DAY)
    run(env, ada)
    env.deliver()
    withdraw(env, entry)
    run(env, ada)
    assert [n.status for n in about(env, job_id)] == ["sent"]


def test_a_recent_job_can_still_alert_as_itself(env: NotifyEnv, ada: Headers) -> None:
    """The round was a mistake; the job, just found and published 2 days ago, is not."""
    job_id = recommendations(env, ada)["items"][0]["job"]["id"]
    date = env.clock() - 2 * DAY
    change(env, job_id, published_at=date, listed_at=date, first_seen_at=env.clock())
    entry = round_(env, job_id, round_started_at=env.clock() - DAY)
    run(env, ada)
    withdraw(env, entry)
    env.deliver()
    run(env, ada)
    env.deliver()
    rows = about(env, job_id)
    assert [(n.kind, n.status) for n in rows if n.status != "cancelled"] == [("new_match", "sent")]
    assert rows[-1].episode_key == "first" or rows[0].episode_key == "first"
    assert "Recruiting again" not in "\n".join(env.telegram.texts(1001))


def test_withdrawing_leaves_what_the_source_did(env: NotifyEnv, ada: Headers, old: str) -> None:
    """A closed job listed again is an episode of its own, before or after the round."""
    entry = round_(env, old)
    later = env.clock() + timedelta(hours=1)
    change(env, old, reopened_at=later)
    withdraw(env, entry)
    assert reopened_at(env, old) == later
    confirmed = record(env, old)
    withdraw(env, confirmed)  # a confirmed opening was never an episode
    assert reopened_at(env, old) == later


def test_withdrawing_one_of_two_rounds_leaves_the_other(
    env: NotifyEnv, ada: Headers, old: str
) -> None:
    round_(env, old, round_label="Day shift", round_started_at=env.clock() - 3 * DAY)
    first = env.clock()
    env.clock.advance(hours=1)
    second = round_(env, old, round_label="Night shift", round_started_at=env.clock() - DAY)
    assert reopened_at(env, old) == env.clock()
    withdraw(env, second)
    assert reopened_at(env, old) == first


# --- saved searches and copies -------------------------------------------------------------------


@pytest.fixture
def searcher(env: NotifyEnv) -> tuple[Headers, str]:
    env.settings = env.settings.model_copy(update={"notify_max_job_age_days": 7})
    headers = linked_user(env)
    job_id = by_external(env, "A-1003")
    save_search(env, headers)
    published(env, job_id, 60)
    env.generate()
    assert about(env, job_id) == []
    env.clock.advance(minutes=30)
    return headers, job_id


def save_search(env: NotifyEnv, headers: Headers, words: str = "designer") -> None:
    body = {"name": "D", "query": {"q": words}}
    assert env.client.post("/v1/me/saved-searches", headers=headers, json=body).status_code == 201
    backdate(env)


def test_a_saved_search_alerts_once_about_a_round(
    env: NotifyEnv, searcher: tuple[Headers, str]
) -> None:
    _, job_id = searcher
    first = round_(env, job_id)
    env.generate()
    env.deliver()
    env.clock.advance(hours=3)
    withdraw(env, first)
    env.generate()
    round_(env, job_id)
    env.generate()
    env.deliver()
    assert [(n.kind, n.status) for n in about(env, job_id)] == [("saved_search", "sent")]


def test_a_saved_search_alert_waits_for_nothing_that_was_withdrawn(
    env: NotifyEnv, searcher: tuple[Headers, str]
) -> None:
    _, job_id = searcher
    title = env.client.get(f"/v1/jobs/{job_id}").json()["title"]
    published(env, job_id, 10)  # still offered without the round, but no news
    first = round_(env, job_id)
    env.generate()
    withdraw(env, first)
    env.deliver()
    (waiting,) = about(env, job_id)
    assert (waiting.status, waiting.status_reason) == ("cancelled", "round_withdrawn")
    assert title not in "\n".join(env.telegram.texts(1001))
    env.clock.advance(hours=3)
    env.generate()
    assert len(about(env, job_id)) == 1
    env.clock.advance(minutes=30)
    round_(env, job_id)
    env.generate()
    env.deliver()
    assert [n.status for n in about(env, job_id)] == ["cancelled", "sent"]


def test_a_match_and_a_saved_search_give_one_alert_about_a_round(
    env: NotifyEnv, ada: Headers, old: str
) -> None:
    save_search(env, ada, env.client.get(f"/v1/jobs/{old}").json()["title"])
    env.clock.advance(minutes=30)
    round_(env, old)
    run(env, ada)
    assert [n.kind for n in about(env, old)] == ["new_match"]


def test_a_copy_that_was_alerted_about_the_round_counts(
    env: NotifyEnv, ada: Headers, old: str
) -> None:
    """The evidence moves with a merge, and so does the memory of who was told."""
    started = env.clock() - 2 * DAY
    entry = round_(env, old)
    run(env, ada)
    env.deliver()
    with env.factory() as session, session.begin():
        listed = select(Job.id).where(Job.id != UUID(old), Job.title.is_not(None))
        keep = next(
            job
            for job in session.scalars(listed.order_by(Job.id))
            if not _share_a_source(session, job, UUID(old))
        )
        # The kept copy says the same as the merged one, so it matches the same profile.
        source, target = session.get(Job, UUID(old)), session.get(Job, keep)
        for name in ("title", "skills", "job_function", "seniority", "work_mode", "country_code",
                     "description", "employment_type", "remote_scope", "eligible_countries",
                     "eligible_regions", "published_at", "listed_at", "first_seen_at"):  # fmt: skip
            setattr(target, name, getattr(source, name))
        merge_jobs(session, canonical_id=keep, duplicate_id=UUID(old), now=env.clock())
    env.clock.advance(hours=1)
    withdraw(env, entry)
    round_(env, str(keep), round_started_at=started)
    run(env, ada)
    scores = [i["job"]["id"] for i in recommendations(env, ada)["items"]]
    assert str(keep) in scores
    assert about(env, str(keep)) == []
    # Another round of the kept job is news again.
    env.clock.advance(hours=1)
    round_(env, str(keep), round_label="Night shift", round_started_at=env.clock() - DAY / 2)
    run(env, ada)
    assert len(about(env, str(keep))) == 1


def _share_a_source(session: Any, a: UUID, b: UUID) -> bool:
    def sources(job_id: UUID) -> set[UUID]:
        return set(session.scalars(select(JobSource.source_id).where(JobSource.job_id == job_id)))

    return bool(sources(a) & sources(b))


# --- what the job says when a round or its evidence is over ----------------------------------------


@pytest.mark.parametrize("field", ["recruited_at", "open_confirmed_at"])
def test_an_undated_job_stays_undated_when_its_evidence_ends(env: NotifyEnv, field: str) -> None:
    now = env.clock()
    job = dated(None, **{field: now - 31 * DAY})
    assert freshness.availability(job, now) == "undated"
    job_id = by_external(env, "A-1003")
    change(env, job_id, published_at=None, original_published_at=None)
    answer = (new_round if field == "recruited_at" else record)(env, job_id)
    assert answer.status_code == 201, answer.text
    assert env.client.get(f"/v1/jobs/{job_id}").json()["availability"] == "active"
    env.clock.advance(days=31)
    detail = env.client.get(f"/v1/jobs/{job_id}").json()
    assert (detail["availability"], detail["published_at"]) == ("undated", None)


def test_the_bot_says_recruiting_again_only_while_it_is(
    env: NotifyEnv, ada: Headers, old: str
) -> None:
    started = f"{env.clock() - 2 * DAY:%d %b %Y}"
    round_(env, old)
    assert record(env, old).status_code == 201

    def card() -> str:
        env.telegram.sent.clear()
        env.telegram.edits.clear()
        env.callback(f"job:{old}")
        return [*env.telegram.sent, *env.telegram.edits][-1]["text"]

    said = card()
    assert f"Recruiting again since {started}" in said and "confirmed it is open" in said
    change(env, old, status="closed", closed_reason="delisted", closed_at=env.clock())
    closed = card()
    change(env, old, status="open", closed_reason=None, closed_at=None)
    env.clock.advance(days=31)
    for text in (closed, card()):
        assert "Recruiting again" not in text and "confirmed it is open" not in text
        assert "Published" in text  # the original date is always a fact


# --- with the 7 days of saved searches (D-173) ----------------------------------------------------


@pytest.mark.parametrize(("age", "alerts"), [(2, True), (10, False), (None, False)])
def test_a_saved_search_judges_a_job_without_its_round_by_its_own_date(
    env: NotifyEnv, searcher: tuple[Headers, str], age: int | None, alerts: bool
) -> None:
    """Withdrawn before anybody was told: a recent advert is news, an older or undated is not."""
    _, job_id = searcher
    date = None if age is None else env.clock() - age * DAY
    change(env, job_id, published_at=date, listed_at=date or env.clock(),
           original_published_at=None, first_seen_at=env.clock())  # fmt: skip
    withdraw(env, round_(env, job_id, round_started_at=env.clock() - DAY))
    env.generate()
    env.deliver()
    rows = about(env, job_id)
    assert [(n.episode_key, n.status) for n in rows] == ([("first", "sent")] if alerts else [])
    if alerts:
        assert "Recruiting again" not in "\n".join(env.telegram.texts(1001))

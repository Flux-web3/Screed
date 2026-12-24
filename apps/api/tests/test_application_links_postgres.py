"""Opened application links (D-109): recording, listing, expiry, cleanup and isolation."""

from __future__ import annotations

import threading
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, inspect, select, update
from sqlalchemy.orm import Session, sessionmaker
from test_accounts_postgres import PASSWORD, Env
from test_lifecycle_worker_postgres import MutableClock, make_worker
from test_search_api_postgres import ingest

from screed_api.applications import links
from screed_api.auth.service import erase_account
from screed_api.catalogue.duplicates import merge_jobs
from screed_api.models import Application, ApplicationLinkVisit, Job, JobSource, SavedJob, TaskRun

pytestmark = pytest.mark.postgres
URL = "/v1/me/application-links"
KEEP = timedelta(hours=72)


@pytest.fixture
def env(pg_session_factory: sessionmaker[Session]) -> Env:
    ingest(pg_session_factory, "fixture_board_a")
    ingest(pg_session_factory, "fixture_board_b")
    return Env(pg_session_factory)


def job_ids(env: Env) -> list[UUID]:
    with env.factory() as session:
        return list(session.scalars(select(Job.id).order_by(Job.id)))


def opened(env: Env, headers: dict[str, str], job: UUID) -> dict[str, Any]:
    response = env.client.put(f"{URL}/{job}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def listed(env: Env, headers: dict[str, str], **params: Any) -> list[dict[str, Any]]:
    response = env.client.get(URL, headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def visits(env: Env) -> list[ApplicationLinkVisit]:
    with env.factory() as session:
        return list(session.scalars(select(ApplicationLinkVisit)))


def test_opening_a_link_is_listed_for_three_days_and_is_not_an_application(env: Env) -> None:
    headers = env.user("ada@example.com")
    job = job_ids(env)[0]
    entry = opened(env, headers, job)
    now = env.clock.value
    assert entry["job"]["id"] == str(job)
    assert entry["opened_at"] == now.isoformat().replace("+00:00", "Z")
    assert entry["expires_at"] == (now + KEEP).isoformat().replace("+00:00", "Z")
    detail = env.client.get(f"/v1/jobs/{job}").json()
    assert entry["apply_url"] == detail["apply_url"] and entry["apply_url"]
    page = env.client.get(URL, headers=headers).json()
    assert page["items"] == [entry] and page["retention_hours"] == 72
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(Application)) == 0
        assert session.scalar(select(func.count()).select_from(SavedJob)) == 0
    assert env.client.get("/v1/me/applications", headers=headers).json()["items"] == []

    env.clock.advance(hours=71, minutes=59)
    assert len(listed(env, headers)) == 1
    env.clock.advance(minutes=1)  # hidden on time, although no worker ran
    assert listed(env, headers) == []
    assert len(visits(env)) == 1


def test_repeated_clicks_keep_one_entry_and_a_double_click_writes_nothing(env: Env) -> None:
    headers = env.user("ada@example.com")
    first_job, second_job = job_ids(env)[:2]
    first = opened(env, headers, first_job)
    env.clock.advance(seconds=30)
    assert opened(env, headers, first_job) == first
    opened(env, headers, second_job)
    env.clock.advance(hours=5)
    again = opened(env, headers, first_job)
    assert again["opened_at"] > first["opened_at"] and again["expires_at"] > first["expires_at"]
    assert [i["job"]["id"] for i in listed(env, headers)] == [str(first_job), str(second_job)]
    assert len(visits(env)) == 2


def test_an_expired_entry_comes_back_when_the_link_is_opened_again(env: Env) -> None:
    headers = env.user("ada@example.com")
    job = job_ids(env)[0]
    opened(env, headers, job)
    env.clock.advance(days=4)
    assert listed(env, headers) == []
    opened(env, headers, job)
    assert len(listed(env, headers)) == 1 and len(visits(env)) == 1


def test_two_devices_share_the_list_and_may_click_at_the_same_moment(env: Env) -> None:
    website = env.user("ada@example.com")
    login = env.client.post(
        "/v1/auth/login", json={"email": "ada@example.com", "password": PASSWORD}
    )
    phone = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert phone != website
    job = job_ids(env)[0]
    entry = opened(env, website, job)
    assert listed(env, phone) == [entry]

    user = env.user_id("ada@example.com")
    other = job_ids(env)[1]
    barrier = threading.Barrier(4)
    errors: list[Exception] = []

    def click() -> None:
        try:
            with env.factory() as session, session.begin():
                barrier.wait()
                links.record(session, user_id=user, job_id=other, now=env.clock.value, keep=KEEP)
        except Exception as error:  # noqa: BLE001 - reported below
            errors.append(error)

    threads = [threading.Thread(target=click) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == [] and len(visits(env)) == 2


def test_lists_are_private_and_need_a_session(env: Env) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    job = job_ids(env)[0]
    opened(env, ada, job)
    assert listed(env, bob) == []
    opened(env, bob, job)
    assert len(listed(env, ada)) == len(listed(env, bob)) == 1
    assert env.client.get(URL).status_code == 401
    assert env.client.put(f"{URL}/{job}").status_code == 401
    assert len(visits(env)) == 2


def test_unknown_hidden_and_malformed_jobs_are_refused(env: Env) -> None:
    headers = env.user("ada@example.com")
    assert env.client.put(f"{URL}/{uuid4()}", headers=headers).status_code == 404
    assert env.client.put(f"{URL}/not-a-job", headers=headers).status_code == 422
    # The client cannot choose where a link leads.
    job = job_ids(env)[0]
    sent = env.client.put(
        f"{URL}/{job}", headers=headers, json={"apply_url": "https://evil.example"}
    )
    assert "evil" not in sent.text
    assert env.client.get(URL, headers=headers, params={"cursor": "x"}).status_code == 422


def test_synthetic_jobs_are_hidden_in_production(env: Env) -> None:
    headers = env.user("ada@example.com")
    job = job_ids(env)[0]
    opened(env, headers, job)
    production = env.client.app.state.settings
    env.client.app.state.settings = production.model_copy(
        update={"environment": "production", "ingestion_allow_fixture_sources": False}
    )
    try:
        assert listed(env, headers) == []
        assert env.client.put(f"{URL}/{job}", headers=headers).status_code == 404
    finally:
        env.client.app.state.settings = production


def test_a_closed_or_delisted_job_stays_listed_without_its_link(env: Env) -> None:
    headers = env.user("ada@example.com")
    closed, delisted = job_ids(env)[:2]
    opened(env, headers, closed)
    opened(env, headers, delisted)
    with env.factory() as session, session.begin():
        session.execute(update(Job).where(Job.id == closed).values(status="closed"))
        session.execute(
            update(JobSource)
            .where(JobSource.job_id == delisted)
            .values(missing_since=env.clock.value)
        )
    items = {i["job"]["id"]: i for i in listed(env, headers)}
    assert items[str(closed)]["job"]["status"] == "closed"
    assert items[str(closed)]["apply_url"] is None and items[str(delisted)]["apply_url"] is None


def test_a_deleted_job_takes_its_entry_with_it_and_a_merged_one_moves(env: Env) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    with env.factory() as session:
        by_ref = dict(session.execute(select(JobSource.external_job_id, JobSource.job_id)).all())
    canonical, duplicate = by_ref["A-1002"], by_ref["B-80"]
    opened(env, ada, duplicate)
    opened(env, bob, duplicate)
    opened(env, bob, canonical)  # bob opened both: the canonical entry is kept as it is
    with env.factory() as session, session.begin():
        merge_jobs(session, canonical_id=canonical, duplicate_id=duplicate, now=env.clock.value)
    [moved] = listed(env, ada)
    assert moved["job"]["id"] == str(canonical) and moved["apply_url"]
    assert {i["job"]["id"] for i in listed(env, bob)} == {str(canonical), str(duplicate)}

    gone = next(i for i in job_ids(env) if i not in (canonical, duplicate))
    opened(env, ada, gone)
    with env.factory() as session, session.begin():
        session.delete(session.get(Job, gone))
    assert [i["job"]["id"] for i in listed(env, ada)] == [str(canonical)]


def test_pagination_never_repeats_or_loses_an_entry(env: Env) -> None:
    headers = env.user("ada@example.com")
    ids = job_ids(env)[:5]
    for index, job in enumerate(ids):
        if index % 2:
            env.clock.advance(minutes=1)  # some entries share one time
        opened(env, headers, job)
    seen: list[str] = []
    cursor = None
    while True:
        params = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        page = env.client.get(URL, headers=headers, params=params).json()
        seen += [i["job"]["id"] for i in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert sorted(seen) == sorted(str(i) for i in ids)
    assert seen == [i["job"]["id"] for i in listed(env, headers)]


def test_the_retention_period_is_one_setting(pg_session_factory) -> None:
    ingest(pg_session_factory, "fixture_board_a")
    env = Env(pg_session_factory, application_link_retention_hours=24)
    headers = env.user("ada@example.com")
    opened(env, headers, job_ids(env)[0])
    assert env.client.get(URL, headers=headers).json()["retention_hours"] == 24
    env.clock.advance(hours=24)
    assert listed(env, headers) == []


def test_prune_is_batched_idempotent_and_leaves_what_is_live_or_being_renewed(env: Env) -> None:
    headers = env.user("ada@example.com")
    user = env.user_id("ada@example.com")
    ids = job_ids(env)
    for job in ids[:4]:
        opened(env, headers, job)
    env.clock.advance(hours=72)
    opened(env, headers, ids[4])
    now = env.clock.value
    with env.factory() as renewing, renewing.begin():
        # A click is renewing one expired row at the moment the worker prunes.
        links.record(renewing, user_id=user, job_id=ids[0], now=now, keep=KEEP)
        renewing.flush()
        with env.factory() as session, session.begin():
            assert links.prune(session, now=now, limit=2) == 2
        with env.factory() as session, session.begin():
            assert links.prune(session, now=now, limit=2) == 1
        with env.factory() as session, session.begin():
            assert links.prune(session, now=now, limit=2) == 0
    assert {v.job_id for v in visits(env)} == {ids[0], ids[4]}


def test_the_daily_worker_prune_removes_expired_links_only(env: Env) -> None:
    headers = env.user("ada@example.com")
    ids = job_ids(env)
    opened(env, headers, ids[0])
    assert env.client.put(f"/v1/me/saved-jobs/{ids[0]}", headers=headers).status_code == 200
    applied = env.client.post(
        "/v1/me/applications", headers=headers, json={"job_id": str(ids[0]), "from_saved": True}
    )
    assert applied.status_code == 201, applied.text
    env.clock.advance(hours=73)
    opened(env, headers, ids[1])
    clock = MutableClock(env.clock.value)

    def prune() -> dict[str, Any]:
        worker = make_worker(env.factory, clock, worker_schedule_fixture_sources=False)
        worker.start()
        worker.run_due()
        with env.factory() as session:
            run = session.scalars(
                select(TaskRun)
                .where(TaskRun.task_key == "maintenance:prune")
                .order_by(TaskRun.started_at.desc())
            ).first()
            assert run.status == "succeeded"
            return run.details

    assert prune()["application_links_deleted"] == 1
    clock.advance(hours=25)
    assert prune()["application_links_deleted"] == 0
    assert [v.job_id for v in visits(env)] == [ids[1]]
    with env.factory() as session:
        assert session.scalar(select(func.count()).select_from(SavedJob)) == 1
        assert session.scalar(select(func.count()).select_from(Application)) == 1


def test_export_and_account_deletion_cover_opened_links(env: Env) -> None:
    ada, bob = env.user("ada@example.com"), env.user("bob@example.com")
    job = job_ids(env)[0]
    opened(env, ada, job)
    opened(env, bob, job)
    [exported] = env.client.get("/v1/me/export", headers=ada).json()["opened_application_links"]
    assert set(exported) == {"job_id", "opened_at", "expires_at"}
    with env.factory() as session, session.begin():
        erase_account(session, user_id=env.user_id("ada@example.com"), now=env.clock.value)
    assert len(visits(env)) == 1


def test_only_the_needed_indexes_exist(pg_session_factory) -> None:
    with pg_session_factory() as session:
        found = inspect(session.connection()).get_indexes("application_link_visits")
    assert [i["name"] for i in found] == ["ix_application_link_visits_expires_at"]

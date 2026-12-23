"""Jobicy asks for a wait with HTTP 429 and ``Retry-After``. SCREED sends it no request
before that wait ends, whatever is restarted or triggered (D-093). PostgreSQL
throughout, a fake transport, no network."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker
from test_job_operations_postgres import listing, page
from test_start_interval_postgres import (  # noqa: F401 - fixtures
    GAP,
    OTHER,
    T0,
    TASK,
    TWO_HOURS,
    World,
    cli,
    live,
    run_now,
    shipped_approvals,
)

from screed_api.config import EmployerBoard, Settings
from screed_api.ingestion.connectors import build_default_registry
from screed_api.ingestion.connectors.fixture import FixtureConnector
from screed_api.ingestion.contracts import ConnectorError
from screed_api.ingestion.http import HttpJsonClient, requested_wait
from screed_api.ingestion.runs import (
    NOT_BEFORE,
    SourceTooSoon,
    finish_run,
    settle_answer,
)
from screed_api.models import Job, Source

pytestmark = pytest.mark.postgres

DAY = timedelta(days=1)


class TimedWorld(World):
    """Sleeping between requests moves the wall clock too."""

    def __init__(self, factory: sessionmaker[Session], start: datetime = T0) -> None:
        super().__init__(factory, start)
        sleep = self.monotonic.sleep

        def slept(seconds: float) -> None:
            sleep(seconds)
            self.clock.advance(seconds=seconds)

        self.monotonic.sleep = slept  # type: ignore[method-assign]

    def answers(self, *responses: httpx.Response) -> None:
        """These answers in turn, then a normal page."""
        queue = list(responses)
        self.answer = lambda: queue.pop(0) if queue else self.ok()

    def not_before(self) -> datetime | None:
        value = self.source().sync_state.get(NOT_BEFORE)
        return datetime.fromisoformat(value) if value else None


@pytest.fixture
def world(pg_session_factory: sessionmaker[Session]) -> TimedWorld:
    return TimedWorld(pg_session_factory)


def limited(retry_after: str | None = None, status: int = 429) -> httpx.Response:
    headers = {} if retry_after is None else {"Retry-After": retry_after}
    return httpx.Response(status, headers=headers)


# --- reading the header -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "seconds"),
    [
        ("120", 120),
        (" 7 ", 7),
        ("0", 0),
        ("60, 7200", 7200),  # sent twice: the longer wait
        (format_datetime(T0 + timedelta(hours=3), usegmt=True), 3 * 3600),
        (format_datetime(T0 - timedelta(hours=3), usegmt=True), 0),
        ("", None),
        ("soon", None),
        ("-5", None),
        ("1.5", None),
        ("3600s", None),
        ("²", None),
        ("٣", None),
        ("60, soon", None),
    ],
)
def test_reading_retry_after(value: str, seconds: float | None) -> None:
    assert requested_wait(value, T0) == seconds


# --- inside one import ------------------------------------------------------------------------


def test_a_short_wait_is_kept_in_full_and_the_import_continues(world: TimedWorld) -> None:
    worker = world.boot()
    world.answers(limited("20"))
    assert [ran["status"] for ran in worker.run_due().ran] == ["succeeded"]
    first, second = world.request_times
    assert second - first >= timedelta(seconds=20)
    assert world.not_before() == T0 + timedelta(seconds=20)
    assert world.task().next_run_at >= T0 + TWO_HOURS


def test_every_short_wait_is_kept(world: TimedWorld) -> None:
    worker = world.boot()
    world.answers(limited("30"), limited("5"), limited("30"), limited("5"))
    assert [ran["status"] for ran in worker.run_due().ran] == ["failed"]
    times = world.request_times
    assert len(times) == 4  # the attempts one request may take, as before
    waits = [
        (later - earlier).total_seconds() for earlier, later in zip(times, times[1:], strict=False)
    ]
    assert [wait >= asked for wait, asked in zip(waits, (30, 5, 30), strict=True)] == [True] * 3


def test_a_wait_of_zero_still_pauses(world: TimedWorld) -> None:
    world.boot()
    world.answers(limited("0"))
    assert world.run().status == "succeeded"
    first, second = world.request_times
    assert second - first >= timedelta(seconds=1)


@pytest.mark.parametrize(
    ("header", "wait"),
    [
        ("31", timedelta(seconds=31)),
        ("3600", timedelta(hours=1)),
        ("86400", DAY),
        (format_datetime(T0 + DAY, usegmt=True), DAY),
        ("60, 86400", DAY),
        ("9" * 40, timedelta(days=3650)),
    ],
)
def test_a_longer_wait_ends_the_import_and_is_saved(
    world: TimedWorld, header: str, wait: timedelta
) -> None:
    worker = world.boot()
    world.answers(limited(header))
    assert [ran["status"] for ran in worker.run_due().ran] == ["failed"]
    assert len(world.request_times) == 1
    assert world.not_before() == T0 + wait
    [run] = world.runs()
    assert run.error_code == "rate_limited" and "no request before 20" in run.error_summary
    assert world.task().next_run_at >= T0 + GAP


@pytest.mark.parametrize("header", [None, "", "soon", "-5", "1.5", "3600s", "60, soon"])
def test_a_429_without_a_usable_wait_is_not_retried_for_61_minutes(
    world: TimedWorld, header: str | None
) -> None:
    worker = world.boot()
    world.clock.advance(seconds=10)
    world.make_due(TASK)
    world.answers(limited(header))
    assert [ran["status"] for ran in worker.run_due().ran] == ["failed"]
    assert len(world.request_times) == 1
    assert world.not_before() == world.request_times[0] + GAP
    assert world.runs()[0].error_code == "rate_limited"


def test_a_header_the_client_cannot_read_never_brings_a_second_request(world: TimedWorld) -> None:
    worker = world.boot()
    world.answers(httpx.Response(429, headers=[(b"Retry-After", "²".encode("latin-1"))]))
    assert [ran["status"] for ran in worker.run_due().ran] == ["failed"]
    assert len(world.request_times) == 1
    assert world.not_before() == T0 + GAP


def test_the_client_reports_a_wait_it_cannot_read() -> None:
    """With the code and message such an answer always had, for every source."""
    header = [(b"Retry-After", "²".encode("latin-1"))]
    transport = httpx.MockTransport(lambda _: httpx.Response(429, headers=header))
    with HttpJsonClient(transport=transport) as client, pytest.raises(ConnectorError) as caught:
        client.get_json("https://example.com/jobs")
    error = caught.value
    assert (error.code, error.retryable, error.retry_after) == ("connector_bug", False, "²")
    assert error.message == "unexpected ValueError in connector"


@pytest.mark.parametrize("status", [402, 403, 500, 503])
def test_a_wait_sent_with_another_error_counts_too(world: TimedWorld, status: int) -> None:
    worker = world.boot()
    world.answers(limited("86400", status))
    worker.run_due()
    assert len(world.request_times) == 1
    assert world.not_before() == T0 + DAY


def test_a_server_error_without_a_wait_is_retried_as_before(world: TimedWorld) -> None:
    worker = world.boot()
    world.answers(limited(None, 503), limited(None, 502))
    assert [ran["status"] for ran in worker.run_due().ran] == ["succeeded"]
    assert len(world.request_times) == 3
    assert world.not_before() is None


def test_a_429_on_a_later_page_keeps_the_jobs_already_read(world: TimedWorld) -> None:
    worker = world.boot()
    world.answers(httpx.Response(200, json=page(listing(1, "USA"), cursor="c1")), limited("86400"))
    [ran] = worker.run_due().ran
    assert ran["status"] == "succeeded"  # a partial import is not a failed task
    assert [run.status for run in world.runs()] == ["partial"]
    with world.factory() as session:
        assert session.scalar(select(func.count()).select_from(Job)) == 1
    # The two-hour schedule comes round before the wait ends: refused, then on time.
    world.clock.value = world.task().next_run_at
    assert [ran["status"] for ran in worker.run_due().ran] == ["skipped"]
    assert len(world.request_times) == 2
    assert world.task().next_run_at == world.request_times[-1] + DAY


# --- after the import: restarts and every trigger -----------------------------------------------


def blocked(world: TimedWorld) -> Any:
    """An import that Jobicy answered with "wait a day"."""
    worker = world.boot()
    world.answers(limited("86400"))
    worker.run_due()
    assert len(world.request_times) == 1
    return worker


@pytest.mark.parametrize("trigger", ["schedule", "cli", "manual"])
def test_no_trigger_starts_an_import_before_the_wait_ends(world: TimedWorld, trigger: str) -> None:
    blocked(world)
    for elapsed in (timedelta(minutes=1), GAP, TWO_HOURS, DAY - timedelta(seconds=1)):
        world.clock.value = T0 + elapsed
        with pytest.raises(SourceTooSoon) as refused:
            world.run(trigger=trigger)
        assert refused.value.earliest_start_at == T0 + DAY
    assert len(world.request_times) == 1
    world.clock.value = T0 + DAY
    assert world.run(trigger=trigger).status == "succeeded"


def test_a_restarted_worker_keeps_the_wait(world: TimedWorld) -> None:
    """New processes know only what the database says."""
    blocked(world)
    for number in range(48):  # the half-hourly production worker, for a day
        world.clock.value = T0 + timedelta(minutes=30 * number + 1)
        successor = world.worker(f"w{number}")
        successor.start()
        successor.run_due()
        assert len(world.request_times) == 1
    world.clock.value = T0 + DAY
    world.worker("last").run_due()
    assert world.request_times[1:] == [T0 + DAY]
    assert [run.status for run in world.runs()] == ["failed", "succeeded"]


def test_a_scheduled_import_runs_as_soon_as_the_wait_ends(world: TimedWorld) -> None:
    worker = blocked(world)
    world.clock.value = world.task().next_run_at
    [ran] = worker.run_due().ran
    assert ran["status"] == "skipped" and ran["error"].startswith("too_soon")
    task = world.task()
    assert task.next_run_at == T0 + DAY and task.consecutive_failures == 1
    world.clock.value = T0 + DAY
    assert [ran["status"] for ran in worker.run_due().ran] == ["succeeded"]


def test_the_wait_is_saved_before_the_pause_so_a_crash_cannot_lose_it(world: TimedWorld) -> None:
    world.boot()
    world.answers(limited("25"))

    def killed(_seconds: float) -> None:
        assert world.not_before() == T0 + timedelta(seconds=25)
        raise KeyboardInterrupt

    world.monotonic.sleep = killed  # type: ignore[method-assign]
    with pytest.raises(KeyboardInterrupt):
        world.run()
    assert len(world.request_times) == 1


def test_cli_reports_when_the_wait_ends(world: TimedWorld, cli: Any) -> None:  # noqa: F811
    blocked(world)
    world.clock.value = T0 + TWO_HOURS
    code, body = cli()
    assert code == 4 and body["error"] == "too_soon"
    assert datetime.fromisoformat(body["earliest_start_at"]) == T0 + DAY
    assert len(world.request_times) == 1


def test_run_now_reports_when_the_wait_ends(live: Any) -> None:  # noqa: F811
    world, worker, client = live
    world.answer = lambda: limited("86400")
    worker.run_due()
    with world.factory() as session, session.begin():  # the 61 minutes have passed
        session.execute(
            update(Source)
            .where(Source.source_key == "jobicy")
            .values(last_run_started_at=datetime.now(UTC) - TWO_HOURS)
        )
    until = datetime.fromisoformat(world.source().sync_state[NOT_BEFORE])
    body = run_now(client)
    assert datetime.fromisoformat(body["earliest_start_at"]) == until
    assert datetime.fromisoformat(body["next_run_at"]) == until
    assert len(world.request_times) == 1


@pytest.mark.parametrize("header", ["1", "31", "600"])
def test_a_short_wait_never_shortens_the_61_minutes(world: TimedWorld, header: str) -> None:
    world.boot()
    world.answer = lambda: limited(header)
    world.run()
    world.clock.value = T0 + GAP - timedelta(seconds=1)
    with pytest.raises(SourceTooSoon) as refused:
        world.run()
    assert refused.value.earliest_start_at == T0 + GAP


def test_a_saved_wait_is_never_shortened_or_dropped(world: TimedWorld) -> None:
    """Not by a shorter wait, nor by an older import that finishes afterwards."""
    world.boot()
    source_id = world.source().id
    with world.factory() as session, session.begin():
        settle_answer(session, source_id, source_id, T0 + DAY)
    with world.factory() as session, session.begin():
        settle_answer(session, source_id, source_id, T0 + GAP)
    assert world.not_before() == T0 + DAY
    with world.factory() as session, session.begin():
        finish_run(
            session, source_id=source_id, run_id=source_id, status="succeeded",
            now=T0, new_sync_state={"watermark": "x"},
        )  # fmt: skip
    assert world.source().sync_state == {
        "watermark": "x",
        NOT_BEFORE: (T0 + DAY).isoformat(),
    }


# --- other sources ------------------------------------------------------------------------------


def test_only_jobicy_keeps_waits() -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        ingestion_greenhouse_boards=[EmployerBoard(token="examplecorp", company="Example Corp")],
        ingestion_lever_sites=[EmployerBoard(token="acme", company="Acme")],
        adzuna_countries=["za"],
        adzuna_app_id="id",
        adzuna_app_key="key",
    )
    registry = build_default_registry(settings)
    waits = {key: registry.descriptor(key).unspecified_wait_seconds for key in registry.keys()}
    assert waits.pop("jobicy") == 3660
    assert len(waits) >= 5 and set(waits.values()) == {0}


@pytest.mark.parametrize("header", ["86400", None])
def test_another_source_retries_a_429_as_before(
    world: TimedWorld, monkeypatch: pytest.MonkeyPatch, header: str | None
) -> None:
    world.boot()
    calls: list[datetime] = []

    def limited_page(*_: Any) -> None:
        calls.append(world.clock())
        raise ConnectorError(
            "rate_limited",
            "429",
            retryable=True,
            retry_after_seconds=float(header) if header else None,
            retry_after=header,
        )

    monkeypatch.setattr(FixtureConnector, "fetch_page", limited_page)
    assert world.run(OTHER).status == "failed"
    assert len(calls) == 4 and max(world.monotonic.sleeps) <= 30
    with world.factory() as session:
        source = session.scalar(select(Source).where(Source.source_key == OTHER))
    assert NOT_BEFORE not in source.sync_state
    assert world.run(OTHER).status == "failed"  # and may start again at once

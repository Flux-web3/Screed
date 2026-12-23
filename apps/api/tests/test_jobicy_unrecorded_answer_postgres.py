"""Jobicy's answer arrives while PostgreSQL is unavailable, or the process dies before
recording it: no import starts until the wait is recorded and over (D-093)."""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from test_job_operations_postgres import listing, page
from test_jobicy_wait_postgres import DAY, TimedWorld, limited
from test_start_interval_postgres import (  # noqa: F401 - fixtures
    ADMIN,
    GAP,
    OTHER,
    T0,
    TASK,
    TWO_HOURS,
    cli,
    live,
    shipped_approvals,
)

from screed_api.ingestion.connectors.fixture import FixtureConnector
from screed_api.ingestion.contracts import ConnectorError
from screed_api.ingestion.pipeline import RECORD_RETRY_DELAYS
from screed_api.ingestion.runs import (
    NOT_BEFORE,
    UNANSWERED_RUN,
    SourceAnswerUnknown,
    SourceTooSoon,
    mark_request,
)
from screed_api.models import Job, Source, SourceRun

pytestmark = pytest.mark.postgres

RUNBOOK = Path(__file__).resolve().parents[3] / "docs" / "OPERATIONS.md"


class Database:
    """The test database, which can become unreachable (real connection errors)."""

    def __init__(self, real: sessionmaker[Session]) -> None:
        self.real = real
        self.down = False
        unreachable = "postgresql+psycopg://nobody@127.0.0.1:1/none"
        self.dead = sessionmaker(bind=create_engine(unreachable))

    def __call__(self) -> Session:
        return self.dead() if self.down else self.real()


class OutageWorld(TimedWorld):
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.database = Database(factory)
        super().__init__(self.database, T0)  # type: ignore[arg-type]

    def outage_with(self, response: httpx.Response | BaseException) -> None:
        """The next answer; the database is unreachable from the moment it arrives."""
        served: list[int] = []

        def answer() -> httpx.Response:
            if served:
                return self.ok()
            served.append(1)
            self.database.down = True
            if isinstance(response, BaseException):
                raise response
            return response

        self.answer = answer

    def back_after(self, pauses: int) -> None:
        """The database returns during the import's ``pauses``-th pause."""
        sleep, count = self.monotonic.sleep, [0]

        def slept(seconds: float) -> None:
            sleep(seconds)
            if self.database.down:
                count[0] += 1
                self.database.down = count[0] < pauses

        self.monotonic.sleep = slept  # type: ignore[method-assign]

    def state(self) -> dict[str, Any]:
        return self.source().sync_state


@pytest.fixture
def world(pg_session_factory: sessionmaker[Session]) -> OutageWorld:
    return OutageWorld(pg_session_factory)


def lose_the_answer(world: OutageWorld, status: int = 429, header: str | None = "86400") -> None:
    """A scheduled import whose answer was never recorded; the database is back."""
    worker = world.boot()
    world.outage_with(limited(header, status))
    with pytest.raises(OperationalError):  # not even the task's outcome can be saved
        worker.run_due()
    world.database.down = False
    assert len(world.request_times) == 1


def settle(world: OutageWorld, until: str) -> list[dict[str, Any]]:
    """The statement in the runbook, with the operator's time filled in."""
    section = RUNBOOK.read_text().split("### Jobicy's answer was not recorded")[1]
    [statement] = re.findall(r"```sql\n(.*?)```", section.split("\n### ")[0], re.S)
    assert statement.count("2000-01-01 00:00:00+00") == 1
    statement = statement.replace("2000-01-01 00:00:00+00", until)
    with world.factory() as session, session.begin():
        rows = session.connection().exec_driver_sql(statement).all()
    return [row[0] for row in rows]


# --- the wait cannot be saved ---------------------------------------------------------------


@pytest.mark.parametrize("status", [429, 503])
@pytest.mark.parametrize("header", ["5", "86400"])
def test_an_unsaved_wait_blocks_every_trigger_for_good(
    world: OutageWorld,
    cli: Any,  # noqa: F811
    status: int,
    header: str,
) -> None:
    lose_the_answer(world, status, header)
    # Past the stale-run limit, the 61 minutes, the wait itself, and long after.
    for elapsed in (timedelta(minutes=70), timedelta(hours=3), DAY + GAP, 30 * DAY):
        world.clock.value = T0 + elapsed
        for trigger in ("schedule", "manual"):
            with pytest.raises(SourceAnswerUnknown):
                world.run(trigger=trigger)
        code, body = cli()
        assert code == 5 and body["error"] == "answer_unknown"
        restarted = world.worker(f"w{elapsed}")
        restarted.start()
        world.make_due(TASK)
        result = restarted.run_due(only=TASK).ran
        if elapsed < TWO_HOURS:  # the dead worker still holds the task
            assert result == []
            continue
        [ran] = result
        assert ran["status"] == "failed" and ran["error"].startswith("answer_unknown")
        assert world.task().next_run_at >= world.clock() + GAP
    assert len(world.request_times) == 1
    assert [run.error_code for run in world.runs()] == ["abandoned"]


def test_before_the_import_is_given_up_nothing_starts_either(world: OutageWorld) -> None:
    lose_the_answer(world)
    for minutes in (10, 40, 60):
        world.clock.value = T0 + timedelta(minutes=minutes)
        with pytest.raises((SourceTooSoon, SourceAnswerUnknown)):
            world.run()
    assert len(world.request_times) == 1


@pytest.mark.parametrize("header", [None, "soon"])
def test_a_429_without_a_readable_wait_blocks_too(world: OutageWorld, header: str | None) -> None:
    lose_the_answer(world, 429, header)
    world.clock.value = T0 + DAY
    with pytest.raises(SourceAnswerUnknown):
        world.run()


def test_the_log_keeps_the_time_the_operator_needs(
    world: OutageWorld, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="screed.ingestion"):
        lose_the_answer(world)
    lines = [r.getMessage() for r in caplog.records if "wants no request before" in r.getMessage()]
    assert all((T0 + DAY).isoformat() in line for line in lines)
    assert [r.levelname for r in caplog.records if "could not be saved" in r.getMessage()] == [
        "CRITICAL"
    ]


def test_run_now_is_refused_while_an_answer_is_missing(live: Any) -> None:  # noqa: F811
    world, _worker, client = live
    with world.factory() as session, session.begin():
        source = session.scalar(select(Source).where(Source.source_key == "jobicy"))
        source.sync_state = {UNANSWERED_RUN: "00000000-0000-0000-0000-000000000001"}
    before = world.task().next_run_at
    response = _run_now(client)
    assert response.status_code == 409 and "operator" in response.json()["detail"]
    assert world.task().next_run_at == before
    assert _run_now(client, f"ingest:{OTHER}").status_code == 200


def _run_now(client: TestClient, key: str = TASK) -> httpx.Response:
    return client.post(f"/v1/admin/tasks/{key}/run-now", headers=ADMIN)


# --- the database comes back ----------------------------------------------------------------


@pytest.mark.parametrize("status", [429, 503])
@pytest.mark.parametrize("pauses", [1, len(RECORD_RETRY_DELAYS)])
def test_a_wait_is_saved_once_the_database_returns(
    world: OutageWorld, status: int, pauses: int
) -> None:
    worker = world.boot()
    world.outage_with(limited("86400", status))
    world.back_after(pauses)
    assert [ran["status"] for ran in worker.run_due().ran] == ["failed"]
    assert world.state() == {NOT_BEFORE: (T0 + DAY).isoformat()}
    for elapsed in (GAP, TWO_HOURS, DAY - timedelta(seconds=1)):
        world.clock.value = T0 + elapsed
        with pytest.raises(SourceTooSoon) as refused:
            world.run()
        assert refused.value.earliest_start_at == T0 + DAY
    assert len(world.request_times) == 1
    world.clock.value = T0 + DAY
    assert world.run().status == "succeeded"


def test_a_short_wait_starts_over_after_an_outage(world: OutageWorld) -> None:
    worker = world.boot()
    world.outage_with(limited("20", 503))
    world.back_after(3)
    assert [ran["status"] for ran in worker.run_due().ran] == ["succeeded"]
    first, second = world.request_times
    assert second - first >= timedelta(seconds=sum(RECORD_RETRY_DELAYS[:3]) + 20)
    assert world.state() == {NOT_BEFORE: (T0 + timedelta(seconds=20)).isoformat()}


def test_connections_cut_by_the_server_do_not_lose_the_wait(world: OutageWorld) -> None:
    worker = world.boot()
    admin = create_engine(world.database.real.kw["bind"].url)

    def cut() -> httpx.Response:
        with admin.connect() as connection:
            connection.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND pid <> pg_backend_pid()"
                )
            )
        return limited("86400")

    world.answer = cut
    assert [ran["status"] for ran in worker.run_due().ran] == ["failed"]
    admin.dispose()
    assert world.state() == {NOT_BEFORE: (T0 + DAY).isoformat()}


# --- recovery by an operator ----------------------------------------------------------------


@pytest.mark.parametrize("status", [429, 503])
def test_recording_the_wait_by_hand_frees_the_source_when_it_ends(
    world: OutageWorld, status: int
) -> None:
    lose_the_answer(world, status)
    world.clock.value = T0 + timedelta(minutes=30)
    assert settle(world, str(T0 + DAY)) == []  # the import still counts as running
    world.clock.value = T0 + timedelta(hours=3)
    worker = world.worker("next")
    world.make_due(TASK, T0)
    assert [ran["status"] for ran in worker.run_due(only=TASK).ran] == ["failed"]
    assert settle(world, "2000-01-01 00:00:00+00") == []  # the example date is refused
    assert UNANSWERED_RUN in world.state()

    [state] = settle(world, str(T0 + DAY))
    assert list(state) == [NOT_BEFORE]
    assert world.not_before() == T0 + DAY
    assert settle(world, str(T0 + DAY)) == []  # nothing left to settle
    world.clock.value = T0 + DAY - timedelta(seconds=1)
    with pytest.raises(SourceTooSoon) as refused:
        world.run()
    assert refused.value.earliest_start_at == T0 + DAY
    assert len(world.request_times) == 1
    world.clock.value = T0 + DAY
    world.make_due(TASK)
    assert [ran["status"] for ran in worker.run_due(only=TASK).ran] == ["succeeded"]
    assert UNANSWERED_RUN not in world.state()


def test_recording_by_hand_never_shortens_a_saved_wait(world: OutageWorld) -> None:
    world.boot()
    later = (T0 + 3 * DAY).isoformat()
    with world.factory() as session, session.begin():
        source = session.scalar(select(Source).where(Source.source_key == "jobicy"))
        source.sync_state = {UNANSWERED_RUN: "gone", NOT_BEFORE: later, "watermark": "x"}
    [state] = settle(world, str(T0 + DAY))
    assert state["watermark"] == "x" and UNANSWERED_RUN not in state
    assert world.not_before() == T0 + 3 * DAY


# --- no request without a mark, no mark without a request -----------------------------------


def test_no_request_is_sent_when_it_cannot_be_marked(
    world: OutageWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.boot()

    def unreachable(session: Session, *args: Any) -> None:
        world.database.down = True
        mark_request(world.database(), *args)

    monkeypatch.setattr("screed_api.ingestion.pipeline.mark_request", unreachable)
    world.back_after(2)
    with pytest.raises(OperationalError):
        world.run()
    assert world.request_times == []
    assert world.state() == {}  # nothing was asked, so nothing is blocked
    world.clock.value = T0 + GAP
    monkeypatch.setattr("screed_api.ingestion.pipeline.mark_request", mark_request)
    assert world.run().status == "succeeded"


def test_a_request_is_marked_while_it_is_under_way(world: OutageWorld) -> None:
    world.boot()
    seen: list[Any] = []

    def answer() -> httpx.Response:
        seen.append(world.state().get(UNANSWERED_RUN))
        with pytest.raises(SourceTooSoon):  # an import that is still running is not "lost"
            world.run()
        if len(seen) == 1:
            return httpx.Response(200, json=page(listing(1, "USA"), cursor="c1"))
        return limited(None, 503) if len(seen) == 2 else world.ok()

    world.answer = answer
    assert world.run().status == "succeeded"
    [run] = world.runs()
    assert seen == [str(run.id)] * 3
    assert world.state() == {}


def test_a_process_killed_during_a_request_blocks_the_source(world: OutageWorld) -> None:
    world.boot()

    def killed() -> httpx.Response:
        raise KeyboardInterrupt

    world.answer = killed
    with pytest.raises(KeyboardInterrupt):
        world.run()
    world.answer = world.ok
    world.clock.value = T0 + DAY
    with pytest.raises(SourceAnswerUnknown):
        world.run()
    assert len(world.request_times) == 1


def test_a_process_killed_between_requests_only_holds_the_61_minutes(world: OutageWorld) -> None:
    world.boot()
    world.answers(httpx.Response(200, json=page(listing(1, "USA"), cursor="c1")))

    def killed(_seconds: float) -> None:
        raise SystemExit

    pause, world.monotonic.sleep = world.monotonic.sleep, killed  # type: ignore[method-assign]
    with pytest.raises(SystemExit):
        world.run()
    world.monotonic.sleep = pause  # type: ignore[method-assign]
    assert world.state() == {}
    world.clock.value = T0 + GAP
    assert world.run().status == "succeeded"


def test_a_given_up_import_sends_no_more_requests(world: OutageWorld) -> None:
    """It could otherwise break a wait that a later import was given."""
    world.boot()

    def answer() -> httpx.Response:
        with world.factory() as session, session.begin():
            session.execute(update(SourceRun).values(status="failed", error_code="abandoned"))
        return httpx.Response(200, json=page(listing(1, "USA"), cursor="c1"))

    world.answer = answer
    report = world.run()
    assert (report.status, report.error_code) == ("partial", "run_reclaimed")
    assert len(world.request_times) == 1


@pytest.mark.parametrize("returns", [True, False])
def test_an_outage_after_a_normal_page(world: OutageWorld, returns: bool) -> None:
    """The page was not saved. If the outage ends in time SCREED still knows that the
    answer held no wait; otherwise that knowledge is lost, and it stays blocked."""
    world.boot()
    world.outage_with(world.ok())
    if returns:
        world.back_after(2)
    with pytest.raises(OperationalError):
        world.run()
    world.database.down = False
    world.clock.value = T0 + TWO_HOURS
    if returns:
        assert world.state() == {}
        assert world.run().status == "succeeded"
        with world.factory() as session:
            assert len(session.scalars(select(Job)).all()) == 2
    else:
        with pytest.raises(SourceAnswerUnknown):
            world.run()


@pytest.mark.parametrize(
    ("statement", "elapsed", "outcome"),
    [
        ("INSERT INTO job_sources", timedelta(0), "SourceTooSoon"),
        # So slow an import that the next one is due while it finishes.
        ("UPDATE source_runs SET status", GAP, "succeeded"),
    ],
)
def test_a_start_while_an_answer_is_being_recorded_does_not_deadlock(
    world: OutageWorld, statement: str, elapsed: timedelta, outcome: str
) -> None:
    """Another start comes right after ``statement``, before that transaction ends."""
    world.boot()
    engine = world.database.real.kw["bind"]
    outcomes: list[str] = []

    def other() -> None:
        try:
            outcomes.append(world.run().status)
        except Exception as error:  # noqa: BLE001 - the type is the assertion
            outcomes.append(type(error).__name__)

    starter = threading.Thread(target=other)

    def interfere(_conn: Any, _cursor: Any, sql: str, *_: Any) -> None:
        # The import's own update of its run, not the clean-up of stale runs.
        if starter.ident is None and world.request_times and sql.startswith(statement):
            world.clock.value += elapsed
            starter.start()
            starter.join(1)  # by now it waits for a row this transaction holds
            assert starter.is_alive()

    event.listen(engine, "after_cursor_execute", interfere)
    try:
        assert world.run().status == "succeeded"
        starter.join(30)
    finally:
        event.remove(engine, "after_cursor_execute", interfere)
    assert outcomes == [outcome]
    assert world.state() == {}


# --- other sources ----------------------------------------------------------------------------


def test_another_source_in_an_outage_behaves_as_before(
    world: OutageWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.boot()
    lost: Callable[..., Any] = FixtureConnector.fetch_page

    def limited_page(*_: Any) -> None:
        world.database.down = True
        raise ConnectorError(
            "rate_limited", "429", retryable=False, retry_after_seconds=86400, retry_after="86400"
        )

    monkeypatch.setattr(FixtureConnector, "fetch_page", limited_page)
    with pytest.raises(OperationalError):
        world.run(OTHER)
    assert world.monotonic.sleeps == []  # no waiting for the database
    world.database.down = False
    monkeypatch.setattr(FixtureConnector, "fetch_page", lost)
    world.clock.value = T0 + timedelta(minutes=31)  # the stale-run limit, as before
    assert world.run(OTHER).status == "succeeded"
    with world.factory() as session:
        source = session.scalar(select(Source).where(Source.source_key == OTHER))
    assert UNANSWERED_RUN not in source.sync_state and NOT_BEFORE not in source.sync_state


def test_a_lost_jobicy_answer_holds_no_other_source_back(world: OutageWorld) -> None:
    lose_the_answer(world)
    world.clock.value = T0 + TWO_HOURS
    assert world.run(OTHER).status == "succeeded"

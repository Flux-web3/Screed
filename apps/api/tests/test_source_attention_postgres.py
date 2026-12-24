"""Which failed imports admin health reports the first time, and which only as a streak
(D-096). Real worker batches against a fake Jobicy; PostgreSQL throughout."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import update
from test_job_operations_postgres import listing, page
from test_jobicy_unrecorded_answer_postgres import OutageWorld, lose_the_answer, settle
from test_jobicy_wait_postgres import DAY, TimedWorld, limited
from test_release_postgres import HEADERS, make_client
from test_start_interval_postgres import (  # noqa: F401 - fixture
    T0,
    TASK,
    World,
    shipped_approvals,
)

from screed_api import ingestion
from screed_api.config import Settings
from screed_api.ingestion.attention import PASSING_ERRORS
from screed_api.models import ScheduledTask, Source
from screed_api.ops_alert import decide
from screed_api.worker.batch import run_batch

pytestmark = pytest.mark.postgres

H = timedelta(hours=1)
WATCHED = ("source", "tasks_failing", "ingestion", "no_live_source", "worker")


@pytest.fixture
def world(pg_session_factory: Any) -> TimedWorld:
    world = TimedWorld(pg_session_factory)
    world.boot()
    assert batch(world) == 0  # a good import first
    return world


def batch(world: World) -> int:
    """One scheduled worker run with the import due; its exit code."""
    world.make_due(TASK)
    worker = world.worker(f"batch:{world.clock().isoformat()}")
    return run_batch(worker, max_seconds=600, require_restricted=False).exit_code


def health(world: World) -> tuple[str, set[str]]:
    client = make_client(world.factory)
    client.app.state.clock = world.clock  # type: ignore[attr-defined]
    response = client.get("/v1/admin/health", headers=HEADERS)
    assert response.status_code == 200, response.text
    body = response.json()
    return body["status"], {r for r in body["reasons"] if r.startswith(WATCHED)}


def raises(error: Exception) -> Callable[[], httpx.Response]:
    def answer() -> httpx.Response:
        raise error

    return answer


@pytest.mark.parametrize(
    "answer",
    [
        lambda: httpx.Response(401),
        lambda: httpx.Response(403),
        lambda: httpx.Response(404),
        lambda: httpx.Response(410),
        lambda: httpx.Response(200, text="<html>maintenance</html>"),
        lambda: httpx.Response(200, json=["not", "an", "object"]),
        raises(RuntimeError("a bug")),
    ],
    ids=["401", "403", "404", "410", "not-json", "wrong-shape", "bug"],
)
def test_an_error_that_stays_is_reported_the_first_time(
    world: World, answer: Callable[[], httpx.Response]
) -> None:
    world.clock.advance(hours=2)
    world.answer = answer
    assert batch(world) == 1  # the workflow run is red as well
    assert health(world) == ("degraded", {"source_import_failed"})
    world.answer = world.ok
    world.clock.advance(hours=2)
    assert batch(world) == 0
    assert health(world)[1] == set()


@pytest.mark.parametrize(
    "answer",
    [
        lambda: httpx.Response(503),
        lambda: httpx.Response(200, json={"success": False}),
        lambda: limited(None),  # a 429 without a time: 61 minutes
        raises(httpx.ReadTimeout("slow")),
        raises(httpx.ConnectError("down")),
    ],
    ids=["503", "upstream-error", "429", "timeout", "network"],
)
def test_a_passing_error_needs_three_in_a_row(
    world: World, answer: Callable[[], httpx.Response]
) -> None:
    for failures in (1, 2):
        world.answer = answer
        world.clock.advance(hours=2)
        assert batch(world) == 1
        assert world.source().consecutive_failures == failures
        assert health(world)[1] == set()
    world.clock.advance(hours=2)
    assert batch(world) == 1
    assert health(world) == ("degraded", {"sources_failing", "tasks_failing"})
    world.answer = world.ok
    world.clock.advance(hours=2)
    assert batch(world) == 0
    assert health(world)[1] == set()


def test_an_import_that_broke_off_is_reported_although_the_run_is_green(world: World) -> None:
    pages = [
        lambda: httpx.Response(
            200, json={**page(listing(1, "USA")), "hasMore": True, "nextCursor": "c1"}
        ),
        lambda: httpx.Response(403),
    ]
    world.answer = lambda: pages.pop(0)()
    world.clock.advance(hours=2)
    assert batch(world) == 0
    assert world.runs()[-1].status == "partial"
    assert health(world) == ("degraded", {"source_import_failed"})


def test_one_blip_the_import_retries_itself_is_never_seen(world: TimedWorld) -> None:
    world.clock.advance(hours=2)
    world.answers(httpx.Response(503), httpx.Response(503), httpx.Response(503))
    assert batch(world) == 0
    assert health(world)[1] == set()


def test_a_long_wait_is_reported_although_the_streak_stays_at_one(world: TimedWorld) -> None:
    world.clock.advance(hours=2)
    asked = world.clock()
    world.answers(limited(str(7 * 86400)))
    assert batch(world) == 1
    assert health(world) == ("degraded", {"source_waiting"})
    for elapsed in (6 * H, 30 * H, 7 * DAY - H):
        world.clock.value = asked + elapsed
        assert batch(world) == 0  # refused, which is no failure
        assert world.source().consecutive_failures == 1
        assert "source_waiting" in health(world)[1]
    world.clock.value = asked + 7 * DAY
    assert "source_waiting" not in health(world)[1]
    assert batch(world) == 0
    assert health(world)[1] == set()


def test_a_wait_within_the_schedule_is_not_reported(world: TimedWorld) -> None:
    world.clock.advance(hours=2)
    world.answers(limited("7200"))
    assert batch(world) == 1
    assert health(world)[1] == set()


def test_a_lost_answer_is_reported_until_it_is_settled(pg_session_factory: Any) -> None:
    world = OutageWorld(pg_session_factory)
    lose_the_answer(world)
    world.clock.value = T0 + 3 * H  # the next run; the lost one's task lease is over
    assert batch(world) == 1
    assert health(world)[1] >= {"source_blocked"}
    assert world.source().consecutive_failures < 3
    settle(world, str(T0 + DAY))
    assert "source_blocked" not in health(world)[1]


def switch(world: World, on: bool, key: str = "jobicy") -> None:
    with world.factory() as session, session.begin():
        session.execute(update(Source).where(Source.source_key == key).values(is_enabled=on))


def test_a_failing_source_switched_off_is_reported_only_as_missing(world: World) -> None:
    world.clock.advance(hours=2)
    world.answer = lambda: httpx.Response(403)
    assert batch(world) == 1
    switch(world, False)
    assert health(world) == ("degraded", {"no_live_source"})


def test_with_every_source_off_health_is_never_ok(world: World) -> None:
    """The worker runs, no task fails and nothing is stale, but no job will ever come."""
    switch(world, False)
    kinds, state = [], None
    for _ in range(8 * 6):  # eight days, looked at every four hours
        world.clock.advance(hours=4)
        assert batch(world) == 0
        assert health(world) == ("degraded", {"no_live_source"})
        decision = decide(state, "degraded", ["no_live_source"], world.clock())
        kinds.append(decision.kind)
        state = decision.state
    assert kinds[0] == "alert" and set(kinds[1:]) == {"none", "reminder"}
    assert kinds.count("reminder") == 23  # one message every eight hours, not every look
    switch(world, True)
    assert health(world) == ("degraded", {"ingestion_stale"})  # on, but nothing came yet
    assert batch(world) == 0
    assert health(world)[1] == set()
    assert decide(state, "ok", [], world.clock()).kind == "recovered"


def test_a_source_that_may_not_run_does_not_count_as_live(world: World) -> None:
    switch(world, False)
    with world.factory() as session, session.begin():
        for key, kind in (("somebody-elses-board", "live"), ("synthetic", "fixture")):
            session.add(
                Source(
                    source_key=key,
                    display_name=key,
                    base_url="https://board.example",
                    source_kind=kind,
                    authorization_status="approved" if kind == "live" else "fixture",
                    is_enabled=True,
                    last_success_at=world.clock(),
                )
            )
    status, reasons = health(world)  # the row says "approved"; the reviewed code does not
    assert status == "failing" and reasons == {"no_live_source", "source_enabled_without_approval"}


def test_late_imports_and_missing_runs_are_reported_when_due_and_not_before(world: World) -> None:
    started = world.clock()
    # The worker keeps running, but the import is never due (a wrong time in the schedule).
    with world.factory() as session, session.begin():
        session.execute(
            update(ScheduledTask)
            .where(ScheduledTask.task_key == TASK)
            .values(next_run_at=started + 30 * DAY)
        )
    for hours, expected in ((6, set()), (30, set()), (36, set()), (37, {"ingestion_stale"})):
        world.clock.value = started + timedelta(hours=hours)
        worker = world.worker(f"batch:{hours}")
        assert run_batch(worker, max_seconds=600, require_restricted=False).exit_code == 0
        assert health(world)[1] == expected, hours
    # Then the worker stops as well: its own reason joins once the allowed gap is over.
    gap = Settings(_env_file=None).ops_worker_max_gap_minutes
    last = world.clock()
    world.clock.value = last + timedelta(minutes=gap)
    assert health(world)[1] == {"ingestion_stale"}
    world.clock.value = last + timedelta(minutes=gap + 1)
    assert health(world) == ("failing", {"ingestion_stale", "worker_runs_missing"})


def test_the_owner_gets_one_message_and_one_when_it_is_over(world: World) -> None:
    """What the monitor makes of it, looking every four hours."""
    kinds, state = [], None
    for answer in (world.ok, lambda: httpx.Response(403), None, world.ok, None):
        if answer is not None:
            world.answer = answer
            world.clock.advance(hours=2)
            batch(world)
        status, reasons = health(world)
        decision = decide(state, status if reasons else "ok", sorted(reasons), world.clock())
        kinds.append(decision.kind)
        state = decision.state
        world.clock.advance(hours=2)
    assert kinds == ["none", "alert", "none", "recovered", "none"]


def test_the_quiet_list_holds_only_what_the_code_can_report() -> None:
    code = "".join(
        p.read_text()
        for p in Path(ingestion.__file__).parent.rglob("*.py")
        if p.name != "attention.py"
    )
    assert all(f'"{name}"' in code for name in PASSING_ERRORS)

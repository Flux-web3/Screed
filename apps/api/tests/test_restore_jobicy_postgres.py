"""A restored backup brings back old limits towards Jobicy. The runbook's hold and
release (docs/RECOVERY.md section 1) keep every import within Jobicy's terms (D-093).
Real pg_dump and pg_restore, the runbook's own SQL, a fake transport, no network."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from recovery_support import scratch_database, session_factory
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker
from test_discovery_postgres import make_client
from test_jobicy_unrecorded_answer_postgres import _run_now, settle
from test_jobicy_wait_postgres import DAY, TimedWorld, limited
from test_start_interval_postgres import (  # noqa: F401 - fixtures
    GAP,
    T0,
    TASK,
    World,
    shipped_approvals,
)

from screed_api import recovery
from screed_api.ingestion import cli as ingest_cli
from screed_api.ingestion.registry import SourceNotRunnable, sync_source
from screed_api.ingestion.runs import (
    NOT_BEFORE,
    UNANSWERED_RUN,
    SourceAnswerUnknown,
    SourceTooSoon,
    mark_request,
)
from screed_api.models import ScheduledTask, Source, SourceRun

pytestmark = pytest.mark.postgres

RUNBOOK = Path(__file__).resolve().parents[3] / "docs" / "RECOVERY.md"
SECOND = timedelta(seconds=1)
#: The import after the backup, and the restore soon after it.
LATER = T0 + timedelta(hours=2)
RESTORED = LATER + timedelta(minutes=10)


def runbook_sql() -> tuple[str, str]:
    """The hold, and the query for the old database, exactly as an operator copies them."""
    section = RUNBOOK.read_text().split("#### Jobicy after a restore")[1]
    hold, look = re.findall(r"```sql\n(.*?)```", section.split("\n**Data-loss risks**")[0], re.S)
    return hold, look


def run_sql(world: World, statement: str) -> list[Any]:
    with world.factory() as session, session.begin():
        return list(session.connection().exec_driver_sql(statement).all())


def hold(world: World) -> list[dict[str, Any]]:
    statement, _ = runbook_sql()
    assert statement.count("now()") == 1
    at = f"timestamptz '{world.clock().isoformat()}'"  # the test's clock, not the server's
    return [row[0] for row in run_sql(world, statement.replace("now()", at))]


Restore = Callable[..., TimedWorld]


@pytest.fixture
def old(pg_session_factory: sessionmaker[Session]) -> TimedWorld:
    """Production before the damage: one import at T0."""
    world = TimedWorld(pg_session_factory)
    assert [ran["status"] for ran in world.boot().run_due().ran] == ["succeeded"]
    return world


@pytest.fixture
def backup(old: TimedWorld, tmp_path: Path) -> Iterator[Restore]:
    """Takes a real backup now; what it returns restores it, whatever happened since."""
    dump = tmp_path / "screed.dump"
    recovery.backup(old.factory.kw["bind"].url.render_as_string(hide_password=False), dump)
    with scratch_database("screed_restored") as url:

        def restore(at: datetime = RESTORED) -> TimedWorld:
            recovery.restore(dump, url)
            assert recovery.verify(url, recovery.manifest_path(dump))["matches_backup"]
            new = TimedWorld(factory, at)
            new.request_times = old.request_times  # Jobicy sees one SCREED
            return new

        with session_factory(url) as factory:
            yield restore


def import_later(old: TimedWorld, *, wait: bool) -> None:
    """After the backup: an import, which Jobicy may answer with "wait a day"."""
    old.clock.value = LATER
    if wait:
        old.answer = lambda: limited("86400")
    assert old.run().status == ("failed" if wait else "succeeded")


# --- the problem ----------------------------------------------------------------------------


@pytest.mark.parametrize("wait", [False, True], ids=["interval", "requested-wait"])
def test_a_restore_alone_breaks_the_limits(old: TimedWorld, backup: Restore, wait: bool) -> None:
    """Why the runbook step exists. If this ever fails, SCREED protects itself."""
    import_later(old, wait=wait)
    assert old.source().last_run_started_at == LATER
    with pytest.raises(SourceTooSoon):  # the database that was not restored refuses
        old.clock.value = RESTORED
        old.run()

    new = backup()
    assert new.source().last_run_started_at == T0 and NOT_BEFORE not in new.source().sync_state
    assert new.run().status == "succeeded"
    assert old.request_times[-1] - old.request_times[-2] == RESTORED - LATER < GAP


# --- the runbook ----------------------------------------------------------------------------


def test_the_hold_stops_every_way_to_start_an_import(
    old: TimedWorld,
    backup: Restore,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import_later(old, wait=True)
    sent = len(old.request_times)
    new = backup()
    [state] = hold(new)
    assert set(state) == {UNANSWERED_RUN, NOT_BEFORE}

    monkeypatch.setattr(ingest_cli, "build_default_registry", lambda: new.registry)
    monkeypatch.setattr(ingest_cli, "get_session_factory", lambda: new.factory)
    monkeypatch.setattr(ingest_cli, "dispose_engine", lambda: None)
    monkeypatch.setattr(ingest_cli, "IngestionPipeline", lambda *_: new.pipeline())
    client = make_client(new.factory)
    worker = new.worker("after-restore")
    worker.start()  # a restarted worker does not lift it
    for elapsed in (0 * GAP, GAP, DAY + GAP, 30 * DAY):
        new.clock.value = RESTORED + elapsed
        for trigger in ("schedule", "manual"):
            with pytest.raises(SourceAnswerUnknown):
                new.run(trigger=trigger)
        assert ingest_cli.main(["run", "jobicy"]) == 5
        assert "operator" in capsys.readouterr().err
        assert _run_now(client).status_code == 409
        new.make_due(TASK)
        [ran] = worker.run_due(only=TASK).ran
        assert ran["status"] == "failed" and ran["error"].startswith("answer_unknown")
    assert len(old.request_times) == sent


def test_the_old_database_gives_the_wait_and_it_is_kept_to_the_second(
    old: TimedWorld, backup: Restore
) -> None:
    import_later(old, wait=True)
    sent = len(old.request_times)
    new = backup()
    hold(new)
    [(started, state)] = run_sql(old, runbook_sql()[1])
    assert started == LATER and UNANSWERED_RUN not in state

    new.clock.advance(minutes=5)
    [released] = settle(new, state[NOT_BEFORE])  # OPERATIONS.md, as the runbook says
    assert set(released) == {NOT_BEFORE} and new.not_before() == LATER + DAY
    for moment in (new.clock(), RESTORED + GAP, LATER + DAY - SECOND):
        new.clock.value = moment
        with pytest.raises(SourceTooSoon) as refused:
            new.run()
        assert refused.value.earliest_start_at == LATER + DAY
    assert len(old.request_times) == sent
    new.clock.value = LATER + DAY
    assert new.run().status == "succeeded"


def test_without_a_wait_the_61_minutes_count_from_the_hold(
    old: TimedWorld, backup: Restore
) -> None:
    import_later(old, wait=False)
    new = backup()
    hold(new)
    assert NOT_BEFORE not in run_sql(old, runbook_sql()[1])[0][1]
    new.clock.advance(minutes=1)
    settle(new, new.clock().isoformat())  # "use the present time"
    new.clock.value = RESTORED + GAP - SECOND
    with pytest.raises(SourceTooSoon) as refused:
        new.run()
    assert refused.value.earliest_start_at == RESTORED + GAP
    # The next import starts on its own, and the ordinary limit applies from there.
    worker = new.worker("released")
    worker.start()
    new.make_due(TASK)
    assert [ran["status"] for ran in worker.run_due(only=TASK).ran] == ["skipped"]
    assert new.task().next_run_at == RESTORED + GAP
    new.clock.value = RESTORED + GAP
    assert [ran["status"] for ran in worker.run_due(only=TASK).ran] == ["succeeded"]
    new.clock.advance(minutes=60)
    with pytest.raises(SourceTooSoon):
        new.run()
    gaps = [b - a for a, b in zip(old.request_times, old.request_times[1:], strict=False)]
    assert all(gap >= GAP for gap in gaps)


def test_a_backup_taken_during_an_import_is_held_too(
    old: TimedWorld, tmp_path: Path, pg_session_factory: sessionmaker[Session]
) -> None:
    """The dump holds a running import and its open request; that process is gone."""
    with old.factory() as session, session.begin():
        source = session.scalars(select(Source).where(Source.source_key == "jobicy")).one()
        source.last_run_started_at = LATER
        run = SourceRun(source_id=source.id, status="running", started_at=LATER, heartbeat_at=LATER)
        session.add(run)
        session.flush()
        mark_request(session, source.id, run.id)
    dump = tmp_path / "during.dump"
    recovery.backup(old.factory.kw["bind"].url.render_as_string(hide_password=False), dump)
    with scratch_database("screed_restored") as url, session_factory(url) as factory:
        recovery.restore(dump, url)
        new = TimedWorld(factory, RESTORED)
        hold(new)
        with pytest.raises(SourceTooSoon):  # the import still counts as running
            new.run()
        assert settle(new, (RESTORED + DAY).isoformat()) == []
        for elapsed in (timedelta(minutes=31), GAP, 30 * DAY):
            new.clock.value = RESTORED + elapsed
            with pytest.raises(SourceAnswerUnknown):
                new.run()
        assert new.request_times == []


def test_the_hold_shortens_and_loses_nothing(old: TimedWorld) -> None:
    longer = (T0 + 9 * DAY).isoformat()
    with old.factory() as session, session.begin():
        session.execute(
            update(Source)
            .where(Source.source_key == "jobicy")
            .values(sync_state={NOT_BEFORE: longer, UNANSWERED_RUN: "gone", "watermark": "x"})
        )
        others = session.execute(
            select(Source.source_key, Source.sync_state).where(Source.source_key != "jobicy")
        ).all()
        tasks = session.scalars(select(ScheduledTask.next_run_at)).all()
    for _ in range(2):  # running it again changes nothing more
        [state] = hold(old)
        assert datetime.fromisoformat(state[NOT_BEFORE]) == T0 + 9 * DAY
        assert state["watermark"] == "x" and state[UNANSWERED_RUN]
        old.clock.advance(minutes=5)
    [released] = settle(old, old.clock().isoformat())
    assert datetime.fromisoformat(released[NOT_BEFORE]) == T0 + 9 * DAY
    with old.factory() as session:
        assert others == (
            session.execute(
                select(Source.source_key, Source.sync_state).where(Source.source_key != "jobicy")
            ).all()
        )
        assert tasks == session.scalars(select(ScheduledTask.next_run_at)).all()


def test_a_backup_older_than_jobicy_leaves_it_switched_off(
    pg_session_factory: sessionmaker[Session],
) -> None:
    world = TimedWorld(pg_session_factory)
    assert hold(world) == []
    with world.factory() as session, session.begin():
        sync_source(session, world.registry.descriptor("jobicy"))
    with pytest.raises(SourceNotRunnable):
        world.run()
    assert world.request_times == []


def test_the_hold_uses_the_real_clock_as_written(old: TimedWorld) -> None:
    before = datetime.now(UTC)
    [(state,)] = run_sql(old, runbook_sql()[0])
    assert json.loads(json.dumps(state)) == old.source().sync_state
    saved = datetime.fromisoformat(state[NOT_BEFORE])
    assert timedelta(0) <= saved - before - GAP < timedelta(minutes=1)

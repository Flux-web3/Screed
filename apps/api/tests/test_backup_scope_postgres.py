"""The daily backup holds what people entered and not the job catalogue (D-098).
Real pg_dump and restores between local databases; all data is synthetic."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest
from recovery_support import scratch_database
from sqlalchemy import create_engine, text
from test_applications_postgres import AppEnv
from test_search_api_postgres import ingest

from screed_api import backup_drill, backup_scope, recovery

pytestmark = pytest.mark.postgres


@pytest.fixture
def production(pg_session_factory) -> AppEnv:
    """One person with alerts, matches, a saved job, an application, a report and an
    interview plan, in a catalogue where the applied-to job was merged into another."""
    ingest(pg_session_factory, "fixture_board_a")
    ingest(pg_session_factory, "fixture_board_b")
    with pg_session_factory() as session, session.begin():
        session.execute(text("UPDATE jobs SET is_synthetic = false"))  # test database only
    env = AppEnv(pg_session_factory)
    ada = env.subscriber()
    saved, applied, merged_into, other = env.jobs(4)
    assert env.client.put(f"/v1/me/saved-jobs/{saved}", headers=ada).status_code in (200, 201)
    made = env.create(ada, job_id=str(applied), status="applied")
    assert made.status_code == 201, made.text
    env.generate()
    assert env.deliver().sent > 0
    with pg_session_factory() as session, session.begin():
        for job, target in ((applied, merged_into), (merged_into, other)):  # a chain
            session.execute(
                text("UPDATE jobs SET duplicate_of_job_id = :t WHERE id = :j"),
                {"t": target, "j": job},
            )
    env.kept = {saved, applied, merged_into, other}
    return env


def url_of(env: AppEnv) -> str:
    return env.factory.kw["bind"].url.render_as_string(hide_password=False)


def daily(url: str, dump: Path) -> dict:
    recovery.backup(url, dump, user_data_only=True)
    return json.loads(recovery.manifest_path(dump).read_text())


def test_people_are_whole_and_only_their_jobs_are_kept(production, tmp_path: Path) -> None:
    url, dump = url_of(production), tmp_path / "daily.dump"
    full = recovery.fingerprint(url)["tables"]
    manifest = daily(url, dump)
    assert manifest["partial_tables"] == sorted(backup_scope.PARTIAL)

    with scratch_database("daily") as target:
        recovery.restore(dump, target)
        report = recovery.verify(target, recovery.manifest_path(dump))
        assert report["ok"] and report["matches_backup"]  # every key and constraint too
        restored = recovery.fingerprint(target)["tables"]
        # Everything else is identical, whatever tables a later release adds.
        assert set(restored) == set(full)
        for table in set(full) - set(backup_scope.PARTIAL):
            assert restored[table] == full[table], table
        with create_engine(target).connect() as connection:
            jobs = set(connection.scalars(text("SELECT id FROM jobs")))
            listed = set(connection.scalars(text("SELECT job_id FROM job_sources")))
            found = connection.scalar(
                text("SELECT count(*) FROM jobs WHERE search_vector IS NOT NULL")
            )
        assert jobs == listed == production.kept
        assert found == len(jobs)  # the generated search column was built again
        assert full["jobs"]["rows"] > len(jobs)
        assert restored["job_matches"]["rows"] == 0 < full["job_matches"]["rows"]
        assert restored["notifications"]["rows"] == 0 < full["notifications"]["rows"]


def test_a_growing_catalogue_does_not_grow_the_backup(production, pg_engine, tmp_path) -> None:
    url = url_of(production)
    prices = []
    for step in range(2):
        manifest = daily(url, tmp_path / f"{step}.dump")
        prices.append(manifest["fingerprint"]["copy_bytes"])
        with pg_engine.begin() as connection:  # a month of jobs: 2,000 of realistic size
            columns = connection.scalar(
                text(
                    "SELECT string_agg(quote_ident(attname), ', ') FROM pg_attribute"
                    " WHERE attrelid = 'jobs'::regclass AND attnum > 0 AND NOT attisdropped"
                    " AND attgenerated = '' AND attname NOT IN"
                    " ('id', 'description', 'duplicate_of_job_id', 'primary_source_id')"
                )
            )
            connection.execute(
                text(
                    f"INSERT INTO jobs (id, description, {columns}) SELECT gen_random_uuid(),"
                    f" repeat('words about the job ', 700), {columns}"
                    " FROM (SELECT * FROM jobs ORDER BY id LIMIT 1) one,"
                    " generate_series(1, 2000 * :step)"
                ),
                {"step": 1 - step},
            )
    assert prices[0] == prices[1]
    whole = recovery.fingerprint(url)["copy_bytes"]
    assert whole > 25 * backup_drill.MB  # which the old daily backup would have transferred
    assert backup_drill.transfer_cost_mb(prices[1]) == backup_drill.FIXED_TRANSFER_MB + 1


def test_every_reference_to_a_partial_table_is_followed_or_refused(production, pg_engine) -> None:
    """A later table that points at jobs is covered; one that points at matches stops the
    backup, here in CI, instead of losing rows in production."""
    with pg_engine.connect() as connection, connection.begin() as change:
        assert set(backup_scope.conditions(connection)) == set(backup_scope.PARTIAL)
        connection.execute(text("CREATE TABLE shortlist (job uuid REFERENCES jobs (id))"))
        assert '"shortlist"' in backup_scope.conditions(connection)["jobs"]
        connection.execute(text("CREATE TABLE notes (m uuid REFERENCES job_matches (id))"))
        with pytest.raises(backup_scope.ScopeError, match="notes refers to job_matches"):
            backup_scope.conditions(connection)
        change.rollback()


def test_a_daily_backup_with_a_part_missing_or_damaged_restores_nothing(
    production, tmp_path
) -> None:
    dump = tmp_path / "daily.dump"
    recovery.backup(url_of(production), dump, user_data_only=True)
    rows, whole = recovery.rows_path(dump), recovery.rows_path(dump).read_bytes()

    with scratch_database("daily") as target:

        def refused(message: str) -> None:
            with pytest.raises(recovery.RecoveryError, match=message):
                recovery.restore(dump, target)
            assert recovery.fingerprint(target)["tables"] == {}

        rows.unlink()
        refused("rows.gz is missing")
        rows.write_bytes(whole[: len(whole) // 2])
        refused("rows.gz is damaged")
        plain = gzip.decompress(whole)
        rows.write_bytes(
            gzip.compress(plain.replace(b'COPY public."jobs" ', b'COPY public."nope" '))
        )
        refused("psql failed")
        # A job somebody saved is not there: a foreign key notices, whatever the file says.
        start = plain.index(b'COPY public."jobs" ')
        first = plain.index(b"\n", start) + 1
        rows.write_bytes(gzip.compress(plain[:first] + plain[plain.index(b"\n", first) + 1 :]))
        refused("psql failed")
        rows.write_bytes(whole)
        recovery.restore(dump, target)
        assert recovery.verify(target, recovery.manifest_path(dump))["ok"]


def test_an_interrupted_backup_leaves_no_file(production, tmp_path, monkeypatch) -> None:
    dump = tmp_path / "daily.dump"

    def killed(_connection, _conditions, target: Path) -> None:
        target.write_bytes(b"half")
        raise KeyboardInterrupt

    monkeypatch.setattr(recovery, "_copy_rows", killed)
    with pytest.raises(KeyboardInterrupt):
        recovery.backup(url_of(production), dump, user_data_only=True)
    assert list(tmp_path.iterdir()) == []

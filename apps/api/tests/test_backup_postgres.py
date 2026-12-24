"""Automated backups on real PostgreSQL with the real pg_dump, pg_restore and age.

GitHub is the only mock. Restores go into local databases that the tests create and
drop. A run against Neon and a real private repository is the owner's step.
"""

from __future__ import annotations

import contextlib
import json
import shutil
import socket
import subprocess
import tempfile
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from recovery_support import scratch_database, url_for
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from test_search_api_postgres import ingest

from screed_api import backup_drill, recovery
from screed_api.db.roles import backup_statements

pytestmark = pytest.mark.postgres

ROLE = f"screed_backup_{uuid4().hex[:8]}"  # roles are shared by every database of a server
NOW = datetime(2026, 12, 23, 12, tzinfo=UTC)
LIMITS = backup_drill.Limits()


def as_role(url: str, role: str = ROLE) -> str:
    changed = make_url(url).set(username=role, password="backup-test-only")
    return changed.render_as_string(hide_password=False)


@pytest.fixture()
def source(pg_engine, pg_session_factory) -> Iterator[str]:
    """The seeded database, reached as the backup role the runbook creates."""
    ingest(pg_session_factory, "fixture_board_a")  # that fixture also empties the tables
    with pg_engine.begin() as conn:
        # One person saved three jobs: a daily backup holds those, not the whole catalogue.
        conn.execute(
            text(
                "WITH u AS (INSERT INTO users DEFAULT VALUES RETURNING id)"
                " INSERT INTO saved_jobs (user_id, job_id, saved_at)"
                " SELECT u.id, j.id, now() FROM u, (SELECT id FROM jobs ORDER BY id LIMIT 3) j"
            )
        )
        owner = conn.scalar(text("SELECT current_user"))
        conn.execute(text(f"CREATE ROLE {ROLE} LOGIN PASSWORD 'backup-test-only'"))
        for statement in backup_statements(
            ROLE, owner, database=pg_engine.url.database, app_role=None
        ):
            conn.execute(text(statement))
    try:
        yield as_role(pg_engine.url.render_as_string(hide_password=False))
    finally:
        with pg_engine.begin() as conn:
            conn.execute(text(f"DROP OWNED BY {ROLE}"))
            conn.execute(text(f"DROP ROLE {ROLE}"))
            conn.execute(text(f'GRANT TEMPORARY ON DATABASE "{pg_engine.url.database}" TO PUBLIC'))


@pytest.fixture()
def owner_key(tmp_path: Path) -> tuple[Path, str]:
    assert shutil.which("age-keygen"), "age must be installed: this must not be skipped"
    path = tmp_path / "owner.key"
    return path, backup_drill.new_drill_key(path)


@contextmanager
def restore_check(options: str = "") -> Iterator[str]:
    """The runner's own empty ``restore_check`` database."""
    admin = create_engine(url_for("postgres"), isolation_level="AUTOCOMMIT")
    drop = text('DROP DATABASE IF EXISTS "restore_check" WITH (FORCE)')
    try:
        with admin.connect() as connection:
            connection.execute(drop)
            connection.execute(text(f'CREATE DATABASE "restore_check" {options}'))
        yield url_for("restore_check")
    finally:
        with admin.connect() as connection:
            connection.execute(drop)
        admin.dispose()


def github(
    *, private: bool = True, status: int = 200, now: datetime = NOW
) -> backup_drill.Repository:
    """The private repository on the day of its first run."""

    def handler(request: httpx.Request) -> httpx.Response:
        if status != 200:
            return httpx.Response(status)
        if request.url.path == "/repos/o/backups":
            visibility = "private" if private else "public"
            return httpx.Response(200, json={"private": private, "visibility": visibility})
        if request.url.path == "/repos/o/backups/actions/artifacts":
            return httpx.Response(200, json={"total_count": 0, "artifacts": []})
        assert request.url.path == "/repos/o/backups/actions/runs"
        since = (now - timedelta(days=62)).date()  # 31 days, and 31 for repeats
        assert request.url.params["created"] == f">={since}"
        runs = [{"id": 7, "run_attempt": 1, "conclusion": None, "updated_at": now.isoformat()}]
        return httpx.Response(200, json={"total_count": 1, "workflow_runs": runs})

    return backup_drill.Repository("o/backups", "tok", transport=httpx.MockTransport(handler))


def create(
    url: str,
    tmp_path: Path,
    public: str,
    repository: backup_drill.Repository | None = None,
    limits: backup_drill.Limits = LIMITS,
    record: Callable[[int], None] = lambda _mb: None,
) -> dict:
    return backup_drill.create(
        url,
        tmp_path / "out",
        [public],
        tmp_path / "drill.key",
        repository or github(),
        limits,
        this_run=(7, 1),
        record=record,
        now=lambda: NOW,
    )


def test_backup_is_encrypted_stored_reopened_restored_and_verified(
    source, tmp_path, owner_key, monkeypatch, capsys
) -> None:
    key, public = owner_key
    result = create(source, tmp_path, public)
    assert set(result) == {  # totals only
        "ok",
        "stored_mb",
        "transfer_mb",
        "transfer_mb_31_days",
        "near_limit",
    }
    files = sorted((tmp_path / "out").iterdir())
    assert [f.name.split(".", 1)[1] for f in files] == [
        "dump.age",
        "dump.manifest.json.age",
        "dump.rows.gz.age",
    ]
    for file in files:  # nothing readable is stored, not even table names or counts
        content = file.read_bytes()
        assert content.startswith(b"age-encryption.org/v1")
        assert b"fingerprint" not in content and b"alembic" not in content

    stored = tmp_path / "stored"
    shutil.copytree(tmp_path / "out", stored)
    with restore_check() as target:
        monkeypatch.setenv("RESTORE_CHECK_URL", target)  # as the workflow runs it
        code = backup_drill.main(["drill", str(stored), "--drill-key", str(tmp_path / "drill.key")])
    report = json.loads(capsys.readouterr().out)
    assert code == 0 and report["ok"] and report["keys_checked"] > 50
    assert not (tmp_path / "drill.key").exists()  # this run's key does not outlive it

    # The owner's documented procedure: decrypt the three files, restore, verify.
    dump = tmp_path / "mine.dump"
    manifest = recovery.manifest_path(dump)
    for file, plain in zip(files, (dump, manifest, recovery.rows_path(dump)), strict=True):
        backup_drill.decrypt(file, key, plain)
    with scratch_database("owner_restore") as target:
        recovery.restore(dump, target)
        assert recovery.verify(target, manifest)["ok"]
        with create_engine(target).connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM saved_jobs")) == 3
            assert connection.scalar(text("SELECT count(*) FROM jobs")) == 3


def test_writes_during_the_backup_are_in_both_dump_and_checksums_or_in_neither(
    source, pg_engine, tmp_path, owner_key, monkeypatch
) -> None:
    """Another session writes without pause from before the checksums until after the dump."""
    stop, written = threading.Event(), [0]
    failures: list[Exception] = []

    def writer() -> None:
        try:
            while not stop.is_set():
                with pg_engine.begin() as connection:
                    connection.execute(
                        text(
                            "INSERT INTO worker_heartbeats (worker_id, started_at, last_seen_at)"
                            " VALUES (:w, now(), now())"
                        ),
                        {"w": f"concurrent-{written[0]}"},
                    )
                    connection.execute(text("UPDATE jobs SET updated_at = clock_timestamp()"))
                written[0] += 1
        except Exception as error:  # noqa: BLE001 - reported by the assertion below
            failures.append(error)

    marks: dict[str, int] = {}
    real_run = recovery._run

    def dump_after_more_writes(argv: list[str], url: str) -> None:
        # Checksums are done; let several writes commit before pg_dump even connects.
        if "pg_dump" in argv[0]:
            marks["before"] = written[0]
            while written[0] < marks["before"] + 3 and not failures:
                pass
        real_run(argv, url)
        if "pg_dump" in argv[0]:
            marks["after"] = written[0]

    monkeypatch.setattr(recovery, "_run", dump_after_more_writes)
    thread = threading.Thread(target=writer)
    thread.start()
    try:
        create(source, tmp_path, owner_key[1])
    finally:
        stop.set()
        thread.join(30)
    assert not failures and marks["after"] >= marks["before"] + 3
    with restore_check() as target:
        assert backup_drill.drill(tmp_path / "out", tmp_path / "drill.key", target)["ok"]
        with create_engine(target).connect() as connection:
            kept = connection.scalar(text("SELECT count(*) FROM worker_heartbeats"))
    assert kept < written[0]  # later writes are not in the backup, and that is consistent


@pytest.mark.parametrize("locale", ["LOCALE_PROVIDER icu ICU_LOCALE 'en-US'"])
def test_a_server_with_another_language_and_time_zone_still_matches(
    source, pg_engine, tmp_path, owner_key, locale
) -> None:
    """Neon sorts by C.UTF-8 in GMT; the runner's PostgreSQL sorts by en_US."""
    with pg_engine.begin() as connection:  # rows whose order depends on the language
        for name in ("a", "B", "Ç", "_z", "Zed", "é"):
            connection.execute(
                text(
                    "INSERT INTO worker_heartbeats (worker_id, started_at, last_seen_at)"
                    " VALUES (:w, now(), now())"
                ),
                {"w": name},
            )
    create(source, tmp_path, owner_key[1])
    with restore_check(f"TEMPLATE template0 {locale}") as target:
        engine = create_engine(target, isolation_level="AUTOCOMMIT")
        with engine.connect() as connection:
            for setting in ("timezone TO 'Africa/Lagos'", "datestyle TO 'German'"):
                connection.execute(text(f"ALTER DATABASE restore_check SET {setting}"))
            order = [
                r[0]
                for r in connection.execute(
                    text("SELECT x FROM (VALUES ('B'),('a')) v(x) ORDER BY x")
                )
            ]
        engine.dispose()
        assert order == ["a", "B"]  # the target really sorts differently from "C"
        assert backup_drill.drill(tmp_path / "out", tmp_path / "drill.key", target)["ok"]


def test_a_backup_of_an_older_schema_is_not_called_damaged(
    source, tmp_path, owner_key, monkeypatch
) -> None:
    create(source, tmp_path, owner_key[1])
    # main is a migration ahead of production, as between a merge and its deployment.
    monkeypatch.setattr(recovery, "expected_migration_head", lambda: "9999_next")
    with restore_check() as target:
        assert backup_drill.drill(tmp_path / "out", tmp_path / "drill.key", target)["ok"]


# -- failure paths -----------------------------------------------------------------------------


def leftovers(tmp_path: Path) -> list[str]:
    out = tmp_path / "out"
    return [p.name for p in out.iterdir()] if out.exists() else []


@pytest.mark.parametrize("repository", [{"private": False}, {"status": 404}, {"status": 500}])
def test_no_backup_unless_github_confirms_the_repository_is_private(
    source, tmp_path, owner_key, repository, monkeypatch
) -> None:
    monkeypatch.setattr(recovery, "backup", lambda *_a, **_k: pytest.fail("dump started"))
    with pytest.raises(backup_drill.DrillError, match="private|HTTP"):
        create(source, tmp_path, owner_key[1], github(**repository))
    assert leftovers(tmp_path) == []


def test_a_role_that_can_write_is_refused(source, pg_engine, tmp_path, owner_key) -> None:
    owner_url = pg_engine.url.render_as_string(hide_password=False)
    with pytest.raises(backup_drill.DrillError, match="administrative attribute"):
        create(owner_url, tmp_path, owner_key[1])
    with pg_engine.begin() as connection:  # one stray grant is enough
        connection.execute(text(f"GRANT DELETE ON saved_jobs TO {ROLE}"))
    with pytest.raises(backup_drill.DrillError, match="can change a table"):
        create(source, tmp_path, owner_key[1])
    assert leftovers(tmp_path) == []


@pytest.mark.parametrize(
    ("limits", "spent", "message", "recorded"),
    [
        # Rows are only measured inside the database, so little is transferred.
        (backup_drill.Limits(transfer_mb=5), 0, "MAX_TRANSFER_MB", [5]),
        (LIMITS, 2495, "MONTHLY_TRANSFER_MB", [5]),
        # Nothing left at all: the database is not even contacted.
        (LIMITS, 2496, "MONTHLY_TRANSFER_MB", []),
    ],
)
def test_transfer_limits_stop_the_dump_before_it_starts(
    source, tmp_path, owner_key, limits, spent, message, recorded, monkeypatch
) -> None:
    monkeypatch.setattr(recovery, "_run", lambda *_a: pytest.fail("pg_dump started"))
    if not recorded:
        monkeypatch.setattr(recovery, "_connect", lambda _u: pytest.fail("connected"))
    repository, seen = github(), []
    monkeypatch.setattr(repository, "spent_mb", lambda *_a: spent)
    with pytest.raises(backup_drill.DrillError, match=message):
        create(source, tmp_path, owner_key[1], repository, limits, seen.append)
    assert leftovers(tmp_path) == [] and seen == recorded


class Meter:
    """A relay to PostgreSQL that counts what the server sends: Neon's own measure."""

    def __init__(self, url: str) -> None:
        real = make_url(url)
        self.received = 0
        self._server = (real.host, real.port or 5432)
        self._listener = socket.create_server(("127.0.0.1", 0))
        port = self._listener.getsockname()[1]
        self.url = real.set(host="127.0.0.1", port=port).render_as_string(hide_password=False)
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                client, _ = self._listener.accept()
            except OSError:
                return
            server = socket.create_connection(self._server)
            for ends in ((client, server, False), (server, client, True)):
                threading.Thread(target=self._relay, args=ends, daemon=True).start()

    def _relay(self, read: socket.socket, write: socket.socket, count: bool) -> None:
        with contextlib.suppress(OSError):
            while data := read.recv(65536):
                if count:
                    self.received += len(data)
                write.sendall(data)
        with contextlib.suppress(OSError):
            write.shutdown(socket.SHUT_WR)

    def close(self) -> None:
        self._listener.close()


@pytest.mark.parametrize(
    ("kind", "table"),
    [
        ("only the seeded rows", None),
        ("ordinary text", "SELECT repeat('job text, ', 400) a FROM generate_series(1, 5000)"),
        (
            "NULLs",  # two bytes each on the wire, none in a row's text
            "SELECT NULL::text a, NULL::int b, NULL::date c, NULL::uuid d, NULL::json e"
            " FROM generate_series(1, 300000)",
        ),
        (
            "line breaks and tabs",  # twice as long on the wire
            "SELECT repeat(E'\\n\\t\\r\\b\\f\\x0B', 500) a FROM generate_series(1, 6000)",
        ),
        ("quotes", "SELECT repeat('\"\\', 500) a FROM generate_series(1, 6000)"),
        (
            "other types",
            "SELECT now() + g * interval '1 s' a, g * 1.1::float8 b, decode(md5(g::text), 'hex') c,"
            " ARRAY[g::text, NULL, 'a b'] d, jsonb_build_object('k', E'l\\n', 'n', null) e, 'é'::text f"
            " FROM generate_series(1, 40000) g",
        ),
        ("very short rows", "SELECT ''::text a FROM generate_series(1, 400000)"),
    ],
)
def test_the_price_of_a_backup_is_never_below_what_the_server_sent(
    source, pg_engine, tmp_path, owner_key, kind, table
) -> None:
    """Counts every byte of every connection: role checks, checksums, snapshot and dump."""
    if table:
        with pg_engine.begin() as connection:
            connection.exec_driver_sql(f"CREATE TABLE transfer_probe AS {table}")
            connection.exec_driver_sql(f"GRANT SELECT ON transfer_probe TO {ROLE}")
    meter, recorded = Meter(source), []
    try:
        result = create(meter.url, tmp_path, owner_key[1], record=recorded.append)
    finally:
        meter.close()
        with pg_engine.begin() as connection:
            connection.exec_driver_sql("DROP TABLE IF EXISTS transfer_probe")
    rows_mb = result["transfer_mb"] - backup_drill.FIXED_TRANSFER_MB
    sent_mb = meter.received / backup_drill.MB
    assert sent_mb > 1  # the relay really was in between
    assert sent_mb * 1.03 <= result["transfer_mb"], kind  # with room to spare
    # The rows are bounded by themselves. The fixed part is for the catalogue queries and
    # must stay more than half unused, or it would hide a bound that is too low.
    assert sent_mb <= rows_mb + backup_drill.FIXED_TRANSFER_MB * 0.4, kind
    assert rows_mb <= sent_mb * 7, kind  # and not so far above that backups stop for nothing
    assert recorded == [backup_drill.FIXED_TRANSFER_MB, result["transfer_mb"]]


def test_only_one_backup_runs_at_a_time_wherever_it_was_started(
    source, tmp_path, owner_key, monkeypatch
) -> None:
    """GitHub queues runs of one repository. This holds between any two machines."""
    first_is_dumping, finish = threading.Event(), threading.Event()
    real_run, outcome = recovery._run, {}

    def slow_dump(argv: list[str], url: str) -> None:
        first_is_dumping.set()
        assert finish.wait(30)
        real_run(argv, url)

    monkeypatch.setattr(recovery, "_run", slow_dump)

    def first() -> None:
        outcome.update(create(source, tmp_path / "first", owner_key[1]))

    (tmp_path / "first").mkdir()
    (tmp_path / "second").mkdir()
    thread = threading.Thread(target=first)
    thread.start()
    try:
        assert first_is_dumping.wait(30)
        recorded: list[int] = []
        with pytest.raises(recovery.RecoveryError, match="another backup .* still running"):
            create(source, tmp_path / "second", owner_key[1], record=recorded.append)
        assert recorded == [backup_drill.FIXED_TRANSFER_MB]  # refused before any row was read
        assert leftovers(tmp_path / "second") == []
    finally:
        finish.set()
        thread.join(60)
    assert outcome["ok"]
    monkeypatch.setattr(recovery, "_run", real_run)
    assert create(source, tmp_path / "second", owner_key[1])["ok"]  # and the lock is free again


def test_a_failed_dump_or_encryption_leaves_nothing_behind(
    source, tmp_path, owner_key, monkeypatch
) -> None:
    plain = tmp_path / "plain"  # the only place for temporary files in this test
    plain.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(plain))
    with pytest.raises(backup_drill.DrillError, match="encryption failed"):
        create(source, tmp_path, "age1notarealkey")
    assert leftovers(tmp_path) == []

    def broken(argv: list[str], _url: str) -> None:
        Path(argv[-1].split("=", 1)[1]).write_bytes(b"half a dump")
        assert len(list(plain.iterdir())) == 1
        raise recovery.ToolError("pg_dump failed: server closed the connection unexpectedly")

    monkeypatch.setattr(recovery, "_run", broken)
    with pytest.raises(recovery.ToolError):
        create(source, tmp_path, owner_key[1])
    assert leftovers(tmp_path) == [] and list(plain.iterdir()) == []


def damage(tmp_path: Path, change: str, key: Path, public: str) -> None:
    out = tmp_path / "out"
    (dump,) = out.glob("*.dump.age")
    (manifest,) = out.glob("*.manifest.json.age")
    if change == "truncated":
        dump.write_bytes(dump.read_bytes()[:-2000])
    elif change == "one flipped byte":
        data = bytearray(dump.read_bytes())
        data[len(data) // 2] ^= 1
        dump.write_bytes(bytes(data))
    elif change == "missing manifest":
        manifest.unlink()
    elif change == "another dump":  # valid and decryptable, but not the one described
        plain = backup_drill.decrypt(dump, key, tmp_path / "other.dump")
        plain.write_bytes(plain.read_bytes() + b"\0")
        drill_public = subprocess.run(
            ["age-keygen", "-y", str(tmp_path / "drill.key")], capture_output=True, text=True
        ).stdout.strip()
        shutil.move(backup_drill.encrypt(plain, [public, drill_public]), dump)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("truncated", "could not be opened"),
        ("one flipped byte", "could not be opened"),
        ("missing manifest", "one stored dump, one rows file and one manifest"),
        ("another dump", "checksum mismatch"),
    ],
)
def test_a_damaged_stored_backup_fails_the_drill(
    source, tmp_path, owner_key, change, message
) -> None:
    create(source, tmp_path, owner_key[1])
    damage(tmp_path, change, *owner_key)
    with restore_check() as target:
        with pytest.raises(backup_drill.DrillError, match=message):
            backup_drill.drill(tmp_path / "out", tmp_path / "drill.key", target)
        with create_engine(target).connect() as connection:
            assert list(connection.execute(recovery.TABLES)) == []  # never restored
    assert not (tmp_path / "drill.key").exists()


def test_a_restore_that_lost_or_changed_rows_is_reported_without_counts(
    source, tmp_path, owner_key, monkeypatch
) -> None:
    create(source, tmp_path, owner_key[1])
    real_restore = recovery.restore

    def lossy(dump: Path, target: str) -> None:
        real_restore(dump, target)
        with create_engine(target).begin() as connection:
            connection.execute(text("DELETE FROM source_run_rejections"))
            connection.execute(
                text(
                    "UPDATE jobs SET title = title || '!' WHERE id = (SELECT min(id::text)::uuid FROM jobs)"
                )
            )

    monkeypatch.setattr(recovery, "restore", lossy)
    with restore_check() as target, pytest.raises(backup_drill.DrillError) as caught:
        backup_drill.drill(tmp_path / "out", tmp_path / "drill.key", target)
    assert "tables: jobs, source_run_rejections" in str(caught.value)
    assert "rows" not in str(caught.value)


def test_the_command_line_hides_what_database_errors_quote(
    source, tmp_path, owner_key, monkeypatch, capsys
) -> None:
    monkeypatch.setenv("BACKUP_DATABASE_URL", source.replace("backup-test-only", "wrong-pw"))
    monkeypatch.setenv("BACKUP_AGE_RECIPIENTS", owner_key[1])
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/backups")
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_RUN_ID", "7")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    repositories = [github(now=datetime.now(UTC)) for _ in range(2)]  # each run closes its own
    monkeypatch.setattr(backup_drill, "Repository", lambda *_a: repositories.pop())
    argv = ["create", str(tmp_path / "out"), "--drill-key", str(tmp_path / "drill.key")]

    assert backup_drill.main(argv) == 1
    assert json.loads(capsys.readouterr().err) == {
        "ok": False,
        "error": "create: the database refused the user name or password",
        "newest_verified_backup_days": None,  # nothing to restore from: the reader must know
    }
    assert (tmp_path / "output").read_text() == "transfer_mb=5\n"  # for the workflow's record

    monkeypatch.setenv("BACKUP_DATABASE_URL", source)
    quoting = recovery.ToolError("pg_restore failed: DETAIL: Key (email)=(ada@example.com) exists")
    monkeypatch.setattr(recovery, "backup", lambda *_a, **_k: (_ for _ in ()).throw(quoting))
    assert backup_drill.main(argv) == 1
    captured = capsys.readouterr()
    assert "ada@example.com" not in captured.out + captured.err and "withheld" in captured.err

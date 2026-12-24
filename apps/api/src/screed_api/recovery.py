"""Database backup, restore and integrity verification (Batch 8).

    python -m screed_api.recovery backup  FILE            # pg_dump of DATABASE_DIRECT_URL
    python -m screed_api.recovery backup  FILE --user-data   # without the job catalogue
    python -m screed_api.recovery restore FILE   # into $SCREED_RESTORE_TARGET_URL (empty)
    python -m screed_api.recovery verify  [--manifest FILE.manifest.json]
    python -m screed_api.recovery fingerprint

``--url`` is only for disposable test databases: other programs can read arguments.

Commands:
* ``backup`` writes a PostgreSQL custom-format dump (``pg_dump -Fc``) plus
  ``FILE.manifest.json``, both from one exported snapshot, so they describe the
  same instant even while the application keeps writing. The manifest holds the migration revision, per-table
  row counts and checksums, and the constraint and index catalogue. It contains
  hashes and counts only, never row data.
* ``backup --user-data`` is what the daily backup makes (``backup_scope``): tables copied
  in part go to ``FILE.rows.gz``, from the same snapshot.
* ``restore`` loads a dump into an **empty** database, in a single transaction
  (all or nothing), and leaves it **read-only** until ``screed_api.after_restore`` has
  dealt with old sessions, passwords and deleted accounts. It refuses a database that
  already has tables. Replacing
  a live database is a separate, owner-approved operation (docs/RECOVERY.md),
  never something this tool does.
* ``verify`` checks a database:
  - its migration state;
  - that every constraint is validated;
  - foreign keys with no orphans;
  - no duplicate values under primary-key or unique constraints.

  Given a manifest, it also checks that schema and data match the backup
  exactly.

Credentials never appear on a command line or in output. The URL is split into
libpq environment variables (``PGPASSWORD`` and others) for the child process.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from datetime import UTC
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, make_url

from screed_api import backup_scope
from screed_api.db.migration_state import expected_migration_head, migration_state
from screed_api.db.session import normalize_postgres_url


class RecoveryError(RuntimeError):
    """A refused or failed recovery step (message is safe to print)."""


class ToolError(RecoveryError):
    """pg_dump or pg_restore failed. The message quotes the tool, which can name the
    server or repeat a row's values: fine on an operator's screen, not in a CI log."""


# -- connection helpers -------------------------------------------------------------------


def libpq_env(url: str) -> dict[str, str]:
    """libpq environment for ``url``; the password goes only into PGPASSWORD."""
    parsed = make_url(normalize_postgres_url(url))
    env = {
        "PGHOST": parsed.host or "localhost",
        "PGPORT": str(parsed.port or 5432),
        "PGDATABASE": parsed.database or "",
        "PGUSER": parsed.username or "",
    }
    if parsed.password:
        env["PGPASSWORD"] = parsed.password
    sslmode = parsed.query.get("sslmode")
    if sslmode:
        env["PGSSLMODE"] = sslmode if isinstance(sslmode, str) else sslmode[0]
    return env


def _tool(name: str) -> str:
    """``name`` from ``$SCREED_PG_BIN_DIR`` when set (e.g. /usr/lib/postgresql/16/bin), else PATH."""
    directory = os.environ.get("SCREED_PG_BIN_DIR")
    path = shutil.which(name, path=directory) if directory else shutil.which(name)
    if path is None:
        raise RecoveryError(f"{name} is not installed (PostgreSQL client tools are required)")
    return path


def _client_major(tool: str) -> int:
    output = subprocess.run([tool, "--version"], capture_output=True, text=True, check=False).stdout
    match = re.search(r"(\d+)(?:\.\d+)?", output)
    if match is None:
        raise RecoveryError(f"could not read the version of {Path(tool).name}")
    return int(match.group(1))


def _server_major(url: str) -> int:
    engine = _connect(url)
    try:
        with engine.connect() as connection:
            return int(connection.execute(text("SHOW server_version_num")).scalar()) // 10000
    finally:
        engine.dispose()


def _require_matching_client(tool: str, url: str) -> None:
    """Refuse before starting when client and server major versions differ.

    A newer pg_dump writes settings an older server rejects (for example
    ``transaction_timeout`` from version 17 on a 16 server), which would only
    surface part-way through a restore. Neon also advises matching versions.
    """
    client, server = _client_major(tool), _server_major(url)
    if client != server:
        raise RecoveryError(
            f"{Path(tool).name} is version {client} but the server is version {server}; "
            "use client tools of the same major version (set SCREED_PG_BIN_DIR)"
        )


def _run(argv: list[str], url: str) -> None:
    env = {**os.environ, **libpq_env(url)}
    result = subprocess.run(argv, env=env, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        detail = (result.stderr or "").strip().splitlines()[-3:]
        raise ToolError(f"{Path(argv[0]).name} failed: {' | '.join(detail)}")


def _connect(url: str):  # noqa: ANN202
    return create_engine(normalize_postgres_url(url), pool_pre_ping=False)


# -- catalogue and fingerprints -----------------------------------------------------------

TABLES = text(
    """
    SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') ORDER BY c.relname
    """
)
TABLE_WIDTHS = text(
    """
    SELECT c.relname, c.relnatts FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
    """
)
CONSTRAINTS = text(
    """
    SELECT c.conrelid::regclass::text AS tbl, c.conname, c.contype, c.convalidated
    FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace
    WHERE n.nspname = 'public' ORDER BY 1, 2
    """
)
INDEXES = text(
    "SELECT tablename, indexname FROM pg_indexes WHERE schemaname = 'public' ORDER BY 1, 2"
)
KEY_COLUMNS = text(
    """
    SELECT c.conname, c.contype, c.conrelid::regclass::text AS tbl,
           c.confrelid::regclass::text AS ref,
           array_agg(a.attname ORDER BY k.ord) AS cols,
           array_agg(af.attname ORDER BY k.ord) FILTER (WHERE af.attname IS NOT NULL) AS refcols
    FROM pg_constraint c
    JOIN pg_namespace n ON n.oid = c.connamespace
    CROSS JOIN LATERAL unnest(c.conkey, coalesce(c.confkey, c.conkey))
         WITH ORDINALITY AS k(col, fcol, ord)
    JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.col
    LEFT JOIN pg_attribute af ON c.contype = 'f' AND af.attrelid = c.confrelid
         AND af.attnum = k.fcol
    WHERE n.nspname = 'public' AND c.contype IN ('f', 'p', 'u')
    GROUP BY c.conname, c.contype, c.conrelid, c.confrelid
    ORDER BY tbl, c.conname
    """
)


def _ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _revision(connection: Connection) -> str | None:
    if not connection.execute(text("SELECT to_regclass('alembic_version') IS NOT NULL")).scalar():
        return None
    return connection.execute(text("SELECT version_num FROM alembic_version")).scalar()


#: Checksums are only comparable within one version of the method below.
FINGERPRINT_VERSION = 2

#: Settings that change how a row prints. Without them, a correct restore on a
#: server with another time zone or language would look different.
CANONICAL_SETTINGS = {
    "TimeZone": "UTC",
    "DateStyle": "ISO, YMD",
    "IntervalStyle": "postgres",
    "extra_float_digits": "1",
    "bytea_output": "hex",
    # The snapshot's owner sits idle while pg_dump runs (Neon's default ends it after
    # 5 min). Not unlimited: a killed run must not hold the lock and the compute awake.
    "idle_in_transaction_session_timeout": "30min",
    "statement_timeout": "0",
}


def _begin_snapshot(connection: Connection) -> None:
    """Everything read on ``connection`` from here on is one consistent, read-only view."""
    connection.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    for name, value in CANONICAL_SETTINGS.items():
        connection.execute(text("SELECT set_config(:n, :v, true)"), {"n": name, "v": value})


#: Characters ``COPY`` writes as two bytes and a row's text form as one.
_COPY_ESCAPED = "E'\\b\\f\\n\\r\\t\\x0B'"


def _fingerprint(
    connection: Connection, conditions: dict[str, str] | None = None
) -> dict[str, Any]:
    """Checksums, and an upper bound for what a backup will receive as rows.

    ``conditions``: tables of which only some rows count (``backup_scope``).

    Everything is computed inside the database: only one short line per table is
    transferred. The bound per row is its text form (which already doubles quotes and
    backslashes, as COPY does at most), one more byte for each other character COPY
    escapes, 8 per column (``\\N`` for NULL is 2; a time zone offset at most 6 longer
    than UTC's) and 8 for the newline and the protocol's 5-byte message header.
    """
    widths = dict(connection.execute(TABLE_WIDTHS).all())
    tables: dict[str, Any] = {}
    total = 0
    for (name,) in connection.execute(TABLES).all():
        where = (conditions or {}).get(name, "true")
        rows, size, digest = connection.execute(
            text(
                "SELECT count(*), coalesce(sum(2 * octet_length(r)"  # noqa: S608
                f" - octet_length(translate(r, {_COPY_ESCAPED}, ''))), 0), "
                "md5(coalesce(string_agg(r, E'\\n' ORDER BY r COLLATE \"C\"), ''))"
                f" FROM (SELECT t::text AS r FROM {_ident(name)} t WHERE {where} OFFSET 0) s"
            )
        ).one()
        tables[name] = {"rows": rows, "md5": digest}
        total += int(size) + rows * (8 * widths[name] + 8)
    return {
        "version": FINGERPRINT_VERSION,
        "revision": _revision(connection),
        "tables": tables,
        "constraints": [
            [tbl, name, kind] for tbl, name, kind, _ in connection.execute(CONSTRAINTS)
        ],
        "indexes": [list(row) for row in connection.execute(INDEXES)],
        #: Upper bound of the rows a dump transfers (it is compressed only on arrival).
        "copy_bytes": total,
    }


def fingerprint(url: str) -> dict[str, Any]:
    """Revision, per-table row count and checksum, constraints and indexes.

    The checksum is md5 over every row's text form in byte order, printed with
    fixed settings, so equal fingerprints mean equal contents on any server. It
    reads every row: meant for verification of a backup or restore, not for
    routine monitoring.
    """
    engine = _connect(url)
    try:
        with engine.connect() as connection:
            _begin_snapshot(connection)
            return _fingerprint(connection)
    finally:
        engine.dispose()


def integrity_report(url: str, *, require_head: bool = True) -> dict[str, Any]:
    """Structural checks that hold for any healthy SCREED database.

    ``require_head=False`` reports the migration state without judging it: a
    backup is not wrong because this checkout is a release older or newer.
    """
    engine = _connect(url)
    problems: list[str] = []
    try:
        with engine.connect() as connection:
            revision = _revision(connection)
            state = migration_state(revision, expected_migration_head())
            if state != "ok" and (require_head or state == "not_migrated"):
                problems.append(f"migration state is {state} (database revision {revision})")
            for tbl, name, kind, valid in connection.execute(CONSTRAINTS):
                if not valid:
                    problems.append(f"constraint {name} on {tbl} ({kind}) is not validated")
            checked = 0
            for name, kind, tbl, ref, cols, refcols in connection.execute(KEY_COLUMNS):
                checked += 1
                table = ".".join(_ident(part) for part in tbl.split("."))
                if kind == "f":
                    parent = ".".join(_ident(part) for part in ref.split("."))
                    not_null = " AND ".join(f"t.{_ident(c)} IS NOT NULL" for c in cols)
                    match = " AND ".join(
                        f"p.{_ident(rc)} = t.{_ident(c)}"
                        for c, rc in zip(cols, refcols, strict=True)
                    )
                    sql = (
                        f"SELECT count(*) FROM {table} t WHERE {not_null} "  # noqa: S608
                        f"AND NOT EXISTS (SELECT 1 FROM {parent} p WHERE {match})"
                    )
                    orphans = connection.execute(text(sql)).scalar()
                    if orphans:
                        problems.append(f"{orphans} orphaned row(s) in {tbl} for {name}")
                else:
                    column_list = ", ".join(_ident(c) for c in cols)
                    not_null = " AND ".join(f"{_ident(c)} IS NOT NULL" for c in cols)
                    sql = (
                        f"SELECT count(*) FROM (SELECT {column_list} FROM {table} "  # noqa: S608
                        f"WHERE {not_null} GROUP BY {column_list} HAVING count(*) > 1) d"
                    )
                    duplicates = connection.execute(text(sql)).scalar()
                    if duplicates:
                        problems.append(f"{duplicates} duplicated key(s) in {tbl} for {name}")
            return {
                "ok": not problems,
                "migration_state": state,
                "revision": revision,
                "keys_checked": checked,
                "problems": problems,
            }
    finally:
        engine.dispose()


def compare(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    """Differences between a backup manifest's fingerprint and a database."""
    if expected.get("version") != actual.get("version"):
        return ["the manifest was made by another checksum version; use the release that made it"]
    differences: list[str] = []
    if expected["revision"] != actual["revision"]:
        differences.append(f"revision {actual['revision']} != {expected['revision']}")
    for name in sorted(set(expected["tables"]) | set(actual["tables"])):
        want, got = expected["tables"].get(name), actual["tables"].get(name)
        if want is None or got is None:
            differences.append(f"table {name} {'missing' if got is None else 'unexpected'}")
        elif want != got:
            differences.append(
                f"table {name}: {got['rows']} rows (expected {want['rows']}), contents differ"
                if want["rows"] == got["rows"]
                else f"table {name}: {got['rows']} rows (expected {want['rows']})"
            )
    for key in ("constraints", "indexes"):
        missing = {tuple(x) for x in expected[key]} - {tuple(x) for x in actual[key]}
        extra = {tuple(x) for x in actual[key]} - {tuple(x) for x in expected[key]}
        differences.extend(f"{key[:-1]} missing: {'/'.join(m)}" for m in sorted(missing))
        differences.extend(f"{key[:-1]} unexpected: {'/'.join(e)}" for e in sorted(extra))
    return differences


# -- operations ---------------------------------------------------------------------------


def manifest_path(dump: Path) -> Path:
    return dump.with_name(dump.name + ".manifest.json")


def rows_path(dump: Path) -> Path:
    """The rows of the tables that are copied in part. Only a user-data backup has one."""
    return dump.with_name(dump.name + ".rows.gz")


def _copy_rows(connection: Connection, conditions: dict[str, str], target: Path) -> None:
    """The chosen rows as ``COPY`` statements that ``psql`` can run."""
    columns = text(
        "SELECT string_agg(quote_ident(attname), ', ' ORDER BY attnum) FROM pg_attribute"
        " WHERE attrelid = to_regclass(:t) AND attnum > 0 AND NOT attisdropped"
        " AND attgenerated = ''"
    )
    with gzip.open(target, "wb") as output, connection.connection.cursor() as cursor:
        for name, where in sorted(conditions.items()):
            listed = connection.scalar(columns, {"t": f"public.{_ident(name)}"})
            table = f"public.{_ident(name)}"
            output.write(f"COPY {table} ({listed}) FROM stdin;\n".encode())
            query = f"COPY (SELECT {listed} FROM {table} WHERE {where}) TO STDOUT"  # noqa: S608
            with cursor.copy(query) as rows:
                for block in rows:
                    output.write(block)
            output.write(b"\\.\n")


#: Held by the snapshot's transaction, so two backups never run at once, wherever
#: they were started. Released when that connection ends, even if its process is killed.
BACKUP_LOCK_KEY = 0x5C9EEDBAC


def backup(
    url: str,
    dump: Path,
    *,
    before_dump: Callable[[dict[str, Any]], None] | None = None,
    user_data_only: bool = False,
) -> dict[str, Any]:
    """Dump ``url`` to ``dump`` and write its manifest. Read-only for the source.

    The checksums and the dump come from one snapshot: this transaction exports
    it and ``pg_dump`` adopts it, so concurrent writes are in both or in neither.
    ``before_dump`` sees the fingerprint first and may raise to stop the transfer.
    ``user_data_only`` leaves out what can be imported again (``backup_scope``).
    """
    if dump.exists() or rows_path(dump).exists():
        raise RecoveryError(f"{dump} already exists; refusing to overwrite a backup")
    pg_dump = _tool("pg_dump")
    _require_matching_client(pg_dump, url)
    engine = _connect(url)
    try:
        with engine.connect() as connection:
            _begin_snapshot(connection)
            if not connection.scalar(
                text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": BACKUP_LOCK_KEY}
            ):
                raise RecoveryError("another backup of this database is still running")
            taken_at, snapshot = connection.execute(
                text("SELECT now(), pg_export_snapshot()")
            ).one()
            try:
                partial = backup_scope.conditions(connection) if user_data_only else {}
            except backup_scope.ScopeError as error:
                raise RecoveryError(str(error)) from None
            before = _fingerprint(connection, partial)
            if before_dump is not None:
                before_dump(before)
            try:
                _run(
                    [
                        pg_dump,
                        "--format=custom",
                        "--no-owner",
                        "--no-privileges",
                        f"--snapshot={snapshot}",
                        "--lock-wait-timeout=60s",
                        *(f"--exclude-table-data=public.{name}" for name in sorted(partial)),
                        f"--file={dump}",
                    ],
                    url,
                )
                if partial:
                    _copy_rows(connection, partial, rows_path(dump))
            except BaseException:  # never leave half a backup behind
                dump.unlink(missing_ok=True)
                rows_path(dump).unlink(missing_ok=True)
                raise
    finally:
        engine.dispose()
    manifest = {
        "created_at": taken_at.astimezone(UTC).isoformat(),
        "format": "pg_dump custom",
        "fingerprint": before,
        "fingerprint_note": "same snapshot as the dump",
        #: Tables of which the backup holds only the rows that user data needs.
        "partial_tables": sorted(partial),
    }
    manifest_path(dump).write_text(json.dumps(manifest, indent=2, sort_keys=True))
    return {"dump": str(dump), "revision": before["revision"], "tables": len(before["tables"])}


def restore(dump: Path, target_url: str) -> dict[str, Any]:
    """Restore into an empty database only (all-or-nothing)."""
    if not dump.is_file():
        raise RecoveryError(f"{dump} does not exist")
    engine = _connect(target_url)
    try:
        with engine.connect() as connection:
            existing = list(connection.execute(TABLES))
    finally:
        engine.dispose()
    if existing:
        raise RecoveryError(
            f"target database already has {len(existing)} table(s); restore only into an "
            "empty database (replacing data is an owner-approved manual step)"
        )
    pg_restore = _tool("pg_restore")
    _require_matching_client(pg_restore, target_url)
    if _is_partial(dump):
        _restore_user_data(pg_restore, dump, target_url)
        return {"restored": str(dump), "job_catalogue": "only the jobs that user data needs"}
    _run(
        [
            pg_restore,
            "--no-owner",
            "--no-privileges",
            "--exit-on-error",
            "--single-transaction",
            f"--dbname={libpq_env(target_url)['PGDATABASE']}",  # name only; no credentials
            str(dump),
        ],
        target_url,
    )
    return {"restored": str(dump)}


def _is_partial(dump: Path) -> bool:
    """Whether this is a user-data backup; refused when its rows are not beside it."""
    manifest, rows = manifest_path(dump), rows_path(dump)
    listed = manifest.is_file() and json.loads(manifest.read_text()).get("partial_tables")
    if listed and not rows.is_file():
        raise RecoveryError(f"{rows.name} is missing: it belongs to this backup")
    return rows.is_file()


def _restore_user_data(pg_restore: str, dump: Path, target_url: str) -> None:
    """Tables, the dump's rows, the chosen rows, then keys: one transaction for all.

    PostgreSQL checks every foreign key at the end, so a row that points at something the
    backup left out makes the restore fail instead of losing it.
    """
    psql = _tool("psql")
    with tempfile.TemporaryDirectory(prefix="screed-plain-") as private:  # mode 0700
        files = []
        for section in ("pre-data", "data", "post-data"):
            files.append(Path(private) / f"{section}.sql")
            _run(
                [
                    pg_restore,
                    "--no-owner",
                    "--no-privileges",
                    f"--section={section}",
                    f"--file={files[-1]}",
                    str(dump),
                ],
                target_url,
            )
        rows = Path(private) / "rows.sql"
        with gzip.open(rows_path(dump), "rb") as packed, rows.open("wb") as plain:
            try:
                shutil.copyfileobj(packed, plain)
            except (OSError, EOFError):
                raise RecoveryError(f"{rows_path(dump).name} is damaged") from None
        files.insert(2, rows)
        _run(
            [
                psql,
                "--no-psqlrc",
                "--quiet",
                "--single-transaction",
                "--set=ON_ERROR_STOP=1",
                f"--output={os.devnull}",
                *(f"--file={file}" for file in files),
            ],
            target_url,
        )


#: Set on a restored database by ``lock`` and taken away by ``screed_api.after_restore``.
READ_ONLY = "default_transaction_read_only"


def lock(url: str) -> None:
    """Make every new session read-only by default: SCREED can sign nobody in, run no
    worker and send nothing until ``screed_api.after_restore`` has run. Not a protection
    against somebody who wants to write: it stops a service connected too early."""
    engine = _connect(url)
    try:
        with engine.begin() as connection:
            name = connection.scalar(text("SELECT current_database()"))
            connection.execute(text(f"ALTER DATABASE {_ident(name)} SET {READ_ONLY} = on"))
    finally:
        engine.dispose()


def verify(url: str, manifest: Path | None = None, *, require_head: bool = True) -> dict[str, Any]:
    report = integrity_report(url, require_head=require_head)
    if manifest is not None:
        expected = json.loads(manifest.read_text())["fingerprint"]
        differences = compare(expected, fingerprint(url))
        report["matches_backup"] = not differences
        report["differences"] = differences
        report["ok"] = report["ok"] and not differences
    return report


# -- command line -------------------------------------------------------------------------


def _default_url() -> str:
    from screed_api.config import get_settings

    settings = get_settings()
    return settings.migration_database_url


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m screed_api.recovery", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    backup_cmd = commands.add_parser("backup", help="dump the database to FILE (+ manifest)")
    backup_cmd.add_argument("file", type=Path)
    backup_cmd.add_argument(
        "--user-data", action="store_true", help="leave out the job catalogue (backup_scope)"
    )
    restore_cmd = commands.add_parser("restore", help="restore FILE into an empty database")
    restore_cmd.add_argument("file", type=Path)
    restore_cmd.add_argument(
        "--target-url",
        default=os.environ.get("SCREED_RESTORE_TARGET_URL"),
        help="empty target database (default: $SCREED_RESTORE_TARGET_URL, which keeps the "
        "password off the command line)",
    )
    verify_cmd = commands.add_parser("verify", help="integrity checks (+ compare to a backup)")
    verify_cmd.add_argument("--url")
    verify_cmd.add_argument("--manifest", type=Path)
    fingerprint_cmd = commands.add_parser("fingerprint", help="print table counts and checksums")
    fingerprint_cmd.add_argument("--url")
    args = parser.parse_args(argv)
    try:
        if args.command == "backup":
            result: dict[str, Any] = backup(
                _default_url(), args.file, user_data_only=args.user_data
            )
        elif args.command == "restore":
            if not args.target_url:
                raise RecoveryError("set SCREED_RESTORE_TARGET_URL or pass --target-url")
            result = restore(args.file, args.target_url)
            lock(args.target_url)
            result["read_only_until"] = "python -m screed_api.after_restore (docs/RECOVERY.md)"
        elif args.command == "verify":
            result = verify(args.url or _default_url(), args.manifest)
        else:
            result = fingerprint(args.url or _default_url())
    except RecoveryError as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())

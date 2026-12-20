"""Database backup, restore and integrity verification (Batch 8).

    python -m screed_api.recovery backup  FILE            # pg_dump of DATABASE_DIRECT_URL
    python -m screed_api.recovery restore FILE   # into $SCREED_RESTORE_TARGET_URL (empty)
    python -m screed_api.recovery verify  --url URL [--manifest FILE.manifest.json]
    python -m screed_api.recovery fingerprint --url URL

Commands:
* ``backup`` writes a PostgreSQL custom-format dump (``pg_dump -Fc``) plus
  ``FILE.manifest.json``. The manifest holds the migration revision, per-table
  row counts and checksums, and the constraint and index catalogue. It contains
  hashes and counts only, never row data.
* ``restore`` loads a dump into an **empty** database, in a single transaction
  (all or nothing). It refuses a database that already has tables. Replacing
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
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, make_url

from screed_api.db.migration_state import expected_migration_head, migration_state
from screed_api.db.session import normalize_postgres_url


class RecoveryError(RuntimeError):
    """A refused or failed recovery step (message is safe to print)."""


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
        # pg_dump/pg_restore errors name objects, not credentials; keep them short.
        detail = (result.stderr or "").strip().splitlines()[-3:]
        raise RecoveryError(f"{Path(argv[0]).name} failed: {' | '.join(detail)}")


def _connect(url: str):  # noqa: ANN202
    return create_engine(normalize_postgres_url(url), pool_pre_ping=False)


# -- catalogue and fingerprints -----------------------------------------------------------

TABLES = text(
    """
    SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') ORDER BY c.relname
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


def fingerprint(url: str) -> dict[str, Any]:
    """Revision, per-table row count and checksum, constraints and indexes.

    The checksum is md5 over every row's text form in sorted order, so equal
    fingerprints mean equal contents. It reads every row: meant for
    verification of a backup or restore, not for routine monitoring.
    """
    engine = _connect(url)
    try:
        with engine.connect() as connection:
            connection.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
            tables: dict[str, Any] = {}
            for (name,) in connection.execute(TABLES):
                rows, digest = connection.execute(
                    text(
                        f"SELECT count(*), md5(coalesce(string_agg(t::text, E'\\n' "  # noqa: S608
                        f"ORDER BY t::text), '')) FROM {_ident(name)} t"
                    )
                ).one()
                tables[name] = {"rows": rows, "md5": digest}
            constraints = [
                [tbl, name, kind] for tbl, name, kind, _ in connection.execute(CONSTRAINTS)
            ]
            indexes = [list(row) for row in connection.execute(INDEXES)]
            return {
                "revision": _revision(connection),
                "tables": tables,
                "constraints": constraints,
                "indexes": indexes,
            }
    finally:
        engine.dispose()


def integrity_report(url: str) -> dict[str, Any]:
    """Structural checks that hold for any healthy SCREED database."""
    engine = _connect(url)
    problems: list[str] = []
    try:
        with engine.connect() as connection:
            revision = _revision(connection)
            state = migration_state(revision, expected_migration_head())
            if state != "ok":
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


def backup(url: str, dump: Path) -> dict[str, Any]:
    """Dump ``url`` to ``dump`` and write its manifest. Read-only for the source."""
    if dump.exists():
        raise RecoveryError(f"{dump} already exists; refusing to overwrite a backup")
    pg_dump = _tool("pg_dump")
    _require_matching_client(pg_dump, url)
    before = fingerprint(url)
    _run(
        [
            pg_dump,
            "--format=custom",
            "--no-owner",
            "--no-privileges",
            "--serializable-deferrable",
            f"--file={dump}",
        ],
        url,
    )
    manifest = {
        "created_at": datetime.now(UTC).isoformat(),
        "format": "pg_dump custom",
        "fingerprint": before,
        "fingerprint_note": "taken just before the dump; equal on a quiescent database",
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


def verify(url: str, manifest: Path | None = None) -> dict[str, Any]:
    report = integrity_report(url)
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
            result: dict[str, Any] = backup(_default_url(), args.file)
        elif args.command == "restore":
            if not args.target_url:
                raise RecoveryError("set SCREED_RESTORE_TARGET_URL or pass --target-url")
            result = restore(args.file, args.target_url)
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

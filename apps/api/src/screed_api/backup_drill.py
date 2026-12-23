"""Automated encrypted backups with a restore check on the runner (D-093).

Runs in a **private** repository (``ops/backup-repository``), never in the
public one, in three steps so that a failed check never costs the backup:

    python -m screed_api.backup_drill create DIR --drill-key FILE  # dump, check, encrypt
    # the workflow stores DIR, then downloads it again
    python -m screed_api.backup_drill drill DIR --drill-key FILE   # decrypt, restore, verify
    python -m screed_api.backup_drill prune                        # retention, only after a pass

* **Consistent:** ``screed_api.recovery`` takes the dump and its checksums from
  one database snapshot.
* **Private:** ``create`` asks GitHub whether the repository is private and stops
  unless the answer is yes. Dump and manifest are encrypted with ``age`` to the
  owner's public keys; the plaintext is deleted before ``create`` returns.
* **Provable:** each run also encrypts to a key made for that run. ``drill`` uses
  it to open the *stored* files, so the check covers encryption and storage too,
  without the owner's private key. The key is deleted with the drill.
* **Isolated:** the drill restores only into ``restore_check`` on the runner itself
  and is not given production's address.
* **Read-only:** ``create`` refuses a database role that can write.
* **Bounded:** a dump that would pass the per-backup or monthly transfer limit is
  refused before it starts, and retention caps number, age and total size.

Logs hold step names and totals only. Errors from the database tools can quote
rows or host names, so they are reduced to a cause (``_cause``).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from screed_api import recovery

DRILL_DATABASE = "restore_check"
ARTIFACT_PREFIX = "screed-backup-"
MB = 1024 * 1024


class DrillError(RuntimeError):
    """A step failed; the message names the step, never a credential, host or row."""


# -- limits ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Limits:
    """Free-plan guards: Neon Free transfers 5 GB a month and suspends the database
    beyond it; GitHub Free stores 500 MB of private artifacts."""

    transfer_mb: int = 100
    monthly_transfer_mb: int = 2500
    keep: int = 14
    #: One encrypted backup, and all of them after retention. Together under 500 MB.
    stored_mb: int = 100
    total_stored_mb: int = 300
    max_age_days: int = 35

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Limits:
        """Settings may tighten or loosen within a ceiling that still fits the plans."""
        env = dict(os.environ) if env is None else env

        def number(name: str, default: int, ceiling: int) -> int:
            raw = env.get(name, "").strip()
            if not raw:
                return default
            if not raw.isdecimal() or not 1 <= int(raw) <= ceiling:
                raise DrillError(f"configuration: {name} must be a number from 1 to {ceiling}")
            return int(raw)

        return cls(
            transfer_mb=number("SCREED_BACKUP_MAX_TRANSFER_MB", cls.transfer_mb, 500),
            monthly_transfer_mb=number(
                "SCREED_BACKUP_MONTHLY_TRANSFER_MB", cls.monthly_transfer_mb, 3500
            ),
            keep=number("SCREED_BACKUP_KEEP", cls.keep, 35),
        )

    def check_transfer(self, size: int, runs_this_month: int) -> None:
        """Refuse a dump before it starts. Every run this month counts as one this size."""
        if size > self.transfer_mb * MB:
            raise DrillError(
                "limit: this backup would transfer more than SCREED_BACKUP_MAX_TRANSFER_MB"
            )
        if size * max(runs_this_month, 1) > self.monthly_transfer_mb * MB:
            raise DrillError(
                "limit: this month's backups would pass SCREED_BACKUP_MONTHLY_TRANSFER_MB"
            )


# -- the private repository ------------------------------------------------------------------


class Repository:
    """The GitHub repository this workflow runs in. Errors carry the step and status only."""

    def __init__(
        self,
        name: str,
        token: str,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", name):
            raise DrillError("configuration: GITHUB_REPOSITORY is not owner/name")
        self.name = name
        self.http = httpx.Client(
            base_url="https://api.github.com",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            timeout=30,
            transport=transport,
        )

    def _call(self, step: str, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            response = self.http.request(method, f"/repos/{self.name}{path}", **kwargs)
        except httpx.HTTPError as error:
            raise DrillError(f"github {step}: {type(error).__name__}") from None
        if response.status_code >= 300:
            raise DrillError(f"github {step}: HTTP {response.status_code}")
        body = response.json() if response.content else {}
        return body if isinstance(body, dict) else {}

    def _pages(self, step: str, path: str, key: str, **params: Any) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for page in range(1, 21):
            batch = self._call(step, "GET", path, params={**params, "per_page": 100, "page": page})
            items += batch.get(key, [])
            if len(batch.get(key, [])) < 100:
                return items
        raise DrillError(f"github {step}: too many results")

    def require_private(self) -> None:
        """Stop unless GitHub says, right now, that nobody else can read this repository."""
        body = self._call("repository check", "GET", "")
        if body.get("private") is not True or body.get("visibility", "private") != "private":
            raise DrillError("privacy: backups may only be made in a private repository")

    def runs_since(self, start: datetime) -> int:
        """Attempts (this one included) that may have transferred data since ``start``."""
        runs = self._pages(
            "run count", "/actions/runs", "workflow_runs", created=f">={start:%Y-%m-%d}"
        )
        return sum(
            int(run.get("run_attempt") or 1) for run in runs if run.get("conclusion") != "skipped"
        )

    def backups(self) -> list[dict[str, Any]]:
        found = self._pages("list backups", "/actions/artifacts", "artifacts")
        return [
            a
            for a in found
            if str(a.get("name", "")).startswith(ARTIFACT_PREFIX) and not a.get("expired")
        ]

    def delete(self, artifact: dict[str, Any]) -> None:
        self._call("delete backup", "DELETE", f"/actions/artifacts/{artifact['id']}")

    def close(self) -> None:
        self.http.close()


# -- the source database ---------------------------------------------------------------------

_WRITE_CHECK = text(
    """
    SELECT r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolbypassrls
        OR pg_catalog.pg_get_userbyid(d.datdba) = current_user
        OR has_schema_privilege('public', 'CREATE')
        OR EXISTS (
            SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
              AND has_table_privilege(c.oid, 'INSERT, UPDATE, DELETE, TRUNCATE')
        ) AS can_write
    FROM pg_roles r, pg_database d
    WHERE r.rolname = current_user AND d.datname = current_database()
    """
)


def require_safe_source(url: str) -> None:
    """A direct connection as a role that can read and nothing else."""
    if "-pooler" in _location(url)[0]:
        raise DrillError("configuration: use Neon's direct URL, not the pooled one")
    engine = recovery._connect(url)
    try:
        with engine.connect() as connection:
            if connection.execute(_WRITE_CHECK).scalar() is not False:
                raise DrillError(
                    "configuration: the backup role can change data; use the read-only role"
                    " (python -m screed_api.db.roles backup-grants)"
                )
    finally:
        engine.dispose()


# -- integrity and encryption ----------------------------------------------------------------


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dump_tables(dump: Path) -> list[str]:
    """Tables the custom-format dump contains (``pg_restore --list``); proves it is readable."""
    listed = subprocess.run(
        [recovery._tool("pg_restore"), "--list", str(dump)],
        capture_output=True,
        text=True,
        check=False,
    )
    if listed.returncode != 0:
        raise DrillError("integrity: pg_restore could not read the dump")
    tables = sorted(
        {
            line.split()[-2]
            for line in listed.stdout.splitlines()
            if " TABLE DATA " in line and not line.startswith(";")
        }
    )
    if not tables:
        raise DrillError("integrity: the dump holds no table data")
    return tables


def check_integrity(dump: Path, manifest: dict[str, Any]) -> None:
    """The dump is the one the manifest describes, and holds every table in it."""
    if manifest.get("sha256") != sha256(dump):
        raise DrillError("integrity: checksum mismatch")
    missing = set(manifest["fingerprint"]["tables"]) - set(dump_tables(dump))
    if missing:
        raise DrillError(f"integrity: tables missing from the dump: {', '.join(sorted(missing))}")


def _age(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise DrillError(f"{name} is not installed")
    return path


def owner_recipients(value: str) -> list[str]:
    recipients = value.split()
    if any("SECRET" in r.upper() for r in recipients):
        raise DrillError(
            "encryption: BACKUP_AGE_RECIPIENTS holds a PRIVATE key. Treat it as exposed:"
            " make a new pair and store only the public key (age1...)"
        )
    if not recipients or not all(re.fullmatch(r"age1[0-9a-z]+", r) for r in recipients):
        raise DrillError("encryption: BACKUP_AGE_RECIPIENTS must list age1... public keys")
    return recipients


def new_drill_key(path: Path) -> str:
    """A key pair for this run only. Returns the public half; the file is owner-readable."""
    path.unlink(missing_ok=True)
    made = subprocess.run([_age("age-keygen"), "-o", str(path)], capture_output=True, check=False)
    shown = subprocess.run(
        [_age("age-keygen"), "-y", str(path)], capture_output=True, text=True, check=False
    )
    if made.returncode != 0 or shown.returncode != 0:
        raise DrillError("encryption: could not make this run's drill key")
    path.chmod(0o600)
    return shown.stdout.strip()


def encrypt(source: Path, recipients: list[str]) -> Path:
    target = source.with_name(source.name + ".age")
    args = [_age("age"), "--encrypt", "--output", str(target)]
    for recipient in recipients:
        args += ["--recipient", recipient]
    done = subprocess.run([*args, str(source)], capture_output=True, check=False)
    if done.returncode != 0 or not target.is_file():
        target.unlink(missing_ok=True)
        raise DrillError("encryption failed")
    return target


def decrypt(source: Path, key: Path, target: Path) -> Path:
    done = subprocess.run(
        [_age("age"), "--decrypt", "-i", str(key), "-o", str(target), str(source)],
        capture_output=True,
        check=False,
    )
    if done.returncode != 0:
        raise DrillError("decryption: the stored backup could not be opened")
    return target


# -- create ----------------------------------------------------------------------------------


def create(
    url: str,
    directory: Path,
    recipients: list[str],
    drill_key: Path,
    repository: Repository,
    limits: Limits,
    *,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict[str, Any]:
    """An encrypted dump and manifest in ``directory``, and nothing else there."""
    repository.require_private()
    require_safe_source(url)
    month = now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    runs = repository.runs_since(month)

    directory.mkdir(parents=True, exist_ok=True)
    if any(directory.iterdir()):
        raise DrillError("configuration: the backup directory must be empty")
    with tempfile.TemporaryDirectory(prefix="screed-plain-") as private:  # mode 0700
        dump = Path(private) / f"screed-{now():%Y%m%dT%H%M%SZ}.dump"
        recovery.backup(url, dump, before_dump=lambda f: limits.check_transfer(f["bytes"], runs))
        manifest_file = recovery.manifest_path(dump)
        manifest = json.loads(manifest_file.read_text())
        manifest["sha256"] = sha256(dump)
        check_integrity(dump, manifest)
        manifest_file.write_text(json.dumps(manifest, indent=2, sort_keys=True))
        keys = [*recipients, new_drill_key(drill_key)]
        encrypted = [encrypt(dump, keys), encrypt(manifest_file, keys)]
        size = sum(f.stat().st_size for f in encrypted)
        if size > limits.stored_mb * MB:
            raise DrillError(f"limit: the encrypted backup is larger than {limits.stored_mb} MB")
        for file in encrypted:
            shutil.move(file, directory / file.name)
    return {
        "ok": True,
        "stored_mb": round(size / MB, 1),
        "transfer_mb": round(manifest["fingerprint"]["bytes"] / MB, 1),
        "runs_this_month": runs,
    }


# -- drill -----------------------------------------------------------------------------------


def _location(url: str) -> tuple[str, str]:
    parts = urlsplit(url.replace("postgresql+psycopg://", "postgresql://"))
    return (parts.hostname or "").lower(), parts.path.lstrip("/")


def assert_isolated(target_url: str) -> None:
    """Only the runner's own throwaway database. A remote host is refused outright."""
    host, database = _location(target_url)
    if host not in ("localhost", "127.0.0.1", "::1") or "host=" in target_url:
        raise DrillError("isolation: the restore target must be on this machine")
    if database != DRILL_DATABASE:
        raise DrillError(f"isolation: drills restore only into a database named {DRILL_DATABASE}")


def drill(directory: Path, drill_key: Path, target_url: str) -> dict[str, Any]:
    """Open the stored files, restore them on this machine and compare every row."""
    try:
        assert_isolated(target_url)
        dumps, manifests = (
            sorted(directory.glob(p)) for p in ("*.dump.age", "*.manifest.json.age")
        )
        if len(dumps) != 1 or len(manifests) != 1:
            raise DrillError("integrity: expected one stored dump and one manifest")
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="screed-plain-") as private:
            dump = decrypt(dumps[0], drill_key, Path(private) / "restored.dump")
            manifest_file = decrypt(manifests[0], drill_key, Path(private) / "manifest.json")
            check_integrity(dump, json.loads(manifest_file.read_text()))
            recovery.restore(dump, target_url)
            # The checkout may be a release ahead of production: the backup is compared
            # with what was backed up, not with this code's schema.
            report = recovery.verify(target_url, manifest_file, require_head=False)
        if not report["ok"]:
            # Names only: the full report holds row counts.
            tables = sorted(
                {m[1] for d in report["differences"] if (m := re.match(r"table (\w+)", d))}
            )
            raise DrillError(
                f"verification: {len(report['differences'])} difference(s) from the backup and "
                f"{len(report['problems'])} integrity problem(s)"
                + (f"; tables: {', '.join(tables)}" if tables else "")
            )
        return {
            "ok": True,
            "keys_checked": report["keys_checked"],
            "seconds": round(time.monotonic() - started, 1),
        }
    finally:
        drill_key.unlink(missing_ok=True)


# -- retention -------------------------------------------------------------------------------


def to_delete(backups: list[dict[str, Any]], limits: Limits, now: datetime) -> list[dict[str, Any]]:
    """Backups beyond the newest ``keep``, too old, or over the total size. Never the newest."""
    newest_first = sorted(backups, key=lambda a: a["created_at"], reverse=True)
    cutoff = now - timedelta(days=limits.max_age_days)
    doomed, total, over = [], 0, False
    for index, artifact in enumerate(newest_first):
        created = datetime.fromisoformat(str(artifact["created_at"]).replace("Z", "+00:00"))
        total += int(artifact.get("size_in_bytes") or 0)
        over = over or total > limits.total_stored_mb * MB
        if index and (index >= limits.keep or created < cutoff or over):
            doomed.append(artifact)
    return doomed


def prune(repository: Repository, limits: Limits, now: datetime | None = None) -> dict[str, Any]:
    backups = repository.backups()
    doomed = to_delete(backups, limits, now or datetime.now(UTC))
    for artifact in doomed:
        repository.delete(artifact)
    return {"ok": True, "deleted": len(doomed), "kept": len(backups) - len(doomed)}


# -- command line ----------------------------------------------------------------------------


def _need(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise DrillError(f"configuration: {name} is not set")
    return value


#: What a tool's or driver's error means, without repeating it.
_CAUSES = (
    ("password authentication failed", "the database refused the user name or password"),
    ("permission denied", "the backup role may not read every table and sequence"),
    ("lock timeout|canceling statement due to lock", "a table was locked, for example by a deploy"),
    (
        "could not translate|could not connect|refused|timed? ?out|network|resolve|closed the"
        " connection|connection failed",
        "the database could not be reached",
    ),
    ("no space left", "the runner's disk is full"),
)


def _cause(error: Exception) -> str:
    message = str(error).lower()
    for pattern, cause in _CAUSES:
        if re.search(pattern, message):
            return cause
    return f"{type(error).__name__} (details withheld: they can quote data; docs/RECOVERY.md)"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m screed_api.backup_drill")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, about in (
        ("create", "encrypted, integrity-checked backup into DIR"),
        ("drill", "restore the stored backup in DIR on this machine and verify it"),
    ):
        command = commands.add_parser(name, help=about)
        command.add_argument("directory", type=Path)
        command.add_argument("--drill-key", type=Path, required=True)
    commands.add_parser("prune", help="enforce backup retention")
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        if args.command == "drill":
            result = drill(args.directory, args.drill_key, _need("RESTORE_CHECK_URL"))
        else:
            limits = Limits.from_env()
            repository = Repository(_need("GITHUB_REPOSITORY"), _need("GITHUB_TOKEN"))
            try:
                if args.command == "prune":
                    result = prune(repository, limits)
                else:
                    result = create(
                        _need("BACKUP_DATABASE_URL"),
                        args.directory,
                        owner_recipients(_need("BACKUP_AGE_RECIPIENTS")),
                        args.drill_key,
                        repository,
                        limits,
                    )
            finally:
                repository.close()
    except DrillError as error:
        reason = str(error)
    except (recovery.ToolError, SQLAlchemyError, OSError) as error:
        reason = f"{args.command}: {_cause(error)}"
    except recovery.RecoveryError as error:  # the tool's own refusals: no data in them
        reason = str(error)
    except Exception as error:  # noqa: BLE001 - a traceback could carry a URL or a row
        reason = f"{args.command}: unexpected {type(error).__name__}"
    else:
        print(json.dumps(result, sort_keys=True))
        return 0
    print(json.dumps({"ok": False, "error": reason}), file=sys.stderr)
    return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

"""Automated encrypted backups with a restore check on the runner (D-095).

Runs in a **private** repository (``ops/backup-repository``), never in the
public one, in three steps so that a failed check never costs the backup:

    python -m screed_api.backup_drill create DIR --drill-key FILE  # dump, check, encrypt
    # the workflow stores DIR, then downloads it again
    python -m screed_api.backup_drill drill DIR --drill-key FILE   # decrypt, restore, verify
    python -m screed_api.backup_drill prune                        # retention, only after a pass

* **User data only:** the job catalogue is left out except for the jobs that user data
  refers to, so the size follows the users, not the feed (``backup_scope``, D-098).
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
* **Cannot change SCREED's data:** ``create`` refuses a database role with any
  privilege to do so. What PostgreSQL still allows it is in docs/SECURITY.md.
* **Bounded:** a dump that would pass the per-backup or the 31-day transfer limit is
  refused before it starts. The price of a run is an upper bound, and a run without a
  record counts as the largest one allowed.
  Long before a limit is reached, ``create`` asks for the early warning.
* **Retention** deletes only after a restore passed, and only a backup that was
  restored can take the place of another.

Logs hold step names and totals only. Errors from the database tools can quote
rows or host names, so they are reduced to a cause (``_cause``).
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import math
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
MB = 1024 * 1024

#: Artifacts a run stores, each named after the run and its attempt: the encrypted
#: backup, proof that it was restored, and what the attempt transferred from Neon.
BACKUP_NAME = re.compile(r"screed-backup-(\d+)-(\d+)")
VERIFIED_NAME = re.compile(r"screed-verified-(\d+)-(\d+)")
TRANSFER_NAME = re.compile(r"screed-transfer-(\d+)-(\d+)-(\d+)")

#: A backup is priced above anything it can transfer: the rows' upper bound
#: (``recovery._fingerprint``), 5% for encryption on the way, and this for the
#: catalogue queries of pg_dump and of the checks (about 1.5 MB measured).
FIXED_TRANSFER_MB = 5
#: Every 31 days, so whichever day Neon's month starts, no month can hold more.
WINDOW = timedelta(days=31)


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
    #: How long GitHub keeps a stored backup. ``prune`` deletes at ``max_age_days``, but
    #: only while newer ones work: after weeks of failures the last good one is still there.
    stored_days: int = 90
    #: Early warning once a daily backup would use this share of a limit.
    warn_share: float = 0.5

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

    def check_transfer(self, cost_mb: int, spent_mb: int) -> None:
        """Refuse a dump before it starts. ``spent_mb``: the last 31 days without this run."""
        if cost_mb > self.transfer_mb:
            raise DrillError(
                "limit: this backup would transfer more than SCREED_BACKUP_MAX_TRANSFER_MB"
            )
        if spent_mb + cost_mb > self.monthly_transfer_mb:
            raise DrillError(
                "limit: 31 days of backups would pass SCREED_BACKUP_MONTHLY_TRANSFER_MB"
            )

    def near(self, cost_mb: int) -> bool:
        """Whether backups this size, daily, use so much of a limit that somebody should
        decide now, while they still work."""
        return (
            cost_mb > self.transfer_mb * self.warn_share
            or cost_mb * WINDOW.days > self.monthly_transfer_mb * self.warn_share
        )


def transfer_cost_mb(copy_bytes: int) -> int:
    """At least what Neon counts for a whole run, in whole MB."""
    return math.ceil(copy_bytes * 1.05 / MB) + FIXED_TRANSFER_MB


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
                if len(items) < int(batch.get("total_count") or 0):
                    raise DrillError(f"github {step}: incomplete list")
                return items
        raise DrillError(f"github {step}: too many results")

    def require_private(self) -> None:
        """Stop unless GitHub says, right now, that nobody else can read this repository."""
        body = self._call("repository check", "GET", "")
        if body.get("private") is not True or body.get("visibility", "private") != "private":
            raise DrillError("privacy: backups may only be made in a private repository")

    def artifacts(self) -> list[dict[str, Any]]:
        return self._pages("list artifacts", "/actions/artifacts", "artifacts")

    def spent_mb(self, now: datetime, this_run: tuple[int, int], unknown_mb: int) -> int:
        """What every other attempt of the last 31 days transferred, at most.

        An attempt that left no record (still running, killed, or its record is gone)
        is priced at the most a backup may transfer, never at nothing.
        """
        known: dict[tuple[int, int], int] = {}
        for artifact in self.artifacts():
            if m := TRANSFER_NAME.fullmatch(str(artifact.get("name", ""))):
                key = (int(m[1]), int(m[2]))
                known[key] = max(known.get(key, 0), int(m[3]))
        unknown_mb = max([unknown_mb, *known.values()])
        start = now - WINDOW
        # GitHub allows a run to be repeated for 30 days, so look back that much further.
        since = start - timedelta(days=31)
        total = 0
        for run in self._pages(
            "list runs", "/actions/runs", "workflow_runs", created=f">={since:%Y-%m-%d}"
        ):
            attempts = int(run.get("run_attempt") or 1)
            if run.get("conclusion") == "skipped" and attempts == 1:
                continue  # switched off: it never started
            if run.get("updated_at") and _time(run["updated_at"]) < start:
                continue
            total += sum(
                known.get((run["id"], n), unknown_mb)
                for n in range(1, attempts + 1)
                if (run["id"], n) != this_run
            )
        return total

    def delete(self, artifact: dict[str, Any]) -> None:
        self._call("delete backup", "DELETE", f"/actions/artifacts/{artifact['id']}")

    def close(self) -> None:
        self.http.close()


# -- the source database ---------------------------------------------------------------------

#: Every way a role could change something that outlives its session. Each query
#: answers "can the connected role do this?" from the catalogue, so grants to PUBLIC,
#: to one column or through a membership count like any other.
_ME = "(SELECT oid FROM pg_roles WHERE rolname = current_user)"
_EXCESS = {
    "has an administrative attribute": """
        SELECT rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls OR rolreplication
        FROM pg_roles WHERE rolname = current_user""",
    # Also covers SET ROLE into a role whose privileges are not inherited.
    "is a member of another role": f"""
        SELECT EXISTS (SELECT 1 FROM pg_auth_members WHERE member = {_ME})""",
    "owns a database object": f"""
        SELECT EXISTS (SELECT 1 FROM pg_shdepend WHERE deptype = 'o'
            AND refclassid = 'pg_authid'::regclass AND refobjid = {_ME})""",
    "can create schemas or extensions": """
        SELECT bool_or(has_database_privilege(oid, 'CREATE')) FROM pg_database""",
    "can create temporary tables": """
        SELECT has_database_privilege(current_database(), 'TEMPORARY')""",
    "can create objects in a schema": """
        SELECT bool_or(has_schema_privilege(oid, 'CREATE')) FROM pg_namespace""",
    # pg_settings is a view every role may "update": it changes its own session only.
    "can change a table": """
        SELECT bool_or(
            has_table_privilege(oid, 'INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')
            OR has_any_column_privilege(oid, 'INSERT, UPDATE, REFERENCES'))
        FROM pg_class WHERE relkind IN ('r', 'p', 'v', 'm', 'f')
            AND oid <> 'pg_catalog.pg_settings'::regclass""",
    "can change a sequence": """
        SELECT coalesce(bool_or(CASE WHEN relkind = 'S'
            THEN has_sequence_privilege(oid, 'USAGE, UPDATE') END), false) FROM pg_class""",
    "can run a function with its owner's rights": """
        SELECT EXISTS (SELECT 1 FROM pg_proc
            WHERE prosecdef AND has_function_privilege(oid, 'EXECUTE'))""",
    "can use a foreign server": """
        SELECT EXISTS (SELECT 1 FROM pg_foreign_server WHERE has_server_privilege(oid, 'USAGE'))
            OR EXISTS (SELECT 1 FROM pg_foreign_data_wrapper
                       WHERE has_foreign_data_wrapper_privilege(oid, 'USAGE'))""",
    "can change a server setting": """
        SELECT EXISTS (SELECT 1 FROM pg_parameter_acl
            WHERE has_parameter_privilege(parname, 'SET, ALTER SYSTEM'))""",
    "is not read-only by default": """
        SELECT current_setting('default_transaction_read_only') <> 'on'""",
}

#: What the backup would transfer or store without checking it.
_UNCOVERED = {
    # PostgreSQL lets every role create large objects, and on Neon only Neon could take
    # that away. SCREED has none, so one that appears is a mistake or a misuse.
    "large objects": "SELECT EXISTS (SELECT 1 FROM pg_largeobject_metadata)",
    "tables outside the public schema": """
        SELECT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relkind IN ('r', 'p', 'm') AND n.nspname !~ '^pg_'
              AND n.nspname NOT IN ('public', 'information_schema'))""",
}


def require_safe_source(url: str) -> None:
    """A direct connection as a role without any privilege we could take away but reading
    (docs/SECURITY.md, "The backup role"), to a database whose whole contents the checksums and the transfer estimate cover."""
    if "-pooler" in _location(url)[0]:
        raise DrillError("configuration: use Neon's direct URL, not the pooled one")
    engine = recovery._connect(url)
    try:
        with engine.connect() as connection:
            # Anything but a clear "no" counts as a yes.
            excess = [k for k, sql in _EXCESS.items() if connection.scalar(text(sql)) is not False]
            if excess:
                raise DrillError(
                    f"configuration: the backup role {', '.join(excess)}; if nobody changed"
                    " it on purpose, its password may be stolen (docs/RECOVERY.md, section 7)"
                )
            found = [
                k for k, sql in _UNCOVERED.items() if connection.scalar(text(sql)) is not False
            ]
            if found:
                raise DrillError(
                    f"coverage: the database has {' and '.join(found)}, which the backup does"
                    " not check (docs/RECOVERY.md)"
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
    """The files are the ones the manifest describes, and hold every table in it."""
    rows = recovery.rows_path(dump)
    if manifest.get("sha256") != sha256(dump) or manifest.get("rows_sha256") != sha256(rows):
        raise DrillError("integrity: checksum mismatch")
    in_rows = set(manifest["partial_tables"])
    missing = set(manifest["fingerprint"]["tables"]) - set(dump_tables(dump)) - in_rows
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
    this_run: tuple[int, int],
    record: Callable[[int], None],
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict[str, Any]:
    """The encrypted dump, rows and manifest in ``directory``, and nothing else there.

    ``record`` is told what this attempt transfers, in MB, *before* each transfer, so
    a run that dies in the middle is still counted.
    """
    repository.require_private()
    directory.mkdir(parents=True, exist_ok=True)
    if any(directory.iterdir()):
        raise DrillError("configuration: the backup directory must be empty")
    spent = repository.spent_mb(now(), this_run, limits.transfer_mb)
    limits.check_transfer(FIXED_TRANSFER_MB, spent)  # without touching the database
    record(FIXED_TRANSFER_MB)
    require_safe_source(url)

    def before_dump(fingerprint: dict[str, Any]) -> None:
        cost = transfer_cost_mb(fingerprint["copy_bytes"])
        limits.check_transfer(cost, spent)
        record(cost)

    with tempfile.TemporaryDirectory(prefix="screed-plain-") as private:  # mode 0700
        dump = Path(private) / f"screed-{now():%Y%m%dT%H%M%SZ}.dump"
        recovery.backup(url, dump, before_dump=before_dump, user_data_only=True)
        manifest_file = recovery.manifest_path(dump)
        manifest = json.loads(manifest_file.read_text())
        manifest["sha256"] = sha256(dump)
        manifest["rows_sha256"] = sha256(recovery.rows_path(dump))
        check_integrity(dump, manifest)
        manifest_file.write_text(json.dumps(manifest, indent=2, sort_keys=True))
        keys = [*recipients, new_drill_key(drill_key)]
        encrypted = [
            encrypt(file, keys) for file in (dump, recovery.rows_path(dump), manifest_file)
        ]
        size = sum(f.stat().st_size for f in encrypted)
        if size > limits.stored_mb * MB:
            raise DrillError(f"limit: the encrypted backup is larger than {limits.stored_mb} MB")
        for file in encrypted:
            shutil.move(file, directory / file.name)
    cost = transfer_cost_mb(manifest["fingerprint"]["copy_bytes"])
    return {
        "ok": True,
        "stored_mb": round(size / MB, 1),
        "transfer_mb": cost,
        "transfer_mb_31_days": spent + cost,
        "near_limit": limits.near(cost),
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
        stored = [
            sorted(directory.glob(p))
            for p in ("*.dump.age", "*.rows.gz.age", "*.manifest.json.age")
        ]
        if [len(files) for files in stored] != [1, 1, 1]:
            raise DrillError("integrity: expected one stored dump, one rows file and one manifest")
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="screed-plain-") as private:
            dump = Path(private) / "restored.dump"
            manifest_file = recovery.manifest_path(dump)
            for (file,), target in zip(
                stored, (dump, recovery.rows_path(dump), manifest_file), strict=True
            ):
                decrypt(file, drill_key, target)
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


def _time(value: Any) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def to_delete(
    artifacts: list[dict[str, Any]], limits: Limits, now: datetime
) -> list[dict[str, Any]]:
    """Which stored backups to delete. Only a *verified* backup can push out another.

    * The newest verified backup always stays; without one, everything stays.
    * Verified: the newest ``keep``. Unverified ones (their restore failed) use up none
      of these places: a week of failures must not push out the backups that work.
    * All: at most ``max_age_days`` old.
    * Over the total size: the oldest unverified first, then the oldest verified.
    """
    proven = _proven(artifacts)
    verified, unverified = [], []
    for artifact in sorted(artifacts, key=lambda a: _time(a["created_at"]), reverse=True):
        m = BACKUP_NAME.fullmatch(str(artifact.get("name", "")))
        if m and not artifact.get("expired"):
            (verified if m.groups() in proven else unverified).append(artifact)
    if not verified:
        return []
    newest, cutoff = verified[0], now - timedelta(days=limits.max_age_days)
    # A stored backup whose own restore failed later than that is still being looked at.
    under_review = [a for a in unverified if _time(a["created_at"]) > _time(newest["created_at"])]
    protected = [newest, *under_review]
    others = [*verified[1 : limits.keep], *(a for a in unverified if a not in under_review)]
    kept = [a for a in others if _time(a["created_at"]) >= cutoff]
    # ``kept`` runs from the most to the least worth keeping.
    while kept and _size([*protected, *kept]) > limits.total_stored_mb * MB:
        kept.pop()
    return [a for a in [*verified, *unverified] if a not in protected and a not in kept]


def _proven(artifacts: list[dict[str, Any]]) -> set[tuple[str, ...]]:
    names = (VERIFIED_NAME.fullmatch(str(a.get("name", ""))) for a in artifacts)
    return {m.groups() for m in names if m}


def newest_verified_days(artifacts: list[dict[str, Any]], now: datetime) -> int | None:
    """How old the newest backup is that was restored and compared; None without one."""
    proven = _proven(artifacts)
    ages = [
        (now - _time(a["created_at"])).days
        for a in artifacts
        if (m := BACKUP_NAME.fullmatch(str(a.get("name", ""))))
        and m.groups() in proven
        and not a.get("expired")
    ]
    return min(ages, default=None)


def _size(artifacts: list[dict[str, Any]]) -> int:
    return sum(int(a.get("size_in_bytes") or 0) for a in artifacts)


def prune(repository: Repository, limits: Limits, now: datetime | None = None) -> dict[str, Any]:
    artifacts = repository.artifacts()
    doomed = to_delete(artifacts, limits, now or datetime.now(UTC))
    for artifact in doomed:
        repository.delete(artifact)
    stored = [
        a
        for a in artifacts
        if BACKUP_NAME.fullmatch(str(a.get("name", ""))) and not a.get("expired")
    ]
    return {"ok": True, "deleted": len(doomed), "kept": len(stored) - len(doomed)}


# -- command line ----------------------------------------------------------------------------


def _need(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise DrillError(f"configuration: {name} is not set")
    return value


def _number(name: str) -> int:
    value = _need(name)
    if not value.isdecimal():
        raise DrillError(f"configuration: {name} is not a number")
    return int(value)


def record_transfer(mb: int) -> None:
    """For the workflow, which stores the last value as this attempt's record."""
    _output("transfer_mb", str(mb))


def _output(name: str, value: str) -> None:
    if path := os.environ.get("GITHUB_OUTPUT"):
        with open(path, "a", encoding="utf-8") as output:
            output.write(f"{name}={value}\n")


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
    # A run that makes no backup says what is left to restore from.
    left: dict[str, Any] = {}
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
                    with contextlib.suppress(DrillError):
                        days = newest_verified_days(repository.artifacts(), datetime.now(UTC))
                        left["newest_verified_backup_days"] = days
                    result = create(
                        _need("BACKUP_DATABASE_URL"),
                        args.directory,
                        owner_recipients(_need("BACKUP_AGE_RECIPIENTS")),
                        args.drill_key,
                        repository,
                        limits,
                        this_run=(_number("GITHUB_RUN_ID"), _number("GITHUB_RUN_ATTEMPT")),
                        record=record_transfer,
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
        if args.command == "create":
            _output("near_limit", str(result["near_limit"]).lower())
        print(json.dumps(result, sort_keys=True))
        return 0
    print(json.dumps({"ok": False, "error": reason, **left}), file=sys.stderr)
    return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

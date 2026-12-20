"""Automated backups and isolated restore drills (GitHub Actions, free).

    python -m screed_api.backup_drill backup DIR [--drill]  # dump, integrity, (drill), encrypt
    python -m screed_api.backup_drill prune --keep N        # retention for backup artifacts

``--drill`` restores the fresh dump into a new Neon branch and verifies it
*before* encryption, so the runner never needs the owner's private key.

Reuses ``screed_api.recovery`` for the dump, the empty-target restore and the
post-restore verification. What this module adds:

* **Integrity:** the dump's SHA-256 and table list (``pg_restore --list``) are
  checked before it is encrypted, and recorded in the manifest.
* **Encryption:** ``age`` to the owner's public recipient(s); only the
  encrypted file and the manifest (counts and checksums, no row data) leave
  the runner. The plaintext dump is deleted.
* **Isolation:** the drill restores only into a *new* Neon branch created for
  the run, into an empty database on it, and refuses any target whose host or
  database matches production. The branch is deleted afterwards, also on
  failure. Production is never a restore target.
* **Retention:** keep the newest N backups and drop anything older than the
  maximum age, enforced on every run.

Database URLs, keys and the Neon API key come from the environment and never
appear in output; errors name the step and the HTTP status only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from screed_api import recovery

NEON_API = "https://console.neon.tech/api/v2"
DRILL_DATABASE = "restore_check"
DRILL_BRANCH_PREFIX = "restore-drill-"


class DrillError(RuntimeError):
    """A drill step failed; the message names the step, never a credential."""


# -- integrity and encryption --------------------------------------------------------------


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dump_tables(dump: Path, run: Callable[..., Any] = subprocess.run) -> list[str]:
    """Tables the custom-format dump contains (``pg_restore --list``); proves it is readable."""
    pg_restore = shutil.which("pg_restore")
    if pg_restore is None:
        raise DrillError("pg_restore is not installed")
    listed = run([pg_restore, "--list", str(dump)], capture_output=True, text=True, check=False)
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


def check_integrity(dump: Path, manifest: dict[str, Any], tables: list[str]) -> list[str]:
    """Problems with a dump against its manifest; empty when consistent."""
    problems = []
    expected = set(manifest.get("fingerprint", {}).get("tables", {}))
    missing = sorted(expected - set(tables))
    if missing:
        problems.append(f"tables missing from dump: {', '.join(missing)}")
    if manifest.get("sha256") and manifest["sha256"] != sha256(dump):
        problems.append("checksum mismatch")
    return problems


def encrypt(dump: Path, recipients: list[str], run: Callable[..., Any] = subprocess.run) -> Path:
    age = shutil.which("age")
    if age is None:
        raise DrillError("age is not installed")
    if not recipients or not all(r.startswith("age1") for r in recipients):
        raise DrillError("encryption: BACKUP_AGE_RECIPIENTS must list age1... public keys")
    target = dump.with_name(dump.name + ".age")
    args = [age, "--encrypt", "--output", str(target)]
    for recipient in recipients:
        args += ["--recipient", recipient]
    done = run([*args, str(dump)], capture_output=True, check=False)
    if done.returncode != 0 or not target.is_file():
        raise DrillError("encryption failed")
    return target


def make_backup(
    url: str,
    directory: Path,
    recipients: list[str],
    *,
    drill: Callable[[Path, Path], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Dump, check, optionally drill, encrypt, delete the plaintext (also on failure)."""
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    dump = directory / f"screed-{stamp}.dump"
    recovery.backup(url, dump)
    manifest_file = recovery.manifest_path(dump)
    manifest = json.loads(manifest_file.read_text())
    tables = dump_tables(dump)
    manifest["sha256"] = sha256(dump)
    manifest["dump_tables"] = tables
    problems = check_integrity(dump, manifest, tables)
    if problems:
        dump.unlink(missing_ok=True)
        raise DrillError("integrity: " + "; ".join(problems))
    manifest_file.write_text(json.dumps(manifest, indent=2, sort_keys=True))
    drill_report: dict[str, Any] | None = None
    try:
        if drill is not None:
            drill_report = drill(dump, manifest_file)
        encrypted = encrypt(dump, recipients)
    finally:
        dump.unlink(missing_ok=True)
    manifest["encrypted_sha256"] = sha256(encrypted)
    if drill_report is not None:
        manifest["drill"] = {k: drill_report.get(k) for k in ("ok", "branch", "restore_seconds")}
    manifest_file.write_text(json.dumps(manifest, indent=2, sort_keys=True))
    return {
        "drill": drill_report,
        "encrypted": encrypted.name,
        "manifest": manifest_file.name,
        "revision": manifest["fingerprint"]["revision"],
        "tables": len(tables),
        "sha256": manifest["sha256"],
    }


# -- Neon branch lifecycle (the isolated restore target) ------------------------------------


@dataclass
class Branch:
    id: str
    name: str


class NeonClient:
    """The few Neon API calls a drill needs. Errors carry the step and status only."""

    def __init__(
        self,
        api_key: str,
        project_id: str,
        *,
        base_url: str = NEON_API,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.project = project_id
        self.sleep = sleep
        self.http = httpx.Client(
            base_url=base_url,
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            timeout=30,
            transport=transport,
        )

    def _call(self, step: str, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        for attempt in range(4):
            try:
                response = self.http.request(method, path, **kwargs)
            except httpx.HTTPError as error:
                if attempt == 3:
                    raise DrillError(f"neon {step}: {type(error).__name__}") from None
                self.sleep(2**attempt)
                continue
            # 423: the project has an operation in progress; retry like 429/5xx.
            if response.status_code in (423, 429) or response.status_code >= 500:
                if attempt == 3:
                    raise DrillError(f"neon {step}: HTTP {response.status_code}")
                self.sleep(2**attempt)
                continue
            if response.status_code >= 300:
                raise DrillError(f"neon {step}: HTTP {response.status_code}")
            return response.json() if response.content else {}
        raise DrillError(f"neon {step}: no response")  # pragma: no cover

    def create_branch(self, name: str) -> tuple[Branch, str]:
        body = self._call(
            "create branch",
            "POST",
            f"/projects/{self.project}/branches",
            json={"branch": {"name": name}, "endpoints": [{"type": "read_write"}]},
        )
        branch = body["branch"]
        roles = body.get("roles") or []
        owner = next((r["name"] for r in roles if not r.get("protected")), None)
        if owner is None:
            uris = body.get("connection_uris") or []
            owner = uris[0]["connection_parameters"]["role"] if uris else None
        if owner is None:
            raise DrillError("neon create branch: no role to own the drill database")
        return Branch(branch["id"], branch["name"]), owner

    def create_database(self, branch: Branch, name: str, owner: str) -> None:
        self._call(
            "create database",
            "POST",
            f"/projects/{self.project}/branches/{branch.id}/databases",
            json={"database": {"name": name, "owner_name": owner}},
        )

    def connection_uri(self, branch: Branch, database: str, role: str) -> str:
        body = self._call(
            "connection uri",
            "GET",
            f"/projects/{self.project}/connection_uri",
            params={"branch_id": branch.id, "database_name": database, "role_name": role},
        )
        return body["uri"]

    def delete_branch(self, branch: Branch) -> None:
        self._call("delete branch", "DELETE", f"/projects/{self.project}/branches/{branch.id}")

    def list_branches(self) -> list[Branch]:
        body = self._call("list branches", "GET", f"/projects/{self.project}/branches")
        return [Branch(b["id"], b["name"]) for b in body.get("branches", [])]

    def close(self) -> None:
        self.http.close()


def _host_and_db(url: str) -> tuple[str, str]:
    parts = urlsplit(url.replace("postgresql+psycopg://", "postgresql://"))
    return (parts.hostname or "").lower(), parts.path.lstrip("/")


def assert_isolated(target_url: str, production_url: str) -> None:
    """Refuse a restore target that could be production."""
    target_host, target_db = _host_and_db(target_url)
    prod_host, prod_db = _host_and_db(production_url)
    # Neon pooled and direct hosts differ only by "-pooler"; compare both forms.
    normalize = lambda host: host.replace("-pooler", "")  # noqa: E731
    if not target_host or normalize(target_host) == normalize(prod_host):
        raise DrillError("isolation: the restore target is the production endpoint")
    if target_db != DRILL_DATABASE:
        raise DrillError(f"isolation: drills restore only into a database named {DRILL_DATABASE}")


def run_drill(
    neon: NeonClient,
    dump: Path,
    manifest: Path,
    production_url: str,
    *,
    restore: Callable[[Path, str], Any] = recovery.restore,
    verify: Callable[[str, Path], dict[str, Any]] = recovery.verify,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    wait_ready: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Restore ``dump`` into a fresh branch, verify against ``manifest``, delete the branch."""
    started = now()
    name = DRILL_BRANCH_PREFIX + started.strftime("%Y%m%d%H%M%S")
    branch: Branch | None = None
    report: dict[str, Any] = {"branch": name, "ok": False}
    try:
        branch, owner = neon.create_branch(name)
        neon.create_database(branch, DRILL_DATABASE, owner)
        target = neon.connection_uri(branch, DRILL_DATABASE, owner)
        assert_isolated(target, production_url)
        if wait_ready:
            wait_ready(target)
        restore(dump, target)
        verified = verify(target, manifest)
        report.update(
            ok=bool(verified.get("ok")),
            matches_backup=verified.get("matches_backup"),
            differences=verified.get("differences", []),
            restore_seconds=round((now() - started).total_seconds(), 1),
        )
        if not report["ok"]:
            raise DrillError("verification: the restored data does not match the backup")
        return report
    finally:
        if branch is not None:
            try:
                neon.delete_branch(branch)
                report["branch_deleted"] = True
            except DrillError as error:
                report["branch_deleted"] = False
                report["cleanup_error"] = str(error)


def stale_drill_branches(
    branches: list[Branch], keep_names: set[str] | None = None
) -> list[Branch]:
    """Leftover drill branches (a cancelled run) to delete. Never touches other branches."""
    keep = keep_names or set()
    return [b for b in branches if b.name.startswith(DRILL_BRANCH_PREFIX) and b.name not in keep]


# -- retention -----------------------------------------------------------------------------


def to_delete(
    artifacts: list[dict[str, Any]], *, keep: int, max_age_days: int, now: datetime
) -> list[dict[str, Any]]:
    """Backup artifacts beyond the newest ``keep``, or older than ``max_age_days``."""
    backups = sorted(
        (a for a in artifacts if str(a.get("name", "")).startswith("screed-backup-")),
        key=lambda a: a["created_at"],
        reverse=True,
    )
    cutoff = now - timedelta(days=max_age_days)
    doomed = []
    for index, artifact in enumerate(backups):
        created = datetime.fromisoformat(str(artifact["created_at"]).replace("Z", "+00:00"))
        if index >= keep or created < cutoff:
            doomed.append(artifact)
    return doomed


def prune(
    repo: str,
    token: str,
    *,
    keep: int,
    max_age_days: int,
    transport: httpx.BaseTransport | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    http = httpx.Client(
        base_url="https://api.github.com",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        timeout=30,
        transport=transport,
    )
    try:
        artifacts: list[dict[str, Any]] = []
        for page in range(1, 11):
            response = http.get(
                f"/repos/{repo}/actions/artifacts",
                params={"per_page": 100, "page": page},
            )
            response.raise_for_status()
            batch = response.json().get("artifacts", [])
            artifacts += batch
            if len(batch) < 100:
                break
        doomed = to_delete(
            artifacts, keep=keep, max_age_days=max_age_days, now=now or datetime.now(UTC)
        )
        for artifact in doomed:
            http.delete(f"/repos/{repo}/actions/artifacts/{artifact['id']}").raise_for_status()
        kept = sum(1 for a in artifacts if str(a.get("name", "")).startswith("screed-backup-"))
        return {"deleted": [a["name"] for a in doomed], "kept": kept - len(doomed)}
    finally:
        http.close()


# -- command line --------------------------------------------------------------------------


def _need(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        raise DrillError(f"{name} is not set")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m screed_api.backup_drill", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    b = commands.add_parser("backup", help="encrypted, integrity-checked backup into DIR")
    b.add_argument("directory", type=Path)
    b.add_argument("--drill", action="store_true", help="restore into a fresh Neon branch first")
    p = commands.add_parser("prune", help="enforce backup retention")
    p.add_argument("--keep", type=int, default=14)
    p.add_argument("--max-age-days", type=int, default=35)
    args = parser.parse_args(argv)
    try:
        if args.command == "backup":
            recipients = _need("BACKUP_AGE_RECIPIENTS").split()
            production = _need("DATABASE_DIRECT_URL")
            neon = (
                NeonClient(_need("NEON_API_KEY"), _need("NEON_PROJECT_ID")) if args.drill else None
            )
            try:
                drill = None
                if neon is not None:
                    for leftover in stale_drill_branches(neon.list_branches()):
                        neon.delete_branch(leftover)

                    def drill(dump: Path, manifest: Path) -> dict[str, Any]:
                        return run_drill(neon, dump, manifest, production)

                result = make_backup(production, args.directory, recipients, drill=drill)
            finally:
                if neon is not None:
                    neon.close()
        else:
            result = prune(
                _need("GITHUB_REPOSITORY"),
                _need("GITHUB_TOKEN"),
                keep=args.keep,
                max_age_days=args.max_age_days,
            )
    except (DrillError, recovery.RecoveryError) as error:
        print(json.dumps({"ok": False, "error": str(error)}), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

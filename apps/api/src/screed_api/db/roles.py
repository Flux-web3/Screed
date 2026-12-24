"""Least-privilege database roles: the runtime role (G-4) and the backup role.

Migrations run as the schema owner over the direct URL (GitHub ``production``
environment only). The API and worker connect as a separate login role that can
read and write rows but cannot change the schema. The role and its password are
created by the operator in the Neon console; this module only prints the GRANTs,
so no credential passes through it.

    python -m screed_api.db.roles grants --app-role screed_app --owner-role screed_owner
    python -m screed_api.db.roles backup-grants --owner-role screed_owner

Create ``screed_backup`` with SQL, not in the Neon console: Neon gives console
roles write access to everything, and the backup refuses such a role. It cannot change
SCREED's data, but it is not strictly read-only: docs/SECURITY.md, "The backup role".
"""

from __future__ import annotations

import argparse
import re
import sys

#: A backup needs two; a stolen password must not use up all of the server's.
BACKUP_CONNECTIONS = 5

_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def _ident(name: str) -> str:
    if not _IDENT.match(name):
        raise ValueError(f"invalid role or schema name: {name!r}")
    return f'"{name}"'


def grant_statements(app_role: str, owner_role: str, schema: str = "public") -> list[str]:
    app, owner, sch = _ident(app_role), _ident(owner_role), _ident(schema)
    return [
        f"REVOKE CREATE ON SCHEMA {sch} FROM PUBLIC",
        f"REVOKE ALL ON SCHEMA {sch} FROM {app}",
        f"GRANT USAGE ON SCHEMA {sch} TO {app}",
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {sch} TO {app}",
        f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {sch} TO {app}",
        # Tables and sequences created by future migrations (run as the owner).
        f"ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {sch} "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {app}",
        f"ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {sch} "
        f"GRANT USAGE, SELECT ON SEQUENCES TO {app}",
    ]


def backup_statements(
    backup_role: str,
    owner_role: str,
    schema: str = "public",
    *,
    database: str = "screed",
    app_role: str | None = "screed_app",
) -> list[str]:
    """What ``pg_dump`` needs, after removing anything the role had before.

    PostgreSQL lets every role create temporary tables, through PUBLIC. That is taken
    away, and given back to the application's role by name so nothing changes for it.
    What cannot be taken away on Neon is in docs/SECURITY.md ("The backup role").
    """
    role, owner, sch = _ident(backup_role), _ident(owner_role), _ident(schema)
    db = _ident(database)
    keep_temporary = [f"GRANT TEMPORARY ON DATABASE {db} TO {_ident(app_role)}"] if app_role else []
    return [
        *keep_temporary,
        f"REVOKE TEMPORARY ON DATABASE {db} FROM PUBLIC",
        f"REVOKE ALL ON DATABASE {db} FROM {role}",
        f"GRANT CONNECT ON DATABASE {db} TO {role}",
        # The role may change its own settings; it may not raise its own connection limit.
        f"ALTER ROLE {role} IN DATABASE {db} RESET ALL",
        f"ALTER ROLE {role} RESET ALL",
        f"ALTER ROLE {role} CONNECTION LIMIT {BACKUP_CONNECTIONS}",
        f"ALTER ROLE {role} SET default_transaction_read_only = on",
        f"REVOKE CREATE ON SCHEMA {sch} FROM PUBLIC",
        f"REVOKE ALL ON SCHEMA {sch} FROM {role}",
        f"REVOKE ALL ON ALL TABLES IN SCHEMA {sch} FROM {role}",
        f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA {sch} FROM {role}",
        f"REVOKE ALL ON ALL FUNCTIONS IN SCHEMA {sch} FROM {role}",
        f"GRANT USAGE ON SCHEMA {sch} TO {role}",
        f"GRANT SELECT ON ALL TABLES IN SCHEMA {sch} TO {role}",
        f"GRANT SELECT ON ALL SEQUENCES IN SCHEMA {sch} TO {role}",
        # Tables and sequences created by future migrations (run as the owner).
        f"ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {sch} REVOKE ALL ON TABLES FROM {role}",
        f"ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {sch} "
        f"REVOKE ALL ON SEQUENCES FROM {role}",
        f"ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {sch} GRANT SELECT ON TABLES TO {role}",
        f"ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {sch} "
        f"GRANT SELECT ON SEQUENCES TO {role}",
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m screed_api.db.roles")
    sub = parser.add_subparsers(dest="command", required=True)
    grants = sub.add_parser("grants", help="print the GRANT statements for the runtime role")
    grants.add_argument("--app-role", default="screed_app")
    grants.add_argument("--owner-role", default="screed_owner")
    grants.add_argument("--schema", default="public")
    backup = sub.add_parser("backup-grants", help="print the GRANTs for the backup role")
    backup.add_argument("--backup-role", default="screed_backup")
    backup.add_argument("--owner-role", default="screed_owner")
    backup.add_argument("--app-role", default="screed_app")
    backup.add_argument("--database", default="screed")
    backup.add_argument("--schema", default="public")
    args = parser.parse_args(argv)
    try:
        if args.command == "grants":
            statements = grant_statements(args.app_role, args.owner_role, args.schema)
        else:
            statements = backup_statements(
                args.backup_role,
                args.owner_role,
                args.schema,
                database=args.database,
                app_role=args.app_role,
            )
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    print("BEGIN;")
    for statement in statements:
        print(f"{statement};")
    print("COMMIT;")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

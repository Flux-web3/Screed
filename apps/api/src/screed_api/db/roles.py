"""Least-privilege runtime role (G-4).

Migrations run as the schema owner over the direct URL (GitHub ``production``
environment only). The API and worker connect as a separate login role that can
read and write rows but cannot change the schema. The role and its password are
created by the operator in the Neon console; this module only prints the GRANTs,
so no credential passes through it.

    python -m screed_api.db.roles grants --app-role screed_app --owner-role screed_owner
"""

from __future__ import annotations

import argparse
import re
import sys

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m screed_api.db.roles")
    sub = parser.add_subparsers(dest="command", required=True)
    grants = sub.add_parser("grants", help="print the GRANT statements for the runtime role")
    grants.add_argument("--app-role", default="screed_app")
    grants.add_argument("--owner-role", default="screed_owner")
    grants.add_argument("--schema", default="public")
    args = parser.parse_args(argv)
    try:
        statements = grant_statements(args.app_role, args.owner_role, args.schema)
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

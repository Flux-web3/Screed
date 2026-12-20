"""Test-only database helper for the web integration suite.

    python scripts/integration_db.py expire-sessions EMAIL

Moves every live session of one account into the past, to exercise the real
expiry path end to end. Refuses to run outside ENVIRONMENT=test.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from screed_api.config import get_settings
from screed_api.db.session import dispose_engine, get_session_factory
from screed_api.models import AuthSession, UserIdentity


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="integration_db")
    commands = parser.add_subparsers(dest="command", required=True)
    expire = commands.add_parser("expire-sessions")
    expire.add_argument("email")
    args = parser.parse_args(argv)
    if get_settings().environment != "test":
        print("integration_db: refusing to run outside ENVIRONMENT=test", file=sys.stderr)
        return 2
    try:
        with get_session_factory()() as session, session.begin():
            user_ids = select(UserIdentity.user_id).where(
                UserIdentity.provider == "email",
                UserIdentity.provider_subject == args.email.lower(),
            )
            past = datetime.now(UTC) - timedelta(minutes=1)
            result = session.execute(
                update(AuthSession)
                .where(AuthSession.user_id.in_(user_ids), AuthSession.revoked_at.is_(None))
                .values(expires_at=past)
            )
            print(f"expired {result.rowcount} session(s)")
    finally:
        dispose_engine()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

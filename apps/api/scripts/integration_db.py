"""Test-only database helper for the web integration suite.

    python scripts/integration_db.py expire-sessions EMAIL_OR_TELEGRAM_ID
    python scripts/integration_db.py return-later EMAIL [--new-match]

``expire-sessions`` moves every live session of one account into the past, to
exercise the real expiry path end to end. ``return-later`` moves the account's
matches and its visits to them five hours into the past; ``--new-match`` leaves
the best match where it is, so it came since the last visit. Refuses to run outside ENVIRONMENT=test.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from screed_api.config import get_settings
from screed_api.db.session import dispose_engine, get_session_factory
from screed_api.models import AuthSession, JobMatch, MatchVisit, UserIdentity


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="integration_db")
    commands = parser.add_subparsers(dest="command", required=True)
    expire = commands.add_parser("expire-sessions")
    expire.add_argument("email")
    later = commands.add_parser("return-later")
    later.add_argument("email")
    later.add_argument("--new-match", action="store_true")
    args = parser.parse_args(argv)
    if get_settings().environment != "test":
        print("integration_db: refusing to run outside ENVIRONMENT=test", file=sys.stderr)
        return 2
    try:
        with get_session_factory()() as session, session.begin():
            user_ids = select(UserIdentity.user_id).where(
                UserIdentity.provider == ("telegram" if args.email.isdigit() else "email"),
                UserIdentity.provider_subject == args.email.lower(),
            )
            if args.command == "return-later":
                earlier = timedelta(hours=5)
                visits = session.execute(
                    update(MatchVisit)
                    .where(MatchVisit.user_id.in_(user_ids))
                    .values(
                        last_seen_at=MatchVisit.last_seen_at - earlier,
                        seen_through=MatchVisit.seen_through - earlier,
                        previous_seen_at=MatchVisit.previous_seen_at - earlier,
                        new_after=MatchVisit.new_after - earlier,
                    )
                )
                matches = update(JobMatch).where(JobMatch.user_id.in_(user_ids))
                if args.new_match:
                    best = (
                        select(JobMatch.id)
                        .where(JobMatch.user_id.in_(user_ids))
                        .order_by(JobMatch.score.desc(), JobMatch.job_id.desc())
                        .limit(1)
                    )
                    matches = matches.where(JobMatch.id.not_in(best))
                session.execute(
                    matches.values(first_matched_at=JobMatch.first_matched_at - earlier)
                )
                print(f"moved {visits.rowcount} visit(s)")
                return 0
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

"""Tell an outside service that a scheduled job ran (a dead man's switch).

    HEARTBEAT_URL=... python -m screed_api.heartbeat ok|fail

A job that never starts cannot report itself. The service at ``HEARTBEAT_URL``
(Healthchecks.io, or any with the same ``/fail`` convention) expects a request on
schedule and alerts the owner when none arrives, or at once on ``fail``.

The request carries no data. The URL is a secret, because anyone who has it can
silence the alert: it is never printed, nor are errors that would contain it.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Callable
from urllib.parse import urlsplit

import httpx

ATTEMPTS = 3


def send(
    url: str,
    ok: bool,
    *,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Whether the service accepted the signal."""
    parts = urlsplit(url.strip())
    if parts.scheme != "https" or not parts.hostname:
        return False
    target = url.strip().rstrip("/") + ("" if ok else "/fail")
    with httpx.Client(timeout=10, transport=transport) as http:
        for attempt in range(ATTEMPTS):
            if attempt:
                sleep(2**attempt)
            try:
                if http.post(target).status_code == 200:
                    return True
            except (httpx.HTTPError, httpx.InvalidURL):
                continue
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m screed_api.heartbeat")
    parser.add_argument("result", choices=("ok", "fail"))
    args = parser.parse_args(argv)
    if send(os.environ.get("HEARTBEAT_URL", ""), args.result == "ok"):
        print("heartbeat: accepted")
        return 0
    print("heartbeat: not delivered (is HEARTBEAT_URL set and valid?)", file=sys.stderr)
    return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

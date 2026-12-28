"""Choose the commit the scheduled worker runs: the deployed release, not main.

The worker used to run whatever main held. A merged migration then reached the
worker before the deploy workflow had applied it, and every run stopped with
exit 3 until someone deployed (#78, reverted in #81). Here the worker follows
the release the API serves instead (``/health/live`` reports its commit). The
deploy workflow migrates the database before it deploys the API, so the
schema is never behind the deployed commit, whatever has been merged since.

Run from main's checkout, before anything is installed: standard library only.

Inputs (environment):
    SCREED_API_URL  https URL of the production API; unset = follow main
    MAIN_SHA        the commit of main this run started from (``github.sha``)
    GH_TOKEN        read-only token, to check that the release is on main
    GITHUB_API_URL, GITHUB_REPOSITORY, GITHUB_OUTPUT, GITHUB_STEP_SUMMARY

Outputs: ``commit`` (40 hex characters) and ``source`` (``deployed`` or ``main``).

Exit 0 with a commit to run. Exit 1, and nothing runs, when SCREED_API_URL is set but
the release cannot be established (the API or GitHub does not answer, or the API reports
no commit) or is not on main. main is never a stand-in for it: that could be code nobody
has deployed. The tasks stay due for the next run.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

SHA = re.compile(r"^[0-9a-f]{40}$")
TIMEOUT_SECONDS = 20
#: Pauses before the second and third try: a cold start or a short outage costs no run.
RETRY_AFTER_SECONDS = (5, 15)


class NotOnMain(Exception):
    """GitHub answered: the commit is not part of main."""


@dataclass(frozen=True)
class Choice:
    commit: str | None  # None: run nothing
    source: str  # "deployed", "main" or "refused"
    message: str  # one GitHub annotation line


def choose(
    api_url: str,
    main_sha: str,
    live_commit: Callable[[str], str],
    on_main: Callable[[str, str], bool],
) -> Choice:
    """Pick the commit; ``live_commit`` and ``on_main`` reach the network."""
    if not SHA.match(main_sha):
        return Choice(None, "refused", f"::error::MAIN_SHA is not a commit: {main_sha!r}")
    api_url = api_url.strip().rstrip("/")
    if not api_url:
        return Choice(
            main_sha,
            "main",
            "::notice::SCREED_API_URL is not set: the worker runs main. Set it to run the"
            " deployed release, so a merged migration cannot stop imports before the deploy.",
        )
    if not api_url.startswith("https://"):
        return Choice(None, "refused", "::error::SCREED_API_URL must start with https://")
    try:
        commit = live_commit(api_url).strip().lower()
    except Exception as exc:  # noqa: BLE001 - whatever it was, the release is unknown
        return _unknown(f"the API did not answer ({type(exc).__name__})")
    if not SHA.match(commit):
        return _unknown(
            "the API reports no release commit (was it deployed by the deploy workflow?)"
        )
    if commit == main_sha:
        return Choice(
            commit, "deployed", f"::notice::the worker runs the deployed release {commit} (main)"
        )
    try:
        if not on_main(commit, main_sha):
            raise NotOnMain
    except NotOnMain:
        return Choice(
            None,
            "refused",
            f"::error::the API serves {commit}, which is not on main; the worker runs nothing."
            " Redeploy a commit from main with the deploy workflow.",
        )
    except Exception as exc:  # noqa: BLE001
        return _unknown(f"GitHub did not answer ({type(exc).__name__})")
    return Choice(
        commit,
        "deployed",
        f"::notice::the worker runs the deployed release {commit}; main is at {main_sha}",
    )


def _unknown(why: str) -> Choice:
    # Not main instead: exit 3 only stops code whose migration is missing, so any other
    # merged but undeployed change would run in production.
    return Choice(
        None,
        "refused",
        f"::error::{why}, so the deployed release is unknown; the worker runs nothing."
        " The tasks stay due for the next run.",
    )


def patiently(ask: Callable[..., Any]) -> Callable[..., Any]:
    """Ask again after a pause when there is no answer; "not on main" is an answer."""

    def asking(*args: str) -> Any:
        for pause in RETRY_AFTER_SECONDS:
            try:
                return ask(*args)
            except NotOnMain:
                raise
            except Exception as exc:  # noqa: BLE001 - the last try reports it
                print(f"no answer ({type(exc).__name__}); trying again in {pause} s")
                time.sleep(pause)
        return ask(*args)

    return asking


def live_commit(api_url: str) -> str:
    request = urllib.request.Request(
        f"{api_url}/health/live", headers={"Accept": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 - https only
        return str(json.load(response).get("commit") or "")


def github_on_main(environ: dict[str, str]) -> Callable[[str, str], bool]:
    api = environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
    token = environ.get("GH_TOKEN", "")

    def on_main(commit: str, main_sha: str) -> bool:
        repo = environ["GITHUB_REPOSITORY"]  # read only when needed
        request = urllib.request.Request(
            f"{api}/repos/{repo}/compare/{commit}...{main_sha}",
            headers={
                "Accept": "application/vnd.github+json",
                **({"Authorization": f"Bearer {token}"} if token else {}),
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
                status = json.load(response).get("status")
        except urllib.error.HTTPError as exc:
            if exc.code in (404, 422):  # GitHub does not know this commit here
                raise NotOnMain from exc
            raise
        # base...head: "ahead" means main has the release and more after it.
        return status in ("identical", "ahead")

    return on_main


def main(environ: dict[str, str] | None = None) -> int:
    environ = dict(os.environ if environ is None else environ)
    choice = choose(
        environ.get("SCREED_API_URL", ""),
        environ.get("MAIN_SHA", ""),
        patiently(live_commit),
        patiently(github_on_main(environ)),
    )
    print(choice.message)
    if choice.commit is None:
        return 1
    if environ.get("GITHUB_OUTPUT"):
        with open(environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write(f"commit={choice.commit}\nsource={choice.source}\n")
    if environ.get("GITHUB_STEP_SUMMARY"):
        with open(environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            label = "the deployed release" if choice.source == "deployed" else "main"
            out.write(f"Worker code: {label}, commit `{choice.commit}`\n\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

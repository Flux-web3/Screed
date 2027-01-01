"""A merged migration must not stop imports before the deploy applies it.

The scheduled worker runs the release the API serves (``scripts/worker_release.py``),
and CI refuses two migrations with one number (``scripts/check_migration_numbers.py``).
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import urllib.error
from pathlib import Path
from types import ModuleType

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "apps/api/scripts"
VERSIONS = ROOT / "apps/api/migrations/versions"
MAIN = "a" * 40
DEPLOYED = "b" * 40


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


release = _load("worker_release")
numbers = _load("check_migration_numbers")


def _live(commit: str):
    return lambda _url: commit


def _down(_url: str) -> str:
    raise urllib.error.URLError("unreachable")


def _yes(_commit: str, _main: str) -> bool:
    return True


# --- which code the worker runs ---------------------------------------------------


def test_the_worker_runs_the_deployed_release_not_main() -> None:
    choice = release.choose("https://api.example/", MAIN, _live(DEPLOYED), _yes)
    assert (choice.commit, choice.source) == (DEPLOYED, "deployed")
    assert choice.message.startswith("::notice::")


def test_a_release_that_is_main_needs_no_second_checkout() -> None:
    def never(_c: str, _m: str) -> bool:
        raise AssertionError("no GitHub call when the release is main")

    choice = release.choose("https://api.example", MAIN, _live(MAIN.upper()), never)
    assert (choice.commit, choice.source) == (MAIN, "deployed")


def test_without_the_api_url_the_worker_runs_main_as_before() -> None:
    choice = release.choose("", MAIN, _down, _yes)
    assert (choice.commit, choice.source) == (MAIN, "main")
    assert "SCREED_API_URL is not set" in choice.message


@pytest.mark.parametrize(
    "live",
    [_down, _live(""), _live("not-a-commit"), _live("abc123")],
    ids=["api down", "no commit", "garbage", "short sha"],
)
def test_an_unknown_release_runs_nothing_and_never_main(live) -> None:  # noqa: ANN001
    choice = release.choose("https://api.example", MAIN, live, _yes)
    assert (choice.commit, choice.source) == (None, "refused")
    assert choice.message.startswith("::error::") and "runs nothing" in choice.message


def test_github_unreachable_runs_nothing_and_never_main() -> None:
    def broken(_c: str, _m: str) -> bool:
        raise urllib.error.URLError("timeout")

    choice = release.choose("https://api.example", MAIN, _live(DEPLOYED), broken)
    assert (choice.commit, choice.source) == (None, "refused")
    assert "GitHub did not answer" in choice.message


@pytest.mark.parametrize(("failures", "commit"), [(0, DEPLOYED), (2, DEPLOYED), (3, None)])
def test_a_short_outage_costs_no_run_and_a_long_one_fails_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failures: int, commit: str | None
) -> None:
    pauses: list[float] = []
    asked: list[str] = []

    def live(url: str) -> str:
        asked.append(url)
        return _down(url) if len(asked) <= failures else DEPLOYED

    monkeypatch.setattr(release.time, "sleep", pauses.append)
    monkeypatch.setattr(release, "live_commit", live)
    monkeypatch.setattr(release, "github_on_main", lambda _environ: _yes)
    out = tmp_path / "out"
    code = release.main(
        {"SCREED_API_URL": "https://a", "MAIN_SHA": MAIN, "GITHUB_OUTPUT": str(out)}
    )
    assert code == (0 if commit else 1)
    assert len(asked) == min(failures, 2) + 1 and pauses == [5, 15][:failures]
    # Without a commit the workflow has nothing to check out or to run.
    assert out.read_text() == f"commit={commit}\nsource=deployed\n" if commit else not out.exists()


def test_an_answer_is_not_asked_for_again(monkeypatch: pytest.MonkeyPatch) -> None:
    def not_on_main(_c: str, _m: str) -> bool:
        raise release.NotOnMain

    monkeypatch.setattr(release.time, "sleep", lambda _s: pytest.fail("no reason to wait"))
    with pytest.raises(release.NotOnMain):
        release.patiently(not_on_main)(DEPLOYED, MAIN)


@pytest.mark.parametrize("answer", ["false", "not-on-main"])
def test_a_release_that_is_not_on_main_runs_nothing(answer: str) -> None:
    def check(_c: str, _m: str) -> bool:
        if answer == "false":
            return False
        raise release.NotOnMain

    choice = release.choose("https://api.example", MAIN, _live(DEPLOYED), check)
    assert choice.commit is None and choice.message.startswith("::error::")


@pytest.mark.parametrize(("url", "sha"), [("http://api.example", MAIN), ("https://a", "main")])
def test_bad_configuration_runs_nothing(url: str, sha: str) -> None:
    choice = release.choose(url, sha, _live(DEPLOYED), _yes)
    assert choice.commit is None and choice.message.startswith("::error::")


@pytest.mark.parametrize(
    ("status", "on_main"),
    [("identical", True), ("ahead", True), ("behind", False), ("diverged", False)],
)
def test_github_compare_status_decides_whether_the_release_is_on_main(
    monkeypatch: pytest.MonkeyPatch, status: str, on_main: bool
) -> None:
    seen = {}

    class Response:
        def __enter__(self):  # noqa: ANN204
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps({"status": status}).encode()

    def fake_urlopen(request, timeout):  # noqa: ANN001, ANN202
        seen["url"], seen["auth"] = request.full_url, request.headers.get("Authorization")
        return Response()

    monkeypatch.setattr(release.urllib.request, "urlopen", fake_urlopen)
    check = release.github_on_main({"GITHUB_REPOSITORY": "o/r", "GH_TOKEN": "t"})
    assert check(DEPLOYED, MAIN) is on_main
    # base...head: the release first, so "ahead" means main contains it.
    assert seen == {
        "url": f"https://api.github.com/repos/o/r/compare/{DEPLOYED}...{MAIN}",
        "auth": "Bearer t",
    }


def test_an_unknown_commit_is_not_on_main(monkeypatch: pytest.MonkeyPatch) -> None:
    def not_found(request, timeout):  # noqa: ANN001, ANN202
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None)

    monkeypatch.setattr(release.urllib.request, "urlopen", not_found)
    with pytest.raises(release.NotOnMain):
        release.github_on_main({"GITHUB_REPOSITORY": "o/r"})(DEPLOYED, MAIN)


def test_the_script_writes_the_commit_for_the_next_steps(tmp_path: Path) -> None:
    out, summary = tmp_path / "out", tmp_path / "summary"
    code = release.main(
        {"MAIN_SHA": MAIN, "GITHUB_OUTPUT": str(out), "GITHUB_STEP_SUMMARY": str(summary)}
    )
    assert code == 0
    assert out.read_text() == f"commit={MAIN}\nsource=main\n"
    assert MAIN in summary.read_text()
    assert release.main({"MAIN_SHA": "nope", "GITHUB_OUTPUT": str(tmp_path / "o2")}) == 1
    assert not (tmp_path / "o2").exists()


def test_the_script_needs_nothing_installed() -> None:
    done = subprocess.run(
        [sys.executable, "-I", "-S", str(SCRIPTS / "worker_release.py")],
        env={"MAIN_SHA": MAIN, "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0, done.stderr
    assert "::notice::SCREED_API_URL is not set" in done.stdout


def test_worker_workflow_checks_out_the_chosen_release_before_installing() -> None:
    flow = yaml.safe_load((ROOT / ".github/workflows/worker.yml").read_text())
    (job,) = flow["jobs"].values()
    steps = job["steps"]
    names = [s.get("name", s.get("uses", "")) for s in steps]
    choose = names.index("Choose the code to run (the deployed release)")
    second = names.index("Check out the deployed release")
    install = names.index("Install the API's locked dependencies")
    assert steps[0]["uses"].startswith("actions/checkout@") and choose < second < install
    step = steps[choose]
    assert step["id"] == "release"
    assert step["run"] == "python apps/api/scripts/worker_release.py"
    assert step["env"] == {
        "SCREED_API_URL": "${{ vars.SCREED_API_URL }}",
        "MAIN_SHA": "${{ github.sha }}",
        "GH_TOKEN": "${{ github.token }}",  # read-only: permissions stay contents: read
    }
    checkout = steps[second]
    assert checkout["if"] == "steps.release.outputs.commit != github.sha"
    assert checkout["with"] == {
        "ref": "${{ steps.release.outputs.commit }}",
        "persist-credentials": False,
    }
    assert flow["permissions"] == {"contents": "read"}
    # A refused release stops the job: no later step that runs code ignores the failure.
    assert not any(s.get("continue-on-error") for s in steps)
    assert [s["name"] for s in steps if "if" in s] == [
        "Check out the deployed release",
        "Report to the outside heartbeat",
    ]


@pytest.mark.parametrize(
    ("has_0018", "switch", "passed_on"),
    [
        (True, "true", "true"),
        (True, "false", "false"),
        (False, "true", "false"),
        (False, "false", "false"),
    ],
)
def test_a_release_from_before_0018_never_gets_the_retention_switch(
    tmp_path: Path, has_0018: bool, switch: str, passed_on: str
) -> None:
    """The worker follows the API back. The older code would remove hidden and viewed jobs."""
    flow = yaml.safe_load((ROOT / ".github/workflows/worker.yml").read_text())
    (job,) = flow["jobs"].values()
    step = next(s for s in job["steps"] if s.get("id") == "batch")
    assert step["working-directory"] == "apps/api"
    checkout = tmp_path / "apps/api"
    (checkout / "migrations/versions").mkdir(parents=True)
    if has_0018:
        shutil.copy(VERSIONS / "0018_job_retention.py", checkout / "migrations/versions")
    python = tmp_path / "python"
    python.write_text('#!/bin/sh\necho "retention=$JOB_RETENTION_ENABLED"\n')
    python.chmod(0o755)
    done = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        cwd=checkout,
        env={
            "PATH": f"{tmp_path}:/usr/bin:/bin",
            "DATABASE_URL": "postgresql://unused",
            "TELEGRAM_BOT_TOKEN": "",
            "GITHUB_OUTPUT": str(tmp_path / "out"),
            "JOB_RETENTION_ENABLED": switch,
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0, done.stderr
    assert f"retention={passed_on}\n" in done.stdout
    assert ("::warning::" in done.stdout) is (not has_0018 and switch == "true")


# --- migration numbers --------------------------------------------------------------


def test_the_migrations_on_this_branch_pass() -> None:
    assert numbers.problems() == []


#: The newest migration here and the number after it, so the next one breaks no test.
HEAD = max(path.stem for path in VERSIONS.glob("[0-9]*.py"))
NEXT = f"{int(HEAD[:4]) + 1:04d}"


def _revision(directory: Path, stem: str, down: str | None) -> None:
    (directory / f"{stem}.py").write_text(
        f'revision: str = "{stem}"\ndown_revision: str | None = {down!r}\n'
    )


@pytest.fixture
def versions(tmp_path: Path) -> Path:
    target = tmp_path / "versions"
    shutil.copytree(VERSIONS, target, ignore=shutil.ignore_patterns("__pycache__", "*.md"))
    return target


def test_two_branches_adding_the_same_number_fail(versions: Path) -> None:
    _revision(versions, f"{NEXT}_one", HEAD)
    _revision(versions, f"{NEXT}_two", HEAD)
    found = numbers.problems(versions)
    assert any(f"number {NEXT} is already used" in line for line in found)
    assert any("Alembic would have two heads" in line for line in found)
    assert numbers.main([str(versions)]) == 1


def test_the_reverted_0018_cannot_come_back_beside_the_deployed_one(versions: Path) -> None:
    # #78 added this one on top of 0017_job_freshness; #84's 0018 is in production.
    assert (versions / "0018_job_retention.py").exists()
    _revision(versions, "0018_started_applications", "0017_job_freshness")
    found = numbers.problems(versions)
    assert any("number 0018 is already used by 0018_job_retention.py" in line for line in found)
    assert any("Alembic would have two heads" in line for line in found)


def test_the_renumbered_second_migration_passes(versions: Path) -> None:
    _revision(versions, f"{NEXT}_one", HEAD)
    _revision(versions, f"{int(NEXT) + 1:04d}_two", f"{NEXT}_one")
    assert numbers.problems(versions) == []


@pytest.mark.parametrize(
    ("stem", "down", "says"),
    [
        (f"{NEXT}_skipped_ahead", "0016h_not_interested_jobs", "two heads"),
        (f"{NEXT}_wrong_parent", "0099_missing", "does not exist"),
        ("18_short", HEAD, "name is not"),
        ("0015a_out_of_order", HEAD, "do not follow their numbers"),
    ],
)
def test_a_broken_line_of_revisions_fails(versions: Path, stem: str, down: str, says: str) -> None:
    _revision(versions, stem, down)
    found = numbers.problems(versions)
    assert any(says in line for line in found), found


def test_a_revision_must_match_its_file_name(versions: Path) -> None:
    (versions / f"{NEXT}_named.py").write_text(
        f'revision = "{NEXT}_other"\ndown_revision = "{HEAD}"\n'
    )
    assert any(f"expected '{NEXT}_named'" in line for line in numbers.problems(versions))


def test_ci_runs_the_check_before_anything_is_installed() -> None:
    flow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    runs = [s.get("run", "") for s in flow["jobs"]["foundation"]["steps"]]
    assert "python3 apps/api/scripts/check_migration_numbers.py" in runs

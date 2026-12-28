"""Fail when two migrations share a number or the chain of revisions forks.

Two branches that each add the next number (``0018_job_retention`` in #84 and
``0018_started_applications`` in the reverted #78) both pass CI alone. Merged
together they give Alembic two heads: ``alembic upgrade head`` stops, the deploy
cannot migrate and ``/health/ready`` reports ``unknown``. CI runs a pull request
on its merge with main, so this check fails the second one before it merges.

Rules for ``apps/api/migrations/versions``:
* the file is ``<number>_<name>.py``, the number four digits with an optional
  letter (``0016a``), and its ``revision`` is the file name without ``.py``;
* no two files share a number;
* the revisions form one line: one first revision, each revised by at most one
  other, one head, in the order of their numbers.

Standard library only, so it runs before anything is installed.
Exit 0 when all hold, 1 with one line per problem otherwise.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

VERSIONS = Path(__file__).resolve().parents[1] / "migrations" / "versions"
NAME = re.compile(r"^(?P<number>\d{4}[a-z]?)_[a-z0-9_]+$")


def _assigned(tree: ast.Module, name: str) -> object:
    for node in tree.body:
        target = node.target if isinstance(node, ast.AnnAssign) else None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
        if isinstance(target, ast.Name) and target.id == name and node.value is not None:
            return ast.literal_eval(node.value)
    raise KeyError(name)


def problems(versions: Path = VERSIONS) -> list[str]:
    found: list[str] = []
    numbers: dict[str, str] = {}
    parent: dict[str, str | None] = {}
    for path in sorted(versions.glob("*.py")):
        stem = path.stem
        match = NAME.match(stem)
        if not match:
            found.append(f"{path.name}: name is not <number>_<name>.py (e.g. 0019_job_alerts.py)")
            continue
        number = match["number"]
        if number in numbers:
            found.append(
                f"{path.name}: number {number} is already used by {numbers[number]}.py;"
                " take the next free number and revise the current head"
            )
        numbers.setdefault(number, stem)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            revision = _assigned(tree, "revision")
            down = _assigned(tree, "down_revision")
        except (KeyError, SyntaxError, ValueError) as exc:
            found.append(f"{path.name}: cannot read revision/down_revision ({exc})")
            continue
        if revision != stem:
            found.append(f"{path.name}: revision is {revision!r}, expected {stem!r}")
        if down is not None and not isinstance(down, str):
            found.append(f"{path.name}: down_revision must be one revision (no merges)")
            continue
        parent[str(revision)] = down
    if len(parent) < len(list(versions.glob("*.py"))):
        return found  # a file could not be read: the line below would mislead

    children: dict[str | None, list[str]] = {}
    for revision, down in parent.items():
        children.setdefault(down, []).append(revision)
    for down, kids in sorted(children.items(), key=lambda item: str(item[0])):
        if down is not None and down not in parent:
            found.append(f"{', '.join(sorted(kids))}: revises {down!r}, which does not exist")
        if len(kids) > 1:
            where = "the first revision" if down is None else down
            found.append(
                f"{' and '.join(sorted(kids))} both revise {where}: Alembic would have two heads"
            )
    if found or not parent:
        return found

    # Walk the single line from the first revision and compare with number order.
    chain: list[str] = []
    current = children[None][0]
    while True:
        chain.append(current)
        nxt = children.get(current)
        if not nxt:
            break
        current = nxt[0]
    if len(chain) != len(parent):
        missing = sorted(set(parent) - set(chain))
        found.append(f"not reachable from the first revision: {', '.join(missing)}")
    elif chain != sorted(chain, key=lambda rev: NAME.match(rev)["number"]):  # type: ignore[index]
        found.append("the revisions do not follow their numbers: " + " -> ".join(chain))
    return found


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    versions = Path(args[0]) if args else VERSIONS
    found = problems(versions)
    for line in found:
        print(f"::error::migration {line}")
    if not found:
        print(f"migrations: {len(list(versions.glob('*.py')))} files, one line, numbers unique")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

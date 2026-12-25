"""Commands in the documentation never show, store or send a secret by accident.

Every rule here was a real defect: see docs/RECOVERY.md, "Entering a secret in a shell".
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PAGES = sorted(
    page
    for page in ROOT.rglob("*.md")
    if not {"node_modules", ".venv", "venv", ".next"} & set(page.relative_to(ROOT).parts)
)
SECRET = r"(?:DATABASE_(?:DIRECT_)?URL|SCREED_\w*_URL|\w*TOKEN|\w*SECRET|\w*PASSWORD)"


def _blocks(text: str) -> list[str]:
    fences = re.findall(r"^ *```(\w*)\n(.*?)^ *```", text, re.M | re.S)
    shell = {"", "bash", "sh", "shell", "zsh", "console"}
    return [re.sub(r"\\\n\s*", " ", block).strip() for kind, block in fences if kind in shell]


def problems(text: str) -> list[str]:
    found = []
    for block in _blocks(text):
        lines = [line.strip() for line in block.split("\n")]
        if any(re.search(r"(^|\s)#(\s|$)", line) for line in lines):
            found.append("a comment: zsh passes its words to the command")
        if re.search(r"\bread\b", block) and not (
            lines[0] == "(" and lines[-1] == ")" and lines.count("(") == lines.count(")") == 1
        ):
            found.append("a prompt outside ( ): the next pasted line becomes the value")
        if re.search(r"\bread\b", block) and not re.search(r"\bread -rs\b", block):
            found.append("a prompt that shows the value")
        if re.search(r"\bread -rs \w*URL\b", block) and "(postgres*://*:*@*/*)" not in block:
            found.append("a cut-off database URL is not refused: errors would print its password")
        if re.search(r"token_urlsafe", block) and "| pbcopy" not in block:
            found.append("a new secret shown on the screen")
    commands = "\n".join(_blocks(text) + re.findall(r"`([^`\n]+)`", text))
    for name, value in re.findall(rf"\b({SECRET})=(\S+)[ \t]+\S", commands):
        address = "://" in value and "@" not in value  # a plain address holds no password
        if not (value.startswith(('"$', "$")) or address or "@localhost" in value):
            found.append(f"a value typed into a command: {name}")
    if re.search(rf"\bexport {SECRET}=(?!\"?\$)", commands):
        found.append("a value typed into an export")
    if re.search(r"--(target-)?url[ =](\"?\$|<)", commands):
        found.append("a database URL as an argument")
    if any(
        re.search(r"(-H|--header)[ =]?[\"']Authorization: Bearer \$", line)
        and not re.search(r"\blocalhost:", line)
        for line in commands.split("\n")
    ):
        found.append("a token as an argument")
    if re.search(r"\bpsql [^\n|]*(\$\{?\w*URL|postgres(ql)?://[^\s@]*:[^\s@]*@)", commands):
        found.append("a database URL as an argument")
    if re.search(
        r"\bset -x|curl[^\n|]* (-\w*v\w*|--verbose|--trace\S*) ", "\n".join(_blocks(text))
    ):
        found.append("tracing prints the secret")
    if re.search(
        r"curl[^\n|]* (-[a-zA-Z]*k[a-zA-Z]*|--insecure)\b|sslmode=(disable|allow|prefer)", commands
    ):
        found.append("certificate checks switched off")
    return found


def test_the_documentation_is_found() -> None:
    names = {str(page.relative_to(ROOT)) for page in PAGES}
    assert {"docs/RECOVERY.md", "docs/DEPLOYMENT.md", "ops/backup-repository/README.md"} <= names


@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(ROOT)))
def test_no_command_can_leak_a_secret(page: Path) -> None:
    assert problems(page.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize(
    "text",
    [
        '```bash\ncurl -H @"$ADMIN" "$API/x"   # worker, revisions\n```',
        '```\ncurl -H @"$ADMIN" "$API/x"   # worker, revisions\n```',
        '```bash\ncurl -H "Authorization: Bearer $TOKEN" https://screed-api.vercel.app/v1/x\n```',
        '```bash\ncurl --header "Authorization: Bearer $ADMIN" https://x\n```',
        '```bash\npsql "$DATABASE_DIRECT_URL" -c "SELECT 1"\n```',
        "```bash\npsql 'postgresql://u:p@host/db'\n```",
        "```bash\ncurl -v -H @- https://x\n```",
        "```bash\n(\n  set -x\n)\n```",
        "```bash\ncurl -sk https://x\n```",
        "```bash\n read -s TOKEN && export TOKEN\nscreed-telegram me\n```",
        "```bash\n{\n  read -rs URL\n}\nalembic current\n```",
        "```bash\n(\n  read -rs URL\n)\nalembic current\n```",
        "```bash\n(\n  read -rs URL\n  alembic current\n)\n```",
        "```bash\n(\n  read -r URL\n)\n```",
        "```bash\nexport SCREED_RESTORE_TARGET_URL='<direct URL>'\n```",
        "Run `DATABASE_DIRECT_URL=… python -m screed_api.release preflight`.",
        "Run `SCREED_ADMIN_TOKEN=… python -m screed_api.release monitor`.",
        '```bash\npython -m screed_api.recovery verify --url "$URL" \\\n  --manifest m\n```',
        '```bash\ncurl -H "Authorization: Bearer $ADMIN_API_TOKEN" https://api.example\n```',
        '```bash\npython -c "import secrets; print(secrets.token_urlsafe(48))"\n```',
        "```bash\ncurl -k https://api.example\n```",
    ],
)
def test_each_known_mistake_is_noticed(text: str) -> None:
    assert problems(text)

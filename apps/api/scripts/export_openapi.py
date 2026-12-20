"""Write the API's OpenAPI document for the web client's generated types.

    python scripts/export_openapi.py ../web/openapi.json   # write
    python scripts/export_openapi.py --check ../web/openapi.json  # CI: fail if stale

The document is produced from the FastAPI app with default settings and no
database; output is deterministic (sorted keys, two-space indentation).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from screed_api.config import Settings
from screed_api.main import create_app


def document() -> str:
    app = create_app(Settings(_env_file=None, database_url=None))  # type: ignore[call-arg]
    return json.dumps(app.openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str]) -> int:
    check = "--check" in argv
    paths = [a for a in argv if not a.startswith("--")]
    if len(paths) != 1:
        print(__doc__)
        return 2
    target = Path(paths[0])
    content = document()
    if check:
        if not target.exists() or target.read_text(encoding="utf-8") != content:
            print(f"{target} is stale: run scripts/export_openapi.py {target}", file=sys.stderr)
            return 1
        print(f"{target} is up to date")
        return 0
    target.write_text(content, encoding="utf-8")
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

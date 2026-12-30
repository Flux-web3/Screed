"""Write the names of countries and regions the website's search box must know.

    python scripts/export_places.py ../web/src/lib/place-names.json   # write

``tests/test_multi_search_unit.py`` fails when the file is stale.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from screed_api import geo


def document() -> str:
    return json.dumps(geo.known_place_names(), indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    Path(sys.argv[1]).write_text(document(), encoding="utf-8")

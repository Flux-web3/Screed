"""Vercel entrypoint for the SCREED API (a single ASGI function).

Vercel looks for a top-level ``app`` in ``index.py``. The package lives in
``src/``; when the builder installs dependencies without installing the
package itself, ``src`` is put on the path so the same code runs either way.
Settings come from the environment and an unsafe production configuration
stops start-up, exactly as under uvicorn.
"""

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parent / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from screed_api.main import app  # noqa: E402

__all__ = ["app"]

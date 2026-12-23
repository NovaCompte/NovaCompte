"""Application version, read from the VERSION file at the repository root.

The file is the single source of truth: the release process bumps it and tags the commit
vX.Y.Z, and the backend exposes it (GET /health, FastAPI metadata) so the interface can show it.
"""

from functools import lru_cache
from pathlib import Path

VERSION_FILE = Path(__file__).resolve().parent.parent / "VERSION"


@lru_cache(maxsize=1)
def get_version() -> str:
    """Version string from VERSION (for example "1.1.0" or "1.1.0-dev").

    Returns "inconnue" when the file is missing or empty, so a broken checkout still starts.
    Cached: the file only changes with a new release, which restarts the server.
    """
    try:
        text = VERSION_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return "inconnue"
    return text or "inconnue"

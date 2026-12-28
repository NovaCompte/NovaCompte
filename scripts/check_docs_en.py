"""Tell which sections of the French documents changed since their English version was written.

docs/en/source.json keeps, for each translated document, the fingerprint of every French section
(anchor -> fingerprint) at the time of its translation. A section that is new, changed or removed
must be translated again, then accepted.

Usage:
    python scripts/check_docs_en.py            list the sections to translate, exit 1 if any
    python scripts/check_docs_en.py --accept   the English is up to date: keep the new fingerprints
"""

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.services import help_docs  # noqa: E402 - needs the root on the path

DOCUMENTS = ("demarrage", "guide-utilisateur", "installation-web")
SOURCES = ROOT / "docs" / "en" / "source.json"


def _fingerprints(name: str) -> dict[str, str]:
    """Anchor -> short fingerprint of each section of a French document, headings included."""
    text = (ROOT / "docs" / f"{name}.md").read_text(encoding="utf-8")
    return {
        section.anchor: hashlib.sha256("\n".join([section.title, *section.body]).strip().encode("utf-8")).hexdigest()[:12]
        for section in help_docs._sections(text, name)
    }


def current() -> dict[str, dict[str, str]]:
    """Fingerprints of the French documents as they are now."""
    return {name: _fingerprints(name) for name in DOCUMENTS}


def to_translate() -> list[str]:
    """Sections whose French is not the one that was translated, as "document#anchor"."""
    kept = json.loads(SOURCES.read_text(encoding="utf-8")) if SOURCES.exists() else {}
    now = current()
    return [
        f"{name}#{anchor}"
        for name in DOCUMENTS
        for anchor in {**now[name], **kept.get(name, {})}
        if now[name].get(anchor) != kept.get(name, {}).get(anchor)
    ]


def main(arguments: list[str]) -> int:
    """Command line entry point; see the module docstring."""
    if arguments == ["--accept"]:
        SOURCES.write_text(json.dumps(current(), indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        return 0
    left = to_translate()
    print("\n".join(left) or "docs/en est à jour.")
    return 1 if left else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""Blank-installer check: fail the build when a staged folder holds personal data or unshipped files.

Usage: python packaging/check_clean.py <folder> [<folder> ...]
Exit code 0 when every folder is clean, 1 when something forbidden was found (each path is
printed), 2 when a folder does not exist.

Forbidden anywhere: databases and their SQLite side files, key files, Money extractions and
exports, bank statements, and the "Exemple file" folder. Forbidden at the root: the data,
backups, imports and logs folders of a data folder. Forbidden in docs/: the documents the Help
tab does not read (superpowers, avancement.html, the suivi folder with the project tracking files,
the changelog). Forbidden in the application code: compiled
files copied from the dev tree (the libraries of the staged Python keep the ones pip compiled).
"""

import fnmatch
import os
import sys
from pathlib import Path

FORBIDDEN_FILE_PATTERNS = (
    "*.db",
    "*.db-wal",
    "*.db-shm",
    "*.db-journal",
    "*.keys.json",
    "*.jsonl",
    "*.qif",
    "*.ofx",
    "*.mny",
    "*.nmx",
)
FORBIDDEN_ROOT_FOLDERS = ("data", "backups", "imports", "logs")
FORBIDDEN_FOLDERS_ANYWHERE = ("exemple file",)
# Project tracking files: they hold personal details (accounts, people, real figures).
FORBIDDEN_PATHS = (
    "docs/superpowers",
    "docs/avancement.html",
    "docs/suivi",
)
APP_CODE_FOLDERS = ("backend", "frontend", "launcher", "docs")


def _is_forbidden(relative: str, is_dir: bool) -> bool:
    """Tell whether one path, relative to the staged root in POSIX form, may not be shipped."""
    parts = relative.split("/")
    name = parts[-1].lower()
    if relative.lower() in FORBIDDEN_PATHS:
        return True
    if is_dir:
        if len(parts) == 1 and name in FORBIDDEN_ROOT_FOLDERS:
            return True
        if name in FORBIDDEN_FOLDERS_ANYWHERE:
            return True
        return parts[0].lower() in APP_CODE_FOLDERS and name == "__pycache__"
    if any(fnmatch.fnmatch(name, pattern) for pattern in FORBIDDEN_FILE_PATTERNS):
        return True
    return parts[0].lower() in APP_CODE_FOLDERS and name.endswith(".pyc")


def find_forbidden(root: Path) -> list[str]:
    """Return the forbidden paths under root, relative and in POSIX form, sorted.

    A forbidden folder is reported once, without what it contains. Symbolic links to folders are
    not followed (the build never makes any).
    """
    found: list[str] = []
    for current, dirs, files in os.walk(root, followlinks=False):
        base = Path(current).relative_to(root).as_posix()
        prefix = "" if base == "." else base + "/"
        kept = []
        for name in dirs:
            if _is_forbidden(prefix + name, is_dir=True):
                found.append(prefix + name)
            else:
                kept.append(name)
        dirs[:] = kept
        found.extend(prefix + name for name in files if _is_forbidden(prefix + name, is_dir=False))
    return sorted(found)


def main(argv: list[str] | None = None) -> int:
    """Check each folder given on the command line; see the module docstring for the exit codes."""
    folders = sys.argv[1:] if argv is None else argv
    if not folders:
        print("Usage : check_clean.py <dossier> [<dossier> ...]")
        return 2
    status = 0
    for folder in folders:
        root = Path(folder)
        if not root.is_dir():
            print(f"Dossier introuvable : {root}")
            return 2
        forbidden = find_forbidden(root)
        for relative in forbidden:
            print(f"Interdit dans un installateur vierge : {root / relative}")
        if forbidden:
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())

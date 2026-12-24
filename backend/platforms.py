"""Which computer NovaCompte runs on, asked in one place so that tests can pretend, and what a Mac needs around files.

A Mac is told apart from "not Windows": the Docker server runs on Linux, has no desktop, and must
never take a path written for the Mac application.
"""

import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

FINDER_FILE = ".DS_Store"
"""File the Finder writes in every folder it shows (icon positions): never the user's, nor NovaCompte's."""


def is_mac() -> bool:
    """Tell whether this is macOS."""
    return sys.platform == "darwin"


def name() -> str:
    """Name the system for the page (/health): "windows", "mac" or "linux"."""
    if is_mac():
        return "mac"
    return "windows" if sys.platform == "win32" else "linux"


def is_finder_file(name: str) -> bool:
    """Tell whether name, a file and not a folder, is one the Finder leaves behind on a Mac."""
    return name == FINDER_FILE and is_mac()


def make_private(folder: Path) -> None:
    """On a Mac, let only its owner open folder; elsewhere do nothing.

    A new folder is readable by every account of the Mac, while the Windows user folders are not.
    A disk that keeps no rights (a USB key) refuses: that is logged and the folder is used as it is.
    """
    if not is_mac():
        return
    try:
        os.chmod(folder, 0o700)
    except OSError:
        logger.warning("The folder %s could not be kept for its owner only", folder, exc_info=True)


def create_folder(folder: Path) -> None:
    """Create folder and its missing parents, each for its owner only on a Mac. One that exists keeps its rights."""
    missing, current = [], folder
    while not current.exists() and current != current.parent:
        missing.append(current)
        current = current.parent
    folder.mkdir(parents=True, exist_ok=True)
    for path in missing:
        make_private(path)

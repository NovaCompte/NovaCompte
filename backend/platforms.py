"""Which computer NovaCompte runs on, asked in one place so that tests can pretend.

A Mac is told apart from "not Windows": the Docker server runs on Linux, has no desktop, and must
never take a path written for the Mac application.
"""

import sys


def is_mac() -> bool:
    """Tell whether this is macOS."""
    return sys.platform == "darwin"

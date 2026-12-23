"""Entry point of ``python -m backend.mcp.desktop_extension <folder>`` (used by packaging/build.ps1)."""

import sys

from backend.mcp.desktop_extension import main

sys.exit(main(sys.argv[1:]))

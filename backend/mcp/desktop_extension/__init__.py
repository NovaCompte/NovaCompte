"""Build the Claude Desktop extension (.mcpb) that connects Claude Desktop to NovaCompte.

A .mcpb file is a zip holding manifest.json at its root and the server it starts (format
"MCP Bundles", manifest_version 0.3, github.com/modelcontextprotocol/mcpb, read on
2026-11-20). Claude Desktop only starts local stdio servers from an extension, so the bundled
server is bridge.js, a dependency-free Node script that forwards stdio to the HTTP endpoint
/mcp with the bearer token. Node.js ships with Claude Desktop, so the user installs nothing.

The token is never written into the file: the manifest declares it as a sensitive user_config
field that Claude Desktop asks for when the extension is installed. The endpoint URL is a second
field whose default is the address the page was opened with, so a server on another port works.

The installer ships a ready-made file (BUNDLED_FOLDER at the application root, written by
packaging/build.ps1 through ``python -m backend.mcp.desktop_extension``): the Options tab shows it
in the file explorer, so the user picks it from Claude Desktop without downloading anything.
"""

import io
import json
import re
import sys
import zipfile
from pathlib import Path

from backend.version import get_version

BRIDGE_PATH = Path(__file__).resolve().parent / "bridge.js"
EXTENSION_NAME = "newmoney"
EXTENSION_FILENAME = "newmoney.mcpb"
APP_ROOT = Path(__file__).resolve().parents[3]
"""The application folder: the repository root, or the install folder of the packaged app."""
BUNDLED_FOLDER = "Claude Desktop"
"""Folder, at the application root, that holds the extension shipped by the installer."""
DEFAULT_URL = "http://127.0.0.1:8000/mcp"
"""Address written into the shipped extension: the first port the launcher tries."""
MANIFEST_VERSION = "0.3"
FALLBACK_VERSION = "0.0.0"
"""Used when VERSION is missing ("inconnue"): the manifest needs a semantic version."""
SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")


def _extension_version() -> str:
    """Return the application version when it is a semantic version, else FALLBACK_VERSION."""
    version = get_version()
    return version if SEMVER.match(version) else FALLBACK_VERSION


def build_manifest(url: str) -> dict:
    """Return the manifest.json content for an extension pointing at url by default.

    The bridge reads NEWMONEY_MCP_URL and NEWMONEY_MCP_TOKEN, filled by Claude Desktop from the
    two user_config fields (${user_config.<key>} substitution).
    """
    return {
        "manifest_version": MANIFEST_VERSION,
        "name": EXTENSION_NAME,
        "display_name": "NovaCompte",
        "version": _extension_version(),
        "description": "Donne à Claude un accès à vos finances NovaCompte, sur cet ordinateur.",
        "long_description": (
            "Relie Claude Desktop au serveur MCP de NovaCompte (onglet Options, Assistants IA). "
            "NovaCompte doit être lancé et déverrouillé, et l'accès MCP activé. "
            "Claude ne supprime rien et ne catégorise rien sans votre validation."
        ),
        "author": {"name": "NovaCompte"},
        "server": {
            "type": "node",
            "entry_point": "server/bridge.js",
            "mcp_config": {
                "command": "node",
                "args": ["${__dirname}/server/bridge.js"],
                "env": {
                    "NEWMONEY_MCP_URL": "${user_config.url}",
                    "NEWMONEY_MCP_TOKEN": "${user_config.token}",
                },
            },
        },
        "user_config": {
            "token": {
                "type": "string",
                "title": "Jeton d'accès NovaCompte",
                "description": "NovaCompte, Options, Assistants IA, carte Claude Desktop.",
                "sensitive": True,
                "required": True,
            },
            "url": {
                "type": "string",
                "title": "Adresse du serveur MCP",
                "description": "A changer seulement si NovaCompte écoute sur un autre port.",
                "default": url,
                "required": True,
            },
        },
        "compatibility": {"platforms": ["win32", "darwin", "linux"], "runtimes": {"node": ">=18.0.0"}},
        "keywords": ["finances", "budget", "new money"],
    }


def build_extension(url: str) -> bytes:
    """Return the .mcpb file (zip bytes): manifest.json at the root and server/bridge.js."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(build_manifest(url), ensure_ascii=False, indent=2) + "\n")
        archive.write(BRIDGE_PATH, "server/bridge.js")
    return buffer.getvalue()


def bundled_extension_path() -> Path:
    """Path of the extension shipped with the application (it may be missing in a source checkout)."""
    return APP_ROOT / BUNDLED_FOLDER / EXTENSION_FILENAME


def default_url_of(path: Path) -> str | None:
    """Return the default endpoint URL written in the manifest of the .mcpb at path, or None if unreadable."""
    try:
        with zipfile.ZipFile(path) as archive:
            manifest = json.loads(archive.read("manifest.json"))
        return manifest["user_config"]["url"]["default"]
    except (OSError, KeyError, TypeError, ValueError, zipfile.BadZipFile):
        return None


def write_extension(folder: Path, url: str = DEFAULT_URL) -> Path:
    """Write the extension pointing at url into folder (created if needed); return the file path."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / EXTENSION_FILENAME
    path.write_bytes(build_extension(url))
    return path


def main(argv: list[str]) -> int:
    """Command line used by the build: write the extension into the folder given as first argument."""
    if len(argv) != 1:
        print("usage: python -m backend.mcp.desktop_extension <folder>", file=sys.stderr)
        return 2
    print(write_extension(Path(argv[0])))
    return 0

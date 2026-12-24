"""REST routes that help connect Claude to the MCP server: /mcp/info, the Claude Desktop extension
and the Claude Code connection through its CLI."""

import subprocess
import sys
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from sqlmodel import Session
from starlette.concurrency import run_in_threadpool

from backend import database, platforms, server_mode
from backend.mcp.desktop_extension import (
    BUNDLED_FOLDER,
    EXTENSION_FILENAME,
    build_extension,
    bundled_extension_path,
    default_url_of,
    write_extension,
)
from backend.mcp.server import is_mcp_enabled, mcp_server
from backend.mcp.tools import TOOL_KINDS, WRITE
from backend.security import claude_cli, mcp_token, mcp_usage
from backend.security.guard import is_loopback_address
from backend.security.mcp_token import CLAUDE_CODE, create_token, delete_token

router = APIRouter(prefix="/mcp", tags=["mcp"])

LOCAL_ONLY_EXTENSION = (
    "Le dossier ne s'ouvre que sur l'ordinateur qui fait tourner NovaCompte : "
    "utilisez Télécharger l'extension."
)
LOCAL_ONLY_CLAUDE_CODE = (
    "Claude Code ne se connecte que depuis l'ordinateur qui fait tourner NovaCompte : "
    "copiez la commande et lancez-la dans un terminal."
)
SERVER_MODE_MESSAGE = (
    "Cette action n'est pas disponible sur un serveur : elle se fait depuis l'ordinateur où Claude est installé"
)
SERVER_MODE_EXTENSION_MESSAGE = (
    "Sur un serveur, le dossier ne peut pas s'ouvrir : utilisez Télécharger l'extension"
)
NO_DATA_FOLDER = "Aucun dossier de données disponible pour y écrire l'extension : utilisez Télécharger l'extension."


def _refuse_in_server_mode(detail: str = SERVER_MODE_MESSAGE) -> None:
    """Raise 409 with detail in server mode: the server has no desktop, no explorer and no Claude Code CLI."""
    if server_mode.enabled():
        raise HTTPException(status_code=409, detail=detail)


def _page_mcp_url(request: Request) -> str:
    """The /mcp address as seen by the page (scheme and host of the request)."""
    host = request.headers.get("host") or request.url.netloc
    return f"{request.url.scheme}://{host}/mcp"


def show_in_file_explorer(path: Path) -> bool:
    """Open the file explorer (on a Mac, the Finder) on the folder of path with the file selected.

    Returns False on another system (nothing is opened). On Windows the command line is a single string:
    explorer.exe parses "/select," itself and needs the path quoted after the comma, which the
    list form of subprocess would not produce. Its exit code means nothing, so it is not awaited.
    """
    if platforms.is_mac():
        subprocess.Popen(["/usr/bin/open", "-R", str(path)])
        return True
    if sys.platform != "win32":
        return False
    subprocess.Popen(f'explorer /select,"{path}"')
    return True


def _tokens_configured() -> dict[str, bool]:
    """Tell, for each client, whether the guard accepts a token of it (never its hash).

    What the guard accepts, not what the database holds: in a new folder Claude works with the
    hash kept on the computer (mcp_token.tokens_configured).
    """
    return mcp_token.tokens_configured()


@router.get("/extension.mcpb")
def mcp_extension(request: Request) -> Response:
    """Download the Claude Desktop extension, whose default URL is the address the page uses.

    Behind the session guard like every data route. The token is not inside: Claude Desktop
    asks for it when the extension is installed.
    """
    return Response(
        content=build_extension(_page_mcp_url(request)),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{EXTENSION_FILENAME}"'},
    )


@router.post("/extension/show")
def show_extension(request: Request) -> dict:
    """Show the Claude Desktop extension file in the file explorer of this computer.

    The file shipped by the installer is used when its default address is the page's one.
    Otherwise (source checkout, NovaCompte on another port) a matching file is written into the
    data folder, never into the install folder, which may not be writable. Only from this
    computer (403 otherwise): the explorer opens on the screen of the PC that runs NovaCompte.
    409 in server mode.

    Returns {"path", "opened", "bundled"}: opened is False when no explorer could be started.
    """
    _refuse_in_server_mode(SERVER_MODE_EXTENSION_MESSAGE)
    if not is_loopback_address(request.client.host if request.client else None):
        raise HTTPException(status_code=403, detail=LOCAL_ONLY_EXTENSION)
    url = _page_mcp_url(request)
    path = bundled_extension_path()
    bundled = path.is_file() and default_url_of(path) == url
    if not bundled:
        if database.DATA_ROOT is None or database.data_folder_missing():
            raise HTTPException(status_code=409, detail=NO_DATA_FOLDER)
        path = write_extension(database.DATA_ROOT / BUNDLED_FOLDER, url)
    return {"path": str(path), "opened": show_in_file_explorer(path), "bundled": bundled}


def _require_this_computer(request: Request) -> None:
    """Raise 403 unless the request comes from the computer that runs NovaCompte.

    The Claude Code CLI runs on that computer and edits that user's configuration: another
    computer of the network must not trigger it. 409 in server mode.
    """
    _refuse_in_server_mode()
    if not is_loopback_address(request.client.host if request.client else None):
        raise HTTPException(status_code=403, detail=LOCAL_ONLY_CLAUDE_CODE)


def _find_cli() -> Path:
    """Return the Claude Code CLI, or raise 409 with the message that sends to the manual command."""
    cli = claude_cli.find_claude()
    if cli is None:
        raise HTTPException(status_code=409, detail=claude_cli.CLI_MISSING_MESSAGE)
    return cli


def _create_code_token() -> str:
    """Create (or replace) the Claude Code token in its own session and return it."""
    with Session(database.engine) as session:
        return create_token(session, CLAUDE_CODE)


def _delete_code_token() -> None:
    """Remove the Claude Code token (it stops working at once)."""
    with Session(database.engine) as session:
        delete_token(session, CLAUDE_CODE)


@router.post("/claude-code/connect")
async def connect_claude_code(request: Request) -> dict:
    """Create the Claude Code token and register NovaCompte in Claude Code with its CLI.

    Only from this computer (403). 409 when the CLI is not found: no token is created then.
    Returns {"connected", "token", "detail"}: when the CLI fails, the token is still returned
    so the page can show the command to run by hand. The Claude Desktop token is not touched.
    """
    _require_this_computer(request)
    cli = _find_cli()
    token = await run_in_threadpool(_create_code_token)
    connected, detail = await run_in_threadpool(claude_cli.add_server, cli, _page_mcp_url(request), token)
    return {"connected": connected, "token": token, "detail": detail}


@router.post("/claude-code/disconnect")
async def disconnect_claude_code(request: Request) -> dict:
    """Remove NovaCompte from Claude Code (its CLI) and delete the Claude Code token.

    Only from this computer (403); 409 when the CLI is not found. The token is deleted even if
    the CLI could not remove the entry: an entry left behind then simply gets refused.
    Returns {"removed", "detail"}.
    """
    _require_this_computer(request)
    cli = _find_cli()
    removed, detail = await run_in_threadpool(claude_cli.remove_server, cli)
    await run_in_threadpool(_delete_code_token)
    return {"removed": removed, "detail": detail}


@router.get("/info")
async def mcp_info(request: Request) -> dict:
    """Connection details for the Options tab. Answers even when MCP is disabled.

    Returns the switch state, the URL, whether a token exists (token_configured: any client;
    tokens: per client), the last accepted call and the last refusal of this run (time, client
    User-Agent, refusal message), the last accepted call of each client (clients), and the tools.
    claude_cli is always False in server mode.
    """
    host = request.headers.get("host") or request.url.netloc
    tools = await mcp_server.list_tools()
    tokens = await run_in_threadpool(_tokens_configured)
    return {
        "enabled": await run_in_threadpool(is_mcp_enabled),
        "token_configured": any(tokens.values()),
        "tokens": tokens,
        "claude_cli": not server_mode.enabled()
        and await run_in_threadpool(lambda: claude_cli.find_claude() is not None),
        "url": f"{request.url.scheme}://{host}/mcp",
        **mcp_usage.snapshot(),
        "tools": [
            {
                "name": tool.name,
                "description": tool.description or "",
                "kind": TOOL_KINDS.get(tool.name, WRITE),
            }
            for tool in tools
        ],
    }

"""Register NovaCompte in Claude Code through its own command line (`claude mcp add`), C-183.

Without it, connecting Claude Code meant copying a command holding a token that is shown once,
and every regeneration left Claude Code with a stale token. NovaCompte runs on the user's own
computer, under the user's account, so it can run the same command itself.

The configuration file of Claude Code (~/.claude.json) is never edited here: it is large,
rewritten all the time by Claude Code and may hold duplicate keys that a JSON round trip would
lose. Only the CLI touches it.
"""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from backend import platforms

SERVER_NAME = "newmoney"
TIMEOUT_SECONDS = 30
"""Longest wait for one connection (remove then add) or one removal."""
REMOVE_TIMEOUT_SECONDS = 10
MIN_ADD_TIMEOUT_SECONDS = 1
MAX_DETAIL_LENGTH = 300
MAC_TOOL_FOLDERS = (Path("/opt/homebrew/bin"), Path("/usr/local/bin"))
"""Where Homebrew and npm put their commands on a Mac: outside the PATH of an application started from the Dock."""
CLI_MISSING_MESSAGE = (
    "Claude Code est introuvable sur cet ordinateur : lancez vous-même la commande ci-dessous "
    "dans un terminal."
)


def find_claude() -> Path | None:
    """Return the Claude Code executable, or None when it is not installed.

    Looked for on the PATH first, then where the native installer puts it (~/.local/bin) and
    where npm puts it (%APPDATA%\\npm): NovaCompte is often started from a shortcut whose PATH
    does not hold the user's additions. The same goes for an application started from the Dock of
    a Mac, where Homebrew and npm have their own folders (MAC_TOOL_FOLDERS).
    """
    found = shutil.which("claude")
    if found:
        return Path(found)
    if platforms.is_mac():
        candidates = [folder / "claude" for folder in (Path.home() / ".local" / "bin", *MAC_TOOL_FOLDERS)]
        return next((path for path in candidates if path.is_file()), None)
    candidates = [Path.home() / ".local" / "bin" / "claude.exe"]
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(Path(appdata) / "npm" / "claude.cmd")
    return next((path for path in candidates if path.is_file()), None)


def _environment() -> dict[str, str] | None:
    """Return the environment of the CLI: on a Mac, the PATH gains MAC_TOOL_FOLDERS; None elsewhere (inherited).

    The npm version of Claude Code is a script that starts "node", in one of those folders too.
    """
    if not platforms.is_mac():
        return None
    folders = [os.environ.get("PATH", ""), *map(str, MAC_TOOL_FOLDERS)]
    return {**os.environ, "PATH": os.pathsep.join(folder for folder in folders if folder)}


def _kill_tree(process: subprocess.Popen) -> None:
    """Kill process and every process it started, then close its pipes without reading them.

    With the npm shim (claude.cmd) the process is cmd.exe and the real work runs in a node.exe
    child that holds the same pipes: killing cmd.exe alone, as subprocess.run does on a
    timeout, then waiting for the pipes to close, would hang until node ends. taskkill /T takes
    the whole tree.
    """
    if sys.platform == "win32":
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(process.pid)],
                stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        process.kill()
    except OSError:
        pass
    for pipe in (process.stdout, process.stderr):
        if pipe is not None:
            pipe.close()


def _run(cli: Path, *args: str, timeout: float = TIMEOUT_SECONDS) -> tuple[bool, str]:
    """Run the CLI with args (no shell, no console window, no stdin, timeout seconds at most).

    stdin is closed so that a CLI asking a question fails at once instead of waiting on the
    server's own input. On a timeout the whole process tree is killed (_kill_tree).
    Returns (success, text): the output of the command, or why it could not run, cut to a
    readable length.
    """
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        process = subprocess.Popen(
            [str(cli), *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=flags,
            env=_environment(),
        )
    except OSError as error:
        return False, f"Claude Code n'a pas pu être lancé : {error}"
    try:
        out, err = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(process)
        return False, f"Claude Code n'a pas répondu à temps ({TIMEOUT_SECONDS} secondes au plus)."
    text = ((err or "").strip() or (out or "").strip())[:MAX_DETAIL_LENGTH]
    return process.returncode == 0, text


def remove_server(cli: Path, timeout: float = TIMEOUT_SECONDS) -> tuple[bool, str]:
    """Remove the newmoney server from the user configuration of Claude Code."""
    return _run(cli, "mcp", "remove", "--scope", "user", SERVER_NAME, timeout=timeout)


def add_server(cli: Path, url: str, token: str) -> tuple[bool, str]:
    """Register (or replace) the newmoney server in the user configuration of Claude Code.

    The previous entry is removed first, its failure ignored: `claude mcp add` refuses a name
    that already exists. Both commands share one deadline of TIMEOUT_SECONDS (the remove gets
    REMOVE_TIMEOUT_SECONDS at most), so the page waits 30 s at most. The token never appears in
    the returned text.
    """
    deadline = time.monotonic() + TIMEOUT_SECONDS
    remove_server(cli, timeout=REMOVE_TIMEOUT_SECONDS)
    remaining = max(deadline - time.monotonic(), MIN_ADD_TIMEOUT_SECONDS)
    ok, text = _run(
        cli, "mcp", "add", "--scope", "user", "--transport", "http", SERVER_NAME, url,
        "--header", f"Authorization: Bearer {token}", timeout=remaining,
    )
    return ok, text.replace(token, "<jeton>")

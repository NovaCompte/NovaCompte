"""Tell Claude which account folder is open.

One Claude connection serves every account folder of the computer, and the user can switch
folders, so the name of the open folder is given in the server instructions, at the end of
every tool answer and in the refusal messages. The application restarts on each folder change,
so the instructions are computed once at import; the note and the refusals read the name at
each call, which also follows a rename without a restart.
"""

from typing import Any

from mcp.types import CallToolResult, TextContent

from backend import app_settings, database


def folder_label() -> str | None:
    """Name of the folder this process runs on (database.DATA_ROOT), read at each call.

    The data_dir setting is not used: after a folder switch it names the next folder while the
    tools still serve the old one until the restart. None in server mode (no list there), without
    a data folder, or when the running folder is not listed.
    """
    root = database.DATA_ROOT
    folder = app_settings.folder_for_path(root) if root is not None else None
    return folder.name if folder else None


def server_instructions() -> str | None:
    """Sentence for the MCP server instructions, or None without a folder name."""
    label = folder_label()
    if label is None:
        return None
    return (
        f'Ce serveur donne accès au dossier de comptes "{label}" de NovaCompte. '
        "Un seul dossier est ouvert à la fois ; chaque réponse d'outil rappelle lequel."
    )


def tool_note() -> str | None:
    """Note appended to every tool answer, or None without a folder name."""
    label = folder_label()
    return None if label is None else f'Dossier de comptes ouvert : "{label}".'


def with_folder(message: str) -> str:
    """Return message followed by the folder name in parentheses, unchanged without a name."""
    label = folder_label()
    return message if label is None else f'{message} (dossier "{label}")'


class FolderNoteMiddleware:
    """MCP server middleware adding the folder note as a last text block of every tool answer.

    The note is added to `content` only: structured content and the error flag are untouched,
    so a failing tool stays an error. A handler result is a pydantic object or a dictionary
    (camelCase keys on the wire), both are handled.
    """

    async def __call__(self, ctx: Any, call_next: Any) -> Any:
        """Run the rest of the chain and, for tools/call, append the note to the result content."""
        result = await call_next(ctx)
        if ctx.method != "tools/call":
            return result
        note = tool_note()
        if note is None:
            return result
        if isinstance(result, dict):
            content = result.get("content")
            if isinstance(content, list):
                content.append({"type": "text", "text": note})
        elif isinstance(result, CallToolResult):
            result.content.append(TextContent(type="text", text=note))
        return result

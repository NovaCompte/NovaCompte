"""Regenerate the parts of the documentation that are derived from the code.

Blocks live between `<!-- AUTO:<name> -->` and `<!-- /AUTO:<name> -->` markers.
In docs/architecture.md:
- db-schema: Mermaid erDiagram of the SQLModel tables;
- api-routes: table of the REST routes;
- mcp-tools: table of the MCP tools.
In docs/guide-utilisateur.md:
- mcp-tools-guide: what Claude can do, read tools first (the list the Options tab used to show).

Usage:
    python scripts/gen_docs.py          rewrite the blocks
    python scripts/gen_docs.py --check  exit 1 if a block is stale (used by tests)
"""

import asyncio
import re
import sys
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ARCHITECTURE = ROOT / "docs" / "architecture.md"
GUIDE = ROOT / "docs" / "guide-utilisateur.md"
_FIRST_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÀ-Ý])")


def _cell(text: str) -> str:
    """Escape a value for a Markdown table cell."""
    return text.replace("|", "\\|").replace("\n", " ").strip()


def render_db_schema() -> str:
    """Mermaid erDiagram of every table: columns with type, PK/FK markers, one relation per foreign key."""
    from sqlmodel import SQLModel

    import backend.models  # noqa: F401  (registers the tables on SQLModel.metadata)

    tables = sorted(SQLModel.metadata.tables.values(), key=lambda table: table.name)
    lines = ["```mermaid", "erDiagram"]
    relations = []
    for table in tables:
        lines.append(f"    {table.name} {{")
        for column in table.columns:
            column_type = re.sub(r"[^A-Za-z0-9]", "", str(column.type)) or "TYPE"
            marker = " PK" if column.primary_key else (" FK" if column.foreign_keys else "")
            lines.append(f"        {column_type} {column.name}{marker}")
            for foreign_key in sorted(column.foreign_keys, key=lambda fk: fk.target_fullname):
                parent = foreign_key.column.table.name
                relations.append(f'    {parent} ||--o{{ {table.name} : "{column.name}"')
        lines.append("    }")
    lines.extend(relations)
    lines.append("```")
    return "\n".join(lines)


def render_api_routes() -> str:
    """Markdown table of the REST routes (method, path, group), sorted by path then method.

    iter_route_contexts walks into the included routers: since FastAPI keeps them as one entry each,
    app.routes alone only shows the routes declared in main.py.
    """
    from fastapi.routing import APIRoute, iter_route_contexts

    from backend.main import app

    rows = []
    for route in iter_route_contexts(app.routes):
        if not isinstance(route.original_route, APIRoute):
            continue
        group = str(route.tags[0]) if route.tags else "-"
        for method in sorted(route.methods - {"HEAD"}):
            rows.append((route.path, method, group))
    rows.sort()
    lines = ["| Méthode | Chemin | Groupe |", "| --- | --- | --- |"]
    lines += [f"| {method} | `{path}` | {group} |" for path, method, group in rows]
    return "\n".join(lines)


def _mcp_tool_rows() -> list[tuple[str, str, str]]:
    """(name, kind, first sentence of the description) of every MCP tool, sorted by name."""
    from backend.mcp.server import mcp_server
    from backend.mcp.tools import TOOL_KINDS

    tools = sorted(asyncio.run(mcp_server.list_tools()), key=lambda tool: tool.name)
    return [
        (tool.name, TOOL_KINDS.get(tool.name, "?"), _FIRST_SENTENCE_RE.split(tool.description or "")[0])
        for tool in tools
    ]


def render_mcp_tools() -> str:
    """Markdown table of the MCP tools: name, kind (lecture or écriture) and first sentence of the description."""
    lines = ["| Outil | Type | Rôle |", "| --- | --- | --- |"]
    for name, kind, summary in _mcp_tool_rows():
        lines.append(f"| `{name}` | {kind} | {_cell(summary)} |")
    return "\n".join(lines)


def render_mcp_tools_guide() -> str:
    """Markdown table of the MCP tools for the user guide: read tools first, then the ones that change data."""
    rows = sorted(_mcp_tool_rows(), key=lambda row: (row[1] != "lecture", row[0]))
    lines = ["| Type | Outil | Ce qu'il fait |", "| --- | --- | --- |"]
    for name, kind, summary in rows:
        lines.append(f"| {kind} | `{name}` | {_cell(summary)} |")
    return "\n".join(lines)


BLOCKS: dict[str, Callable[[], str]] = {
    "db-schema": render_db_schema,
    "api-routes": render_api_routes,
    "mcp-tools": render_mcp_tools,
}
GUIDE_BLOCKS: dict[str, Callable[[], str]] = {
    "mcp-tools-guide": render_mcp_tools_guide,
}
GENERATED_DOCS: dict[Path, dict[str, Callable[[], str]]] = {ARCHITECTURE: BLOCKS, GUIDE: GUIDE_BLOCKS}
"""Each generated document and its blocks."""


def update_blocks(text: str, blocks: dict[str, Callable[[], str]] | None = None) -> str:
    """Return text with every generated block replaced by fresh content.

    Raises ValueError when the start or end marker of a block is missing.
    """
    for name, render in (blocks or BLOCKS).items():
        start, end = f"<!-- AUTO:{name} -->", f"<!-- /AUTO:{name} -->"
        pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.DOTALL)
        if not pattern.search(text):
            raise ValueError(f"Missing markers for generated block '{name}'")
        content = render()
        text = pattern.sub(lambda _: f"{start}\n{content}\n{end}", text, count=1)
    return text


def read_doc(path: Path) -> str:
    """Content of a generated document with LF line endings (git may check it out with CRLF)."""
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def read_architecture() -> str:
    """Content of docs/architecture.md with LF line endings."""
    return read_doc(ARCHITECTURE)


def main(argv: list[str]) -> int:
    """Rewrite the generated documents, or with --check only report whether one is stale."""
    stale = False
    for path, blocks in GENERATED_DOCS.items():
        current = read_doc(path)
        fresh = update_blocks(current, blocks)
        if fresh == current:
            continue
        if "--check" in argv:
            print(f"docs/{path.name} is stale: run `python scripts/gen_docs.py`.", file=sys.stderr)
            stale = True
        else:
            path.write_text(fresh, encoding="utf-8", newline="\n")
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

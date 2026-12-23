import asyncio

import pytest

from backend.mcp.server import mcp_server
from backend.mcp.tools import READ, TOOL_KINDS
from backend.services import help_docs


@pytest.fixture(autouse=True)
def docs_root(tmp_path, monkeypatch):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "demarrage.md").write_text("# NovaCompte\n", encoding="utf-8")
    (tmp_path / "docs" / "guide-utilisateur.md").write_text(
        "# Guide\n\n## Onglet Import\n\nImporter un relevé QIF.\n\n### Doublons\n\nIgnorés.\n\n"
        "## Onglet Options\n\nActiver Claude.\n",
        encoding="utf-8",
    )
    for name in ("architecture", "developpeur"):
        (tmp_path / "docs" / f"{name}.md").write_text(f"# {name}\n", encoding="utf-8")
    monkeypatch.setattr(help_docs, "DOCS_ROOT", tmp_path)


def call(name: str, arguments: dict | None = None):
    from mcp import Client

    async def run():
        async with Client(mcp_server) as client:
            return await client.call_tool(name, arguments or {})

    return asyncio.run(run())


def ok(name: str, arguments: dict | None = None):
    result = call(name, arguments)
    assert not result.is_error, result.content
    return result.structured_content


def test_search_help_returns_sections():
    results = ok("search_help", {"query": "releve"})["result"]
    assert results[0]["doc_id"] == "guide-utilisateur"
    assert results[0]["anchor"] == "onglet-import"


def test_read_help_section():
    section = ok("read_help", {"doc_id": "guide-utilisateur", "anchor": "onglet-import"})["result"]
    assert section.startswith("## Onglet Import")
    assert "Doublons" in section
    assert "Onglet Options" not in section


def test_read_help_whole_document():
    content = ok("read_help", {"doc_id": "guide-utilisateur"})["result"]
    assert content.startswith("# Guide")
    assert "Onglet Options" in content


def test_read_help_unknown_doc_is_error():
    result = call("read_help", {"doc_id": "../CLAUDE"})
    assert result.is_error
    assert "inconnu" in result.content[0].text


def test_help_tools_are_read_kind():
    assert TOOL_KINDS["search_help"] == READ
    assert TOOL_KINDS["read_help"] == READ

"""The English documents follow the French ones, and the Aide tab shows them with the same anchors."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.mcp.tools import TOOL_KINDS
from backend.services import help_docs
from scripts import check_docs_en

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\]\((?!https?:|mailto:)([^)#\s]*)(?:#([^)\s]+))?\)")


def _text(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def _prose(text: str) -> str:
    """The text without its code blocks and inline code, where a link is only an example."""
    return re.sub(r"`[^`\n]*`", "", re.sub(r"^```.*?^```", "", text, flags=re.S | re.M))


def test_every_french_section_is_translated():
    """Translate what is listed in docs/en/, then run: python scripts/check_docs_en.py --accept"""
    assert check_docs_en.to_translate() == []


@pytest.mark.parametrize("name", check_docs_en.DOCUMENTS)
def test_same_headings_in_the_same_order(name):
    french = help_docs._sections(_text(f"docs/{name}.md"), "")
    english = help_docs._sections(_text(f"docs/en/{name}.md"), "")
    assert [section.level for section in english] == [section.level for section in french]


@pytest.mark.parametrize("name", check_docs_en.DOCUMENTS)
def test_same_pictures_and_code_blocks(name):
    french, english = _text(f"docs/{name}.md"), _text(f"docs/en/{name}.md")
    pictures = r"!\[[^\]]*\]\(([^)]+)\)"
    assert re.findall(pictures, english) == re.findall(pictures, french)
    assert english.count("\n```") == french.count("\n```")


def test_english_guide_lists_every_tool():
    guide = _text("docs/en/guide-utilisateur.md")
    assert re.findall(r"^\| (?:read|write) \| `(\w+)` \|", guide, flags=re.M) == re.findall(
        r"^\| (?:lecture|écriture) \| `(\w+)` \|", _text("docs/guide-utilisateur.md"), flags=re.M)
    assert all(f"`{name}`" in guide for name in TOOL_KINDS)


@pytest.mark.parametrize("path", ["README.en.md", *(f"docs/en/{name}.md" for name in check_docs_en.DOCUMENTS)])
def test_links_lead_somewhere_on_github(path):
    """In the files, anchors are the ones GitHub gives to the English headings."""
    source = ROOT / path
    for target, anchor in LINK.findall(_prose(_text(path))):
        if target.startswith("/static/"):
            continue  # a picture of the application
        file = (source.parent / target).resolve() if target else source
        assert file.exists(), f"{path}: {target}"
        if anchor and file.parent == ROOT / "docs" / "en":
            sections = help_docs._sections(file.read_text(encoding="utf-8"), "")
            assert anchor in help_docs._github_anchors(sections), f"{path}: {target}#{anchor}"


def test_help_tab_gives_the_french_anchors_to_the_english_document():
    """A "?" button (data-help) and a link between sections are valid in both languages."""
    for doc in help_docs.DOCS:
        french, english = help_docs.read_doc(doc.id), help_docs.read_doc(doc.id, "en")
        assert [h["anchor"] for h in english["headings"]] == [h["anchor"] for h in french["headings"]]
        known = {h["anchor"] for h in english["headings"]}
        for target, anchor in LINK.findall(_prose(english["content"])):
            if anchor and not target:
                assert anchor in known, f"{doc.id}: #{anchor}"
    guide = help_docs.read_doc("guide-utilisateur", "en")
    assert guide["title"] == "User guide"
    assert {"anchor": "onglet-options", "level": 2, "text": "Settings tab"} in guide["headings"]


def test_search_answers_in_the_language_of_the_reader():
    found = help_docs.search("reconcile", lang="en")
    assert found and found[0]["doc_id"] in ("guide-utilisateur", "demarrage")
    assert [doc["title"] for doc in help_docs.list_docs("en")][:2] == ["Getting started", "User guide"]
    assert help_docs.list_docs()[1]["title"] == "Guide utilisateur"


def test_routes_take_the_language():
    client = TestClient(app)
    assert client.get("/help/docs", params={"lang": "en"}).json()[1]["title"] == "User guide"
    assert client.get("/help/docs/guide-utilisateur", params={"lang": "en"}).json()["headings"][0]["text"] != ""
    assert client.get("/help/search", params={"q": "statement", "lang": "en"}).json()
    assert client.get("/help/docs", params={"lang": "de"}).status_code == 422

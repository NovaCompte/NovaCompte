"""The documentation must follow the code: these tests fail when it drifts."""

from html.parser import HTMLParser
from pathlib import Path

import pytest
from sqlmodel import SQLModel

import backend.models  # noqa: F401
from backend.mcp.tools import TOOL_KINDS
from backend.services import help_docs
from scripts import gen_docs

EM_DASH = "—"


def test_update_blocks_replaces_only_marked():
    text = "avant\n<!-- AUTO:x -->\nvieux\n<!-- /AUTO:x -->\napres\n"
    result = gen_docs.update_blocks(text, {"x": lambda: "neuf"})
    assert result == "avant\n<!-- AUTO:x -->\nneuf\n<!-- /AUTO:x -->\napres\n"


def test_update_blocks_missing_marker_raises():
    with pytest.raises(ValueError):
        gen_docs.update_blocks("<!-- AUTO:x -->\nrien\n", {"x": lambda: "neuf"})


def test_db_schema_lists_every_table():
    schema = gen_docs.render_db_schema()
    assert schema.startswith("```mermaid\nerDiagram")
    for name in SQLModel.metadata.tables:
        assert f"    {name} {{" in schema
    assert 'persons ||--o{ accounts : "person_id"' in schema


def test_api_routes_lists_help_routes():
    routes = gen_docs.render_api_routes()
    assert "| GET | `/help/search` | help |" in routes
    assert "HEAD" not in routes


def test_mcp_tools_lists_every_tool():
    tools = gen_docs.render_mcp_tools()
    for name in TOOL_KINDS:
        assert f"| `{name}` |" in tools


def test_architecture_generated_blocks_are_fresh():
    text = gen_docs.read_architecture()
    assert gen_docs.update_blocks(text) == text, "run: python scripts/gen_docs.py"


def test_guide_tool_list_is_fresh_and_read_tools_come_first():
    text = gen_docs.read_doc(gen_docs.GUIDE)
    assert gen_docs.update_blocks(text, gen_docs.GUIDE_BLOCKS) == text, "run: python scripts/gen_docs.py"
    table = gen_docs.render_mcp_tools_guide()
    for name in TOOL_KINDS:
        assert f"| `{name}` |" in table
    kinds = [line.split("|")[1].strip() for line in table.splitlines()[2:]]
    assert kinds == sorted(kinds, key=lambda kind: kind != "lecture")


@pytest.mark.parametrize("doc", help_docs.DOCS, ids=lambda doc: doc.id)
def test_docs_exist_and_not_empty(doc):
    path = help_docs.DOCS_ROOT / doc.path
    assert path.exists(), doc.path
    assert path.read_text(encoding="utf-8").strip(), doc.path


@pytest.mark.parametrize("doc", help_docs.DOCS, ids=lambda doc: doc.id)
def test_docs_have_no_em_dash(doc):
    assert EM_DASH not in (help_docs.DOCS_ROOT / doc.path).read_text(encoding="utf-8")


class _PanelParser(HTMLParser):
    """Collect, for each section.tab-panel, the data-help values found inside it."""

    def __init__(self) -> None:
        super().__init__()
        self.panels: dict[str, list[str]] = {}
        self._current: str | None = None
        self._depth = 0

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "section" and "tab-panel" in (attributes.get("class") or "").split():
            self._current = attributes["id"]
            self._depth = 0
            self.panels[self._current] = []
        if self._current is not None:
            if tag == "section":
                self._depth += 1
            if "data-help" in attributes:
                self.panels[self._current].append(attributes["data-help"])

    def handle_endtag(self, tag):
        if self._current is not None and tag == "section":
            self._depth -= 1
            if self._depth == 0:
                self._current = None


def _panels() -> dict[str, list[str]]:
    parser = _PanelParser()
    parser.feed((gen_docs.ROOT / "frontend" / "index.html").read_text(encoding="utf-8"))
    return parser.panels


def test_every_tab_has_help_button():
    panels = _panels()
    assert "tab-aide" in panels
    missing = [panel for panel, links in panels.items() if panel != "tab-aide" and not links]
    assert missing == []


def test_help_links_resolve():
    for panel, links in _panels().items():
        for link in links:
            doc_id, _, anchor = link.partition("#")
            anchors = {heading["anchor"] for heading in help_docs.read_doc(doc_id)["headings"]}
            assert anchor in anchors, f"{panel}: {link}"


MARKED_HEADINGS_JS = r"""
const marked = require(process.argv[1]);
const text = require("fs").readFileSync(0, "utf8");
const html = marked.parse(text);
const levels = [...html.matchAll(/<h([1-6])[^>]*>/g)].map((m) => Number(m[1]));
process.stdout.write(JSON.stringify(levels));
"""


@pytest.mark.parametrize("doc", help_docs.DOCS, ids=lambda doc: doc.id)
def test_headings_match_marked(doc):
    """The browser assigns server anchors to rendered headings by position: both lists must match."""
    import json
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    marked_js = gen_docs.ROOT / "frontend" / "assets" / "marked.umd.js"
    text = (help_docs.DOCS_ROOT / doc.path).read_text(encoding="utf-8")
    result = subprocess.run(
        [node, "-e", MARKED_HEADINGS_JS, str(marked_js)],
        input=text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    rendered = json.loads(result.stdout)
    assert rendered == [h["level"] for h in help_docs.read_doc(doc.id)["headings"]]


def test_no_text_follows_a_closing_fence():
    """A line such as "``` Some text" does not close its block: the diagram and all that follows break."""
    root = Path(__file__).resolve().parent.parent
    faults = []
    for path in [root / "README.md", *sorted((root / "docs").glob("*.md"))]:
        inside = False
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if line.lstrip().startswith("```"):
                if inside and line.strip() != "```":
                    faults.append(f"{path.name}:{number}")
                inside = not inside
        if inside:
            faults.append(f"{path.name}: bloc jamais fermé")
    assert faults == []

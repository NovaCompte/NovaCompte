"""frontend/js/help.js: the text helpers of the Aide tab, run in Node with a stub page."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.services import help_docs

HELP_JS = Path(__file__).resolve().parent.parent / "frontend" / "js" / "help.js"

RUNNER_JS = """
const elements = {};
global.window = {};
global.document = {
    addEventListener() {},
    getElementById(id) { return elements[id] || null; },
};
const help = require(process.argv[1]);
const cases = JSON.parse(require("fs").readFileSync(0, "utf8"));
const removed = [];
elements["dhelp-mermaid-1-0"] = { remove() { removed.push("dhelp-mermaid-1-0"); } };
help.removeMermaidLeftovers("help-mermaid-1-0");
process.stdout.write(JSON.stringify({
    folds: cases.folds.map((text) => help.helpFold(text)),
    highlights: cases.highlights.map(([snippet, query]) => help.helpHighlight(snippet, query)),
    removed,
}));
"""

FOLDS = ["Catégorie", "CŒUR", "Straße", "Élément"]
HIGHLIGHTS = [
    ["Les catégories du cœur", "coeur categories"],
    ["Les catégories du cœur", "cœur"],
    ["La Straße est longue", "strasse"],
    ["<b>Ventilé</b>", "ventile"],
]


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
def test_help_text_helpers():
    payload = json.dumps({"folds": FOLDS, "highlights": HIGHLIGHTS})
    completed = subprocess.run(
        ["node", "-e", RUNNER_JS, str(HELP_JS)],
        input=payload, capture_output=True, text=True, check=True, encoding="utf-8",
    )
    result = json.loads(completed.stdout)

    # Same folding as the server search, so the marks match what the server found.
    assert result["folds"] == [help_docs.normalize(text) for text in FOLDS]
    assert result["highlights"] == [
        "Les <mark>catégories</mark> du cœur",  # "coeur" is not "cœur": only categories is marked
        "Les catégories du <mark>cœur</mark>",
        "La <mark>Straße</mark> est longue",
        "&lt;b&gt;<mark>Ventilé</mark>&lt;/b&gt;",
    ]
    assert result["removed"] == ["dhelp-mermaid-1-0"]


def test_server_search_keeps_words_with_non_ascii_letters(monkeypatch, tmp_path):
    doc = tmp_path / "doc.md"
    doc.write_text("# Titre\n\nUn texte au cœur du sujet.\n", encoding="utf-8")
    monkeypatch.setattr(help_docs, "DOCS", (help_docs.HelpDoc("t", "T", "doc.md"),))
    monkeypatch.setattr(help_docs, "DOCS_ROOT", tmp_path)

    results = help_docs.search("cœur")

    assert [r["anchor"] for r in results] == ["titre"]
    assert help_docs._TERM_RE.findall(help_docs.normalize("cœur")) == ["cœur"], "one word, not c + ur"


def test_snippet_is_centred_on_the_word_after_a_length_changing_fold():
    """"ß" folds to "ss": the excerpt must still start around the word, not later."""
    body = "Straße " * 30 + "mot-cible " + "fin " * 40
    snippet = help_docs._snippet(body, ["cible"])
    assert "mot-cible" in snippet
    start = snippet.index("mot-cible")
    assert abs(start - help_docs.SNIPPET_CONTEXT) <= 5

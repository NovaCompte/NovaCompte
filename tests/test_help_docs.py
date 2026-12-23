import pytest

from backend.services import help_docs
from backend.services.errors import NotFoundError

DEMARRAGE = "# NovaCompte\n\nIntro du logiciel.\n\n## Lancer\n\nDouble-clic sur start.bat.\n"
GUIDE = (
    "# Guide utilisateur\n\n"
    "## Onglet Catégories\n\nCréer une Catégorie principale.\n\n"
    "### Archiver\n\nUne catégorie archivée reste sur les anciennes opérations.\n\n"
    "## Onglet Import\n\nPour l'import, choisissez le compte. Un virement est détecté.\n\n"
    "## Virement entre comptes\n\nLier deux opérations.\n"
)
ARCHI = (
    "# Architecture\n\n"
    "## Code\n\n```python\n# not a title\nprint('x')\n```\n\n"
    "## Diagramme\n\n```mermaid\ngraph TD\n  zebulon --> B\n```\n\n"
    "## Exemple\n\nun\n\n## Exemple\n\ndeux\n\n## Exemple\n\ntrois\n"
)
DEV = "# Développeur\n\n## Pivot\n\npivot pivot pivot\n\n## Le pivot\n\nRien d'autre.\n"


@pytest.fixture
def docs_root(tmp_path, monkeypatch):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "demarrage.md").write_text(DEMARRAGE, encoding="utf-8")
    (tmp_path / "docs" / "guide-utilisateur.md").write_text(GUIDE, encoding="utf-8")
    (tmp_path / "docs" / "architecture.md").write_text(ARCHI, encoding="utf-8")
    (tmp_path / "docs" / "developpeur.md").write_text(DEV, encoding="utf-8")
    monkeypatch.setattr(help_docs, "DOCS_ROOT", tmp_path)
    return tmp_path


def test_slugify():
    assert help_docs.slugify("Onglet États") == "onglet-etats"
    assert help_docs.slugify("Import QIF / OFX") == "import-qif-ofx"
    assert help_docs.slugify("  L'import, pas à pas ") == "l-import-pas-a-pas"


def test_list_docs_order(docs_root):
    assert [doc["id"] for doc in help_docs.list_docs()] == [
        "demarrage",
        "guide-utilisateur",
        "architecture",
        "developpeur",
    ]


def test_read_doc_returns_content_and_headings(docs_root):
    doc = help_docs.read_doc("demarrage")
    assert doc["id"] == "demarrage"
    assert doc["content"] == DEMARRAGE
    assert doc["headings"] == [
        {"level": 1, "text": "NovaCompte", "anchor": "novacompte"},
        {"level": 2, "text": "Lancer", "anchor": "lancer"},
    ]


@pytest.mark.parametrize("doc_id", ["../CLAUDE", "README.md", "", "docs/architecture"])
def test_read_doc_unknown_raises(docs_root, doc_id):
    with pytest.raises(NotFoundError):
        help_docs.read_doc(doc_id)


def test_headings_ignore_fenced_code(docs_root):
    texts = [h["text"] for h in help_docs.read_doc("architecture")["headings"]]
    assert "not a title" not in texts
    assert texts[:3] == ["Architecture", "Code", "Diagramme"]


def test_duplicate_headings_unique_anchors(docs_root):
    anchors = [h["anchor"] for h in help_docs.read_doc("architecture")["headings"]]
    assert anchors[-3:] == ["exemple", "exemple-2", "exemple-3"]


def test_read_section_stops_at_same_level(docs_root):
    section = help_docs.read_section("guide-utilisateur", "onglet-categories")
    assert section.startswith("## Onglet Catégories")
    assert "### Archiver" in section
    assert "Onglet Import" not in section
    with pytest.raises(NotFoundError):
        help_docs.read_section("guide-utilisateur", "nope")


def test_search_accent_and_case_insensitive(docs_root):
    for query in ("categorie", "CATÉGORIE"):
        anchors = [r["anchor"] for r in help_docs.search(query)]
        assert "onglet-categories" in anchors
    assert "onglet-import" in [r["anchor"] for r in help_docs.search("import")]


def test_search_result_shape(docs_root):
    result = help_docs.search("start.bat")[0]
    assert result["doc_id"] == "demarrage"
    assert result["doc_title"] == "Démarrage"
    assert result["section"] == "Lancer"
    assert result["anchor"] == "lancer"
    assert "start.bat" in result["snippet"]
    assert result["score"] > 0


def test_search_all_terms_required(docs_root):
    assert help_docs.search("virement inconnu") == []


def test_search_title_ranks_first(docs_root):
    results = help_docs.search("pivot")
    assert results[0]["anchor"] == "pivot"
    results = help_docs.search("virement")
    assert results[0]["anchor"] == "virement-entre-comptes"


def test_search_skips_mermaid(docs_root):
    assert help_docs.search("zebulon") == []


def test_search_empty_and_limit(docs_root):
    assert help_docs.search("  ") == []
    assert help_docs.search("!!") == []
    assert len(help_docs.search("onglet", limit=1)) == 1
    many = help_docs.search("e", limit=999)
    assert len(many) <= help_docs.MAX_SEARCH_LIMIT == 50


def _heading_texts(text):
    return [s.title for s in help_docs._sections(text, "doc") if s.level > 0]


def test_fence_closes_only_on_matching_fence():
    text = (
        "# A\n\n````md\n```python\n## not a title 1\n```\n````\n\n"
        "~~~\n```\n## not a title 2\n~~~\n\n## B\n"
    )
    assert _heading_texts(text) == ["A", "B"]


def test_fence_with_info_string_does_not_close():
    assert _heading_texts("```\n```python\n## inside\n```\n## after\n") == ["after"]


def test_heading_indented_and_closing_hashes():
    assert _heading_texts("   ## Indented\n## C#\n## Title ##\n    ## code\n") == [
        "Indented",
        "C#",
        "Title",
    ]

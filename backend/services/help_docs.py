"""In-app help: the documentation files, their headings and a full-text search.

Shared by the REST API (/help) and the MCP tools (search_help, read_help), so the
Aide tab and Claude see the same sections and anchors. Claude reads the French documents, the tab
those of the language of the interface. Only the documents listed in
DOCS can be read: a document id never becomes a file path by itself.
"""

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from backend.services.errors import NotFoundError


@dataclass(frozen=True)
class HelpDoc:
    """A documentation file offered in the Aide tab: stable id, title, path from the repo root."""

    id: str
    title: str
    path: str


DOCS_ROOT = Path(__file__).resolve().parent.parent.parent
DOCS: tuple[HelpDoc, ...] = (
    HelpDoc("demarrage", "Démarrage", "docs/demarrage.md"),
    HelpDoc("guide-utilisateur", "Guide utilisateur", "docs/guide-utilisateur.md"),
    HelpDoc("architecture", "Architecture", "docs/architecture.md"),
    HelpDoc("developpeur", "Documentation développeur", "docs/developpeur.md"),
)

ENGLISH_DOCS: dict[str, HelpDoc] = {
    "demarrage": HelpDoc("demarrage", "Getting started", "docs/en/demarrage.md"),
    "guide-utilisateur": HelpDoc("guide-utilisateur", "User guide", "docs/en/guide-utilisateur.md"),
    "architecture": HelpDoc("architecture", "Architecture (in French)", "docs/architecture.md"),
    "developpeur": HelpDoc("developpeur", "Developer documentation (in French)", "docs/developpeur.md"),
}
"""The same documents for a reader of the English interface. The translated ones follow the French
ones heading for heading and keep their ids and anchors, so that the "?" buttons and the links
between documents work in both languages (tests/test_docs_english.py)."""

DEFAULT_SEARCH_LIMIT = 20
MAX_SEARCH_LIMIT = 50
MAX_QUERY_LENGTH = 200
TITLE_WEIGHT = 10
SNIPPET_CONTEXT = 80

# CommonMark ATX heading: up to 3 leading spaces; a closing "#" run only counts after a space.
_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$")
# CommonMark fence: up to 3 leading spaces, 3+ backticks or tildes, then an info string.
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
# Letters and digits of any script: "[a-z0-9]" dropped the words with a letter such as "œ",
# which normalize() keeps as is ("cœur" was searched as "c" and "ur").
_TERM_RE = re.compile(r"[^\W_]+")
_MARKUP_RE = re.compile(r"[#*`>|_]+")
_SPACES_RE = re.compile(r"\s+")


@dataclass
class _Section:
    """Text between one heading and the next heading of any level."""

    level: int
    title: str
    anchor: str
    start_line: int
    body: list[str]


def normalize(text: str) -> str:
    """Lower case without accents, so "Catégorie" and "CATEGORIE" compare equal."""
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn").casefold()


def slugify(text: str) -> str:
    """Anchor of a heading: normalized text, runs of other characters replaced by "-"."""
    return re.sub(r"[^a-z0-9]+", "-", normalize(text)).strip("-")


def _docs(lang: str) -> list[HelpDoc]:
    """The documents for a reader of this language, in display order; French for any language but "en"."""
    return [ENGLISH_DOCS.get(doc.id, doc) for doc in DOCS] if lang == "en" else list(DOCS)


def _get(doc_id: str, lang: str = "fr") -> HelpDoc:
    """Return the declared document with this id, or raise NotFoundError."""
    for doc in _docs(lang):
        if doc.id == doc_id:
            return doc
    raise NotFoundError("Help document not found", f"Document d'aide inconnu : '{doc_id}'.")


def _read_text(doc: HelpDoc) -> str:
    """Content of a document file; a missing file reads as empty."""
    path = DOCS_ROOT / doc.path
    return path.read_text(encoding="utf-8") if path.exists() else ""


def _sections(text: str, doc_title: str) -> list[_Section]:
    """Split a document on ATX headings, ignoring lines inside fenced code blocks.

    Lines before the first heading form a level-0 section with an empty anchor. Mermaid
    blocks are dropped from section bodies so diagram source is never searched.
    Duplicate anchors get a -2, -3... suffix, in document order.
    """
    sections = [_Section(0, doc_title, "", 0, [])]
    seen: dict[str, int] = {}
    fence: str | None = None  # opening fence run while inside a code block
    in_mermaid = False
    for number, line in enumerate(text.splitlines()):
        fence_match = _FENCE_RE.match(line)
        if fence is None and fence_match:
            fence = fence_match.group(1)
            in_mermaid = fence_match.group(2).strip().lower().startswith("mermaid")
            if not in_mermaid:
                sections[-1].body.append(line)
            continue
        if fence is not None:
            # Closed only by the same character, at least as long, with no info string.
            closing = (
                fence_match is not None
                and fence_match.group(1)[0] == fence[0]
                and len(fence_match.group(1)) >= len(fence)
                and not fence_match.group(2).strip()
            )
            if not in_mermaid:
                sections[-1].body.append(line)
            if closing:
                fence = None
                in_mermaid = False
            continue
        match = _HEADING_RE.match(line)
        if match is None:
            sections[-1].body.append(line)
            continue
        title = match.group(2)
        base = slugify(title)
        count = seen.get(base, 0) + 1
        seen[base] = count
        anchor = base if count == 1 else f"{base}-{count}"
        sections.append(_Section(len(match.group(1)), title, anchor, number, []))
    return sections


def _github_anchors(sections: list[_Section]) -> list[str]:
    """Anchor GitHub gives to each heading: lower case, punctuation dropped, spaces to "-", then -1, -2... for a repeat."""
    seen: dict[str, int] = {}
    anchors = []
    for section in sections:
        base = re.sub(r"[^\w\- ]", "", section.title.lower()).replace(" ", "-")
        count = seen.get(base, 0)
        seen[base] = count + 1
        anchors.append(base if count == 0 else f"{base}-{count}")
    return anchors


def _with_shared_anchors(text: str, doc: HelpDoc) -> str:
    """Text of a translated document, its links pointing to the shared anchors.

    In the file they use the anchors GitHub gives to the English headings, so that they work there
    too; the tab gives the headings the anchors of the French document (_doc_sections).
    """
    shared: dict[str, dict[str, str]] = {}
    for other in ENGLISH_DOCS.values():
        sections = _doc_sections(other)
        shared[other.id] = dict(zip(_github_anchors(sections), (s.anchor for s in sections)))

    def point(match: re.Match) -> str:
        target, anchor = match.group(1), match.group(2)
        return f"]({target}#{shared.get(Path(target).stem or doc.id, {}).get(anchor, anchor)})"

    return re.sub(r"\]\(((?:[\w./-]+\.md)?)#([^)\s]+)\)", point, text)


def _doc_sections(doc: HelpDoc) -> list[_Section]:
    """Sections of a document; a translated one takes the anchors of the French one, heading by heading.

    When the two do not have the same headings, the translation keeps the anchors of its own
    titles: a link then opens the top of the document rather than a wrong section.
    """
    sections = _sections(_read_text(doc), doc.title)
    original = next((french for french in DOCS if french.id == doc.id), doc)
    if original.path != doc.path:
        source = _sections(_read_text(original), original.title)
        if [s.level for s in source] == [s.level for s in sections]:
            for section, french in zip(sections, source):
                section.anchor = french.anchor
    return sections


def list_docs(lang: str = "fr") -> list[dict]:
    """Id and title of every help document, in display order."""
    return [{"id": doc.id, "title": doc.title} for doc in _docs(lang)]


def read_doc(doc_id: str, lang: str = "fr") -> dict:
    """Raw Markdown of a document and its headings with their anchors.

    The browser assigns these anchors to the rendered headings in order, so both sides
    always agree on anchor names.
    """
    doc = _get(doc_id, lang)
    text = _read_text(doc)
    headings = [
        {"level": s.level, "text": s.title, "anchor": s.anchor}
        for s in _doc_sections(doc)
        if s.level > 0
    ]
    if lang == "en":
        text = _with_shared_anchors(text, doc)
    return {"id": doc.id, "title": doc.title, "content": text, "headings": headings}


def read_section(doc_id: str, anchor: str) -> str:
    """Markdown of one section: its heading up to the next heading of the same or a higher level."""
    doc = _get(doc_id)
    text = _read_text(doc)
    lines = text.splitlines()
    sections = [s for s in _sections(text, doc.title) if s.level > 0]
    for index, section in enumerate(sections):
        if section.anchor != anchor:
            continue
        end = len(lines)
        for later in sections[index + 1 :]:
            if later.level <= section.level:
                end = later.start_line
                break
        return "\n".join(lines[section.start_line : end]).strip() + "\n"
    raise NotFoundError("Help section not found", f"Section d'aide inconnue : '{anchor}'.")


def _fold_with_origin(plain: str) -> tuple[str, list[int]]:
    """normalize(plain) and, for each folded character, the index of the plain character it came from.

    Folding can change the length ("ß" gives "ss"), so a position found in the folded text is
    mapped back through this list instead of being used on the plain text as is.
    """
    folded: list[str] = []
    origin: list[int] = []
    for index, char in enumerate(plain):
        for piece in normalize(char):
            folded.append(piece)
            origin.append(index)
    return "".join(folded), origin


def _snippet(body: str, terms: list[str]) -> str:
    """About SNIPPET_CONTEXT characters each side of the first term found, markup removed."""
    plain = _SPACES_RE.sub(" ", _MARKUP_RE.sub(" ", body)).strip()
    folded, origin = _fold_with_origin(plain)
    positions = [origin[folded.find(term)] for term in terms if folded.find(term) >= 0]
    if not positions:
        return plain[: SNIPPET_CONTEXT * 2]
    start = max(0, min(positions) - SNIPPET_CONTEXT)
    end = min(len(plain), min(positions) + SNIPPET_CONTEXT)
    return ("..." if start > 0 else "") + plain[start:end].strip() + ("..." if end < len(plain) else "")


def search(query: str, limit: int = DEFAULT_SEARCH_LIMIT, lang: str = "fr") -> list[dict]:
    """Sections containing every word of the query, accents and case ignored.

    Score: TITLE_WEIGHT per word found in the section title, plus 1 per occurrence in
    the body. Results are sorted by score, then by document and position; for an English
    reader, the documents left in French come last. limit is clamped to [1, MAX_SEARCH_LIMIT].
    """
    terms = _TERM_RE.findall(normalize(query[:MAX_QUERY_LENGTH]))
    if not terms:
        return []
    limit = max(1, min(limit, MAX_SEARCH_LIMIT))

    found: list[tuple[bool, int, int, int, dict]] = []
    for doc_index, doc in enumerate(_docs(lang)):
        for position, section in enumerate(_doc_sections(doc)):
            body = "\n".join(section.body)
            title = normalize(section.title)
            folded_body = normalize(body)
            if not all(term in title or term in folded_body for term in terms):
                continue
            score = sum(TITLE_WEIGHT for term in terms if term in title)
            score += sum(folded_body.count(term) for term in terms)
            found.append(
                (
                    lang == "en" and any(doc.path == french.path for french in DOCS),
                    -score,
                    doc_index,
                    position,
                    {
                        "doc_id": doc.id,
                        "doc_title": doc.title,
                        "section": section.title,
                        "anchor": section.anchor,
                        "snippet": _snippet(body, terms),
                        "score": score,
                    },
                )
            )
    found.sort(key=lambda item: item[:4])
    return [item[4] for item in found[:limit]]

"""Check the public release notes of a version, then add the SHA-256 table of the built files.

The notes live in docs/notes-de-version/<version>.md, written by hand for a stranger who reads the
GitHub Releases page (rules: docs/notes-de-version/README.md). docs/changelog.md stays the full
journal; it is written for the team and is never pasted as is.

    python packaging/notes_version.py 3.1.0                  check only
    python packaging/notes_version.py 3.1.0 --dist <folder>  check, then write <folder>/notes-3.1.0.md

With --dist, the marker <!-- empreintes --> is replaced by a table built from the *.sha256 files the
build wrote next to the files of this version (packaging/build.ps1, packaging/build_web.py). The
result is what goes on the Releases page (or to `gh release create --notes-file`). Exit code 1 and
one line per problem when the notes are not fit to publish.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOTES_DIR = ROOT / "docs" / "notes-de-version"
PUBLIC_REPO = "novacompte/novacompte"
MARKER = "<!-- empreintes -->"
MAX_BULLET_WORDS = 60

# Each slot is one ## section, in this order; a slot lists the titles it accepts. The first public
# version presents the software and has nothing to update from, hence its own titles.
SECTIONS: list[tuple[tuple[str, ...], bool]] = [
    (("Ce qui change", "Ce que fait NovaCompte"), True),
    (("Corrections",), False),
    (("Avant de mettre à jour", "Avant d'installer"), True),
    (("Quel fichier télécharger",), True),
    (("Problèmes connus",), True),
    (("Vérifier vos fichiers",), True),
]

# Words that belong to the team's journal, not to a page read by a stranger. Matched as whole
# words, case ignored. "Summary" and "New Money" are former names a newcomer never saw.
FORBIDDEN_WORDS = [
    "backend", "frontend", "endpoint", "refactor", "refactoring", "worktree", "commit", "commits",
    "branche", "merge", "backlog", "TODO", "XXX", "à compléter", "Summary", "New Money",
]
FORBIDDEN_PATTERNS = [
    (re.compile(r"\b[IC]-\d{3}\b"), "numéro interne du suivi"),
    (re.compile(r"\blot \d\b", re.IGNORECASE), "lot du plan de diffusion"),
    (re.compile(r"docs/superpowers|docs/suivi"), "document de travail privé"),
    # A word made of lowercase parts joined by underscores is a code name (update_rule, import_cache).
    (re.compile(r"\b[a-z]+(?:_[a-z0-9]+)+\b"), "nom technique"),
    # Seven hex characters or more with a digit and a letter: a commit hash.
    (re.compile(r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b"), "empreinte de commit"),
    (re.compile("\u2014"), "tiret cadratin"),
    (re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]"), "emoji"),
]

LINK = re.compile(r"(!?)\[([^\]]*)\]\(([^)\s]+)\)")
RAW_PREFIX = f"https://raw.githubusercontent.com/{PUBLIC_REPO}/"
BLOB_PREFIX = f"https://github.com/{PUBLIC_REPO}/blob/"


def notes_path(version: str) -> Path:
    """Path of the release notes of one version."""
    return NOTES_DIR / f"{version}.md"


def _headings(text: str) -> list[str]:
    """The ## titles of the page, in order."""
    return [line[3:].strip() for line in text.splitlines() if line.startswith("## ")]


def _check_sections(titles: list[str]) -> list[str]:
    """Each required slot present once, optional ones allowed, nothing else, in the order of SECTIONS."""
    problems = []
    position = 0
    for title in titles:
        slot = next((i for i, (names, _) in enumerate(SECTIONS) if title in names), None)
        if slot is None:
            problems.append(f"section inconnue : « {title} »")
        elif slot < position:
            problems.append(f"section hors de l'ordre du modèle : « {title} »")
        else:
            position = slot + 1
    found = set(titles)
    for names, required in SECTIONS:
        hits = [name for name in names if name in found]
        if required and not hits:
            problems.append(f"section manquante : « {names[0]} »" if len(names) == 1
                            else f"section manquante : « {names[0]} » ou « {names[1]} »")
        if sum(titles.count(name) for name in names) > 1:
            problems.append(f"section en double : « {hits[0]} »")
    return problems


def _local_target(url: str, version: str, root: Path) -> tuple[Path | None, str | None]:
    """The file of the repository a link points to, or the reason the link is refused.

    Links must be absolute (a Releases page cannot follow a relative link) and tied to the tag of
    this version, so that the page keeps showing what this version shipped.
    """
    tag = f"v{version}/"
    for prefix in (RAW_PREFIX, BLOB_PREFIX):
        if url.startswith(prefix):
            rest = url[len(prefix):]
            if not rest.startswith(tag):
                return None, f"lien qui ne vise pas le repère {tag[:-1]} : {url}"
            return root / rest[len(tag):].split("#", 1)[0], None
    if url.startswith("https://"):
        return None, None
    return None, f"lien non absolu (une page Releases ne le suit pas) : {url}"


def check(text: str, version: str, root: Path = ROOT) -> list[str]:
    """Return the problems that keep these notes from being published; empty means fit to publish.

    root is the checkout that holds the files the links point to (images under site/captures/,
    pages under docs/).
    """
    problems = []
    lines = text.splitlines()
    if not lines or lines[0].strip() != f"# NovaCompte {version}":
        problems.append(f"la première ligne doit être « # NovaCompte {version} »")
    titles = _headings(text)
    problems += _check_sections(titles)
    head = text.split("\n## ", 1)[0]
    intro = [line for line in head.splitlines()[1:] if line.strip() and not line.startswith("![")]
    if not intro:
        problems.append("il manque une ou deux phrases d'introduction sous le titre")
    if MARKER not in text:
        problems.append(f"marque {MARKER} absente (section « Vérifier vos fichiers »)")

    for number, line in enumerate(lines, start=1):
        visible = _without_urls(line)
        for word in FORBIDDEN_WORDS:
            if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", visible, re.IGNORECASE):
                problems.append(f"ligne {number} : mot réservé à l'équipe « {word} »")
        for pattern, reason in FORBIDDEN_PATTERNS:
            for match in pattern.finditer(visible):
                problems.append(f"ligne {number} : {reason} « {match.group(0)} »")
        if line.lstrip().startswith(("- ", "* ")) and len(line.split()) - 1 > MAX_BULLET_WORDS:
            problems.append(f"ligne {number} : puce de plus de {MAX_BULLET_WORDS} mots, à raccourcir")

    for image, label, url in LINK.findall(text):
        if image and len(label.strip()) < 20:
            problems.append(f"image sans texte de remplacement parlant : {url}")
        target, reason = _local_target(url, version, root)
        if reason:
            problems.append(reason)
        elif target is not None and not target.is_file():
            problems.append(f"lien vers un fichier absent du dépôt : {url}")
    return problems


def _without_urls(line: str) -> str:
    """The line without the targets of its links, which may hold names the text itself must not."""
    return LINK.sub(lambda m: f"{m.group(1)}[{m.group(2)}]", line)


def hash_table(sha_lines: list[str]) -> str:
    """Markdown table of the SHA-256 lines ("<hash>  <name>", the sha256sum format)."""
    rows = ["| Fichier | Empreinte SHA-256 |", "| --- | --- |"]
    for line in sorted(sha_lines, key=lambda item: item.split()[-1]):
        digest, name = line.split(maxsplit=1)
        rows.append(f"| `{name.strip()}` | `{digest}` |")
    return "\n".join(rows)


def fill(text: str, sha_lines: list[str]) -> str:
    """The notes with the marker replaced by the hash table of the built files."""
    if not sha_lines:
        raise ValueError("aucune empreinte : la construction n'a laissé aucun fichier .sha256")
    return text.replace(MARKER, hash_table(sha_lines))


def read_hashes(dist: Path, version: str) -> list[str]:
    """The lines of the .sha256 files of this version in the build folder."""
    return [path.read_text(encoding="ascii").strip()
            for path in sorted(dist.glob(f"*{version}*.sha256"))]


def main(argv: list[str] | None = None) -> int:
    """Command line: check the notes of a version, and with --dist write the page to publish."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("version", help="numéro de version, par exemple 3.1.0")
    parser.add_argument("--dist", type=Path, help="dossier des fichiers construits et de leurs .sha256")
    args = parser.parse_args(argv)

    path = notes_path(args.version)
    if not path.is_file():
        print(f"Notes absentes : {path.relative_to(ROOT)} (copier docs/notes-de-version/modele.md)")
        return 1
    text = path.read_text(encoding="utf-8")
    problems = check(text, args.version)
    for problem in problems:
        print(problem)
    if problems:
        return 1
    if args.dist is None:
        print(f"{path.relative_to(ROOT)} : prête à publier")
        return 0
    hashes = read_hashes(args.dist, args.version)
    if not hashes:
        print(f"Aucun fichier .sha256 de la version {args.version} dans {args.dist}")
        return 1
    out = args.dist / f"notes-{args.version}.md"
    out.write_text(fill(text, hashes), encoding="utf-8", newline="\n")
    print(f"Écrit : {out} ({len(hashes)} fichier(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())

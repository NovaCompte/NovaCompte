"""Public release notes (docs/notes-de-version/, packaging/notes_version.py): fit for a stranger."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "packaging"))

import notes_version  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TAG = "https://github.com/novacompte/novacompte/blob/v9.9.0"
RAW = "https://raw.githubusercontent.com/novacompte/novacompte/v9.9.0"

GOOD = f"""# NovaCompte 9.9.0

Cette version rend le pointage plus rapide.

![Le tableau de bord de NovaCompte sur des comptes inventés]({RAW}/site/captures/tableau-de-bord.png)

## Ce qui change

- **Pointage plus rapide** : une case suffit pour pointer une opération.

## Corrections

- Un relevé vide ne bloque plus l'import.

## Avant de mettre à jour

- Rien à faire : votre base est mise à niveau au premier lancement.

## Quel fichier télécharger

| Vous voulez | Fichier |
| --- | --- |
| Installer sur Windows | `NovaCompte-Setup-9.9.0.exe` |

## Problèmes connus

- Aucun.

## Vérifier vos fichiers

{notes_version.MARKER}

Tout le détail : [journal des versions]({TAG}/docs/changelog.md).
"""


def _problems(text: str) -> list[str]:
    return notes_version.check(text, "9.9.0", ROOT)


def test_good_notes_pass():
    assert _problems(GOOD) == []


@pytest.mark.parametrize("path", sorted(notes_version.NOTES_DIR.glob("[0-9]*.md")), ids=lambda p: p.name)
def test_every_published_page_is_fit(path):
    """Every page of a version passes the check of its own version."""
    assert notes_version.check(path.read_text(encoding="utf-8"), path.stem) == []


def test_released_version_has_its_notes():
    """A VERSION without -dev is a release: its public notes must exist before it is tagged."""
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    if "-" not in version:
        assert notes_version.notes_path(version).is_file()


def test_template_has_the_sections_of_a_later_version():
    """The template copied for each version lists the sections in the order the check expects."""
    titles = notes_version._headings((notes_version.NOTES_DIR / "modele.md").read_text(encoding="utf-8"))
    assert titles == ["Ce qui change", "Corrections", "Avant de mettre à jour", "Quel fichier télécharger",
                      "Problèmes connus", "Vérifier vos fichiers"]


@pytest.mark.parametrize("old,new,expected", [
    ("# NovaCompte 9.9.0", "# Version 9.9.0", "première ligne"),
    ("Cette version rend le pointage plus rapide.\n", "", "introduction"),
    ("## Problèmes connus\n\n- Aucun.\n\n", "", "section manquante : « Problèmes connus »"),
    ("## Corrections", "## Divers", "section inconnue"),
    (notes_version.MARKER, "", "marque"),
    ("une case suffit", "une case suffit (I-123)", "numéro interne"),
    ("une case suffit", "une case suffit (commit e2c521e)", "empreinte de commit"),
    ("une case suffit", "une case suffit, voir le backlog", "backlog"),
    ("une case suffit", "update_rule suffit", "nom technique"),
    ("une case suffit", "le Summary suffit", "Summary"),
    ("une case suffit", "une case \u2014 suffit", "tiret cadratin"),
    ("une case suffit", "une case suffit \U0001F389", "emoji"),
    ("une case suffit", "une case" + " suffit" * 61, "puce de plus de"),
    ("[journal des versions]", "[journal]", None),
    (f"{TAG}/docs/changelog.md", "docs/changelog.md", "lien non absolu"),
    (f"{TAG}/docs/changelog.md", f"{TAG}/docs/absent.md", "fichier absent"),
    (f"{TAG}/docs/changelog.md", "https://github.com/novacompte/novacompte/blob/master/docs/changelog.md",
     "repère v9.9.0"),
    ("![Le tableau de bord de NovaCompte sur des comptes inventés]", "![capture]", "texte de remplacement"),
])
def test_each_defect_is_caught(old, new, expected):
    """Each rule of docs/notes-de-version/README.md has its check."""
    text = GOOD.replace(old, new)
    assert text != GOOD
    problems = _problems(text)
    if expected is None:
        assert problems == []
    else:
        assert any(expected in problem for problem in problems), problems


def test_order_and_duplicates_are_caught():
    moved = GOOD.replace("## Corrections\n\n- Un relevé vide ne bloque plus l'import.\n\n", "")
    moved = moved.replace("## Problèmes connus", "## Corrections\n\n- Un relevé.\n\n## Problèmes connus")
    assert any("hors de l'ordre" in p for p in _problems(moved))
    twice = GOOD.replace("## Problèmes connus", "## Corrections\n\n## Problèmes connus")
    assert any("en double" in p for p in _problems(twice))


def test_link_targets_are_not_read_as_text():
    """A file name inside a link target (a hash, a code name) is not a problem of the text."""
    text = GOOD.replace(f"{TAG}/docs/changelog.md", f"{TAG}/docs/changelog.md#version_3_1_0")
    assert _problems(text) == []


def test_fill_writes_the_hash_table(tmp_path):
    lines = ["b" * 64 + "  NovaCompte-Setup-9.9.0.exe", "a" * 64 + "  NovaCompte-9.9.0.zip"]
    filled = notes_version.fill(GOOD, lines)
    assert notes_version.MARKER not in filled
    assert "| `NovaCompte-9.9.0.zip` | `" + "a" * 64 + "` |" in filled
    table = filled[filled.index("| Fichier | Empreinte SHA-256 |"):]
    assert table.index("NovaCompte-9.9.0.zip` |") < table.index("NovaCompte-Setup-9.9.0.exe` |")
    with pytest.raises(ValueError):
        notes_version.fill(GOOD, [])


def test_command_line_writes_the_page_to_publish(tmp_path, monkeypatch, capsys):
    notes_dir = tmp_path / "notes"
    notes_dir.mkdir()
    (notes_dir / "9.9.0.md").write_text(GOOD, encoding="utf-8")
    monkeypatch.setattr(notes_version, "NOTES_DIR", notes_dir)
    monkeypatch.setattr(notes_version, "ROOT", tmp_path)
    monkeypatch.setattr(notes_version, "check", lambda text, version: [])
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "NovaCompte-9.9.0.zip.sha256").write_text("c" * 64 + "  NovaCompte-9.9.0.zip\n", encoding="ascii")
    (dist / "NovaCompte-9.8.0.zip.sha256").write_text("d" * 64 + "  NovaCompte-9.8.0.zip\n", encoding="ascii")

    assert notes_version.main(["9.9.0", "--dist", str(dist)]) == 0
    page = (dist / "notes-9.9.0.md").read_text(encoding="utf-8")
    assert "c" * 64 in page and "d" * 64 not in page
    assert notes_version.main(["9.8.1"]) == 1
    assert "Notes absentes" in capsys.readouterr().out

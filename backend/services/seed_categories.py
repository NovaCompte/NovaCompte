"""Loads the default category tree from backend/services/data/categories_seed.csv.

The CSV uses ";" as separator and four columns: type (DÉPENSES or REVENUS), category,
subcategory, report group.

A default category already present under a close name is not created again: names are
compared through match_key (case, accents, singular or plural, a few synonyms), so a base
coming from Money with "Assurance" receives the default sub-categories under it instead of a
second parent "Assurances" (C-230).

categories_seed_en.csv gives the English of every name of that tree. The tree is created in the
language of the interface (setting "language"), and a default category already present in the other
language is met too, so that changing the language never doubles the tree (I-239).
"""

import csv
import re
from pathlib import Path
from typing import Optional

from sqlmodel import Session, select

from backend.models import Category, Setting
from backend.services.categories_transfer import fold

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_CATEGORIES_CSV = BASE_DIR / "backend" / "services" / "data" / "categories_seed.csv"
ENGLISH_NAMES_CSV = DEFAULT_CATEGORIES_CSV.with_name("categories_seed_en.csv")

KIND_MAP = {
    "DÉPENSES": "depense",
    "REVENUS": "revenu",
}


# Names that mean the same category, as match keys (folded, each word in the singular): the key
# on the left is read as the one on the right. Kept short on purpose: a wrong pair would file
# default sub-categories under an unrelated category of the user.
SYNONYMS = {
    "impot": "impot et taxe",
    "vetement": "habillement",
    "frai de banque": "frai bancaire",
    "pret": "emprunt",
    "voyage": "vacance",
    "medical": "sante",
}


def match_key(name: str) -> str:
    """Comparison key of a category name: folded, one word per run of letters or digits, each
    word in the singular (a final s or x dropped from words of more than 3 letters), then mapped
    through SYNONYMS.

    The singular rule is crude on purpose: both names go through it, so "Frais" and "frais"
    still meet; it only has to bring "Assurance" and "Assurances" together.
    """
    words = [word for word in re.split(r"[^0-9a-z]+", fold(name)) if word]
    key = " ".join(word[:-1] if len(word) > 3 and word[-1] in "sx" else word for word in words)
    return SYNONYMS.get(key, key)


def _preferred(current: Optional[Category], candidate: Category) -> Category:
    """Between two categories with the same match key, keep the active one, then the oldest."""
    if current is None:
        return candidate
    if current.is_archived != candidate.is_archived:
        return candidate if current.is_archived else current
    return current if (current.id or 0) <= (candidate.id or 0) else candidate


def parse_categories_csv(csv_path: Path) -> list[dict]:
    """Read the seed CSV into row dicts (kind, category, subcategory, report_group).

    Blank lines are skipped. Raises ValueError on a type other than DÉPENSES or REVENUS.
    """
    rows: list[dict] = []
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f, delimiter=";")
        next(reader)  # header
        for raw in reader:
            if not raw or not any(cell.strip() for cell in raw):
                continue
            type_raw, category, subcategory, report_group = (cell.strip() for cell in raw)
            if type_raw not in KIND_MAP:
                raise ValueError(f"Unknown category type: {type_raw!r}")
            rows.append(
                {
                    "kind": KIND_MAP[type_raw],
                    "category": category,
                    "subcategory": subcategory or None,
                    "report_group": report_group or None,
                }
            )
    return rows


def load_english_names(csv_path: Path = ENGLISH_NAMES_CSV) -> dict[str, str]:
    """English of each French name of the default tree, categories and report groups alike."""
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f, delimiter=";")
        next(reader)  # header
        return {french: english for french, english in reader}


def rows_in_language(rows: list[dict], names: dict[str, str], language: str) -> list[dict]:
    """The rows in the language asked, each with the names of the other language as aliases.

    Any language but "en" keeps the French names, the ones of the seed CSV. A name without
    English keeps its French one.
    """
    fields = ("category", "subcategory", "report_group")
    translated = []
    for row in rows:
        english = {**row, **{field: names.get(row[field], row[field]) for field in fields}}
        shown, other = (english, row) if language == "en" else (row, english)
        translated.append(
            {**shown, "category_alias": other["category"], "subcategory_alias": other["subcategory"]}
        )
    return translated


def seed_categories(session: Session, rows: list[dict]) -> dict:
    """Create the categories of rows that do not exist yet, and return {"created", "skipped", "matched"}.

    Idempotent: a parent is matched on (kind, match_key(name)), a child on the same key under
    its matched parent, so "Assurances" finds an existing "Assurance" and "Impôts et taxes" an
    existing "Impots". matched lists each default name met under another name
    ({"default", "existing"}, a child as "Parent > Child"), for the message of the tab.
    A row without subcategory carries the parent's report group, which fills an empty one.
    category_alias and subcategory_alias, optional, are second names to look for: the ones of the
    other language (rows_in_language).
    """
    created = 0
    skipped = 0
    matched: list[dict] = []
    noted: set[tuple[str, str]] = set()

    def note(default: str, existing: str) -> None:
        if default != existing and (default, existing) not in noted:
            noted.add((default, existing))
            matched.append({"default": default, "existing": existing})

    categories = session.exec(select(Category)).all()
    parents: dict[tuple[str, str], Category] = {}
    for category in categories:
        if category.parent_id is None:
            key = (category.kind, match_key(category.name))
            parents[key] = _preferred(parents.get(key), category)

    children: dict[tuple[int, str], Category] = {}
    for category in categories:
        if category.parent_id is not None:
            key = (category.parent_id, match_key(category.name))
            children[key] = _preferred(children.get(key), category)

    for row in rows:
        kind = row["kind"]
        category_name = row["category"]
        subcategory_name = row["subcategory"]
        report_group = row["report_group"]

        parent_key = (kind, match_key(category_name))
        parent = parents.get(parent_key)
        if parent is None and row.get("category_alias"):
            parent = parents.get((kind, match_key(row["category_alias"])))
        if parent is None:
            parent = Category(
                name=category_name,
                kind=kind,
                parent_id=None,
                report_group=report_group if subcategory_name is None else None,
            )
            session.add(parent)
            session.flush()
            parents[parent_key] = parent
            created += 1
        else:
            note(category_name, parent.name)
            if subcategory_name is None and parent.report_group is None and report_group is not None:
                parent.report_group = report_group

        if subcategory_name is not None:
            child_key = (parent.id, match_key(subcategory_name))
            existing = children.get(child_key)
            if existing is None and row.get("subcategory_alias"):
                existing = children.get((parent.id, match_key(row["subcategory_alias"])))
            if existing is not None:
                note(f"{category_name} > {subcategory_name}", f"{parent.name} > {existing.name}")
                skipped += 1
                continue
            child = Category(
                name=subcategory_name,
                kind=kind,
                parent_id=parent.id,
                report_group=report_group,
            )
            session.add(child)
            session.flush()
            children[child_key] = child
            created += 1

    session.commit()
    return {"created": created, "skipped": skipped, "matched": matched}


def seed_categories_from_csv(
    session: Session, csv_path: Path = DEFAULT_CATEGORIES_CSV, language: Optional[str] = None
) -> dict:
    """Parse the seed CSV (default file unless csv_path is given) and seed it.

    language: "fr" or "en"; the language of the interface kept in the base when omitted, French
    when none was ever chosen.
    """
    if language is None:
        setting = session.get(Setting, "language")
        language = setting.value if setting is not None else "fr"
    return seed_categories(session, rows_in_language(parse_categories_csv(csv_path), load_english_names(), language))

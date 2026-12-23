"""Export and import of the category tree, as CSV (for people) or JSON (complete).

The import makes the file the truth: categories of the file that are missing are created, the
ones that match a database category update it, and database categories absent from the file are
"lost". Each lost category is replaced by a category of the file, or by nothing, before it is
deleted. The import runs in two stateless steps: analyze_import parses the file and reports what
would change, apply_import takes back the parsed entries with the chosen replacements and
recomputes everything, so the server keeps no state between the two calls.

Matching key: kind + parent name + name, folded (case and accents ignored), so a file edited in
Excel with "epicerie" still matches "Épicerie".
"""

import csv
import io
import json
import re
import unicodedata
from datetime import date
from typing import Optional

from sqlalchemy import func
from sqlmodel import Session, select

from backend import database
from backend.models import (
    Category,
    CategorySuggestion,
    PayeeMemory,
    Rule,
    Transaction,
    TransactionSplit,
)
from backend.services.backup import create_backup
from backend.services.errors import ValidationError

JSON_FORMAT = "newmoney-categories"
JSON_VERSION = 1

KIND_TO_LABEL = {"depense": "DÉPENSES", "revenu": "REVENUS", "transfert": "TRANSFERTS"}
CSV_HEADER = ["Type", "Catégorie", "Sous-catégorie", "Groupe de catégories", "Couleur", "Archivée", "Nb opérations"]

_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_TRUE_VALUES = {"oui", "o", "yes", "y", "1", "x", "true", "vrai"}
_FALSE_VALUES = {"", "non", "n", "no", "0", "false", "faux"}


def fold(text: str) -> str:
    """Return text stripped, case-folded and without accents, for name comparisons."""
    decomposed = unicodedata.normalize("NFKD", text.strip().casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _kind_from_label(label: str) -> Optional[str]:
    """Map a CSV type ("DÉPENSES", "depense", "Revenus"...) to a kind, or None when unknown."""
    folded = fold(label)
    if folded in {"depenses", "depense"}:
        return "depense"
    if folded in {"revenus", "revenu"}:
        return "revenu"
    if folded in {"transferts", "transfert", "virements", "virement"}:
        return "transfert"
    return None


def entry_key(kind: str, parent: Optional[str], name: str) -> str:
    """Matching key of a category: kind, folded parent name ("" for a main category), folded name."""
    return f"{kind}|{fold(parent) if parent else ''}|{fold(name)}"


def entry_path(parent: Optional[str], name: str) -> str:
    """Display path of a category: "Parent:Name" or "Name"."""
    return f"{parent}:{name}" if parent else name


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------


def _transaction_counts(session: Session) -> dict[int, int]:
    """Number of transactions and splits that carry each category id."""
    counts: dict[int, int] = {}
    for model in (Transaction, TransactionSplit):
        rows = session.exec(
            select(model.category_id, func.count()).where(model.category_id.is_not(None)).group_by(model.category_id)
        ).all()
        for category_id, count in rows:
            counts[category_id] = counts.get(category_id, 0) + count
    return counts


def _sorted_tree(session: Session) -> list[tuple[Category, Optional[Category]]]:
    """All categories as (category, parent) pairs: by kind, parent name, then each parent's children."""
    categories = list(session.exec(select(Category)).all())
    by_id = {category.id: category for category in categories}
    kind_order = {kind: index for index, kind in enumerate(KIND_TO_LABEL)}
    parents = sorted(
        (c for c in categories if c.parent_id is None),
        key=lambda c: (kind_order.get(c.kind, 99), fold(c.name)),
    )
    children: dict[int, list[Category]] = {}
    for category in categories:
        if category.parent_id is not None and category.parent_id in by_id:
            children.setdefault(category.parent_id, []).append(category)
    ordered: list[tuple[Category, Optional[Category]]] = []
    for parent in parents:
        ordered.append((parent, None))
        for child in sorted(children.get(parent.id, []), key=lambda c: fold(c.name)):
            ordered.append((child, parent))
    return ordered


def export_json(session: Session) -> str:
    """Return the whole tree as JSON text (see the module docstring for the shape)."""
    counts = _transaction_counts(session)
    rows = [
        {
            "id": category.id,
            "parent_id": category.parent_id,
            "name": category.name,
            "kind": category.kind,
            "report_group": category.report_group,
            "color": category.color,
            "icon": category.icon,
            "is_archived": bool(category.is_archived),
            "transactions": counts.get(category.id, 0),
        }
        for category, _parent in _sorted_tree(session)
    ]
    document = {
        "format": JSON_FORMAT,
        "version": JSON_VERSION,
        "exported_at": date.today().isoformat(),
        "categories": rows,
    }
    return json.dumps(document, ensure_ascii=False, indent=1)


def export_csv(session: Session) -> str:
    """Return the tree as ";" CSV text, one line per category, a parent line before its children.

    The text starts with a BOM so that Excel opens it as UTF-8.
    """
    counts = _transaction_counts(session)
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(CSV_HEADER)
    for category, parent in _sorted_tree(session):
        writer.writerow(
            [
                KIND_TO_LABEL.get(category.kind, category.kind),
                parent.name if parent else category.name,
                category.name if parent else "",
                category.report_group or "",
                category.color or "",
                "oui" if category.is_archived else "",
                counts.get(category.id, 0),
            ]
        )
    return "﻿" + buffer.getvalue()


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def _parse_bool(value, where: str) -> bool:
    """Read an "archived" cell or JSON value; raise ValidationError on anything else."""
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return bool(value)
    folded = fold(str(value))
    if folded in _TRUE_VALUES:
        return True
    if folded in _FALSE_VALUES:
        return False
    raise ValidationError(f"{where}: valeur d'archivage inconnue '{value}' (attendu : oui ou vide)")


def _parse_color(value, where: str) -> Optional[str]:
    """Read a color "#rrggbb" or empty; raise ValidationError on anything else."""
    text = (str(value) if value is not None else "").strip()
    if not text:
        return None
    if not _COLOR_RE.match(text):
        raise ValidationError(f"{where}: couleur invalide '{text}' (attendu : #rrggbb)")
    return text.lower()


def _entry(kind, parent, name, report_group, color, icon, is_archived) -> dict:
    """Build one normalized entry with its key and display path."""
    return {
        "key": entry_key(kind, parent, name),
        "path": entry_path(parent, name),
        "kind": kind,
        "parent": parent,
        "name": name,
        "report_group": report_group or None,
        "color": color,
        "icon": icon,
        "is_archived": is_archived,
    }


def _find_column(header: list[str], *names: str) -> Optional[int]:
    """Index of the first header cell whose folded text is one of names, or None."""
    folded = [fold(cell) for cell in header]
    for name in names:
        if name in folded:
            return folded.index(name)
    return None


def parse_csv(text: str) -> list[dict]:
    """Parse a ";" (or "," or tab) CSV into entries; columns are found by their header names.

    Accepts the export of this module, the seed CSV (4 columns) and the 2026-11-17 export
    (6 columns). A line with a subcategory implies its parent when the parent has no line.
    """
    text = text.lstrip("﻿")
    lines = text.splitlines()
    if not lines or not lines[0].strip():
        raise ValidationError("Le fichier CSV est vide")
    delimiter = max((";", ",", "\t"), key=lines[0].count)
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    header = rows[0]
    col_type = _find_column(header, "type")
    col_parent = _find_column(header, "categorie", "category")
    col_child = _find_column(header, "sous-categorie", "sous categorie", "souscategorie", "subcategory")
    col_group = _find_column(header, "groupe de categories", "groupe de rapport", "groupe", "report_group")
    col_color = _find_column(header, "couleur", "color")
    col_archived = _find_column(header, "archivee", "archive", "is_archived")
    if col_type is None or col_parent is None:
        raise ValidationError("En-tete CSV non reconnu : il faut au moins les colonnes Type et Catégorie")

    def cell(raw: list[str], index: Optional[int]) -> str:
        return raw[index].strip() if index is not None and index < len(raw) else ""

    entries: list[dict] = []
    for line_number, raw in enumerate(rows[1:], start=2):
        if not any(value.strip() for value in raw):
            continue
        where = f"Ligne {line_number}"
        kind = _kind_from_label(cell(raw, col_type))
        if kind is None:
            raise ValidationError(f"{where}: type inconnu '{cell(raw, col_type)}' (DÉPENSES, REVENUS ou TRANSFERTS)")
        parent_name = cell(raw, col_parent)
        if not parent_name:
            raise ValidationError(f"{where}: le nom de la catégorie est vide")
        child_name = cell(raw, col_child)
        group = cell(raw, col_group)
        color = _parse_color(cell(raw, col_color), where)
        archived = _parse_bool(cell(raw, col_archived), where)
        if child_name:
            entries.append(_entry(kind, parent_name, child_name, group, color, None, archived))
        else:
            entries.append(_entry(kind, None, parent_name, group, color, None, archived))
    return _complete(entries, has_icon=False)


def parse_json(text: str) -> list[dict]:
    """Parse the JSON export (or a bare list of categories) into entries."""
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValidationError(f"JSON invalide : {error.msg} (ligne {error.lineno})") from error
    rows = document.get("categories") if isinstance(document, dict) else document
    if not isinstance(rows, list):
        raise ValidationError("JSON non reconnu : la liste 'categories' est absente")
    by_id: dict = {}
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict) or not str(row.get("name") or "").strip():
            raise ValidationError(f"Catégorie {index} : nom absent")
        if row.get("id") is not None:
            by_id[row["id"]] = row
    entries: list[dict] = []
    for index, row in enumerate(rows, start=1):
        name = str(row["name"]).strip()
        where = f"Catégorie {index} ({name})"
        kind = row.get("kind")
        if kind not in KIND_TO_LABEL:
            raise ValidationError(f"{where}: type inconnu '{kind}' (depense, revenu ou transfert)")
        parent_name = None
        if row.get("parent_id") is not None:
            parent = by_id.get(row["parent_id"])
            if parent is None:
                raise ValidationError(f"{where}: catégorie parente {row['parent_id']} absente du fichier")
            if parent.get("parent_id") is not None:
                raise ValidationError(f"{where}: trois niveaux de catégories, deux au plus")
            if parent.get("kind") != kind:
                raise ValidationError(f"{where}: son type doit être celui de sa catégorie parente")
            parent_name = str(parent["name"]).strip()
        icon = row.get("icon")
        entries.append(
            _entry(
                kind,
                parent_name,
                name,
                (str(row.get("report_group") or "").strip() or None),
                _parse_color(row.get("color"), where),
                str(icon).strip() if icon else None,
                _parse_bool(row.get("is_archived"), where),
            )
        )
    return _complete(entries, has_icon=True)


def _complete(entries: list[dict], *, has_icon: bool) -> list[dict]:
    """Add the implicit parents, merge duplicate lines and check child and parent kinds agree.

    has_icon says whether the format carries icons (JSON); a CSV leaves database icons alone.
    """
    merged: dict[str, dict] = {}
    for entry in entries:
        entry["has_icon"] = has_icon
        if entry["parent"] is not None:
            parent_key = entry_key(entry["kind"], None, entry["parent"])
            if parent_key not in merged:
                merged[parent_key] = _entry(entry["kind"], None, entry["parent"], None, None, None, False)
                merged[parent_key]["has_icon"] = has_icon
                merged[parent_key]["implicit"] = True
        existing = merged.get(entry["key"])
        if existing is not None and not existing.get("implicit"):
            continue  # first explicit line wins
        merged[entry["key"]] = entry
    top_level: dict[str, dict] = {}
    for entry in merged.values():
        entry.pop("implicit", None)
        if entry["parent"] is None:
            # Main categories share one level whatever their kind (rule of categories_service).
            other = top_level.setdefault(fold(entry["name"]), entry)
            if other is not entry:
                raise ValidationError(
                    f"La catégorie '{entry['name']}' apparaît avec deux types "
                    f"({other['kind']} et {entry['kind']}) : un nom de catégorie principale doit être unique"
                )
    return list(merged.values())


def parse_file(filename: str, content: bytes) -> list[dict]:
    """Parse an uploaded file: JSON when its name ends in .json or its text starts with { or [, else CSV."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1252")
    stripped = text.lstrip("﻿").lstrip()
    if (filename or "").lower().endswith(".json") or stripped[:1] in {"{", "["}:
        entries = parse_json(stripped)
    else:
        entries = parse_csv(text)
    if not entries:
        raise ValidationError("Le fichier ne contient aucune catégorie")
    return entries


def _clean_entries(raw_entries: list) -> list[dict]:
    """Re-validate the entries sent back by the client for apply_import (never trust them as is)."""
    if not isinstance(raw_entries, list) or not raw_entries:
        raise ValidationError("Aucune catégorie à importer")
    entries = []
    for index, raw in enumerate(raw_entries, start=1):
        if not isinstance(raw, dict):
            raise ValidationError(f"Catégorie {index} invalide")
        name = str(raw.get("name") or "").strip()
        kind = raw.get("kind")
        if not name or kind not in KIND_TO_LABEL:
            raise ValidationError(f"Catégorie {index} invalide")
        where = f"Catégorie {index} ({name})"
        parent = str(raw.get("parent") or "").strip() or None
        icon = raw.get("icon")
        entry = _entry(
            kind,
            parent,
            name,
            str(raw.get("report_group") or "").strip() or None,
            _parse_color(raw.get("color"), where),
            str(icon).strip() if icon else None,
            _parse_bool(raw.get("is_archived"), where),
        )
        entries.append((entry, bool(raw.get("has_icon"))))
    has_icon = any(flag for _entry_, flag in entries)
    return _complete([entry for entry, _flag in entries], has_icon=has_icon)


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------


def _database_keys(session: Session) -> dict[str, Category]:
    """Map the matching key of every database category to it (first one wins on a folded tie)."""
    categories = list(session.exec(select(Category)).all())
    by_id = {category.id: category for category in categories}
    keys: dict[str, Category] = {}
    for category in sorted(categories, key=lambda c: c.id):
        parent = by_id.get(category.parent_id) if category.parent_id is not None else None
        key = entry_key(category.kind, parent.name if parent else None, category.name)
        keys.setdefault(key, category)
    return keys


def _changes(category: Category, entry: dict) -> list[str]:
    """Names of the fields the entry would change on a matching category."""
    changes = []
    if category.name != entry["name"]:
        changes.append("nom")
    if (category.report_group or None) != entry["report_group"]:
        changes.append("groupe")
    if (category.color or None) != entry["color"]:
        changes.append("couleur")
    if entry["has_icon"] and (category.icon or None) != entry["icon"]:
        changes.append("icone")
    if bool(category.is_archived) != entry["is_archived"]:
        changes.append("archivage")
    return changes


def category_usage(session: Session, category_id: int) -> dict:
    """How many transactions, splits, rules, payee memories and suggestions use a category."""

    def count(model) -> int:
        return session.exec(select(func.count()).select_from(model).where(model.category_id == category_id)).one()

    return {
        "transactions": count(Transaction),
        "splits": count(TransactionSplit),
        "rules": count(Rule),
        "memories": count(PayeeMemory),
        "suggestions": count(CategorySuggestion),
    }


def _plan(session: Session, entries: list[dict]) -> dict:
    """Compare entries to the database: matches, entries to create, lost database categories."""
    database_keys = _database_keys(session)
    entry_keys = {entry["key"] for entry in entries}
    matched = {entry["key"]: database_keys[entry["key"]] for entry in entries if entry["key"] in database_keys}
    matched_ids = {category.id for category in matched.values()}
    lost = [category for key, category in database_keys.items() if key not in entry_keys]
    # A folded tie in the database leaves the second category without key: it is lost too.
    all_ids = {category.id for category in session.exec(select(Category)).all()}
    keyed_ids = {category.id for category in database_keys.values()}
    for category_id in sorted(all_ids - keyed_ids):
        lost.append(session.get(Category, category_id))
    lost = [category for category in lost if category.id not in matched_ids]
    return {"matched": matched, "lost": lost}


def analyze_import(session: Session, entries: list[dict]) -> dict:
    """Report what importing entries would do, without writing anything.

    Returns entries (to send back to apply_import), created, updated (with the changed fields),
    unchanged (a count), lost (with usage counts and the default replacement None) and targets
    (the categories a lost one can be replaced by: every entry of the file).
    """
    plan = _plan(session, entries)
    by_id = {category.id: category for category in session.exec(select(Category)).all()}
    created, updated = [], []
    unchanged = 0
    for entry in entries:
        category = plan["matched"].get(entry["key"])
        if category is None:
            created.append({"path": entry["path"], "kind": entry["kind"]})
            continue
        changes = _changes(category, entry)
        if changes:
            updated.append({"path": entry["path"], "kind": entry["kind"], "changes": changes})
        else:
            unchanged += 1
    lost = []
    for category in plan["lost"]:
        parent = by_id.get(category.parent_id) if category.parent_id is not None else None
        lost.append(
            {
                "id": category.id,
                "path": entry_path(parent.name if parent else None, category.name),
                "kind": category.kind,
                "is_archived": bool(category.is_archived),
                **category_usage(session, category.id),
            }
        )
    lost.sort(key=lambda item: (item["kind"], fold(item["path"])))
    targets = sorted(
        ({"key": entry["key"], "path": entry["path"], "kind": entry["kind"]} for entry in entries),
        key=lambda item: (item["kind"], fold(item["path"])),
    )
    return {
        "entries": entries,
        "created": created,
        "updated": updated,
        "unchanged": unchanged,
        "lost": lost,
        "targets": targets,
    }


# ---------------------------------------------------------------------------
# Apply
# ---------------------------------------------------------------------------


def _write_entries(session: Session, entries: list[dict], matched: dict[str, Category]) -> tuple[dict[str, Category], int, int]:
    """Create or update the categories of entries, parents first; return (key map, created, updated)."""
    by_key: dict[str, Category] = {}
    created = updated = 0
    for entry in sorted(entries, key=lambda e: e["parent"] is not None):
        category = matched.get(entry["key"])
        if category is None:
            parent_id = None
            if entry["parent"] is not None:
                parent_id = by_key[entry_key(entry["kind"], None, entry["parent"])].id
            category = Category(name=entry["name"], kind=entry["kind"], parent_id=parent_id)
            created += 1
        elif _changes(category, entry):
            updated += 1
        if entry["parent"] is not None:
            # A matched child may hang under a namesake of its parent that is about to be deleted
            # ("Epicerie" and "Épicerie" share one key): attach it to the category that stays.
            category.parent_id = by_key[entry_key(entry["kind"], None, entry["parent"])].id
        category.name = entry["name"]
        category.report_group = entry["report_group"]
        category.color = entry["color"]
        if entry["has_icon"]:
            category.icon = entry["icon"]
        category.is_archived = entry["is_archived"]
        session.add(category)
        session.flush()
        by_key[entry["key"]] = category
    return by_key, created, updated


def move_usage(session: Session, lost: Category, target: Optional[Category], counts: dict) -> None:
    """Move every use of a lost category to target, or clear it when target is None."""
    from backend.services.saved_reports_service import forget_category

    target_id = target.id if target is not None else None
    forget_category(session, lost.id, target_id)
    for transaction in session.exec(select(Transaction).where(Transaction.category_id == lost.id)).all():
        transaction.category_id = target_id
        if target_id is None:
            transaction.category_source = None
        session.add(transaction)
        counts["transactions"] += 1
    # A loan payment keeps the category it had, to give it back when unlinked: it follows too.
    for transaction in session.exec(select(Transaction).where(Transaction.category_before_link == lost.id)).all():
        transaction.category_before_link = target_id
        session.add(transaction)
    for split in session.exec(select(TransactionSplit).where(TransactionSplit.category_id == lost.id)).all():
        split.category_id = target_id
        session.add(split)
        counts["splits"] += 1
    for rule in session.exec(select(Rule).where(Rule.category_id == lost.id)).all():
        if target_id is None:
            session.delete(rule)
            counts["rules_deleted"] += 1
        else:
            rule.category_id = target_id
            session.add(rule)
            counts["rules_moved"] += 1
    for memory in session.exec(select(PayeeMemory).where(PayeeMemory.category_id == lost.id)).all():
        if target_id is None:
            session.delete(memory)
            continue
        twin = session.exec(
            select(PayeeMemory).where(
                PayeeMemory.normalized_payee == memory.normalized_payee, PayeeMemory.category_id == target_id
            )
        ).first()
        if twin is not None:
            twin.hit_count += memory.hit_count
            if memory.last_used and (twin.last_used is None or memory.last_used > twin.last_used):
                twin.last_used = memory.last_used
            session.add(twin)
            session.delete(memory)
        else:
            memory.category_id = target_id
            session.add(memory)
    for suggestion in session.exec(select(CategorySuggestion).where(CategorySuggestion.category_id == lost.id)).all():
        if target_id is None:
            session.delete(suggestion)
        else:
            suggestion.category_id = target_id
            session.add(suggestion)


def apply_import(session: Session, raw_entries: list, replacements: dict) -> dict:
    """Replace the category tree by entries, moving the uses of each lost category first.

    replacements maps a lost category id (int or its text) to the key of an entry, or to None
    for "no category"; a lost category missing from it is replaced by None. The database is
    backed up before the first write. Returns the counts and the backup file name.
    """
    entries = _clean_entries(raw_entries)
    entry_keys = {entry["key"] for entry in entries}
    wanted: dict[int, Optional[str]] = {}
    for raw_id, target_key in (replacements or {}).items():
        try:
            lost_id = int(raw_id)
        except (TypeError, ValueError) as error:
            raise ValidationError(f"Remplacement invalide pour '{raw_id}'") from error
        if target_key is not None and target_key not in entry_keys:
            raise ValidationError(f"Catégorie de remplacement inconnue : '{target_key}'")
        wanted[lost_id] = target_key

    backup_name = None
    if database.DB_PATH.exists():
        backup_name = create_backup(database.DB_PATH, database.BACKUPS_DIR).name

    plan = _plan(session, entries)
    by_key, created, updated = _write_entries(session, entries, plan["matched"])

    counts = {"transactions": 0, "splits": 0, "rules_moved": 0, "rules_deleted": 0}
    # Children first, so that a lost parent has no child left when it is deleted.
    lost = sorted(plan["lost"], key=lambda c: c.parent_id is None)
    for category in lost:
        target_key = wanted.get(category.id)
        move_usage(session, category, by_key.get(target_key) if target_key else None, counts)
    session.flush()
    for category in lost:
        session.delete(category)
        session.flush()
    session.commit()
    return {
        "created": created,
        "updated": updated,
        "deleted": len(lost),
        "transactions_moved": counts["transactions"],
        "splits_moved": counts["splits"],
        "rules_moved": counts["rules_moved"],
        "rules_deleted": counts["rules_deleted"],
        "backup": backup_name,
    }

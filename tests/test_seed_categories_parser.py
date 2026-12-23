from pathlib import Path

import pytest

from backend.services.seed_categories import DEFAULT_CATEGORIES_CSV, parse_categories_csv


def write_csv(tmp_path: Path, content: str) -> Path:
    csv_path = tmp_path / "categories.csv"
    csv_path.write_bytes(content.encode("utf-8-sig"))
    return csv_path


def test_parse_categories_csv_parses_parent_and_child_rows(tmp_path: Path):
    content = (
        "Type;Catégorie;Sous-catégorie;Groupe de catégories\n"
        "DÉPENSES;Alimentation;;Épicerie\n"
        "DÉPENSES;Alimentation;Restaurant;Alimentation\n"
        "REVENUS;Salaire;;Salaire\n"
    )
    csv_path = write_csv(tmp_path, content)

    rows = parse_categories_csv(csv_path)

    assert rows == [
        {"kind": "depense", "category": "Alimentation", "subcategory": None, "report_group": "Épicerie"},
        {"kind": "depense", "category": "Alimentation", "subcategory": "Restaurant", "report_group": "Alimentation"},
        {"kind": "revenu", "category": "Salaire", "subcategory": None, "report_group": "Salaire"},
    ]


def test_parse_categories_csv_skips_blank_lines(tmp_path: Path):
    content = (
        "Type;Catégorie;Sous-catégorie;Groupe de catégories\n"
        "DÉPENSES;Alimentation;;Épicerie\n"
        "\n"
        "DÉPENSES;Loisirs;;Loisirs\n"
    )
    csv_path = write_csv(tmp_path, content)

    rows = parse_categories_csv(csv_path)

    assert len(rows) == 2
    assert rows[1]["category"] == "Loisirs"


def test_parse_categories_csv_rejects_unknown_type(tmp_path: Path):
    content = (
        "Type;Catégorie;Sous-catégorie;Groupe de catégories\n"
        "AUTRE;Alimentation;;Épicerie\n"
    )
    csv_path = write_csv(tmp_path, content)

    with pytest.raises(ValueError, match="Unknown category type"):
        parse_categories_csv(csv_path)


def test_parse_categories_csv_on_bundled_reference_file_returns_expected_row_count():
    rows = parse_categories_csv(DEFAULT_CATEGORIES_CSV)

    assert len(rows) == 131
    assert {row["kind"] for row in rows} == {"depense", "revenu"}
    parents = {(row["kind"], row["category"]) for row in rows}
    children = [row for row in rows if row["subcategory"] is not None]
    assert len(parents) == 28
    assert len(children) == 103

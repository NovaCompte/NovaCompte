import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Category, Setting
from backend.services.seed_categories import (
    DEFAULT_CATEGORIES_CSV,
    load_english_names,
    match_key,
    parse_categories_csv,
    seed_categories,
    seed_categories_from_csv,
)


def make_session() -> Session:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def test_seed_categories_creates_parent_with_its_own_report_group_and_child_with_its_own():
    session = make_session()
    rows = [
        {"kind": "depense", "category": "Alimentation", "subcategory": None, "report_group": "Épicerie"},
        {"kind": "depense", "category": "Alimentation", "subcategory": "Restaurant", "report_group": "Alimentation"},
    ]

    result = seed_categories(session, rows)

    assert result == {"created": 2, "skipped": 0, "matched": []}
    parent = session.exec(
        select(Category).where(Category.kind == "depense", Category.name == "Alimentation", Category.parent_id.is_(None))
    ).one()
    child = session.exec(
        select(Category).where(Category.kind == "depense", Category.name == "Restaurant")
    ).one()
    assert parent.report_group == "Épicerie"
    assert child.parent_id == parent.id
    assert child.report_group == "Alimentation"


def test_seed_categories_is_idempotent_on_rerun():
    session = make_session()
    rows = [
        {"kind": "depense", "category": "Alimentation", "subcategory": None, "report_group": "Épicerie"},
        {"kind": "depense", "category": "Alimentation", "subcategory": "Restaurant", "report_group": "Alimentation"},
    ]

    first = seed_categories(session, rows)
    second = seed_categories(session, rows)

    assert first == {"created": 2, "skipped": 0, "matched": []}
    # Second pass: the parent-only row finds an existing parent whose
    # report_group is already set, so it increments neither counter (it is
    # neither a new category nor a rejected duplicate insert) — only the
    # child row is counted, as a skip.
    assert second == {"created": 0, "skipped": 1, "matched": []}
    all_categories = session.exec(select(Category)).all()
    assert len(all_categories) == 2


def test_seed_categories_creates_parent_lazily_when_child_precedes_parent_row():
    session = make_session()
    rows = [
        {"kind": "revenu", "category": "Autres revenus", "subcategory": "Covoiturage", "report_group": "Autres revenus"},
        {"kind": "revenu", "category": "Autres revenus", "subcategory": None, "report_group": "Autres revenus"},
    ]

    result = seed_categories(session, rows)

    assert result == {"created": 2, "skipped": 0, "matched": []}
    parent = session.exec(
        select(Category).where(Category.kind == "revenu", Category.name == "Autres revenus", Category.parent_id.is_(None))
    ).one()
    child = session.exec(select(Category).where(Category.name == "Covoiturage")).one()
    assert child.parent_id == parent.id
    assert parent.report_group == "Autres revenus"


def test_seed_categories_from_csv_on_bundled_file_matches_parsed_row_counts():
    session = make_session()

    result = seed_categories_from_csv(session, DEFAULT_CATEGORIES_CSV)

    rows = parse_categories_csv(DEFAULT_CATEGORIES_CSV)
    unique_parents = {(row["kind"], row["category"]) for row in rows}
    child_rows = [row for row in rows if row["subcategory"] is not None]
    assert result["created"] == len(unique_parents) + len(child_rows) == 131
    assert result["skipped"] == 0

    all_categories = session.exec(select(Category)).all()
    assert len(all_categories) == 131

    alimentation = session.exec(
        select(Category).where(Category.kind == "depense", Category.name == "Alimentation", Category.parent_id.is_(None))
    ).one()
    assert alimentation.report_group == "Épicerie"
    restaurant = session.exec(select(Category).where(Category.name == "Restaurant")).one()
    assert restaurant.parent_id == alimentation.id
    assert restaurant.report_group == "Alimentation"


def _add(session: Session, name: str, kind: str = "depense", parent: Category | None = None, archived: bool = False) -> Category:
    category = Category(name=name, kind=kind, parent_id=parent.id if parent else None, is_archived=archived)
    session.add(category)
    session.commit()
    session.refresh(category)
    return category


def test_match_key_brings_singular_plural_case_accents_and_synonyms_together():
    assert match_key("Assurance") == match_key("assurances") == match_key("ASSURANCES")
    assert match_key("Santé") == match_key("Sante") == match_key("Médical")
    assert match_key("Impôts") == match_key("Impôts et taxes")
    assert match_key("Prêts") == match_key("Emprunts")
    assert match_key("Animaux") == match_key("animaux")
    assert match_key("Bus") != match_key("Bu")
    assert match_key("Loisirs") != match_key("Logement")


def test_seed_files_default_children_under_the_existing_plural_variant():
    """C-230: a base from Money with "Assurance" must not get a second parent "Assurances"."""
    session = make_session()
    existing = _add(session, "Assurance")
    _add(session, "Responsabilite civile", parent=existing)
    rows = [
        {"kind": "depense", "category": "Assurances", "subcategory": None, "report_group": "Autres dépenses"},
        {"kind": "depense", "category": "Assurances", "subcategory": "Habitation", "report_group": "Habitation"},
        {"kind": "depense", "category": "Assurances", "subcategory": "Responsabilité civile", "report_group": "Autres dépenses"},
    ]

    result = seed_categories(session, rows)

    assert result["created"] == 1
    assert result["skipped"] == 1
    assert result["matched"] == [
        {"default": "Assurances", "existing": "Assurance"},
        {"default": "Assurances > Responsabilité civile", "existing": "Assurance > Responsabilite civile"},
    ]
    parents = session.exec(select(Category).where(Category.parent_id.is_(None))).all()
    assert [parent.name for parent in parents] == ["Assurance"]
    habitation = session.exec(select(Category).where(Category.name == "Habitation")).one()
    assert habitation.parent_id == existing.id
    assert existing.report_group == "Autres dépenses"


def test_seed_matches_only_within_the_same_kind():
    session = make_session()
    _add(session, "Salaires", kind="depense")
    rows = [{"kind": "revenu", "category": "Salaire", "subcategory": None, "report_group": None}]

    result = seed_categories(session, rows)

    assert result == {"created": 1, "skipped": 0, "matched": []}


def test_seed_prefers_the_active_category_when_two_variants_exist():
    session = make_session()
    _add(session, "Assurances", archived=True)
    active = _add(session, "Assurance")
    rows = [{"kind": "depense", "category": "Assurances", "subcategory": "Habitation", "report_group": None}]

    seed_categories(session, rows)

    habitation = session.exec(select(Category).where(Category.name == "Habitation")).one()
    assert habitation.parent_id == active.id


def test_seed_twice_on_a_money_base_creates_nothing_the_second_time():
    session = make_session()
    _add(session, "Assurance")
    _add(session, "Impots")

    seed_categories_from_csv(session, DEFAULT_CATEGORIES_CSV)
    count = len(session.exec(select(Category)).all())
    second = seed_categories_from_csv(session, DEFAULT_CATEGORIES_CSV)

    assert second["created"] == 0
    assert len(session.exec(select(Category)).all()) == count
    names = {c.name for c in session.exec(select(Category).where(Category.parent_id.is_(None))).all()}
    assert "Assurances" not in names and "Impôts et taxes" not in names


def _tree(session: Session) -> set[tuple[str, str]]:
    categories = session.exec(select(Category)).all()
    names = {category.id: category.name for category in categories}
    return {(names.get(category.parent_id, ""), category.name) for category in categories}


def test_every_default_name_has_its_english():
    rows = parse_categories_csv(DEFAULT_CATEGORIES_CSV)
    names = load_english_names()
    used = {row[field] for row in rows for field in ("category", "subcategory", "report_group") if row[field]}
    assert used == set(names)
    assert all(english.strip() == english != "" for english in names.values())


def test_the_two_languages_give_trees_of_the_same_size():
    """Two French names sharing one English one under a parent would merge two categories."""
    french, english = make_session(), make_session()
    assert seed_categories_from_csv(french, language="fr")["created"] == 131
    assert seed_categories_from_csv(english, language="en")["created"] == 131
    assert ("Insurance", "Home") in _tree(english)
    assert ("Assurances", "Habitation") in _tree(french)


@pytest.mark.parametrize("first, second", [("fr", "en"), ("en", "fr")])
def test_a_tree_of_the_other_language_is_not_doubled(first: str, second: str):
    session = make_session()
    seed_categories_from_csv(session, language=first)
    before = _tree(session)

    assert seed_categories_from_csv(session, language=second)["created"] == 0
    assert _tree(session) == before


def test_the_language_of_the_interface_decides():
    session = make_session()
    session.add(Setting(key="language", value="en"))
    session.commit()

    seed_categories_from_csv(session)

    assert ("", "Food") in _tree(session)
    assert ("", "Alimentation") not in _tree(session)

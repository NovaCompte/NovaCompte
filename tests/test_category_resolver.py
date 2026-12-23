from sqlmodel import Session, SQLModel, create_engine

from backend.models import Category
from backend.services.category_resolver import resolve_category_path


def make_session() -> Session:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    parent = Category(name="Alimentation", kind="depense")
    session.add(parent)
    session.commit()
    session.refresh(parent)
    session.add(Category(name="Restaurant", kind="depense", parent_id=parent.id))
    session.commit()
    return session


def test_resolve_category_path_matches_parent_and_child_case_insensitively():
    session = make_session()
    child = session.exec(__import__("sqlmodel").select(Category).where(Category.name == "Restaurant")).first()

    assert resolve_category_path(session, "alimentation:RESTAURANT") == child.id


def test_resolve_category_path_matches_parent_only_path():
    session = make_session()
    parent = session.exec(__import__("sqlmodel").select(Category).where(Category.name == "Alimentation")).first()

    assert resolve_category_path(session, "Alimentation") == parent.id


def test_resolve_category_path_returns_none_for_unknown_parent():
    session = make_session()

    assert resolve_category_path(session, "Inconnu:Sous") is None


def test_resolve_category_path_returns_none_for_unknown_child():
    session = make_session()

    assert resolve_category_path(session, "Alimentation:Inconnu") is None


def test_resolve_category_path_returns_none_for_empty_path():
    session = make_session()

    assert resolve_category_path(session, None) is None
    assert resolve_category_path(session, "") is None


def test_resolve_category_path_matches_accented_capitals():
    """lower() of SQLite ignored accented capitals: "ÉPICERIE" must still find "Épicerie"."""
    session = make_session()
    parent = session.exec(__import__("sqlmodel").select(Category).where(Category.name == "Alimentation")).first()
    session.add(Category(name="Épicerie", kind="depense", parent_id=parent.id))
    session.commit()
    child = session.exec(__import__("sqlmodel").select(Category).where(Category.name == "Épicerie")).first()

    assert resolve_category_path(session, "Alimentation:ÉPICERIE") == child.id

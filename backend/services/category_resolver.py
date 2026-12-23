"""Maps a QIF category path to an existing category id."""

from typing import Optional

from sqlmodel import Session, select

from backend.models import Category


def _same_name(left: str, right: str) -> bool:
    """Compare two category names ignoring case, accented capitals included.

    The comparison runs in Python: lower() of SQLite only folds ASCII letters, so "ÉPICERIE"
    never matched "Épicerie" when the database did the comparison.
    """
    return left.strip().casefold() == right.strip().casefold()


def resolve_category_path(session: Session, category_path: Optional[str]) -> Optional[int]:
    """Return the id of the category named by "Parent" or "Parent:Child", or None.

    Names are compared case-insensitively. Nothing is created: an unknown parent or child gives None.
    """
    if not category_path:
        return None

    parts = category_path.split(":", 1)
    parent_name = parts[0].strip()
    child_name = parts[1].strip() if len(parts) > 1 else None

    parents = session.exec(select(Category).where(Category.parent_id.is_(None)).order_by(Category.id)).all()
    parent = next((c for c in parents if _same_name(c.name, parent_name)), None)
    if parent is None:
        return None
    if child_name is None:
        return parent.id

    children = session.exec(select(Category).where(Category.parent_id == parent.id).order_by(Category.id)).all()
    child = next((c for c in children if _same_name(c.name, child_name)), None)
    return child.id if child else None

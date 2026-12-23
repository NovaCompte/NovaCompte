"""Category tree: create, update, archive, delete, merge one category into another, default seed."""

from sqlmodel import Session, select

from backend.models import (
    Category,
    CategorySuggestion,
    PayeeMemory,
    Rule,
    Transaction,
    TransactionSplit,
)
from backend.schemas import CategoryCreate, CategoryUpdate
from backend.services.errors import ConflictError, NotFoundError, ValidationError
from backend.services.seed_categories import seed_categories_from_csv


def _get_category(session: Session, category_id: int) -> Category:
    category = session.get(Category, category_id)
    if category is None:
        raise NotFoundError("Category not found", "Catégorie introuvable")
    return category


def _validate_tree(
    session: Session,
    *,
    category_id: int | None,
    name: str,
    kind: str,
    parent_id: int | None,
) -> None:
    """Enforce tree rules: 2 levels max, no cycle, kind match, unique sibling names."""
    if parent_id is not None:
        if category_id is not None and parent_id == category_id:
            raise ConflictError("Une catégorie ne peut pas être sa propre catégorie parente")

        parent = session.get(Category, parent_id)
        if parent is None:
            raise ConflictError("Catégorie parente introuvable")

        if category_id is not None:
            ancestor = parent
            visited: set[int] = set()
            while ancestor is not None:
                if ancestor.id == category_id:
                    raise ConflictError(
                        "Cycle interdit : la catégorie parente est une descendante de cette catégorie"
                    )
                if ancestor.id in visited:
                    raise ConflictError(
                        "Cycle détecté dans la hiérarchie existante des catégories parentes"
                    )
                visited.add(ancestor.id)
                ancestor = (
                    session.get(Category, ancestor.parent_id)
                    if ancestor.parent_id is not None
                    else None
                )

        if parent.parent_id is not None:
            raise ConflictError(
                "Hiérarchie limitée à 2 niveaux : la catégorie parente est déjà une sous-catégorie"
            )
        if parent.kind != kind:
            raise ConflictError(
                f"Le type de la sous-catégorie ({kind}) doit être identique "
                f"à celui de sa catégorie parente ({parent.kind})"
            )

    if category_id is not None:
        children = session.exec(
            select(Category).where(Category.parent_id == category_id)
        ).all()
        if children:
            if parent_id is not None:
                raise ConflictError(
                    "Hiérarchie limitée à 2 niveaux : une catégorie ayant des sous-catégories "
                    "ne peut pas devenir une sous-catégorie"
                )
            if any(child.kind != kind for child in children):
                raise ConflictError(
                    "Le type d'une catégorie ayant des sous-catégories ne peut pas être modifié"
                )

    wanted = name.strip().casefold()
    siblings = session.exec(select(Category).where(Category.parent_id == parent_id)).all()
    for sibling in siblings:
        if sibling.id != category_id and sibling.name.strip().casefold() == wanted:
            raise ConflictError(
                f"Une catégorie nommée '{sibling.name}' existe déjà au même niveau"
            )


LOAN_CATEGORY_MESSAGE = (
    "Cette catégorie est tenue par le module Crédits (intérêts ou assurance de vos prêts) : "
    "il y remet ses opérations chaque jour, une fusion ou une suppression serait défaite"
)


def _used_by_loans(session: Session, category_id: int) -> bool:
    """True when operations written by the Credits module (loan_part set) use the category.

    The loans module finds its "Interets d'emprunt" and "Assurance emprunteur" categories by
    their remembered id (C-233), recreates them when missing and puts its operations back in them at every daily
    sync: merging or deleting one would be silently undone the next day.
    """
    return session.exec(
        select(Transaction.id).where(
            Transaction.category_id == category_id, Transaction.loan_part.is_not(None)
        )
    ).first() is not None


def list_categories(session: Session) -> list[Category]:
    return list(session.exec(select(Category)).all())


def create_category(session: Session, payload: CategoryCreate) -> Category:
    _validate_tree(
        session,
        category_id=None,
        name=payload.name,
        kind=payload.kind,
        parent_id=payload.parent_id,
    )
    category = Category(**payload.model_dump())
    session.add(category)
    session.commit()
    session.refresh(category)
    return category


def update_category(session: Session, category_id: int, payload: CategoryUpdate) -> Category:
    category = _get_category(session, category_id)
    _validate_tree(
        session,
        category_id=category_id,
        name=payload.name,
        kind=payload.kind,
        parent_id=payload.parent_id,
    )
    for field, value in payload.model_dump().items():
        setattr(category, field, value)
    session.add(category)
    session.commit()
    session.refresh(category)
    return category


def patch_category(session: Session, category_id: int, **changes) -> Category:
    category = _get_category(session, category_id)
    merged = {field: getattr(category, field) for field in CategoryUpdate.model_fields}
    merged.update(changes)
    return update_category(session, category_id, CategoryUpdate(**merged))


def archive_category(session: Session, category_id: int, is_archived: bool) -> Category:
    category = _get_category(session, category_id)
    category.is_archived = is_archived
    session.add(category)
    session.commit()
    session.refresh(category)
    return category


def merge_category(session: Session, source_id: int, target_id: int) -> dict:
    """Move every use of the category source_id to target_id, then delete source_id. Commits.

    Made to clean up two trees that name the same thing (an old Money tree next to the new
    one: "Abonnement/factures > TV/cable" and "Factures > Abonnement TV/cable"). Operations,
    split parts, rules, payee memories (hit counts added up) and suggestions follow the target;
    the database is backed up first. Refused (ValidationError): the same category, a source
    that still has sub-categories (merge or move them first), an archived target, or a target
    of the other kind (income into expense would change the reports), a source that holds
    operations of the Credits module (its daily sync would undo the merge). NotFoundError for an
    unknown id. The messages are in French only: the Categories tab shows them as they are.
    Returns the moved counts and the backup file name.
    """
    from backend import database
    from backend.services.backup import create_backup
    from backend.services.categories_transfer import move_usage

    source = _get_category(session, source_id)
    target = _get_category(session, target_id)
    if source.id == target.id:
        raise ValidationError("Choisissez une autre catégorie que celle à fusionner")
    if session.exec(select(Category).where(Category.parent_id == source.id)).first() is not None:
        raise ValidationError(
            "Cette catégorie a des sous-catégories : fusionnez-les ou déplacez-les d'abord",
        )
    if target.is_archived:
        raise ValidationError("La catégorie cible est archivée : désarchivez-la d'abord")
    if target.kind != source.kind:
        raise ValidationError(
            "Les deux catégories doivent être du même sens (dépense ou revenu)",
        )
    if _used_by_loans(session, source.id):
        raise ValidationError(LOAN_CATEGORY_MESSAGE)

    backup_name = None
    if database.DB_PATH is not None and database.DB_PATH.exists():
        backup_name = create_backup(database.DB_PATH, database.BACKUPS_DIR, "avant fusion de categories").name
    counts = {"transactions": 0, "splits": 0, "rules_moved": 0, "rules_deleted": 0}
    move_usage(session, source, target, counts)
    session.flush()
    session.delete(source)
    session.commit()
    return {
        "transactions_moved": counts["transactions"],
        "splits_moved": counts["splits"],
        "rules_moved": counts["rules_moved"],
        "backup": backup_name,
    }


RULE_FIELD_LABELS = {"payee": "Libellé", "memo": "Mémo", "raw_payee": "Libellé brut"}
# Changes that alter what a rule files its operations under: the name or place shown in the
# rule, or the kind (expense, income, transfer) that decides where the reports count them.
RULE_SENSITIVE_FIELDS = ("name", "kind", "parent_id")


def rule_label(rule: Rule) -> str:
    """Short text naming a rule for the user: its name, else its first condition."""
    if rule.name:
        return rule.name
    field = RULE_FIELD_LABELS.get(rule.field, rule.field)
    return f"{field} {rule.match_type} « {rule.pattern} »"


def rules_using_category(session: Session, category_id: int) -> list[dict]:
    """The rules that file operations under a category or one of its sub-categories (I-236).

    A sub-category counts because renaming or moving its parent changes the path the rule
    shows. Proposed and disabled rules are listed too: they still point at the category.
    Returns [{id, label, category_path, status}] by rule id. NotFoundError for an unknown id.
    """
    category = _get_category(session, category_id)
    children = session.exec(select(Category).where(Category.parent_id == category_id)).all()
    paths = {category.id: _path(session, category)}
    paths.update({child.id: f"{category.name} > {child.name}" for child in children})
    rules = session.exec(
        select(Rule).where(Rule.category_id.in_(list(paths))).order_by(Rule.id)
    ).all()
    return [
        {"id": rule.id, "label": rule_label(rule), "category_path": paths[rule.category_id], "status": rule.status}
        for rule in rules
    ]


def rules_affected_by_change(session: Session, category_id: int, changes: dict) -> list[dict]:
    """rules_using_category when changes really alter the name, kind or parent, else []."""
    category = _get_category(session, category_id)
    if not any(field in changes and changes[field] != getattr(category, field) for field in RULE_SENSITIVE_FIELDS):
        return []
    return rules_using_category(session, category_id)


def _path(session: Session, category: Category) -> str:
    """"Parent > Child" for a sub-category, the name alone for a top-level one."""
    parent = session.get(Category, category.parent_id) if category.parent_id is not None else None
    return f"{parent.name} > {category.name}" if parent else category.name


def usage_detail(session: Session, category_id: int) -> dict:
    """Everything that uses a category, for Claude before a merge or a deletion.

    The counts of categories_transfer.category_usage, plus its sub-categories ("children")
    and the operations written by the Credits module ("loan_operations"), the two things
    that block a merge or a deletion, and the rules themselves ("rules_list", see
    rules_using_category) so that Claude can name them to the user. NotFoundError for an
    unknown id.
    """
    from backend.services.categories_transfer import category_usage

    category = _get_category(session, category_id)
    usage = category_usage(session, category_id)
    usage["children"] = len(session.exec(select(Category.id).where(Category.parent_id == category_id)).all())
    usage["loan_operations"] = len(session.exec(
        select(Transaction.id).where(Transaction.category_id == category_id, Transaction.loan_part.is_not(None))
    ).all())
    return {
        "category": {
            "id": category.id, "path": _path(session, category), "kind": category.kind,
            "is_archived": category.is_archived,
        },
        "usage": usage,
        "rules_list": rules_using_category(session, category_id),
    }


def delete_unused_category(session: Session, category_id: int) -> dict:
    """Delete a category only when no operation, split part, rule or sub-category uses it. Commits.

    The MCP deletion: unlike the app's delete, it never leaves operations without category
    (a used category is merged instead), so it needs no backup. Payee memories and pending
    suggestions go with it. Refused with a ConflictError that says what still uses it.
    """
    detail = usage_detail(session, category_id)
    usage = detail["usage"]
    blocking = {
        "transactions": "opérations", "splits": "parts de ventilation",
        "rules": "règles", "children": "sous-catégories",
    }
    used = [f"{usage[key]} {label}" for key, label in blocking.items() if usage[key]]
    if used:
        message = (
            f"La catégorie {detail['category']['path']} est encore utilisée ({', '.join(used)}) : "
            "fusionnez-la ou archivez-la"
        )
        raise ConflictError(message, message)
    delete_category(session, category_id)
    return {"deleted": category_id, "name": detail["category"]["path"]}


def delete_category(session: Session, category_id: int) -> None:
    """Delete a category: its operations and split parts lose their category. Commits.

    Refused (ConflictError) while it has sub-categories, a rule uses it, or the Credits
    module writes operations in it (the module would recreate it the next day).
    """
    category = _get_category(session, category_id)

    if _used_by_loans(session, category_id):
        raise ConflictError(LOAN_CATEGORY_MESSAGE, LOAN_CATEGORY_MESSAGE)

    has_children = session.exec(
        select(Category).where(Category.parent_id == category_id)
    ).first()
    if has_children is not None:
        raise ConflictError(
            "La catégorie a des sous-catégories et ne peut pas être supprimée",
            "La catégorie a des sous-catégories et ne peut pas être supprimée",
        )

    has_rule = session.exec(select(Rule).where(Rule.category_id == category_id)).first()
    if has_rule is not None:
        raise ConflictError(
            "La catégorie est utilisée par une règle automatique et ne peut pas être supprimée",
            "La catégorie est utilisée par une règle automatique et ne peut pas être supprimée",
        )

    for transaction in session.exec(
        select(Transaction).where(Transaction.category_id == category_id)
    ).all():
        transaction.category_id = None
        transaction.category_source = None
        session.add(transaction)

    for transaction in session.exec(
        select(Transaction).where(Transaction.category_before_link == category_id)
    ).all():
        transaction.category_before_link = None
        session.add(transaction)

    for split in session.exec(
        select(TransactionSplit).where(TransactionSplit.category_id == category_id)
    ).all():
        split.category_id = None
        session.add(split)

    for memory in session.exec(
        select(PayeeMemory).where(PayeeMemory.category_id == category_id)
    ).all():
        session.delete(memory)

    for suggestion in session.exec(
        select(CategorySuggestion).where(CategorySuggestion.category_id == category_id)
    ).all():
        session.delete(suggestion)

    # Imported here: saved_reports_service reaches this module through the pivot engine.
    from backend.services.saved_reports_service import forget_category

    forget_category(session, category_id)
    session.delete(category)
    session.commit()


def seed(session: Session) -> dict:
    return seed_categories_from_csv(session)

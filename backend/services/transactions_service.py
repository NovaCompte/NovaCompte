"""Transaction CRUD, splits and the paginated per-account list."""

from typing import Literal

from sqlmodel import Session, func, or_, select

from backend.models import (
    Account,
    Category,
    CategorySuggestion,
    Instrument,
    PortfolioOperation,
    SubscriptionLink,
    Transaction,
    TransactionSplit,
    TransferDismissal,
)
from backend.schemas import (
    TransactionCreate,
    TransactionRead,
    TransactionSplitCreate,
    TransactionSplitsUpdate,
    TransactionUpdate,
)
from backend.services.categorizer import feed_payee_memory
from backend.services.errors import NotFoundError, ValidationError
from backend.services.portfolio_engine import replay_at_dates
from backend.services.payee_normalize import normalize_payee
from backend.services.periods import check_year
from backend.services.search import fold_text
from backend.services.suggestions_service import category_path, discard_pending
from backend.services.transfer_matcher import clear_transfer, transfer_fields
from backend.services.uncategorized import pending_transfer_conditions, uncategorized_conditions


def _get_transaction(session: Session, transaction_id: int) -> Transaction:
    """Load a transaction or raise NotFoundError."""
    transaction = session.get(Transaction, transaction_id)
    if transaction is None:
        raise NotFoundError("Transaction not found", "Transaction introuvable")
    return transaction


SortKey = Literal["date", "payee", "amount", "category"]
SortOrder = Literal["asc", "desc"]


def to_read_models(
    session: Session, transactions: list[Transaction], running_balances: dict[int, float] | None = None
) -> list[TransactionRead]:
    """TransactionRead for each transaction, with its transfer_account_id and transfer_state.

    running_balances, when given, fills running_balance (see running_balances()).
    """
    fields = transfer_fields(session, transactions)
    balances = running_balances or {}
    return [
        TransactionRead.model_validate(transaction).model_copy(
            update={**fields[transaction.id], "running_balance": balances.get(transaction.id)}
        )
        for transaction in transactions
    ]


def running_balances(session: Session, account_id: int, transaction_ids: list[int]) -> dict[int, float]:
    """Balance of the account right after each given transaction, as in a Money register.

    Opening balance plus the cumulated amounts of every transaction of the account up to and
    including this one, in date then id order (id = entry or import order within a day). It
    is computed over the whole account, so a filtered or paged list still shows the real
    balance of the account at each line. Uses a SQL window function (SQLite 3.25+).

    On a portfolio account it is the cash: buys and sales dated up to the line's day count,
    the value of the securities does not.
    """
    if not transaction_ids:
        return {}
    account = session.get(Account, account_id)
    if account is None:
        return {}
    cumulated = (
        select(
            Transaction.id.label("id"),
            func.sum(Transaction.amount)
            .over(order_by=(Transaction.date, Transaction.id), rows=(None, 0))
            .label("cumulated"),
        )
        .where(Transaction.account_id == account_id)
        .subquery()
    )
    rows = session.exec(
        select(cumulated.c.id, cumulated.c.cumulated).where(cumulated.c.id.in_(transaction_ids))
    ).all()
    if not account.has_portfolio:
        return {row_id: round(account.opening_balance + total, 2) for row_id, total in rows}
    dates = dict(
        session.exec(select(Transaction.id, Transaction.date).where(Transaction.id.in_(transaction_ids))).all()
    )
    trades = session.exec(select(PortfolioOperation).where(PortfolioOperation.account_id == account_id)).all()
    days = sorted(set(dates.values()))
    cash = {day: float(effect) for day, (_, effect) in zip(days, replay_at_dates(trades, days))}
    return {row_id: round(account.opening_balance + total + cash[dates[row_id]], 2) for row_id, total in rows}


def _ensure_instrument(session: Session, instrument_id: int | None) -> None:
    """Raise ValidationError for an instrument that does not exist."""
    if instrument_id is not None and session.get(Instrument, instrument_id) is None:
        raise ValidationError("Titre introuvable", "Titre introuvable")


def _ensure_category(session: Session, category_id: int | None) -> None:
    """Raise ValidationError for a category that does not exist (any more).

    A screen left open while Claude merged or deleted categories still offers the old id, and
    nothing else stops it: foreign keys are not enforced.
    """
    if category_id is not None and session.get(Category, category_id) is None:
        message = "Catégorie introuvable : elle a été supprimée ou fusionnée. Rechargez la page."
        raise ValidationError(message, message)


def create_transaction(session: Session, payload: TransactionCreate) -> Transaction:
    """Create a transaction typed by hand and feed the payee memory when it has a category.

    Refused on an unknown account (404) and on a closed account (422): the screen no longer
    offers closed accounts, the server now says the same (user decision, 2026-11-18). Imports
    and edits of existing operations do not go through here and stay allowed, so the history
    of a closed account can still be completed or corrected.
    """
    account = session.get(Account, payload.account_id)
    if account is None:
        raise NotFoundError("Account not found", "Compte introuvable")
    if account.is_closed:
        raise ValidationError(
            "The account is closed: no new operation can be added to it",
            "Le compte est clos : on ne peut plus y ajouter d'opération",
        )
    check_year(payload.date.year)
    _ensure_instrument(session, payload.instrument_id)
    _ensure_category(session, payload.category_id)
    data = payload.model_dump()
    normalized_payee = normalize_payee(data["payee"])
    transaction = Transaction(
        raw_payee=data["payee"],
        normalized_payee=normalized_payee,
        category_source="manual" if data["category_id"] is not None else None,
        **data,
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)

    if transaction.category_id is not None:
        feed_payee_memory(session, normalized_payee, transaction.category_id)
        session.commit()

    return transaction


FLAG_NOTE_MAX_LENGTH = 200
"""A flag note is a reminder ("achat de ma fille ?"), not a document."""


def set_flag(session: Session, transaction_id: int, flagged: bool, note: str | None = None) -> Transaction:
    """Set or remove the "!" marker of a transaction, used by the REST route and the MCP tool.

    The note is trimmed and a blank note is stored as None. Removing the marker also removes
    the note, which only makes sense on a flagged line. Nothing else of the line changes.
    Raises NotFoundError for an unknown id and ValidationError for a note over 200 characters.
    """
    transaction = _get_transaction(session, transaction_id)
    clean_note = (note or "").strip() or None
    if clean_note is not None and len(clean_note) > FLAG_NOTE_MAX_LENGTH:
        raise ValidationError(
            f"Flag note longer than {FLAG_NOTE_MAX_LENGTH} characters",
            f"La note du marqueur depasse {FLAG_NOTE_MAX_LENGTH} caracteres",
        )
    transaction.flagged = flagged
    transaction.flag_note = clean_note if flagged else None
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def update_transaction(
    session: Session, transaction_id: int, payload: TransactionUpdate
) -> Transaction:
    """Edit a transaction and feed the payee memory when it has a category.

    Choosing a category different from the current one on a transfer turns it back into an
    ordinary operation (both sides unlinked); resending the same category changes nothing.
    Changing the amount of a linked transfer also sets the other side to the opposite amount,
    so the two legs never disagree (a one-sided edit left the pair at -666 / -400).
    The amount of a split operation cannot change here (ValidationError): its parts would no
    longer add up and the reports by category would stay on the old amount.
    """
    transaction = _get_transaction(session, transaction_id)
    _ensure_instrument(session, payload.instrument_id)
    if payload.date != transaction.date:
        check_year(payload.date.year)
    # Only a new choice is checked: an id already on the line is resent with every inline edit.
    if payload.category_id != transaction.category_id:
        _ensure_category(session, payload.category_id)
    previous_amount = transaction.amount
    if transaction.is_split and round(payload.amount, 2) != round(previous_amount, 2):
        message = (
            "Opération ventilée : son montant ne change pas sous ses parts. Ouvrez sa ventilation, "
            "retirez toutes les lignes et enregistrez, changez le montant, puis ventilez à nouveau."
        )
        raise ValidationError(message, message)
    if (
        payload.category_id is not None
        and payload.category_id != transaction.category_id
        and transaction.is_transfer
    ):
        # A transfer has no category: choosing a different one turns it back into an ordinary
        # operation. Resending the unchanged category (the interface does so on every inline
        # edit) leaves the transfer alone.
        clear_transfer(session, transaction_id)

    data = payload.model_dump()
    if "instrument_id" not in payload.model_fields_set:
        del data["instrument_id"]
    normalized_payee = normalize_payee(data["payee"])
    category_changed = data["category_id"] != transaction.category_id
    for field, value in data.items():
        setattr(transaction, field, value)
    transaction.normalized_payee = normalized_payee
    if category_changed:
        transaction.category_source = "manual" if transaction.category_id is not None else None
    session.add(transaction)
    if transaction.amount != previous_amount and transaction.is_transfer and transaction.linked_transaction_id:
        partner = session.get(Transaction, transaction.linked_transaction_id)
        if partner is not None:
            partner.amount = -transaction.amount
            session.add(partner)
    if transaction.category_id is not None:
        discard_pending(session, transaction_id)
    session.commit()
    session.refresh(transaction)

    if transaction.category_id is not None:
        feed_payee_memory(session, normalized_payee, transaction.category_id)
        session.commit()

    return transaction


def delete_transaction_rows(session: Session, transactions: list[Transaction]) -> dict:
    """Delete transactions with their splits and suggestions; does not commit.

    The other leg of a transfer that is not itself deleted is never left pointing at a deleted
    id. It stays a transfer, now pending towards the account of the deleted leg
    (transfer_target_account_id): the money still went there, so importing that account's
    statement again links it back (link_bracket_transfers). It used to become an ordinary
    operation, which lost the transfer after an undone import until the user set it again.
    "unlinked_transfers" in the result counts those legs.
    """
    ids = [transaction.id for transaction in transactions]
    id_set = set(ids)
    if not ids:
        return {"deleted": 0, "unlinked_transfers": 0, "splits": 0, "suggestions": 0}

    splits = session.exec(
        select(TransactionSplit).where(TransactionSplit.transaction_id.in_(ids))
    ).all()
    suggestions = session.exec(
        select(CategorySuggestion).where(CategorySuggestion.transaction_id.in_(ids))
    ).all()

    # Surviving leg id -> (leg, account of the deleted leg it was linked to).
    other_legs: dict[int, tuple[Transaction, int]] = {}
    deleted_by_id = {transaction.id: transaction for transaction in transactions}
    forward = {
        transaction.linked_transaction_id: transaction.account_id
        for transaction in transactions
        if transaction.linked_transaction_id is not None
        and transaction.linked_transaction_id not in id_set
    }
    if forward:
        for leg in session.exec(select(Transaction).where(Transaction.id.in_(forward))).all():
            other_legs[leg.id] = (leg, forward[leg.id])
    for leg in session.exec(
        select(Transaction).where(Transaction.linked_transaction_id.in_(ids))
    ).all():
        if leg.id not in id_set:
            other_legs[leg.id] = (leg, deleted_by_id[leg.linked_transaction_id].account_id)

    for leg, deleted_account_id in other_legs.values():
        leg.linked_transaction_id = None
        if deleted_account_id != leg.account_id:
            leg.is_transfer = True
            leg.transfer_target_account_id = deleted_account_id
        else:
            leg.is_transfer = False
            leg.transfer_target_account_id = None
        session.add(leg)
    for split in splits:
        session.delete(split)
    for suggestion in suggestions:
        session.delete(suggestion)
    for dismissal in session.exec(
        select(TransferDismissal).where(
            or_(TransferDismissal.first_id.in_(ids), TransferDismissal.second_id.in_(ids))
        )
    ).all():
        session.delete(dismissal)
    # SQLite may give the id of a deleted operation to a new one, which must not inherit its link.
    for link in session.exec(select(SubscriptionLink).where(SubscriptionLink.transaction_id.in_(ids))).all():
        session.delete(link)
    session.flush()
    for transaction in transactions:
        session.delete(transaction)
    session.flush()

    return {
        "deleted": len(transactions),
        "unlinked_transfers": len(other_legs),
        "splits": len(splits),
        "suggestions": len(suggestions),
    }


def delete_transaction(session: Session, transaction_id: int) -> None:
    """Delete one transaction and commit (see delete_transaction_rows for the cleanup)."""
    transaction = _get_transaction(session, transaction_id)
    delete_transaction_rows(session, [transaction])
    session.commit()


_UNSET = object()


def set_category_and_memo(
    session: Session,
    transaction_id: int,
    category_id: int | None = None,
    clear_category: bool = False,
    memo: object = _UNSET,
) -> Transaction:
    """Change only the category and/or the memo of a transaction (MCP correction tool).

    Date, amount and payee are kept as they are. The change goes through update_transaction,
    so it behaves like an edit in the Transactions tab: a category on a transfer unlinks it,
    the category is marked manual, the payee memory is fed and the pending suggestion is
    dropped. Unlike the REST route, the category is checked here (exists, not archived)
    because Claude cannot see a select list. memo: _UNSET keeps it, "" or None clears it.
    """
    transaction = _get_transaction(session, transaction_id)
    new_category_id = transaction.category_id
    if clear_category:
        new_category_id = None
    elif category_id is not None:
        category = session.get(Category, category_id)
        if category is None:
            raise NotFoundError("Category not found", f"Catégorie introuvable (id {category_id}).")
        if category.is_archived:
            raise ValidationError(
                "Archived category", f"La catégorie {category.name} est archivée."
            )
        new_category_id = category_id
    if new_category_id != transaction.category_id and transaction.is_split:
        raise ValidationError(
            "Split transaction",
            "Opération ventilée : sa catégorie se change dans l'application (ventilation).",
        )
    new_memo = transaction.memo if memo is _UNSET else (memo or None)
    payload = TransactionUpdate(
        date=transaction.date,
        amount=transaction.amount,
        payee=transaction.payee,
        memo=new_memo,
        category_id=new_category_id,
    )
    return update_transaction(session, transaction_id, payload)


def correct_amounts(session: Session, corrections: list[tuple[int, float]]) -> dict:
    """Change only the amount of several transactions after one backup of the database (MCP tool).

    corrections is a list of (transaction_id, new amount); amounts are rounded to the cent.
    All or nothing: every line is checked first and, if any is refused, the call raises a
    ValidationError listing each refused line with its reason, before the backup and before
    anything is written. A line is refused when its id is unknown or repeated, when the amount
    is zero or unchanged, when the transaction is split (its parts must add up to the amount:
    the split is redone in the application), or when it is the other leg of a linked transfer
    that is also in the batch (the two corrections would contradict each other).
    One backup per batch, not per line: a batch is one decision of the user, and 36 single
    corrections used to leave 36 full copies of the database in a minute.
    The other leg of a linked transfer gets the opposite amount, as in the Transactions tab.
    Only the amount changes; date, payee, memo and category stay, so the payee memory is not
    fed again. Everything is written in one commit.
    Returns {corrected, corrections: [{id, date, payee, previous_amount, amount,
    linked_transaction_id}], backup} (backup = file name or None when the database file does
    not exist, as in some tests).
    """
    from backend import database
    from backend.services.backup import create_backup

    if not corrections:
        raise ValidationError("No correction", "Aucune correction à faire.")
    ids = [transaction_id for transaction_id, _ in corrections]
    found = {
        transaction.id: transaction
        for transaction in session.exec(select(Transaction).where(Transaction.id.in_(ids))).all()
    }
    refused: list[str] = []
    seen: set[int] = set()
    planned: list[tuple[Transaction, float]] = []
    for transaction_id, amount in corrections:
        new_amount = round(float(amount), 2)
        transaction = found.get(transaction_id)
        if transaction_id in seen:
            refused.append(f"{transaction_id} (en double dans le lot)")
        elif transaction is None:
            refused.append(f"{transaction_id} (introuvable)")
        elif new_amount == 0:
            refused.append(f"{transaction_id} (un montant nul n'est pas accepté)")
        elif new_amount == round(transaction.amount, 2):
            refused.append(f"{transaction_id} (le montant est déjà {new_amount:.2f} : rien à modifier)")
        elif transaction.is_split:
            refused.append(
                f"{transaction_id} (opération ventilée : son montant se change dans "
                "l'application, avec la ventilation)"
            )
        else:
            planned.append((transaction, new_amount))
        seen.add(transaction_id)
    for transaction, _ in planned:
        partner_id = transaction.linked_transaction_id if transaction.is_transfer else None
        if partner_id is not None and partner_id in seen:
            refused.append(
                f"{transaction.id} (l'autre côté du virement, {partner_id}, est aussi dans le "
                "lot : il suit tout seul, n'en garder qu'un)"
            )
    if refused:
        raise ValidationError(
            "Refused corrections",
            "Rien n'a été corrigé. Lignes refusées : " + " ; ".join(refused)
            + ". Retirer ces lignes du lot (ou les corriger) puis relancer.",
        )

    backup = None
    if database.DB_PATH is not None and database.DB_PATH.exists():
        backup = create_backup(database.DB_PATH, database.BACKUPS_DIR).name
    results = []
    for transaction, new_amount in planned:
        previous_amount = transaction.amount
        transaction.amount = new_amount
        session.add(transaction)
        linked_id = None
        if transaction.is_transfer and transaction.linked_transaction_id:
            partner = session.get(Transaction, transaction.linked_transaction_id)
            if partner is not None:
                partner.amount = -new_amount
                session.add(partner)
                linked_id = partner.id
        results.append(
            {
                "id": transaction.id,
                "date": transaction.date.isoformat(),
                "payee": transaction.payee,
                "previous_amount": previous_amount,
                "amount": new_amount,
                "linked_transaction_id": linked_id,
            }
        )
    session.commit()
    return {"corrected": len(results), "corrections": results, "backup": backup}


def delete_transactions(session: Session, transaction_ids: list[int]) -> dict:
    """Delete several transactions at once after a backup of the database (MCP tool).

    All or nothing: an unknown id refuses the whole call before anything is written. The
    backup is taken only once every id is known, as import_commit does before writing.
    Returns {deleted, deleted_ids, unlinked_transfers, backup} (backup = file name or None
    when the database file does not exist, as in some tests).
    """
    from backend import database
    from backend.services.backup import create_backup

    transactions = session.exec(
        select(Transaction).where(Transaction.id.in_(transaction_ids))
    ).all()
    missing = sorted(set(transaction_ids) - {transaction.id for transaction in transactions})
    if missing:
        listed = ", ".join(str(transaction_id) for transaction_id in missing)
        raise NotFoundError(
            "Transaction not found", f"Opération introuvable (id {listed}) : rien n'a été supprimé."
        )
    deleted_ids = sorted(transaction.id for transaction in transactions)
    backup = None
    if database.DB_PATH is not None and database.DB_PATH.exists():
        backup = create_backup(database.DB_PATH, database.BACKUPS_DIR).name
    summary = delete_transaction_rows(session, list(transactions))
    session.commit()
    return {
        "deleted": summary["deleted"],
        "deleted_ids": deleted_ids,
        "unlinked_transfers": summary["unlinked_transfers"],
        "backup": backup,
    }


def list_splits(session: Session, transaction_id: int) -> list[TransactionSplit]:
    """Split parts of a transaction (empty when it is not split); NotFoundError for an unknown id."""
    _get_transaction(session, transaction_id)
    return list(
        session.exec(
            select(TransactionSplit).where(TransactionSplit.transaction_id == transaction_id)
        ).all()
    )


def set_splits(
    session: Session, transaction_id: int, payload: TransactionSplitsUpdate
) -> list[TransactionSplit]:
    """Replace the splits of a transaction; the parts must add up to its amount.

    An empty list removes the split (the operation keeps the category it had), which is the
    only way to change the amount of a split operation afterwards.

    A transfer (pending or linked) cannot be split, as transfer_matcher.assign_transfer
    refuses to turn a split transaction into a transfer: the two states exclude each other.
    Every part needs an existing category (ValidationError otherwise): an unchecked id, such
    as the 0 found on the rebuilt base, left a part pointing at nothing.

    Parts that really change mark the operation "manual", so that undoing its import counts it
    as modified (C-005); saving the same parts again leaves it as it was.
    """
    transaction = _get_transaction(session, transaction_id)
    if transaction.is_transfer and payload.splits:
        message = "Un virement ne peut pas être ventilé : choisir d'abord une catégorie"
        raise ValidationError(message, message)

    category_ids = {split.category_id for split in payload.splits}
    known = set(session.exec(select(Category.id).where(Category.id.in_(category_ids))).all()) if category_ids else set()
    unknown = sorted(category_ids - known)
    if unknown:
        message = f"Catégorie inconnue dans la ventilation (id {', '.join(str(i) for i in unknown)})"
        raise ValidationError(message, message)

    total = sum(split.amount for split in payload.splits)
    if payload.splits and round(total - transaction.amount, 2) != 0:
        message = (
            f"La somme des parts ({total:.2f}) doit égaler le montant de la transaction "
            f"({transaction.amount:.2f})"
        )
        raise ValidationError(message, message)

    existing = session.exec(
        select(TransactionSplit).where(TransactionSplit.transaction_id == transaction_id)
    ).all()
    def signature(parts) -> list:
        """The parts as a comparable list, whatever their order."""
        return sorted((part.category_id or 0, round(part.amount, 2), part.memo or "") for part in parts)

    if signature(existing) != signature(payload.splits):
        transaction.category_source = "manual"
    for split in existing:
        session.delete(split)

    new_splits = [
        TransactionSplit(
            transaction_id=transaction_id,
            category_id=split.category_id,
            amount=split.amount,
            memo=split.memo,
        )
        for split in payload.splits
    ]
    for split in new_splits:
        session.add(split)

    transaction.is_split = len(new_splits) > 0
    session.add(transaction)
    if transaction.is_split:
        discard_pending(session, transaction_id)
    session.commit()
    for split in new_splits:
        session.refresh(split)
    return new_splits


def describe_splits(session: Session, transaction_id: int) -> dict:
    """An operation with its split parts, for Claude (MCP tool get_transaction_splits).

    Each part carries its category path so Claude can show the user what it would change.
    The parts list is empty when the operation is not split. NotFoundError for an unknown id.
    """
    transaction = _get_transaction(session, transaction_id)
    categories = {category.id: category for category in session.exec(select(Category)).all()}
    parts = []
    for split in list_splits(session, transaction_id):
        category = categories.get(split.category_id) if split.category_id else None
        parts.append(
            {
                "id": split.id,
                "category_id": split.category_id,
                "category_path": category_path(category, categories) if category else None,
                "amount": split.amount,
                "memo": split.memo,
            }
        )
    return {
        "id": transaction.id,
        "date": transaction.date.isoformat(),
        "amount": transaction.amount,
        "payee": transaction.payee,
        "memo": transaction.memo,
        "is_transfer": transaction.is_transfer,
        "is_split": transaction.is_split,
        "splits": parts,
    }


def correct_splits(session: Session, transaction_id: int, parts: list[TransactionSplitCreate]) -> dict:
    """Replace the split parts of an operation after a backup (MCP tool update_transaction_splits).

    Everything is checked before the backup, so a refused call writes nothing and leaves no
    useless copy: unknown operation, transfer, fewer than two parts, unknown or archived
    category, null part, parts not adding up to the amount. Two parts at least: a single part
    would be an ordinary category (update_transaction) and an empty list would remove the
    split, which stays a choice made in the application. The archived check is the one
    set_category_and_memo makes for update_transaction; the REST route does not make it.
    The parts are then written by set_splits, as the application's split window does.
    Returns the operation as describe_splits gives it, plus previous_splits and backup.
    """
    from backend import database
    from backend.services.backup import create_backup

    transaction = _get_transaction(session, transaction_id)
    if transaction.is_transfer:
        raise ValidationError(
            "A transfer cannot be split",
            "Un virement ne peut pas être ventilé : lui donner d'abord une catégorie.",
        )
    if len(parts) < 2:
        raise ValidationError(
            "At least two parts",
            "Une ventilation compte au moins deux parts. Pour une seule catégorie, utiliser "
            "update_transaction ; pour retirer une ventilation, passer par l'application.",
        )
    if any(round(part.amount, 2) == 0 for part in parts):
        raise ValidationError("Null part", "Une part de ventilation ne peut pas être nulle.")
    for category_id in sorted({part.category_id for part in parts}):
        category = session.get(Category, category_id)
        if category is None:
            raise NotFoundError("Category not found", f"Catégorie introuvable (id {category_id}).")
        if category.is_archived:
            raise ValidationError(
                "Archived category", f"La catégorie {category.name} est archivée."
            )
    total = round(sum(part.amount for part in parts), 2)
    if round(total - transaction.amount, 2) != 0:
        raise ValidationError(
            "Parts do not add up",
            f"La somme des parts ({total:.2f}) doit égaler le montant de l'opération "
            f"({transaction.amount:.2f}) : rien n'a été modifié.",
        )

    previous = describe_splits(session, transaction_id)["splits"]
    backup = None
    if database.DB_PATH is not None and database.DB_PATH.exists():
        backup = create_backup(database.DB_PATH, database.BACKUPS_DIR).name
    set_splits(
        session,
        transaction_id,
        TransactionSplitsUpdate(
            splits=[
                TransactionSplitCreate(
                    category_id=part.category_id, amount=round(part.amount, 2), memo=part.memo
                )
                for part in parts
            ]
        ),
    )
    result = describe_splits(session, transaction_id)
    result["previous_splits"] = previous
    result["backup"] = backup
    return result


def _apply_sort(statement, sort: SortKey, order: SortOrder):
    """Add the ORDER BY of a transaction list: the chosen key, then newest first as tie-breaker."""
    newest_first = (Transaction.date.desc(), Transaction.id.desc())
    if sort == "date":
        if order == "asc":
            return statement.order_by(Transaction.date, Transaction.id)
        return statement.order_by(*newest_first)
    if sort == "category":
        statement = statement.outerjoin(Category, Category.id == Transaction.category_id)
        key = func.lower(Category.name)
    elif sort == "payee":
        key = func.lower(Transaction.payee)
    else:
        key = Transaction.amount
    return statement.order_by(key.asc() if order == "asc" else key.desc(), *newest_first)


def list_account_transactions(
    session: Session,
    account_id: int,
    category_id: int | None = None,
    q: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int | None = None,
    offset: int = 0,
    uncategorized_only: bool = False,
    sort: SortKey = "date",
    order: SortOrder = "desc",
    import_batch_id: int | None = None,
    flagged_only: bool = False,
    pending_only: bool = False,
) -> tuple[list[Transaction], int]:
    """Transactions of one account and the total before paging.

    Sorted by `sort` (date, payee, amount or category name) in `order`; ties, and the default,
    are newest first (date then id, descending), so the page is stable. Sorting happens in SQL
    before paging, so page 2 continues page 1 in the chosen order.
    uncategorized_only keeps only uncategorized transactions (see services.uncategorized).
    import_batch_id keeps the lines written by one import (the "Voir les operations
    importees" button of the Import page). flagged_only keeps the lines marked "!",
    pending_only the transfers waiting for their other side.
    Raises NotFoundError for an unknown account.
    """
    account = session.get(Account, account_id)
    if account is None:
        raise NotFoundError("Account not found", "Compte introuvable")

    statement = select(Transaction).where(Transaction.account_id == account_id)
    if category_id is not None:
        statement = statement.where(Transaction.category_id == category_id)
    if uncategorized_only:
        statement = statement.where(*uncategorized_conditions())
    if import_batch_id is not None:
        statement = statement.where(Transaction.import_batch_id == import_batch_id)
    if flagged_only:
        statement = statement.where(Transaction.flagged.is_(True))
    if pending_only:
        statement = statement.where(*pending_transfer_conditions())
    if date_from is not None:
        statement = statement.where(Transaction.date >= date_from)
    if date_to is not None:
        statement = statement.where(Transaction.date <= date_to)
    if q:
        # SQL lower() only folds ASCII ("ÉCOLE" was never found) and LIKE reads % and _ as
        # wildcards: the same literal, accent-blind match as the cross-account search.
        needle = fold_text(q)
        session.connection().connection.dbapi_connection.create_function("fold_text", 1, fold_text)
        statement = statement.where(
            or_(
                func.instr(func.fold_text(Transaction.payee), needle) > 0,
                func.instr(func.fold_text(Transaction.memo), needle) > 0,
            )
        )
    total = session.exec(select(func.count()).select_from(statement.subquery())).one()

    statement = _apply_sort(statement, sort, order)

    if limit is not None:
        statement = statement.offset(offset).limit(limit)
    return list(session.exec(statement).all()), total

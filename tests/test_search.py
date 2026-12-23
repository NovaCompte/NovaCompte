from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.models import Account, Category, CategorySuggestion, Transaction
from backend.services.search import search_transactions


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'search.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _account(session: Session, name: str = "Courant") -> Account:
    account = Account(name=name, type="courant", opening_date=date(2026, 1, 1))
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def _category(session: Session, name: str, parent_id: int | None = None) -> Category:
    category = Category(name=name, kind="depense", parent_id=parent_id)
    session.add(category)
    session.commit()
    session.refresh(category)
    return category


def _tx(
    session: Session,
    account: Account,
    amount: float,
    payee: str = "Shop",
    memo: str | None = None,
    on: date = date(2026, 3, 1),
    category_id: int | None = None,
    raw_payee: str | None = None,
    is_split: bool = False,
) -> Transaction:
    transaction = Transaction(
        account_id=account.id,
        date=on,
        amount=amount,
        raw_payee=raw_payee if raw_payee is not None else payee,
        payee=payee,
        memo=memo,
        category_id=category_id,
        is_split=is_split,
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def test_amount_matches_sign_insensitive_with_tolerance(session):
    account = _account(session)
    expense = _tx(session, account, -21.20)
    income = _tx(session, account, 21.20)
    _tx(session, account, -21.215)
    _tx(session, account, -21.0)

    result = search_transactions(session, amount=21.20)
    assert result["total"] == 2
    assert {item["id"] for item in result["items"]} == {expense.id, income.id}

    # A negative amount argument is treated as its absolute value.
    assert search_transactions(session, amount=-21.20)["total"] == 2


def test_direction_expense_only(session):
    account = _account(session)
    expense = _tx(session, account, -21.20)
    income = _tx(session, account, 21.20)

    expenses = search_transactions(session, amount=21.20, direction="expense")
    assert [item["id"] for item in expenses["items"]] == [expense.id]
    incomes = search_transactions(session, amount=21.20, direction="income")
    assert [item["id"] for item in incomes["items"]] == [income.id]


def test_text_is_accent_and_case_insensitive(session):
    account = _account(session)
    by_payee = _tx(session, account, -3.0, payee="CAFÉ DU COIN")
    by_memo = _tx(session, account, -4.0, payee="Autre", memo="Un petit Café")
    by_raw = _tx(session, account, -5.0, payee="Autre", raw_payee="PRLV CAFE 12")
    _tx(session, account, -6.0, payee="Boulangerie", memo=None)

    result = search_transactions(session, text="cafe")
    assert {item["id"] for item in result["items"]} == {by_payee.id, by_memo.id, by_raw.id}
    assert search_transactions(session, text="CAFÉ")["total"] == 3


def test_text_percent_is_literal(session):
    account = _account(session)
    literal = _tx(session, account, -3.0, payee="Remise 50% fete")
    _tx(session, account, -4.0, payee="Remise 50 fete")

    result = search_transactions(session, text="50%")
    assert [item["id"] for item in result["items"]] == [literal.id]
    assert search_transactions(session, text="%")["total"] == 1
    assert search_transactions(session, text="_")["total"] == 0


def test_filters_combine(session):
    first = _account(session, "Courant")
    second = _account(session, "Epargne")
    food = _category(session, "Alimentation")
    other = _category(session, "Loisirs")
    hit = _tx(session, first, -10.0, on=date(2026, 3, 10), category_id=food.id)
    _tx(session, second, -10.0, on=date(2026, 3, 10), category_id=food.id)
    _tx(session, first, -10.0, on=date(2026, 2, 10), category_id=food.id)
    _tx(session, first, -10.0, on=date(2026, 4, 10), category_id=food.id)
    _tx(session, first, -10.0, on=date(2026, 3, 10), category_id=other.id)

    result = search_transactions(
        session,
        account_id=first.id,
        date_from=date(2026, 3, 1),
        date_to=date(2026, 3, 31),
        category_id=food.id,
    )
    assert result["total"] == 1
    assert result["items"][0]["id"] == hit.id


def test_uncategorized_only(session):
    account = _account(session)
    food = _category(session, "Alimentation")
    bare = _tx(session, account, -1.0)
    _tx(session, account, -2.0, category_id=food.id)
    _tx(session, account, -3.0, is_split=True)

    result = search_transactions(session, uncategorized_only=True)
    assert [item["id"] for item in result["items"]] == [bare.id]


def test_no_criteria_returns_latest_50_with_total(session):
    account = _account(session)
    for index in range(60):
        _tx(session, account, -1.0 - index, on=date(2026, 1, 1).replace(day=1 + index % 28))

    result = search_transactions(session)
    assert result["total"] == 60
    assert len(result["items"]) == 50
    keys = [(item["date"], item["id"]) for item in result["items"]]
    assert keys == sorted(keys, reverse=True)


def test_limit_is_clamped(session):
    account = _account(session)
    for index in range(3):
        _tx(session, account, -1.0 - index)

    assert len(search_transactions(session, limit=0)["items"]) == 1
    assert len(search_transactions(session, limit=-5)["items"]) == 1
    assert len(search_transactions(session, limit=1000)["items"]) == 3


def test_item_shape_contains_pending_suggestion_and_category_path(session):
    account = _account(session, "Courant")
    parent = _category(session, "Alimentation")
    child = _category(session, "Restaurant", parent_id=parent.id)
    transaction = _tx(
        session, account, -21.20, payee="Le Bistrot", memo="midi", category_id=child.id
    )
    suggested = _tx(session, account, -8.0, payee="Inconnu", on=date(2026, 2, 1))
    suggestion = CategorySuggestion(
        transaction_id=suggested.id, category_id=child.id, reason="Meme commercant"
    )
    session.add(suggestion)
    # A decided suggestion must not be reported as pending.
    session.add(
        CategorySuggestion(
            transaction_id=transaction.id, category_id=parent.id, status="rejected"
        )
    )
    session.commit()
    session.refresh(suggestion)

    result = search_transactions(session)
    by_id = {item["id"]: item for item in result["items"]}

    assert by_id[transaction.id] == {
        "id": transaction.id,
        "date": "2026-03-01",
        "amount": -21.20,
        "account_id": account.id,
        "account_name": "Courant",
        "payee": "Le Bistrot",
        "memo": "midi",
        "category_path": "Alimentation > Restaurant",
        "is_transfer": False,
        "is_split": False,
        "flagged": False,
        "flag_note": None,
        "pending_suggestion": None,
        "transfer_account_id": None,
        "transfer_state": "none",
    }
    assert by_id[suggested.id]["category_path"] is None
    assert by_id[suggested.id]["pending_suggestion"] == {
        "id": suggestion.id,
        "category_path": "Alimentation > Restaurant",
        "reason": "Meme commercant",
    }


def test_uncategorized_only_excludes_transfers(session):
    account = _account(session)
    plain = _tx(session, account, -10.0, payee="Plain")
    waiting = _tx(session, account, -20.0, payee="Waiting")
    waiting.is_transfer = True
    session.add(waiting)
    session.commit()

    result = search_transactions(session, uncategorized_only=True)

    assert [item["id"] for item in result["items"]] == [plain.id]

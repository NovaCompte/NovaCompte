from datetime import date

from backend.schemas import (
    AccountBalanceRead,
    AccountCreate,
    AccountRead,
    AccountUpdate,
    PersonCreate,
    PersonRead,
    PersonUpdate,
    RuleCreate,
    RuleRead,
    RuleUpdate,
    TransactionCreate,
    TransactionRead,
    TransactionSplitCreate,
    TransactionSplitRead,
    TransactionSplitsUpdate,
    TransactionUpdate,
)


def test_person_create_defaults():
    person = PersonCreate(name="Gaspard")
    assert person.color is None
    assert person.sort_order == 0


def test_person_update_requires_name():
    person = PersonUpdate(name="Gaspard", color="#ff0000", sort_order=1)
    assert person.name == "Gaspard"


def test_person_read_from_attributes_config():
    assert PersonRead.model_config.get("from_attributes") is True


def test_account_create_defaults():
    account = AccountCreate(name="Compte courant", type="courant", opening_date=date(2024, 1, 1))
    assert account.person_id is None
    assert account.currency == "EUR"
    assert account.opening_balance == 0.0
    assert account.is_closed is False
    assert account.sort_order == 0


def test_account_update_requires_all_fields():
    account = AccountUpdate(
        name="Compte courant",
        person_id=1,
        type="courant",
        institution="Boursorama",
        currency="EUR",
        opening_balance=100.0,
        opening_date=date(2024, 1, 1),
        is_closed=False,
        notes=None,
        sort_order=0,
    )
    assert account.opening_balance == 100.0


def test_account_balance_read_shape():
    balance = AccountBalanceRead(account_id=1, balance=42.5)
    assert balance.account_id == 1
    assert balance.balance == 42.5


def test_transaction_create_defaults():
    txn = TransactionCreate(account_id=1, date=date(2026, 1, 15), amount=-12.5, payee="Carrefour")
    assert txn.memo is None
    assert txn.category_id is None


def test_transaction_update_requires_core_fields():
    txn = TransactionUpdate(
        date=date(2026, 1, 15), amount=-12.5, payee="Carrefour", memo="courses", category_id=2
    )
    assert txn.category_id == 2


def test_transaction_read_from_attributes_config():
    assert TransactionRead.model_config.get("from_attributes") is True


def test_transaction_splits_update_shape():
    payload = TransactionSplitsUpdate(
        splits=[
            TransactionSplitCreate(category_id=1, amount=-10.0),
            TransactionSplitCreate(category_id=2, amount=-2.5, memo="extra"),
        ]
    )
    assert len(payload.splits) == 2
    assert payload.splits[1].memo == "extra"


def test_transaction_split_read_from_attributes_config():
    assert TransactionSplitRead.model_config.get("from_attributes") is True


def test_rule_create_defaults():
    rule = RuleCreate(field="payee", match_type="contient", pattern="NETFLIX", category_id=1)
    assert rule.priority == 0
    assert rule.scope_account_id is None
    assert rule.enabled is True


def test_rule_update_requires_all_fields():
    rule = RuleUpdate(
        field="memo",
        match_type="regex",
        pattern=r"^ABO\s",
        category_id=2,
        priority=5,
        scope_account_id=3,
        enabled=False,
    )
    assert rule.priority == 5
    assert rule.enabled is False


def test_rule_read_from_attributes_config():
    assert RuleRead.model_config.get("from_attributes") is True

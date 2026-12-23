from datetime import date

import pytest
from pydantic import ValidationError as PydanticValidationError
from sqlmodel import Session, SQLModel, create_engine, select

from backend.models import Account, Category, CategorySuggestion, Transaction
from backend.schemas import RuleCondition, RuleCreate, RuleUpdate
from backend.services import rules_service
from backend.services.errors import ConflictError, NotFoundError, ValidationError


@pytest.fixture
def session(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'svc.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture
def category_id(session: Session) -> int:
    category = Category(name="Assurance", kind="depense")
    session.add(category)
    session.commit()
    session.refresh(category)
    return category.id


def _data(category_id: int, **overrides) -> dict:
    data = {
        "field": "payee",
        "match_type": "contient",
        "pattern": "AXA",
        "category_id": category_id,
    }
    data.update(overrides)
    return data


def test_create_rule_defaults_active_user(session: Session, category_id: int):
    rule = rules_service.create_rule(session, RuleCreate(**_data(category_id)))

    assert rule.status == "active"
    assert rule.enabled is True
    assert rule.source == "user"
    assert rule.direction == "any"
    assert rule.created_at is not None
    assert rules_service.rule_read(rule)["extra_conditions"] == []


def test_status_and_enabled_stay_in_sync(session: Session, category_id: int):
    disabled = rules_service.create_rule(session, RuleCreate(**_data(category_id, enabled=False)))
    assert (disabled.status, disabled.enabled) == ("disabled", False)

    proposed = rules_service.create_rule(
        session, RuleCreate(**_data(category_id, status="proposed")), source="claude"
    )
    assert (proposed.status, proposed.enabled, proposed.source) == ("proposed", False, "claude")

    activated = rules_service.set_status(session, proposed.id, "active")
    assert (activated.status, activated.enabled) == ("active", True)

    updated = rules_service.update_rule(
        session, activated.id, RuleUpdate(**_data(category_id, enabled=False))
    )
    assert (updated.status, updated.enabled) == ("disabled", False)

    updated = rules_service.update_rule(
        session, updated.id, RuleUpdate(**_data(category_id, status="active", enabled=False))
    )
    assert (updated.status, updated.enabled) == ("active", True)


def test_invalid_regex_rejected_422(session: Session, category_id: int):
    with pytest.raises(ValidationError) as excinfo:
        rules_service.create_rule(
            session, RuleCreate(**_data(category_id, match_type="regex", pattern="(unclosed"))
        )
    assert excinfo.value.status_code == 422

    with pytest.raises(ValidationError):
        rules_service.create_rule(
            session,
            RuleCreate(
                **_data(
                    category_id,
                    extra_conditions=[{"field": "memo", "match_type": "regex", "pattern": "["}],
                )
            ),
        )
    assert rules_service.list_rules(session) == []


def test_amount_bounds_order_rejected(session: Session, category_id: int):
    with pytest.raises(ValidationError):
        rules_service.create_rule(
            session, RuleCreate(**_data(category_id, amount_min=50, amount_max=10))
        )
    with pytest.raises(ValidationError):
        rules_service.create_rule(session, RuleCreate(**_data(category_id, amount_min=-1)))

    rule = rules_service.create_rule(
        session, RuleCreate(**_data(category_id, amount_min=10, amount_max=10))
    )
    assert (rule.amount_min, rule.amount_max) == (10, 10)


def test_extra_conditions_roundtrip(session: Session, category_id: int):
    rule = rules_service.create_rule(
        session,
        RuleCreate(
            **_data(
                category_id,
                extra_conditions=[
                    {"field": "memo", "match_type": "commence", "pattern": "PRLV"},
                    {"field": "raw_payee", "match_type": "exact", "pattern": "AXA FRANCE"},
                ],
                direction="expense",
                name="Assurance auto",
                note="vu dans le releve",
            )
        ),
    )
    session.expire_all()

    read = rules_service.rule_read(rules_service.list_rules(session)[0])
    assert read["extra_conditions"] == [
        {"field": "memo", "match_type": "commence", "pattern": "PRLV"},
        {"field": "raw_payee", "match_type": "exact", "pattern": "AXA FRANCE"},
    ]
    assert read["direction"] == "expense"
    assert read["name"] == "Assurance auto"
    assert read["id"] == rule.id

    updated = rules_service.update_rule(session, rule.id, RuleUpdate(**_data(category_id)))
    assert rules_service.rule_read(updated)["extra_conditions"] == []


def test_unknown_category_404(session: Session, category_id: int):
    with pytest.raises(NotFoundError) as excinfo:
        rules_service.create_rule(session, RuleCreate(**_data(9999)))
    assert excinfo.value.message == "Category not found"

    with pytest.raises(NotFoundError) as excinfo:
        rules_service.create_rule(session, RuleCreate(**_data(category_id, scope_account_id=9999)))
    assert excinfo.value.message == "Account not found"

    with pytest.raises(NotFoundError) as excinfo:
        rules_service.update_rule(session, 9999, RuleUpdate(**_data(category_id)))
    assert excinfo.value.message == "Rule not found"

    with pytest.raises(NotFoundError):
        rules_service.delete_rule(session, 9999)
    with pytest.raises(NotFoundError):
        rules_service.set_status(session, 9999, "active")


def test_scope_account_accepted(session: Session, category_id: int):
    account = Account(name="Courant", type="courant", opening_date=date(2024, 1, 1))
    session.add(account)
    session.commit()

    rule = rules_service.create_rule(
        session, RuleCreate(**_data(category_id, scope_account_id=account.id))
    )

    assert rule.scope_account_id == account.id


def test_condition_pattern_must_not_be_blank():
    with pytest.raises(PydanticValidationError):
        RuleCondition(field="payee", match_type="contient", pattern="   ")


# ---------------------------------------------------------------------------
# Preview, apply, audit
# ---------------------------------------------------------------------------


def _account(session: Session, name: str = "Courant") -> Account:
    account = Account(name=name, type="courant", opening_date=date(2024, 1, 1))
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
    account_id: int,
    payee: str,
    day: int = 1,
    amount: float = -10.0,
    category_id: int | None = None,
    memo: str | None = None,
    **flags,
) -> Transaction:
    transaction = Transaction(
        account_id=account_id,
        date=date(2025, 1, day),
        amount=amount,
        raw_payee=payee,
        payee=payee,
        normalized_payee=payee.upper(),
        memo=memo,
        category_id=category_id,
        **flags,
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def _draft(category_id: int, pattern: str = "AXA", **overrides) -> RuleCreate:
    return RuleCreate(**_data(category_id, pattern=pattern, **overrides))


def test_preview_counts_and_samples(session: Session):
    account = _account(session)
    assurance = _category(session, "Assurance")
    autre = _category(session, "Autre")
    t1 = _tx(session, account.id, "AXA FRANCE", day=1)
    t2 = _tx(session, account.id, "AXA FRANCE", day=2, category_id=autre.id)
    t3 = _tx(session, account.id, "AXA FRANCE", day=3, category_id=assurance.id)
    t4 = _tx(session, account.id, "AXA FRANCE", day=4)
    _tx(session, account.id, "AXA FRANCE", day=5, is_split=True)
    _tx(session, account.id, "AXA FRANCE", day=6, is_transfer=True)
    _tx(session, account.id, "BOULANGER", day=7)

    result = rules_service.preview_rule(session, _draft(assurance.id), sample_size=3)

    assert result["match_count"] == 4
    assert result["uncategorized_count"] == 2
    assert result["would_change_count"] == 1
    assert [s["transaction_id"] for s in result["samples"]] == [t4.id, t3.id, t2.id]
    assert result["samples"][0] == {
        "transaction_id": t4.id,
        "date": "2025-01-04",
        "account_name": "Courant",
        "payee": "AXA FRANCE",
        "memo": None,
        "amount": -10.0,
        "current_category_path": None,
    }
    assert result["samples"][2]["current_category_path"] == "Autre"
    assert t1.id not in [s["transaction_id"] for s in result["samples"]]
    assert rules_service.list_rules(session) == []


def test_preview_rejects_invalid_regex(session: Session, category_id: int):
    with pytest.raises(ValidationError):
        rules_service.preview_rule(
            session, _draft(category_id, pattern="(unclosed", match_type="regex")
        )


def test_apply_uncategorized_only_by_default(session: Session):
    account = _account(session)
    assurance = _category(session, "Assurance")
    autre = _category(session, "Autre")
    free = _tx(session, account.id, "AXA FRANCE", day=1)
    manual = _tx(session, account.id, "AXA FRANCE", day=2, category_id=autre.id)
    rule = rules_service.create_rule(session, _draft(assurance.id))

    assert rules_service.apply_rule(session, rule.id) == {"updated": 1}

    session.expire_all()
    assert session.get(Transaction, free.id).category_id == assurance.id
    assert session.get(Transaction, manual.id).category_id == autre.id


def test_apply_include_categorized_overwrites_manual(session: Session):
    account = _account(session)
    assurance = _category(session, "Assurance")
    autre = _category(session, "Autre")
    free = _tx(session, account.id, "AXA FRANCE", day=1)
    manual = _tx(session, account.id, "AXA FRANCE", day=2, category_id=autre.id)
    same = _tx(session, account.id, "AXA FRANCE", day=3, category_id=assurance.id)
    rule = rules_service.create_rule(session, _draft(assurance.id))

    assert rules_service.apply_rule(session, rule.id, include_categorized=True) == {"updated": 2}

    session.expire_all()
    assert session.get(Transaction, free.id).category_id == assurance.id
    assert session.get(Transaction, manual.id).category_id == assurance.id
    assert session.get(Transaction, same.id).category_id == assurance.id


def test_apply_skips_split_and_transfer(session: Session):
    account = _account(session)
    assurance = _category(session, "Assurance")
    split = _tx(session, account.id, "AXA FRANCE", day=1, is_split=True)
    transfer = _tx(session, account.id, "AXA FRANCE", day=2, is_transfer=True)
    rule = rules_service.create_rule(session, _draft(assurance.id))

    assert rules_service.apply_rule(session, rule.id, include_categorized=True) == {"updated": 0}

    session.expire_all()
    assert session.get(Transaction, split.id).category_id is None
    assert session.get(Transaction, transfer.id).category_id is None


def test_apply_discards_pending_suggestions(session: Session):
    account = _account(session)
    assurance = _category(session, "Assurance")
    autre = _category(session, "Autre")
    target = _tx(session, account.id, "AXA FRANCE", day=1)
    other = _tx(session, account.id, "BOULANGER", day=2)
    for transaction in (target, other):
        session.add(CategorySuggestion(transaction_id=transaction.id, category_id=autre.id))
    session.commit()
    rule = rules_service.create_rule(session, _draft(assurance.id))

    rules_service.apply_rule(session, rule.id)

    session.expire_all()
    statuses = {
        s.transaction_id: s.status for s in session.exec(select(CategorySuggestion)).all()
    }
    assert statuses == {target.id: "rejected", other.id: "pending"}


def test_apply_inactive_rule_409(session: Session, category_id: int):
    rule = rules_service.create_rule(session, _draft(category_id, status="proposed"))

    with pytest.raises(ConflictError) as excinfo:
        rules_service.apply_rule(session, rule.id)
    assert excinfo.value.status_code == 409
    assert excinfo.value.message == "Rule is not active"

    with pytest.raises(NotFoundError):
        rules_service.apply_rule(session, 9999)


def test_match_counts_per_rule(session: Session):
    account = _account(session)
    assurance = _category(session, "Assurance")
    autre = _category(session, "Autre")
    _tx(session, account.id, "AXA FRANCE", day=1)
    _tx(session, account.id, "AXA FRANCE", day=2, category_id=autre.id)
    _tx(session, account.id, "AXA FRANCE", day=3, is_split=True)
    _tx(session, account.id, "BOULANGER", day=4)
    axa = rules_service.create_rule(session, _draft(assurance.id))
    disabled = rules_service.create_rule(session, _draft(autre.id, "BOUL", enabled=False))
    none = rules_service.create_rule(session, _draft(autre.id, "ZZZ"))

    assert rules_service.rule_match_counts(session) == {axa.id: 2, disabled.id: 1, none.id: 0}


def test_conflicts_lists_both_rules_and_winner(session: Session):
    account = _account(session)
    parent = _category(session, "Assurances")
    assurance = _category(session, "Auto", parent_id=parent.id)
    autre = _category(session, "Autre")
    conflict = _tx(session, account.id, "AXA FRANCE", day=2)
    _tx(session, account.id, "AXA FRANCE", day=1, memo="x")
    _tx(session, account.id, "BOULANGER", day=3)
    low = rules_service.create_rule(session, _draft(autre.id, "AXA"))
    high = rules_service.create_rule(session, _draft(assurance.id, "FRANCE", priority=5))
    same_category = rules_service.create_rule(session, _draft(autre.id, "BOULANGER"))
    rules_service.create_rule(session, _draft(autre.id, "BOUL"))
    rules_service.create_rule(session, _draft(assurance.id, "AXA", enabled=False))

    result = rules_service.rule_conflicts(session)

    assert len(result) == 2
    first = result[0]
    assert first["transaction_id"] == conflict.id
    assert first["date"] == "2025-01-02"
    assert first["payee"] == "AXA FRANCE"
    assert first["amount"] == -10.0
    assert first["winner_rule_id"] == high.id
    assert sorted(first["rules"], key=lambda r: r["id"]) == [
        {"id": low.id, "category_path": "Autre"},
        {"id": high.id, "category_path": "Assurances > Auto"},
    ]
    assert same_category.id not in [r["id"] for entry in result for r in entry["rules"]]
    assert len(rules_service.rule_conflicts(session, limit=1)) == 1


def test_draft_pattern_drops_digit_words(session: Session):
    account = _account(session)
    category = _category(session, "Courses")
    transaction = _tx(
        session, account.id, "CARREFOUR MARKET 1234 PARIS15", category_id=category.id
    )
    only_digits = _tx(session, account.id, "123 456")

    assert rules_service.draft_from_transaction(session, transaction.id) == {
        "field": "payee",
        "match_type": "contient",
        "pattern": "CARREFOUR MARKET",
        "category_id": category.id,
        "scope_account_id": None,
    }
    draft = rules_service.draft_from_transaction(session, only_digits.id)
    assert draft["pattern"] == "123 456"
    assert draft["category_id"] is None

    fallback = _tx(session, account.id, "prlv sepa edf paris 12")
    fallback.normalized_payee = None
    session.add(fallback)
    session.commit()
    assert rules_service.draft_from_transaction(session, fallback.id)["pattern"] == "EDF PARIS"

    with pytest.raises(NotFoundError):
        rules_service.draft_from_transaction(session, 9999)


def test_unrecognized_payees_grouped(session: Session):
    account = _account(session)
    category = _category(session, "Courses")
    _tx(session, account.id, "LIDL", day=1, amount=-10.25)
    last_lidl = _tx(session, account.id, "LIDL", day=5, amount=-20.0)
    _tx(session, account.id, "ZARA", day=2, amount=-5.0)
    zara_last = _tx(session, account.id, "ZARA", day=9, amount=-5.0)
    _tx(session, account.id, "ALDI", day=3, amount=-1.0)
    _tx(session, account.id, "LIDL", day=4, category_id=category.id)
    _tx(session, account.id, "LIDL", day=6, is_split=True)
    _tx(session, account.id, "LIDL", day=7, is_transfer=True)

    result = rules_service.unrecognized_payees(session)

    assert [row["normalized_payee"] for row in result] == ["LIDL", "ZARA", "ALDI"]
    assert result[0] == {
        "normalized_payee": "LIDL",
        "count": 2,
        "total": -30.25,
        "last_date": "2025-01-05",
        "sample_transaction_id": last_lidl.id,
    }
    assert result[1]["sample_transaction_id"] == zara_last.id
    assert len(rules_service.unrecognized_payees(session, limit=2)) == 2


def _proposal(category_id: int, **overrides) -> RuleCreate:
    return RuleCreate(**_data(category_id, **overrides))


def test_propose_rule_duplicate_swaps_main_and_extra_condition(
    session: Session, category_id: int
):
    first = rules_service.propose_rule(
        session,
        _proposal(
            category_id,
            extra_conditions=[RuleCondition(field="memo", match_type="contient", pattern="ABO")],
        ),
        "raison",
    )

    with pytest.raises(ConflictError) as raised:
        rules_service.propose_rule(
            session,
            _proposal(
                category_id,
                field="memo",
                pattern="abo",
                extra_conditions=[
                    RuleCondition(field="payee", match_type="contient", pattern="axa")
                ],
            ),
            "raison",
        )

    assert raised.value.message_fr == f"Une règle identique existe déjà (id {first.id})."


def test_propose_rule_duplicate_regex_pattern_is_case_sensitive(
    session: Session, category_id: int
):
    rules_service.propose_rule(
        session, _proposal(category_id, match_type="regex", pattern=r"\d+"), "raison"
    )

    other = rules_service.propose_rule(
        session, _proposal(category_id, match_type="regex", pattern=r"\D+"), "raison"
    )
    assert other.pattern == r"\D+"
    with pytest.raises(ConflictError):
        rules_service.propose_rule(
            session, _proposal(category_id, match_type="regex", pattern=r"\d+"), "raison"
        )


def test_propose_rule_blank_pattern_refused(session: Session, category_id: int):
    with pytest.raises(ValidationError) as raised:
        rules_service.propose_rule(session, _proposal(category_id, pattern="   "), "raison")

    assert raised.value.message_fr == "Le motif ne peut pas être vide."
    assert rules_service.list_rules(session) == []


@pytest.mark.parametrize("pattern", [r"^([A-Z ]+)+!", r"(a*)*b", r"(\w+)+$", "A" * 201])
def test_complex_or_long_regex_rejected_422(session: Session, category_id: int, pattern: str):
    with pytest.raises(ValidationError) as excinfo:
        rules_service.create_rule(
            session, RuleCreate(**_data(category_id, match_type="regex", pattern=pattern))
        )
    assert excinfo.value.status_code == 422
    expected = (
        ("Regex pattern is too long", "Motif regex trop long (200 caractères maximum).")
        if len(pattern) > 200
        else ("Regex pattern is too complex", "Motif regex trop complexe (quantificateurs imbriqués).")
    )
    assert (excinfo.value.message, excinfo.value.message_fr) == expected


def test_complex_regex_in_extra_condition_rejected_on_create_update_preview(
    session: Session, category_id: int
):
    extra = [{"field": "memo", "match_type": "regex", "pattern": r"(a*)*b"}]
    with pytest.raises(ValidationError):
        rules_service.create_rule(session, RuleCreate(**_data(category_id, extra_conditions=extra)))
    rule = rules_service.create_rule(session, RuleCreate(**_data(category_id)))
    with pytest.raises(ValidationError):
        rules_service.update_rule(
            session, rule.id, RuleUpdate(**_data(category_id, extra_conditions=extra))
        )
    with pytest.raises(ValidationError):
        rules_service.preview_rule(session, RuleCreate(**_data(category_id, extra_conditions=extra)))


@pytest.mark.parametrize("pattern", [r"^AMAZON", r"TESLA.*ABO", r"(CB|CARTE) \d+"])
def test_reasonable_regex_accepted(session: Session, category_id: int, pattern: str):
    rule = rules_service.create_rule(
        session, RuleCreate(**_data(category_id, match_type="regex", pattern=pattern))
    )
    assert rule.pattern == pattern


def _make_account(session: Session, name: str, is_closed: bool = False) -> int:
    account = Account(
        name=name, type="courant", opening_date=date(2026, 1, 1), is_closed=is_closed
    )
    session.add(account)
    session.commit()
    session.refresh(account)
    return account.id


def _transfer_data(account_id: int, **overrides) -> dict:
    data = {"field": "payee", "match_type": "contient", "pattern": "LIVRET", "transfer_account_id": account_id}
    data.update(overrides)
    return data


def test_rule_with_both_targets_rejected(session: Session, category_id: int):
    account = _make_account(session, "Livret")

    with pytest.raises(ValidationError):
        rules_service.create_rule(
            session, RuleCreate(**_transfer_data(account, category_id=category_id))
        )


def test_rule_with_no_target_rejected(session: Session):
    with pytest.raises(ValidationError):
        rules_service.create_rule(
            session, RuleCreate(field="payee", match_type="contient", pattern="LIVRET")
        )


def test_rule_transfer_account_closed_or_unknown_rejected(session: Session):
    closed = _make_account(session, "Ancien", is_closed=True)

    with pytest.raises(ValidationError):
        rules_service.create_rule(session, RuleCreate(**_transfer_data(closed)))
    with pytest.raises(NotFoundError):
        rules_service.create_rule(session, RuleCreate(**_transfer_data(999)))


def test_rule_transfer_created_and_read(session: Session):
    account = _make_account(session, "Livret")

    rule = rules_service.create_rule(session, RuleCreate(**_transfer_data(account)))

    read = rules_service.rule_read(rule)
    assert read["category_id"] is None
    assert read["transfer_account_id"] == account


def test_overview_shows_virement_label(session: Session):
    account = _make_account(session, "Livret")
    rules_service.create_rule(session, RuleCreate(**_transfer_data(account)))

    overview = rules_service.rules_overview(session)

    assert overview[0]["category_path"] == "Virement : Livret"


def test_conflict_between_category_rule_and_transfer_rule(session: Session, category_id: int):
    courant = _make_account(session, "Courant")
    livret = _make_account(session, "Livret")
    rules_service.create_rule(session, RuleCreate(**_data(category_id, pattern="LIVRET")))
    rules_service.create_rule(session, RuleCreate(**_transfer_data(livret)))
    session.add(
        Transaction(
            account_id=courant, date=date(2026, 3, 1), amount=-10.0,
            raw_payee="VIR LIVRET", payee="VIR LIVRET",
        )
    )
    session.commit()

    conflicts = rules_service.rule_conflicts(session)

    assert len(conflicts) == 1
    assert {r["category_path"] for r in conflicts[0]["rules"]} == {"Assurance", "Virement : Livret"}


def test_preview_transfer_draft_counts_uncategorized(session: Session):
    courant = _make_account(session, "Courant")
    livret = _make_account(session, "Livret")
    session.add(
        Transaction(
            account_id=courant, date=date(2026, 3, 1), amount=-10.0,
            raw_payee="VIR LIVRET", payee="VIR LIVRET",
        )
    )
    session.commit()

    preview = rules_service.preview_rule(session, RuleCreate(**_transfer_data(livret)))

    assert preview["match_count"] == 1
    assert preview["uncategorized_count"] == 1
    assert preview["would_change_count"] == 0


def _op(session: Session, account_id: int, amount: float, payee: str = "VIR LIVRET", day: int = 5, **kw) -> Transaction:
    transaction = Transaction(
        account_id=account_id, date=date(2026, 3, day), amount=amount, raw_payee=payee, payee=payee, **kw
    )
    session.add(transaction)
    session.commit()
    session.refresh(transaction)
    return transaction


def test_apply_transfer_rule_links_or_leaves_pending(session: Session):
    courant = _make_account(session, "Courant")
    livret = _make_account(session, "Livret")
    with_front = _op(session, courant, -50.0)
    opposite = _op(session, livret, 50.0, payee="Recu", day=6)
    alone = _op(session, courant, -20.0, day=10)
    rule = rules_service.create_rule(session, RuleCreate(**_transfer_data(livret)))

    result = rules_service.apply_rule(session, rule.id)

    assert result == {"updated": 2}
    session.expire_all()
    assert session.get(Transaction, with_front.id).linked_transaction_id == opposite.id
    pending = session.get(Transaction, alone.id)
    assert pending.is_transfer and pending.linked_transaction_id is None
    assert pending.transfer_target_account_id == livret


def test_apply_transfer_rule_skips_same_account_and_closed_target(session: Session):
    courant = _make_account(session, "Courant")
    livret = _make_account(session, "Livret")
    own = _op(session, livret, -50.0, day=5)
    other = _op(session, courant, -20.0, day=6)
    rule = rules_service.create_rule(session, RuleCreate(**_transfer_data(livret)))

    assert rules_service.apply_rule(session, rule.id) == {"updated": 1}  # own account skipped
    session.expire_all()
    assert session.get(Transaction, own.id).is_transfer is False

    closed_rule = rules_service.create_rule(
        session, RuleCreate(**_transfer_data(livret, pattern="VIR"))
    )
    session.get(Account, livret).is_closed = True
    session.add(session.get(Account, livret))
    session.commit()
    third = _op(session, courant, -9.0, day=12)

    assert rules_service.apply_rule(session, closed_rule.id) == {"updated": 0}
    session.expire_all()
    assert session.get(Transaction, third.id).is_transfer is False
    assert other.id != third.id


def test_apply_transfer_rule_include_categorized_clears_category(session: Session, category_id: int):
    courant = _make_account(session, "Courant")
    livret = _make_account(session, "Livret")
    categorized = _op(session, courant, -50.0, category_id=category_id, category_source="manual")
    rule = rules_service.create_rule(session, RuleCreate(**_transfer_data(livret)))

    assert rules_service.apply_rule(session, rule.id) == {"updated": 0}  # categorized: left alone
    assert rules_service.apply_rule(session, rule.id, include_categorized=True) == {"updated": 1}

    session.expire_all()
    transaction = session.get(Transaction, categorized.id)
    assert transaction.category_id is None
    assert transaction.is_transfer

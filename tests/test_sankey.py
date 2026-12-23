"""Sankey of money flows: shapes, balance of every node, savings branch and fallbacks."""

from datetime import date

import pytest

from backend.models import Transaction
from backend.schemas import PivotParams
from backend.services.errors import ValidationError
from backend.services.sankey import HUB_KEY, run_sankey
from tests.test_pivot import _account, _category, _txn, session  # noqa: F401 (fixture)

TODAY = date(2026, 6, 30)
MARCH = date(2024, 3, 10)


def _params(**kwargs) -> PivotParams:
    return PivotParams(
        period="custom", date_from=date(2024, 1, 1), date_to=date(2024, 12, 31), **kwargs
    )


def _node(result: dict, label: str) -> dict:
    matches = [node for node in result["nodes"] if node["label"] == label]
    assert len(matches) == 1, (label, [node["label"] for node in result["nodes"]])
    return matches[0]


def _labels(result: dict, column: int) -> list[str]:
    return [node["label"] for node in result["nodes"] if node["column"] == column]


def assert_balanced(result: dict) -> None:
    """Every link is positive and every node passes on exactly what it receives."""
    incoming: dict[str, float] = {}
    outgoing: dict[str, float] = {}
    for link in result["links"]:
        assert link["value"] > 0
        outgoing[link["source"]] = outgoing.get(link["source"], 0) + link["value"]
        incoming[link["target"]] = incoming.get(link["target"], 0) + link["value"]
    keys = {node["key"] for node in result["nodes"]}
    assert set(incoming) | set(outgoing) == keys
    for node in result["nodes"]:
        key = node["key"]
        if key in incoming and key in outgoing:
            assert round(incoming[key], 2) == round(outgoing[key], 2), key
        assert round(max(incoming.get(key, 0), outgoing.get(key, 0)), 2) == node["total"], key


def _household(session):
    """Salary 3000, bonus 500; housing 1200 (rent 1000, energy 200), food 600."""
    account = _account(session)
    salary = _category(session, "Salaires", kind="revenu")
    net = _category(session, "Salaire net", kind="revenu", parent_id=salary.id)
    bonus = _category(session, "Primes", kind="revenu")
    housing = _category(session, "Logement")
    rent = _category(session, "Loyer", parent_id=housing.id)
    energy = _category(session, "Energie", parent_id=housing.id)
    food = _category(session, "Courses")
    _txn(session, account.id, 3000.0, category_id=net.id, on=MARCH)
    _txn(session, account.id, 500.0, category_id=bonus.id, on=MARCH)
    _txn(session, account.id, -1000.0, category_id=rent.id, on=MARCH)
    _txn(session, account.id, -200.0, category_id=energy.id, on=MARCH)
    _txn(session, account.id, -600.0, category_id=food.id, on=MARCH)
    return account


def _savings_account(session, availability="immediate"):
    account = _account(session, "Livret")
    account.availability = availability
    session.add(account)
    session.commit()
    return account


def _transfer(session, source_id: int, target_id: int, amount: float, linked: bool = True):
    """Move `amount` from source to target; unlinked leaves only the source side, pending."""
    out = _txn(session, source_id, -amount, payee="Virement", on=MARCH)
    out.is_transfer = True
    if linked:
        into = _txn(session, target_id, amount, payee="Virement", on=MARCH)
        into.is_transfer = True
        into.linked_transaction_id = out.id
        out.linked_transaction_id = into.id
        session.add(into)
    else:
        out.transfer_target_account_id = target_id
    session.add(out)
    session.commit()


def test_expense_shape_depth_2(session):
    _household(session)
    result = run_sankey(session, _params(small_threshold_pct=0), "expense", 2, today=TODAY)

    assert _labels(result, 0) == ["Dépenses"]
    assert _labels(result, 1) == ["Logement", "Courses"]
    assert sorted(_labels(result, 2)) == ["Energie", "Loyer"]
    assert _node(result, "Dépenses")["total"] == 1800.0
    assert _node(result, "Logement")["total"] == 1200.0
    assert result["savings_mode"] is None
    assert result["start"] == "2024-01-01"
    assert_balanced(result)


def test_expense_shape_depth_1_has_no_subcategories(session):
    _household(session)
    result = run_sankey(session, _params(small_threshold_pct=0), "expense", 1, today=TODAY)
    assert {node["column"] for node in result["nodes"]} == {0, 1}
    assert len(result["links"]) == 2
    assert_balanced(result)


def test_income_shape_puts_the_hub_on_the_right(session):
    _household(session)
    result = run_sankey(session, _params(small_threshold_pct=0), "income", 2, today=TODAY)

    assert _labels(result, 0) == ["Salaire net"]
    assert _labels(result, 1) == ["Salaires", "Primes"]
    assert _labels(result, 2) == ["Revenus"]
    assert _node(result, "Revenus")["total"] == 3500.0
    assert_balanced(result)

    flat = run_sankey(session, _params(small_threshold_pct=0), "income", 1, today=TODAY)
    assert _node(flat, "Revenus")["column"] == 1


def test_flow_shape_without_savings_account_shows_the_balance(session):
    _household(session)
    result = run_sankey(session, _params(small_threshold_pct=0), "flow", 2, today=TODAY)

    assert _labels(result, 0) == ["Salaires", "Primes"]  # income stops at the category
    assert _labels(result, 1) == ["Total"]
    assert _labels(result, 2) == ["Logement", "Courses", "Solde"]
    assert max(node["column"] for node in result["nodes"]) == 3
    assert _node(result, "Total")["total"] == 3500.0
    assert _node(result, "Solde")["total"] == 1700.0
    assert result["savings_mode"] == "remainder"
    assert_balanced(result)


def test_flow_shape_with_savings_transfers(session):
    account = _household(session)
    livret = _savings_account(session)
    _transfer(session, account.id, livret.id, 900.0)
    result = run_sankey(session, _params(), "flow", 2, today=TODAY)

    assert result["savings_mode"] == "transfers"
    assert _node(result, "Épargne")["total"] == 900.0
    assert _node(result, "Reste sur les comptes")["total"] == 800.0
    assert result["unspecified_accounts"] == [{"id": account.id, "name": "Compte"}]
    assert_balanced(result)


def test_pending_transfer_with_known_target_counts_as_savings(session):
    account = _household(session)
    livret = _savings_account(session, "locked")
    _transfer(session, account.id, livret.id, 400.0, linked=False)
    result = run_sankey(session, _params(), "flow", 1, today=TODAY)
    assert _node(result, "Épargne")["total"] == 400.0
    assert_balanced(result)


def test_money_taken_back_from_savings_enters_on_the_left(session):
    account = _household(session)
    livret = _savings_account(session)
    _transfer(session, livret.id, account.id, 300.0)
    result = run_sankey(session, _params(), "flow", 1, today=TODAY)

    taken = _node(result, "Repris sur l'épargne")
    assert (taken["total"], taken["column"]) == (300.0, 0)
    assert _node(result, "Total")["total"] == 3800.0
    assert _node(result, "Reste sur les comptes")["total"] == 2000.0
    assert_balanced(result)


def test_spending_more_than_income_draws_on_the_accounts(session):
    account = _account(session)
    salary = _category(session, "Salaires", kind="revenu")
    food = _category(session, "Courses")
    _txn(session, account.id, 100.0, category_id=salary.id, on=MARCH)
    _txn(session, account.id, -250.0, category_id=food.id, on=MARCH)
    result = run_sankey(session, _params(), "flow", 2, today=TODAY)

    drawn = _node(result, "Puisé dans les réserves")
    assert (drawn["total"], drawn["column"]) == (150.0, 0)
    assert_balanced(result)


def test_transfers_between_two_savings_accounts_are_not_savings(session):
    _household(session)
    livret = _savings_account(session)
    pea = _account(session, "PEA")
    pea.availability = "invested"
    session.add(pea)
    session.commit()
    _transfer(session, livret.id, pea.id, 500.0)
    result = run_sankey(session, _params(), "flow", 1, today=TODAY)
    assert "Épargne" not in [node["label"] for node in result["nodes"]]
    assert_balanced(result)


def test_category_filter_falls_back_to_the_remainder(session):
    account = _household(session)
    livret = _savings_account(session)
    _transfer(session, account.id, livret.id, 900.0)
    food = next(node for node in run_sankey(session, _params(), "expense", 1, today=TODAY)["nodes"]
                if node["label"] == "Courses")
    food_id = int(food["key"].split(":")[-1])
    result = run_sankey(session, _params(exclude_category_ids=[food_id]), "flow", 1, today=TODAY)
    assert result["savings_mode"] == "remainder"
    assert _node(result, "Solde")["total"] == 2300.0
    assert_balanced(result)


def test_wrong_sign_category_is_omitted_and_reported(session):
    account = _account(session)
    food = _category(session, "Courses")
    health = _category(session, "Sante")
    doctor = _category(session, "Medecin", parent_id=health.id)
    refund = _category(session, "Remboursements", parent_id=health.id)
    travel = _category(session, "Voyages")
    _txn(session, account.id, -300.0, category_id=food.id, on=MARCH)
    _txn(session, account.id, -50.0, category_id=doctor.id, on=MARCH)
    _txn(session, account.id, 80.0, category_id=refund.id, on=MARCH)
    _txn(session, account.id, 120.0, category_id=travel.id, on=MARCH)
    result = run_sankey(session, _params(small_threshold_pct=0), "expense", 2, today=TODAY)

    assert _labels(result, 1) == ["Courses", "Sante"]
    assert _node(result, "Sante")["total"] == 50.0
    assert {(item["label"], item["amount"]) for item in result["omitted"]} == {
        ("Sante : Remboursements", -80.0),
        ("Voyages", -120.0),
    }
    assert_balanced(result)


def test_direct_lines_and_uncategorized(session):
    account = _account(session)
    housing = _category(session, "Logement")
    rent = _category(session, "Loyer", parent_id=housing.id)
    car = _category(session, "Voiture")
    _category(session, "Essence", parent_id=car.id)
    _txn(session, account.id, -700.0, category_id=rent.id, on=MARCH)
    _txn(session, account.id, -100.0, category_id=housing.id, on=MARCH)
    _txn(session, account.id, -60.0, category_id=car.id, on=MARCH)
    _txn(session, account.id, -40.0, on=MARCH)
    result = run_sankey(session, _params(small_threshold_pct=0), "expense", 2, today=TODAY)

    assert _labels(result, 1) == ["Logement", "Voiture", "Non catégorisé"]
    # Lines sitting only on the parent make no artificial child (Voiture is a leaf).
    assert sorted(_labels(result, 2)) == ["(directement sur Logement)", "Loyer"]
    assert_balanced(result)


def test_small_categories_and_many_children_are_folded(session):
    account = _account(session)
    big = _category(session, "Logement")
    for index in range(8):
        child = _category(session, f"Poste {index}", parent_id=big.id)
        _txn(session, account.id, -(100.0 + index), category_id=child.id, on=MARCH)
    for name in ("Cadeaux", "Presse"):
        _txn(session, account.id, -2.0, category_id=_category(session, name).id, on=MARCH)
    result = run_sankey(session, _params(small_threshold_pct=1), "expense", 2, today=TODAY)

    assert _labels(result, 1) == ["Logement", "Petite somme"]
    children = _labels(result, 2)
    assert len(children) == 6
    assert "Autres" in children
    assert _node(result, "Autres")["total"] == 100.0 + 101.0 + 102.0
    assert_balanced(result)


def test_no_data_gives_no_node(session):
    _account(session)
    result = run_sankey(session, _params(), "flow", 2, today=TODAY)
    assert result["nodes"] == []
    assert result["links"] == []


def test_transfers_never_feed_the_categories(session):
    account = _household(session)
    other = _account(session, "Autre")
    _transfer(session, account.id, other.id, 250.0)
    result = run_sankey(session, _params(exclude_transfers=False, small_threshold_pct=0), "expense", 1, today=TODAY)
    assert _node(result, "Dépenses")["total"] == 1800.0


def test_direction_must_suit_the_report(session):
    _household(session)
    with pytest.raises(ValidationError):
        run_sankey(session, _params(direction="expense"), "flow", 2, today=TODAY)
    with pytest.raises(ValidationError):
        run_sankey(session, _params(direction="income"), "expense", 2, today=TODAY)
    with pytest.raises(ValidationError):
        run_sankey(session, _params(), "expense", 3, today=TODAY)
    assert session.get(Transaction, 1) is not None


def test_transfer_to_a_tracked_savings_account_is_not_savings(session):
    # A child's savings account is followed but is not the user's money (month_status says so).
    account = _household(session)
    child = _savings_account(session)
    child.tracked_separately = True
    session.add(child)
    session.commit()
    own = _account(session, "Mon livret")
    own.availability = "immediate"
    session.add(own)
    session.commit()
    _transfer(session, account.id, child.id, 900.0)
    _transfer(session, account.id, own.id, 100.0)
    result = run_sankey(session, _params(), "flow", 1, today=TODAY)

    assert _node(result, "Épargne")["total"] == 100.0
    assert_balanced(result)

"""Safeguards of the deferred debit card: rule on a label starting with CARTE (C-327), purchases written
as incomes (C-328), refund taken for the settlement (C-329), card above zero (I-330).

The routes and statements are those of test_card_settlement_api.py; every statement is invented.
"""

from datetime import date

import pytest

from backend.models import Rule
from backend.services.card_checks import ACCEPTED_KEY
from backend.services.categorizer import MatchInput, match_counts, rule_matches
from backend.services.dedup import is_refund
from backend.services.payee_normalize import names_prefix, normalize_payee
from tests.test_card_settlement_api import (  # noqa: F401  (client and accounts are fixtures)
    DEBIT,
    PURCHASES,
    _balance,
    _import,
    _make_rule,
    _ofx,
    _operations,
    accounts,
    client,
)

CSV_HEAD = "dateOp;dateVal;label;amount;accountNum;accountLabel\n"


def _item(label: str) -> MatchInput:
    return MatchInput(account_id=1, normalized_payee=normalize_payee(label), raw_payee=label, memo=None, amount=-10.0)


def _rule(pattern: str, match_type: str = "contient", field: str = "payee", rule_id: int = 1) -> Rule:
    return Rule(id=rule_id, field=field, match_type=match_type, pattern=pattern, category_id=1)


# ---- C-327: a rule whose text starts with a payment prefix ----

@pytest.mark.parametrize(("label", "pattern", "match_type", "expected"), [
    ("CARTE DIFFEREE 1234", "CARTE DIFFEREE", "contient", True),
    ("CARTE DIFFEREE 1234", "carte différée", "contient", False),  # accents still count
    ("PRLV CARTE DIFFEREE", "CARTE DIFFEREE", "contient", True),
    ("PRLV CARTE DIFFEREE", "CARTE DIFFEREE", "commence", True),
    ("CARTE DIFFEREE 1234", "carte differee", "commence", True),
    ("CARTE DIFFEREE", "CARTE DIFFEREE", "exact", True),
    ("CARTE 12/11/26 BOULANGER CB*1234", "CARTE BOULANGER", "contient", True),
    ("VIR BOULANGER", "CARTE BOULANGER", "contient", False),
    # Payment words alone keep their meaning: an old rule must not catch every payment at once.
    ("CARTE 12/11/26 BOULANGER CB*1234", "CARTE", "contient", False),
    ("PRLV SEPA ASSUREUR", "PRLV SEPA", "contient", False),
    ("VIR SEPA DUPONT", "VIR ", "commence", False),
])
def test_a_payee_rule_reads_the_prefix_it_names(label, pattern, match_type, expected):
    rule, item = _rule(pattern, match_type), _item(label)
    assert rule_matches(rule, item) is expected
    assert match_counts([rule], [item]) == {1: int(expected)}


def test_the_prefix_is_read_in_an_extra_condition_and_never_in_a_regex():
    rule = _rule("DIFFEREE")
    rule.extra_conditions = '[{"field": "payee", "match_type": "contient", "pattern": "CARTE DIFFEREE"}]'
    assert rule_matches(rule, _item("CARTE DIFFEREE 1234"))
    assert not rule_matches(_rule("CARTE DIFFEREE", "regex"), _item("CARTE DIFFEREE 1234"))


def test_counting_mixed_rules_gives_each_its_own_count():
    items = [_item("CARTE DIFFEREE 1"), _item("PRLV CARTE DIFFEREE"), _item("CARTE 01/11 DIFFEREE"), _item("AUTRE")]
    rules = [_rule("DIFFEREE", rule_id=1), _rule("CARTE DIFFEREE", rule_id=2), _rule("CARTE DIFFEREE", "regex", rule_id=3)]
    assert match_counts(rules, items) == {1: 3, 2: 3, 3: 1}


def test_names_prefix():
    assert names_prefix("carte bleue") and names_prefix("VIR INST DUPONT")
    assert not any(names_prefix(text) for text in ("", "CARTE", "CARTE ", "VIR INST", "PRLV SEPA", "CARTERIE DUPONT"))


def test_the_rule_of_the_guide_settles_a_debit_that_starts_with_carte(client, accounts):  # noqa: F811
    _make_rule(client, accounts)
    _import(client, accounts["Carte"], _ofx(*PURCHASES, card=True))
    _import(client, accounts["Courant"], _ofx(("20261204", "-102.50", "CARTE DIFFEREE 1234", "B1")))
    assert _balance(client, accounts["Carte"]) == 0.0


# ---- C-329: the refund of a purchase is not the settlement ----

SHOES = ("20261112", "-50.00", "CARTE 11/11/26 CHAUSSURES CB*1234", "A1")
SHOES_BACK = ("20261201", "50.00", "AVOIR CARTE CHAUSSURES", "A2")
SHOES_DEBIT = ("20261204", "-50.00", "PRLV CARTE DIFFEREE", "B1")


@pytest.mark.parametrize("order", ["card first", "debit first", "refund last"])
def test_a_refund_of_the_amount_of_the_debit_is_not_the_settlement(client, accounts, order):  # noqa: F811
    _make_rule(client, accounts)
    card, debit = accounts["Carte"], (accounts["Courant"], _ofx(SHOES_DEBIT))
    steps = {
        "card first": [(card, _ofx(SHOES, SHOES_BACK, card=True)), debit],
        "debit first": [debit, (card, _ofx(SHOES, SHOES_BACK, card=True))],
        "refund last": [(card, _ofx(SHOES, card=True)), debit, (card, _ofx(SHOES_BACK, card=True))],
    }[order]
    for account_id, raw in steps:
        _import(client, account_id, raw)

    states = {item["payee"]: item["transfer_state"] for item in _operations(client, card)}
    assert states == {SHOES[2]: "none", SHOES_BACK[2]: "none", "Virement : Courant": "linked"}
    assert _balance(client, card) == 50.0


def test_the_settlement_next_to_a_refund_of_the_same_amount_is_the_one_adopted(client, accounts):  # noqa: F811
    _make_rule(client, accounts)
    _import(client, accounts["Courant"], _ofx(SHOES_DEBIT))
    _import(client, accounts["Carte"], _ofx(SHOES, SHOES_BACK, ("20261125", "50.00", "REGLEMENT", "A3"), card=True))
    linked = [item["payee"] for item in _operations(client, accounts["Carte"]) if item["transfer_state"] == "linked"]
    assert linked == ["REGLEMENT"]
    assert _balance(client, accounts["Carte"]) == 50.0


@pytest.mark.parametrize(("amount", "day", "payee", "expected"), [
    (50.0, date(2026, 12, 1), "AVOIR CHAUSSURES", True),
    (50.0, date(2026, 12, 1), "REMBOURSEMENT", False),  # some banks call the settlement so
    (50.0, date(2026, 11, 1), "AVOIR CHAUSSURES", False),  # before the purchase
    (50.0, date(2027, 5, 1), "AVOIR CHAUSSURES", False),  # too late
    (49.0, date(2026, 12, 1), "AVOIR CHAUSSURES", False),
    (-50.0, date(2026, 12, 1), "CHAUSSURES", False),
])
def test_is_refund(amount, day, payee, expected):
    assert is_refund(amount, day, payee, [(date(2026, 11, 12), -50.0, "CARTE CHAUSSURES")]) is expected


# ---- C-328: purchases written without a minus sign ----

def _analyze(client, account_id: int, name: str, raw: bytes) -> dict:  # noqa: F811
    response = client.post("/imports/analyze", data={"account_id": str(account_id)},
                           files={"file": (name, raw, "application/octet-stream")})
    assert response.status_code == 200, response.text
    return response.json()


def _csv(*rows: tuple[str, str, str]) -> bytes:
    return (CSV_HEAD + "".join(f'{day};{day};"{label}";{amount};1234;"Visa"\n' for day, label, amount in rows)).encode("latin-1")


REVERSED = _csv(("2026-11-12", "RESTAURANT", "42,50"), ("2026-11-18", "STATION", "60,00"), ("2026-11-19", "CAFE", "3,00"))


def test_reversed_signs_are_announced_then_gone_once_corrected(client, accounts):  # noqa: F811
    analysis = _analyze(client, accounts["Carte"], "carte.csv", REVERSED)
    assert "Inverser les signes" in analysis["sign_notice"]

    mapping = {**analysis["csv"]["mapping"], "invert": True}
    again = client.post(f"/imports/analysis/{analysis['token']}/columns", json=mapping)
    assert again.status_code == 200, again.text
    assert again.json()["sign_notice"] is None
    assert [line["amount"] for line in again.json()["lines"]] == [-42.5, -60.0, -3.0]


def test_the_notice_of_an_ofx_says_not_to_import_it(client, accounts):  # noqa: F811
    raw = _ofx(("20261112", "42.50", "RESTAURANT", "A1"), ("20261118", "60.00", "STATION", "A2"), card=True)
    assert "ne l'importez pas" in _analyze(client, accounts["Carte"], "carte.ofx", raw)["sign_notice"]


def test_no_sign_notice_for_an_ordinary_card_statement_nor_another_account(client, accounts):  # noqa: F811
    ordinary = _ofx(*PURCHASES, SHOES_BACK, ("20261130", "102.50", "REGLEMENT", "A3"), card=True)
    assert _analyze(client, accounts["Carte"], "carte.ofx", ordinary)["sign_notice"] is None
    one_refund = _ofx(SHOES_BACK, card=True)
    assert _analyze(client, accounts["Carte"], "carte.ofx", one_refund)["sign_notice"] is None
    assert _analyze(client, accounts["Courant"], "courant.csv", REVERSED)["sign_notice"] is None


def test_settlements_already_entered_say_nothing_about_the_signs(client, accounts):  # noqa: F811
    _make_rule(client, accounts)
    _import(client, accounts["Courant"], _ofx(DEBIT, ("20270104", "-20.00", "PRLV CARTE DIFFEREE", "B2")))
    raw = _ofx(("20261130", "102.50", "REGLEMENT", "A3"), ("20261231", "20.00", "REGLEMENT", "A4"), card=True)
    analysis = _analyze(client, accounts["Carte"], "carte.ofx", raw)
    assert analysis["summary"]["mirrors"] == 2 and analysis["sign_notice"] is None


# ---- I-330: a card above zero ----

@pytest.fixture
def past(client, accounts):  # noqa: F811
    """A debit of January 2026 settled on a card without any purchase: the opening balance was forgotten."""
    for name in accounts:
        account = next(item for item in client.get("/accounts").json() if item["id"] == accounts[name])
        response = client.put(f"/accounts/{accounts[name]}", json={**account, "opening_date": "2026-01-01"})
        assert response.status_code == 200, response.text
    _make_rule(client, accounts)
    _import(client, accounts["Courant"], _ofx(("20260105", "-300.00", "PRLV CARTE DIFFEREE", "B0")))
    return accounts


def _positive(client) -> list[dict]:  # noqa: F811
    response = client.get("/summary")
    assert response.status_code == 200, response.text
    return response.json()["positive_cards"]


def test_a_card_above_zero_after_its_settlement_is_reported_until_corrected(client, past):  # noqa: F811
    assert _positive(client) == [{"account_id": past["Carte"], "account_name": "Carte", "balance": 300.0}]

    _import(client, past["Carte"], _ofx(("20260103", "-300.00", "ACHATS", "A0"), card=True))
    assert _positive(client) == []


def test_a_card_declared_normal_is_not_reported_again(client, past):  # noqa: F811
    assert client.put(f"/settings/{ACCEPTED_KEY}", json={"value": f"abc,,{past['Carte']}"}).status_code == 200
    assert _positive(client) == []


def test_a_card_that_never_received_a_transfer_is_left_alone(client, accounts):  # noqa: F811
    client.post("/transactions", json={
        "account_id": accounts["Carte"], "date": "2026-01-05", "amount": 80.0, "payee": "TITRES RESTAURANT",
    })
    assert _positive(client) == []

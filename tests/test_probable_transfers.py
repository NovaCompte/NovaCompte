"""Probable transfers: dismissing a pair, the account names, and the Transactions view."""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from backend.database import get_db_session
from backend.main import app
from backend.models import TransferDismissal
from backend.services import transfer_matcher
from backend.services.errors import ValidationError
from backend.services.transactions_service import delete_transaction
from tests.test_transfer_matcher import _make_account, _make_transaction, session  # noqa: F401 (fixture)


def _pair(session: Session):
    courant = _make_account(session, "Courant")
    livret = _make_account(session, "Livret")
    out = _make_transaction(session, courant, amount=-100.0, payee="VIR VERS LIVRET", raw_payee="VIR VERS LIVRET", is_transfer=False, transfer_target_name=None)
    back = _make_transaction(session, livret, amount=100.0, payee="VIREMENT RECU", raw_payee="VIREMENT RECU", is_transfer=False, transfer_target_name=None)
    return out, back


def test_suggestion_carries_the_account_names(session):
    _pair(session)
    [pair] = transfer_matcher.suggest_heuristic_transfers(session)
    assert {pair["transaction_a"]["account_name"], pair["transaction_b"]["account_name"]} == {"Courant", "Livret"}


def test_dismissed_pair_is_no_longer_suggested_whatever_the_order(session):
    out, back = _pair(session)
    transfer_matcher.dismiss_transfer_pair(session, back.id, out.id)
    transfer_matcher.dismiss_transfer_pair(session, out.id, back.id)  # idempotent

    assert transfer_matcher.suggest_heuristic_transfers(session) == []
    assert len(session.exec(select(TransferDismissal)).all()) == 1


@pytest.mark.parametrize(
    "card_payee",
    ["CARTE 05/09/22 NYA*CAFES BIBAL V", "LA BISTRONOMIE CARTE 33030997 PA", "carte 16/11/23 AMZN Mktp"],
)
def test_card_payment_is_never_half_of_a_transfer(session, card_payee):
    """A card payment at a shop is not a transfer, even facing a VIR of the same amount."""
    courant = _make_account(session, "Boursorama")
    cic = _make_account(session, "CIC")
    _make_transaction(session, courant, amount=-5.0, payee=card_payee, raw_payee=card_payee, is_transfer=False, transfer_target_name=None)
    _make_transaction(session, cic, amount=5.0, payee="VIR MLLE LAMBERT ALEXANDRA", raw_payee="VIR MLLE LAMBERT ALEXANDRA", is_transfer=False, transfer_target_name=None)
    assert transfer_matcher.suggest_heuristic_transfers(session) == []


def test_word_containing_carte_does_not_exclude(session):
    """Only the word CARTE excludes: a label such as "CARTES GRISES" still pairs."""
    courant = _make_account(session, "Courant")
    livret = _make_account(session, "Livret")
    _make_transaction(session, courant, amount=-100.0, payee="VIR CARTESIEN", raw_payee="VIR CARTESIEN", is_transfer=False, transfer_target_name=None)
    _make_transaction(session, livret, amount=100.0, payee="VIREMENT RECU", raw_payee="VIREMENT RECU", is_transfer=False, transfer_target_name=None)
    assert len(transfer_matcher.suggest_heuristic_transfers(session)) == 1


def test_dismiss_refuses_the_same_operation_twice(session):
    out, _ = _pair(session)
    with pytest.raises(ValidationError):
        transfer_matcher.dismiss_transfer_pair(session, out.id, out.id)


def test_deleting_an_operation_removes_its_dismissals(session):
    out, back = _pair(session)
    transfer_matcher.dismiss_transfer_pair(session, out.id, back.id)
    delete_transaction(session, out.id)
    assert session.exec(select(TransferDismissal)).all() == []


def test_routes_list_link_and_dismiss(session):
    out, back = _pair(session)

    def override():
        yield session

    app.dependency_overrides[get_db_session] = override
    try:
        client = TestClient(app)
        assert len(client.get("/transfers/suggestions").json()) == 1
        response = client.post("/transfers/dismiss", json={"transaction_id": out.id, "other_transaction_id": back.id})
        assert response.status_code == 200 and response.json() == {"dismissed": True}
        assert client.get("/transfers/suggestions").json() == []
        assert client.post("/transfers/dismiss", json={"transaction_id": out.id, "other_transaction_id": 999}).status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_transactions_tab_has_the_probable_transfers_view():
    client = TestClient(app)
    page = client.get("/").text
    assert 'id="probable-transfers-btn"' in page and 'id="probable-transfers-view"' in page
    assert '<script src="/static/js/probable-transfers.js"></script>' in page
    assert 'data-help="guide-utilisateur#confirmer-les-virements-probables"' in page
    source = client.get("/static/js/probable-transfers.js").text
    assert "window.api.linkTransfer(from.id, to.id)" in source
    assert "window.api.dismissTransferSuggestion(from.id, to.id)" in source
    assert "window.openProbableTransfers = openProbableTransfers" in source
    assert "onClick: () => window.openProbableTransfers()" in client.get("/static/js/summary.js").text

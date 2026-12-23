"""Tests of backend.services.watchlist_service: the list of securities followed in the Bourse tab.

market_data.chart is replaced by a fake: these tests cover the list, not Yahoo.
"""

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.services import market_data, watchlist_service
from backend.services.errors import ConflictError, ValidationError


def _quote(symbol: str) -> dict:
    return {"symbol": symbol, "currency": "EUR", "price": 10.0, "change_pct": 1.5,
            "period_change_pct": 11.1, "points": [{"t": 1, "c": 9.0}, {"t": 2, "c": 10.0}]}


@pytest.fixture
def session(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'w.db'}")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        yield db


@pytest.fixture
def fake_chart(monkeypatch):
    """Replace market_data.chart; set .fail to {symbol: exception} to make a symbol fail."""
    calls = []

    def chart(symbol, period):
        calls.append((symbol, period))
        error = chart.fail.get(symbol)
        if error is not None:
            raise error
        return _quote(symbol)

    chart.fail = {}
    chart.calls = calls
    monkeypatch.setattr(market_data, "chart", chart)
    return chart


def _add(session, symbol):
    return watchlist_service.add_item(session, symbol, symbol + " name", "EQUITY", "Paris")


def test_add_item_stores_currency_and_order(session, fake_chart):
    first = _add(session, "AI.PA")
    second = _add(session, "MC.PA")
    assert (first.sort_order, second.sort_order) == (0, 1)
    assert first.currency == "EUR"
    assert fake_chart.calls[0] == ("AI.PA", "1J")


def test_add_item_normalizes_symbol(session, fake_chart):
    item = _add(session, " ai.pa ")
    assert item.symbol == "AI.PA"


def test_add_duplicate_raises_conflict(session, fake_chart):
    _add(session, "AI.PA")
    with pytest.raises(ConflictError):
        _add(session, "ai.pa")
    assert len(watchlist_service.list_items(session)) == 1


def test_add_unknown_symbol_raises_validation(session, fake_chart):
    fake_chart.fail["ZZZZ"] = market_data.UnknownSymbol("ZZZZ")
    with pytest.raises(ValidationError):
        _add(session, "ZZZZ")
    assert watchlist_service.list_items(session) == []


def test_add_offline_raises_unavailable(session, fake_chart):
    fake_chart.fail["AI.PA"] = market_data.MarketDataUnavailable()
    with pytest.raises(market_data.MarketDataUnavailable):
        _add(session, "AI.PA")
    assert watchlist_service.list_items(session) == []


def test_remove_renumbers(session, fake_chart):
    a, b, c = (_add(session, s) for s in ("A", "B", "C"))
    watchlist_service.remove_item(session, a.id)
    items = watchlist_service.list_items(session)
    assert [(i.symbol, i.sort_order) for i in items] == [("B", 0), ("C", 1)]


def test_remove_missing_raises_not_found(session, fake_chart):
    from backend.services.errors import NotFoundError
    with pytest.raises(NotFoundError):
        watchlist_service.remove_item(session, 999)


def test_reorder_requires_full_list(session, fake_chart):
    a, b = _add(session, "A"), _add(session, "B")
    with pytest.raises(ValidationError):
        watchlist_service.reorder(session, [a.id])


def test_reorder_sets_order(session, fake_chart):
    a, b, c = (_add(session, s) for s in ("A", "B", "C"))
    watchlist_service.reorder(session, [c.id, a.id, b.id])
    assert [i.symbol for i in watchlist_service.list_items(session)] == ["C", "A", "B"]


def test_quotes_keep_going_when_one_fails(session, fake_chart):
    _add(session, "A")
    _add(session, "B")
    fake_chart.fail["B"] = market_data.MarketDataUnavailable()
    rows = watchlist_service.watchlist_with_quotes(session)
    assert rows[0]["symbol"] == "A"
    assert rows[0]["quote"] == {"price": 10.0, "change_pct": 1.5, "spark": [9.0, 10.0], "fetched_at": None}
    assert rows[0]["error"] is None
    assert rows[0]["error_kind"] is None
    assert rows[1]["quote"] is None
    assert rows[1]["error"]
    assert rows[1]["error_kind"] == "unavailable"


def test_quotes_over_a_longer_period(session, fake_chart):
    """The small curves can cover another period: the change shown is then over that period."""
    _add(session, "A")
    fake_chart.calls.clear()
    rows = watchlist_service.watchlist_with_quotes(session, "1A")
    assert fake_chart.calls == [("A", "1A")]
    assert rows[0]["quote"]["change_pct"] == 11.1
    assert rows[0]["quote"]["spark"] == [9.0, 10.0]


def test_unknown_period_is_refused_before_reaching_yahoo(session, fake_chart):
    _add(session, "A")
    fake_chart.calls.clear()
    with pytest.raises(ValidationError):
        watchlist_service.watchlist_with_quotes(session, "2J")
    assert fake_chart.calls == []


def test_delisted_symbol_is_unknown_not_offline(session, fake_chart):
    _add(session, "A")
    fake_chart.fail["A"] = market_data.UnknownSymbol("A")
    rows = watchlist_service.watchlist_with_quotes(session)
    assert rows[0]["error_kind"] == "unknown"


def test_simultaneous_duplicate_add_is_a_conflict(session, fake_chart, monkeypatch):
    """The unique index, not the first check, catches a second add made at the same moment."""
    _add(session, "A")
    real_exec = session.exec
    calls = {"n": 0}

    def exec_missing_first(statement, *args, **kwargs):
        calls["n"] += 1
        result = real_exec(statement, *args, **kwargs)
        if calls["n"] == 1:
            class Empty:
                def first(self):
                    return None
            return Empty()
        return result

    monkeypatch.setattr(session, "exec", exec_missing_first)
    with pytest.raises(ConflictError):
        _add(session, "A")

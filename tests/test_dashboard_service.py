"""Dashboard blocks and their link with saved reports (services layer)."""

import pytest
from sqlmodel import Session, select

import backend.database as db_module
from backend.models import DashboardBlock, SavedReport
from backend.schemas import (
    DashboardBlockCreate,
    DashboardBlockUpdate,
    PivotParams,
    SavedPivotCreate,
)
from backend.services import dashboard, saved_reports_service
from backend.services.errors import ConflictError, NotFoundError, ValidationError

BUILTIN_KEYS = list(dashboard.BUILTIN_BLOCKS)


@pytest.fixture
def session():
    db_module.init_db(db_module.engine)
    with Session(db_module.engine) as session:
        yield session


def _report(session, name="Dépenses", **config) -> int:
    return saved_reports_service.create_saved_pivot(session, name, PivotParams(**config)).id


def _keys(session) -> list:
    return [block["builtin_key"] or block["saved_report_id"] for block in dashboard.list_blocks(session)]


def test_first_start_seeds_the_six_builtin_blocks(session):
    blocks = dashboard.list_blocks(session)
    assert [block["builtin_key"] for block in blocks] == BUILTIN_KEYS
    assert [block["position"] for block in blocks] == list(range(6))
    assert blocks[0]["width"] == "full"
    assert blocks[2]["width"] == "half"
    assert blocks[2]["label"] == "Évolution du solde"


def test_seeding_runs_only_once(session):
    for block in dashboard.list_blocks(session):
        dashboard.remove_block(session, block["id"])
    assert dashboard.list_blocks(session) == []
    db_module.init_db(db_module.engine)
    assert dashboard.list_blocks(session) == []


def test_add_block_on_saved_report(session):
    report_id = _report(session)
    block = dashboard.add_block(
        session, DashboardBlockCreate(saved_report_id=report_id, display="bars", width="third")
    )
    assert block["kind"] == "report"
    assert block["position"] == 6
    assert block["label"] == "Dépenses"
    assert block["report"]["id"] == report_id
    assert block["options"] == {"section": "expense"}
    assert "line" in block["compatible_displays"]
    assert saved_reports_service.get_saved_pivot(session, report_id)["on_dashboard"] is True


def test_add_block_creates_report_in_same_transaction(session):
    payload = DashboardBlockCreate(
        report=SavedPivotCreate(name="Par tiers", config=PivotParams(rows="payee", columns="none")),
        display="donut",
    )
    block = dashboard.add_block(session, payload)
    assert block["report"]["name"] == "Par tiers"
    assert len(session.exec(select(SavedReport)).all()) == 1


def test_refused_display_creates_no_report(session):
    payload = DashboardBlockCreate(
        report=SavedPivotCreate(name="Par tiers", config=PivotParams(rows="payee", columns="none")),
        display="line",
    )
    with pytest.raises(ValidationError):
        dashboard.add_block(session, payload)
    assert session.exec(select(SavedReport)).all() == []
    assert len(dashboard.list_blocks(session)) == 6


@pytest.mark.parametrize(
    "config, display",
    [
        ({"columns": "none"}, "line"),
        ({"columns": "account"}, "area"),
        ({"rows": "payee"}, "sankey"),
        ({}, "camembert"),
    ],
)
def test_incompatible_display_is_refused(session, config, display):
    report_id = _report(session, **config)
    with pytest.raises(ValidationError):
        dashboard.add_block(session, DashboardBlockCreate(saved_report_id=report_id, display=display))


def test_builtin_block_is_unique(session):
    with pytest.raises(ConflictError):
        dashboard.add_block(session, DashboardBlockCreate(builtin_key="net_worth"))
    with pytest.raises(ValidationError):
        dashboard.add_block(session, DashboardBlockCreate(builtin_key="meteo"))


def test_exactly_one_source_is_required(session):
    report_id = _report(session)
    with pytest.raises(ValidationError):
        dashboard.add_block(session, DashboardBlockCreate())
    with pytest.raises(ValidationError):
        dashboard.add_block(
            session, DashboardBlockCreate(saved_report_id=report_id, builtin_key="alerts")
        )
    with pytest.raises(NotFoundError):
        dashboard.add_block(session, DashboardBlockCreate(saved_report_id=999))


def test_position_inserts_and_renumbers(session):
    report_id = _report(session)
    dashboard.add_block(session, DashboardBlockCreate(saved_report_id=report_id, position=1))
    blocks = dashboard.list_blocks(session)
    assert _keys(session) == [BUILTIN_KEYS[0], report_id, *BUILTIN_KEYS[1:]]
    assert [block["position"] for block in blocks] == list(range(7))


def test_update_block_moves_and_changes_settings(session):
    report_id = _report(session)
    block = dashboard.add_block(session, DashboardBlockCreate(saved_report_id=report_id))
    updated = dashboard.update_block(
        session,
        block["id"],
        DashboardBlockUpdate(width="full", display="kpi", options={"section": "balance"}, position=0, title="Solde"),
    )
    assert updated["width"] == "full"
    assert updated["display"] == "kpi"
    assert updated["options"] == {"section": "balance"}
    assert updated["label"] == "Solde"
    assert _keys(session)[0] == report_id
    # "balance" only suits the key figure: changing the display alone resets it.
    back = dashboard.update_block(session, block["id"], DashboardBlockUpdate(display="bars", title=""))
    assert back["options"] == {"section": "expense"}
    assert back["label"] == "Dépenses"


def test_update_block_refuses_bad_values(session):
    report_id = _report(session, columns="none")
    block = dashboard.add_block(session, DashboardBlockCreate(saved_report_id=report_id))
    with pytest.raises(ValidationError):
        dashboard.update_block(session, block["id"], DashboardBlockUpdate(display="area"))
    with pytest.raises(ValidationError):
        dashboard.update_block(session, block["id"], DashboardBlockUpdate(width="double"))
    with pytest.raises(ValidationError):
        dashboard.update_block(session, block["id"], DashboardBlockUpdate(options={"section": "balance"}))
    builtin = dashboard.list_blocks(session)[0]
    with pytest.raises(ValidationError):
        dashboard.update_block(session, builtin["id"], DashboardBlockUpdate(display="bars"))


def test_sankey_options(session):
    report_id = _report(session, direction="expense")
    block = dashboard.add_block(
        session, DashboardBlockCreate(saved_report_id=report_id, display="sankey")
    )
    assert block["options"] == {"section": "expense", "direction": "expense", "depth": 2}
    assert block["sankey_directions"] == ["expense"]
    with pytest.raises(ValidationError):
        dashboard.update_block(session, block["id"], DashboardBlockUpdate(options={"direction": "flow"}))
    with pytest.raises(ValidationError):
        dashboard.update_block(session, block["id"], DashboardBlockUpdate(options={"depth": 3}))
    updated = dashboard.update_block(session, block["id"], DashboardBlockUpdate(options={"depth": 1}))
    assert updated["options"]["depth"] == 1


def test_block_whose_display_became_incompatible_is_still_listed(session):
    report_id = _report(session)
    block = dashboard.add_block(session, DashboardBlockCreate(saved_report_id=report_id, display="line"))
    saved_reports_service.update_saved_pivot(
        session, report_id, "Dépenses", PivotParams(columns="none")
    )
    listed = dashboard.get_block(session, block["id"])
    assert listed["display"] == "line"
    assert "line" not in listed["compatible_displays"]


def test_reorder_blocks(session):
    ids = [block["id"] for block in dashboard.list_blocks(session)]
    reordered = dashboard.reorder_blocks(session, list(reversed(ids)))
    assert [block["id"] for block in reordered] == list(reversed(ids))
    assert [block["position"] for block in reordered] == list(range(6))


@pytest.mark.parametrize("mutate", [lambda ids: ids[:-1], lambda ids: ids + [999], lambda ids: ids + ids[:1]])
def test_reorder_refuses_partial_unknown_or_duplicated_ids(session, mutate):
    ids = [block["id"] for block in dashboard.list_blocks(session)]
    with pytest.raises(ValidationError):
        dashboard.reorder_blocks(session, mutate(ids))
    assert [block["id"] for block in dashboard.list_blocks(session)] == ids


def test_remove_block_keeps_or_deletes_the_report(session):
    report_id = _report(session)
    first = dashboard.add_block(session, DashboardBlockCreate(saved_report_id=report_id))
    second = dashboard.add_block(session, DashboardBlockCreate(saved_report_id=report_id, display="donut"))
    dashboard.remove_block(session, first["id"], delete_report=True)
    assert session.get(SavedReport, report_id) is not None  # still drawn by the second block
    dashboard.remove_block(session, second["id"], delete_report=True)
    assert session.get(SavedReport, report_id) is None
    assert [block["position"] for block in dashboard.list_blocks(session)] == list(range(6))
    with pytest.raises(NotFoundError):
        dashboard.remove_block(session, second["id"])


def test_delete_report_used_by_a_block_needs_force(session):
    report_id = _report(session)
    free_id = _report(session, name="Libre")
    dashboard.add_block(session, DashboardBlockCreate(saved_report_id=report_id))
    listed = {item["id"]: item["on_dashboard"] for item in saved_reports_service.list_saved_pivots(session)}
    assert listed == {report_id: True, free_id: False}
    with pytest.raises(ConflictError):
        saved_reports_service.delete_saved_report(session, report_id)
    saved_reports_service.delete_saved_report(session, free_id)
    saved_reports_service.delete_saved_report(session, report_id, force=True)
    assert session.exec(select(SavedReport)).all() == []
    assert session.exec(select(DashboardBlock).where(DashboardBlock.kind == "report")).all() == []


def test_bars_can_draw_expenses_and_income_together(session):
    """section "both": income and expenses with the balance, for the bars and line displays only."""
    report_id = _report(session, columns="month")
    block = dashboard.add_block(session, DashboardBlockCreate(saved_report_id=report_id))

    both = dashboard.update_block(session, block["id"], DashboardBlockUpdate(display="bars", options={"section": "both"}))
    assert both["options"] == {"section": "both"}

    # The curves keep it (income, expenses and balance curves)...
    line = dashboard.update_block(session, block["id"], DashboardBlockUpdate(display="line"))
    assert line["options"] == {"section": "both"}

    # ...another display cannot: changing the display alone resets the section.
    area = dashboard.update_block(session, block["id"], DashboardBlockUpdate(display="area"))
    assert area["options"] == {"section": "expense"}
    with pytest.raises(ValidationError):
        dashboard.update_block(session, block["id"], DashboardBlockUpdate(options={"section": "both"}))


def test_period_total_option_is_kept_only_when_on():
    """I-134: show_period_total is a boolean, stored only when true, kept when the display changes."""
    from backend.schemas import PivotParams
    from backend.services.dashboard import normalize_options
    from backend.services.errors import ValidationError as ServiceValidationError

    params = PivotParams()
    assert normalize_options("bars", {"show_period_total": True}, params) == {"section": "expense", "show_period_total": True}
    assert normalize_options("bars", {"show_period_total": False}, params) == {"section": "expense"}
    with pytest.raises(ServiceValidationError):
        normalize_options("bars", {"show_period_total": "yes"}, params)


def test_a_sankey_block_follows_its_report_when_the_direction_changes(session):
    """The block kept "flow" after the favorite was limited to expenses: the server then
    refused it and the block only showed an error."""
    report_id = _report(session, columns="none")
    block = dashboard.add_block(
        session,
        DashboardBlockCreate(saved_report_id=report_id, display="sankey", options={"direction": "flow"}),
    )
    saved_reports_service.update_saved_pivot(
        session, report_id, "Dépenses", PivotParams(columns="none", direction="expense")
    )

    assert dashboard.get_block(session, block["id"])["options"]["direction"] == "expense"
    changed = dashboard.update_block(session, block["id"], DashboardBlockUpdate(options={"depth": 1}))
    assert changed["options"] == {"section": "expense", "direction": "expense", "depth": 1}


def test_a_block_on_an_income_report_draws_the_income(session):
    """The default section was "expense" whatever the report: a key figure on an income
    report read "Dépenses 0,00"."""
    report_id = _report(session, direction="income")

    block = dashboard.add_block(session, DashboardBlockCreate(saved_report_id=report_id, display="kpi"))

    assert block["options"]["section"] == "income"

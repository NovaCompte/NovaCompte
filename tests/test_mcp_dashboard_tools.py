"""MCP tools for saved pivot reports, the Sankey and the dashboard."""

from backend.mcp.tools import TOOL_KINDS
from backend.models import SavedReport
from tests.test_mcp_tools_read import call, db, make_account, make_category, make_tx, ok  # noqa: F401

YEAR_2026 = {"period": "custom", "date_from": "2026-01-01", "date_to": "2026-12-31"}


def _seed(db):
    account = make_account(db)
    food = make_category(db, "Courses")
    salary = make_category(db, "Salaires", kind="revenu")
    make_tx(db, account, -120.0, category_id=food.id)
    make_tx(db, account, 2000.0, category_id=salary.id)
    return account


def test_tool_kinds():
    expected = {
        "list_saved_reports": "lecture",
        "run_pivot": "lecture",
        "run_sankey": "lecture",
        "get_dashboard": "lecture",
        "save_report": "écriture",
        "delete_saved_report": "écriture",
        "add_dashboard_block": "écriture",
        "update_dashboard_block": "écriture",
        "remove_dashboard_block": "écriture",
    }
    for name, kind in expected.items():
        assert TOOL_KINDS[name] == kind


def test_save_list_update_and_run_a_report(db):
    _seed(db)
    saved = ok("save_report", {"name": "Annee 2026", "params": {**YEAR_2026, "columns": "none"}})
    assert saved["config"]["columns"] == "none"
    assert saved["on_dashboard"] is False

    listed = ok("list_saved_reports")["result"]
    assert [item["name"] for item in listed] == ["Annee 2026"]

    renamed = ok(
        "save_report",
        {"name": "Par mois", "params": {**YEAR_2026, "columns": "month"}, "saved_report_id": saved["id"]},
    )
    assert renamed["id"] == saved["id"]
    assert renamed["config"]["columns"] == "month"

    result = ok("run_pivot", {"saved_report_id": saved["id"]})
    sections = {section["key"]: section for section in result["sections"]}
    assert sections["expense"]["total"] == 120.0
    assert sections["income"]["total"] == 2000.0
    assert sections["expense"]["truncated"] is False
    assert result["grand_total"] == 1880.0


def test_run_pivot_truncates_and_says_so(db):
    account = make_account(db)
    for index in range(5):
        make_tx(db, account, -10.0 - index, payee=f"Shop {index}")
    result = ok(
        "run_pivot",
        {"params": {**YEAR_2026, "rows": "payee", "columns": "none", "small_threshold_pct": 0}, "max_rows": 2},
    )
    section = result["sections"][0]
    assert len(section["rows"]) == 2
    assert section["rows_total"] == 5
    assert section["truncated"] is True


def test_run_pivot_needs_exactly_one_source(db):
    assert call("run_pivot", {}).is_error
    assert call("run_pivot", {"saved_report_id": 1, "params": YEAR_2026}).is_error
    assert call("run_pivot", {"saved_report_id": 999}).is_error
    assert call("save_report", {"name": " ", "params": YEAR_2026}).is_error


def test_run_sankey(db):
    _seed(db)
    result = ok("run_sankey", {"params": YEAR_2026, "direction": "flow", "depth": 1})
    labels = {node["label"]: node["total"] for node in result["nodes"]}
    assert labels["Total"] == 2000.0
    assert labels["Solde"] == 1880.0
    assert result["savings_mode"] == "remainder"
    assert call("run_sankey", {"params": {**YEAR_2026, "direction": "income"}, "direction": "flow"}).is_error


def test_dashboard_tools(db):
    _seed(db)
    saved = ok("save_report", {"name": "Depenses", "params": YEAR_2026})
    before = ok("get_dashboard")["result"]
    assert [block["builtin_key"] for block in before][:2] == ["net_worth", "alerts"]

    block = ok(
        "add_dashboard_block",
        {"saved_report_id": saved["id"], "display": "sankey", "width": "full", "position": 0,
         "sankey_direction": "flow", "sankey_depth": 1},
    )
    assert block["options"] == {"section": "expense", "direction": "flow", "depth": 1}
    assert block["position"] == 0
    assert ok("list_saved_reports")["result"][0]["on_dashboard"] is True

    updated = ok(
        "update_dashboard_block",
        {"block_id": block["id"], "display": "kpi", "section": "balance", "title": "Solde"},
    )
    assert (updated["display"], updated["label"], updated["options"]) == ("kpi", "Solde", {"section": "balance"})

    assert call("update_dashboard_block", {"block_id": block["id"], "section": "nope"}).is_error
    assert call("add_dashboard_block", {"builtin_key": "alerts"}).is_error

    refused = call("delete_saved_report", {"saved_report_id": saved["id"]})
    assert refused.is_error
    assert "remove_dashboard_block" in refused.content[0].text
    assert db.get(SavedReport, saved["id"]) is not None

    assert ok("remove_dashboard_block", {"block_id": block["id"]}) == {"removed": block["id"]}
    assert ok("delete_saved_report", {"saved_report_id": saved["id"]}) == {"deleted": saved["id"]}
    assert len(ok("get_dashboard")["result"]) == 6

    builtin = before[0]
    ok("remove_dashboard_block", {"block_id": builtin["id"]})
    back = ok("add_dashboard_block", {"builtin_key": "net_worth", "width": "half"})
    assert (back["kind"], back["width"], back["display"]) == ("builtin", "half", None)


def test_bars_block_accepts_both_sections(db):
    """section=both (income above, expenses below) must pass the MCP schema, as documented."""
    saved = ok("save_report", {"name": "Par mois", "params": {**YEAR_2026, "columns": "month"}})
    block = ok(
        "add_dashboard_block",
        {"saved_report_id": saved["id"], "display": "bars", "section": "both"},
    )
    assert block["options"] == {"section": "both"}
    updated = ok("update_dashboard_block", {"block_id": block["id"], "section": "income"})
    assert updated["options"] == {"section": "income"}
    again = ok("update_dashboard_block", {"block_id": block["id"], "section": "both"})
    assert again["options"] == {"section": "both"}
    # both stays reserved to bars and line: asked with another display it is refused, and a display
    # change alone falls back to the default section.
    assert call(
        "update_dashboard_block", {"block_id": block["id"], "display": "donut", "section": "both"}
    ).is_error
    donut = ok("update_dashboard_block", {"block_id": block["id"], "display": "donut"})
    assert donut["options"] == {"section": "expense"}


def test_line_display_needs_time_columns(db):
    saved = ok("save_report", {"name": "Total", "params": {**YEAR_2026, "columns": "none"}})
    assert call("add_dashboard_block", {"saved_report_id": saved["id"], "display": "line"}).is_error

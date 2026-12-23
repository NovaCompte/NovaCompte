import asyncio
from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, select

import backend.database as db_module
from backend.mcp.server import mcp_server
from backend.mcp.tools import TOOL_KINDS
from backend.models import Account, Category, Rule, Transaction
from backend.services import bank_import, qif_money_import, rules_service

RULE_TOOLS = {
    "list_rules": "lecture",
    "preview_rule": "lecture",
    "list_unrecognized_payees": "lecture",
    "rule_conflicts": "lecture",
    "propose_rule": "écriture",
    "update_rule": "écriture",
    "disable_rule": "écriture",
    "delete_rule": "écriture",
}


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    for module in (bank_import, qif_money_import):
        monkeypatch.setattr(module, "cache_dir", lambda: tmp_path / "import_cache")
        monkeypatch.setattr(module, "imports_dir", lambda: tmp_path / "imports")
    db_module.init_db(db_module.engine)
    with Session(db_module.engine) as session:
        yield session


def call(name: str, arguments: dict | None = None):
    from mcp import Client

    async def run():
        async with Client(mcp_server) as client:
            return await client.call_tool(name, arguments or {})

    return asyncio.run(run())


def ok(name: str, arguments: dict | None = None):
    result = call(name, arguments)
    assert not result.is_error, result.content
    return result.structured_content


def fails(name: str, arguments: dict | None = None) -> str:
    result = call(name, arguments)
    assert result.is_error
    return " ".join(getattr(block, "text", "") for block in result.content)


def add(session: Session, obj):
    session.add(obj)
    session.commit()
    session.refresh(obj)
    return obj


@pytest.fixture
def account(db) -> Account:
    return add(db, Account(name="Courant", type="courant", opening_date=date(2026, 1, 1)))


@pytest.fixture
def abonnements(db) -> Category:
    return add(db, Category(name="Abonnements", kind="depense"))


def make_tx(session, account, amount, payee, **kwargs) -> Transaction:
    return add(
        session,
        Transaction(
            account_id=account.id,
            date=date(2026, 10, 5),
            amount=amount,
            raw_payee=payee,
            payee=payee,
            **kwargs,
        ),
    )


def proposal(category: Category, **overrides) -> dict:
    arguments = {
        "field": "payee",
        "match_type": "contient",
        "pattern": "TESLA",
        "category_id": category.id,
        "note": "Prelevements Tesla recurrents",
    }
    arguments.update(overrides)
    return arguments


def test_rule_tools_listed_with_kinds():
    listed = {tool.name: tool for tool in asyncio.run(mcp_server.list_tools())}

    for name, kind in RULE_TOOLS.items():
        assert name in listed
        assert TOOL_KINDS[name] == kind
        assert listed[name].description.strip()
    description = listed["propose_rule"].description
    assert "inactive" in description
    assert "onglet Règles" in description
    assert "preview_rule" in description
    assert set(listed) == set(TOOL_KINDS)


def test_propose_rule_creates_proposed_claude_rule(db, abonnements):
    created = ok(
        "propose_rule",
        proposal(
            abonnements,
            extra_conditions=[{"field": "memo", "match_type": "contient", "pattern": "ABO"}],
            direction="expense",
            amount_max=100,
            name="Tesla",
        ),
    )

    assert created["status"] == "proposed"
    assert created["source"] == "claude"
    assert created["enabled"] is False
    assert created["note"] == "Prelevements Tesla recurrents"
    assert created["direction"] == "expense"
    assert created["amount_max"] == 100
    assert created["extra_conditions"] == [
        {"field": "memo", "match_type": "contient", "pattern": "ABO"}
    ]
    stored = db.exec(select(Rule)).one()
    assert (stored.status, stored.source, stored.enabled) == ("proposed", "claude", False)


def test_propose_rule_requires_note(db, abonnements):
    for note in ("", "   "):
        message = fails("propose_rule", proposal(abonnements, note=note))
        assert "La raison (note) est obligatoire." in message
    assert db.exec(select(Rule)).all() == []


def test_propose_rule_duplicate_refused(db, abonnements):
    first = ok(
        "propose_rule",
        proposal(
            abonnements,
            extra_conditions=[
                {"field": "memo", "match_type": "contient", "pattern": "ABO"},
                {"field": "raw_payee", "match_type": "commence", "pattern": "PRLV"},
            ],
        ),
    )

    # Same rule: case differs, extra conditions in another order.
    message = fails(
        "propose_rule",
        proposal(
            abonnements,
            pattern="tesla",
            extra_conditions=[
                {"field": "raw_payee", "match_type": "commence", "pattern": "prlv"},
                {"field": "memo", "match_type": "contient", "pattern": "abo"},
            ],
        ),
    )
    assert f"Une règle identique existe déjà (id {first['id']})." in message

    # Differences that make it a different rule are accepted.
    ok("propose_rule", proposal(abonnements))
    ok(
        "propose_rule",
        proposal(
            abonnements,
            extra_conditions=[{"field": "memo", "match_type": "contient", "pattern": "ABO"}],
        ),
    )
    ok("propose_rule", proposal(abonnements, direction="income"))
    ok("propose_rule", proposal(abonnements, amount_min=5))
    assert len(db.exec(select(Rule)).all()) == 5


def test_propose_rule_duplicate_ignores_existing_status(db, abonnements):
    existing = add(
        db,
        Rule(
            field="payee",
            match_type="contient",
            pattern="Tesla",
            category_id=abonnements.id,
            status="disabled",
            enabled=False,
        ),
    )

    message = fails("propose_rule", proposal(abonnements))

    assert f"(id {existing.id})" in message


def test_propose_rule_archived_category_refused(db):
    archived = add(db, Category(name="Ancienne", kind="depense", is_archived=True))

    message = fails("propose_rule", proposal(archived))

    assert "Catégorie archivée." in message
    assert db.exec(select(Rule)).all() == []


def test_propose_rule_unknown_category_and_invalid_regex(db, abonnements):
    assert "introuvable" in fails("propose_rule", proposal(abonnements, category_id=9999))
    assert "invalide" in fails(
        "propose_rule", proposal(abonnements, match_type="regex", pattern="(")
    )


def import_tesla_line(db, account, tmp_path) -> Transaction:
    path = tmp_path / "incoming" / "releve.qif"
    path.parent.mkdir()
    path.write_bytes(
        ("!Type:Bank\r\nD03/06/26\r\nT-12.00\r\nPPRLV TESLA ABONNEMENT\r\n^\r\n").encode("utf-8")
    )
    analysis = ok("import_analyze", {"file_path": str(path), "account_id": account.id})
    ok("import_commit", {"token": analysis["token"]})
    db.expire_all()
    return db.exec(select(Transaction)).one()


def test_proposed_rule_does_not_categorize(db, account, abonnements, tmp_path):
    ok("propose_rule", proposal(abonnements))

    transaction = import_tesla_line(db, account, tmp_path)

    assert transaction.category_id is None


def test_same_rule_once_active_does_categorize(db, account, abonnements, tmp_path):
    """Positive control: only the proposed status keeps the rule from categorizing."""
    created = ok("propose_rule", proposal(abonnements))
    rules_service.set_status(db, created["id"], "active")

    transaction = import_tesla_line(db, account, tmp_path)

    assert transaction.category_id == abonnements.id
    assert transaction.category_source == "rule"


def test_propose_rule_blank_pattern_refused(db, abonnements):
    message = fails("propose_rule", proposal(abonnements, pattern="   "))

    assert "Le motif ne peut pas être vide." in message
    assert db.exec(select(Rule)).all() == []


def test_propose_rule_cannot_be_forced_active(db, abonnements):
    # An argument the tool does not declare is refused by name, and nothing is written.
    refusal = fails("propose_rule", proposal(abonnements, status="active", enabled=True))

    assert "status, enabled" in refusal
    assert db.exec(select(Rule)).all() == []

    created = ok("propose_rule", proposal(abonnements))
    assert (created["status"], created["enabled"]) == ("proposed", False)


def test_list_rules_shows_conditions_path_status_source_and_count(db, account):
    parent = add(db, Category(name="Voiture", kind="depense"))
    child = add(db, Category(name="Recharge", kind="depense", parent_id=parent.id))
    make_tx(db, account, -12, "PRLV TESLA ABONNEMENT")
    make_tx(db, account, -30, "TESLA SUPERCHARGER")
    created = ok(
        "propose_rule",
        proposal(
            child,
            extra_conditions=[
                {"field": "memo", "match_type": "contient", "pattern": "ABONNEMENT"}
            ],
        ),
    )
    add(
        db,
        Rule(field="raw_payee", match_type="regex", pattern="^X", category_id=child.id),
    )

    rows = {row["id"]: row for row in ok("list_rules")["result"]}

    proposed = rows[created["id"]]
    assert proposed["conditions_text"] == "Libellé contient TESLA et Mémo contient ABONNEMENT"
    assert proposed["category_path"] == "Voiture > Recharge"
    assert proposed["status"] == "proposed"
    assert proposed["source"] == "claude"
    assert proposed["note"] == "Prelevements Tesla recurrents"
    assert proposed["match_count"] == 0  # memo is empty on the sample transactions
    other = next(row for row in rows.values() if row["id"] != created["id"])
    assert other["conditions_text"] == "Libellé brut correspond a ^X"
    assert other["source"] == "user"
    assert other["status"] == "active"


def test_list_rules_match_count(db, account, abonnements):
    make_tx(db, account, -12, "PRLV TESLA")
    make_tx(db, account, -30, "TESLA SUPERCHARGER")
    make_tx(db, account, -5, "BOULANGER")
    ok("propose_rule", proposal(abonnements))

    rows = ok("list_rules")["result"]

    assert [row["match_count"] for row in rows] == [2]


def test_preview_rule_counts_without_saving(db, account, abonnements):
    make_tx(db, account, -12, "PRLV TESLA")
    make_tx(db, account, -30, "TESLA SUPERCHARGER")
    make_tx(db, account, -5, "BOULANGER")
    arguments = proposal(abonnements)
    del arguments["note"]

    result = ok("preview_rule", arguments)

    assert result["match_count"] == 2
    assert result["uncategorized_count"] == 2
    assert len(result["samples"]) == 2
    assert db.exec(select(Rule)).all() == []


def test_preview_rule_invalid_regex_is_a_tool_error(db, abonnements):
    message = fails(
        "preview_rule",
        {"field": "payee", "match_type": "regex", "pattern": "(", "category_id": abonnements.id},
    )
    assert "invalide" in message


def test_list_unrecognized_payees_groups_and_limits(db, account, abonnements):
    for _ in range(3):
        make_tx(db, account, -10, "NETFLIX")
    make_tx(db, account, -5, "BOULANGER")
    make_tx(db, account, -7, "CATEGORISE", category_id=abonnements.id)

    rows = ok("list_unrecognized_payees")["result"]
    assert [(row["normalized_payee"], row["count"]) for row in rows] == [
        ("NETFLIX", 3),
        ("BOULANGER", 1),
    ]
    assert len(ok("list_unrecognized_payees", {"limit": 1})["result"]) == 1


def test_rule_conflicts_lists_overlapping_active_rules(db, account, abonnements):
    other = add(db, Category(name="Voiture", kind="depense"))
    make_tx(db, account, -12, "PRLV TESLA")
    first = add(
        db, Rule(field="payee", match_type="contient", pattern="tesla", category_id=abonnements.id)
    )
    add(db, Rule(field="raw_payee", match_type="contient", pattern="prlv", category_id=other.id))

    conflicts = ok("rule_conflicts")["result"]

    assert len(conflicts) == 1
    assert {rule["id"] for rule in conflicts[0]["rules"]} >= {first.id}


def test_no_rule_activate_or_apply_tool():
    names = [tool.name for tool in asyncio.run(mcp_server.list_tools())]
    rule_names = [name for name in names if "rule" in name]

    assert set(rule_names) == {
        "list_rules", "preview_rule", "propose_rule", "rule_conflicts",
        "update_rule", "disable_rule", "delete_rule",
    }
    # Reports and dashboard blocks hold no transaction data and are undone in one click,
    # so Claude may delete them. delete_transactions (2.1.0) removes operations only on the
    # user's explicit request, after a backup, and delete_portfolio_operations (3.0.0) does the
    # same for lines of the securities journal; delete_category (3.0.0) only removes a category
    # nothing uses any more. Since 3.0.0 Claude may also edit, disable and delete a rule with
    # the user's go-ahead (reason noted, backup before a deletion), but never activate a rule
    # nor apply one to the operations: that stays the user's, in the Rules tab.
    allowed = {
        "delete_saved_report", "remove_dashboard_block", "delete_transactions", "delete_portfolio_operations",
        "delete_category", "delete_rule",
    }
    assert not [
        n
        for n in names
        if n not in allowed and any(w in n for w in ("delete", "remove", "activate", "enable"))
    ]
    assert not [n for n in names if n.startswith(("set_rule", "apply_rule"))]


def test_propose_rule_with_transfer_account(db, account):
    livret = add(db, Account(name="Livret", type="epargne", opening_date=date(2026, 1, 1)))

    created = ok(
        "propose_rule",
        {
            "field": "payee",
            "match_type": "contient",
            "pattern": "LIVRET",
            "transfer_account_id": livret.id,
            "note": "Virement mensuel vers le livret",
        },
    )

    assert created["category_id"] is None
    assert created["transfer_account_id"] == livret.id
    assert created["status"] == "proposed"
    preview = ok(
        "preview_rule",
        {"field": "payee", "match_type": "contient", "pattern": "LIVRET", "transfer_account_id": livret.id},
    )
    assert preview["match_count"] == 0


def test_propose_rule_needs_exactly_one_target(db, account, abonnements):
    base = {"field": "payee", "match_type": "contient", "pattern": "X", "note": "raison"}

    assert "soit une catégorie, soit un compte" in fails("propose_rule", base)
    assert "soit une catégorie, soit un compte" in fails(
        "propose_rule", {**base, "category_id": abonnements.id, "transfer_account_id": account.id}
    )

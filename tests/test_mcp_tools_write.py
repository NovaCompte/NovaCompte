import asyncio
from datetime import date

import pytest
from pydantic import ValidationError as PydanticValidationError
from sqlmodel import Session, select

import backend.database as db_module
from backend.mcp.server import mcp_server
from backend.mcp.tools import TOOL_KINDS
from backend.models import Account, Category, CategorySuggestion, Person, Transaction
from backend.schemas import AccountUpdate
from backend.services import accounts_service, categories_service, persons_service
from backend.services.errors import ConflictError, ValidationError

WRITE_TOOLS = {
    "create_account",
    "update_account",
    "create_person",
    "update_person",
    "create_category",
    "update_category",
    "archive_category",
    "merge_category",
    "delete_category",
    "assign_transfer",
    "update_transaction",
    "update_transaction_amounts",
    "update_transaction_splits",
    "delete_transactions",
    "create_backup",
}


@pytest.fixture
def db():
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


def make_account(session, name="Courant", **kwargs) -> Account:
    kwargs.setdefault("type", "courant")
    kwargs.setdefault("opening_date", date(2026, 1, 1))
    return add(session, Account(name=name, **kwargs))


def make_category(session, name, kind="depense", parent_id=None, **kwargs) -> Category:
    return add(session, Category(name=name, kind=kind, parent_id=parent_id, **kwargs))


def reload(session: Session, model, pk: int):
    session.expire_all()
    return session.get(model, pk)


def test_write_tools_listed_as_ecriture_with_french_descriptions():
    listed = {tool.name: tool for tool in asyncio.run(mcp_server.list_tools())}

    assert WRITE_TOOLS <= set(listed)
    for name in WRITE_TOOLS:
        assert TOOL_KINDS[name] == "écriture"
        assert listed[name].description.strip()
    assert set(listed) == set(TOOL_KINDS)


def test_no_delete_tool_exposed_for_accounts():
    """Claude never deletes an account; a rule only on the user's explicit request.

    Allowed deletions: the dashboard's (a block, a saved report no block uses: settings
    only, 1.2.0 design) and, since 2.1.0, transactions on the user's explicit request
    (delete_transactions, backup first), to clean up duplicates left by an import; since
    3.0.0, lines of the securities journal on the same terms (delete_portfolio_operations);
    since 3.0.0 too, a category nothing uses any more (delete_category), a used one being
    merged (merge_category) so no operation loses its category; since 3.0.0 also a rule, after
    a backup and with a reason (delete_rule): operations keep the category it gave them.
    """
    names = [tool.name for tool in asyncio.run(mcp_server.list_tools())]

    assert names
    deleting = {n for n in names if "delete" in n or "remove" in n}
    assert deleting == {
        "delete_saved_report", "remove_dashboard_block", "delete_transactions", "delete_portfolio_operations",
        "delete_category", "delete_rule",
    }


def test_descriptions_state_no_deletion_and_how_to_close_account():
    listed = {tool.name: tool for tool in asyncio.run(mcp_server.list_tools())}

    assert "is_closed=True" in listed["update_account"].description
    assert "supprim" in listed["update_account"].description
    assert "supprim" in listed["archive_category"].description


def test_create_account_then_list(db):
    person = add(db, Person(name="Gaspard"))

    created = ok(
        "create_account",
        {
            "name": "Livret A",
            "opening_date": "2026-03-01",
            "type": "epargne",
            "person_id": person.id,
            "institution": "Banque",
            "opening_balance": 150.5,
            "availability": "immediate",
            "notes": "test",
        },
    )

    assert created["name"] == "Livret A"
    assert created["owner_id"] == person.id
    assert created["currency"] == "EUR"
    assert created["opening_date"] == "2026-03-01"
    assert created["availability"] == "immediate"
    assert created["is_closed"] is False
    listed = {a["name"]: a for a in ok("list_accounts")["result"]}
    assert listed["Livret A"]["id"] == created["id"]
    assert listed["Livret A"]["owner_name"] == "Gaspard"
    assert listed["Livret A"]["balance"] == 150.5


def test_create_account_rejects_unknown_availability_and_person(db):
    base = {"name": "X", "opening_date": "2026-01-01", "type": "courant"}

    fails("create_account", {**base, "availability": "weekly"})
    assert "introuvable" in fails("create_account", {**base, "person_id": 999})
    assert db.exec(select(Account)).all() == []


def test_create_account_rejects_bad_date(db):
    fails("create_account", {"name": "X", "opening_date": "pas-une-date", "type": "courant"})

    assert db.exec(select(Account)).all() == []


def test_update_account_only_changes_given_fields(db):
    person = add(db, Person(name="Gaspard"))
    account = make_account(
        db, "Courant", institution="Banque", notes="n", person_id=person.id,
        availability="daily", opening_balance=10.0,
    )

    updated = ok("update_account", {"account_id": account.id, "name": "Compte joint"})

    assert updated["name"] == "Compte joint"
    stored = reload(db, Account, account.id)
    assert stored.name == "Compte joint"
    assert stored.institution == "Banque"
    assert stored.notes == "n"
    assert stored.person_id == person.id
    assert stored.availability == "daily"
    assert stored.opening_balance == 10.0
    assert stored.opening_date == date(2026, 1, 1)
    assert stored.is_closed is False


def test_update_account_can_close_and_set_availability(db):
    account = make_account(db, "Livret", type="epargne")

    updated = ok(
        "update_account",
        {"account_id": account.id, "is_closed": True, "availability": "locked"},
    )

    assert updated["is_closed"] is True
    assert updated["availability"] == "locked"
    stored = reload(db, Account, account.id)
    assert stored.is_closed is True
    assert stored.availability == "locked"
    # False is a real value (reopen), not "unchanged"
    reopened = ok("update_account", {"account_id": account.id, "is_closed": False})
    assert reopened["is_closed"] is False


def test_update_account_close_is_idempotent(db):
    account = make_account(db, "Ancien", is_closed=True)

    again = ok("update_account", {"account_id": account.id, "is_closed": True})

    assert again["is_closed"] is True
    assert reload(db, Account, account.id).is_closed is True


def test_update_with_only_the_id_returns_the_unchanged_object(db):
    person = add(db, Person(name="Gaspard", color="#fff"))
    account = make_account(db, "Courant", person_id=person.id, availability="daily")
    category = make_category(db, "Maison", report_group="Vie")

    account_out = ok("update_account", {"account_id": account.id})
    person_out = ok("update_person", {"person_id": person.id})
    category_out = ok("update_category", {"category_id": category.id})

    assert account_out["name"] == "Courant"
    assert account_out["owner_id"] == person.id
    assert account_out["availability"] == "daily"
    assert person_out == {"id": person.id, "name": "Gaspard", "color": "#fff"}
    assert category_out["name"] == "Maison"
    assert category_out["report_group"] == "Vie"
    assert category_out["parent_id"] is None


def test_update_account_unknown_id_and_unknown_person(db):
    account = make_account(db)

    assert "Compte introuvable" in fails("update_account", {"account_id": 999, "name": "X"})
    assert "Personne introuvable" in fails(
        "update_account", {"account_id": account.id, "person_id": 999}
    )
    fails("update_account", {"account_id": account.id, "availability": "weekly"})
    fails("update_account", {"account_id": account.id, "opening_date": "n/a"})
    assert reload(db, Account, account.id).person_id is None


def test_create_person_then_list(db):
    created = ok("create_person", {"name": "Gaspard", "color": "#ff0000"})

    assert created["name"] == "Gaspard"
    assert created["color"] == "#ff0000"
    listed = ok("list_persons")["result"]
    assert [p["name"] for p in listed] == ["Gaspard"]


def test_update_person_only_changes_given_fields(db):
    person = add(db, Person(name="Gaspard", color="#ff0000"))

    updated = ok("update_person", {"person_id": person.id, "name": "Pseudo"})

    assert updated == {"id": person.id, "name": "Pseudo", "color": "#ff0000"}
    stored = reload(db, Person, person.id)
    assert (stored.name, stored.color) == ("Pseudo", "#ff0000")
    assert "Personne introuvable" in fails("update_person", {"person_id": 999, "name": "X"})


def test_create_category_root_and_child(db):
    root = ok("create_category", {"name": "Maison", "kind": "depense", "report_group": "Vie"})
    child = ok(
        "create_category",
        {"name": "Loyer", "kind": "depense", "parent_id": root["id"]},
    )

    assert root["parent_id"] is None
    assert root["report_group"] == "Vie"
    assert child["parent_id"] == root["id"]
    tree = ok("list_categories")["result"]
    assert tree[0]["children"][0]["name"] == "Loyer"


def test_create_category_rejects_unknown_kind(db):
    fails("create_category", {"name": "X", "kind": "autre"})

    assert db.exec(select(Category)).all() == []


def test_create_category_enforces_tree_rules(db):
    root = make_category(db, "Maison")
    child = make_category(db, "Loyer", parent_id=root.id)

    message = fails(
        "create_category", {"name": "Charges", "kind": "depense", "parent_id": child.id}
    )
    assert "2 niveaux" in message
    assert "même niveau" in fails("create_category", {"name": "maison", "kind": "depense"})
    assert "type" in fails(
        "create_category", {"name": "Prime", "kind": "revenu", "parent_id": root.id}
    )
    assert len(db.exec(select(Category)).all()) == 2


def test_update_category_only_changes_given_fields(db):
    category = make_category(db, "Maison", report_group="Vie", color="#123456")

    updated = ok("update_category", {"category_id": category.id, "name": "Habitat"})

    assert updated["name"] == "Habitat"
    stored = reload(db, Category, category.id)
    assert stored.name == "Habitat"
    assert stored.kind == "depense"
    assert stored.report_group == "Vie"
    assert stored.color == "#123456"


def test_create_category_with_color_normalizes_and_validates(db):
    created = ok("create_category", {"name": "Maison", "kind": "depense", "color": "#3366FF"})

    assert created["color"] == "#3366ff"
    assert reload(db, Category, created["id"]).color == "#3366ff"
    for bad in ("rouge", "#fff", "3366ff", "#33666gg"):
        assert "couleur invalide" in fails(
            "create_category", {"name": f"X{bad}", "kind": "depense", "color": bad}
        )
    assert len(db.exec(select(Category)).all()) == 1


def test_update_category_sets_replaces_and_clears_color(db):
    category = make_category(db, "Maison", report_group="Vie")

    assert ok("update_category", {"category_id": category.id, "color": "#aabbcc"})["color"] == "#aabbcc"
    assert reload(db, Category, category.id).report_group == "Vie"
    assert ok("update_category", {"category_id": category.id, "name": "Habitat"})["color"] == "#aabbcc"
    assert ok("update_category", {"category_id": category.id, "color": ""})["color"] is None
    assert reload(db, Category, category.id).color is None
    assert "couleur invalide" in fails("update_category", {"category_id": category.id, "color": "bleu"})


def test_update_category_move_under_parent_then_make_root(db):
    parent = make_category(db, "Maison")
    other = make_category(db, "Loyer")

    moved = ok("update_category", {"category_id": other.id, "parent_id": parent.id})
    assert moved["parent_id"] == parent.id

    unchanged = ok("update_category", {"category_id": other.id, "name": "Loyer 2"})
    assert unchanged["parent_id"] == parent.id

    rooted = ok("update_category", {"category_id": other.id, "make_root": True})
    assert rooted["parent_id"] is None
    assert reload(db, Category, other.id).parent_id is None


def test_update_category_parent_id_and_make_root_is_an_error(db):
    parent = make_category(db, "Maison")
    other = make_category(db, "Loyer", parent_id=parent.id)

    message = fails(
        "update_category",
        {"category_id": other.id, "parent_id": parent.id, "make_root": True},
    )

    assert "make_root" in message
    assert reload(db, Category, other.id).parent_id == parent.id


def test_update_category_enforces_tree_rules(db):
    parent = make_category(db, "Maison")
    child = make_category(db, "Loyer", parent_id=parent.id)
    lone = make_category(db, "Autre")

    assert "2 niveaux" in fails(
        "update_category", {"category_id": lone.id, "parent_id": child.id}
    )
    assert "parente" in fails(
        "update_category", {"category_id": parent.id, "parent_id": parent.id}
    )
    assert "Catégorie introuvable" in fails("update_category", {"category_id": 999, "name": "X"})
    fails("update_category", {"category_id": lone.id, "kind": "autre"})
    assert reload(db, Category, lone.id).parent_id is None


def test_archive_category_and_unarchive(db):
    category = make_category(db, "Maison")

    archived = ok("archive_category", {"category_id": category.id})
    assert archived["is_archived"] is True
    assert reload(db, Category, category.id).is_archived is True

    restored = ok("archive_category", {"category_id": category.id, "is_archived": False})
    assert restored["is_archived"] is False
    assert "Catégorie introuvable" in fails("archive_category", {"category_id": 999})


def test_patch_account_rejects_invalid_merged_values(db):
    account = make_account(db)

    with pytest.raises(PydanticValidationError):
        accounts_service.patch_account(db, account.id, availability="weekly")
    with pytest.raises(PydanticValidationError):
        accounts_service.patch_account(db, account.id, opening_date="n/a")

    merged = accounts_service.patch_account(db, account.id, name="Neuf", is_closed=True)
    assert (merged.name, merged.is_closed, merged.type) == ("Neuf", True, "courant")


def test_account_service_rejects_unknown_person(db):
    account = make_account(db)

    with pytest.raises(ValidationError) as excinfo:
        accounts_service.patch_account(db, account.id, person_id=999)
    assert excinfo.value.message == "Person not found"
    assert excinfo.value.message_fr == "Personne introuvable"


def test_patch_person_merges_over_current_values(db):
    person = add(db, Person(name="Gaspard", color="#fff", sort_order=3))

    patched = persons_service.patch_person(db, person.id, name="Pseudo")

    assert (patched.name, patched.color, patched.sort_order) == ("Pseudo", "#fff", 3)
    with pytest.raises(PydanticValidationError):
        persons_service.patch_person(db, person.id, name=None)


def test_patch_category_merges_and_validates_tree(db):
    parent = make_category(db, "Maison", report_group="Vie")
    child = make_category(db, "Loyer", parent_id=parent.id)
    patched = categories_service.patch_category(db, child.id, name="Loyer 2")
    assert (patched.name, patched.parent_id, patched.kind) == ("Loyer 2", parent.id, "depense")

    with pytest.raises(ConflictError):
        categories_service.patch_category(db, parent.id, parent_id=child.id)
    with pytest.raises(PydanticValidationError):
        categories_service.patch_category(db, child.id, kind=None)


def test_pydantic_validation_error_becomes_french_tool_error(db, monkeypatch):
    account = make_account(db)

    def boom(session, account_id, **changes):
        AccountUpdate(name="X", type="courant", availability="weekly")

    monkeypatch.setattr(accounts_service, "patch_account", boom)

    message = fails("update_account", {"account_id": account.id, "name": "Y"})

    assert "Valeurs invalides" in message
    assert "opening_date" in message


def make_tx(session, account, amount=-10.0, payee="Shop", **kwargs) -> Transaction:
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


def pending(session: Session) -> list[CategorySuggestion]:
    session.expire_all()
    return list(
        session.exec(
            select(CategorySuggestion).where(CategorySuggestion.status == "pending")
        ).all()
    )


def test_propose_categories_listed_as_ecriture_with_precise_schema():
    listed = {tool.name: tool for tool in asyncio.run(mcp_server.list_tools())}

    tool = listed["propose_categories"]
    assert TOOL_KINDS["propose_categories"] == "écriture"
    for phrase in ("valide", "Transactions", "À valider", "remplace", "ventil", "archiv"):
        assert phrase in tool.description
    assert "search_transactions" in tool.description
    assert "list_categories" in tool.description
    schema = str(tool.input_schema)
    assert "transaction_id" in schema
    assert "category_id" in schema
    assert "reason" in schema


def test_propose_categories_returns_per_line_results(db):
    account = make_account(db)
    good_category = make_category(db, "Courses")
    archived = make_category(db, "Ancienne", is_archived=True)
    good = make_tx(db, account, -21.2, payee="Carrefour")
    split = make_tx(db, account, -50.0, is_split=True)
    archived_line = make_tx(db, account, -5.0)

    result = ok(
        "propose_categories",
        {
            "suggestions": [
                {"transaction_id": good.id, "category_id": good_category.id, "reason": "enseigne"},
                {"transaction_id": split.id, "category_id": good_category.id},
                {"transaction_id": 9999, "category_id": good_category.id},
                {"transaction_id": archived_line.id, "category_id": archived.id},
            ]
        },
    )

    assert [a["transaction_id"] for a in result["accepted"]] == [good.id]
    assert result["accepted"][0]["suggestion_id"]
    refused = {r["transaction_id"]: r["reason"] for r in result["refused"]}
    assert refused == {
        split.id: "Transaction ventilée",
        9999: "Transaction introuvable",
        archived_line.id: "Catégorie archivée",
    }
    stored = pending(db)
    assert [(s.transaction_id, s.category_id, s.reason) for s in stored] == [
        (good.id, good_category.id, "enseigne")
    ]


def test_propose_categories_refuses_transfer_line(db):
    account = make_account(db)
    category = make_category(db, "Courses")
    transfer = make_tx(db, account, -100.0, is_transfer=True)

    result = ok(
        "propose_categories",
        {"suggestions": [{"transaction_id": transfer.id, "category_id": category.id}]},
    )

    assert result["accepted"] == []
    assert result["refused"] == [
        {"transaction_id": transfer.id, "reason": "Transaction de transfert"}
    ]


def test_propose_categories_never_changes_transaction_category(db):
    account = make_account(db)
    category = make_category(db, "Courses")
    other = make_category(db, "Loisirs")
    uncategorized = make_tx(db, account, -10.0)
    categorized = make_tx(db, account, -12.0, category_id=other.id)

    result = ok(
        "propose_categories",
        {
            "suggestions": [
                {"transaction_id": uncategorized.id, "category_id": category.id},
                {"transaction_id": categorized.id, "category_id": category.id},
            ]
        },
    )

    assert len(result["accepted"]) == 2
    assert reload(db, Transaction, uncategorized.id).category_id is None
    assert reload(db, Transaction, categorized.id).category_id == other.id


def test_list_pending_suggestions_shows_proposals(db):
    account = make_account(db)
    category = make_category(db, "Courses")
    transaction = make_tx(db, account, -21.2, payee="Carrefour")

    ok(
        "propose_categories",
        {
            "suggestions": [
                {
                    "transaction_id": transaction.id,
                    "category_id": category.id,
                    "reason": "même enseigne",
                }
            ]
        },
    )

    items = ok("list_pending_suggestions")["items"]
    assert len(items) == 1
    assert items[0]["transaction_id"] == transaction.id
    assert items[0]["category_id"] == category.id
    assert items[0]["reason"] == "même enseigne"


def test_propose_duplicate_transaction_last_wins(db):
    account = make_account(db)
    first = make_category(db, "Courses")
    second = make_category(db, "Loisirs")
    transaction = make_tx(db, account, -10.0)

    result = ok(
        "propose_categories",
        {
            "suggestions": [
                {"transaction_id": transaction.id, "category_id": first.id, "reason": "a"},
                {"transaction_id": transaction.id, "category_id": second.id, "reason": "b"},
            ]
        },
    )

    assert len(result["accepted"]) == 1
    stored = pending(db)
    assert [(s.category_id, s.reason) for s in stored] == [(second.id, "b")]


def test_propose_again_replaces_previous_pending(db):
    account = make_account(db)
    first = make_category(db, "Courses")
    second = make_category(db, "Loisirs")
    transaction = make_tx(db, account, -10.0)

    ok("propose_categories", {"suggestions": [
        {"transaction_id": transaction.id, "category_id": first.id}]})
    ok("propose_categories", {"suggestions": [
        {"transaction_id": transaction.id, "category_id": second.id}]})

    assert [s.category_id for s in pending(db)] == [second.id]


def test_propose_categories_empty_list_is_a_noop(db):
    assert ok("propose_categories", {"suggestions": []}) == {"accepted": [], "refused": []}
    assert pending(db) == []


def test_propose_categories_rejects_oversized_batch_and_bad_lines(db):
    account = make_account(db)
    category = make_category(db, "Courses")
    transaction = make_tx(db, account, -10.0)
    line = {"transaction_id": transaction.id, "category_id": category.id}

    message = fails("propose_categories", {"suggestions": [line] * 501})
    assert "500" in message
    fails("propose_categories", {"suggestions": [{"transaction_id": transaction.id}]})
    fails("propose_categories", {"suggestions": [{**line, "category_id": "abc"}]})
    assert pending(db) == []
    assert len(ok("propose_categories", {"suggestions": [line] * 500})["accepted"]) == 1


def test_assign_transfer_tool_pending_then_linked(db):
    courant = make_account(db, "Courant")
    livret = make_account(db, "Livret")
    source = add(db, Transaction(account_id=courant.id, date=date(2026, 3, 1), amount=-50.0, raw_payee="VIR", payee="VIR"))

    pending = ok("assign_transfer", {"transaction_id": source.id, "target_account_id": livret.id})
    assert pending == {"state": "pending", "linked_transaction_id": None}

    opposite = add(db, Transaction(account_id=livret.id, date=date(2026, 3, 2), amount=50.0, raw_payee="RECU", payee="RECU"))
    linked = ok("assign_transfer", {"transaction_id": source.id, "target_account_id": livret.id})
    assert linked == {"state": "linked", "linked_transaction_id": opposite.id}

    mirror_source = add(db, Transaction(account_id=courant.id, date=date(2026, 4, 1), amount=-9.0, raw_payee="VIR2", payee="VIR2"))
    mirror = ok("assign_transfer", {"transaction_id": mirror_source.id, "target_account_id": livret.id, "create_mirror": True})
    assert mirror["state"] == "mirror_created"


def test_assign_transfer_tool_settles_a_card_without_create_mirror(db):
    courant = make_account(db, "Courant")
    carte = make_account(db, "Carte", type="carte")
    debit = add(db, Transaction(account_id=courant.id, date=date(2026, 4, 3), amount=-80.0, raw_payee="PRLV CARTE", payee="PRLV CARTE"))

    result = ok("assign_transfer", {"transaction_id": debit.id, "target_account_id": carte.id})

    assert result["state"] == "mirror_created"
    settlement = db.get(Transaction, result["linked_transaction_id"])
    assert (settlement.account_id, settlement.amount) == (carte.id, 80.0)


def test_assign_transfer_tool_refuses_closed_account(db):
    courant = make_account(db, "Courant")
    closed = make_account(db, "Ancien", is_closed=True)
    source = add(db, Transaction(account_id=courant.id, date=date(2026, 3, 1), amount=-50.0, raw_payee="VIR", payee="VIR"))

    message = fails("assign_transfer", {"transaction_id": source.id, "target_account_id": closed.id})

    assert "clos" in message
    assert reload(db, Transaction, source.id).is_transfer is False


def test_create_and_update_account_carry_tracked_separately(db):
    created = ok(
        "create_account",
        {"name": "Commun suivi", "opening_date": "2026-03-01", "type": "courant", "tracked_separately": True},
    )
    assert created["tracked_separately"] is True
    renamed = ok("update_account", {"account_id": created["id"], "name": "Commun suivi 2"})
    assert renamed["tracked_separately"] is True  # omitted = unchanged
    updated = ok("update_account", {"account_id": created["id"], "tracked_separately": False})
    assert updated["tracked_separately"] is False


def test_list_accounts_shows_tracked_separately(db):
    created = ok(
        "create_account",
        {"name": "Commun liste", "opening_date": "2026-03-01", "type": "courant", "tracked_separately": True},
    )
    listed = {a["id"]: a for a in ok("list_accounts")["result"]}
    assert listed[created["id"]]["tracked_separately"] is True

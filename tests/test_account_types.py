"""Precise account types (I-097): list, name guess, defaults in the service, one-time migration."""

import json
import re
from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.database import ACCOUNT_TYPES_MIGRATION_KEY, create_db_engine, init_db
from backend.models import Account
from backend.schemas import AccountCreate
from backend.services import accounts_service
from backend.services.account_types import ACCOUNT_TYPES, default_availability, guess_type_from_name
from tests.security_helpers import TEST_KEY

ROOT = Path(__file__).resolve().parent.parent


def test_frontend_list_matches_backend():
    """accounts.js offers the same types, in the same order, with the same availability."""
    source = (ROOT / "frontend" / "js" / "accounts.js").read_text(encoding="utf-8")
    block = source.split("const ACCOUNT_TYPES = {", 1)[1].split("};", 1)[0]
    entries = re.findall(r'(\w+): \{ label: (?:window\.t\()?"[^"]+"\)?, availability: "(\w+)" \}', block)
    assert entries == [(key, availability) for key, (_, availability) in ACCOUNT_TYPES.items()]


def test_type_select_is_filled_by_script():
    """The Type select has no hard-coded option left to drift from the list."""
    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    assert '<select name="type" id="account-form-type"></select>' in html


@pytest.mark.parametrize(("name", "expected"), [
    ("Spirica Assurance Vie Gaspard", "assurance_vie"),
    ("Linxea AV", "assurance_vie"),
    ("Fortuneo PEA", "pea"),
    ("PEA-PME Bourso", "pea"),
    ("PER Boursorama", "per"),
    ("PERCOL Amundi", "per"),
    ("PEE Amundi", "pee"),
    ("Epargne salariale", "pee"),
    ("Compte titres Bourso", "titres"),
    ("PEL Credit Agricole", "epargne_bloquee"),
    ("Compte bloque", "epargne_bloquee"),
    ("Livret A", None),
    ("Compte av. Foch", None),
])
def test_guess_type_from_name(name, expected):
    assert guess_type_from_name(name) == expected


def test_every_type_has_a_known_availability():
    assert {availability for _, availability in ACCOUNT_TYPES.values()} <= {
        "daily", "immediate", "locked", "invested", "debt"}
    assert default_availability(" PER ") == "locked"
    assert default_availability("Tirelire") is None


@pytest.fixture
def session(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'types.db'}")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        yield db


def _create(session, **fields) -> Account:
    values = {"name": "Compte", "type": "courant", "opening_date": date(2024, 1, 1), **fields}
    return accounts_service.create_account(session, AccountCreate(**values))


def test_create_normalizes_known_type_and_fills_availability(session):
    account = _create(session, name="Mon PEA", type="PEA ")
    assert (account.type, account.availability) == ("pea", "invested")
    chosen = _create(session, name="PER investi", type="per", availability="invested")
    assert chosen.availability == "invested"


def test_patch_type_brings_its_availability_unless_given(session):
    account = _create(session, name="AV", type="titres")
    assert accounts_service.patch_account(session, account.id, type="per").availability == "locked"
    patched = accounts_service.patch_account(session, account.id, type="assurance_vie", availability="locked")
    assert patched.availability == "locked"
    # Same type again, or another field only: the chosen availability stays.
    assert accounts_service.patch_account(session, account.id, type="assurance_vie").availability == "locked"
    assert accounts_service.patch_account(session, account.id, name="AV 2").availability == "locked"
    # A free-text type keeps the current availability.
    assert accounts_service.patch_account(session, account.id, type="Tontine").availability == "locked"


def _old_base(tmp_path: Path, accounts: list[tuple], reports: list[dict]):
    """A base already migrated, set back to before the precise types (no marker, old types)."""
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    init_db(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("DELETE FROM settings WHERE key = ?", (ACCOUNT_TYPES_MIGRATION_KEY,))
        for index, (name, account_type, availability) in enumerate(accounts, start=1):
            conn.exec_driver_sql(
                "INSERT INTO accounts (id, name, type, currency, opening_balance, opening_date, is_closed, "
                "sort_order, availability, exclude_from_uncategorized, tracked_separately, is_favorite, "
                "has_portfolio) VALUES (?, ?, ?, 'EUR', 0, '2024-01-01', 0, 0, ?, 0, 0, 0, 0)",
                (index, name, account_type, availability))
        for index, config in enumerate(reports, start=1):
            conn.exec_driver_sql(
                "INSERT INTO saved_reports (id, name, config_json, is_favorite, sort_order, engine) "
                "VALUES (?, ?, ?, 0, 0, 'pivot')", (index, f"Etat {index}", json.dumps(config)))
    return engine


def _rows(engine, sql: str) -> list:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.exec_driver_sql(sql).fetchall()]


def test_migration_refines_old_types_once(tmp_path: Path):
    engine = _old_base(tmp_path, [
        ("Spirica Assurance Vie", "titres", "invested"),
        ("Fortuneo PEA", "titres", "invested"),
        ("PER Bourso", "titres", "invested"),
        ("Bourse Direct", "titres", None),
        ("PEL", "epargne", "immediate"),
        ("Compte a terme", "epargne", "locked"),
        ("Livret A", "epargne", "immediate"),
        ("Mon PEA", "PEA", None),
        ("Tirelire", "Tirelire", None),
    ], [{"account_types": ["titres"]}, {"account_types": ["courant"]}, {"rows": "category"}])

    init_db(engine)

    assert _rows(engine, "SELECT type, availability FROM accounts ORDER BY id") == [
        ("assurance_vie", "invested"),
        ("pea", "invested"),
        ("per", "invested"),  # a filled-in availability is never overwritten
        ("titres", "invested"),
        ("epargne_bloquee", "immediate"),
        ("epargne_bloquee", "locked"),
        ("epargne", "immediate"),
        ("pea", "invested"),
        ("Tirelire", None),
    ]
    configs = [json.loads(row[0]) for row in _rows(engine, "SELECT config_json FROM saved_reports ORDER BY id")]
    assert configs[0]["account_types"] == ["titres", "assurance_vie", "pea", "per"]
    assert configs[1]["account_types"] == ["courant"]
    assert configs[2] == {"rows": "category"}

    # A type chosen afterwards is never rewritten by a later start.
    with engine.begin() as conn:
        conn.exec_driver_sql("UPDATE accounts SET type = 'titres' WHERE id = 1")
    init_db(engine)
    assert _rows(engine, "SELECT type FROM accounts WHERE id = 1") == [("titres",)]

"""MCP tool create_backup: a named restore point Claude takes before a risky action."""

import pytest
from sqlmodel import Session

import backend.database as db_module
from backend.mcp.tools import TOOL_KINDS
from backend.services.backup import automatic_backups, prune_automatic_backups
from tests.test_mcp_tools_write import fails, ok


@pytest.fixture
def db_file():
    """Make sure the database file exists, so the tool copies a real file."""
    db_module.init_db(db_module.engine)
    with Session(db_module.engine):
        pass
    db_module.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not db_module.DB_PATH.exists():
        db_module.DB_PATH.write_bytes(b"")
    return db_module.DB_PATH


def _backups() -> set:
    """Backup files present now."""
    if not db_module.BACKUPS_DIR.exists():
        return set()
    return set(db_module.BACKUPS_DIR.glob("newmoney_*.db"))


def test_create_backup_is_a_write_tool():
    assert TOOL_KINDS["create_backup"] == "écriture"


def test_create_backup_writes_one_named_file(db_file):
    before = _backups()

    result = ok("create_backup", {"name": "avant suppression doublons"})

    created = _backups() - before
    assert len(created) == 1
    (path,) = created
    assert path.name == result["filename"]
    assert path.name.endswith("__avant suppression doublons.db")
    assert result["label"] == "avant suppression doublons"
    assert result["created_at"]


def test_create_backup_cleans_forbidden_characters(db_file):
    result = ok("create_backup", {"name": "avant import 21/11"})

    assert result["label"] == "avant import 21-11"


def test_create_backup_refuses_an_empty_name(db_file):
    before = _backups()

    message = fails("create_backup", {"name": "  /// "})

    assert "nom" in message
    assert _backups() == before


def test_named_backup_survives_the_cleanup(db_file):
    result = ok("create_backup", {"name": "point de retour"})

    prune_automatic_backups(db_module.BACKUPS_DIR, keep=1)

    assert (db_module.BACKUPS_DIR / result["filename"]).exists()
    assert all(path.name != result["filename"] for path in automatic_backups(db_module.BACKUPS_DIR))

import os
import shutil
import tempfile
from pathlib import Path

# The data folder is read from the settings file when backend.database is first imported, so the
# variable must point away from the real %APPDATA% file before any backend import below.
os.environ["NEWMONEY_SETTINGS"] = str(Path(tempfile.mkdtemp(prefix="newmoney-settings-")) / "settings.json")

import pytest  # noqa: E402

import backend.database as db_module  # noqa: E402
from backend.routers import app_presence, mcp_info, security as security_router  # noqa: E402
from backend.security import guard  # noqa: E402
from backend.security.state import security_state  # noqa: E402
from backend.services import data_folder  # noqa: E402
from tests import fast_database  # noqa: E402, F401
from tests.security_helpers import TEST_KEY  # noqa: E402


def pytest_configure(config):
    """Register the real_security marker (tests that exercise the real route guard)."""
    config.addinivalue_line(
        "markers", "real_security: keep the real route guard (sessions, 401 and 423) instead of bypassing it"
    )


@pytest.fixture(autouse=True)
def isolated_settings_file(tmp_path, monkeypatch):
    """Point NEWMONEY_SETTINGS at an empty file location under tmp_path, never the real %APPDATA% one."""
    monkeypatch.setenv("NEWMONEY_SETTINGS", str(tmp_path / "settings" / "settings.json"))


@pytest.fixture(autouse=True)
def isolated_code_folder(tmp_path, monkeypatch):
    """Point data_folder.legacy_root at an empty folder name under tmp_path, never the real code folder.

    The move of the code folder's data/, backups/ and imports/ deletes the originals: no test
    may ever run it against the repository.
    """
    monkeypatch.setattr(data_folder, "legacy_root", lambda: tmp_path / "code-folder")


@pytest.fixture(autouse=True)
def bypass_route_guard(request, monkeypatch):
    """Let test clients through the route guard, unless the test is marked real_security.

    Many tests build their own TestClient without a session cookie. Replacing guard.authorize
    keeps them working; the state is unlocked by isolated_runtime_paths anyway.
    """
    if request.node.get_closest_marker("real_security") is None:
        monkeypatch.setattr(guard, "authorize", lambda scope: None)


@pytest.fixture(autouse=True)
def accept_test_client_addresses(monkeypatch):
    """Treat TestClient's own names as local: its client address "testclient" and its Host "testserver".

    TestClient cannot send from 127.0.0.1, and production code must never accept these names,
    so only the tests widen the two checks. Tests of a LAN client override the client address.
    """
    real_is_loopback = security_router.is_loopback_address
    monkeypatch.setattr(
        security_router, "is_loopback_address", lambda host: host == "testclient" or real_is_loopback(host)
    )
    monkeypatch.setattr(
        app_presence, "is_loopback_address", lambda host: host == "testclient" or real_is_loopback(host)
    )
    monkeypatch.setattr(
        mcp_info, "is_loopback_address", lambda host: host == "testclient" or real_is_loopback(host)
    )
    monkeypatch.setattr(guard, "LOCAL_HOST_NAMES", guard.LOCAL_HOST_NAMES | {"testserver"})


@pytest.fixture(scope="session")
def migrated_template_db(tmp_path_factory):
    """Build one migrated, TEST_KEY-encrypted database per test session and return its path.

    Creating the schema from scratch costs a few hundred milliseconds; copying this file is
    much cheaper, and unlock_with_key still runs init_db on the copy (a no-op on a current schema).
    """
    template = tmp_path_factory.mktemp("template") / "newmoney.db"
    template_engine = db_module.create_db_engine(template, TEST_KEY)
    db_module.init_db(template_engine)
    template_engine.dispose()
    return template


@pytest.fixture(autouse=True)
def isolated_runtime_paths(tmp_path, monkeypatch, migrated_template_db):
    """Keep every test away from the real data/, backups/ and imports/ folders, and unlock the state.

    The isolated database starts as a copy of the migrated template and is opened by
    unlock_with_key (TEST_KEY). The startup backup
    is marked as already done so tests do not find an unexpected backup file; tests of that
    behaviour reset the flag themselves. The state is locked again at teardown.
    """
    db_path = tmp_path / "isolated" / "data" / "newmoney.db"
    monkeypatch.setattr(db_module, "DATA_ROOT", tmp_path / "isolated")
    monkeypatch.setattr(db_module, "DB_PATH", db_path)
    monkeypatch.setattr(db_module, "DATA_DIR", db_path.parent)
    monkeypatch.setattr(db_module, "BACKUPS_DIR", tmp_path / "isolated" / "backups")
    monkeypatch.setattr(db_module, "IMPORTS_DIR", tmp_path / "isolated" / "imports")
    monkeypatch.setattr(db_module, "LOGS_DIR", tmp_path / "isolated" / "logs")
    monkeypatch.setattr(security_state, "startup_backup_done", True)
    monkeypatch.setattr(security_state, "backup_warning", None)
    security_state.reset_global_attempts()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(migrated_template_db, db_path)
    security_state.lock()
    security_state.unlock_with_key(TEST_KEY)
    yield
    security_state.lock()

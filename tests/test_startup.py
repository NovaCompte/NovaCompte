from pathlib import Path

from fastapi.testclient import TestClient

from backend.security.state import security_state
from tests.security_helpers import TEST_KEY


def test_startup_creates_no_database_and_unlock_creates_it_with_one_backup(tmp_path: Path, monkeypatch):
    """Starting the app creates neither the database nor a backup; unlocking creates both."""
    import backend.database as db_module
    import backend.main as main_module

    test_db_path = tmp_path / "data" / "newmoney.db"
    test_backups_dir = tmp_path / "backups"
    monkeypatch.setattr(db_module, "DB_PATH", test_db_path)
    monkeypatch.setattr(db_module, "DATA_DIR", test_db_path.parent)
    monkeypatch.setattr(db_module, "BACKUPS_DIR", test_backups_dir)
    monkeypatch.setattr(db_module, "IMPORTS_DIR", tmp_path / "imports")
    monkeypatch.setattr(security_state, "startup_backup_done", False)
    security_state.lock()

    with TestClient(main_module.app) as client:
        response = client.get("/health")
        assert response.status_code == 200

        assert not test_db_path.exists()
        assert not test_backups_dir.exists() or not any(test_backups_dir.glob("newmoney_*.db"))
        assert security_state.status() == "setup"

        security_state.unlock_with_key(TEST_KEY)

        assert test_db_path.exists()
        assert len(list(test_backups_dir.glob("newmoney_*.db"))) == 1
        assert security_state.status() == "unlocked"


def test_lifespan_cancels_the_idle_watcher_on_shutdown():
    """The watcher task created by the lifespan is finished once the app has shut down."""
    import backend.main as main_module

    with TestClient(main_module.app):
        watcher = main_module.idle_watcher_task
        assert watcher is not None
        assert not watcher.done()

    assert watcher.cancelled()


def test_idle_watcher_survives_a_failing_check(monkeypatch, caplog):
    """An exception in one idle check is logged and the watcher keeps checking."""
    import time

    import backend.main as main_module

    calls = []

    def failing_check() -> bool:
        """Record the call and fail, as a broken lock_if_idle would."""
        calls.append(True)
        raise RuntimeError("boom")

    monkeypatch.setattr(main_module, "IDLE_CHECK_SECONDS", 0.01)
    monkeypatch.setattr(security_state, "lock_if_idle", failing_check)

    with TestClient(main_module.app):
        deadline = time.monotonic() + 5
        while len(calls) < 3 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert not main_module.idle_watcher_task.done()

    assert len(calls) >= 3
    assert "Idle lock check failed" in caplog.text

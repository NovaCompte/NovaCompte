"""Abandoned import analyses: Annuler deletes the cached file, and stale ones are purged."""

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.services import bank_import, import_dispatch
from tests.test_imports_api import SAMPLE_BANK_QIF, account_id, client  # noqa: F401 (fixtures)


def _cache(tmp_path: Path) -> Path:
    return tmp_path / "import_cache"


def _analyze(client: TestClient, account_id: int) -> str:
    response = client.post(
        "/imports/analyze",
        data={"account_id": str(account_id)},
        files={"file": ("releve.qif", SAMPLE_BANK_QIF, "application/octet-stream")},
    )
    assert response.status_code == 200, response.text
    return response.json()["token"]


def test_discard_route_deletes_the_cached_file_and_meta(client, account_id, tmp_path):
    token = _analyze(client, account_id)
    assert sorted(p.name for p in _cache(tmp_path).iterdir()) == [f"{token}.json", f"{token}.qif"]

    response = client.delete(f"/imports/analysis/{token}")

    assert response.status_code == 200
    assert response.json() == {"removed": 2}
    assert list(_cache(tmp_path).iterdir()) == []
    assert client.post("/imports/commit", json={"token": token}).status_code == 404


def test_discard_route_is_harmless_for_unknown_or_malformed_tokens(client, account_id, tmp_path):
    token = _analyze(client, account_id)
    assert client.delete(f"/imports/analysis/{'0' * 32}").json() == {"removed": 0}
    assert client.delete("/imports/analysis/..%2F..%2Fnewmoney").status_code == 404, "not even routed"
    assert client.delete("/imports/analysis/*").json() == {"removed": 0}
    assert len(list(_cache(tmp_path).iterdir())) == 2, "the other analysis is untouched"
    assert token


def test_purge_removes_only_files_older_than_a_day(tmp_path, monkeypatch: pytest.MonkeyPatch):
    folder = _cache(tmp_path)
    folder.mkdir()
    monkeypatch.setattr(bank_import, "cache_dir", lambda: folder)
    old = folder / f"{'a' * 32}.qif"
    fresh = folder / f"{'b' * 32}.qif"
    old.write_text("old")
    fresh.write_text("fresh")
    now = time.time()
    os.utime(old, (now - 25 * 3600, now - 25 * 3600))

    assert import_dispatch.purge_stale_analyses(now=now) == 1
    assert not old.exists() and fresh.exists()


def test_purge_without_cache_folder_does_nothing(tmp_path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(bank_import, "cache_dir", lambda: tmp_path / "missing")
    assert import_dispatch.purge_stale_analyses() == 0
    assert import_dispatch.discard_analysis("a" * 32) == 0


def test_unlock_purges_stale_analyses():
    source = Path("backend/security/state.py").read_text(encoding="utf-8")
    assert "purge_stale_analyses()" in source

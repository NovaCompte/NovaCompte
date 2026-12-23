"""Cleanup of the automatic backups (I-133): keep the newest unnamed ones, never touch named ones."""

from pathlib import Path

import pytest

from backend.services.backup import automatic_backups, prune_automatic_backups
from tests.test_system_api import client, fresh_runtime  # noqa: F401  (fixtures)


def _files(folder: Path, names: list[str]) -> None:
    """Create the files, each one second newer than the previous (the cleanup sorts by file date)."""
    import os

    folder.mkdir(parents=True, exist_ok=True)
    for index, name in enumerate(names):
        path = folder / name
        path.write_bytes(b"x" * 10)
        os.utime(path, (1_700_000_000 + index, 1_700_000_000 + index))


AUTOMATIC = [f"newmoney_202611{day:02d}_120000_000000.db" for day in range(1, 6)]
NAMED = ["newmoney_20261101_090000_000000__export complet.db", "newmoney_20260101_000000_000000__v1.db"]
OTHERS = ["newmoney.keys_20261118_210752_076364.json", "notes.txt", "newmoney_foreign"]


def test_automatic_backups_are_the_unnamed_ones_newest_first(tmp_path: Path):
    _files(tmp_path, AUTOMATIC + NAMED + OTHERS)
    assert [path.name for path in automatic_backups(tmp_path)] == list(reversed(AUTOMATIC))


def test_newest_means_newest_file_date_like_the_list(tmp_path: Path):
    """A file copied back later counts as recent, as it shows on top of the Options list."""
    folder = tmp_path / "backups"
    _files(folder, [AUTOMATIC[1], AUTOMATIC[2], AUTOMATIC[0]])
    assert prune_automatic_backups(folder, keep=1, dry_run=True)["deleted"] == [AUTOMATIC[2], AUTOMATIC[1]]


def test_prune_keeps_the_newest_and_every_named_backup(tmp_path: Path):
    tmp_path = tmp_path / "backups"
    _files(tmp_path, AUTOMATIC + NAMED + OTHERS)
    result = prune_automatic_backups(tmp_path, keep=2)
    assert result == {"kept": 2, "deleted": list(reversed(AUTOMATIC[:3])), "deleted_bytes": 30}
    remaining = sorted(path.name for path in tmp_path.iterdir())
    assert remaining == sorted(AUTOMATIC[3:] + NAMED + OTHERS)


def test_dry_run_deletes_nothing(tmp_path: Path):
    tmp_path = tmp_path / "backups"
    _files(tmp_path, AUTOMATIC)
    result = prune_automatic_backups(tmp_path, keep=1, dry_run=True)
    assert result["kept"] == 1 and len(result["deleted"]) == 4
    assert len(list(tmp_path.iterdir())) == 5


def test_prune_refuses_to_keep_nothing_and_tolerates_a_missing_folder(tmp_path: Path):
    with pytest.raises(ValueError):
        prune_automatic_backups(tmp_path, keep=0)
    assert prune_automatic_backups(tmp_path / "absent", keep=3) == {"kept": 0, "deleted": [], "deleted_bytes": 0}


def test_prune_route(client):  # noqa: F811
    import backend.database as db_module

    _files(db_module.BACKUPS_DIR, AUTOMATIC + NAMED)
    preview = client.post("/backups/prune", json={"keep": 3, "dry_run": True})
    assert preview.status_code == 200 and len(preview.json()["deleted"]) == 2
    assert len(list(db_module.BACKUPS_DIR.glob("newmoney_*.db"))) == 7
    done = client.post("/backups/prune", json={"keep": 3}).json()
    assert done["kept"] == 3 and len(done["deleted"]) == 2
    assert client.post("/backups/prune", json={"keep": 0}).status_code == 422

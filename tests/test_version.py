import re

from fastapi.testclient import TestClient

from backend import platforms, version
from backend.main import app


def test_version_file_is_semver():
    """VERSION holds MAJOR.MINOR.PATCH, optionally followed by a pre-release tag such as -dev."""
    assert re.fullmatch(r"\d+\.\d+\.\d+(-[0-9A-Za-z.]+)?", version.get_version())


def test_missing_version_file_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(version, "VERSION_FILE", tmp_path / "absent")
    version.get_version.cache_clear()
    try:
        assert version.get_version() == "inconnue"
    finally:
        version.get_version.cache_clear()


def test_health_exposes_version():
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "version": version.get_version(),
        "app": "new-money",
        "server_mode": False,
        "update_check": True,
        "source_url": "https://github.com/NovaCompte/NovaCompte",
        "platform": platforms.name(),
    }


def test_changelog_has_an_entry_for_the_current_version():
    """Each released version gets its CHANGELOG section; a -dev version maps to its target."""
    from pathlib import Path

    target = version.get_version().split("-")[0]
    changelog = (Path(__file__).resolve().parent.parent / "docs" / "changelog.md").read_text(encoding="utf-8")
    assert f"## [{target}]" in changelog

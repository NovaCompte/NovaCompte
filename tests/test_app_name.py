"""The visible name is NovaCompte everywhere; the former name stays only where renaming would break something."""

import re
import subprocess
from pathlib import Path

import pytest

from backend import app_settings, platforms
from backend.app_name import APP_NAME, FORMER_NAME

ROOT = Path(__file__).resolve().parent.parent
# Not shipped, or the history of the project.
HISTORY = ("docs/superpowers/", "docs/suivi/", "docs/demo/", "docs/publication/", "docs/changelog.md", ".claude/")
ALLOWED = re.compile(
    r"%APPDATA%\\{1,2}New Money"  # the settings folder, never renamed
    r"|SETTINGS_FOLDER_NAME = \"New Money\""
    r"|\"Roaming\"\)? / \"New Money\""
    r"|\{auto(programs|desktop)\}\\New Money\.lnk"  # shortcuts the installer removes
    r"|versions named New Money"
    r"|anciennement New Money"
    r"|\"New Money\",|and \"New Money\" are former names|« New Money »"  # the release notes checker forbids it
)


def test_the_former_name_is_not_shown_any_more():
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    found = []
    for rel in listed.decode("utf-8").split("\0"):
        if not rel or rel.startswith((*HISTORY, "tests/", "backend/app_name.py")):
            continue
        if FORMER_NAME in rel:
            found.append(rel)
        try:
            lines = (ROOT / rel).read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        found += [f"{rel}:{n}" for n, line in enumerate(lines, start=1) if FORMER_NAME in ALLOWED.sub("", line)]
    assert found == []


@pytest.mark.skipif(platforms.is_mac(), reason="no Mac ever had a folder under the former name")
def test_the_settings_folder_keeps_its_name(monkeypatch, tmp_path):
    """Renaming it would make an installed application forget its data folder and its assistants."""
    monkeypatch.delenv(app_settings.SETTINGS_ENV, raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert app_settings.settings_path() == tmp_path / "New Money" / "settings.json"


@pytest.mark.skipif(platforms.is_mac(), reason="no Mac ever had a folder under the former name")
def test_a_base_left_under_the_former_name_is_suggested_again(monkeypatch, tmp_path):
    monkeypatch.setattr(app_settings, "_documents_folder", lambda: tmp_path)
    assert app_settings.default_data_dir() == tmp_path / APP_NAME
    (tmp_path / FORMER_NAME).mkdir()
    assert app_settings.default_data_dir() == tmp_path / APP_NAME
    (tmp_path / FORMER_NAME / "data").mkdir()
    (tmp_path / FORMER_NAME / "data" / "newmoney.db").write_bytes(b"x")
    assert app_settings.default_data_dir() == tmp_path / FORMER_NAME
    (tmp_path / APP_NAME).mkdir()
    assert app_settings.default_data_dir() == tmp_path / APP_NAME

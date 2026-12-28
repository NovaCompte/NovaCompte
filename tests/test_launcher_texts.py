"""Texts of the launcher in English: nothing left behind, and the language it reads."""

import ast
import re
from pathlib import Path

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from backend import app_settings
from backend.routers.settings import set_setting
from backend.schemas import SettingUpdate
from launcher import texts

LAUNCHER = Path(texts.__file__).parent
FRENCH = re.compile(r"[éèêàçùôî]|\b(le|la|les|un|une|dans|est|votre|pas)\b", re.I)


@pytest.fixture
def settings(tmp_path, monkeypatch):
    """Settings and installer file of an invented computer."""
    monkeypatch.setenv("NEWMONEY_SETTINGS", str(tmp_path / "settings.json"))
    monkeypatch.setattr(app_settings, "INSTALLED_LANGUAGE_FILE", tmp_path / "language.txt")
    return tmp_path


def test_french_without_a_choice(settings):
    assert app_settings.read_language() is None
    assert texts.tr("Quitter") == "Quitter"


def test_installer_choice_then_the_one_made_in_the_application(settings):
    (settings / "language.txt").write_text("en", encoding="ascii")
    assert texts.tr("Quitter") == "Quit"
    app_settings.write_language("fr")
    assert texts.tr("Quitter") == "Quitter"
    app_settings.write_language("de")
    assert app_settings.read_language() == "fr"


@pytest.mark.parametrize("content", ["de", "", "é"])
def test_unusable_installer_file_means_french(settings, content):
    (settings / "language.txt").write_text(content, encoding="utf-8")
    assert app_settings.read_language() is None


def test_setting_route_keeps_the_language_for_the_launcher(settings):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        set_setting("language", SettingUpdate(value="en"), session)
    assert texts.language() == "en"


def test_every_constant_shown_has_its_english():
    """MESSAGE, QUESTION, LABEL and TITLE constants, the menus and the labels given to tr()."""
    shown = set()
    for path in LAUNCHER.glob("*.py"):
        if path.name in ("texts.py", "instance.py"):
            continue  # instance.py speaks to the console, when started from the sources
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                if name.endswith(("_MESSAGE", "_QUESTION", "_LABEL", "_TITLE")) and isinstance(node.value, ast.Constant):
                    shown.add(node.value.value)
                if name == "MENUS":
                    shown |= {n.value for n in ast.walk(node.value) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                              and (FRENCH.search(n.value) or n.value[:1].isupper())}
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "tr" and isinstance(node.args[0], ast.Constant):
                shown.add(node.args[0].value)
    missing = {text for text in shown if isinstance(text, str) and text not in texts.ENGLISH and text != "NovaCompte"}
    assert len(shown) > 30 and missing == set()


def test_translations_keep_the_fields():
    for french, english in texts.ENGLISH.items():
        assert re.findall(r"\{\w+\}", french) == re.findall(r"\{\w+\}", english)

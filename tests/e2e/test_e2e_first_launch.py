"""First launch, forgotten password and several account folders, each on its own server.

These screens (frontend/js/lock.js) are the first thing a new user sees and the only way back
into an encrypted database. The other end-to-end tests skip them: they start on a restored demo
base with an open session.
"""

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest

from scripts.make_demo import build_demo
from tests.e2e import js_coverage
from tests.e2e.conftest import FAST_KDF, PASSWORD, ROOT, _free_port, _wait_until_up
from tests.e2e.serve_offline import RESTART

NEW_PASSWORD = "un-autre-mot-de-passe-de-test"
SCREEN = "#lock-screen"


class Desk:
    """A PC where NovaCompte was just installed: an empty settings file, and a server the test starts and stops."""

    def __init__(self, folder: Path, mode: str) -> None:
        """Keep the files under folder; mode is the option of serve_offline (--stoppable or --launcher)."""
        self.folder, self.mode, self.port = folder, mode, _free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.settings = folder / "settings.json"
        self.process: subprocess.Popen | None = None
        self.closing = False

    def start(self) -> None:
        """Start the server and wait until it answers; under --launcher, a thread starts it again when it asks for it."""
        self._spawn()
        _wait_until_up(self.url, self.process, self.folder / "server.log")
        if self.mode == "--launcher":
            threading.Thread(target=self._keep_alive, daemon=True).start()

    def _spawn(self) -> None:
        env = {**os.environ, "NEWMONEY_SETTINGS": str(self.settings), "PYTHONIOENCODING": "utf-8"}
        if self.mode == "--launcher":
            env["NEWMONEY_LAUNCHER"] = "1"
        with (self.folder / "server.log").open("a", encoding="utf-8") as log:
            self.process = subprocess.Popen([sys.executable, "-m", "tests.e2e.serve_offline", str(self.port), self.mode],
                                            cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)

    def _keep_alive(self) -> None:
        while self.process.wait() == RESTART and not self.closing:
            self._spawn()

    def wait_stopped(self) -> None:
        """Wait for the server to stop by itself, after a route asked for it."""
        assert self.process.wait(timeout=20) == 0

    def close(self) -> None:
        """Stop the server for good."""
        self.closing = True
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=10)


@pytest.fixture
def desk(tmp_path, request):
    """A Desk, in start.bat mode unless the test is parametrized with another one; stopped at the end."""
    made = Desk(tmp_path, getattr(request, "param", "--stoppable"))
    yield made
    made.close()


@pytest.fixture
def screen(browser, desk):
    """A browser page on the desk, without a session; fails the test on a JavaScript error."""
    context = browser.new_context(base_url=desk.url, locale="fr-FR", accept_downloads=True)
    context.set_default_timeout(20_000)
    page = context.new_page()
    js_coverage.watch(page)
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    yield page
    context.close()
    assert not errors, "\n".join(errors)


def _use_folder(desk: Desk, folder: Path) -> None:
    """Skip the folder choice: write the settings file as an earlier version left it."""
    folder.mkdir(parents=True, exist_ok=True)
    desk.settings.write_text(json.dumps({"version": 1, "data_dir": str(folder)}), encoding="utf-8")


def _title(page, text: str) -> None:
    """Wait for the panel with this title on the lock screen."""
    page.locator(SCREEN).get_by_role("heading", name=text).wait_for()


def _button(page, name: str):
    return page.locator(SCREEN).get_by_role("button", name=name, exact=True)


def _passwords(page, *values: str) -> None:
    """Fill the password fields of the panel, in order."""
    fields = page.locator(f"{SCREEN} input[type=password]")
    for index, value in enumerate(values):
        fields.nth(index).fill(value)


def _create_database(page, password: str = PASSWORD) -> str:
    """Go through the three wizard steps and return the recovery key."""
    _button(page, "Commencer").click()
    _passwords(page, password, password)
    _button(page, "Créer ma base chiffrée").click()
    _title(page, "Votre clé de secours")
    key = page.inner_text(f"{SCREEN} code.lock-key").replace("\n", "")
    page.locator(SCREEN).get_by_label("J'ai mis ma clé de secours en lieu sûr").check()
    page.fill(f"{SCREEN} input.lock-key-input, {SCREEN} .lock-key-input input", "-".join(key.split("-")[:4]).lower())
    _button(page, "Continuer").click()
    page.wait_for_selector(SCREEN, state="hidden")
    return key


def _add_account(page, name: str) -> None:
    """Create an account through the API with the session of the page, as a mark of the open database."""
    answer = page.request.post("/accounts", data={"name": name, "type": "courant", "opening_date": "2026-01-01"})
    assert answer.ok, answer.text()


def _accounts(page) -> list[str]:
    return [account["name"] for account in page.request.get("/accounts").json()]


def test_first_launch_from_the_folder_choice_to_the_application(desk, screen):
    """New PC, start.bat: choose the folder, start again, set the password, keep the key, get in."""
    desk.start()
    screen.goto("/")
    _title(screen, "Où ranger vos données ?")
    chosen = desk.folder / "Mes comptes"
    screen.locator(SCREEN).get_by_label("Dossier des données").fill(str(chosen))
    _button(screen, "Utiliser ce dossier").click()
    _title(screen, "Relancez NovaCompte")
    desk.wait_stopped()
    desk.start()
    _button(screen, "Recharger").click()

    _title(screen, "Bienvenue dans NovaCompte")
    _button(screen, "Commencer").click()
    _passwords(screen, "court", "court")
    _button(screen, "Créer ma base chiffrée").click()
    assert screen.locator(f"{SCREEN} .lock-message").first.inner_text().strip()
    _passwords(screen, PASSWORD, PASSWORD + "x")
    _button(screen, "Créer ma base chiffrée").click()
    assert not (chosen / "data" / "newmoney.db").exists()  # nothing is created on a typing mistake

    _passwords(screen, PASSWORD, PASSWORD)
    _button(screen, "Créer ma base chiffrée").click()
    _title(screen, "Votre clé de secours")
    key = screen.inner_text(f"{SCREEN} code.lock-key").replace("\n", "")
    with screen.expect_download() as download:
        _button(screen, "Télécharger en .txt").click()
    assert key in Path(download.value.path()).read_text(encoding="utf-8")

    # The key is shown once: the way out stays shut until it is put away AND typed again.
    control = screen.locator(SCREEN).get_by_label("Pour confirmer, saisissez les 4 premiers groupes")
    screen.locator(SCREEN).get_by_label("J'ai mis ma clé de secours en lieu sûr").check()
    control.fill("AAAA-AAAA-AAAA-AAAA")
    assert _button(screen, "Continuer").is_disabled()
    assert "ne correspond pas" in screen.inner_text(SCREEN)
    control.fill(" ".join(key.split("-")[:4]).lower())
    _button(screen, "Continuer").click()
    screen.wait_for_selector(SCREEN, state="hidden")
    assert _accounts(screen) == []
    # Encrypted from the first byte: SQLite's clear header is absent.
    assert not (chosen / "data" / "newmoney.db").read_bytes().startswith(b"SQLite format 3")


def test_forgotten_password_is_replaced_with_the_recovery_key(desk, screen):
    """The key typed in lowercase without dashes opens the same data; the old password no longer does."""
    _use_folder(desk, desk.folder / "comptes")
    desk.start()
    screen.goto("/")
    key = _create_database(screen)
    _add_account(screen, "Compte témoin")
    screen.click("#lock-button")
    _title(screen, "NovaCompte est verrouillé")

    _button(screen, "Mot de passe oublié ?").click()
    _title(screen, "Mot de passe oublié")
    screen.locator(SCREEN).get_by_label("Clé de secours").fill(key.replace("-", "").lower())
    _passwords(screen, NEW_PASSWORD, NEW_PASSWORD)
    _button(screen, "Rouvrir avec la clé de secours").click()
    screen.wait_for_selector(SCREEN, state="hidden")
    assert _accounts(screen) == ["Compte témoin"]

    screen.click("#lock-button")
    _title(screen, "NovaCompte est verrouillé")
    assert httpx.post(f"{desk.url}/security/unlock", json={"password": PASSWORD}, headers={"Origin": desk.url}).status_code == 401


def test_full_export_is_restored_at_first_launch(desk, screen):
    """A wrong password says so and restores nothing; the right one brings the accounts back."""
    data = desk.folder / "comptes"
    _use_folder(desk, data)
    archive = desk.folder / "export.zip"
    build_demo(archive, PASSWORD, kdf_params=FAST_KDF)
    desk.start()
    screen.goto("/")
    _button(screen, "Restaurer un export complet").click()
    screen.set_input_files(f"{SCREEN} input[type=file]", str(archive))
    _passwords(screen, "pas-le-bon-mot-de-passe")
    _button(screen, "Restaurer cet export").click()
    screen.locator(f"{SCREEN} .lock-message", has_text=re.compile("mot de passe", re.IGNORECASE)).wait_for()
    assert not (data / "data" / "newmoney.db").exists()

    submit = _button(screen, "Restaurer cet export")
    _wait_enabled(submit)  # a wrong password makes the next attempt wait
    _passwords(screen, PASSWORD)
    submit.click()
    screen.wait_for_selector(SCREEN, state="hidden")
    assert len(_accounts(screen)) > 3


def _wait_enabled(button) -> None:
    """Wait for the button to be clickable again after the delay that follows a wrong password."""
    deadline = time.monotonic() + 15
    while not button.is_enabled():
        assert time.monotonic() < deadline, "the button stays disabled"
        time.sleep(0.1)


def test_database_file_is_adopted_with_its_recovery_key(desk, screen):
    """"J'ai déjà une base": the file of another folder, its key and a new password."""
    first = desk.folder / "ancien"
    _use_folder(desk, first)
    desk.start()
    screen.goto("/")
    key = _create_database(screen)
    _add_account(screen, "Venu de loin")
    screen.click("#lock-button")
    _title(screen, "NovaCompte est verrouillé")
    desk.close()

    _use_folder(desk, desk.folder / "nouveau")
    desk.start()
    screen.goto("/")
    _button(screen, "J'ai déjà une base").click()
    screen.set_input_files(f"{SCREEN} input[type=file]", str(first / "data" / "newmoney.db"))
    screen.locator(SCREEN).get_by_label("Clé de secours de cette base").fill(key)
    _passwords(screen, NEW_PASSWORD, NEW_PASSWORD)
    _button(screen, "Importer cette base").click()
    screen.wait_for_selector(SCREEN, state="hidden")
    assert _accounts(screen) == ["Venu de loin"]


@pytest.mark.parametrize("desk", ["--launcher"], indirect=True)
def test_second_folder_has_its_own_data_and_the_first_one_opens_again(desk, screen):
    """Installed application: each change restarts the server and the page follows by itself."""
    _use_folder(desk, desk.folder / "Perso")
    desk.start()
    screen.goto("/")
    _create_database(screen)
    _add_account(screen, "Compte perso")
    screen.click("#lock-button")
    _title(screen, "NovaCompte est verrouillé")

    _button(screen, "Changer de dossier").click()
    _button(screen, "Nouveau dossier").click()
    screen.locator(SCREEN).get_by_label("Nom du dossier").fill("Association")
    screen.locator(SCREEN).get_by_label("Emplacement").fill(str(desk.folder / "Asso"))
    _button(screen, "Créer et ouvrir").click()
    _title(screen, "Bienvenue dans NovaCompte")
    _create_database(screen, NEW_PASSWORD)
    assert _accounts(screen) == []
    screen.wait_for_function("document.title === 'Association - NovaCompte'")

    screen.click("#lock-button")
    _title(screen, "NovaCompte est verrouillé")
    _button(screen, "Ouvrir Perso").click()
    screen.locator(SCREEN).get_by_text("Dossier : Perso").wait_for()
    _passwords(screen, PASSWORD)
    _button(screen, "Déverrouiller").click()
    screen.wait_for_selector(SCREEN, state="hidden")
    assert _accounts(screen) == ["Compte perso"]


def test_english_chosen_on_the_first_screen_then_french_on_the_lock_screen(desk, screen):
    """French first; the choice reaches the base, the settings file read by the launcher, and a new browser."""
    _use_folder(desk, desk.folder / "comptes")
    desk.start()
    screen.goto("/")
    _title(screen, "Bienvenue dans NovaCompte")
    assert _button(screen, "Français").get_attribute("aria-pressed") == "true"
    _button(screen, "English").click()
    _title(screen, "Welcome to NovaCompte")

    _button(screen, "Start").click()
    _passwords(screen, PASSWORD, PASSWORD)
    _button(screen, "Create my encrypted database").click()
    _title(screen, "Your recovery key")
    assert _button(screen, "Français").count() == 0  # a reload would lose the key, shown once
    key = screen.inner_text(f"{SCREEN} code.lock-key").replace("\n", "")
    screen.locator(f"{SCREEN} input[type=checkbox]").check()
    screen.fill(f"{SCREEN} input.lock-key-input, {SCREEN} .lock-key-input input", "-".join(key.split("-")[:4]))
    _button(screen, "Continue").click()
    screen.wait_for_selector(SCREEN, state="hidden")
    screen.wait_for_function("window.api?.getSetting('language').then((setting) => setting.value === 'en')")
    assert json.loads(desk.settings.read_text(encoding="utf-8"))["language"] == "en"

    # A browser that never opened NovaCompte takes the language of the computer.
    other = screen.context.browser.new_context(base_url=desk.url, locale="fr-FR")
    fresh = other.new_page()
    fresh.goto("/")
    fresh.locator(SCREEN).get_by_role("heading", name="Session expired").wait_for()
    other.close()

    screen.click("#lock-button")
    _title(screen, "NovaCompte is locked")
    _button(screen, "Français").click()
    _title(screen, "NovaCompte est verrouillé")
    _passwords(screen, PASSWORD)
    _button(screen, "Déverrouiller").click()
    screen.wait_for_selector(SCREEN, state="hidden")
    screen.wait_for_function("window.api?.getSetting('language').then((setting) => setting.value === 'fr')")
    assert screen.evaluate("document.documentElement.lang") == "fr"

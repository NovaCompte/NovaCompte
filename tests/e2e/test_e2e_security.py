"""Options > Sécurité, the account folders, the data folder and the lock screen, each on its own server.

These screens change the password, move or delete data folders and lock the application, so no
test here touches the shared server: each one starts its own (installed application mode, which
restarts by itself) on a new encrypted base in a scratch folder, with a scratch settings file.
"""

import re
import shutil
import sqlite3
import time
from pathlib import Path

import pytest

from tests.e2e import js_coverage
from tests.e2e.conftest import DESKTOP, PASSWORD, open_tab, settled
from tests.e2e.test_e2e_first_launch import (
    NEW_PASSWORD,
    SCREEN,
    Desk,
    _button,
    _title,
    _use_folder,
)


class Own:
    """A server owned by one test, its page (unlocked, on the Summary) and its scratch folder."""

    def __init__(self, desk: Desk, page) -> None:
        """Keep the server, the page and the path of the folder the base is in (self.data)."""
        self.desk, self.page, self.folder = desk, page, desk.folder
        self.data = desk.folder / "Perso"

    def options(self) -> None:
        """Open the Options tab and wait for the folder card to be filled."""
        open_tab(self.page, "options")
        self.page.locator("#security-folders-list table").wait_for()

    def accounts(self) -> list[str]:
        """Names of the accounts of the open database."""
        return [account["name"] for account in self.page.request.get("/accounts").json()]

    def add_account(self, name: str) -> None:
        """Create an account through the API: the mark that tells which database is open."""
        answer = self.page.request.post("/accounts", data={"name": name, "type": "courant", "opening_date": "2026-01-01"})
        assert answer.ok, answer.text()

    def unlock(self, password: str = PASSWORD) -> None:
        """Type the password on the lock screen and wait for the application."""
        self.page.fill(f"{SCREEN} input[type=password]", password)
        self.page.keyboard.press("Enter")
        self.page.wait_for_selector(SCREEN, state="hidden")
        self.page.wait_for_selector("#app-main")

    def status_of_unlock(self, password: str) -> int:
        """HTTP status the server gives to password (200 or 401), leaving the page's session alone."""
        return self.page.request.post("/security/unlock", data={"password": password}).status

    def toast(self, text: str) -> None:
        """Wait for a toast holding text: an earlier toast may still be on screen."""
        self.page.locator("#app-toast.show", has_text=text).wait_for()

    def confirm(self, accept: bool = True) -> str:
        """Answer the confirmation box and return what it asked."""
        self.page.wait_for_selector("#app-dialog[open]")
        text = self.page.inner_text("#app-dialog")
        self.page.click("#app-dialog-confirm" if accept else "#app-dialog-cancel")
        self.page.wait_for_selector("#app-dialog", state="hidden")
        return text


def start_own(browser, folder: Path, mode: str = "--launcher"):
    """Generator of an Own: a new base in folder/Perso, the page unlocked; fails on a JS error or a 500."""
    desk = Desk(folder, mode)
    _use_folder(desk, folder / "Perso")
    context = None
    try:
        desk.start()
        context = browser.new_context(base_url=desk.url, locale="fr-FR", viewport=DESKTOP, accept_downloads=True)
        # As long as the page itself waits for a server that restarts (RESTART_POLL_ATTEMPTS).
        context.set_default_timeout(60_000)
        page = context.new_page()
        js_coverage.watch(page)
        problems: list[str] = []
        page.on("pageerror", lambda error: problems.append(f"JavaScript: {error}"))
        page.on("response", lambda answer: problems.append(f"HTTP {answer.status} {answer.url}")
                if answer.status >= 500 else None)
        answer = page.request.post("/security/setup", data={"password": PASSWORD})
        assert answer.ok, answer.text()
        # Before anything is moved or deleted: this server really runs on the scratch folder.
        served = page.request.get("/security/data-dir/info").json()["data_dir"]
        assert Path(served).resolve() == (folder / "Perso").resolve()
        page.goto("/")
        page.wait_for_selector("#app-main")
        yield Own(desk, page)
        assert not problems, "\n".join(problems)
    finally:
        try:
            if context:
                context.close()
        finally:
            desk.close()  # even when closing the browser fails: a server left running holds its folder


def _rename_when_free(folder: Path, target: Path) -> None:
    """Rename folder, retrying while Windows still holds it for the process that just stopped."""
    deadline = time.monotonic() + 15
    while True:
        try:
            folder.rename(target)
            return
        except PermissionError:
            assert time.monotonic() < deadline, f"{folder} stays in use"
            time.sleep(0.2)


@pytest.fixture
def own(browser, tmp_path):
    """An owned server in installed application mode."""
    yield from start_own(browser, tmp_path)


def test_password_change_refuses_mistakes_then_only_the_new_one_opens(own):
    """Mistakes are refused inline, a wrong guess makes the next one wait, the old password stops opening."""
    page = own.page
    own.options()
    sent: list[str] = []
    page.on("request", lambda request: sent.append(request.url) if request.url.endswith("/security/password") else None)

    def submit(current: str, new: str, confirmation: str) -> None:
        """Fill and send the password form."""
        page.fill("#security-current-password", current)
        page.fill("#security-new-password", new)
        page.fill("#security-confirm-password", confirmation)
        page.click("#security-password-submit")

    message = page.locator("#security-password-message")
    for values, expected in (
        (("", NEW_PASSWORD, NEW_PASSWORD), "Saisissez votre mot de passe actuel"),
        ((PASSWORD, "court", "court"), "au moins 12 caractères"),
        ((PASSWORD, NEW_PASSWORD, NEW_PASSWORD + "x"), "ne sont pas identiques"),
    ):
        submit(*values)
        assert expected in message.inner_text()
    assert sent == []

    # A wrong current password is an inline error, not the lock screen; the field is emptied.
    submit("pas-le-bon-mot-de-passe", NEW_PASSWORD, NEW_PASSWORD)
    message.filter(has_text="Mot de passe actuel incorrect").wait_for()
    assert page.input_value("#security-current-password") == ""
    assert not page.locator(SCREEN).is_visible()

    # Two failures in a row make the next attempt wait, even with the right password.
    failures = 1
    while failures < 2:
        answer = page.request.post("/security/password",
                                   data={"current_password": "encore-un-mauvais", "new_password": NEW_PASSWORD})
        failures += answer.status == 401
    submit(PASSWORD, NEW_PASSWORD, NEW_PASSWORD)
    message.filter(has_text="Trop d'essais : patientez").wait_for()
    assert page.locator("#security-password-submit").is_disabled()
    page.wait_for_selector("#security-password-submit:not([disabled])")

    submit(PASSWORD, NEW_PASSWORD, NEW_PASSWORD)
    message.filter(has_text="Mot de passe modifié").wait_for()
    assert page.input_value("#security-new-password") == ""

    # The lock screen: the old password is refused, and the guesses that follow have to wait.
    page.click("#security-lock-now")
    _title(page, "NovaCompte est verrouillé")
    note = page.locator(f"{SCREEN} .lock-message")
    button = _button(page, "Déverrouiller")

    def unlock_with(password: str) -> None:
        """Send password from the lock screen."""
        page.fill(f"{SCREEN} input[type=password]", password)
        button.click()

    unlock_with(PASSWORD)
    note.filter(has_text="Mot de passe incorrect").wait_for()
    failures = 1
    while failures < 2:  # a second failure makes the wait long enough to be seen on screen
        failures += own.status_of_unlock("encore-un-mauvais") == 401
    unlock_with(NEW_PASSWORD)
    note.filter(has_text="Trop d'essais : patientez").wait_for()
    assert button.is_disabled()
    note.filter(has_text="patientez").wait_for(state="detached")
    unlock_with(NEW_PASSWORD)
    page.wait_for_selector(SCREEN, state="hidden")


def test_idle_delay_is_validated_and_kept(own):
    """A delay out of range is never sent; a valid one is applied and shown again after a reload."""
    page = own.page
    own.options()
    field, message = page.locator("#security-idle-minutes"), page.locator("#security-idle-message")
    before = page.request.get("/security/status").json()["idle_minutes"]
    field.fill("4")
    field.press("Enter")
    assert "entre 5 et 120 minutes" in message.inner_text()
    assert page.request.get("/security/status").json()["idle_minutes"] == before

    field.fill("7")
    field.press("Enter")
    message.filter(has_text="verrouillage après 7 minutes").wait_for()
    assert page.request.get("/security/status").json()["idle_minutes"] == 7
    page.reload()
    own.options()
    page.wait_for_function("document.getElementById('security-idle-minutes').value === '7'")


def test_lock_from_outside_covers_the_open_page(own):
    """The notification area icon or the idle delay locks the server: the page notices by itself."""
    page = own.page
    own.options()
    page.click("#security-folders-new")
    page.wait_for_selector("#security-folder-form-dialog[open]")
    assert page.request.post("/security/lock").ok
    _title(page, "NovaCompte est verrouillé")
    assert page.locator("dialog[open]").count() == 0
    own.unlock()


def test_new_folder_is_created_from_options_and_the_first_one_opens_again(own):
    """A folder holding a base is refused as new; a new one starts empty and the first stays untouched."""
    page = own.page
    own.add_account("Compte perso")
    own.options()

    page.click("#security-folders-new")
    message = page.locator("#security-folder-form-message")
    page.click("#security-folder-form-submit")
    assert "Indiquez le nom" in message.inner_text()
    page.fill("#security-folder-form-name", "Association")
    # The location proposed follows the name, until one is typed.
    assert page.input_value("#security-folder-form-path").endswith(" - Association")
    page.fill("#security-folder-form-path", str(own.data))
    page.fill("#security-folder-form-name", "Asso")
    assert page.input_value("#security-folder-form-path") == str(own.data)
    page.click("#security-folder-form-submit")
    message.filter(has_text="déjà une base").wait_for()
    page.click("#security-folder-form-cancel")
    assert page.locator("#security-folders-list tbody tr").count() == 1

    page.click("#security-folders-new")
    page.fill("#security-folder-form-name", "Association")
    page.fill("#security-folder-form-path", str(own.folder / "Asso"))
    page.click("#security-folder-form-submit")
    _title(page, "Bienvenue dans NovaCompte")
    assert page.request.post("/security/setup", data={"password": NEW_PASSWORD}).ok
    page.reload()
    page.wait_for_selector("#app-main")
    assert own.accounts() == []

    own.options()
    row = page.locator("#security-folders-list tbody tr", has_text="Perso")
    row.get_by_role("button", name="Ouvrir : Perso").click()
    own.confirm(accept=False)
    assert own.accounts() == []
    row.get_by_role("button", name="Ouvrir : Perso").click()
    own.confirm()
    _title(page, "NovaCompte est verrouillé")
    page.locator(SCREEN).get_by_text("Dossier : Perso").wait_for()
    own.unlock()
    assert own.accounts() == ["Compte perso"]


def test_other_folder_is_renamed_found_again_unlisted_and_deleted_for_good(own):
    """A second base is opened as an existing folder; the first one, then closed, goes through every row action."""
    page = own.page
    own.add_account("Ancien compte")
    archive = own.folder / "Archives"
    shutil.copytree(own.data / "data", archive / "data")

    own.options()
    page.click("#security-folders-existing")
    message = page.locator("#security-folder-form-message")
    page.fill("#security-folder-form-path", str(own.folder / "vide"))
    page.click("#security-folder-form-submit")
    message.filter(has_text="Aucune base NovaCompte").wait_for()
    page.fill("#security-folder-form-path", str(archive))
    page.click("#security-folder-form-submit")
    _title(page, "NovaCompte est verrouillé")
    own.unlock()
    # The open folder gets its own password: the other one keeps the first.
    assert page.request.post("/security/password",
                             data={"current_password": PASSWORD, "new_password": NEW_PASSWORD}).status == 204
    own.options()
    rows = page.locator("#security-folders-list tbody tr")
    assert rows.count() == 2

    page.get_by_role("button", name="Renommer : Perso").click()
    page.wait_for_selector("#app-dialog[open]")
    page.fill("#app-dialog-input", "Archives")  # already the name of the other one
    page.click("#app-dialog-confirm")
    page.locator("#security-folders-message.err").wait_for()
    page.get_by_role("button", name="Renommer : Perso").click()
    page.fill("#app-dialog-input", "Vieux comptes")
    page.click("#app-dialog-confirm")
    own.toast("Dossier renommé")

    moved = own.folder / "Perso déplacé"
    own.data.rename(moved)
    page.reload()
    own.options()
    missing = rows.filter(has_text="Vieux comptes")
    assert "Introuvable" in missing.inner_text()
    assert missing.get_by_role("button", name=re.compile("Supprimer|^Ouvrir")).count() == 0
    missing.get_by_role("button", name="Retrouver : Vieux comptes").click()
    page.fill("#security-folder-form-path", str(own.folder / "vide"))
    page.click("#security-folder-form-submit")
    message.filter(has_text="Aucune base").wait_for()
    page.fill("#security-folder-form-path", str(moved))
    page.click("#security-folder-form-submit")
    own.toast("Dossier retrouvé")
    assert "Introuvable" not in rows.filter(has_text="Vieux comptes").inner_text()

    delete = page.get_by_role("button", name="Supprimer définitivement : Vieux comptes")
    dialog = page.locator("#security-folder-delete-dialog")
    submit = page.locator("#security-folder-delete-submit")
    # A file of the user's own blocks the deletion, whatever is typed.
    (moved / "photos.txt").write_text("à garder", encoding="utf-8")
    delete.click()
    dialog.get_by_text("photos.txt").wait_for()
    page.fill("#security-folder-delete-name", "Vieux comptes")
    assert submit.is_disabled()
    page.click("#security-folder-delete-cancel")
    (moved / "photos.txt").unlink()

    delete.click()
    dialog.get_by_text("pas celui du dossier ouvert").wait_for()
    page.fill("#security-folder-delete-name", "vieux comptes")
    assert submit.is_disabled()
    page.fill("#security-folder-delete-name", "Vieux comptes")
    submit.click()
    assert "Saisissez le mot de passe" in page.inner_text("#security-folder-delete-message")
    page.fill("#security-folder-delete-password", NEW_PASSWORD)  # the open folder's, not this one's
    submit.click()
    page.locator("#security-folder-delete-message", has_text="Mot de passe incorrect").wait_for()
    assert (moved / "data" / "newmoney.db").exists()
    page.fill("#security-folder-delete-password", PASSWORD)
    submit.click()
    # A wrong password makes the next attempt wait, here as on the lock screen.
    done = page.locator("#app-toast.show", has_text="Dossier supprimé")
    wait = page.locator("#security-folder-delete-message", has_text="patientez")
    done.or_(wait).first.wait_for()
    if not done.is_visible():
        assert moved.exists()
        page.wait_for_selector("#security-folder-delete-submit:not([disabled])")
        submit.click()
        done.wait_for()
    assert not moved.exists()
    assert rows.count() == 1
    assert own.accounts() == ["Ancien compte"]


def test_folder_is_taken_off_the_list_then_the_open_one_is_deleted(own):
    """Unlisting keeps the files; deleting the only listed folder leads back to the first launch."""
    page = own.page
    own.add_account("Compte à effacer")
    other = own.folder / "Autre"
    shutil.copytree(own.data / "data", other / "data")
    own.options()
    page.click("#security-folders-existing")
    page.fill("#security-folder-form-path", str(other))
    page.click("#security-folder-form-submit")
    _title(page, "NovaCompte est verrouillé")
    own.unlock()
    own.options()

    page.get_by_role("button", name="Retirer de la liste : Perso").click()
    assert str(own.data) in own.confirm(accept=False)
    assert page.locator("#security-folders-list tbody tr").count() == 2
    page.get_by_role("button", name="Retirer de la liste : Perso").click()
    own.confirm()
    own.toast("Dossier retiré de la liste")
    assert [folder["name"] for folder in page.request.get("/security/folders").json()["folders"]] == ["Autre"]
    assert (own.data / "data" / "newmoney.db").exists()

    page.get_by_role("button", name="Supprimer définitivement : Autre").click()
    page.locator("#security-folder-delete-password").wait_for()
    page.fill("#security-folder-delete-name", "Autre")
    page.fill("#security-folder-delete-password", PASSWORD)
    page.click("#security-folder-delete-submit")
    # No folder is left: NovaCompte restarts on the first launch.
    _title(page, "Où ranger vos données ?")
    assert not other.exists()
    assert (own.data / "data" / "newmoney.db").exists()


def test_data_folder_is_moved_then_the_old_one_deleted(own):
    """The move copies and keeps the original, whose deletion is refused while it holds anything else."""
    page = own.page
    own.add_account("Compte déplacé")
    own.options()
    target = own.folder / "Nouveau dossier"
    page.click("#security-datadir-change")
    page.click("#security-datadir-cancel")
    assert not page.locator("#security-datadir-form").is_visible()

    page.click("#security-datadir-change")
    message = page.locator("#security-datadir-message")
    page.click("#security-datadir-submit")
    assert "Indiquez le chemin complet" in message.inner_text()

    # The folder dialog of Windows is answered by the test: nothing opens on this computer.
    picked = {"path": str(own.data / "dedans")}
    page.route("**/security/pick-folder", lambda route: route.fulfill(json=picked))
    page.get_by_role("button", name="Parcourir...").filter(visible=True).click()
    page.wait_for_function("document.getElementById('security-datadir-path').value !== ''")
    page.click("#security-datadir-submit")
    own.confirm()
    message.filter(has_text=re.compile("dossier", re.IGNORECASE)).filter(has_not_text="Copie").wait_for()
    assert "err" in message.get_attribute("class")

    page.fill("#security-datadir-path", str(target))
    page.click("#security-datadir-submit")
    own.confirm(accept=False)
    assert not target.exists()
    page.click("#security-datadir-submit")
    page.evaluate("window.beforeReload = true")
    own.confirm()
    # The server restarts: a password sent before the reload would go to the one that stops.
    page.wait_for_function("window.beforeReload === undefined")
    _title(page, "NovaCompte est verrouillé")
    own.unlock()
    assert own.accounts() == ["Compte déplacé"]
    assert Path(page.request.get("/security/data-dir/info").json()["data_dir"]) == target

    own.options()
    page.locator("#security-datadir-old-path", has_text=str(own.data)).wait_for()
    settled(page)  # the page came back on this tab: the card is filled twice, and the second time clears the box
    delete = page.locator("#security-datadir-old-delete")
    assert delete.is_disabled()
    page.check("#security-datadir-old-check")
    stray = own.data / "à moi.txt"
    stray.write_text("à garder", encoding="utf-8")
    delete.click()
    own.confirm()
    page.locator("#security-datadir-old-message.err", has_text="à moi.txt").wait_for()
    assert (own.data / "data" / "newmoney.db").exists()
    stray.unlink()
    delete.click()
    own.confirm()
    own.toast("Ancien dossier supprimé")
    assert not own.data.exists()
    assert (target / "data" / "newmoney.db").exists()


def test_only_the_ticked_plaintext_copies_are_deleted(own):
    """Cancelling deletes nothing; confirming deletes the ticked copy and no other."""
    page = own.page
    backups = own.data / "backups"
    backups.mkdir(exist_ok=True)
    names = ["newmoney_20250101_000000_000001.db", "newmoney_20250102_000000_000002.db"]
    for name in names:
        connection = sqlite3.connect(backups / name)
        connection.execute("CREATE TABLE copie (x)")
        connection.commit()
        connection.close()
    own.options()
    boxes = page.locator("#security-plaintext-list input")
    boxes.first.wait_for()
    purge = page.locator("#security-plaintext-purge")
    assert boxes.count() == 2 and purge.is_disabled()
    boxes.nth(0).check()
    purge.click()
    assert "1 copie va être supprimée" in own.confirm(accept=False)
    assert (backups / names[0]).exists()
    purge.click()
    own.confirm()
    page.locator("#security-plaintext-message", has_text="1 copie en clair a été supprimée").wait_for()
    assert not (backups / names[0]).exists()
    assert (backups / names[1]).exists()
    assert boxes.count() == 1


def test_all_the_plaintext_copies_are_deleted_at_once(own):
    """ "Tout supprimer" needs no tick, counts every copy (statements too) and still asks first."""
    page = own.page
    backup = own.data / "backups" / "newmoney_20250101_000000_000001.db"
    backup.parent.mkdir(exist_ok=True)
    connection = sqlite3.connect(backup)
    connection.execute("CREATE TABLE copie (x)")
    connection.commit()
    connection.close()
    statement = own.data / "imports" / "20250101_000000_releve.ofx"
    statement.parent.mkdir(exist_ok=True)
    statement.write_text("OFXHEADER:100", encoding="utf-8")
    own.options()
    boxes = page.locator("#security-plaintext-list input")
    boxes.first.wait_for()
    assert boxes.count() == 2
    purge_all = page.locator("#security-plaintext-purge-all")
    purge_all.click(timeout=5000)
    assert "2 copies vont être supprimées" in own.confirm(accept=False)
    assert backup.exists() and statement.exists()
    purge_all.click()
    own.confirm()
    page.locator("#security-plaintext-message", has_text="2 copies en clair ont été supprimées").wait_for()
    assert not backup.exists() and not statement.exists()
    assert boxes.count() == 0 and purge_all.is_disabled()


def test_missing_data_folder_waits_for_it_or_lets_another_be_chosen(own):
    """An unplugged disk: nothing is created in its place; "Réessayer" finds it back, or another one is chosen."""
    page = own.page
    own.desk.close()
    away = own.folder / "disque débranché"
    _rename_when_free(own.data, away)
    own.desk.closing = False
    own.desk.start()
    page.goto("/")
    _title(page, "Dossier de données introuvable")
    assert str(own.data) in page.inner_text(SCREEN)
    _button(page, "Réessayer").click()
    _title(page, "Dossier de données introuvable")
    assert not own.data.exists()

    _button(page, "Choisir un autre dossier").click()
    _title(page, "Où ranger vos données ?")
    field = page.locator(SCREEN).get_by_label("Dossier des données")
    browse = page.locator(SCREEN).get_by_role("button", name="Parcourir...")
    answers = [{"status": 409, "json": {"detail": "Une fenêtre de choix est déjà ouverte"}},
               {"json": {"path": None}},
               {"json": {"path": str(away)}}]
    page.route("**/security/pick-folder", lambda route: route.fulfill(**answers.pop(0)))
    field.fill("saisie en cours")
    browse.click()
    page.locator(SCREEN).get_by_text("déjà ouverte").wait_for()
    browse.click()  # cancelled dialog: what was typed stays
    page.wait_for_function("!document.querySelector('#lock-screen .folder-browse').disabled")
    assert field.input_value() == "saisie en cours"
    browse.click()
    page.wait_for_function("!document.querySelector('#lock-screen .folder-browse').disabled")
    assert field.input_value() == str(away)
    _button(page, "Utiliser ce dossier").click()
    _title(page, "NovaCompte est verrouillé")
    own.unlock()
    assert Path(page.request.get("/security/data-dir/info").json()["data_dir"]) == away

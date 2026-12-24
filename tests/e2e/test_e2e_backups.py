"""Options > Sauvegardes: name, download, prune, and every way to restore, each on its own server.

A restore replaces the whole database and restarts the server, so no test here touches the shared
server (see test_e2e_security.start_own).
"""

import time
import unicodedata
from pathlib import Path

import pytest
from playwright.sync_api import Error as PlaywrightError

from tests.e2e.conftest import PASSWORD, open_tab
from tests.e2e.test_e2e_first_launch import SCREEN, _title
from tests.e2e.test_e2e_security import start_own


@pytest.fixture
def own(browser, tmp_path, request):
    """An owned server, under the installed application unless the test asks for start.bat (--stoppable)."""
    yield from start_own(browser, tmp_path, getattr(request, "param", "--launcher"))


def _backups(own) -> list[dict]:
    """The backups the server lists, newest first."""
    return own.page.request.get("/backups").json()


def _backup(own, label: str = "") -> str:
    """Take a backup through the API and return its file name."""
    answer = own.page.request.post("/backup", data={"label": label})
    assert answer.ok, answer.text()
    return answer.json()["filename"]


def _names(own) -> set[str]:
    return {backup["filename"] for backup in _backups(own)}


def _automatic(own) -> set[str]:
    """Backups without a name; unlocking takes one, so a fresh server already holds one."""
    return {backup["filename"] for backup in _backups(own) if not backup["label"]}


def _show(own) -> None:
    """Open the Options tab and wait for the backup section."""
    open_tab(own.page, "options")
    own.page.locator("#backup-location code").first.wait_for()


def _confirm_and_unlock(own) -> None:
    """Confirm a restore, wait for the page to reload by itself onto the password, and type it.

    The lock screen alone is not enough: a background check can show it while the old server is
    still stopping, and a password sent to that one is lost.
    """
    page = own.page
    page.evaluate("window.beforeReload = true")
    own.confirm()
    page.wait_for_function("window.beforeReload === undefined")
    _title(page, "NovaCompte est verrouillé")
    own.unlock()


def _wait_restarted(own) -> None:
    """Wait until the server went down and answers again, seen from outside the page.

    A server that keeps answering for 15 s restarted between two calls: same rule as the page
    (RESTORE_RESTART_QUIET_ATTEMPTS).
    """
    down, quiet, deadline = False, time.monotonic() + 15, time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            own.page.request.get("/health", timeout=1000)
        except PlaywrightError:
            down = True
        else:
            if down or time.monotonic() > quiet:
                return
        time.sleep(0.02)
    raise AssertionError("the server did not restart")


def test_backup_is_named_renamed_and_downloaded(own):
    """Naming, cancelled and saved renaming, and both ways of downloading the encrypted file."""
    page = own.page
    _show(own)
    page.fill("#backup-label-input", "avant les impôts")
    page.click("#backup-now-button")
    page.locator("#backup-status", has_text="Sauvegarde créée").wait_for()
    assert page.input_value("#backup-label-input") == ""
    [made] = [backup for backup in _backups(own) if backup["label"]]
    assert made["label"] == "avant les impôts"
    row = page.locator("#backup-list li", has=page.locator('.backup-name[title*="__"]'))
    assert row.locator(".backup-name").inner_text() == "avant les impôts"

    rename = row.get_by_role("button", name=f"Nommer {made['filename']}")
    rename.click()
    field = row.locator(".backup-name-input")
    field.fill("abandonné")
    field.press("Escape")
    row.locator(".backup-name", has_text="avant les impôts").wait_for()
    assert made["filename"] in _names(own)
    rename.click()
    field.fill("clôture")
    field.press("Enter")
    row.locator(".backup-name", has_text="clôture").wait_for()
    assert [backup["label"] for backup in _backups(own) if backup["label"]] == ["clôture"]

    # "Exporter la base" takes a fresh backup and saves that very file.
    with page.expect_download() as download:
        page.click("#backup-export-button")
    saved = Path(download.value.path()).read_bytes()
    newest = _backups(own)[0]["filename"]
    assert download.value.suggested_filename == newest
    assert saved == (own.data / "backups" / newest).read_bytes()
    assert not saved.startswith(b"SQLite format 3")

    with page.expect_download() as download:
        row.get_by_role("button", name="Télécharger").click()
    # WebKit gives the accent apart from its letter.
    assert unicodedata.normalize("NFC", download.value.suggested_filename).endswith("__clôture.db")


def test_cleanup_deletes_old_automatic_backups_only(own):
    """Named backups survive the cleanup, which counts and asks before deleting."""
    page = own.page
    named = _backup(own, "à garder")
    newest = [_backup(own) for _ in range(2)][-1]
    assert len(_automatic(own)) == 3  # the two above and the one taken at the first unlock
    _show(own)
    summary = page.locator("#backup-prune-summary")
    summary.filter(has_text="3 sauvegardes automatiques").wait_for()

    page.fill("#backup-prune-keep", "0")
    page.click("#backup-prune-button")
    own.toast("au moins 1")
    page.fill("#backup-prune-keep", "5")
    page.click("#backup-prune-button")
    page.locator("#backup-status", has_text="Rien à nettoyer").wait_for()

    page.fill("#backup-prune-keep", "1")
    page.click("#backup-prune-button")
    assert "2 sauvegardes automatiques" in own.confirm(accept=False)
    assert len(_automatic(own)) == 3
    page.click("#backup-prune-button")
    own.confirm()
    page.locator("#backup-status", has_text="2 sauvegarde(s) supprimée(s)").wait_for()
    assert _names(own) == {named, newest}
    summary.filter(has_text="1 sauvegarde automatique ").wait_for()
    page.reload()
    _show(own)
    assert page.input_value("#backup-prune-keep") == "1"


def test_restoring_a_backup_brings_its_data_back_and_keeps_the_current_one_aside(own):
    """After the restart the old data is back, and the safety copy still holds what was replaced."""
    page = own.page
    own.add_account("Avant")
    filename = _backup(own, "repère")
    own.add_account("Après")
    _show(own)
    restore = page.locator("#backup-list li", has_text="repère").get_by_role("button", name="Restaurer")
    restore.click()
    own.confirm(accept=False)
    assert own.accounts() == ["Avant", "Après"]
    before = _automatic(own)
    restore.click()
    _confirm_and_unlock(own)
    assert own.accounts() == ["Avant"]
    assert filename in _names(own)

    # The safety copy of what was just replaced is among the new backups, and restoring it brings it back.
    safety = min(_automatic(own) - before)
    assert page.request.post(f"/backups/{safety}/restore").ok
    _wait_restarted(own)
    page.reload()
    _title(page, "NovaCompte est verrouillé")
    own.unlock()
    assert own.accounts() == ["Avant", "Après"]


@pytest.mark.parametrize("typed", [PASSWORD, ""])
def test_the_reload_after_a_restore_does_not_erase_the_password_being_typed(own, typed):
    """A background request can bring the lock screen before the page reloads by itself.

    What is typed there stays (unlocking reloads the page anyway); an empty field does not
    prevent the reload.
    """
    page = own.page
    own.add_account("Avant")
    _backup(own, "repère")
    _show(own)
    waiting = [True]
    # The page sees a silent server until the test lets it see the restarted one.
    page.route("**/health", lambda route: route.abort() if waiting[0] else route.continue_())
    page.evaluate("window.beforeReload = true")
    page.locator("#backup-list li", has_text="repère").get_by_role("button", name="Restaurer").click()
    with page.expect_response(lambda answer: answer.url.endswith("/restore") and answer.ok):
        page.click("#app-dialog-confirm")
    _wait_restarted(own)
    page.evaluate("window.api.listAccounts().catch(() => {})")
    _title(page, "NovaCompte est verrouillé")
    page.fill(f"{SCREEN} input[type=password]", typed)
    with page.expect_response("**/health"):
        waiting[0] = False
    if typed:
        page.wait_for_timeout(500)  # the reload, if any, follows the answer at once
        assert page.evaluate("window.beforeReload") is True
        assert page.input_value(f"{SCREEN} input[type=password]") == typed
        page.keyboard.press("Enter")
        page.wait_for_function("window.beforeReload === undefined")
        page.wait_for_selector(SCREEN, state="hidden")
        assert own.accounts() == ["Avant"]
    else:
        page.wait_for_function("window.beforeReload === undefined")
        _title(page, "NovaCompte est verrouillé")


@pytest.mark.parametrize("own", ["--stoppable"], indirect=True)
def test_uploaded_file_is_restored_only_when_it_is_one_of_ours(own, tmp_path):
    """start.bat: after the restore the server stops and the page says to start it again."""
    page = own.page
    own.add_account("Dans le fichier")
    saved = tmp_path / "ma copie.db"
    saved.write_bytes((own.data / "backups" / _backup(own)).read_bytes())
    own.add_account("Ajouté ensuite")
    _show(own)

    page.click("#backup-restore-upload-button")
    own.toast("Choisir un fichier de sauvegarde")
    junk = tmp_path / "photo.db"
    junk.write_bytes(b"ceci n'est pas une base" * 100)
    page.set_input_files("#backup-restore-file", str(junk))
    page.click("#backup-restore-upload-button")
    own.confirm()
    own.toast("Fichier de sauvegarde invalide")
    assert own.accounts() == ["Dans le fichier", "Ajouté ensuite"]

    page.set_input_files("#backup-restore-file", str(saved))
    page.click("#backup-restore-upload-button")
    page.locator("#app-dialog-title", has_text="Remplacer toutes les données").wait_for()
    page.click("#app-dialog-confirm")
    page.locator("#app-dialog-title", has_text="Restauration effectuée").wait_for()
    assert "relancez-le, puis rechargez" in page.inner_text("#app-dialog")
    own.desk.wait_stopped()
    own.desk.start()
    page.reload()
    own.unlock()
    assert own.accounts() == ["Dans le fichier"]


def test_full_export_is_restored_from_options_with_its_own_password(own, tmp_path):
    """A missing file, a missing or a wrong password change nothing; the right one restores the export."""
    page = own.page
    own.add_account("Dans l'export")
    _show(own)
    with page.expect_download() as download:
        page.click("#full-export-button")
    export = tmp_path / "export.zip"
    download.value.save_as(export)
    own.add_account("Ajouté ensuite")

    restore = page.locator("#full-export-restore-button")
    restore.click()
    own.toast("Choisir un fichier d'export complet")
    page.set_input_files("#full-export-restore-file", str(export))
    restore.click()
    own.toast("Saisir le mot de passe")
    page.fill("#full-export-restore-password", "pas-le-bon-mot-de-passe")
    restore.click()
    own.confirm()
    own.toast("Mot de passe incorrect pour cet export")
    assert page.input_value("#full-export-restore-password") == ""
    assert own.accounts() == ["Dans l'export", "Ajouté ensuite"]

    page.fill("#full-export-restore-password", PASSWORD)
    restore.click()
    _confirm_and_unlock(own)
    assert own.accounts() == ["Dans l'export"]

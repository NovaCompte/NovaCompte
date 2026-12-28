"""Account folders in the page: the password screen (frontend/js/lock.js) and Options (frontend/js/security.js).

Static checks on the source, like tests/test_frontend_activity.py: the screen offers the switch,
the restart is announced and shown by the activity indicator, the replaced routes are gone,
the folder names are put in the page as text, and the first-run wizard steps are left untouched.
Options lists the folders in a card with their actions, deletes the open one for good through a
dialog, and the header names the open folder once there are two of them.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK_JS = "frontend/js/lock.js"
SECURITY_JS = "frontend/js/security.js"


def read(relative: str) -> str:
    """Return the text of a file of the repository."""
    return (ROOT / relative).read_text(encoding="utf-8")


def _function(source: str, name: str) -> str:
    """Return the source of a top-level function of the lock.js closure (4-space indent), from its line to its brace."""
    match = re.search(rf"\n    (?:async )?function {name}\(.*?\n    }}\n", source, re.DOTALL)
    assert match, name
    return match.group(0)


# The name the Options tests use: the same extraction, for security.js whose closure has the same indent.
extract_function = _function


def test_lock_screen_offers_to_change_folder():
    source = read(LOCK_JS)
    for needle in ("Changer de dossier", "Nouveau dossier", "Ouvrir un dossier existant",
                   "/security/folders", "/security/folders/open", "function waitForFolder", "function safeFolderName"):
        assert needle in source


def test_the_restart_is_announced_and_tracked():
    source = read(LOCK_JS)
    assert "NovaCompte va redémarrer pour ouvrir" in source and "window.activity.track" in source
    wait = _function(source, "waitForFolder")
    assert "Ouverture de" in wait and "NovaCompte redémarre, patientez quelques secondes." in wait
    # The poll runs in the background (out of the indicator count) and reloads once the folder changed.
    assert "readStatus(true)" in wait and "folder_id" in wait and "finish()" in wait
    assert "NovaCompte s'est arrêté. Relancez-le, puis rechargez cette page." in wait


def test_the_old_routes_are_gone_from_the_frontend():
    for path in ("frontend/js/security.js", "frontend/js/api.js", "frontend/js/lock.js"):
        assert "data-dir/switch" not in read(path) and "data-dir/recent" not in read(path)


def test_folder_line_is_added_once_to_each_password_screen():
    source = read(LOCK_JS)
    for name in ("renderUnlock", "renderRecover", "renderDatabaseMissing", "renderWizardIntro"):
        assert _function(source, name).count("folderLine(") == 1, name
    for name in ("renderChooseFolder", "renderDataDirMissing"):
        assert "appendFolderList(" in _function(source, name), name
    assert "window.newMoneyFolders = { waitForFolder, safeFolderName, formatDay, showFolderName }" in source


def test_folder_names_and_paths_go_in_as_text():
    source = read(LOCK_JS)
    for name in ("folderLine", "renderFolderSwitch", "folderRow", "renderNewFolder", "renderExistingFolder",
                 "changeFolder", "waitForFolder"):
        assert "innerHTML" not in _function(source, name), name
        assert "insertAdjacentHTML" not in _function(source, name), name


def test_the_new_folder_name_is_made_safe_for_a_path():
    safe = _function(read(LOCK_JS), "safeFolderName")
    assert r'[\\/:*?"<>|]' in safe
    assert "[. ]+$" in safe


def test_the_folder_styles_are_opaque():
    css = read("frontend/css/style.css")
    assert ".lock-folder {" in css and ".lock-folder-list {" in css
    block = css[css.index(".lock-folder {"):css.index("/* The printable recovery key sheet")]
    assert "rgba" not in block


def test_waiting_in_vain_offers_a_reload():
    wait = _function(read(LOCK_JS), "waitForFolder")
    gave_up = wait[wait.index("NovaCompte ne redémarre pas"):]
    assert "reloadActions()" in gave_up
    reload = _function(read(LOCK_JS), "reloadActions")
    assert 'makeButton(window.t("Recharger"), "primary")' in reload and "finish()" in reload


# ---- Options ----


def _between(text: str, start: str, end: str) -> str:
    """Return the part of text from start to the first end after it."""
    begin = text.index(start)
    return text[begin:text.index(end, begin)]


def test_options_card_lists_the_folders_with_a_help_button():
    html = read("frontend/index.html")
    assert 'id="security-folders-card"' in html
    assert 'data-help="guide-utilisateur#plusieurs-dossiers-de-comptes"' in html
    assert "security-datadir-recent" not in html and "Ouvrir un autre dossier" not in html
    card = _between(html, 'id="security-folders-card"', 'id="security-datadir-card"')
    # Hidden until the status says this is the computer running NovaCompte; never shown in server mode.
    assert re.search(r'class="card exe-only" id="security-folders-card" hidden', html)
    assert 'id="security-folders-list" aria-busy="true"' in card
    assert 'id="security-folders-new"' in card and "Nouveau dossier" in card
    assert 'id="security-folders-existing"' in card and "Ouvrir un dossier existant" in card


def test_the_options_card_offers_the_actions_of_each_folder():
    source = read(SECURITY_JS)
    row = extract_function(source, "renderFolderRow")
    for label in ("Ouvrir", "Renommer", "Retirer de la liste", "Retrouver", "Supprimer définitivement"):
        assert f'"{label}"' in row, label
    assert "folder.current" in row and "folder.exists" in row
    # The list is a table, marked busy while it loads, and reads the status for the open folder.
    load = extract_function(source, "loadFolders")
    assert 'setAttribute("aria-busy", "true")' in load and 'removeAttribute("aria-busy")' in load
    assert "folder_count" in load and "window.api.listFolders()" in load and '"table"' in source
    opening = extract_function(source, "openListedFolder")
    assert "NovaCompte va redémarrer et la session en cours sera fermée." in opening
    assert "window.newMoneyFolders.waitForFolder(" in opening
    assert "Les fichiers restent dans" in extract_function(source, "unlistFolder")
    assert "window.ui.promptText(" in extract_function(source, "renameFolder")
    assert 'openFolderDialog("relocate", folder)' in extract_function(source, "relocateFolder")
    assert "loadRecentDataDirs" not in source and "openDataDir" not in source


def test_api_has_one_function_per_folder_route():
    source = read("frontend/js/api.js")
    for name, route in (("listFolders", '"/security/folders"'), ("createFolder", '"/security/folders"'),
                        ("openFolder", '"/security/folders/open"'), ("updateFolder", "`/security/folders/${"),
                        ("removeFolder", "`/security/folders/${"), ("folderContents", "/contents`"),
                        ("deleteFolderForever", "/delete-forever`")):
        body = source[source.index(f"function {name}("):]
        body = body[:body.index("\n}\n")]
        assert route in body, name
        assert f"    {name}," in source, name


def test_the_delete_dialog_asks_for_the_name_and_the_password_and_offers_the_export():
    html = read("frontend/index.html")
    dialog = _between(html, '<dialog class="dialog dialog-wide" id="security-folder-delete-dialog"', "</dialog>")
    assert 'type="password"' in dialog and 'id="security-folder-delete-name"' in dialog
    assert "Faire un export complet d'abord" in dialog
    assert "Cette suppression est définitive : rien ne passe par la corbeille." in dialog
    assert re.search(r'class="primary danger" id="security-folder-delete-submit" disabled>Supprimer définitivement<', dialog)
    source = read(SECURITY_JS)
    opening = extract_function(source, "openDeleteForever")
    assert "window.api.folderContents(" in opening and "Les autres dossiers ne sont pas touchés" in source
    assert "foreign" in source and "network" in opening
    # The button only works once the exact name is typed; nothing foreign may be in the folder.
    assert ".trim() === folder.name" in source
    submit = extract_function(source, "submitDeleteForever")
    assert "window.api.deleteFolderForever(" in submit and "window.activity.track(" in submit
    assert "startCooldown(" in submit and "retry_after" in submit and "WRONG_PASSWORD_MESSAGE" in submit
    assert "window.newMoneyFolders.waitForFolder(" in submit
    # Past the lock of the server a refusal leaves no session: the dialog says so, then the lock screen comes back.
    assert "sessionLost" in submit and "window.lock.show()" in source
    assert 'byId("full-export-button").click()' in source


def test_a_folder_that_is_not_open_can_be_deleted_for_good_from_its_row():
    row = extract_function(read(SECURITY_JS), "renderFolderRow")
    present = row[row.index("} else if (folder.exists) {"):row.index("} else {", row.index("} else if (folder.exists) {"))]
    assert '"Supprimer définitivement"' in present and "openDeleteForever(folder)" in present and '"danger"' in present
    assert '"Retirer de la liste"' in row
    missing = row[row.index("} else {", row.index("} else if (folder.exists) {")):]
    assert "Supprimer définitivement" not in missing


def test_the_delete_dialog_follows_the_confirmation_the_server_asks_for():
    source = read(SECURITY_JS)
    opening = extract_function(source, "openDeleteForever")
    # The export only makes sense for the open folder; the password field and the confirm button follow the server.
    assert "security-folder-delete-export" in opening and "folder.current" in opening
    assert "applyDeleteConfirmation(" in opening
    apply = extract_function(source, "applyDeleteConfirmation")
    for value in ('"open"', '"password"', '"name"', '"impossible"'):
        assert value in apply, value
    assert "le mot de passe de ce dossier" in apply
    assert "security-folder-delete-password-field" in apply and ".hidden" in apply
    assert "security-folder-delete-submit" in apply and "contents.refusal" in apply
    assert "innerHTML" not in apply
    html = read("frontend/index.html")
    dialog = _between(html, '<dialog class="dialog dialog-wide" id="security-folder-delete-dialog"', "</dialog>")
    assert 'id="security-folder-delete-password-field"' in dialog
    assert 'id="security-folder-delete-intro"' in dialog


def test_deleting_another_folder_reloads_the_card_without_a_restart():
    submit = extract_function(read(SECURITY_JS), "submitDeleteForever")
    assert "answer.restart === false" in submit
    after = submit[submit.index("answer.restart === false"):]
    after = after[:after.index("window.newMoneyFolders.waitForFolder(")]
    assert "dialog.close()" in after and "await loadFolders()" in after and 'window.showToast(window.t("Dossier supprimé"))' in after
    # A folder that is never initialised has no password to type.
    assert "deleteState.needsPassword" in submit


def test_the_delete_texts_have_no_dash_or_emoji():
    source = read(SECURITY_JS)
    for name in ("openDeleteForever", "applyDeleteConfirmation", "submitDeleteForever"):
        body = extract_function(source, name)
        assert "—" not in body and "–" not in body, name
        assert not re.search("[\U0001F300-\U0001FAFF☀-➿]", body), name


def test_the_folder_name_is_written_as_text_never_as_html():
    source = read("frontend/js/security.js")
    assert "innerHTML" not in extract_function(source, "renderFolderRow")
    for name in ("loadFolders", "openDeleteForever", "showDeleteContents", "openFolderDialog", "unlistFolder",
                 "applyDeleteConfirmation"):
        assert "innerHTML" not in extract_function(source, name), name
    assert "innerHTML" not in _function(read(LOCK_JS), "showFolderName")


def test_the_header_names_the_folder_from_two_folders():
    source = read(LOCK_JS)
    show = _function(source, "showFolderName")
    assert "folder_count >= 2" in show and "document.title" in show and " - NovaCompte" in show
    assert '"brand-folder"' in show and ".textContent = " in show
    assert ".brand-name" in show and ".mobile-title" in show
    assert "showFolderName(info)" in _function(source, "init")
    assert "window.newMoneyFolders.showFolderName(" in read(SECURITY_JS)


def test_claude_card_says_the_connection_covers_every_folder():
    html = read("frontend/index.html")
    line = "La connexion d'un assistant vaut pour tous les dossiers de cet ordinateur ; l'activation se fait dossier par dossier."
    assert re.search(r'<p class="mcp-hint exe-only"[^>]*>' + re.escape(line) + "</p>", html)
    options = read("frontend/js/options.js")
    assert "L'ancien jeton cessera de marcher dans tous les dossiers." in options
    # Server mode has one folder: the sentence is left out there, like the card line.
    assert 'document.body.classList.contains("server-mode")' in options


def test_no_rgba_in_the_new_styles():
    css = read("frontend/css/style.css")
    rules = [(selector, body) for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
             if ".folder-" in selector or ".brand-folder" in selector]
    assert any(".brand-folder" in selector for selector, _ in rules)
    assert any(".folder-table" in selector for selector, _ in rules)
    for selector, body in rules:
        assert "rgba" not in body, selector.strip()


def test_the_locked_screen_lists_the_other_folders_under_the_password():
    """From two folders, the password screen shows the other folders directly (one click to open one)."""
    unlock = _function(read(LOCK_JS), "renderUnlock")
    assert "folder_count >= 2" in unlock
    assert 'appendFolderList(body, currentStatus, window.t("Ou ouvrez un autre dossier :"))' in unlock
    assert unlock.index("body.appendChild(form)") < unlock.index("appendFolderList(")


def test_a_partial_deletion_of_another_folder_reloads_the_card():
    submit = extract_function(read(SECURITY_JS), "submitDeleteForever")
    assert "!folder.current && result.status >= 500" in submit
    after = submit[submit.index("!folder.current && result.status >= 500"):]
    assert "await loadFolders()" in after[:after.index("}")]

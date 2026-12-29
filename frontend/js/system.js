/**
 * Backups section of the Options page: create a backup, export the database (download a
 * backup), list backups, restore one or an uploaded file, show where the files are, and the
 * full export (one zip with everything) with its restore.
 */

/**
 * Human-readable file size ("512 o", "4,2 Mo").
 * @param {number} bytes
 * @returns {string}
 */
function formatBackupSize(bytes) {
    if (bytes < 1024) {
        return `${bytes} o`;
    }
    const units = [window.t("Ko"), window.t("Mo"), window.t("Go")];
    let value = bytes / 1024;
    let unit = 0;
    while (value >= 1024 && unit < units.length - 1) {
        value /= 1024;
        unit += 1;
    }
    return `${value.toLocaleString(window.i18n.locale, { maximumFractionDigits: 1 })} ${units[unit]}`;
}

/**
 * Show a backup timestamp as DD/MM/YYYY HH:MM when it is an ISO datetime, unchanged otherwise.
 * @param {string} createdAt value sent by GET /system/backups
 * @returns {string}
 */
function formatBackupDate(createdAt) {
    const match = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec(String(createdAt));
    return match ? `${match[3]}/${match[2]}/${match[1]} ${match[4]}:${match[5]}` : String(createdAt);
}

const RESTORE_RESTART_POLL_MS = 1000;
const RESTORE_RESTART_POLL_ATTEMPTS = 60;
/** Tries after which a server that answers is taken as restarted even if it never went silent. */
const RESTORE_RESTART_QUIET_ATTEMPTS = 15;

/**
 * Wait for the server to restart after a restore, then reload the page (it shows the lock
 * screen: the new process starts locked). The restart is recognised by the server not
 * answering for a moment, or by it answering again after RESTORE_RESTART_QUIET_ATTEMPTS tries
 * (the restart was quicker than the polling). Same rule as the data folder move (security.js).
 * @returns {Promise<boolean>} false when the server never came back
 */
async function waitForRestoreRestart() {
    let wentDown = false;
    for (let attempt = 1; attempt <= RESTORE_RESTART_POLL_ATTEMPTS; attempt += 1) {
        await new Promise((resolve) => setTimeout(resolve, RESTORE_RESTART_POLL_MS));
        let answered = false;
        try {
            answered = (await fetch("/health", { cache: "no-store" })).ok;
        } catch {
            wentDown = true;
            continue;
        }
        if (answered && (wentDown || attempt >= RESTORE_RESTART_QUIET_ATTEMPTS)) {
            window.lock.reloadUnlessTyping();
            return true;
        }
    }
    return false;
}

/**
 * Ask for confirmation, run a restore, then let NovaCompte restart by itself: the user is
 * told it restarts, and the page reloads once the new server answers. Under start.bat the
 * server stops instead and the answer carries the message asking to relaunch it.
 * @param {string} source what replaces the data, used in the confirmation text
 * @param {function(): Promise<{restart?: boolean, message?: string}>} restore the API call
 * @returns {Promise<void>}
 */
async function confirmAndRestore(source, restore) {
    const confirmed = await window.ui.confirm({
        title: window.t("Remplacer toutes les données ?"),
        message:
            window.t("Cette action va remplacer toutes les données actuelles par {source}. Une sauvegarde de l'état actuel sera créée automatiquement avant. NovaCompte redémarrera ensuite tout seul pour charger les données restaurées.", { source }),
        confirmLabel: window.t("Restaurer"),
        danger: true,
    });
    if (!confirmed) {
        return;
    }
    let result;
    try {
        result = await window.activity.track(restore, window.t("Restauration en cours..."));
    } catch (error) {
        window.showToast(error.message, true);
        return;
    }
    if (result && result.message) {
        await window.ui.alert({
            title: window.t("Restauration effectuée"),
            message: window.t("{message}, puis rechargez cette page.", { message: result.message }),
        });
        return;
    }
    // The restart has already begun: the page reloads by itself, whether or not the box is closed.
    const restarted = window.activity.track(waitForRestoreRestart, window.t("Redémarrage de NovaCompte..."));
    window.ui.alert({
        title: window.t("Restauration réussie"),
        message:
            window.t("Attention : NovaCompte redémarre pour charger les données restaurées. La page se recharge toute seule dans quelques secondes, puis demande votre mot de passe."),
    });
    if (!(await restarted)) {
        window.showToast(window.t("NovaCompte ne redémarre pas : relancez-le, puis rechargez cette page."), true);
    }
}

/**
 * Make the browser save a backup file, as a click on a download link would.
 * @param {string} filename name of a backup of the list
 */
function downloadBackup(filename) {
    const link = document.createElement("a");
    link.href = window.api.backupDownloadUrl(filename);
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
}

/**
 * Show where the database and the backups are on the computer running NovaCompte.
 */
async function renderBackupLocation() {
    const container = document.getElementById("backup-location");
    if (!container) {
        return;
    }
    let location;
    try {
        location = await window.api.getBackupLocation();
    } catch (error) {
        // The section works without it: leave the place empty rather than show an error.
        container.replaceChildren();
        return;
    }
    const line = (label, path) => {
        const row = document.createElement("div");
        row.append(`${label} : `);
        const code = document.createElement("code");
        code.textContent = path;
        row.appendChild(code);
        return row;
    };
    container.replaceChildren(
        line(window.t("Base de données"), location.database_path),
        line(window.t("Dossier des sauvegardes"), location.backups_dir)
    );
}

/**
 * Replace a backup name with a text field: Enter saves the new name (empty removes it),
 * Escape or leaving the field cancels. The name is part of the file name, so the list is
 * redrawn from the server afterwards.
 * @param {HTMLElement} nameElement the name shown in the row
 * @param {{filename: string, label: string|null}} backup the row's backup
 */
function editBackupName(nameElement, backup) {
    const input = document.createElement("input");
    input.type = "text";
    input.className = "backup-name-input";
    input.maxLength = 60;
    input.value = backup.label || "";
    input.placeholder = window.t("Nom de la sauvegarde");
    input.setAttribute("aria-label", window.t("Nom de {filename}", { filename: backup.filename }));
    let finished = false;
    const finish = async (save) => {
        if (finished) {
            return;
        }
        finished = true;
        if (save && input.value.trim() !== (backup.label || "")) {
            try {
                await window.api.renameBackup(backup.filename, input.value);
            } catch (error) {
                window.showToast(error.message, true);
            }
        }
        await renderBackupList();
    };
    input.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
            finish(true);
        } else if (event.key === "Escape") {
            finish(false);
        }
    });
    input.addEventListener("blur", () => finish(false));
    nameElement.replaceChildren(input);
    input.focus();
    input.select();
}

/**
 * Fill #backup-list with the available backups, each with a Telecharger button and a
 * Restaurer button (asks confirmation).
 */
async function renderBackupList() {
    const list = document.getElementById("backup-list");
    if (!list) {
        return;
    }
    let backups;
    try {
        backups = await window.api.listBackups();
    } catch (error) {
        window.showToast(error.message, true);
        return;
    }
    renderPruneSummary(backups);
    list.replaceChildren();
    for (const backup of backups) {
        const item = document.createElement("li");
        const name = document.createElement("span");
        name.className = "backup-name";
        name.textContent = backup.label || backup.filename;
        name.title = backup.filename;
        const renameButton = window.ui.iconButton("pencil", window.t("Nommer {filename}", { filename: backup.filename }), "small");
        renameButton.addEventListener("click", () => editBackupName(name, backup));
        const date = document.createElement("span");
        date.className = "backup-meta";
        date.textContent = formatBackupDate(backup.created_at);
        const size = document.createElement("span");
        size.className = "backup-meta";
        size.textContent = formatBackupSize(backup.size_bytes);
        const downloadButton = window.ui.iconButton("download", window.t("Télécharger {filename}", { filename: backup.filename }), "small");
        downloadButton.addEventListener("click", () => downloadBackup(backup.filename));
        const restoreButton = document.createElement("button");
        restoreButton.type = "button";
        restoreButton.className = "small";
        restoreButton.textContent = window.t("Restaurer");
        restoreButton.addEventListener("click", () =>
            confirmAndRestore(window.t("cette sauvegarde"), () => window.api.restoreBackup(backup.filename))
        );
        item.append(name, renameButton, date, size, downloadButton, restoreButton);
        list.appendChild(item);
    }
}

/** Browser key remembering how many automatic backups the cleanup keeps. */
const BACKUP_PRUNE_KEEP_KEY = "nm.backups.pruneKeep";

/**
 * Say how many automatic (unnamed) backups there are and how much room they take, next to the
 * cleanup button.
 * @param {Array<{label: string|null, size_bytes: number}>} backups the list of GET /backups
 */
function renderPruneSummary(backups) {
    const summary = document.getElementById("backup-prune-summary");
    if (!summary) {
        return;
    }
    const automatic = backups.filter((backup) => !backup.label);
    const bytes = automatic.reduce((sum, backup) => sum + backup.size_bytes, 0);
    summary.textContent = automatic.length === 0
        ? window.t("Aucune sauvegarde automatique.")
        : window.tn(automatic.length, "{count} sauvegarde automatique ({size}).", "{count} sauvegardes automatiques ({size}).", { size: formatBackupSize(bytes) });
}

/**
 * Cleanup of the automatic backups: count what would go (dry run), confirm with the count and
 * the size, then delete. Named backups are never deleted, by the server rule.
 * @param {HTMLButtonElement} button
 */
async function pruneBackups(button) {
    const input = document.getElementById("backup-prune-keep");
    const keep = Number(input.value);
    if (!Number.isInteger(keep) || keep < 1) {
        window.showToast(window.t("Indiquer combien de sauvegardes garder (au moins 1)"), true);
        return;
    }
    try {
        localStorage.setItem(BACKUP_PRUNE_KEEP_KEY, String(keep));
    } catch (error) {
        // Storage unavailable: the number is simply not remembered.
    }
    await window.ui.busy(button, async () => {
        try {
            const preview = await window.api.pruneBackups(keep, true);
            if (preview.deleted.length === 0) {
                document.getElementById("backup-status").textContent =
                    `${window.tn(preview.kept, "Rien à nettoyer : {count} sauvegarde automatique gardée.", "Rien à nettoyer : {count} sauvegardes automatiques gardées.")} ` +
                    window.t("Les sauvegardes nommées ne sont ni comptées ni supprimées.");
                return;
            }
            const count = preview.deleted.length;
            const confirmed = await window.ui.confirm({
                title: window.t("Nettoyer les sauvegardes"),
                message:
                    `${window.tn(count,
                        "{count} sauvegarde automatique ({size}) sera supprimée définitivement.",
                        "{count} sauvegardes automatiques ({size}) seront supprimées définitivement.",
                        { size: formatBackupSize(preview.deleted_bytes) })} ` +
                    window.t("Les {kept} plus récentes et toutes les sauvegardes nommées sont gardées.", { kept: preview.kept }),
                confirmLabel: window.t("Supprimer"),
                danger: true,
            });
            if (!confirmed) {
                return;
            }
            const result = await window.activity.track(window.api.pruneBackups(keep), window.t("Suppression des anciennes sauvegardes..."));
            document.getElementById("backup-status").textContent =
                window.t("{count} sauvegarde(s) supprimée(s), {deleted_bytes} libérés.", { count: result.deleted.length, deleted_bytes: formatBackupSize(result.deleted_bytes) });
            await renderBackupList();
        } catch (error) {
            window.showToast(error.message, true);
        }
    });
}

/**
 * Wire the backup, cleanup and restore-upload buttons, then list the backups.
 */
function initSystemTab() {
    const backupButton = document.getElementById("backup-now-button");
    if (!backupButton) {
        return;
    }
    backupButton.addEventListener("click", () =>
        window.ui.busy(backupButton, async () => {
            try {
                const labelInput = document.getElementById("backup-label-input");
                const backup = await window.activity.track(window.api.createBackup(labelInput.value), window.t("Sauvegarde en cours..."));
                labelInput.value = "";
                document.getElementById("backup-status").textContent = window.t("Sauvegarde créée : {filename}", { filename: backup.filename });
                await renderBackupList();
            } catch (error) {
                window.showToast(error.message, true);
            }
        })
    );

    const exportButton = document.getElementById("backup-export-button");
    exportButton.addEventListener("click", () =>
        window.ui.busy(exportButton, async () => {
            try {
                // A fresh backup first: the file saved is the data as it is right now.
                const labelInput = document.getElementById("backup-label-input");
                const backup = await window.activity.track(window.api.createBackup(labelInput.value), window.t("Sauvegarde en cours..."));
                labelInput.value = "";
                document.getElementById("backup-status").textContent = window.t("Base exportée : {filename}", { filename: backup.filename });
                downloadBackup(backup.filename);
                await renderBackupList();
            } catch (error) {
                window.showToast(error.message, true);
            }
        })
    );

    const pruneButton = document.getElementById("backup-prune-button");
    try {
        const savedKeep = Number(localStorage.getItem(BACKUP_PRUNE_KEEP_KEY));
        if (Number.isInteger(savedKeep) && savedKeep >= 1) {
            document.getElementById("backup-prune-keep").value = String(savedKeep);
        }
    } catch (error) {
        // Storage unavailable: keep the default of 10.
    }
    pruneButton.addEventListener("click", () => pruneBackups(pruneButton));

    document.getElementById("backup-restore-upload-button").addEventListener("click", () => {
        const fileInput = document.getElementById("backup-restore-file");
        const file = fileInput.files[0];
        if (!file) {
            window.showToast(window.t("Choisir un fichier de sauvegarde (.db)"), true);
            return;
        }
        confirmAndRestore(window.t("le fichier envoyé"), () => window.api.restoreBackupUpload(file));
    });

    initFullExport();

    window.onTabShown("tab-options", () => {
        renderBackupList();
        renderBackupLocation();
        renderExportImportsCount();
    });
}

/**
 * Show how many import files exist next to the "files to include" field, and cap the field to it.
 */
async function renderExportImportsCount() {
    const total = document.getElementById("full-export-imports-total");
    const input = document.getElementById("full-export-imports");
    if (!total || !input) {
        return;
    }
    try {
        const { count } = await window.api.getExportImportsCount();
        input.max = String(count);
        total.textContent = window.t("sur {count}", { count });
    } catch (error) {
        total.textContent = "";
    }
}

/**
 * Wire the Export complet card: download the zip with the chosen number of import files,
 * and restore one (file + the password of the export) through confirmAndRestore.
 */
function initFullExport() {
    const exportButton = document.getElementById("full-export-button");
    if (!exportButton) {
        return;
    }
    exportButton.addEventListener("click", () => {
        const imports = Math.max(0, Number.parseInt(document.getElementById("full-export-imports").value, 10) || 0);
        const link = document.createElement("a");
        link.href = window.api.fullExportUrl(imports);
        document.body.appendChild(link);
        link.click();
        link.remove();
        // The server keeps a copy of the base in the backups folder: show it in the list.
        setTimeout(renderBackupList, 1500);
    });

    document.getElementById("full-export-restore-button").addEventListener("click", () => {
        const file = document.getElementById("full-export-restore-file").files[0];
        const passwordInput = document.getElementById("full-export-restore-password");
        if (!file) {
            window.showToast(window.t("Choisir un fichier d'export complet (.zip)"), true);
            return;
        }
        if (!passwordInput.value) {
            window.showToast(window.t("Saisir le mot de passe utilisé au moment de l'export"), true);
            return;
        }
        const password = passwordInput.value;
        passwordInput.value = "";
        confirmAndRestore(window.t("l'export complet choisi"), () => window.api.restoreFullExport(file, password));
    });
}

/**
 * Say, above every screen, that the backup taken at the opening could not be written.
 * The server only tells a browser that holds a session.
 * @returns {Promise<void>}
 */
async function showBackupWarning() {
    const notice = document.getElementById("backup-warning");
    try {
        const response = await fetch("/security/status", { background: true });
        const status = response.ok ? window.i18n.fromServer(await response.json()) : null;
        notice.textContent = status?.backup_warning ?? "";
        notice.hidden = !status?.backup_warning;
    } catch {
        // Server unreachable: the lock screen and the other requests already say it.
    }
}

document.addEventListener("DOMContentLoaded", initSystemTab);
document.addEventListener("DOMContentLoaded", showBackupWarning);

/**
 * Options > Sécurité: change the password, set the idle lock delay, lock now, list the account
 * folders of this computer (open, rename, unlist, find again, new, open existing, delete the open
 * one for good), move the data folder (and delete the old one afterwards), show where the key
 * file is, and list the plaintext copies left (backups, old statement copies) so they can be deleted.
 * Loaded after api.js, lock.js and system.js; the folder changes end with
 * window.newMoneyFolders.waitForFolder (lock.js), which covers the page while NovaCompte restarts.
 *
 * The /security calls go through send(), not through api.js request(): request() opens the lock
 * screen on every 401, and POST /security/password answers 401 for a wrong CURRENT password,
 * which must show an inline error and leave the page as it is. send() opens the lock screen
 * for any other 401 (expired session) and for 423, see lockIfSessionRefused().
 * The folder routes go through window.api (listFolders...), which answers {ok, status, body} the
 * same way and never opens the lock screen: a dialog must close first, see lockIfSessionRefused().
 * Passwords are only read from the form fields when submitted and never stored.
 * Texts are inserted with textContent; folder names and paths are user text.
 */
(function () {
    "use strict";

    const MIN_PASSWORD_LENGTH = 12;
    const MIN_IDLE_MINUTES = 5;
    const MAX_IDLE_MINUTES = 120;
    /** Detail of the 401 sent for a wrong current password (any other 401 means the session ended). */
    const WRONG_PASSWORD_MESSAGE = window.t("Mot de passe actuel incorrect");
    const IDLE_RANGE_MESSAGE = window.t("Le délai doit être compris entre 5 et 120 minutes");
    const SHORT_PASSWORD_MESSAGE = window.t("Le mot de passe doit faire au moins {MIN_PASSWORD_LENGTH} caractères", { MIN_PASSWORD_LENGTH });
    const MISMATCH_MESSAGE = window.t("Les deux mots de passe ne sont pas identiques");
    const INVALID_INPUT_MESSAGE = window.t("Saisie invalide : vérifiez les champs et réessayez");
    const NETWORK_MESSAGE = window.t("NovaCompte ne répond pas : vérifiez que l'application est lancée");
    const RESTART_POLL_MS = 1000;
    const RESTART_POLL_ATTEMPTS = 60;
    /** Tries after which a server that answers is taken as restarted even if it never went silent. */
    const RESTART_QUIET_ATTEMPTS = 15;
    const MOVE_LABEL = window.t("Déplacer mes données");
    /** Longest account folder name the server accepts (app_settings.clean_folder_name). */
    const FOLDER_NAME_MAX = 60;
    const NETWORK_CONFIRM_LABEL = window.t("Utiliser ce dossier quand même");
    const SESSION_CLOSES = window.t("NovaCompte va redémarrer et la session en cours sera fermée.");
    /** Texts of the folder dialog for each mode: a new folder, an existing one, or a missing one found again. */
    const FOLDER_FORM_TEXTS = {
        new: {
            title: window.t("Nouveau dossier"),
            intro:
                `${window.t("Un dossier de comptes à part, avec sa propre base et son propre mot de passe.")} ${SESSION_CLOSES} ` +
                window.t("L'assistant vous guide ensuite pour créer la base ou restaurer un export complet."),
            nameHint: window.t("Par exemple \"Comptes perso\" ou \"Association\", {FOLDER_NAME_MAX} caractères au plus.", { FOLDER_NAME_MAX }),
            pathLabel: window.t("Emplacement"),
            pathHint: window.t("Un dossier vide ou qui n'existe pas encore : il est créé. Cliquez sur Parcourir... pour le choisir, ou collez son chemin complet."),
            submit: window.t("Créer et ouvrir"),
        },
        existing: {
            title: window.t("Ouvrir un dossier existant"),
            intro:
                window.t("Un dossier qui contient déjà une base NovaCompte. Il est ajouté à la liste, puis NovaCompte redémarre dessus et demande son mot de passe ; la session en cours sera fermée."),
            nameHint: window.t("Facultatif : laissé vide, le nom du dossier sur le disque est repris."),
            pathLabel: window.t("Dossier"),
            pathHint: window.t("Cliquez sur Parcourir... pour le choisir, ou collez son chemin complet."),
            submit: window.t("Ouvrir ce dossier"),
        },
        relocate: {
            title: window.t("Retrouver le dossier"),
            intro:
                window.t("Indiquez où sont maintenant les données de ce dossier (disque rebranché sous une autre lettre, dossier renommé ou déplacé). Le dossier choisi doit contenir sa base NovaCompte. Rien n'est déplacé ni ouvert."),
            nameHint: "",
            pathLabel: window.t("Nouvel emplacement"),
            pathHint: window.t("Cliquez sur Parcourir... pour le choisir, ou collez son chemin complet."),
            submit: window.t("Enregistrer"),
        },
    };

    /** Timer of the countdown shown after a 429 answer. */
    let cooldownTimer = null;
    /** The "Parcourir..." button of the data folder form, disabled with the field after a move. */
    let browseButton = null;
    /** Last idle delay known to be saved, put back in the field when a save fails. */
    let savedIdleMinutes = null;
    /**
     * What the folder card last read: the id of the open folder (folder_id of the status, which
     * waitForFolder compares with the restarted server's) and the base of a new folder's location.
     */
    const folderState = { currentId: null, base: "" };
    /**
     * State of the folder dialog: its mode, the folder found again (relocate), whether the
     * location was typed by hand (it then stops following the name) and whether a network folder
     * was confirmed.
     */
    const folderForm = { mode: "new", folder: null, edited: false, confirmNetwork: false };
    /**
     * State of the deletion dialog: the folder to delete (open or not), blocked while its contents
     * are unknown, hold foreign files or its password cannot be checked, needsPassword false for a
     * folder never initialised (its name alone is asked), and sessionLost once a refusal came
     * after the server locked: closing the dialog then brings the lock screen.
     */
    const deleteState = { folder: null, blocked: true, needsPassword: true, sessionLost: false };

    /**
     * Shortcut for document.getElementById.
     * @param {string} id
     * @returns {HTMLElement|null}
     */
    function byId(id) {
        return document.getElementById(id);
    }

    /**
     * Call a /security route without throwing on HTTP errors.
     * @param {string} path
     * @param {{method?: string, body?: object}} [options] body is sent as JSON; the method is GET
     *   unless given
     * @returns {Promise<{ok: boolean, status: number, body: any}>} status 0 when the server cannot be reached
     */
    async function send(path, options = {}) {
        const init = { method: options.method ?? "GET" };
        if (options.body !== undefined) {
            init.headers = { "Content-Type": "application/json" };
            init.body = JSON.stringify(options.body);
        }
        try {
            const response = await fetch(path, init);
            const body = response.status === 204 ? null : window.i18n.fromServer(await response.json().catch(() => null));
            return { ok: response.ok, status: response.status, body };
        } catch {
            return { ok: false, status: 0, body: { detail: NETWORK_MESSAGE } };
        }
    }

    /**
     * Open the lock screen when the answer shows the browser has no usable session: 423 (locked),
     * or 401 other than the wrong-current-password answer of the password change. When the answer
     * came while a dialog is open, the dialog is closed first: a modal dialog stays above the lock
     * screen and would leave it unusable.
     * @param {{status: number, body: any}} result
     * @param {HTMLDialogElement|null} [dialog] dialog to close before the lock screen shows
     * @returns {boolean} true when the lock screen was asked for (the caller then stops)
     */
    function lockIfSessionRefused(result, dialog = null) {
        const wrongPassword = result.status === 401 && result.body && result.body.detail === WRONG_PASSWORD_MESSAGE;
        const refused = result.status === 423 || (result.status === 401 && !wrongPassword);
        if (refused && dialog && dialog.open) {
            dialog.close();
        }
        if (refused && window.lock) {
            window.lock.show();
        }
        return refused;
    }

    /**
     * French message of a failed call: the server detail when it is a string, a generic text when
     * it is pydantic's validation list (422) or absent.
     * @param {{status: number, body: any}} result
     * @param {string} [validationMessage] text for a 422 whose detail is a list
     * @returns {string}
     */
    function errorText(result, validationMessage = INVALID_INPUT_MESSAGE) {
        const detail = result.body ? result.body.detail : null;
        if (typeof detail === "string" && detail) {
            return detail;
        }
        if (Array.isArray(detail) || result.status === 422) {
            return validationMessage;
        }
        return window.t("Erreur inattendue (code {status})", { status: result.status });
    }

    /**
     * Show a message under a field group.
     * @param {HTMLElement|null} node
     * @param {string} text
     * @param {"ok"|"err"|""} [kind=""] colour of the text
     */
    function setMessage(node, text, kind = "") {
        if (!node) {
            return;
        }
        node.textContent = text;
        node.className = "mcp-hint" + (kind ? ` ${kind}` : "");
    }

    /**
     * Show the wait asked by a 429 answer, counting down, and keep the button disabled until it ends.
     * @param {number} seconds whole seconds to wait
     * @param {HTMLElement} message line that shows the remaining time
     * @param {HTMLButtonElement} button submit button to enable afterwards
     */
    function startCooldown(seconds, message, button) {
        clearInterval(cooldownTimer);
        let remaining = Math.max(1, Math.ceil(seconds));
        button.disabled = true;
        const tick = () => {
            if (remaining <= 0) {
                clearInterval(cooldownTimer);
                setMessage(message, "");
                button.disabled = false;
                return;
            }
            setMessage(message, window.t("Trop d'essais : patientez {remaining} s avant de réessayer", { remaining }), "err");
            remaining -= 1;
        };
        tick();
        cooldownTimer = setInterval(tick, 1000);
    }

    // ---- Password ----

    /**
     * Check the new password typed twice.
     * @param {string} password
     * @param {string} confirmation
     * @returns {string|null} the French problem, or null when it is acceptable
     */
    function passwordProblem(password, confirmation) {
        if (password.length < MIN_PASSWORD_LENGTH) {
            return SHORT_PASSWORD_MESSAGE;
        }
        if (password !== confirmation) {
            return MISMATCH_MESSAGE;
        }
        return null;
    }

    /**
     * Send the password change and show its outcome: success, wrong current password (inline, no
     * lock screen), countdown when the server asks to wait, or the server message.
     * @param {SubmitEvent} event submit event of #security-password-form
     * @returns {Promise<void>}
     */
    async function submitPasswordChange(event) {
        event.preventDefault();
        const current = byId("security-current-password");
        const fresh = byId("security-new-password");
        const confirmation = byId("security-confirm-password");
        const message = byId("security-password-message");
        const submit = byId("security-password-submit");
        setMessage(message, "");
        if (current.value === "") {
            setMessage(message, window.t("Saisissez votre mot de passe actuel"), "err");
            current.focus();
            return;
        }
        const problem = passwordProblem(fresh.value, confirmation.value);
        if (problem) {
            setMessage(message, problem, "err");
            return;
        }
        await window.ui.busy(submit, async () => {
            const result = await send("/security/password", {
                method: "POST",
                body: { current_password: current.value, new_password: fresh.value },
            });
            if (result.ok) {
                byId("security-password-form").reset();
                setMessage(message, window.t("Mot de passe modifié. Votre clé de secours reste valable."), "ok");
                window.showToast(window.t("Mot de passe modifié"));
            } else if (result.status === 429 && result.body && Number(result.body.retry_after) > 0) {
                fresh.value = "";
                confirmation.value = "";
                startCooldown(Number(result.body.retry_after), message, submit);
            } else if (!lockIfSessionRefused(result)) {
                setMessage(message, errorText(result, SHORT_PASSWORD_MESSAGE), "err");
                fresh.value = "";
                confirmation.value = "";
                if (result.status === 401) {
                    current.value = "";
                    current.focus();
                }
            }
        });
    }

    // ---- Idle delay ----

    /**
     * Save the idle delay typed in the field (called when the field loses focus or Enter is pressed).
     * A value outside 5 to 120, or not a whole number, is refused here with the range message and
     * never sent; a refusal from the server (422) shows the same message.
     * @returns {Promise<void>}
     */
    async function saveIdleMinutes() {
        const input = byId("security-idle-minutes");
        const message = byId("security-idle-message");
        const minutes = Number(input.value);
        if (input.value.trim() === "" || !Number.isInteger(minutes) || minutes < MIN_IDLE_MINUTES || minutes > MAX_IDLE_MINUTES) {
            setMessage(message, IDLE_RANGE_MESSAGE, "err");
            return;
        }
        if (minutes === savedIdleMinutes) {
            setMessage(message, "");
            return;
        }
        const result = await send("/security/settings", { method: "PUT", body: { idle_minutes: minutes } });
        if (result.ok) {
            savedIdleMinutes = minutes;
            setMessage(message, window.t("Enregistré : verrouillage après {minutes} minutes d'inactivité.", { minutes }), "ok");
        } else if (!lockIfSessionRefused(result)) {
            setMessage(message, result.status === 422 ? IDLE_RANGE_MESSAGE : errorText(result), "err");
        }
    }

    /**
     * Put the delay now in force in the field.
     * @returns {Promise<void>}
     */
    async function loadIdleMinutes() {
        const result = await send("/security/status");
        const minutes = result.ok && result.body ? result.body.idle_minutes : null;
        if (typeof minutes === "number") {
            savedIdleMinutes = minutes;
            byId("security-idle-minutes").value = String(minutes);
            setMessage(byId("security-idle-message"), "");
        }
    }

    // ---- Data folder ----

    /**
     * Pause for a number of milliseconds.
     * @param {number} milliseconds
     * @returns {Promise<void>}
     */
    function sleep(milliseconds) {
        return new Promise((resolve) => setTimeout(resolve, milliseconds));
    }

    /**
     * Show a folder path on a line of the card, in a code element.
     * @param {HTMLElement} container
     * @param {string} label text before the path
     * @param {string} path
     */
    function showPath(container, label, path) {
        const code = document.createElement("code");
        code.textContent = path;
        container.replaceChildren(`${label} : `, code);
    }

    /**
     * Show the folder in use and, after a move from Options, the old folder that can still be
     * deleted (the box to tick is never ticked by default).
     * @returns {Promise<void>}
     */
    async function loadDataDir() {
        const result = await send("/security/data-dir/info");
        if (!result.ok || !result.body) {
            lockIfSessionRefused(result);
            return;
        }
        showPath(byId("security-datadir-current"), window.t("Dossier actuel"), result.body.data_dir);
        const old = byId("security-datadir-old");
        const previous = result.body.previous_data_dir;
        old.hidden = !previous;
        if (previous) {
            showPath(byId("security-datadir-old-path"), window.t("Ancien dossier"), previous);
            old.dataset.path = previous;
        } else {
            delete old.dataset.path;
        }
        byId("security-datadir-old-check").checked = false;
        byId("security-datadir-old-delete").disabled = true;
    }

    /**
     * Wait for the server to restart after a move: it goes down, then answers again, and the page
     * reloads (it then shows the lock screen). Like the lock screen, it gives up after
     * RESTART_POLL_ATTEMPTS tries. The state is "locked" before and after the restart, so the
     * restart is recognised by the server not answering for a moment; a server that answers
     * again after RESTART_QUIET_ATTEMPTS tries without ever having gone silent is taken as
     * restarted too (the restart was quicker than the polling).
     * @param {HTMLElement} message line where the outcome goes
     * @param {boolean} [reload=true] false while a notice is on screen: the page stays, the caller offers the reload
     * @returns {Promise<boolean>} true once the server answers again (when reload is false)
     */
    async function waitForRestart(message, reload = true) {
        let wentDown = false;
        for (let attempt = 1; attempt <= RESTART_POLL_ATTEMPTS; attempt += 1) {
            await sleep(RESTART_POLL_MS);
            const result = await send("/security/status");
            if (result.status === 0) {
                wentDown = true;
            } else if (result.ok && (wentDown || attempt >= RESTART_QUIET_ATTEMPTS)) {
                if (reload) {
                    window.lock.reloadUnlessTyping();
                }
                return true;
            }
        }
        setMessage(message, window.t("NovaCompte ne redémarre pas : relancez-le, puis rechargez cette page."), "err");
        return false;
    }

    /**
     * Turn the submit button of the move form into a "Recharger la page" button.
     * @param {HTMLButtonElement} submit button of the form
     */
    function offerReload(submit) {
        submit.type = "button";
        submit.textContent = window.t("Recharger la page");
        submit.addEventListener("click", () => window.location.reload(), { once: true });
    }

    /**
     * Open or close the form that asks where to move the data.
     * @param {boolean} open
     */
    function toggleDataDirForm(open) {
        byId("security-datadir-form").hidden = !open;
        byId("security-datadir-actions").hidden = open;
        resetNetworkConfirmation();
        setMessage(byId("security-datadir-message"), "");
        if (open) {
            byId("security-datadir-path").focus();
        }
    }

    /**
     * Forget a network confirmation: the button goes back to its first label (called when the
     * path changes, so the warning always applies to the folder that was typed).
     */
    function resetNetworkConfirmation() {
        const submit = byId("security-datadir-submit");
        delete submit.dataset.confirmNetwork;
        submit.textContent = MOVE_LABEL;
    }

    // ---- Account folders ----

    /**
     * Read the status and the folder list, then fill the "Dossiers de comptes" card: one table row
     * per folder with its actions. The card stays hidden unless the status carries folder_count,
     * which only the computer running NovaCompte gets, outside server mode (another device has no
     * use for paths of this computer). The header and the tab title follow the list, so a renaming
     * shows at once. The zone is marked busy while it loads.
     * @returns {Promise<void>}
     */
    async function loadFolders() {
        const card = byId("security-folders-card");
        const zone = byId("security-folders-list");
        if (!card || !zone) {
            return;
        }
        zone.setAttribute("aria-busy", "true");
        const [status, list] = await Promise.all([send("/security/status"), window.api.listFolders()]);
        zone.removeAttribute("aria-busy");
        const info = status.ok && status.body ? status.body : null;
        if (!info || typeof info.folder_count !== "number") {
            card.hidden = true;
            return;
        }
        card.hidden = false;
        if (!list.ok || !list.body || !Array.isArray(list.body.folders)) {
            zone.replaceChildren();
            setMessage(byId("security-folders-message"), errorText(list), "err");
            return;
        }
        const folders = list.body.folders;
        folderState.currentId = info.folder_id ?? null;
        folderState.base = typeof list.body.new_folder_base === "string" ? list.body.new_folder_base : "";
        const current = folders.find((folder) => folder.current);
        window.newMoneyFolders.showFolderName({ folder_count: folders.length, folder_name: current ? current.name : "" });

        const table = document.createElement("table");
        table.className = "folder-table";
        const headRow = document.createElement("tr");
        [window.t("Nom"), window.t("Emplacement"), window.t("Dernière ouverture")].forEach((label) => {
            const th = document.createElement("th");
            th.textContent = label;
            headRow.appendChild(th);
        });
        const actionsHead = document.createElement("th");
        actionsHead.className = "actions";
        actionsHead.appendChild(Object.assign(document.createElement("span"), { className: "sr-only", textContent: window.t("Actions") }));
        headRow.appendChild(actionsHead);
        const head = document.createElement("thead");
        head.appendChild(headRow);
        const body = document.createElement("tbody");
        folders.forEach((folder) => body.appendChild(renderFolderRow(folder)));
        table.append(head, body);
        const scroll = document.createElement("div");
        scroll.className = "table-scroll";
        scroll.appendChild(table);
        zone.replaceChildren(scroll);
    }

    /**
     * Build a small action button of a folder row; its accessible name carries the folder name.
     * @param {string} label visible text
     * @param {{name: string}} folder
     * @param {(button: HTMLButtonElement) => void} action called on click with the button
     * @param {string} [className] extra class ("danger")
     * @returns {HTMLButtonElement}
     */
    function folderButton(label, folder, action, className = "") {
        const button = document.createElement("button");
        button.type = "button";
        button.className = className ? `small ${className}` : "small";
        button.textContent = label;
        button.setAttribute("aria-label", `${label} : ${folder.name}`);
        button.addEventListener("click", () => action(button));
        return button;
    }

    /**
     * One row of the folder table: name (with "Ouvert" or "Introuvable"), path, last opening, then
     * the actions of its state (design table): the open folder can be renamed or deleted for good;
     * another folder present on disk can be opened, renamed, unlisted or deleted for good (with its
     * own password); a missing one can only be found again, renamed or unlisted, since there is
     * nothing on the disk to check or delete. Name and path are user text: textContent only.
     * @param {{id: string, name: string, path: string, last_opened?: string|null, exists: boolean, current: boolean}} folder
     * @returns {HTMLTableRowElement}
     */
    function renderFolderRow(folder) {
        const row = document.createElement("tr");
        const nameCell = document.createElement("td");
        nameCell.className = "folder-name";
        const name = document.createElement("strong");
        name.textContent = folder.name;
        nameCell.appendChild(name);
        if (folder.current || !folder.exists) {
            const pill = document.createElement("span");
            pill.className = folder.current ? "pill ok" : "pill warn";
            pill.textContent = folder.current ? window.t("Ouvert") : window.t("Introuvable");
            nameCell.appendChild(pill);
        }
        const pathCell = document.createElement("td");
        pathCell.className = "folder-path";
        pathCell.textContent = folder.path;
        const dayCell = document.createElement("td");
        dayCell.className = "folder-date";
        dayCell.textContent = window.newMoneyFolders.formatDay(folder.last_opened) || window.t("Jamais ouvert");
        const actions = document.createElement("td");
        actions.className = "actions";
        const rename = folderButton(window.t("Renommer"), folder, () => renameFolder(folder));
        const unlist = folderButton(window.t("Retirer de la liste"), folder, () => unlistFolder(folder));
        if (folder.current) {
            actions.append(rename, folderButton(window.t("Supprimer définitivement"), folder, () => openDeleteForever(folder), "danger"));
        } else if (folder.exists) {
            actions.append(
                folderButton(window.t("Ouvrir"), folder, (button) => openListedFolder(folder, button)),
                rename,
                unlist,
                folderButton(window.t("Supprimer définitivement"), folder, () => openDeleteForever(folder), "danger")
            );
        } else {
            actions.append(folderButton(window.t("Retrouver"), folder, () => relocateFolder(folder)), rename, unlist);
        }
        row.append(nameCell, pathCell, dayCell, actions);
        return row;
    }

    /**
     * Open another folder of the list after a confirmation (the session closes), then let lock.js
     * wait for the restarted server and reload the page on that folder's password screen.
     * @param {{id: string, name: string}} folder
     * @param {HTMLButtonElement} button "Ouvrir" of its row (busy meanwhile)
     * @returns {Promise<void>}
     */
    async function openListedFolder(folder, button) {
        const confirmed = await window.ui.confirm({
            title: window.t("Ouvrir \"{name}\" ?", { name: folder.name }),
            message: window.t("NovaCompte va redémarrer et la session en cours sera fermée."),
            confirmLabel: window.t("Ouvrir"),
        });
        if (!confirmed) {
            return;
        }
        await window.ui.busy(button, async () => {
            const result = await window.api.openFolder(folder.id);
            if (result.ok) {
                const answer = result.body ?? {};
                window.newMoneyFolders.waitForFolder(folderState.currentId, answer.folder_name || folder.name, answer);
            } else if (!lockIfSessionRefused(result)) {
                setMessage(byId("security-folders-message"), errorText(result), "err");
            }
        });
    }

    /**
     * Rename a folder (display only, nothing changes on the disk), then reload the card.
     * @param {{id: string, name: string}} folder
     * @returns {Promise<void>}
     */
    async function renameFolder(folder) {
        const typed = await window.ui.promptText({
            title: window.t("Renommer \"{name}\"", { name: folder.name }),
            message: window.t("Nouveau nom, {FOLDER_NAME_MAX} caractères au plus. Le nom ne sert qu'à l'affichage : rien ne change sur le disque.", { FOLDER_NAME_MAX }),
            confirmLabel: window.t("Renommer"),
            value: folder.name,
            maxLength: FOLDER_NAME_MAX,
        });
        if (typed === null || typed.trim() === folder.name) {
            return;
        }
        const message = byId("security-folders-message");
        const result = await window.api.updateFolder(folder.id, { name: typed });
        if (result.ok) {
            setMessage(message, "");
            await loadFolders();
            window.showToast(window.t("Dossier renommé"));
        } else if (!lockIfSessionRefused(result)) {
            setMessage(message, errorText(result), "err");
        }
    }

    /**
     * Give a missing folder its new location: the folder dialog in its "relocate" mode.
     * @param {{id: string, name: string}} folder
     */
    function relocateFolder(folder) {
        openFolderDialog("relocate", folder);
    }

    /**
     * Take a folder out of the list after a confirmation that says where its files stay.
     * @param {{id: string, name: string, path: string}} folder
     * @returns {Promise<void>}
     */
    async function unlistFolder(folder) {
        const confirmed = await window.ui.confirm({
            title: window.t("Retirer \"{name}\" de la liste ?", { name: folder.name }),
            message: window.t("Rien n'est supprimé. Les fichiers restent dans {path}.", { path: folder.path }),
            confirmLabel: window.t("Retirer"),
        });
        if (!confirmed) {
            return;
        }
        const message = byId("security-folders-message");
        const result = await window.api.removeFolder(folder.id);
        if (result.ok) {
            setMessage(message, "");
            await loadFolders();
            window.showToast(window.t("Dossier retiré de la liste"));
        } else if (!lockIfSessionRefused(result)) {
            setMessage(message, errorText(result), "err");
        }
    }

    /**
     * Open the folder dialog in one of its modes: "new" (a name, and a location proposed as
     * "<base> - <name>" that follows the name until the user types one), "existing" (a folder that
     * holds a base, name optional) or "relocate" (new location of a missing folder, no name).
     * @param {"new"|"existing"|"relocate"} mode
     * @param {{id: string, name: string}|null} [folder] the folder found again (relocate only)
     */
    function openFolderDialog(mode, folder = null) {
        const texts = FOLDER_FORM_TEXTS[mode];
        folderForm.mode = mode;
        folderForm.folder = folder;
        folderForm.edited = false;
        folderForm.confirmNetwork = false;
        byId("security-folder-form-title").textContent = mode === "relocate" ? window.t("Retrouver \"{name}\"", { name: folder.name }) : texts.title;
        byId("security-folder-form-intro").textContent = texts.intro;
        byId("security-folder-form-name-field").hidden = mode === "relocate";
        byId("security-folder-form-name-hint").textContent = texts.nameHint;
        byId("security-folder-form-path-label").textContent = texts.pathLabel;
        byId("security-folder-form-path-hint").textContent = texts.pathHint;
        byId("security-folder-form-name").value = "";
        byId("security-folder-form-path").value = "";
        byId("security-folder-form-submit").textContent = texts.submit;
        setMessage(byId("security-folder-form-message"), "");
        const dialog = byId("security-folder-form-dialog");
        dialog.showModal();
        byId(mode === "new" ? "security-folder-form-name" : "security-folder-form-path").focus();
    }

    /**
     * Keep the proposed location of a new folder in step with its name, until a location is typed.
     */
    function followFolderName() {
        if (folderForm.mode !== "new" || folderForm.edited) {
            return;
        }
        const safe = window.newMoneyFolders.safeFolderName(byId("security-folder-form-name").value);
        byId("security-folder-form-path").value = folderState.base && safe ? `${folderState.base} - ${safe}` : "";
    }

    /**
     * A location typed, pasted or picked stops following the name (emptying it makes it follow
     * again), and a network confirmation never carries over to another path.
     */
    function onFolderPathInput() {
        folderForm.edited = byId("security-folder-form-path").value.trim() !== "";
        if (folderForm.confirmNetwork) {
            folderForm.confirmNetwork = false;
            byId("security-folder-form-submit").textContent = FOLDER_FORM_TEXTS[folderForm.mode].submit;
        }
    }

    /**
     * Send the folder dialog. A new or existing folder is created then opened: lock.js waits for
     * the restart. A network folder comes back as 409 with network: true, and the same button then
     * reads "Utiliser ce dossier quand même" and sends the confirmation. A relocation only saves
     * the new path and reloads the card.
     * @param {SubmitEvent} event
     * @returns {Promise<void>}
     */
    async function submitFolderForm(event) {
        event.preventDefault();
        const dialog = byId("security-folder-form-dialog");
        const message = byId("security-folder-form-message");
        const submit = byId("security-folder-form-submit");
        const nameInput = byId("security-folder-form-name");
        const pathInput = byId("security-folder-form-path");
        const { mode, folder } = folderForm;
        const name = nameInput.value.trim();
        const path = pathInput.value.trim();
        if (mode === "new" && name === "") {
            setMessage(message, window.t("Indiquez le nom du dossier"), "err");
            nameInput.focus();
            return;
        }
        if (path === "") {
            setMessage(message, window.t("Indiquez le chemin complet du dossier"), "err");
            pathInput.focus();
            return;
        }
        setMessage(message, "");
        await window.ui.busy(submit, async () => {
            if (mode === "relocate") {
                const result = await window.api.updateFolder(folder.id, { path });
                if (result.ok) {
                    dialog.close();
                    await loadFolders();
                    window.showToast(window.t("Dossier retrouvé"));
                } else if (!lockIfSessionRefused(result, dialog)) {
                    setMessage(message, errorText(result), "err");
                }
                return;
            }
            const body = { mode, path, name: mode === "new" ? name : name || null, confirm_network: folderForm.confirmNetwork };
            const result = await window.api.createFolder(body);
            if (result.ok) {
                const answer = result.body ?? {};
                dialog.close();
                window.newMoneyFolders.waitForFolder(folderState.currentId, answer.folder_name || name || path, answer);
            } else if (result.status === 409 && result.body && result.body.network === true && !folderForm.confirmNetwork) {
                folderForm.confirmNetwork = true;
                submit.textContent = NETWORK_CONFIRM_LABEL;
                setMessage(message, errorText(result), "err");
            } else if (!lockIfSessionRefused(result, dialog)) {
                setMessage(message, errorText(result), "err");
            }
        });
    }

    // ---- Deletion for good ----

    /**
     * Open the deletion dialog of a listed folder, open or not: empty fields, button disabled, then
     * the contents read from the server (what will be erased, the folders left untouched, foreign
     * files that block the deletion, the network trash reminder) and the confirmation it asks for
     * (applyDeleteConfirmation). The full export only covers the open folder's base, so its button
     * is offered for the open folder only.
     * @param {{id: string, name: string, current: boolean}} folder the folder to delete
     * @returns {Promise<void>}
     */
    async function openDeleteForever(folder) {
        const dialog = byId("security-folder-delete-dialog");
        const zone = byId("security-folder-delete-contents");
        const message = byId("security-folder-delete-message");
        deleteState.folder = folder;
        deleteState.blocked = true;
        deleteState.needsPassword = true;
        deleteState.sessionLost = false;
        byId("security-folder-delete-name-label").textContent = window.t("Retapez le nom du dossier : {name}", { name: folder.name });
        ["security-folder-delete-name", "security-folder-delete-password"].forEach((id) => {
            byId(id).value = "";
            byId(id).disabled = false;
        });
        ["security-folder-delete-name-field", "security-folder-delete-submit"].forEach((id) => {
            byId(id).hidden = false;
        });
        // Only shown once the server said this folder has a password (applyDeleteConfirmation).
        byId("security-folder-delete-password-field").hidden = true;
        const intro = byId("security-folder-delete-intro");
        intro.textContent = "";
        intro.className = "mcp-hint";
        const exportButton = byId("security-folder-delete-export");
        exportButton.disabled = false;
        exportButton.closest(".folder-delete-export").hidden = !folder.current;
        byId("security-folder-delete-cancel").textContent = window.t("Annuler");
        setMessage(message, "");
        updateDeleteSubmit();
        zone.replaceChildren();
        zone.setAttribute("aria-busy", "true");
        dialog.showModal();
        const result = await window.api.folderContents(folder.id);
        if (deleteState.folder !== folder) {
            // The dialog was closed and opened on another folder meanwhile.
            return;
        }
        zone.removeAttribute("aria-busy");
        if (!result.ok || !result.body) {
            if (!lockIfSessionRefused(result, dialog)) {
                setMessage(message, errorText(result), "err");
            }
            return;
        }
        const contents = result.body;
        showDeleteContents(contents);
        deleteState.blocked = Array.isArray(contents.foreign) && contents.foreign.length > 0;
        applyDeleteConfirmation(contents);
        if (contents.network) {
            zone.appendChild(textNode("p", "lock-notice info", window.t("Ce dossier est sur un partage réseau : la corbeille du serveur de fichiers peut en garder une copie.")));
        }
        updateDeleteSubmit();
    }

    /**
     * Shape the dialog after the confirmation the server asks for (contents.confirmation): "open"
     * the open folder's password, then a restart; "password" the password of this folder, which
     * is not the open one (said plainly, since the user may type the open folder's by habit);
     * "name" a folder never initialised, which has no password: the field is hidden; "impossible"
     * the password cannot be checked: the server's reason, no name field and no confirm button,
     * only "Fermer". The texts go in with textContent.
     * @param {{confirmation?: string, refusal?: string}} contents answer of the contents route
     */
    function applyDeleteConfirmation(contents) {
        const confirmation = contents.confirmation;
        const impossible = confirmation === "impossible";
        deleteState.needsPassword = confirmation !== "name" && !impossible;
        if (impossible) {
            deleteState.blocked = true;
        }
        byId("security-folder-delete-password-field").hidden = !deleteState.needsPassword;
        byId("security-folder-delete-name-field").hidden = impossible;
        byId("security-folder-delete-submit").hidden = impossible;
        if (impossible) {
            byId("security-folder-delete-cancel").textContent = window.t("Fermer");
        }
        let text = "";
        if (confirmation === "open") {
            text = window.t("C'est le dossier ouvert : saisissez son mot de passe. NovaCompte redémarrera ensuite sur un autre dossier.");
        } else if (confirmation === "password") {
            text = window.t("Ce dossier n'est pas ouvert : saisissez le mot de passe de ce dossier, pas celui du dossier ouvert. Le dossier ouvert reste ouvert.");
        } else if (confirmation === "name") {
            text = window.t("Ce dossier n'a jamais été initialisé : il n'a pas de mot de passe, son nom suffit. Le dossier ouvert reste ouvert.");
        } else if (impossible) {
            text = contents.refusal || window.t("Le mot de passe de ce dossier ne peut pas être vérifié : rien ne peut être supprimé d'ici.");
        }
        const intro = byId("security-folder-delete-intro");
        intro.textContent = text;
        intro.className = impossible ? "lock-notice warn" : "mcp-hint";
        updateDeleteSubmit();
    }

    /**
     * Create an element holding a text (textContent).
     * @param {string} tag
     * @param {string} className
     * @param {string} text
     * @returns {HTMLElement}
     */
    function textNode(tag, className, text) {
        const node = document.createElement(tag);
        node.className = className;
        node.textContent = text;
        return node;
    }

    /**
     * Fill the dialog with what the deletion erases: the path, the base and its key file, the
     * backups, the imported files and the log; then the other folders, which are not touched, and
     * the foreign entries that make the server refuse. With no other listed folder, deleting the
     * open folder brings back the first-launch screen, while deleting another one leaves the open
     * folder (then unlisted) as it is.
     * @param {{name: string, path: string, database: boolean, keyfile: boolean, backups: number,
     *   imports: number, logs: number, foreign: string[], others: string[], confirmation?: string}} contents
     */
    function showDeleteContents(contents) {
        const zone = byId("security-folder-delete-contents");
        const intro = document.createElement("p");
        const path = document.createElement("code");
        path.textContent = contents.path;
        intro.append(`${window.t("Le dossier \"{name}\" est effacé du disque avec tout son contenu :", { name: contents.name })} `, path);
        const items = [];
        if (contents.database && contents.keyfile) {
            items.push(window.t("la base et son fichier de clés"));
        } else if (contents.database || contents.keyfile) {
            items.push(contents.database ? window.t("la base") : window.t("le fichier de clés"));
        }
        items.push(
            window.tn(contents.backups, "{count} sauvegarde", "{count} sauvegardes"),
            window.tn(contents.imports, "{count} fichier importé", "{count} fichiers importés"),
        );
        if (contents.logs > 0) {
            items.push(contents.logs === 1 ? window.t("le journal") : window.t("le journal ({logs} fichiers)", { logs: contents.logs }));
        }
        const list = document.createElement("ul");
        list.className = "folder-delete-list";
        items.forEach((item) => list.appendChild(textNode("li", "", item)));
        const others = Array.isArray(contents.others) ? contents.others : [];
        zone.replaceChildren(
            intro,
            list,
            textNode(
                "p",
                "",
                others.length
                    ? window.t("Les autres dossiers ne sont pas touchés : {names}.", { names: others.map((other) => `"${other}"`).join(", ") })
                    : contents.confirmation && contents.confirmation !== "open"
                      ? window.t("Le dossier ouvert n'est pas touché.")
                      : window.t("Il n'y a pas d'autre dossier dans la liste : NovaCompte reviendra à l'écran du premier lancement.")
            )
        );
        const foreign = Array.isArray(contents.foreign) ? contents.foreign : [];
        if (foreign.length) {
            zone.appendChild(
                textNode(
                    "p",
                    "lock-notice warn",
                    window.t("Ce dossier contient autre chose que des fichiers NovaCompte : la suppression est impossible tant qu'ils y sont. Déplacez-les ou supprimez-les vous-même :")
                )
            );
            const foreignList = document.createElement("ul");
            foreignList.className = "folder-delete-list folder-delete-foreign";
            foreign.forEach((entry) => foreignList.appendChild(textNode("li", "", entry)));
            zone.appendChild(foreignList);
        }
    }

    /**
     * Enable "Supprimer définitivement" only when the name typed again is exactly the folder's
     * (spaces around it aside, as the server compares), nothing foreign blocks the deletion, and
     * the session is still there.
     */
    function updateDeleteSubmit() {
        const folder = deleteState.folder;
        const exact = Boolean(folder) && byId("security-folder-delete-name").value.trim() === folder.name;
        byId("security-folder-delete-submit").disabled = !exact || deleteState.blocked || deleteState.sessionLost;
    }

    /**
     * Send the deletion for good. Wrong password (401) and retry delay (429) are handled like the
     * password change; a lost session closes the dialog for the lock screen; 422, 409 and 500 are
     * shown in the dialog. The password is sent only when the folder has one (needsPassword).
     * Deleting a folder that is not open answers restart false: the open folder keeps working, so
     * the dialog closes, the card reloads and a toast confirms; no restart, no polling. A 500
     * (partial deletion) of such a folder reloads the card too, the dialog staying open with the
     * error. For the
     * open folder, past the name and the password the server locks before deleting, so a
     * 409 or 500 may leave no session: then the fields are disabled and closing the dialog brings
     * the lock screen (see noteSessionLost). Success: lock.js waits for the restart on the folder
     * opened next (none named when no folder is left). The wait starts from "no folder id", not
     * from the deleted folder's id: the deleted folder has already left the list, so the old
     * process, still answering until it restarts, reports no folder_id, and comparing with the old
     * id would reload the page before the restart. The restarted server reports the next
     * folder's id, or the first-launch choice when none is left: both end the wait.
     * @param {SubmitEvent} event
     * @returns {Promise<void>}
     */
    async function submitDeleteForever(event) {
        event.preventDefault();
        const dialog = byId("security-folder-delete-dialog");
        const message = byId("security-folder-delete-message");
        const submit = byId("security-folder-delete-submit");
        const password = byId("security-folder-delete-password");
        const typed = byId("security-folder-delete-name").value;
        const folder = deleteState.folder;
        if (!folder || deleteState.blocked || deleteState.sessionLost || typed.trim() !== folder.name) {
            return;
        }
        if (deleteState.needsPassword && password.value === "") {
            setMessage(message, window.t("Saisissez le mot de passe de ce dossier"), "err");
            password.focus();
            return;
        }
        setMessage(message, "");
        await window.ui.busy(submit, async () => {
            const body = { name: typed, password: deleteState.needsPassword ? password.value : "" };
            const result = await window.activity.track(
                window.api.deleteFolderForever(folder.id, body),
                window.t("Suppression du dossier...")
            );
            if (result.ok) {
                const answer = result.body ?? {};
                if (answer.restart === false) {
                    dialog.close();
                    setMessage(byId("security-folders-message"), "");
                    await loadFolders();
                    window.showToast(window.t("Dossier supprimé"));
                    return;
                }
                dialog.close();
                window.newMoneyFolders.waitForFolder(null, answer.folder_name || "", answer);
            } else if (result.status === 429 && result.body && Number(result.body.retry_after) > 0) {
                startCooldown(Number(result.body.retry_after), message, submit);
            } else if (result.status === 401 && result.body && result.body.detail === WRONG_PASSWORD_MESSAGE) {
                setMessage(message, window.t("Mot de passe incorrect"), "err");
                password.value = "";
                password.focus();
            } else if (!lockIfSessionRefused(result, dialog)) {
                setMessage(message, errorText(result), "err");
                if (!folder.current && result.status >= 500) {
                    // A partial deletion may have emptied the folder: the card shows its state now, the error stays in the dialog.
                    await loadFolders();
                }
                if (result.status === 409 || result.status >= 500) {
                    deleteState.sessionLost = await noteSessionLost(message, errorText(result));
                }
            }
        });
    }

    /**
     * After a refusal of the deletion, check whether the server locked meanwhile (it does before
     * deleting). When the session is gone, nothing in the dialog can work any more: the fields
     * are disabled, the message says so, and "Fermer" (or Escape) brings the lock screen.
     * @param {HTMLElement} message line of the dialog
     * @param {string} detail the server's reason, kept in front
     * @returns {Promise<boolean>} true when the session is gone
     */
    async function noteSessionLost(message, detail) {
        const status = await send("/security/status");
        const info = status.ok && status.body ? status.body : null;
        if (info && info.status === "unlocked" && info.idle_minutes !== null && info.idle_minutes !== undefined) {
            return false;
        }
        ["security-folder-delete-name", "security-folder-delete-password", "security-folder-delete-export"].forEach((id) => {
            byId(id).disabled = true;
        });
        byId("security-folder-delete-submit").disabled = true;
        byId("security-folder-delete-cancel").textContent = window.t("Fermer");
        setMessage(message, window.t("{detail} NovaCompte s'est verrouillé : fermez cette fenêtre pour saisir le mot de passe.", { detail }), "err");
        return true;
    }

    /**
     * The dialog closed (Annuler, Fermer, Escape, or before a restart): when the session was lost
     * during the deletion, the lock screen takes over, so the page never stays usable-looking
     * over a locked application.
     */
    function onDeleteDialogClosed() {
        if (deleteState.sessionLost) {
            deleteState.sessionLost = false;
            if (window.lock) {
                window.lock.show();
            }
        }
    }

    /**
     * Start the existing full export (Options > Sauvegardes, with its number of imported files)
     * from the deletion dialog, which stays open.
     */
    function exportBeforeDeleting() {
        byId("full-export-button").click();
        setMessage(
            byId("security-folder-delete-message"),
            window.t("L'export complet est en cours de téléchargement : vérifiez qu'il est arrivé avant de supprimer."),
            "ok"
        );
    }

    // ---- Data folder: move ----

    /**
     * Ask for the move of the data folder after a confirmation, lock and copy on the server, then
     * wait for the restart. A network folder comes back as 409 with body.network and the fixed
     * warning: the same button then reads "Utiliser ce dossier quand même" and sends the
     * confirmation. Under start.bat the server stops instead: the answer carries the message to
     * relaunch it and the page reloads on request.
     * @param {SubmitEvent} event submit event of #security-datadir-form
     * @returns {Promise<void>}
     */
    async function submitDataDirMove(event) {
        event.preventDefault();
        const input = byId("security-datadir-path");
        const message = byId("security-datadir-message");
        const submit = byId("security-datadir-submit");
        const path = input.value.trim();
        if (path === "") {
            setMessage(message, window.t("Indiquez le chemin complet du nouveau dossier"), "err");
            input.focus();
            return;
        }
        const confirmNetwork = submit.dataset.confirmNetwork === "1";
        const confirmed = await window.ui.confirm({
            title: window.t("Déplacer vos données ?"),
            message: window.t("NovaCompte va se verrouiller, copier vos données dans {path}, puis redémarrer. Le dossier actuel n'est pas supprimé.", { path }),
            confirmLabel: window.t("Déplacer"),
        });
        if (!confirmed) {
            return;
        }
        setMessage(message, window.t("Copie de vos données en cours, ne fermez pas NovaCompte..."));
        await window.ui.busy(submit, async () => {
            const result = await send("/security/data-dir/move", {
                method: "POST",
                body: { path, confirm_network: confirmNetwork },
            });
            if (result.ok) {
                await finishMove(result.body, message, submit);
            } else if (result.status === 409 && result.body && result.body.network) {
                submit.dataset.confirmNetwork = "1";
                submit.textContent = NETWORK_CONFIRM_LABEL;
                setMessage(message, errorText(result), "err");
            } else if (!lockIfSessionRefused(result)) {
                setMessage(message, errorText(result), "err");
            }
        });
    }

    /**
     * After a successful move: say where the old folder stays and show the notice (files in clear
     * found in the new folder), then wait for the restart, or, under start.bat (the answer has a
     * message), ask to relaunch NovaCompte and reload the page. With a notice the page never
     * reloads by itself: the user reads it, then clicks "Recharger la page".
     * @param {{message?: string, notice?: string, old_root?: string}} answer answer of the move route
     * @param {HTMLElement} message line where the outcome goes
     * @param {HTMLButtonElement} submit button of the form, used to reload
     * @returns {Promise<void>}
     */
    async function finishMove(answer, message, submit) {
        const kept = answer.old_root ? ` ${window.t("Le dossier d'origine reste en place : {path}.", { path: answer.old_root })}` : "";
        const notice = typeof answer.notice === "string" && answer.notice ? ` ${answer.notice}` : "";
        byId("security-datadir-path").disabled = true;
        byId("security-datadir-cancel").disabled = true;
        if (browseButton) {
            browseButton.disabled = true;
        }
        if (answer.message) {
            setMessage(message, window.t("{message}.{kept}{notice} NovaCompte s'est arrêté : relancez-le, puis rechargez cette page.", { message: answer.message, kept, notice }), "ok");
            offerReload(submit);
            return;
        }
        if (notice) {
            // The Mac application shows it before its window goes away.
            window.restartNotice = window.t("Vos données sont copiées.{kept}{notice}", { kept, notice });
        }
        setMessage(message, window.t("Vos données sont copiées.{kept}{notice} NovaCompte redémarre, patientez quelques secondes...", { kept, notice }), "ok");
        if ((await waitForRestart(message, !notice)) && notice) {
            setMessage(message, window.t("Vos données sont copiées.{kept}{notice} NovaCompte a redémarré : rechargez la page.", { kept, notice }), "ok");
            offerReload(submit);
        }
    }

    /**
     * Delete the old data folder after a confirmation. The server refuses (and lists the files) when
     * it holds anything but what was copied.
     * @returns {Promise<void>}
     */
    async function deleteOldDataDir() {
        const old = byId("security-datadir-old");
        const message = byId("security-datadir-old-message");
        const path = old.dataset.path;
        if (!path) {
            return;
        }
        const confirmed = await window.ui.confirm({
            title: window.t("Supprimer l'ancien dossier ?"),
            message: window.t("Le dossier {path} va être supprimé définitivement. Vos données sont dans le dossier actuel.", { path }),
            confirmLabel: window.t("Supprimer"),
            danger: true,
        });
        if (!confirmed) {
            return;
        }
        await window.ui.busy(byId("security-datadir-old-delete"), async () => {
            const result = await send("/security/data-dir/delete-old", { method: "POST", body: { path } });
            if (result.ok) {
                old.hidden = true;
                delete old.dataset.path;
                window.showToast(window.t("Ancien dossier supprimé"));
            } else if (!lockIfSessionRefused(result)) {
                setMessage(message, errorText(result), "err");
            }
        });
    }

    // ---- Key file location ----

    /**
     * Show the data folder and the key file path, as the server reports them.
     * @returns {Promise<void>}
     */
    async function renderLocation() {
        const container = byId("security-location");
        let location;
        try {
            location = await window.api.getBackupLocation();
        } catch {
            // The reminder text stays; only the paths are missing.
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
            line(window.t("Dossier des données"), location.data_dir),
            line(window.t("Fichier de clés"), location.keyfile_path)
        );
    }

    // ---- Plaintext copies ----

    /**
     * Fill the list of plaintext copies, none ticked, and show the card when there is any to offer
     * (or when keepCard is set, to leave the result of a purge on screen).
     * @param {string[]} filenames plaintext backups and clear statement copies ("imports/...")
     * @param {boolean} [keepCard=false] keep the card visible even when the list is empty
     */
    function renderPlaintextList(filenames, keepCard = false) {
        const card = byId("security-plaintext-card");
        const list = byId("security-plaintext-list");
        const purge = byId("security-plaintext-purge");
        const boxes = filenames.map((filename) => {
            const item = document.createElement("li");
            const label = document.createElement("label");
            label.className = "check";
            const box = document.createElement("input");
            box.type = "checkbox";
            box.value = filename;
            label.append(box, document.createTextNode(filename));
            item.appendChild(label);
            return { item, box };
        });
        list.replaceChildren(...boxes.map(({ item }) => item));
        purge.disabled = true;
        byId("security-plaintext-purge-all").disabled = filenames.length === 0;
        boxes.forEach(({ box }) =>
            box.addEventListener("change", () => {
                purge.disabled = !boxes.some((other) => other.box.checked);
            })
        );
        card.hidden = filenames.length === 0 && !keepCard;
    }

    /**
     * Read the plaintext copies from the server and show them.
     * @returns {Promise<void>}
     */
    async function loadPlaintextBackups() {
        const result = await send("/security/plaintext-backups");
        if (result.ok && result.body && Array.isArray(result.body.filenames)) {
            setMessage(byId("security-plaintext-message"), "");
            renderPlaintextList(result.body.filenames);
        } else {
            lockIfSessionRefused(result);
        }
    }

    /**
     * Delete plaintext copies after a confirmation that gives their number, then show what is left.
     * @param {HTMLButtonElement} button the button clicked, busy during the deletion
     * @param {boolean} all every listed copy when true, only the ticked ones otherwise
     * @returns {Promise<void>}
     */
    async function purgePlaintextCopies(button, all) {
        const boxes = [...byId("security-plaintext-list").querySelectorAll("input[type=checkbox]")];
        const filenames = boxes.filter((box) => all || box.checked).map((box) => box.value);
        const message = byId("security-plaintext-message");
        if (filenames.length === 0) {
            return;
        }
        const confirmed = await window.ui.confirm({
            title: window.t("Supprimer ces copies en clair ?"),
            message:
                window.tn(filenames.length,
                    "{count} copie va être supprimée définitivement de votre dossier de données.",
                    "{count} copies vont être supprimées définitivement de votre dossier de données."),
            confirmLabel: window.t("Supprimer"),
            danger: true,
        });
        if (!confirmed) {
            return;
        }
        await window.ui.busy(button, async () => {
            const result = await send("/security/purge-plaintext-backups", { method: "POST", body: { filenames } });
            if (!result.ok) {
                if (!lockIfSessionRefused(result)) {
                    setMessage(message, errorText(result), "err");
                }
                return;
            }
            const count = Array.isArray(result.body.deleted) ? result.body.deleted.length : filenames.length;
            const remaining = boxes.map((box) => box.value).filter((name) => !filenames.includes(name));
            renderPlaintextList(remaining, true);
            renderBackupList(); // system.js: the purged copies were listed there too
            setMessage(message, count === 1 ? window.t("1 copie en clair a été supprimée.") : window.t("{count} copies en clair ont été supprimées.", { count }), "ok");
        });
    }

    // ---- Startup ----

    /**
     * Reload everything this section shows (each time the Options page is shown).
     * @returns {Promise<void>}
     */
    async function refreshSecuritySection() {
        await Promise.all([loadIdleMinutes(), loadFolders(), loadDataDir(), renderLocation(), loadPlaintextBackups()]);
    }

    /**
     * Wire the folder card and its two dialogs (the folder form, the deletion for good).
     */
    function initFolderCard() {
        byId("security-folders-new").addEventListener("click", () => openFolderDialog("new"));
        byId("security-folders-existing").addEventListener("click", () => openFolderDialog("existing"));
        byId("security-folder-form").addEventListener("submit", submitFolderForm);
        byId("security-folder-form-cancel").addEventListener("click", () => byId("security-folder-form-dialog").close());
        byId("security-folder-form-name").addEventListener("input", followFolderName);
        byId("security-folder-form-path").addEventListener("input", onFolderPathInput);
        window.folderPicker.attach(byId("security-folder-form-path"), (text) =>
            setMessage(byId("security-folder-form-message"), text, "err")
        );
        byId("security-folder-delete-form").addEventListener("submit", submitDeleteForever);
        byId("security-folder-delete-name").addEventListener("input", updateDeleteSubmit);
        byId("security-folder-delete-cancel").addEventListener("click", () => byId("security-folder-delete-dialog").close());
        byId("security-folder-delete-export").addEventListener("click", exportBeforeDeleting);
        byId("security-folder-delete-dialog").addEventListener("close", onDeleteDialogClosed);
    }

    /**
     * Wire the password form, the idle field, the lock button, the folder card, the data folder card and the two purge buttons, then load the section.
     */
    function initSecuritySection() {
        const form = byId("security-password-form");
        if (!form) {
            return;
        }
        form.addEventListener("submit", submitPasswordChange);
        const idle = byId("security-idle-minutes");
        idle.addEventListener("change", saveIdleMinutes); // also fired by Enter
        byId("security-lock-now").addEventListener("click", () => window.lock.lockNow());
        const purge = byId("security-plaintext-purge");
        purge.addEventListener("click", () => purgePlaintextCopies(purge, false));
        const purgeAll = byId("security-plaintext-purge-all");
        purgeAll.addEventListener("click", () => purgePlaintextCopies(purgeAll, true));
        initFolderCard();
        byId("security-datadir-change").addEventListener("click", () => toggleDataDirForm(true));
        byId("security-datadir-cancel").addEventListener("click", () => toggleDataDirForm(false));
        byId("security-datadir-form").addEventListener("submit", submitDataDirMove);
        byId("security-datadir-path").addEventListener("input", resetNetworkConfirmation);
        browseButton = window.folderPicker.attach(byId("security-datadir-path"), (text) =>
            setMessage(byId("security-datadir-message"), text, "err")
        );
        byId("security-datadir-old-check").addEventListener("change", (event) => {
            byId("security-datadir-old-delete").disabled = !event.target.checked;
        });
        byId("security-datadir-old-delete").addEventListener("click", deleteOldDataDir);
        window.onTabShown("tab-options", () => refreshSecuritySection());
    }

    document.addEventListener("DOMContentLoaded", initSecuritySection);
})();

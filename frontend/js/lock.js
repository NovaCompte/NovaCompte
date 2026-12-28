/**
 * Lock screen and first-run wizard, exposed as window.lock = { show(status), init(), lockNow(),
 * reloadUnlessTyping() } (lockNow also serves the "Verrouiller maintenant" button of Options >
 * Sécurité, reloadUnlessTyping the restores and the data folder move).
 * Loaded right after api.js and before every page module.
 *
 * The screen covers the whole application (#lock-screen, outside the main shell) while the
 * server is not unlocked for this browser: choice of the data folder (first launch, with the
 * move of the code folder's data) or a data folder gone missing, password, recovery by key,
 * first-run wizard (explanation, password, recovery key, purge of plaintext copies after a
 * conversion), restore of an existing database, missing key file or database. On this computer
 * the password screens name the open account folder and offer "Changer de dossier": another
 * folder of the list, a new folder or an existing one (GET/POST /security/folders, no session).
 * A data folder change ends with a restart of the server (the page waits for it, then reloads)
 * or, under start.bat, with the message asking to relaunch NovaCompte; waitForFolder,
 * safeFolderName, formatDay and showFolderName (folder name in the tab title and next to the
 * brand, from two folders) are shared with Options as window.newMoneyFolders. Every successful unlock,
 * setup, recovery or import ends with a page reload, so each module loads its data again;
 * an unlock or a recovery first turns the discreet mode on when Options > Affichage asks for it.
 *
 * It also sends the activity signal (at most one POST /security/activity per minute) and
 * wires the sidebar "Verrouiller" button. It talks to /security/* with its own fetch calls
 * (api.js request() calls window.lock.show() on 401 and 423, so using it here would loop).
 * Secrets are only kept in memory: the password stays in the form, the recovery key in
 * the wizard state until the user has confirmed it. Texts are inserted with textContent.
 */
(function () {
    "use strict";

    const MIN_PASSWORD_LENGTH = 12;
    const ACTIVITY_INTERVAL_MS = 60000;
    /** Delay between two checks that the server is still unlocked (GET /security/status, which never extends the idle delay). */
    const LOCK_POLL_MS = 5000;
    const KEY_CONTROL_GROUPS = 4;
    const KEY_GROUP_SIZE = 4;
    const KEY_FILE_NAME = "cle-de-secours-novacompte.txt";
    const RESTART_POLL_MS = 1000;
    const RESTART_POLL_ATTEMPTS = 60;
    /** Longest account folder name the server accepts (app_settings.clean_folder_name). */
    const FOLDER_NAME_MAX = 60;
    const ICONS_URL = "/static/assets/icons.svg";
    const SVG_NS = "http://www.w3.org/2000/svg";
    const NETWORK_MESSAGE = window.t("NovaCompte ne répond pas : vérifiez que l'application est lancée");
    const INVALID_INPUT_MESSAGE = window.t("Saisie invalide : vérifiez les champs et réessayez");
    const FORGOT_WARNING = window.t("Sans votre clé de secours, vos données ne peuvent pas être récupérées.");
    const BACKUP_COPIES_REMINDER = window.t("les copies déjà envoyées sur un NAS, un disque externe ou un cloud restent lisibles ; supprimez-les là-bas");
    const PURGE_LOCKED_MESSAGE =
        window.t("NovaCompte s'est verrouillé pendant l'assistant (inactivité) : aucune copie n'a été supprimée. Déverrouillez avec votre mot de passe, puis supprimez les copies en clair depuis Options > Sécurité, carte \"Copies non chiffrées\".");
    const PREVIOUS_KEYFILE_NOTE =
        window.t("Les sauvegardes chiffrées faites avant cette conversion s'ouvrent toujours avec votre ancien mot de passe (et ce fichier) ou avec votre ancienne clé de secours.");
    const BRAND_MARK_SVG =
        '<svg class="brand-mark" viewBox="0 0 24 24" aria-hidden="true"><rect width="24" height="24" rx="6" fill="currentColor"/>' +
        '<path d="M7.5 16.5v-9l9 9v-9" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>';

    /** The #lock-screen element, set by locateScreen(). */
    let screen = null;
    /** True once a real view (not the blank waiting screen) is displayed. */
    let viewShown = false;
    /** True while show() reads the state, so parallel refused requests do not render twice. */
    let resolving = false;
    /** True while this browser holds a valid session: only then is the activity signal sent. */
    let sessionActive = false;
    /**
     * True from a successful setup until the wizard ends: its steps then send the activity signal
     * too, so copying the key slowly does not let the idle delay lock the purge step.
     */
    let wizardSession = false;
    let lastActivitySent = 0;
    let cooldownTimer = null;
    let idCounter = 0;
    /**
     * State of the first-run wizard: mode (setup or convert), the recovery key, what to purge, money (Microsoft Money step asked), and
     * the name of the old key file the server kept aside as .old (empty when there was none).
     */
    const wizard = { mode: "setup", recoveryKey: "", backups: [], warning: "", previousKeyfile: "", money: false };
    /**
     * Last status answer rendered by renderState: the folder line of the password screens reads
     * the open folder from it (those screens predate the folders and take no status argument),
     * and a folder change compares the restarted server's folder_id with its folder_id.
     */
    let currentStatus = null;

    // ---- Small DOM helpers ----

    /**
     * Create an element with an optional class and text (textContent, so nothing can inject HTML).
     * @param {string} tag
     * @param {string} [className]
     * @param {string} [text]
     * @returns {HTMLElement}
     */
    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) {
            node.className = className;
        }
        if (text !== undefined && text !== null) {
            node.textContent = text;
        }
        return node;
    }

    /**
     * Build a unique element id, so every label can point to its field.
     * @param {string} prefix
     * @returns {string}
     */
    function nextId(prefix) {
        idCounter += 1;
        return `${prefix}-${idCounter}`;
    }

    /**
     * Build an icon from the sprite (Lucide).
     * @param {string} name symbol id in the sprite
     * @returns {SVGSVGElement}
     */
    function icon(name) {
        const svg = document.createElementNS(SVG_NS, "svg");
        svg.setAttribute("class", "icon");
        svg.setAttribute("aria-hidden", "true");
        const use = document.createElementNS(SVG_NS, "use");
        use.setAttribute("href", `${ICONS_URL}#${name}`);
        svg.appendChild(use);
        return svg;
    }

    /**
     * Build a button.
     * @param {string} text label
     * @param {string} [className] "primary" for the main action
     * @param {"button"|"submit"} [type="button"]
     * @returns {HTMLButtonElement}
     */
    function makeButton(text, className = "", type = "button") {
        const button = el("button", className, text);
        button.type = type;
        return button;
    }

    /**
     * Build a button that looks like a link (secondary actions: forgotten password, back).
     * @param {string} text
     * @param {() => void} onClick
     * @returns {HTMLButtonElement}
     */
    function makeLink(text, onClick) {
        const button = makeButton(text, "lock-link");
        button.addEventListener("click", onClick);
        return button;
    }

    /**
     * Build a labelled input.
     * @param {string} labelText
     * @param {{type?: string, autocomplete?: string, className?: string, hint?: string}} [options]
     * @returns {{field: HTMLElement, input: HTMLInputElement}}
     */
    function makeField(labelText, options = {}) {
        const field = el("div", "field");
        const input = document.createElement("input");
        input.id = nextId("lock-field");
        input.type = options.type ?? "text";
        input.required = true;
        input.autocomplete = options.autocomplete ?? "off";
        if (options.className) {
            input.className = options.className;
        }
        if (input.type === "text") {
            input.spellcheck = false;
            input.setAttribute("autocapitalize", "off");
        }
        const label = el("label", "", labelText);
        label.htmlFor = input.id;
        field.append(label, input);
        if (options.hint) {
            field.appendChild(el("p", "hint", options.hint));
        }
        return { field, input };
    }

    /**
     * Build a password input with its label.
     * @param {string} labelText
     * @param {"current-password"|"new-password"} autocomplete
     * @param {string} [hint]
     * @returns {{field: HTMLElement, input: HTMLInputElement}}
     */
    function makePasswordField(labelText, autocomplete, hint) {
        return makeField(labelText, { type: "password", autocomplete, hint });
    }

    /**
     * Build the line where errors and waiting times are announced.
     * @returns {HTMLElement}
     */
    function makeMessage() {
        const message = el("p", "lock-message");
        message.setAttribute("role", "alert");
        return message;
    }

    /**
     * Set the text of a message line.
     * @param {HTMLElement} node
     * @param {string} text
     * @param {"err"|"info"} [kind="err"]
     */
    function setMessage(node, text, kind = "err") {
        node.textContent = text;
        node.className = `lock-message ${kind}`;
    }

    /**
     * Put a button in or out of its waiting state (spinner, no second click).
     * @param {HTMLButtonElement} button
     * @param {boolean} busy
     */
    function setBusy(button, busy) {
        button.disabled = busy;
        if (busy) {
            button.setAttribute("aria-busy", "true");
        } else {
            button.removeAttribute("aria-busy");
        }
    }

    // ---- Screen ----

    /**
     * Find the #lock-screen element.
     * @returns {HTMLElement|null}
     */
    function locateScreen() {
        screen = document.getElementById("lock-screen");
        return screen;
    }

    /**
     * Make the screen cover the application, which becomes inert (no focus, no click behind it).
     */
    function reveal() {
        if (!screen) {
            return;
        }
        screen.hidden = false;
        const app = document.querySelector(".app");
        if (app) {
            app.inert = true;
        }
    }

    /**
     * Remove the screen and give the application back.
     */
    function conceal() {
        if (!screen) {
            return;
        }
        clearInterval(cooldownTimer);
        screen.hidden = true;
        screen.replaceChildren();
        viewShown = false;
        const app = document.querySelector(".app");
        if (app) {
            app.inert = false;
        }
    }

    /**
     * Close every open dialog of the page, as if cancelled. A modal dialog sits in the browser's
     * top layer: it would stay readable above the lock screen and make it inert, so the password
     * could not be typed.
     */
    function closeDialogs() {
        document.querySelectorAll("dialog[open]").forEach((dialog) => dialog.close());
    }

    /**
     * Display a view in the screen and focus its first field.
     * @param {HTMLElement} panel built by buildPanel
     * @param {HTMLElement} [extra] printable sheet, shown only when printing
     */
    function mount(panel, extra) {
        clearInterval(cooldownTimer);
        closeDialogs();
        reveal();
        screen.replaceChildren(...(extra ? [panel, extra] : [panel]));
        viewShown = true;
        const first = panel.querySelector("input:not([type=checkbox]), button.primary");
        if (first) {
            first.focus();
        }
    }

    /**
     * Choice of the language, on the brand line of the screens shown before the base is open.
     * Each name is written in its own language, so that it is found from the other one.
     * @returns {HTMLElement}
     */
    function languageSwitch() {
        const group = el("div", "lock-languages");
        group.setAttribute("role", "group");
        group.setAttribute("aria-label", window.t("Langue (Language)"));
        for (const [code, name] of [["fr", "Français"], ["en", "English"]]) {
            const button = makeButton(name, "lock-link");
            button.lang = code;
            button.setAttribute("aria-pressed", String(code === window.i18n.lang));
            button.addEventListener("click", () => {
                if (window.i18n.choose(code)) {
                    window.location.reload();
                }
            });
            group.appendChild(button);
        }
        return group;
    }

    /**
     * Build the card of a view: brand, optional step counter, title and a content area.
     * @param {string} title
     * @param {{step?: string, wide?: boolean}} [options] step is shown above the title ("Étape 2 sur 3")
     * @returns {{panel: HTMLElement, body: HTMLElement}}
     */
    function buildPanel(title, options = {}) {
        const panel = el("section", options.wide ? "lock-panel wide" : "lock-panel");
        const titleId = nextId("lock-title");
        panel.setAttribute("role", "dialog");
        panel.setAttribute("aria-modal", "true");
        panel.setAttribute("aria-labelledby", titleId);
        const brand = el("div", "lock-brand");
        brand.insertAdjacentHTML("beforeend", BRAND_MARK_SVG);
        brand.appendChild(el("span", "", "NovaCompte"));
        // Not once the wizard has its session: a reload would lose the recovery key on display.
        if (!wizardSession && !wizard.recoveryKey) {
            brand.appendChild(languageSwitch());
        }
        const heading = el("h1", "lock-title", title);
        heading.id = titleId;
        panel.appendChild(brand);
        if (options.step) {
            panel.appendChild(el("p", "lock-steps", options.step));
        }
        panel.appendChild(heading);
        const body = el("div", "lock-body");
        panel.appendChild(body);
        return { panel, body };
    }

    // ---- Server calls ----

    /** Setup token typed on the wizard intro screen (server mode only), sent as X-Setup-Token. */
    let setupToken = "";

    /** Whether the server asked for the setup token (setup_token_required in /security/status). */
    let setupTokenRequired = false;

    /** Server message of a refused token (403), shown again on the intro screen. */
    let setupTokenError = "";

    /**
     * Headers carrying the setup token for the three first-run routes. Empty when the server did
     * not ask for a token (executable), so that nothing changes there.
     * @returns {object} headers to merge into call(), possibly empty
     */
    function setupHeaders() {
        return setupTokenRequired && setupToken ? { "X-Setup-Token": setupToken } : {};
    }

    /**
     * Handle a refused setup token: a 403 sends the user back to the intro screen with the
     * server message, so that the token can be typed again.
     * @param {{status: number, body: any}} result failed call result
     * @returns {boolean} true when the answer was a 403 and the intro screen is shown again
     */
    function backToIntroOnForbidden(result) {
        if (result.status !== 403 || !setupTokenRequired) {
            return false;
        }
        setupTokenError = errorText(result);
        renderWizardIntro(wizard.mode);
        return true;
    }

    /**
     * Call a /security route without throwing on HTTP errors.
     * @param {string} path
     * @param {{method?: string, body?: object, form?: FormData, headers?: object, background?: boolean}} [options] body is
     *   sent as JSON, form as multipart; the method is POST unless given; headers are merged with Content-Type;
     *   background keeps the call out of the activity indicator (polling the user does not wait for)
     * @returns {Promise<{ok: boolean, status: number, body: any}>} status 0 when the server cannot be reached
     */
    async function call(path, options = {}) {
        const init = { method: options.method ?? "POST", headers: { ...(options.headers ?? {}) }, background: Boolean(options.background) };
        if (options.body !== undefined) {
            init.headers["Content-Type"] = "application/json";
            init.body = JSON.stringify(options.body);
        } else if (options.form) {
            init.body = options.form;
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
     * French message of a failed call: the server detail, or a generic text when the detail is
     * pydantic's validation list or absent.
     * @param {{status: number, body: any}} result
     * @returns {string}
     */
    function errorText(result) {
        const detail = result.body ? result.body.detail : null;
        if (typeof detail === "string" && detail) {
            return detail;
        }
        if (Array.isArray(detail)) {
            return INVALID_INPUT_MESSAGE;
        }
        return window.t("Erreur inattendue (code {status})", { status: result.status });
    }

    /**
     * Give a submit button its normal state after a wait: enabled when its form is valid, otherwise
     * disabled until the user has filled the form in again.
     * @param {HTMLButtonElement} button
     */
    function restoreSubmitState(button) {
        const form = button.form;
        button.disabled = form ? !form.checkValidity() : false;
        if (!button.disabled || !form) {
            return;
        }
        const refresh = () => {
            button.disabled = !form.checkValidity();
            if (!button.disabled) {
                form.removeEventListener("input", refresh);
                form.removeEventListener("change", refresh);
            }
        };
        form.addEventListener("input", refresh);
        form.addEventListener("change", refresh);
    }

    /**
     * Show the wait asked by a 429 answer, counting down, and keep the button disabled until it ends.
     * @param {number} seconds whole seconds to wait
     * @param {HTMLElement} message line that shows the remaining time
     * @param {HTMLButtonElement} button submit button to re-enable afterwards
     */
    function startCooldown(seconds, message, button) {
        clearInterval(cooldownTimer);
        let remaining = Math.max(1, Math.ceil(seconds));
        button.disabled = true;
        const tick = () => {
            if (remaining <= 0) {
                clearInterval(cooldownTimer);
                setMessage(message, "", "info");
                restoreSubmitState(button);
                return;
            }
            setMessage(message, window.t("Trop d'essais : patientez {remaining} s avant de réessayer", { remaining }));
            remaining -= 1;
        };
        tick();
        cooldownTimer = setInterval(tick, 1000);
    }

    /**
     * Show why a call failed: the countdown for 429, the server message otherwise.
     * @param {{status: number, body: any}} result
     * @param {HTMLElement} message
     * @param {HTMLButtonElement} button
     */
    function showFailure(result, message, button) {
        if (result.status === 429 && result.body && Number(result.body.retry_after) > 0) {
            startCooldown(Number(result.body.retry_after), message, button);
            return;
        }
        setMessage(message, errorText(result));
    }

    /**
     * Check a new password typed twice.
     * @param {string} password
     * @param {string} confirmation
     * @returns {string|null} the French problem, or null when it is acceptable
     */
    function passwordProblem(password, confirmation) {
        if (password.length < MIN_PASSWORD_LENGTH) {
            return window.t("Le mot de passe doit faire au moins {MIN_PASSWORD_LENGTH} caractères", { MIN_PASSWORD_LENGTH });
        }
        if (password !== confirmation) {
            return window.t("Les deux mots de passe ne sont pas identiques");
        }
        return null;
    }

    /**
     * Reload the page so every module loads its data with the new session.
     */
    function finish() {
        window.location.reload();
    }

    /**
     * Reload after the server restarted (restore, data folder move), unless a password is being
     * typed: a background check can show the lock screen a moment before this reload, which would
     * then erase the password. Nothing is lost by staying, unlocking reloads the page.
     */
    function reloadUnlessTyping() {
        const typing = viewShown && [...screen.querySelectorAll("input[type=password]")].some((input) => input.value);
        if (!typing) {
            window.location.reload();
        }
    }

    /**
     * After an unlock or a recovery, turn the discreet mode on when Options > Affichage asks
     * for it (setting "privacy_on_unlock" = "on"). The browser copy is written before the
     * reload, so the inline script in index.html blurs the amounts from the first paint; the
     * server copy (setting "privacy") keeps the choice for the other pages and devices.
     * Uses call() rather than api.js (see the header); any failure leaves the mode unchanged.
     */
    async function hideAmountsIfAsked() {
        const asked = await call("/settings/privacy_on_unlock", { method: "GET" });
        if (!asked.ok || asked.body?.value !== "on") {
            return;
        }
        try {
            localStorage.setItem("privacy", "on");
        } catch {
            // Storage unavailable: the server copy below still applies after the reload.
        }
        await call("/settings/privacy", { method: "PUT", body: { value: "on" } });
    }

    // ---- Unlock and recovery ----

    /**
     * Show the password form (state locked), or its variant for a session that expired while the
     * server is still unlocked (the recovery link is then hidden: recovery needs a locked server).
     * @param {{expired: boolean, notice?: string}} options notice is a warning shown above the form
     */
    function renderUnlock(options) {
        const { panel, body } = buildPanel(options.expired ? window.t("Session expirée") : window.t("NovaCompte est verrouillé"));
        body.append(folderLine(currentStatus) ?? "");
        if (options.notice) {
            body.appendChild(el("p", "lock-notice warn", options.notice));
        }
        body.appendChild(
            el(
                "p",
                "lock-text",
                options.expired
                    ? window.t("Saisissez votre mot de passe pour continuer.")
                    : window.t("Saisissez votre mot de passe pour accéder à vos données.")
            )
        );
        const form = el("form", "lock-form");
        const { field, input } = makePasswordField(window.t("Mot de passe"), "current-password");
        const message = makeMessage();
        const submit = makeButton(window.t("Déverrouiller"), "primary", "submit");
        const actions = el("div", "lock-actions");
        actions.appendChild(submit);
        if (!options.expired) {
            actions.appendChild(makeLink(window.t("Mot de passe oublié ?"), () => renderRecover({ canGoBack: true, keyfileMissing: false })));
        }
        form.append(field, message, actions);
        form.addEventListener("submit", async (event) => {
            event.preventDefault();
            setMessage(message, "", "info");
            setBusy(submit, true);
            const result = await call("/security/unlock", { body: { password: input.value } });
            setBusy(submit, false);
            if (result.ok) {
                await hideAmountsIfAsked();
                finish();
                return;
            }
            showFailure(result, message, submit);
            input.value = "";
            input.focus();
        });
        body.appendChild(form);
        if (!options.expired && currentStatus && currentStatus.folder_count >= 2) {
            // The other folders one click away, under the password (the user's request after the
            // trial of 13/12/2026: the "Changer de dossier" link alone was not found friendly).
            appendFolderList(body, currentStatus, window.t("Ou ouvrez un autre dossier :"));
        }
        mount(panel);
    }

    /**
     * Empty the two new-password fields after the server refused: they are typed again.
     * @param {{input: HTMLInputElement}} password
     * @param {{input: HTMLInputElement}} confirmation
     */
    function emptyNewPassword(password, confirmation) {
        password.input.value = "";
        confirmation.input.value = "";
    }

    /**
     * Show the recovery form: recovery key and a new password typed twice.
     * @param {{canGoBack: boolean, keyfileMissing: boolean}} options canGoBack adds a link to the
     *   password form; keyfileMissing explains that the key file is gone (recovery is the only way)
     */
    function renderRecover(options) {
        const { panel, body } = buildPanel(options.keyfileMissing ? window.t("Fichier de clés introuvable") : window.t("Mot de passe oublié"));
        body.append(folderLine(currentStatus) ?? "");
        body.appendChild(
            el(
                "p",
                "lock-text",
                options.keyfileMissing
                    ? window.t("Le fichier de clés de votre base est introuvable. Saisissez votre clé de secours pour rouvrir la base et choisir un nouveau mot de passe.")
                    : window.t("Saisissez votre clé de secours et choisissez un nouveau mot de passe.")
            )
        );
        const form = el("form", "lock-form");
        const key = makeField(window.t("Clé de secours"), { className: "lock-key-input", hint: FORGOT_WARNING });
        const password = makePasswordField(window.t("Nouveau mot de passe"), "new-password", window.t("{MIN_PASSWORD_LENGTH} caractères minimum", { MIN_PASSWORD_LENGTH }));
        const confirmation = makePasswordField(window.t("Nouveau mot de passe, une seconde fois"), "new-password");
        const message = makeMessage();
        const submit = makeButton(window.t("Rouvrir avec la clé de secours"), "primary", "submit");
        const actions = el("div", "lock-actions");
        actions.appendChild(submit);
        if (options.canGoBack) {
            actions.appendChild(makeLink(window.t("Retour"), () => renderUnlock({ expired: false })));
        }
        form.append(key.field, password.field, confirmation.field, message, actions);
        form.addEventListener("submit", async (event) => {
            event.preventDefault();
            setMessage(message, "", "info");
            const problem = passwordProblem(password.input.value, confirmation.input.value);
            if (problem) {
                setMessage(message, problem);
                return;
            }
            setBusy(submit, true);
            const result = await call("/security/recover", {
                body: { recovery_key: key.input.value, new_password: password.input.value },
            });
            setBusy(submit, false);
            if (result.ok) {
                await hideAmountsIfAsked();
                finish();
                return;
            }
            showFailure(result, message, submit);
            emptyNewPassword(password, confirmation);
        });
        body.appendChild(form);
        mount(panel);
    }

    /**
     * Show that the key file exists but the database does not. Nothing else is offered: the
     * path cannot be asked to the server while it is locked.
     */
    function renderDatabaseMissing() {
        const { panel, body } = buildPanel(window.t("Base de données introuvable"));
        body.append(folderLine(currentStatus) ?? "");
        body.appendChild(
            el(
                "p",
                "lock-text",
                window.t("Le fichier de la base (newmoney.db) est introuvable dans le dossier data de NovaCompte. Remettez-le à cet endroit, puis rechargez la page.")
            )
        );
        mount(panel);
    }

    // ---- Data folder ----

    /**
     * First launch: where the data lives. The suggested folder is editable; when the code folder
     * still holds a database, the "Déplacer ma base actuelle" box (ticked) shows its full path so
     * the user can check it is the real one. Another device of the network only gets an explanation.
     * @param {{default_data_dir?: string, legacy_data?: boolean, legacy_path?: string}} info status answer
     * @param {{path: string, migrate_legacy: boolean}} [previous] choice to show again (back from the network warning)
     */
    function renderChooseFolder(info, previous) {
        const { panel, body } = buildPanel(window.t("Où ranger vos données ?"));
        if (!info.default_data_dir) {
            body.appendChild(
                el("p", "lock-text", window.t("Le dossier de données se choisit depuis l'ordinateur qui fait tourner NovaCompte."))
            );
            mount(panel);
            return;
        }
        body.appendChild(
            el(
                "p",
                "lock-text",
                window.t("NovaCompte range votre base, ses sauvegardes et vos imports dans le dossier de votre choix, en dehors du dossier de l'application : une réinstallation n'y touche pas. Préférez un disque de cet ordinateur.")
            )
        );
        body.appendChild(
            el(
                "p",
                "lock-text",
                window.t("Trois cas : un dossier vide pour un nouveau départ ; un dossier qui contient déjà une base NovaCompte, reprise telle quelle avec son mot de passe ; ou un dossier vide puis, à l'étape suivante, \"Restaurer un export complet\" pour y remettre un export.")
            )
        );
        const form = el("form", "lock-form");
        const folder = makeField(window.t("Dossier des données"), {
            hint: window.t("Cliquez sur Parcourir... pour le choisir, ou collez son chemin complet. Le dossier est créé s'il n'existe pas. S'il contient déjà une base NovaCompte, elle est reprise telle quelle."),
        });
        folder.input.value = previous ? previous.path : info.default_data_dir;
        const message = makeMessage();
        window.folderPicker.attach(folder.input, (text) => setMessage(message, text));
        form.appendChild(folder.field);
        let move = null;
        if (info.legacy_data) {
            const group = el("div", "lock-move");
            const label = el("label", "check");
            move = document.createElement("input");
            move.type = "checkbox";
            move.checked = previous ? previous.migrate_legacy : true;
            label.append(move, document.createTextNode(window.t("Déplacer ma base actuelle")));
            group.append(
                label,
                el("p", "lock-text", window.t("Base actuelle trouvée dans ce dossier, vérifiez qu'il s'agit bien de la vôtre :")),
                el("p", "lock-path", info.legacy_path),
                el(
                    "p",
                    "hint",
                    window.t("Ses dossiers data, backups et imports sont copiés dans le dossier choisi, vérifiés fichier par fichier, puis supprimés de cet emplacement. En cas d'erreur, rien n'est supprimé.")
                )
            );
            form.appendChild(group);
        }
        const submit = makeButton(window.t("Utiliser ce dossier"), "primary", "submit");
        const actions = el("div", "lock-actions");
        actions.appendChild(submit);
        form.append(message, actions);
        form.addEventListener("submit", (event) => {
            event.preventDefault();
            submitDataFolder(
                { path: folder.input.value, migrate_legacy: Boolean(move && move.checked), confirm_network: false },
                message,
                submit,
                info
            );
        });
        body.appendChild(form);
        appendFolderList(body, info);
        mount(panel);
    }

    /**
     * Send the chosen folder. A network folder comes back as 409 with network: true and the
     * warning, which must be confirmed before the folder is used.
     * @param {{path: string, migrate_legacy: boolean, confirm_network: boolean}} choice
     * @param {HTMLElement} message line for the errors
     * @param {HTMLButtonElement} button busy while the server prepares the folder or moves the data
     * @param {object} info status answer that opened the screen (to come back to it)
     * @returns {Promise<void>}
     */
    async function submitDataFolder(choice, message, button, info) {
        setMessage(message, choice.migrate_legacy ? window.t("Déplacement de vos données en cours...") : window.t("Préparation du dossier..."), "info");
        setBusy(button, true);
        const result = await call("/security/data-dir", { body: choice });
        setBusy(button, false);
        if (result.ok) {
            renderRestart(result.body, "choose_folder");
            return;
        }
        if (result.status === 409 && result.body && result.body.network === true) {
            renderNetworkWarning(choice, errorText(result), info);
            return;
        }
        setMessage(message, "", "info");
        showFailure(result, message, button);
    }

    /**
     * Title of the warning about a folder. On a Mac it may also be one that iCloud or another service takes.
     * @returns {string}
     */
    function riskyFolderTitle() {
        return window.platform.is("mac") ? window.t("Dossier déconseillé") : window.t("Dossier sur le réseau");
    }

    /**
     * Warn that the chosen folder is on a network share; the user may use it anyway or go back.
     * @param {{path: string, migrate_legacy: boolean, confirm_network: boolean}} choice
     * @param {string} warning the server's warning
     * @param {object} info status answer of the folder screen
     */
    function renderNetworkWarning(choice, warning, info) {
        const { panel, body } = buildPanel(riskyFolderTitle());
        body.append(el("p", "lock-notice warn", warning), el("p", "lock-path", choice.path));
        const message = makeMessage();
        const confirm = makeButton(window.t("Utiliser ce dossier quand même"), "primary");
        confirm.addEventListener("click", () => submitDataFolder({ ...choice, confirm_network: true }, message, confirm, info));
        const actions = el("div", "lock-actions");
        actions.append(confirm, makeLink(window.t("Choisir un autre dossier"), () => renderChooseFolder(info, choice)));
        body.append(message, actions);
        mount(panel);
    }

    /**
     * After a data folder change: with a message (start.bat) the server has stopped and must be
     * relaunched by hand; without one (launcher) the page waits for the restarted server. A
     * notice (move skipped, originals left in the code folder, files in clear carried into the
     * new folder) is shown first, and then the page
     * does not reload by itself, so the user can read it.
     * @param {{restart: boolean, message?: string, notice?: string}} answer answer of the folder route
     * @param {string} previousStatus state before the change: the wait ends once the state differs
     */
    function renderRestart(answer, previousStatus) {
        const notice = typeof answer.notice === "string" && answer.notice ? answer.notice : "";
        if (answer.message) {
            const { panel, body } = buildPanel(window.t("Relancez NovaCompte"));
            if (notice) {
                body.appendChild(el("p", "lock-notice warn", notice));
            }
            body.append(
                el("p", "lock-notice info", answer.message),
                el("p", "lock-text", window.t("NovaCompte s'est arrêté. Relancez-le, puis rechargez cette page."))
            );
            const reload = makeButton(window.t("Recharger"), "primary");
            reload.addEventListener("click", () => finish());
            const actions = el("div", "lock-actions");
            actions.appendChild(reload);
            body.appendChild(actions);
            mount(panel);
            return;
        }
        window.restartNotice = notice; // the Mac application shows it before its window goes away
        const { panel, body } = buildPanel(window.t("Redémarrage de NovaCompte"));
        if (notice) {
            body.appendChild(el("p", "lock-notice warn", notice));
        }
        body.appendChild(el("p", "lock-text", window.t("Le dossier est enregistré. NovaCompte redémarre, patientez quelques secondes...")));
        mount(panel);
        waitForRestart(previousStatus, body, Boolean(notice));
    }

    /**
     * Poll the state until the restarted server answers with another state, then reload (or, with
     * keepOpen, offer a "Continuer" button); after RESTART_POLL_ATTEMPTS tries, ask the user to
     * relaunch NovaCompte.
     * @param {string} previousStatus state before the restart
     * @param {HTMLElement} body content area where the outcome goes
     * @param {boolean} [keepOpen=false] true while a notice is on screen: no automatic reload
     * @returns {Promise<void>}
     */
    async function waitForRestart(previousStatus, body, keepOpen = false) {
        for (let attempt = 0; attempt < RESTART_POLL_ATTEMPTS; attempt += 1) {
            await new Promise((resolve) => setTimeout(resolve, RESTART_POLL_MS));
            const info = await readStatus();
            if (info && info.status !== previousStatus) {
                if (!keepOpen) {
                    finish();
                    return;
                }
                const next = makeButton(window.t("Continuer"), "primary");
                next.addEventListener("click", () => finish());
                const actions = el("div", "lock-actions");
                actions.appendChild(next);
                body.append(el("p", "lock-text", window.t("NovaCompte a redémarré.")), actions);
                next.focus();
                return;
            }
        }
        body.appendChild(el("p", "lock-notice warn", window.t("NovaCompte ne redémarre pas : relancez-le, puis rechargez cette page.")));
    }

    /**
     * The chosen data folder is missing (external disk unplugged, network share off). Nothing is
     * created in its place: retry once it is back, or forget it to choose another folder.
     * In server mode the folder is fixed by the configuration (the reset route answers 409), so
     * the screen only says to fix the volume and offers to retry.
     * @param {{data_dir?: string, server_mode?: boolean}} info status answer (data_dir only for this computer)
     */
    function renderDataDirMissing(info) {
        const { panel, body } = buildPanel(window.t("Dossier de données introuvable"));
        if (info.server_mode === true) {
            body.appendChild(
                el(
                    "p",
                    "lock-text",
                    window.t("Le dossier de données du serveur est introuvable. Vérifiez le volume monté dans le conteneur et la variable NEWMONEY_DATA_DIR, puis redémarrez le conteneur.")
                )
            );
            const retry = makeButton(window.t("Réessayer"), "primary");
            retry.addEventListener("click", () => finish());
            const actions = el("div", "lock-actions");
            actions.append(retry);
            body.append(actions);
            mount(panel);
            return;
        }
        if (!info.data_dir) {
            body.appendChild(
                el(
                    "p",
                    "lock-text",
                    window.t("Le dossier de données de NovaCompte est introuvable. Branchez le disque, ou choisissez un autre dossier depuis l'ordinateur qui fait tourner NovaCompte.")
                )
            );
            mount(panel);
            return;
        }
        body.append(
            el("p", "lock-text", window.t("Le dossier de données est introuvable : {data_dir}. Branchez le disque ou choisissez un autre dossier.", { data_dir: info.data_dir })),
            el(
                "p",
                "hint",
                window.t("Choisir un autre dossier ne supprime rien : NovaCompte redémarre et vous demande où ranger vos données. Si le dossier choisi contient déjà votre base, elle est reprise.")
            )
        );
        const message = makeMessage();
        const retry = makeButton(window.t("Réessayer"), "primary");
        retry.addEventListener("click", () => finish());
        const other = makeButton(window.t("Choisir un autre dossier"));
        other.addEventListener("click", async () => {
            setMessage(message, "", "info");
            setBusy(other, true);
            const result = await call("/security/data-dir/reset");
            setBusy(other, false);
            if (result.ok) {
                renderRestart(result.body, "data_dir_missing");
                return;
            }
            showFailure(result, message, other);
        });
        const actions = el("div", "lock-actions");
        actions.append(retry, other);
        body.append(message, actions);
        appendFolderList(body, info);
        mount(panel);
    }

    /**
     * Server mode with a plaintext database (state convert): the conversion is refused there
     * (POST /security/setup answers 409), so the screen gives the way through the Windows
     * application instead of starting the wizard.
     */
    function renderServerConvert() {
        const { panel, body } = buildPanel(window.t("Base non chiffrée"));
        body.append(
            el(
                "p",
                "lock-text",
                window.t("Le serveur a trouvé une base de données non chiffrée. Elle ne peut pas être convertie sur un serveur.")
            ),
            el(
                "p",
                "lock-text",
                window.t("Convertissez-la dans l'application Windows, faites un export complet, puis restaurez cet export sur un serveur dont le dossier de données est vide.")
            )
        );
        mount(panel);
    }

    // ---- Account folders ----

    /**
     * Turn a folder name into something Windows accepts as the last part of a path, for the
     * location proposed to a new folder ("<base> - <name>"): the characters forbidden in a file
     * name become "-", and the trailing dots and spaces Windows silently drops are removed (the
     * folder on disk would otherwise not carry the name shown).
     * @param {string} name folder name typed by the user
     * @returns {string} possibly empty
     */
    function safeFolderName(name) {
        return String(name ?? "")
            .trim()
            .replace(/[\\/:*?"<>|]/g, "-")
            .replace(/[. ]+$/, "");
    }

    /**
     * Write the day of an ISO timestamp as JJ/MM/AAAA, read from the text itself so that no time
     * zone conversion can move it to the day before.
     * @param {string|null|undefined} iso last_opened of a folder
     * @returns {string} empty when there is no usable date
     */
    function formatDay(iso) {
        const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso ?? ""));
        return match ? `${match[3]}/${match[2]}/${match[1]}` : "";
    }

    /**
     * Last element of a folder path, the name the server suggests for an existing folder sent
     * without one (shown in the restart messages until the server answers with the real name).
     * @param {string} path
     * @returns {string}
     */
    function lastPathPart(path) {
        const parts = String(path).replace(/[\\/]+$/, "").split(/[\\/]/);
        return parts[parts.length - 1] || String(path);
    }

    /**
     * Line under the title of a password screen: the name of the open folder and the
     * "Changer de dossier" link. folder_count only reaches the computer running NovaCompte outside
     * server mode, so another device or the server gets null: the callers append
     * `folderLine(currentStatus) ?? ""` (an empty text) to keep a single call in each screen.
     * @param {{folder_count?: number, folder_name?: string}|null} info status answer
     * @returns {HTMLElement|null}
     */
    function folderLine(info) {
        if (!info || typeof info.folder_count !== "number") {
            return null;
        }
        const line = el("div", "lock-folder");
        if (info.folder_name) {
            const current = el("span", "lock-folder-current", `${window.t("Dossier :")} `);
            current.appendChild(el("strong", "", info.folder_name));
            line.appendChild(current);
        }
        line.appendChild(makeLink(window.t("Changer de dossier"), () => renderFolderSwitch(info)));
        return line;
    }

    /** Title of the browser tab as the page sets it, put back when the folder name stops showing. */
    const PAGE_TITLE = document.title;

    /**
     * Name the open folder in the application: tab title "<name> - NovaCompte" and the name next to
     * the brand in the sidebar and in the mobile bar (span.brand-folder, textContent only, the name
     * being user text). Only from two listed folders (design choice: nothing changes on the screen
     * of who has only one); below that, or without a name, the title and the brand go back to
     * normal. folder_count only reaches the computer running NovaCompte outside server mode: when it
     * is absent nothing is touched. Called after an unlock (init) and by Options each time its
     * folder card reloads, so a renaming shows at once.
     * @param {{folder_count?: number, folder_name?: string}|null} info status answer, or the same
     *   fields worked out by Options from the folder list
     */
    function showFolderName(info) {
        if (!info || typeof info.folder_count !== "number") {
            return;
        }
        const name = info.folder_count >= 2 && info.folder_name ? String(info.folder_name) : "";
        document.title = name ? `${name} - NovaCompte` : PAGE_TITLE;
        document.querySelectorAll(".brand-name, .mobile-title").forEach((brand) => {
            let tag = brand.nextElementSibling;
            if (!tag || !tag.classList.contains("brand-folder")) {
                if (!name) {
                    return;
                }
                tag = el("span", "brand-folder");
                brand.after(tag);
            }
            if (!name) {
                tag.remove();
                return;
            }
            tag.textContent = name;
            tag.title = name;
        });
    }

    /**
     * Read the folder list (GET /security/folders, no session needed). Another device gets an
     * empty list from the server.
     * @returns {Promise<{folders: object[], new_folder_base?: string}|null>} null when it cannot be read
     */
    async function loadFolders() {
        const result = await call("/security/folders", { method: "GET" });
        return result.ok && result.body && Array.isArray(result.body.folders) ? result.body : null;
    }

    /**
     * One folder of the list: its name, last opening (JJ/MM/AAAA) and path, then "Ouvrir", or
     * "Introuvable" without a button when the folder is missing on disk (the server would refuse
     * it; Options offers to find it again). Name and path are user text: textContent only.
     * @param {{id: string, name: string, path: string, last_opened?: string|null, exists: boolean}} folder
     * @param {object} info status answer of the screen, to come back to after a refusal
     * @returns {HTMLLIElement}
     */
    function folderRow(folder, info) {
        const row = el("li", "lock-folder-row");
        const text = el("div", "lock-folder-info");
        const day = formatDay(folder.last_opened);
        text.append(
            el("strong", "", folder.name),
            el("span", "lock-folder-date", day ? window.t("Dernière ouverture le {day}", { day }) : window.t("Jamais ouvert")),
            el("span", "lock-path", folder.path)
        );
        row.appendChild(text);
        if (folder.exists) {
            const open = makeButton(window.t("Ouvrir"), "small");
            open.setAttribute("aria-label", window.t("Ouvrir {name}", { name: folder.name }));
            open.addEventListener("click", () => openListedFolder(folder, info));
            row.appendChild(open);
        } else {
            row.appendChild(el("span", "lock-folder-missing", window.t("Introuvable")));
        }
        return row;
    }

    /**
     * Build the list of folders given (the open one already left out by the caller).
     * @param {object[]} folders entries of GET /security/folders
     * @param {object} info status answer of the screen
     * @returns {HTMLUListElement}
     */
    function buildFolderList(folders, info) {
        const list = el("ul", "lock-folder-list");
        folders.forEach((folder) => list.appendChild(folderRow(folder, info)));
        return list;
    }

    /**
     * Open a folder of the list (POST /security/folders/open); a refusal (missing folder, folder
     * removed from the list meanwhile) brings the "Changer de dossier" panel back with the reason.
     * @param {{id: string, name: string}} folder
     * @param {object} info status answer of the screen
     * @returns {Promise<void>}
     */
    async function openListedFolder(folder, info) {
        const failure = await changeFolder(folder.name, () => call("/security/folders/open", { body: { id: folder.id } }));
        if (failure) {
            renderFolderSwitch(info, errorText(failure));
        }
    }

    /**
     * Add the other listed folders under the buttons of the first-launch and missing-folder
     * screens, and under the password form of the locked screen, once read. Nothing is added when the list holds no other folder (always the case
     * for another device, which gets an empty list). The area is marked busy while it loads.
     * @param {HTMLElement} body content area of the screen
     * @param {object} info status answer of the screen
     * @param {string} [intro] sentence shown above the list
     */
    function appendFolderList(body, info, intro = window.t("Ou ouvrez un de vos dossiers de comptes :")) {
        const area = el("div", "lock-folders");
        area.setAttribute("aria-busy", "true");
        body.appendChild(area);
        loadFolders().then((answer) => {
            const others = answer ? answer.folders.filter((folder) => !folder.current) : [];
            if (!others.length) {
                area.remove();
                return;
            }
            area.removeAttribute("aria-busy");
            area.append(el("p", "lock-text", intro), buildFolderList(others, info));
        });
    }

    /**
     * "Changer de dossier" panel: the other folders of the list (most recently opened first, as
     * the server sends them), "Nouveau dossier", "Ouvrir un dossier existant" and "Retour" to the
     * screen it came from.
     * @param {object} info status answer of the screen it came from
     * @param {string} [error] reason of a refused change, shown above the buttons
     */
    function renderFolderSwitch(info, error = "") {
        const { panel, body } = buildPanel(window.t("Changer de dossier"));
        if (info.folder_name) {
            body.appendChild(
                el("p", "lock-text", window.t("Dossier ouvert : \"{folder_name}\". NovaCompte redémarre sur le dossier choisi, qui demande son propre mot de passe.", { folder_name: info.folder_name }))
            );
        }
        const area = el("div", "lock-folders");
        area.setAttribute("aria-busy", "true");
        const message = makeMessage();
        if (error) {
            setMessage(message, error);
        }
        let base = "";
        const create = makeButton(window.t("Nouveau dossier"));
        create.addEventListener("click", () => renderNewFolder(info, base));
        const existing = makeButton(window.t("Ouvrir un dossier existant"));
        existing.addEventListener("click", () => renderExistingFolder(info));
        const actions = el("div", "lock-actions start");
        actions.append(create, existing);
        const back = el("div", "lock-actions start");
        back.appendChild(makeLink(window.t("Retour"), () => renderState(info)));
        body.append(area, message, actions, back);
        mount(panel);
        loadFolders().then((answer) => {
            area.removeAttribute("aria-busy");
            if (!answer) {
                area.appendChild(el("p", "lock-text", window.t("La liste des dossiers n'a pas pu être lue.")));
                return;
            }
            base = typeof answer.new_folder_base === "string" ? answer.new_folder_base : "";
            const others = answer.folders.filter((folder) => !folder.current);
            area.appendChild(others.length ? buildFolderList(others, info) : el("p", "lock-text", window.t("Aucun autre dossier dans la liste.")));
        });
    }

    /**
     * "Nouveau dossier" form: a name and a location, proposed as "<base> - <name>" and kept in
     * step with the name until the user changes the location by hand (typing, pasting or
     * "Parcourir..."); emptying the location makes it follow the name again.
     * @param {object} info status answer of the screen the switch came from
     * @param {string} base new_folder_base of the list (empty: no location is proposed)
     * @param {{name: string, path: string, edited: boolean, error?: string}} [previous] form shown
     *   again after a refusal or back from the network warning
     */
    function renderNewFolder(info, base, previous) {
        const { panel, body } = buildPanel(window.t("Nouveau dossier"));
        body.appendChild(
            el(
                "p",
                "lock-text",
                window.t("Un dossier de comptes à part, avec sa propre base et son propre mot de passe. NovaCompte redémarre dessus, puis vous guide pour créer la base ou restaurer un export complet.")
            )
        );
        const form = el("form", "lock-form");
        const name = makeField(window.t("Nom du dossier"), { hint: window.t("Par exemple \"Comptes perso\" ou \"Association\", {FOLDER_NAME_MAX} caractères au plus.", { FOLDER_NAME_MAX }) });
        name.input.maxLength = FOLDER_NAME_MAX;
        const location = makeField(window.t("Emplacement"), {
            hint: window.t("Un dossier vide ou qui n'existe pas encore : il est créé. Cliquez sur Parcourir... pour le choisir, ou collez son chemin complet."),
        });
        const message = makeMessage();
        form.append(name.field, location.field);
        window.folderPicker.attach(location.input, (text) => setMessage(message, text));
        let edited = previous ? previous.edited : false;
        name.input.value = previous ? previous.name : "";
        location.input.value = previous ? previous.path : "";
        name.input.addEventListener("input", () => {
            if (!edited) {
                const safe = safeFolderName(name.input.value);
                location.input.value = base && safe ? `${base} - ${safe}` : "";
            }
        });
        location.input.addEventListener("input", () => {
            edited = location.input.value.trim() !== "";
        });
        const submit = makeButton(window.t("Créer et ouvrir"), "primary", "submit");
        const actions = el("div", "lock-actions");
        actions.append(submit, makeLink(window.t("Retour"), () => renderFolderSwitch(info)));
        form.append(message, actions);
        if (previous && previous.error) {
            setMessage(message, previous.error);
        }
        form.addEventListener("submit", (event) => {
            event.preventDefault();
            const choice = { mode: "new", path: location.input.value.trim(), name: name.input.value.trim(), confirm_network: false };
            const back = (error) => renderNewFolder(info, base, { name: name.input.value, path: location.input.value, edited, error });
            submitFolderChoice(choice, choice.name, back);
        });
        body.appendChild(form);
        mount(panel);
    }

    /**
     * "Ouvrir un dossier existant" form: a folder that already holds a NovaCompte base, and an
     * optional name (the server names it after the folder when it is left empty; a folder already
     * in the list is simply opened under its name).
     * @param {object} info status answer of the screen the switch came from
     * @param {{name: string, path: string, error?: string}} [previous] form shown again after a refusal
     */
    function renderExistingFolder(info, previous) {
        const { panel, body } = buildPanel(window.t("Ouvrir un dossier existant"));
        body.appendChild(
            el(
                "p",
                "lock-text",
                window.t("Un dossier qui contient déjà une base NovaCompte. Il est ajouté à la liste, puis NovaCompte redémarre dessus et demande son mot de passe.")
            )
        );
        const form = el("form", "lock-form");
        const location = makeField(window.t("Dossier"), { hint: window.t("Cliquez sur Parcourir... pour le choisir, ou collez son chemin complet.") });
        const name = makeField(window.t("Nom du dossier"), { hint: window.t("Facultatif : laissé vide, le nom du dossier sur le disque est repris.") });
        name.input.required = false;
        name.input.maxLength = FOLDER_NAME_MAX;
        const message = makeMessage();
        form.append(location.field, name.field);
        window.folderPicker.attach(location.input, (text) => setMessage(message, text));
        location.input.value = previous ? previous.path : "";
        name.input.value = previous ? previous.name : "";
        const submit = makeButton(window.t("Ouvrir ce dossier"), "primary", "submit");
        const actions = el("div", "lock-actions");
        actions.append(submit, makeLink(window.t("Retour"), () => renderFolderSwitch(info)));
        form.append(message, actions);
        if (previous && previous.error) {
            setMessage(message, previous.error);
        }
        form.addEventListener("submit", (event) => {
            event.preventDefault();
            const path = location.input.value.trim();
            const typed = name.input.value.trim();
            const choice = { mode: "existing", path, name: typed || null, confirm_network: false };
            const back = (error) => renderExistingFolder(info, { name: name.input.value, path: location.input.value, error });
            submitFolderChoice(choice, typed || lastPathPart(path), back);
        });
        body.appendChild(form);
        mount(panel);
    }

    /**
     * Send a new or existing folder (POST /security/folders). A network folder comes back as 409
     * with network: true and must be confirmed first; any other refusal goes back to the form.
     * @param {{mode: "new"|"existing", path: string, name: string|null, confirm_network: boolean}} choice
     * @param {string} displayName name shown in the restart messages
     * @param {(error: string) => void} back shows the form again with the reason
     * @returns {Promise<void>}
     */
    async function submitFolderChoice(choice, displayName, back) {
        const failure = await changeFolder(displayName, () => call("/security/folders", { body: choice }));
        if (!failure) {
            return;
        }
        if (failure.status === 409 && failure.body && failure.body.network === true && !choice.confirm_network) {
            renderFolderNetworkWarning(choice, displayName, errorText(failure), back);
            return;
        }
        back(errorText(failure));
    }

    /**
     * Warn that the folder is on a network share, as renderNetworkWarning does at first launch:
     * use it anyway (confirm_network) or go back to the form.
     * @param {object} choice request refused with network: true
     * @param {string} displayName name shown in the restart messages
     * @param {string} warning the server's warning
     * @param {(error: string) => void} back shows the form again
     */
    function renderFolderNetworkWarning(choice, displayName, warning, back) {
        const { panel, body } = buildPanel(riskyFolderTitle());
        body.append(el("p", "lock-notice warn", warning), el("p", "lock-path", choice.path));
        const confirm = makeButton(window.t("Utiliser ce dossier quand même"), "primary");
        confirm.addEventListener("click", () => submitFolderChoice({ ...choice, confirm_network: true }, displayName, back));
        const actions = el("div", "lock-actions");
        actions.append(confirm, makeLink(window.t("Choisir un autre dossier"), () => back("")));
        body.appendChild(actions);
        mount(panel);
    }

    /**
     * Change the open folder: say first that NovaCompte is about to restart (the screen is about
     * to go away), send the request, then wait for the restarted server.
     * @param {string} name folder name shown in the messages
     * @param {() => Promise<{ok: boolean, status: number, body: any}>} request sends the change with call()
     * @returns {Promise<{ok: boolean, status: number, body: any}|null>} the refused answer, for the
     *   caller to show again with its form; null once the wait has started
     */
    async function changeFolder(name, request) {
        const previousFolderId = currentStatus ? currentStatus.folder_id : undefined;
        const { panel, body } = buildPanel(window.t("Changement de dossier"));
        body.appendChild(el("p", "lock-notice info", window.t("NovaCompte va redémarrer pour ouvrir \"{name}\".", { name })));
        mount(panel);
        const result = await request();
        if (!result.ok) {
            return result;
        }
        const answer = result.body ?? {};
        waitForFolder(previousFolderId, answer.folder_name || name, answer);
        return null;
    }

    /**
     * Wait for NovaCompte to come back on the chosen folder, then reload the page, which shows the
     * password screen of that folder. Without automatic restart (start.bat: answer.message is
     * present) the server has only stopped: say so with the folder name, without waiting.
     *
     * The poll compares folder_id of /security/status with the one before the change rather than
     * the state, which is usually "locked" before and after. It is a background call (out of the
     * activity count, the whole wait being tracked with its own label), and a failed call is
     * expected while the server restarts: it only means "not yet". Landing on choose_folder also
     * ends the wait, unless the wait started from that state. Exposed for Options
     * (window.newMoneyFolders), which changes folder with a session open.
     * name may be empty: a deletion for good that leaves no folder restarts on the first-launch
     * choice, and the messages then name no folder. When the wait gives up, a "Recharger" button
     * follows the warning, as in the start.bat case.
     * @param {string|null|undefined} previousFolderId folder_id of the status before the change
     * @param {string} name name of the folder being opened, empty when none is
     * @param {{restart?: boolean, message?: string}} answer DataDirResult of the folder route
     * @returns {Promise<void>}
     */
    async function waitForFolder(previousFolderId, name, answer) {
        if (answer && answer.message) {
            const { panel, body } = buildPanel(window.t("Relancez NovaCompte"));
            body.append(
                el("p", "lock-notice info", answer.message),
                el("p", "lock-text", window.t("NovaCompte s'est arrêté. Relancez-le, puis rechargez cette page."))
            );
            if (name) {
                body.appendChild(el("p", "lock-text", window.t("Dossier choisi : \"{name}\".", { name })));
            }
            body.appendChild(reloadActions());
            mount(panel);
            return;
        }
        const { panel, body } = buildPanel(window.t("Redémarrage de NovaCompte"));
        body.appendChild(el("p", "lock-text", name
            ? window.t("Ouverture de \"{name}\"... NovaCompte redémarre, patientez quelques secondes.", { name })
            : window.t("NovaCompte redémarre, patientez quelques secondes.")));
        mount(panel);
        const before = previousFolderId ?? null;
        const startedOn = currentStatus ? currentStatus.status : null;
        const arrived = await window.activity.track(async () => {
            for (let attempt = 0; attempt < RESTART_POLL_ATTEMPTS; attempt += 1) {
                await new Promise((resolve) => setTimeout(resolve, RESTART_POLL_MS));
                const info = await readStatus(true);
                if (!info) {
                    continue;
                }
                if ((info.folder_id ?? null) !== before || (info.status === "choose_folder" && startedOn !== "choose_folder")) {
                    return true;
                }
            }
            return false;
        }, name ? window.t("Ouverture de \"{name}\"...", { name }) : window.t("Redémarrage de NovaCompte..."));
        if (arrived) {
            finish();
            return;
        }
        body.append(el("p", "lock-notice warn", window.t("NovaCompte ne redémarre pas : relancez-le, puis rechargez cette page.")), reloadActions());
    }

    /**
     * Action row holding a single "Recharger" button that reloads the page, for the screens that
     * end a folder change without the page reloading by itself.
     * @returns {HTMLElement}
     */
    function reloadActions() {
        const reload = makeButton(window.t("Recharger"), "primary");
        reload.addEventListener("click", () => finish());
        const actions = el("div", "lock-actions");
        actions.appendChild(reload);
        return actions;
    }

    // ---- First-run wizard ----

    /**
     * Step counter text: the purge step only exists for a converted database, the Money step
     * only when the box "Je viens de Microsoft Money" was ticked on a fresh install.
     * @param {number} step 1 to 4
     * @returns {string}
     */
    function stepLabel(step) {
        return window.t("Étape {step} sur {total}", { step, total: wizard.mode === "convert" || wizard.money ? 4 : 3 });
    }

    /**
     * Wizard step 1: what is about to happen. A fresh install also offers to adopt an existing database.
     * When the server asks for the setup token (server mode), a required "Jeton d'installation"
     * field is shown and its value is kept for the first-run calls; a refused token (403) lands
     * back here with the server message.
     * @param {"setup"|"convert"} mode
     */
    function renderWizardIntro(mode) {
        wizard.mode = mode;
        wizard.recoveryKey = "";
        wizard.backups = [];
        wizard.warning = "";
        wizard.previousKeyfile = "";
        wizard.money = false;
        wizardSession = false;
        const { panel, body } = buildPanel(
            mode === "convert" ? window.t("Chiffrer votre base") : window.t("Bienvenue dans NovaCompte"),
            { step: stepLabel(1) }
        );
        body.append(folderLine(currentStatus) ?? "");
        const lines =
            mode === "convert"
                ? [
                      window.t("NovaCompte a trouvé une base de données non chiffrée. Elle va être chiffrée sur place : une copie de sécurité est faite avant, et si quelque chose échoue votre base d'origine reste intacte."),
                      window.t("Vous allez choisir un mot de passe, puis recevoir une clé de secours à ranger hors de cet ordinateur. Elle est le seul moyen de rouvrir vos données si vous oubliez le mot de passe."),
                  ]
                : [
                      window.t("NovaCompte chiffre vos données : sans votre mot de passe, personne ne peut les lire, même en copiant le fichier de la base."),
                      window.t("Vous allez choisir un mot de passe, puis recevoir une clé de secours à ranger hors de cet ordinateur. Elle est le seul moyen de rouvrir vos données si vous oubliez le mot de passe."),
                  ];
        lines.forEach((line) => body.appendChild(el("p", "lock-text", line)));
        const actions = el("div", "lock-actions");
        let tokenField = null;
        let tokenMessage = null;
        if (setupTokenRequired) {
            tokenField = makeField(window.t("Jeton d'installation"), {
                hint: window.t("Il est affiché dans le journal du serveur : docker compose logs newmoney"),
            });
            tokenField.input.required = true;
            tokenField.input.value = setupToken;
            tokenField.input.autocomplete = "off";
            tokenMessage = makeMessage();
            body.append(tokenField.field, tokenMessage);
            if (setupTokenError) {
                setMessage(tokenMessage, setupTokenError);
                setupTokenError = "";
            }
        }
        /**
         * Keep the typed setup token before leaving the intro screen. Every way out of the intro
         * (Commencer, restore, import) calls a route that requires the token, so all three go
         * through this check.
         * @returns {boolean} true when the token is stored (or not required), false when it is empty
         */
        function captureSetupToken() {
            if (!tokenField) {
                return true;
            }
            setupToken = tokenField.input.value.trim();
            if (!setupToken) {
                setMessage(tokenMessage, window.t("Saisissez le jeton d'installation"));
                return false;
            }
            return true;
        }
        const next = makeButton(window.t("Commencer"), "primary");
        next.addEventListener("click", () => {
            if (captureSetupToken()) {
                renderWizardPassword();
            }
        });
        actions.appendChild(next);
        if (mode === "setup") {
            const moneyLabel = el("label", "check");
            const moneyBox = document.createElement("input");
            moneyBox.type = "checkbox";
            moneyBox.addEventListener("change", () => {
                wizard.money = moneyBox.checked;
            });
            moneyLabel.append(moneyBox, document.createTextNode(window.t("Je viens de Microsoft Money")));
            body.append(moneyLabel, el("p", "hint", window.t("Vous pourrez reprendre votre fichier Money (.mny) à la fin de l'assistant.")));
            actions.appendChild(
                makeLink(window.t("Restaurer un export complet"), () => {
                    if (captureSetupToken()) {
                        renderRestoreExport();
                    }
                })
            );
            actions.appendChild(
                makeLink(window.t("J'ai déjà une base"), () => {
                    if (captureSetupToken()) {
                        renderImport();
                    }
                })
            );
        }
        body.appendChild(actions);
        mount(panel);
    }

    /**
     * Wizard step 2: the password, typed twice. The server creates (or converts) the database
     * on submit and answers with the recovery key.
     */
    function renderWizardPassword() {
        const convert = wizard.mode === "convert";
        const { panel, body } = buildPanel(window.t("Choisissez votre mot de passe"), { step: stepLabel(2) });
        body.appendChild(
            el("p", "lock-text", window.t("Il vous sera demandé à chaque ouverture de NovaCompte. Il ne peut pas être retrouvé sans la clé de secours."))
        );
        const form = el("form", "lock-form");
        const password = makePasswordField(window.t("Mot de passe"), "new-password", window.t("{MIN_PASSWORD_LENGTH} caractères minimum, aucune autre règle", { MIN_PASSWORD_LENGTH }));
        const confirmation = makePasswordField(window.t("Mot de passe, une seconde fois"), "new-password");
        const message = makeMessage();
        const submit = makeButton(convert ? window.t("Chiffrer ma base") : window.t("Créer ma base chiffrée"), "primary", "submit");
        const actions = el("div", "lock-actions");
        actions.append(submit, makeLink(window.t("Retour"), () => renderWizardIntro(wizard.mode)));
        form.append(password.field, confirmation.field, message, actions);
        form.addEventListener("submit", async (event) => {
            event.preventDefault();
            const problem = passwordProblem(password.input.value, confirmation.input.value);
            if (problem) {
                setMessage(message, problem);
                return;
            }
            setMessage(message, convert ? window.t("Chiffrement en cours, cela peut prendre quelques secondes...") : window.t("Création en cours..."), "info");
            setBusy(submit, true);
            const result = await call("/security/setup", {
                body: { password: password.input.value },
                headers: setupHeaders(),
            });
            setBusy(submit, false);
            if (backToIntroOnForbidden(result)) {
                return;
            }
            if (result.ok) {
                wizardSession = true;
                wizard.recoveryKey = String(result.body.recovery_key);
                wizard.backups = Array.isArray(result.body.plaintext_backups) ? result.body.plaintext_backups : [];
                wizard.warning = "";
                wizard.previousKeyfile = typeof result.body.previous_keyfile === "string" ? result.body.previous_keyfile : "";
                renderKeyStep();
                return;
            }
            if (result.status === 500 && result.body && typeof result.body.recovery_key === "string") {
                // Encrypted but not opened: the key is the only copy, the password unlocks after a reload.
                wizard.recoveryKey = result.body.recovery_key;
                wizard.backups = [];
                wizard.warning = errorText(result);
                wizard.previousKeyfile = typeof result.body.previous_keyfile === "string" ? result.body.previous_keyfile : "";
                renderKeyStep();
                return;
            }
            setMessage(message, "", "info");
            showFailure(result, message, submit);
            emptyNewPassword(password, confirmation);
        });
        body.appendChild(form);
        mount(panel);
    }

    /**
     * Normalize a recovery key typed by the user: uppercase letters and digits only, with 0 read
     * as O and 8 as B, like the server does (both are outside the key alphabet).
     * @param {string} text
     * @returns {string}
     */
    function normalizeKey(text) {
        return String(text).replace(/[\s-]/g, "").toUpperCase().replace(/0/g, "O").replace(/8/g, "B");
    }

    /**
     * Tell whether the control entry equals the first 4 groups of the recovery key
     * (case, dashes and spaces ignored).
     * @param {string} typed
     * @param {string} key the full recovery key
     * @returns {boolean}
     */
    function keyControlMatches(typed, key) {
        const expected = normalizeKey(key).slice(0, KEY_CONTROL_GROUPS * KEY_GROUP_SIZE);
        return expected.length === KEY_CONTROL_GROUPS * KEY_GROUP_SIZE && normalizeKey(typed) === expected;
    }

    /**
     * Build the recovery key as a block of groups that never break in the middle.
     * @param {string} key dash-separated groups
     * @returns {HTMLElement}
     */
    function buildKeyBlock(key) {
        const block = el("code", "lock-key");
        const groups = key.split("-");
        groups.forEach((group, index) => {
            block.appendChild(el("span", "", index < groups.length - 1 ? `${group}-` : group));
        });
        return block;
    }

    /**
     * Build the sheet that is printed instead of the screen (shown only by @media print).
     * @param {string} key the recovery key
     * @returns {HTMLElement}
     */
    function buildPrintSheet(key) {
        const sheet = el("div", "lock-print-sheet");
        sheet.append(
            el("h1", "", window.t("NovaCompte : clé de secours")),
            el("p", "lock-print-date", window.t("Créée le {locale}", { locale: new Date().toLocaleDateString(window.i18n.locale) })),
            buildKeyBlock(key),
            el(
                "p",
                "",
                window.t("Cette clé rouvre vos données si vous oubliez votre mot de passe. Conservez cette feuille dans un endroit sûr, hors de l'ordinateur.")
            ),
            el("p", "", FORGOT_WARNING)
        );
        return sheet;
    }

    /**
     * Save the recovery key as a .txt file, built in the browser (nothing goes back to the server).
     * @param {string} key the recovery key
     */
    function downloadRecoveryKey(key) {
        const content = [
            window.t("NovaCompte : clé de secours"),
            "",
            window.t("Créée le {locale}", { locale: new Date().toLocaleDateString(window.i18n.locale) }),
            "",
            window.t("Clé : {key}", { key }),
            "",
            window.t("Cette clé rouvre vos données si vous oubliez votre mot de passe."),
            window.t("Rangez ce fichier hors de l'ordinateur (clé USB, coffre...) et supprimez-le d'ici."),
            FORGOT_WARNING,
            "",
        ].join("\r\n");
        const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = KEY_FILE_NAME;
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    }

    /**
     * Warn before the page is closed or reloaded while the recovery key is on screen: it is
     * shown once and cannot be displayed again.
     * @param {boolean} on
     */
    function guardUnload(on) {
        window.unsaved.set("recovery-key", on);
    }

    /**
     * Wizard step 3: the recovery key, with print and download, the mandatory "put in a safe
     * place" box and the control entry of its first 4 groups. Continue stays disabled until both are done.
     */
    function renderKeyStep() {
        const key = wizard.recoveryKey;
        const { panel, body } = buildPanel(window.t("Votre clé de secours"), { step: stepLabel(3), wide: true });
        if (wizard.warning) {
            body.appendChild(el("p", "lock-notice warn", wizard.warning));
        }
        if (wizard.previousKeyfile) {
            body.appendChild(
                el(
                    "p",
                    "lock-notice info",
                    window.t("Un ancien fichier de clés a été trouvé : il a été conservé sous le nom \"{previousKeyfile}\" dans le dossier data. {PREVIOUS_KEYFILE_NOTE}", { previousKeyfile: wizard.previousKeyfile, PREVIOUS_KEYFILE_NOTE })
                )
            );
        }
        body.appendChild(
            el(
                "p",
                "lock-text",
                `${window.t("Cette clé s'affiche une seule fois. Imprimez-la ou téléchargez-la, puis rangez-la hors de cet ordinateur.")} ${FORGOT_WARNING}`
            )
        );
        body.appendChild(buildKeyBlock(key));

        const tools = el("div", "lock-actions start");
        const print = makeButton(window.t("Imprimer"));
        print.prepend(icon("printer"));
        print.addEventListener("click", () => window.print());
        const download = makeButton(window.t("Télécharger en .txt"));
        download.prepend(icon("download"));
        download.addEventListener("click", () => downloadRecoveryKey(key));
        tools.append(print, download);
        body.appendChild(tools);

        const confirmLabel = el("label", "check");
        const confirmBox = document.createElement("input");
        confirmBox.type = "checkbox";
        confirmLabel.append(confirmBox, document.createTextNode(window.t("J'ai mis ma clé de secours en lieu sûr")));
        const control = makeField(window.t("Pour confirmer, saisissez les 4 premiers groupes de la clé"), {
            className: "lock-key-input",
            hint: window.t("Les 4 premiers groupes de 4 caractères, avec ou sans tirets."),
        });
        const status = el("p", "lock-message");
        const next = makeButton(window.t("Continuer"), "primary");
        next.disabled = true;
        const refresh = () => {
            const typed = control.input.value.trim() !== "";
            const matches = keyControlMatches(control.input.value, key);
            control.input.setAttribute("aria-invalid", typed && !matches ? "true" : "false");
            if (typed && !matches && normalizeKey(control.input.value).length >= KEY_CONTROL_GROUPS * KEY_GROUP_SIZE) {
                setMessage(status, window.t("La saisie ne correspond pas au début de la clé affichée"));
            } else {
                setMessage(status, "", "info");
            }
            next.disabled = !(confirmBox.checked && matches);
        };
        confirmBox.addEventListener("change", refresh);
        control.input.addEventListener("input", refresh);
        next.addEventListener("click", () => {
            guardUnload(false);
            wizard.recoveryKey = "";
            wizard.warning = "";
            wizard.previousKeyfile = "";
            if (wizard.backups.length) {
                renderPurgeStep();
            } else if (wizard.money) {
                renderMoneyStep();
            } else {
                finish();
            }
        });
        const nextRow = el("div", "lock-actions start");
        nextRow.appendChild(next);
        body.append(confirmLabel, control.field, status, nextRow);
        guardUnload(true);
        mount(panel, buildPrintSheet(key));
    }

    /**
     * Wizard step 4 (converted database): the plaintext copies of the backups folder, none
     * ticked. "Supprimer la sélection" deletes the ticked ones, "Garder pour l'instant" keeps all.
     */
    function renderPurgeStep() {
        const { panel, body } = buildPanel(window.t("Copies non chiffrées"), { step: stepLabel(4), wide: true });
        body.appendChild(
            el(
                "p",
                "lock-text",
                window.t("Votre base est chiffrée, mais le dossier des sauvegardes contient encore des copies en clair, lisibles par n'importe qui. Cochez celles à supprimer. Rien n'est coché par défaut : vous pouvez les garder le temps de vérifier votre base chiffrée.")
            )
        );
        const list = el("ul", "lock-backups");
        const boxes = wizard.backups.map((filename) => {
            const item = el("li");
            const label = el("label", "check");
            const box = document.createElement("input");
            box.type = "checkbox";
            box.value = filename;
            label.append(box, document.createTextNode(filename));
            item.appendChild(label);
            list.appendChild(item);
            return box;
        });
        body.appendChild(list);
        body.appendChild(el("p", "lock-notice info", window.t("Rappel : {BACKUP_COPIES_REMINDER}.", { BACKUP_COPIES_REMINDER })));
        const message = makeMessage();
        const remove = makeButton(window.t("Supprimer la sélection"), "primary");
        remove.disabled = true;
        const keep = makeButton(window.t("Garder pour l'instant"));
        const actions = el("div", "lock-actions start");
        actions.append(remove, keep);
        body.append(message, actions);
        boxes.forEach((box) =>
            box.addEventListener("change", () => {
                remove.disabled = !boxes.some((other) => other.checked);
            })
        );
        keep.addEventListener("click", () => finish());
        remove.addEventListener("click", async () => {
            const filenames = boxes.filter((box) => box.checked).map((box) => box.value);
            setMessage(message, "", "info");
            setBusy(remove, true);
            const result = await call("/security/purge-plaintext-backups", { body: { filenames } });
            setBusy(remove, false);
            if (result.ok) {
                renderPurgeDone(Array.isArray(result.body.deleted) ? result.body.deleted.length : filenames.length);
                return;
            }
            if (result.status === 423 || result.status === 401) {
                // Locked (or session ended) while the wizard was open: nothing was deleted.
                wizardSession = false;
                renderUnlock({ expired: result.status === 401, notice: PURGE_LOCKED_MESSAGE });
                return;
            }
            showFailure(result, message, remove);
        });
        mount(panel);
    }

    /**
     * Confirm a purge, with the reminder about copies already sent elsewhere.
     * @param {number} count number of copies deleted
     */
    function renderPurgeDone(count) {
        const { panel, body } = buildPanel(window.t("Copies supprimées"), { wide: true });
        body.appendChild(el("p", "lock-text", count === 1 ? window.t("1 copie en clair a été supprimée.") : window.t("{count} copies en clair ont été supprimées.", { count })));
        body.appendChild(el("p", "lock-notice info", window.t("Rappel : {BACKUP_COPIES_REMINDER}.", { BACKUP_COPIES_REMINDER })));
        const done = makeButton(window.t("Terminer"), "primary");
        done.addEventListener("click", () => finish());
        const actions = el("div", "lock-actions start");
        actions.appendChild(done);
        body.appendChild(actions);
        mount(panel);
    }

    /**
     * "J'ai déjà une base": adopt an encrypted database file with its recovery key and a new
     * password (fresh install only; the server refuses it once configured).
     */
    function renderImport() {
        const { panel, body } = buildPanel(window.t("Reprendre une base existante"));
        body.appendChild(
            el(
                "p",
                "lock-text",
                window.t("Choisissez le fichier de votre base chiffrée (newmoney.db ou une sauvegarde), saisissez sa clé de secours et choisissez un nouveau mot de passe.")
            )
        );
        const form = el("form", "lock-form");
        const fileField = el("div", "field");
        const fileInput = document.createElement("input");
        fileInput.type = "file";
        fileInput.required = true;
        fileInput.id = nextId("lock-field");
        const fileLabel = el("label", "", window.t("Fichier de la base"));
        fileLabel.htmlFor = fileInput.id;
        fileField.append(fileLabel, fileInput);
        const key = makeField(window.t("Clé de secours de cette base"), { className: "lock-key-input" });
        const password = makePasswordField(window.t("Nouveau mot de passe"), "new-password", window.t("{MIN_PASSWORD_LENGTH} caractères minimum", { MIN_PASSWORD_LENGTH }));
        const confirmation = makePasswordField(window.t("Nouveau mot de passe, une seconde fois"), "new-password");
        const message = makeMessage();
        const submit = makeButton(window.t("Importer cette base"), "primary", "submit");
        const actions = el("div", "lock-actions");
        actions.append(submit, makeLink(window.t("Retour"), () => renderWizardIntro("setup")));
        form.append(fileField, key.field, password.field, confirmation.field, message, actions);
        form.addEventListener("submit", async (event) => {
            event.preventDefault();
            setMessage(message, "", "info");
            const problem = passwordProblem(password.input.value, confirmation.input.value);
            if (problem) {
                setMessage(message, problem);
                return;
            }
            const data = new FormData();
            data.set("file", fileInput.files[0]);
            data.set("recovery_key", key.input.value);
            data.set("new_password", password.input.value);
            setMessage(message, window.t("Import en cours..."), "info");
            setBusy(submit, true);
            const result = await call("/security/import-existing", { form: data, headers: setupHeaders() });
            setBusy(submit, false);
            if (backToIntroOnForbidden(result)) {
                return;
            }
            if (result.ok) {
                finish();
                return;
            }
            setMessage(message, "", "info");
            showFailure(result, message, submit);
            emptyNewPassword(password, confirmation);
        });
        body.appendChild(form);
        mount(panel);
    }

    /**
     * "Restaurer un export complet": install a full export (zip from Options > Sauvegardes) in
     * this empty folder and unlock with the password in use when it was made (fresh install
     * only; the server refuses it once a base exists). No recovery key needed: the key file
     * travels in the export.
     */
    function renderRestoreExport() {
        const { panel, body } = buildPanel(window.t("Restaurer un export complet"));
        body.appendChild(
            el(
                "p",
                "lock-text",
                window.t("Choisissez le fichier d'export complet (NovaCompte-export-....zip) et saisissez le mot de passe utilisé au moment de l'export. Toutes vos données, réglages et vues compris, sont remises dans ce dossier.")
            )
        );
        const form = el("form", "lock-form");
        const fileField = el("div", "field");
        const fileInput = document.createElement("input");
        fileInput.type = "file";
        fileInput.accept = ".zip";
        fileInput.required = true;
        fileInput.id = nextId("lock-field");
        const fileLabel = el("label", "", window.t("Fichier d'export complet"));
        fileLabel.htmlFor = fileInput.id;
        fileField.append(fileLabel, fileInput);
        const password = makePasswordField(window.t("Mot de passe de l'export"), "current-password");
        const message = makeMessage();
        const submit = makeButton(window.t("Restaurer cet export"), "primary", "submit");
        const actions = el("div", "lock-actions");
        actions.append(submit, makeLink(window.t("Retour"), () => renderWizardIntro("setup")));
        form.append(fileField, password.field, message, actions);
        form.addEventListener("submit", async (event) => {
            event.preventDefault();
            if (!fileInput.files[0]) {
                setMessage(message, window.t("Choisissez le fichier d'export complet"));
                return;
            }
            const data = new FormData();
            data.set("file", fileInput.files[0]);
            data.set("password", password.input.value);
            setMessage(message, window.t("Restauration en cours..."), "info");
            setBusy(submit, true);
            const result = await call("/security/restore-export", { form: data, headers: setupHeaders() });
            setBusy(submit, false);
            if (backToIntroOnForbidden(result)) {
                return;
            }
            if (result.ok) {
                finish();
                return;
            }
            setMessage(message, "", "info");
            showFailure(result, message, submit);
        });
        body.appendChild(form);
        mount(panel);
    }

    /**
     * Wizard step 4 (fresh install, box "Je viens de Microsoft Money" ticked): take over a Money
     * file (.mny) with its password. POST /imports/money is a normal authenticated route (the
     * session opened by the setup), so it takes no setup token. On success finish() reloads the
     * page and the Import tab shows the summary kept by the server. The password is read into a
     * local variable and the field emptied before the request, and never stored. A lost answer
     * (network, 502/503/504) is settled by asking whether an import still runs (until it ends, for a
     * bounded time) and whether the database is still empty; an unknown outcome is never called a failure.
     */
    async function renderMoneyStep() {
        const { panel, body } = buildPanel(window.t("Reprendre Microsoft Money"), { step: stepLabel(4) });
        const message = makeMessage();
        setMessage(message, window.t("Vérification..."), "info");
        body.appendChild(message);
        mount(panel);
        /**
         * The session ended while the wizard was open: the lock screen takes over.
         * @param {{status: number}} result failed call result
         * @param {string} [notice] what the lock screen says; by default that nothing was imported
         * @returns {boolean} true when the answer was a refusal (401/423) and the lock screen is shown
         */
        const lockedMeanwhile = (result, notice) => {
            if (result.status !== 401 && result.status !== 423) {
                return false;
            }
            wizardSession = false;
            renderUnlock({
                expired: result.status === 401,
                notice: notice ?? window.t("NovaCompte s'est verrouillé pendant l'assistant (inactivité) : la reprise n'a pas eu lieu. Déverrouillez avec votre mot de passe, puis reprenez votre fichier depuis l'onglet Import."),
            });
            return true;
        };
        const availability = await call("/imports/money/available", { method: "GET" });
        if (lockedMeanwhile(availability)) {
            return;
        }
        const info = availability.ok && availability.body ? availability.body : null;
        if (!info || info.java === false || info.available === false) {
            const text = !info
                ? errorText(availability)
                : info.java === false
                  ? window.t("La reprise Money n'est pas disponible dans cette installation.")
                  : window.t("Cette base contient déjà des données : la reprise Money se fait dans un dossier neuf.");
            setMessage(message, text, info ? "info" : "err");
            const proceed = makeButton(window.t("Continuer"), "primary");
            proceed.addEventListener("click", () => finish());
            const row = el("div", "lock-actions start");
            row.appendChild(proceed);
            body.appendChild(row);
            return;
        }
        setMessage(message, "", "info");
        body.insertBefore(
            el("p", "lock-text", window.t("Choisissez votre fichier Money (.mny) et saisissez son mot de passe. Fermez Money avant de continuer. Votre fichier n'est pas modifié.")),
            message
        );
        const form = el("form", "lock-form");
        const fileField = el("div", "field");
        const fileInput = document.createElement("input");
        fileInput.type = "file";
        fileInput.accept = ".mny";
        fileInput.required = true;
        fileInput.id = nextId("lock-field");
        const fileLabel = el("label", "", window.t("Fichier Money"));
        fileLabel.htmlFor = fileInput.id;
        fileField.append(fileLabel, fileInput);
        const passwordField = makeField(window.t("Mot de passe du fichier Money"), {
            type: "password",
            autocomplete: "off",
            hint: window.t("Laissez vide s'il n'y en a pas"),
        });
        passwordField.input.required = false;
        const submit = makeButton(window.t("Reprendre mon historique"), "primary", "submit");
        const actions = el("div", "lock-actions");
        actions.append(submit, makeLink(window.t("Passer cette étape"), () => finish()));
        form.append(fileField, passwordField.field, message, actions);
        form.addEventListener("submit", async (event) => {
            event.preventDefault();
            if (!fileInput.files[0]) {
                setMessage(message, window.t("Choisissez votre fichier Money (.mny)"));
                return;
            }
            const password = passwordField.input.value;
            passwordField.input.value = "";
            const data = new FormData();
            data.set("file", fileInput.files[0]);
            data.set("password", password);
            setMessage(message, window.t("Reprise en cours, cela peut durer une minute..."), "info");
            setBusy(submit, true);
            const sending = call("/imports/money", { form: data });
            const result = await (window.activity ? window.activity.track(sending, window.t("Reprise du fichier Money...")) : sending);
            if (result.ok) {
                finish();
                return;
            }
            if (lockedMeanwhile(result)) {
                return;
            }
            if ([0, 502, 503, 504].includes(result.status)) {
                // Lost answer (network, proxy timeout), most likely during the rebuild, which goes on without
                // the page: ask every 3 s, out of the activity count, for at most 10 minutes, until no import runs.
                setMessage(message, window.t("La réponse de NovaCompte s'est perdue : vérification de la reprise..."), "info");
                const waiting = (async () => {
                    let answer = await call("/imports/money/available", { method: "GET", background: true });
                    for (let waited = 0; answer.ok && answer.body && answer.body.running && waited < 600000; waited += 3000) {
                        await new Promise((resolve) => setTimeout(resolve, 3000));
                        answer = await call("/imports/money/available", { method: "GET", background: true });
                    }
                    return answer;
                })();
                const again = await (window.activity ? window.activity.track(waiting, window.t("Reprise du fichier Money...")) : waiting);
                if (lockedMeanwhile(again, window.t("NovaCompte s'est verrouillé pendant la reprise. Déverrouillez avec votre mot de passe : si vos comptes Money sont là, elle a abouti ; sinon, reprenez votre fichier depuis l'onglet Import."))) {
                    return;
                }
                const state = again.ok && again.body && !again.body.running ? again.body : null;
                if (state && state.available === false) {
                    finish();
                    return;
                }
                setBusy(submit, false);
                setMessage(
                    message,
                    state
                        ? window.t("La reprise n'a pas abouti : la réponse de NovaCompte s'est perdue et votre base est toujours vide. Réessayez.")
                        : window.t("Impossible de savoir pour l'instant si la reprise a abouti : NovaCompte travaille encore ou ne répond pas. Patientez un moment, puis cliquez sur « Passer cette étape » : l'onglet Import dira si elle a abouti."),
                    state ? "err" : "info"
                );
                return;
            }
            setBusy(submit, false);
            setMessage(message, "", "info");
            showFailure(result, message, submit);
        });
        body.appendChild(form);
        fileInput.focus();
    }

    // ---- State, routing ----

    /**
     * Read the lock state.
     * @param {boolean} [background=false] true for the periodic check: kept out of the activity indicator
     * @returns {Promise<{status: string, idle_minutes: number|null}|null>} null when the server cannot be reached
     */
    async function readStatus(background = false) {
        const result = await call("/security/status", { method: "GET", background });
        return result.ok && result.body ? result.body : null;
    }

    /**
     * Tell whether this browser may use the application: server unlocked and a valid session
     * (the status only gives the idle delay to such a browser).
     * @param {{status: string, idle_minutes: number|null}} info
     * @returns {boolean}
     */
    function hasSession(info) {
        return info.status === "unlocked" && info.idle_minutes !== null && info.idle_minutes !== undefined;
    }

    /**
     * Display the view that matches a lock state.
     * Also records whether the server asks for the setup token (server mode, first run), which
     * the wizard intro screen reads. In server mode a plaintext database gets its own screen.
     * The answer is kept in currentStatus for the folder line of the password screens.
     * @param {{status: string, setup_token_required?: boolean, server_mode?: boolean}} info
     * @returns {Promise<void>}
     */
    async function renderState(info) {
        currentStatus = info;
        setupTokenRequired = info.setup_token_required === true;
        switch (info.status) {
            case "choose_folder":
                renderChooseFolder(info);
                break;
            case "data_dir_missing":
                renderDataDirMissing(info);
                break;
            case "convert":
                if (info.server_mode === true) {
                    renderServerConvert();
                } else {
                    renderWizardIntro("convert");
                }
                break;
            case "setup":
                renderWizardIntro("setup");
                break;
            case "keyfile_missing":
                renderRecover({ canGoBack: false, keyfileMissing: true });
                break;
            case "database_missing":
                renderDatabaseMissing();
                break;
            case "unlocked":
                renderUnlock({ expired: true });
                break;
            default:
                renderUnlock({ expired: false });
        }
    }

    /**
     * Cover the application with the lock screen. Called by api.js on 401 and 423 (without
     * argument: the state is read here), and by init(). Does nothing while a view is already
     * displayed, so the many requests that fail together do not erase what the user typed.
     * @param {string|{status: string, idle_minutes?: number|null}} [status] state already known
     * @returns {Promise<void>}
     */
    async function show(status) {
        if (viewShown || resolving) {
            return;
        }
        resolving = true;
        sessionActive = false;
        try {
            reveal();
            let info = typeof status === "string" ? { status, idle_minutes: null } : status;
            if (!info) {
                info = await readStatus();
            }
            if (!info || hasSession(info)) {
                // Server unreachable, or the browser is fine after all: nothing to ask.
                sessionActive = Boolean(info);
                conceal();
                return;
            }
            await renderState(info);
        } finally {
            resolving = false;
        }
    }

    // ---- Activity, lock button ----

    /**
     * Tell the server the user is active (keyboard, pointer, scroll, input), at most once a minute:
     * in the application, and on the wizard steps that follow a successful setup. A refusal means
     * the session ended: the lock screen takes over, except in the wizard, where the recovery key
     * must stay on screen (the purge step reports the lock itself).
     * @returns {Promise<void>}
     */
    async function noteActivity() {
        if (!wizardSession && (!sessionActive || viewShown)) {
            return;
        }
        const now = Date.now();
        if (now - lastActivitySent < ACTIVITY_INTERVAL_MS) {
            return;
        }
        lastActivitySent = now;
        const result = await call("/security/activity", { background: true });
        if (result.status === 401 || result.status === 423) {
            if (wizardSession) {
                wizardSession = false;
                return;
            }
            show();
        }
    }

    /**
     * Check the state when the user comes back to the tab: the server may have locked meanwhile.
     * @returns {Promise<void>}
     */
    async function checkOnReturn() {
        if (document.visibilityState !== "visible" || !sessionActive || viewShown) {
            return;
        }
        const info = await readStatus(true);
        if (info && !hasSession(info)) {
            show(info);
        }
    }

    /**
     * Lock the application now (sidebar button), then reload to land on the lock screen.
     * @returns {Promise<void>}
     */
    async function lockNow() {
        const result = await call("/security/lock");
        if (result.ok) {
            finish();
            return;
        }
        if (result.status === 401 || result.status === 423) {
            show();
            return;
        }
        if (typeof window.showToast === "function") {
            window.showToast(errorText(result), true);
        }
    }

    /**
     * Read the state at startup: show the lock screen unless this browser has a session, and wire
     * the activity listeners, the return-to-tab check and the "Verrouiller" button.
     * @returns {Promise<void>}
     */
    async function init() {
        if (!locateScreen()) {
            return;
        }
        ["keydown", "pointerdown", "wheel", "input"].forEach((name) =>
            document.addEventListener(name, noteActivity, { passive: true, capture: true })
        );
        document.addEventListener("visibilitychange", checkOnReturn);
        // The server can be locked from outside the page (notification area icon): without this
        // check an open window would keep showing the data until the next click.
        setInterval(checkOnReturn, LOCK_POLL_MS);
        const lockButton = document.getElementById("lock-button");
        if (lockButton) {
            lockButton.addEventListener("click", lockNow);
        }
        const info = await readStatus();
        if (!info) {
            conceal();
            return;
        }
        // First visit of this browser: the language chosen in the installer or in another window.
        if (!window.i18n.isRemembered() && info.language && window.i18n.remember(info.language)) {
            window.location.reload();
            return;
        }
        if (hasSession(info)) {
            sessionActive = true;
            showFolderName(info);
            conceal();
            return;
        }
        await show(info);
    }

    // The screen starts blank over the application (no flash of data before the state is known).
    if (locateScreen()) {
        reveal();
    }

    window.lock = { show, init, lockNow, reloadUnlessTyping };
    window.newMoneyFolders = { waitForFolder, safeFolderName, formatDay, showFolderName };
    document.addEventListener("DOMContentLoaded", init);
})();

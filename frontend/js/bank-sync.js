/**
 * Bank connection (beta): the Banques tab and the "Depuis la banque" block of the Import tab,
 * over the /bank-sync routes.
 *
 * The user declares their own Enable Banking application (id and private key), connects banks
 * (read-only consent given on the bank's site), links each bank account to a NovaCompte account,
 * then fetches its operations into the usual import preview (window.importsUi.showAnalysis):
 * nothing is written before "Importer" there.
 *
 * The Banques tab shows the application, then one tile per connected bank (its logo, or its
 * name when there is none) and an add tile; a click on a bank's tile shows its accounts under
 * the grid, with their links and "Récupérer".
 *
 * Showing a tab never calls Enable Banking: it reads GET /bank-sync/status and, when a bank is
 * connected, GET /accounts (the link lists), both local; the logos are served by NovaCompte
 * itself (/bank-sync/logos/{id}). Enable Banking is called on a click only (save, bank list,
 * connect, fetch, disconnect). The private key goes to the server once and leaves the page
 * right after: it is never stored in the browser, logged or shown.
 */
(function () {
    /** Readable names of the ISO 20022 cash account types the banks return. */
    const ACCOUNT_TYPES = {
        CACC: window.t("Compte courant"),
        CARD: window.t("Carte"),
        SVGS: window.t("Épargne"),
        LOAN: window.t("Crédit"),
        TRAN: window.t("Compte de transaction"),
        OTHR: window.t("Autre"),
    };
    const CARD_WARNING =
        window.t("Une carte à débit immédiat répète les opérations de son compte courant : ne la rattachez pas, sauf carte à débit différé.");
    const DATE_FROM_HINT =
        window.t("« Depuis le » est facultatif : sans date, la lecture reprend 10 jours avant la dernière opération importée du compte (ce qui est déjà là ressort en doublon), ou remonte aussi loin que la banque le permet la première fois. Rien n'est enregistré avant « Importer » dans l'aperçu.");

    /** Tab holding the bank connection: application, bank tiles, connect panel, bank detail. */
    const BANKS_TAB = "tab-banques";

    /**
     * Display preference: JSON list of the connection ids whose unlinked accounts are hidden. Kept
     * in the base only, not in the browser: the ids belong to one data folder.
     */
    const HIDE_UNLINKED_SETTING = "ui.banks_hide_unlinked";

    const state = {
        /** Last answer of GET /bank-sync/status, null until read. */
        status: null,
        /** Open NovaCompte accounts, for the link lists of the bank detail. */
        accounts: [],
        /** Ids of the closed accounts, to say so when a bank account still feeds one. */
        closedIds: new Set(),
        /** Number of the latest loadBanks call; an older answer is dropped. */
        banksSeq: 0,
        /** Banks of the country shown in the connect panel: {name, country, max_days, beta}. */
        banks: [],
        /** Result of the last successful "Vérifier et enregistrer", shown until the page reloads. */
        check: null,
        /** Bank to select once the list is loaded (reconnection of an expired bank). */
        wantedBank: null,
        /** Number of the latest reloadStatus call; older calls do not draw. */
        reloadSeq: 0,
        /** Connections as they were when the bank page was opened (see connectionsSignature). */
        connectionsAtStart: null,
        /** Id of the connection whose detail is shown under the tiles, null when none is. */
        selectedId: null,
        /** Open the newest connection at the next drawing: a bank was just connected. */
        selectNewest: false,
        /** Ids of the connections whose unlinked accounts are hidden (HIDE_UNLINKED_SETTING). */
        hideUnlinked: new Set(),
    };

    /**
     * Applications page of Enable Banking's control panel, where a restricted application links
     * the user's accounts (route checked in the panel's own script on 10/12/2026).
     */
    const CONTROL_PANEL_URL = "https://enablebanking.com/cp/applications";

    /** sessionStorage key where /retour-banque leaves the address the bank sent back (retour-banque.js). */
    const RETURN_KEY = "newmoney-bank-return";

    function el(id) {
        return document.getElementById(id);
    }

    /** Reads of the bank running over each zone: it stays busy until the last one ends. */
    const busyCounts = new Map();

    /**
     * Mark a zone busy for one operation; call the returned function when it ends.
     * @param {HTMLElement} zone
     * @returns {() => void}
     */
    function holdBusy(zone) {
        busyCounts.set(zone, (busyCounts.get(zone) ?? 0) + 1);
        zone.setAttribute("aria-busy", "true");
        return () => {
            busyCounts.set(zone, busyCounts.get(zone) - 1);
            if (!busyCounts.get(zone)) zone.removeAttribute("aria-busy");
        };
    }

    /**
     * Element with a class and a text, the small builder of this file.
     * @param {string} tag
     * @param {string} [className]
     * @param {string} [text]
     * @returns {HTMLElement}
     */
    function make(tag, className = "", text = "") {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text) node.textContent = text;
        return node;
    }

    /**
     * Date of an ISO date-time, the French way (10/03/2027).
     * @param {string|null} iso
     * @returns {string}
     */
    function formatDate(iso) {
        if (!iso) return "";
        const date = new Date(iso);
        return Number.isNaN(date.getTime()) ? "" : date.toLocaleDateString(window.i18n.locale);
    }

    /**
     * Date and time of an ISO date-time (10/12/2026 14:05), "Jamais" when there is none.
     * @param {string|null} iso
     * @returns {string}
     */
    function formatDateTime(iso) {
        if (!iso) return window.t("Jamais");
        const date = new Date(iso);
        return Number.isNaN(date.getTime()) ? "" : date.toLocaleString(window.i18n.locale, { dateStyle: "short", timeStyle: "short" });
    }

    /**
     * Today as YYYY-MM-DD in local time, the latest date the bank accepts as a start.
     * @returns {string}
     */
    function todayIso() {
        const now = new Date();
        const pad = (value) => String(value).padStart(2, "0");
        return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
    }

    /**
     * Message of a failed call: the server's French detail, as is.
     * @param {unknown} error
     * @returns {string}
     */
    function errorText(error) {
        return error instanceof Error ? error.message : String(error);
    }

    /**
     * Write a short message under a form, in red when it is an error.
     * @param {string} id element id
     * @param {string} text empty to clear
     * @param {boolean} [isError]
     */
    function setMessage(id, text, isError = false) {
        const box = el(id);
        box.textContent = text;
        box.classList.toggle("err", Boolean(text) && isError);
    }

    /**
     * Every bank account with its connection, in display order.
     * @returns {{connection: object, account: object}[]}
     */
    function allBankAccounts() {
        const rows = [];
        for (const connection of state.status?.sessions ?? []) {
            for (const account of connection.accounts) {
                rows.push({ connection, account });
            }
        }
        return rows;
    }

    /**
     * State of a connection as a pill: "Autorisée jusqu'au ..." in green, "À reconnecter" in red.
     * @param {object} connection a session of the status
     * @returns {HTMLElement}
     */
    function statePill(connection) {
        return connection.state === "authorized"
            ? make("span", "pill ok", window.t("Autorisée jusqu'au {valid_until}", { valid_until: formatDate(connection.valid_until) }))
            : make("span", "pill warn", window.t("À reconnecter"));
    }

    // ---- Unlinked accounts hidden or shown, bank by bank ----

    /** Save the banks whose unlinked accounts are hidden. */
    function saveHideUnlinked() {
        window.api.savePreference(HIDE_UNLINKED_SETTING, JSON.stringify([...state.hideUnlinked]));
    }

    /**
     * Apply the saved choice and redraw the open bank. An unreadable value hides nothing.
     * @param {string} value JSON list of connection ids
     */
    function applyHideUnlinked(value) {
        let ids = null;
        try {
            ids = JSON.parse(value);
        } catch {
            // Hides nothing, below.
        }
        state.hideUnlinked = new Set(Array.isArray(ids) ? ids : []);
        renderDetail();
    }

    /**
     * Forget the choice of the banks no longer connected: the base may give their number to the
     * next bank, whose accounts must all be seen first.
     */
    function dropGoneBanks() {
        const present = new Set((state.status?.sessions ?? []).map((connection) => connection.id));
        const kept = [...state.hideUnlinked].filter((id) => present.has(id));
        if (kept.length !== state.hideUnlinked.size) {
            state.hideUnlinked = new Set(kept);
            saveHideUnlinked();
        }
    }

    // ---- Loading ----

    /**
     * Read the bank connection state and redraw the Banques tab and the Import block.
     * Reads GET /bank-sync/status, then GET /accounts through renderBanksTab when a bank is
     * connected: both local, showing a tab never calls the bank.
     * A failure is shown in both places, with a retry.
     * Only the latest call draws: an older one still waiting (tab shown twice, link changed
     * meanwhile) would otherwise put back a state read before the change.
     * @param {{accounts?: boolean}} [options] accounts: false when only the Import block is on
     *     screen, which needs no account list
     * @returns {Promise<void>}
     */
    async function reloadStatus({ accounts = true } = {}) {
        const seq = ++state.reloadSeq;
        const card = el("bank-sync-card");
        const importCard = el("bank-sync-import-card");
        card.setAttribute("aria-busy", "true");
        importCard.setAttribute("aria-busy", "true");
        let status = null;
        let failure = null;
        try {
            status = await window.api.getBankSyncStatus();
        } catch (error) {
            failure = error;
        } finally {
            card.removeAttribute("aria-busy");
            // A newer reload, still waiting, keeps the block busy; its own answer ends it.
            if (seq === state.reloadSeq) importCard.removeAttribute("aria-busy");
        }
        if (seq !== state.reloadSeq) return;
        state.status = status;
        if (failure) {
            window.ui.loadError(el("bank-sync-load"), window.t("Connexion bancaire illisible"), failure, () => reloadStatus());
        } else {
            el("bank-sync-load").replaceChildren();
            dropGoneBanks();
        }
        await renderBanksTab(seq, accounts);
        if (seq !== state.reloadSeq) return;
        renderImport();
        if (failure) {
            importCard.hidden = false;
            window.ui.loadError(el("bank-sync-import-load"), window.t("Connexion bancaire illisible"), failure, () => reloadStatus({ accounts }));
        } else {
            el("bank-sync-import-load").replaceChildren();
        }
    }

    /**
     * Load the open NovaCompte accounts for the link lists, starred ones first.
     * A failure leaves the previous list (empty at first) and says so in a toast.
     * @returns {Promise<void>}
     */
    async function loadAccounts() {
        try {
            const accounts = await window.api.listAccounts();
            state.accounts = window.ui.accountsMenuOrder(accounts.filter((account) => !account.is_closed));
            state.closedIds = new Set(accounts.filter((account) => account.is_closed).map((account) => account.id));
        } catch (error) {
            window.showToast(window.t("Comptes NovaCompte illisibles : {error}", { error: errorText(error) }), true);
        }
    }

    // ---- Banques tab: application ----

    /**
     * Draw the Banques tab from the status: the application form alone when nothing is
     * configured, else the application, the bank tiles, the chosen bank's detail and "Tout effacer".
     * @param {number} [seq] reload that asked for it: a newer reload makes it stop after the account list
     * @param {boolean} [withAccounts] read the account lists again (not when the tab is off screen)
     * @returns {Promise<void>}
     */
    async function renderBanksTab(seq = state.reloadSeq, withAccounts = true) {
        const status = state.status;
        const configured = Boolean(status?.configured);
        el("bank-sync-setup").hidden = !status || configured;
        el("bank-sync-ready").hidden = !configured;
        el("bank-sync-setup-cancel").hidden = true;
        if (!configured) {
            return;
        }
        // A key typed in "Changer d'application" and left unsaved does not stay in the page.
        el("bank-sync-key-text").value = "";
        el("bank-sync-key-file").value = "";
        el("bank-sync-app-label").textContent = status.application_id;
        renderCheck();
        if (withAccounts && allBankAccounts().length) {
            await loadAccounts();
            if (seq !== state.reloadSeq) return;
        }
        renderConnections();
    }

    /**
     * Show what Enable Banking said about the application just saved: name, environment,
     * whether it is active and its return addresses (nothing before a save in this page).
     */
    function renderCheck() {
        const check = state.check;
        if (!check) {
            setMessage("bank-sync-check", "");
            return;
        }
        const parts = [window.t("Application « {name} » vérifiée ({environment}).", { name: check.name || window.t("sans nom"), environment: check.environment || window.t("environnement inconnu") })];
        if (check.redirect_urls.length) {
            parts.push(window.t("Adresses de retour : {list}.", { list: check.redirect_urls.join(", ") }));
        } else {
            parts.push(window.t("Elle n'a aucune adresse de retour : ajoutez-en une dans le panneau de contrôle d'Enable Banking."));
        }
        if (!check.active) {
            parts.push(window.t("Elle n'est pas encore active : dans le panneau de contrôle d'Enable Banking, liez vos comptes (« Activate by linking accounts »)."));
        }
        setMessage("bank-sync-check", parts.join(" "), !check.active || !check.redirect_urls.length);
    }

    /**
     * Save the application: read the key from the chosen .pem file or the text area, have the
     * server verify it with Enable Banking, then clear both key fields so the key does not stay
     * in the page. On a refusal the fields are kept, to correct them.
     * @returns {Promise<void>}
     */
    async function saveConfig() {
        const appId = el("bank-sync-app-id");
        const keyFile = el("bank-sync-key-file");
        const keyText = el("bank-sync-key-text");
        const applicationId = appId.value.trim();
        if (!applicationId) {
            setMessage("bank-sync-setup-message", window.t("Indiquez l'identifiant de l'application, copié depuis le panneau de contrôle d'Enable Banking."), true);
            appId.focus();
            return;
        }
        const file = keyFile.files[0];
        let pem;
        try {
            if (file && keyText.value.trim()) {
                setMessage("bank-sync-setup-message", window.t("Un fichier est choisi et une clé est collée : gardez l'un des deux."), true);
                return;
            }
            pem = file ? await file.text() : keyText.value.trim();
        } catch {
            setMessage("bank-sync-setup-message", window.t("Le fichier de la clé n'a pas pu être lu."), true);
            return;
        }
        if (!pem) {
            setMessage("bank-sync-setup-message", window.t("Choisissez le fichier .pem de la clé privée, ou collez son contenu."), true);
            return;
        }
        setMessage("bank-sync-setup-message", "");
        try {
            state.check = await window.activity.track(
                window.api.saveBankSyncConfig(applicationId, pem),
                window.t("Vérification de l'application..."),
            );
        } catch (error) {
            setMessage("bank-sync-setup-message", errorText(error), true);
            return;
        }
        keyText.value = "";
        keyFile.value = "";
        window.showToast(window.t("Application Enable Banking enregistrée."));
        await reloadStatus();
    }

    /** Show the application form again to replace the key or the application, from the Banques tab. */
    function showChangeForm() {
        el("bank-sync-app-id").value = state.status?.application_id ?? "";
        setMessage("bank-sync-setup-message", window.t("Avec un autre identifiant, les banques connectées sont oubliées ; avec le même, seule la clé change."));
        el("bank-sync-setup").hidden = false;
        el("bank-sync-setup-cancel").hidden = false;
        el("bank-sync-ready").hidden = true;
        el("bank-sync-app-id").focus();
    }

    /** Leave the application form opened by "Changer d'application", without saving (renderBanksTab clears the key). */
    function cancelChangeForm() {
        setMessage("bank-sync-setup-message", "");
        renderBanksTab();
    }

    // ---- Banques tab: tiles and the chosen bank's detail ----

    /**
     * Decide which bank is open after a reload: the one just connected (selectNewest), else the
     * one already open while it still exists, else the only bank when there is one, else none.
     * @param {object[]} connections sessions of the status
     */
    function chooseSelected(connections) {
        if (state.selectNewest && connections.length) {
            state.selectedId = Math.max(...connections.map((connection) => connection.id));
        } else if (!connections.some((connection) => connection.id === state.selectedId)) {
            state.selectedId = connections.length === 1 ? connections[0].id : null;
        }
        state.selectNewest = false;
    }

    /**
     * Draw the tile grid (one tile per connection, then the add tile) and the chosen bank's detail.
     */
    function renderConnections() {
        const connections = state.status?.sessions ?? [];
        chooseSelected(connections);
        el("bank-sync-tiles").replaceChildren(...connections.map(renderTile), renderAddTile());
        renderDetail();
    }

    /**
     * Text saying how many of a bank's accounts feed a NovaCompte account.
     * @param {object} connection
     * @returns {string}
     */
    function linkedCountText(connection) {
        if (!connection.accounts.length) return window.t("⚠ Aucun compte donné");
        const count = connection.accounts.filter((account) => account.account_id !== null).length;
        if (count === 0) return window.t("Aucun compte rattaché");
        return count === 1 ? window.t("1 compte rattaché") : window.t("{count} comptes rattachés", { count });
    }

    /**
     * What to do when a bank gave no account (C-231): a restricted application only reads the
     * accounts linked on Enable Banking's site, so link them there, then renew here.
     * @returns {HTMLElement}
     */
    function noAccountHelp() {
        const help = make("p", "mcp-hint bank-sync-link-reminder");
        help.append(
            window.t("⚠ La banque n'a donné aucun compte. Avec une application Enable Banking en accès restreint (le cas d'un particulier), liez d'abord vos comptes de cette banque sur le site d'Enable Banking, bouton « Link accounts » de la fiche de votre application ("));
        const link = help.appendChild(make("a", "", window.t("ouvrir le panneau d'Enable Banking")));
        link.href = CONTROL_PANEL_URL;
        link.target = "_blank";
        link.rel = "noopener";
        help.append(window.t("), puis cliquez sur « Renouveler »."));
        return help;
    }

    /**
     * Put the bank's name, written large, in place of a logo that is missing or did not load.
     * @param {HTMLElement} brand the tile's brand area
     * @param {string} bankName
     */
    function showNameOnly(brand, bankName) {
        brand.replaceChildren(make("span", "bank-tile-name bank-tile-name-large", bankName));
    }

    /**
     * One bank's tile: a button that opens its detail under the grid. It shows the logo with the
     * name under it, or the name written large without a logo; then the state and the number of
     * linked accounts. The logo is decoration (empty alternative text): the name is always there
     * as text. An image that fails to load leaves the name alone, without any message.
     * @param {object} connection a session of the status
     * @returns {HTMLButtonElement}
     */
    function renderTile(connection) {
        const selected = connection.id === state.selectedId;
        const tile = make("button", "bank-tile");
        tile.type = "button";
        tile.dataset.connectionId = String(connection.id);
        tile.setAttribute("aria-expanded", selected ? "true" : "false");
        tile.setAttribute("aria-controls", "bank-sync-detail");
        const brand = tile.appendChild(make("span", "bank-tile-brand"));
        if (connection.logo_url) {
            const img = make("img", "bank-tile-logo");
            img.alt = "";
            img.src = connection.logo_url;
            img.addEventListener("error", () => showNameOnly(brand, connection.bank_name));
            brand.appendChild(img);
            brand.appendChild(make("span", "bank-tile-name", connection.bank_name));
        } else {
            showNameOnly(brand, connection.bank_name);
        }
        tile.appendChild(statePill(connection));
        const count = tile.appendChild(make("span", "bank-tile-count", linkedCountText(connection)));
        if (!connection.accounts.length) count.classList.add("bank-tile-count-warning");
        tile.addEventListener("click", () => selectConnection(connection.id));
        return tile;
    }

    /**
     * The last tile, "+ Connecter une banque": opens the connect panel under the grid. Its
     * aria-expanded follows the panel (see syncAddTile).
     * @returns {HTMLButtonElement}
     */
    function renderAddTile() {
        const tile = make("button", "bank-tile bank-tile-add");
        tile.type = "button";
        tile.id = "bank-sync-connect";
        tile.setAttribute("aria-controls", "bank-sync-connect-panel");
        tile.appendChild(window.ui.icon("plus"));
        tile.appendChild(make("span", "bank-tile-add-text", window.t("Connecter une banque")));
        tile.setAttribute("aria-expanded", el("bank-sync-connect-panel").hidden ? "false" : "true");
        tile.addEventListener("click", () => {
            // Already open (perhaps waiting for the pasted address): show it, do not start over.
            if (!el("bank-sync-connect-panel").hidden) {
                el("bank-sync-connect-panel").scrollIntoView({ block: "nearest" });
                return;
            }
            openConnectPanel();
        });
        return tile;
    }

    /** Mirror the connect panel's visibility on the add tile's aria-expanded. */
    function syncAddTile() {
        el("bank-sync-connect")?.setAttribute("aria-expanded", el("bank-sync-connect-panel").hidden ? "false" : "true");
    }

    /**
     * Open one bank's detail (one at a time): mark its tile, draw the detail under the grid.
     * @param {number} connectionId
     */
    function selectConnection(connectionId) {
        state.selectedId = connectionId;
        for (const tile of el("bank-sync-tiles").querySelectorAll(".bank-tile[data-connection-id]")) {
            tile.setAttribute("aria-expanded", tile.dataset.connectionId === String(connectionId) ? "true" : "false");
        }
        renderDetail();
    }

    /**
     * Draw the chosen bank's detail under the grid: its name, state, "Renouveler" (or
     * "Reconnecter") and "Déconnecter", then its accounts. Hidden when no bank is chosen.
     * Once an account is linked, a button hides the others (or shows them again).
     */
    function renderDetail() {
        const box = el("bank-sync-detail");
        const connection = (state.status?.sessions ?? []).find((item) => item.id === state.selectedId);
        box.hidden = !connection;
        if (!connection) {
            box.replaceChildren();
            return;
        }
        const head = make("div", "bank-sync-connection-head");
        const title = head.appendChild(make("h2", "", connection.bank_name));
        title.id = "bank-sync-detail-title";
        head.appendChild(statePill(connection));
        head.appendChild(make("span", "toolbar-spacer"));
        const toggle = head.appendChild(make("button", "small bank-sync-toggle-unlinked"));
        toggle.type = "button";
        const renew = make("button", "small", connection.state === "authorized" ? window.t("Renouveler") : window.t("Reconnecter"));
        renew.type = "button";
        renew.addEventListener("click", () => openConnectPanel(connection.country, connection.bank_name));
        head.appendChild(renew);
        const remove = make("button", "small danger", window.t("Déconnecter"));
        remove.type = "button";
        remove.addEventListener("click", () => disconnect(connection, remove));
        head.appendChild(remove);

        if (!connection.accounts.length) {
            toggle.hidden = true;
            box.replaceChildren(head, noAccountHelp());
            return;
        }
        const scroll = make("div", "table-scroll");
        const table = make("table", "full-width bank-sync-accounts");
        const headRow = document.createElement("tr");
        for (const columnTitle of [window.t("Compte de la banque"), window.t("Type"), window.t("Compte NovaCompte"), window.t("Dernière récupération"), window.t("Depuis le"), ""]) {
            headRow.appendChild(make("th", "", columnTitle));
        }
        table.appendChild(make("thead")).appendChild(headRow);
        const body = table.appendChild(make("tbody"));
        const rows = connection.accounts.map((account) => renderAccountRow(connection, account));
        const linkedRows = rows.filter((row, index) => connection.accounts[index].account_id !== null);
        // Without a linked account, hiding the others would leave nothing to link.
        toggle.hidden = linkedRows.length === 0 || linkedRows.length === rows.length;
        // The rows are taken out, not hidden: the tint of one row in two stays right. They are kept
        // as they are, with a "Depuis le" date already typed.
        const showRows = () => {
            const hiding = !toggle.hidden && state.hideUnlinked.has(connection.id);
            body.replaceChildren(...(hiding ? linkedRows : rows));
            toggle.textContent = hiding
                ? window.t("Afficher les comptes non rattachés ({count})", { count: rows.length - linkedRows.length })
                : window.t("Masquer les comptes non rattachés");
        };
        toggle.addEventListener("click", () => {
            if (!state.hideUnlinked.delete(connection.id)) state.hideUnlinked.add(connection.id);
            saveHideUnlinked();
            showRows();
        });
        showRows();
        scroll.appendChild(table);
        box.replaceChildren(head, scroll, make("p", "hint bank-sync-detail-hint", DATE_FROM_HINT));
    }

    /**
     * One bank account of the detail: its link list ("Ne pas importer" or an open NovaCompte
     * account), then, once linked, the last fetch, the optional start date and "Récupérer"
     * (the same fetch as the Import block). Accounts already fed by another bank account are
     * listed but disabled: the server refuses them.
     * @param {object} connection the account's connection
     * @param {object} account an account line of the status
     * @returns {HTMLTableRowElement}
     */
    function renderAccountRow(connection, account) {
        const row = document.createElement("tr");
        const nameCell = make("td");
        nameCell.appendChild(make("div", "", account.name));
        if (account.iban_masked) {
            nameCell.appendChild(make("div", "mcp-hint", account.iban_masked));
        }
        row.appendChild(nameCell);
        row.appendChild(make("td", "", ACCOUNT_TYPES[account.account_type] || account.account_type || ""));

        const linkCell = make("td");
        const select = make("select", "bank-sync-link");
        select.setAttribute("aria-label", window.t("Compte NovaCompte alimenté par {name}", { name: account.name }));
        select.appendChild(new Option(window.t("Ne pas importer"), ""));
        const takenElsewhere = new Set(
            allBankAccounts()
                .map((item) => item.account)
                .filter((other) => other.link_id !== account.link_id && other.account_id !== null)
                .map((other) => other.account_id),
        );
        for (const target of state.accounts) {
            const option = new Option(target.name, String(target.id));
            if (takenElsewhere.has(target.id)) {
                option.disabled = true;
                option.textContent = window.t("{name} (déjà alimenté)", { name: target.name });
            }
            select.appendChild(option);
        }
        // A linked account that is not offered (closed, or the list could not be read) is still
        // shown: without its option the list would read "Ne pas importer".
        if (account.account_id !== null && !state.accounts.some((target) => target.id === account.account_id)) {
            const name = account.account_name || window.t("Compte {account_id}", { account_id: account.account_id });
            const closed = state.closedIds.has(account.account_id) ? " (clos)" : "";
            select.appendChild(new Option(`${name}${closed}`, String(account.account_id)));
        }
        select.value = account.account_id === null ? "" : String(account.account_id);
        select.dataset.current = select.value;
        select.addEventListener("change", () => changeLink(account, select));
        linkCell.appendChild(select);
        if (account.account_type === "CARD") {
            linkCell.appendChild(make("p", "mcp-hint bank-sync-card-warning", CARD_WARNING));
        }
        row.appendChild(linkCell);

        const linked = account.account_id !== null;
        row.appendChild(make("td", "", linked ? formatDateTime(account.last_import_at) : ""));
        const dateCell = row.appendChild(make("td"));
        const actionCell = row.appendChild(make("td", "actions"));
        if (linked && connection.state === "authorized") {
            const dateInput = fetchDateInput(account);
            dateCell.appendChild(dateInput);
            const button = make("button", "small", window.t("Récupérer"));
            button.type = "button";
            button.addEventListener("click", () => fetchLink(account, dateInput, button, el("bank-sync-detail")));
            actionCell.appendChild(button);
        }
        return row;
    }

    /**
     * Save the NovaCompte account a bank account feeds, then reload the state (the other lists
     * grey the account out, the Import block shows it); on a refusal, put the list back and say why.
     * @param {object} account the account line of the status
     * @param {HTMLSelectElement} select
     * @returns {Promise<void>}
     */
    async function changeLink(account, select) {
        const accountId = select.value === "" ? null : Number(select.value);
        select.disabled = true;
        try {
            await window.api.setBankLink(account.link_id, accountId);
            select.dataset.current = select.value;
        } catch (error) {
            select.value = select.dataset.current;
            window.showToast(errorText(error), true);
            return;
        } finally {
            select.disabled = false;
        }
        await reloadStatus();
    }

    /**
     * Ask, then disconnect a bank: NovaCompte forgets it and its links (closed at Enable Banking too).
     * Its logo stays, for a reconnection.
     * @param {object} connection
     * @param {HTMLButtonElement} button
     * @returns {Promise<void>}
     */
    async function disconnect(connection, button) {
        const confirmed = await window.ui.confirm({
            title: window.t("Déconnecter {bank_name} ?", { bank_name: connection.bank_name }),
            message: window.t("NovaCompte oublie cette banque et les rattachements de ses comptes, et ferme l'accès chez Enable Banking. Les opérations déjà importées restent."),
            confirmLabel: window.t("Déconnecter"),
            danger: true,
        });
        if (!confirmed) return;
        try {
            await window.ui.busy(button, () =>
                window.activity.track(window.api.deleteBankConnection(connection.id), window.t("Déconnexion de la banque...")),
            );
            window.showToast(window.t("{bank_name} déconnectée.", { bank_name: connection.bank_name }));
        } catch (error) {
            window.showToast(errorText(error), true);
        }
        await reloadStatus();
    }

    /**
     * Ask, then forget everything: application, key, connections, logos and links.
     * @returns {Promise<void>}
     */
    async function forgetAll() {
        const confirmed = await window.ui.confirm({
            title: window.t("Tout effacer ?"),
            message: window.t("NovaCompte oublie l'application Enable Banking, sa clé, toutes les banques connectées, leurs logos et les rattachements de comptes. Les opérations déjà importées restent."),
            confirmLabel: window.t("Tout effacer"),
            danger: true,
        });
        if (!confirmed) return;
        try {
            await window.ui.busy(el("bank-sync-forget"), () =>
                window.activity.track(window.api.deleteBankSyncConfig(), window.t("Effacement de la connexion bancaire...")),
            );
            state.check = null;
            closeConnectPanel();
            window.showToast(window.t("Connexion bancaire effacée."));
        } catch (error) {
            window.showToast(errorText(error), true);
        }
        await reloadStatus();
    }

    // ---- Connecting a bank ----

    /**
     * Open the connect panel and load the banks of a country (this calls Enable Banking).
     * @param {string} [country] two-letter code, France by default
     * @param {string|null} [bankName] bank to select once loaded (renewal or reconnection)
     * @returns {Promise<void>}
     */
    async function openConnectPanel(country = "FR", bankName = null) {
        const countrySelect = el("bank-sync-country");
        if (![...countrySelect.options].some((option) => option.value === country)) {
            countrySelect.appendChild(new Option(country, country));
        }
        countrySelect.value = country;
        el("bank-sync-bank-filter").value = bankName ?? "";
        state.wantedBank = bankName;
        el("bank-sync-connect-panel").hidden = false;
        el("bank-sync-choose").hidden = false;
        el("bank-sync-return").hidden = true;
        syncAddTile();
        el("bank-sync-connect-panel").scrollIntoView({ block: "nearest" });
        await loadBanks();
    }

    /** Close the connect panel; a request already sent to the bank simply expires. */
    function closeConnectPanel() {
        el("bank-sync-connect-panel").hidden = true;
        el("bank-sync-returned-url").value = "";
        setMessage("bank-sync-bank-info", "");
        syncAddTile();
    }

    /**
     * Read the banks of the chosen country and the application's return addresses from Enable Banking.
     * @returns {Promise<void>}
     */
    async function loadBanks() {
        const panel = el("bank-sync-choose");
        const country = el("bank-sync-country").value;
        const seq = ++state.banksSeq;
        state.banks = [];
        renderBanks();
        setMessage("bank-sync-bank-info", "");
        panel.setAttribute("aria-busy", "true");
        try {
            const answer = await window.activity.track(window.api.listBanks(country), window.t("Lecture de la liste des banques..."));
            if (seq !== state.banksSeq) return;
            state.banks = answer.banks;
            renderRedirects(answer.redirect_urls);
        } catch (error) {
            if (seq !== state.banksSeq) return;
            setMessage("bank-sync-bank-info", errorText(error), true);
        }
        panel.removeAttribute("aria-busy");
        renderBanks();
        if (state.wantedBank) {
            const wanted = state.banks.find((bank) => bank.name === state.wantedBank);
            if (wanted) el("bank-sync-bank").value = wanted.name;
            state.wantedBank = null;
            showBankInfo();
        }
    }

    /**
     * Fill the return address list; it is shown only when the application has several.
     * @param {string[]} urls
     */
    function renderRedirects(urls) {
        const select = el("bank-sync-redirect");
        select.replaceChildren(...urls.map((url) => new Option(url, url)));
        el("bank-sync-redirect-field").hidden = urls.length < 2;
    }

    /** Fill the bank list with the banks whose name contains the filter text; beta banks are marked. */
    function renderBanks() {
        const select = el("bank-sync-bank");
        const previous = select.value;
        const filter = window.ui.fold(el("bank-sync-bank-filter").value.trim());
        const shown = state.banks.filter((bank) => !filter || window.ui.fold(bank.name).includes(filter));
        select.replaceChildren(...shown.map((bank) => new Option(bank.beta ? `${bank.name} (beta)` : bank.name, bank.name)));
        if (shown.some((bank) => bank.name === previous)) {
            select.value = previous;
        } else if (shown.length === 1) {
            select.value = shown[0].name;
        }
        showBankInfo();
    }

    /** Say how long the chosen bank grants access, and that a beta bank may not work well yet. */
    function showBankInfo() {
        const bank = state.banks.find((item) => item.name === el("bank-sync-bank").value);
        if (!bank) {
            if (!el("bank-sync-bank-info").classList.contains("err")) setMessage("bank-sync-bank-info", "");
            el("bank-sync-link-reminder").hidden = true;
            return;
        }
        const parts = [];
        parts.push(bank.max_days ? window.t("Accès accordé pour {max_days} jours au plus.", { max_days: bank.max_days }) : window.t("Durée de l'accès non précisée par la banque."));
        if (bank.beta) parts.push(window.t("Banque en beta chez Enable Banking : la connexion peut échouer."));
        setMessage("bank-sync-bank-info", parts.join(" "));
        el("bank-sync-link-reminder").hidden = isConnected(bank.name);
    }

    /**
     * True when this bank is already connected in the chosen country: renewing it needs no new
     * link on Enable Banking's site, so the "link first" reminder stays hidden.
     * @param {string} bankName
     * @returns {boolean}
     */
    function isConnected(bankName) {
        const country = el("bank-sync-country").value;
        return (state.status?.sessions ?? []).some((c) => c.bank_name === bankName && c.country === country);
    }

    /**
     * Ask the chosen bank for a read consent, open its page in a new tab and show the field
     * where the return address is pasted. The link stays shown in case the tab was blocked.
     * @returns {Promise<void>}
     */
    async function startConnection() {
        const bank = el("bank-sync-bank").value;
        if (!bank) {
            setMessage("bank-sync-bank-info", window.t("Choisissez une banque dans la liste."), true);
            return;
        }
        const country = el("bank-sync-country").value;
        const redirectField = el("bank-sync-redirect-field");
        const redirectUrl = redirectField.hidden ? null : el("bank-sync-redirect").value || null;
        let started;
        try {
            started = await window.ui.busy(el("bank-sync-start"), () =>
                window.activity.track(window.api.startBankConnection(bank, country, redirectUrl), window.t("Ouverture de la connexion...")),
            );
        } catch (error) {
            setMessage("bank-sync-bank-info", errorText(error), true);
            return;
        }
        if (!started) return;
        state.connectionsAtStart = connectionsSignature(state.status);
        el("bank-sync-open-link").href = started.url;
        el("bank-sync-choose").hidden = true;
        el("bank-sync-return").hidden = false;
        el("bank-sync-returned-url").value = "";
        window.open(started.url, "_blank", "noopener");
        el("bank-sync-returned-url").focus();
    }

    /**
     * Finish the connection with the pasted return address, then open the new bank's detail,
     * where its accounts are linked.
     * @returns {Promise<void>}
     */
    async function completeConnection() {
        const field = el("bank-sync-returned-url");
        const returnedUrl = field.value.trim();
        if (!returnedUrl) {
            window.showToast(window.t("Collez l'adresse de la page où la banque vous a renvoyé."), true);
            field.focus();
            return;
        }
        try {
            const status = await window.ui.busy(el("bank-sync-complete"), () =>
                window.activity.track(window.api.completeBankConnection(returnedUrl), window.t("Enregistrement de la connexion...")),
            );
            if (!status) return;
        } catch (error) {
            window.showToast(errorText(error), true);
            return;
        }
        closeConnectPanel();
        window.showToast(window.t("Banque connectée : choisissez le compte NovaCompte de chaque compte."));
        state.selectNewest = true;
        await reloadStatus();
    }

    /**
     * Short text that changes when a connection is added or renewed: bank, country, end date.
     * @param {object|null} status answer of GET /bank-sync/status
     * @returns {string}
     */
    function connectionsSignature(status) {
        return JSON.stringify((status?.sessions || []).map((c) => [c.bank_name, c.country, c.valid_until]));
    }

    /**
     * Finish a connection by itself when the bank sent the browser back to /retour-banque (I-222).
     *
     * retour-banque.js left the address in this tab's sessionStorage. Locked (401, 423): the
     * address waits, the unlock reloads the page and this runs again. Any other failure: the
     * address goes into the paste field of the connect panel, ready for "Terminer" or a fix.
     * The key is removed before anything else is shown, so a reload never sends the code twice.
     * On success the Banques tab opens on the new bank's detail.
     * @returns {Promise<void>}
     */
    async function finishReturnFromBank() {
        let returnedUrl = null;
        try {
            returnedUrl = window.sessionStorage.getItem(RETURN_KEY);
        } catch (error) {
            return;
        }
        if (!returnedUrl) return;
        try {
            await window.activity.track(window.api.completeBankConnection(returnedUrl), window.t("Fin de la connexion à la banque..."));
        } catch (error) {
            if (error.status === 401 || error.status === 423) return;
            window.sessionStorage.removeItem(RETURN_KEY);
            el("bank-sync-connect-panel").hidden = false;
            el("bank-sync-choose").hidden = true;
            el("bank-sync-return").hidden = false;
            el("bank-sync-returned-url").value = returnedUrl;
            window.activateTab(BANKS_TAB);
            window.showToast(window.t("{error} L'adresse de retour est dans le champ : corrigez-la ou recommencez la connexion.", { error: errorText(error) }), true);
            return;
        }
        window.sessionStorage.removeItem(RETURN_KEY);
        state.selectNewest = true;
        window.activateTab(BANKS_TAB);
        window.showToast(window.t("Banque connectée : choisissez le compte NovaCompte de chaque compte."));
    }

    /**
     * Back on this tab while it waits for a pasted address: when the bank's return finished the
     * connection in another tab, close the paste step and open the new bank's detail. Reads the
     * local status only, never the bank.
     * @returns {Promise<void>}
     */
    async function checkConnectionDoneElsewhere() {
        if (document.visibilityState !== "visible" || el("bank-sync-return").hidden || state.connectionsAtStart === null) return;
        let status;
        try {
            status = await window.api.getBankSyncStatus();
        } catch (error) {
            return;
        }
        if (el("bank-sync-return").hidden || connectionsSignature(status) === state.connectionsAtStart) return;
        state.connectionsAtStart = null;
        closeConnectPanel();
        window.showToast(window.t("Banque connectée dans l'autre onglet : choisissez le compte NovaCompte de chaque compte."));
        state.selectNewest = true;
        await reloadStatus();
    }

    // ---- Import block ----

    /**
     * Draw the "Depuis la banque" block: one line per linked bank account, hidden when none is.
     * An expired connection shows "À reconnecter" and a button to the Banques tab instead of "Récupérer".
     */
    function renderImport() {
        const card = el("bank-sync-import-card");
        const linked = allBankAccounts().filter(({ account }) => account.account_id !== null);
        card.hidden = linked.length === 0;
        el("bank-sync-import-tbody").replaceChildren(...linked.map(renderImportRow));
    }

    /**
     * The optional "Depuis le" field of a linked account (at most today).
     * @param {object} account
     * @returns {HTMLInputElement}
     */
    function fetchDateInput(account) {
        const dateInput = make("input");
        dateInput.type = "date";
        dateInput.max = todayIso();
        dateInput.setAttribute("aria-label", window.t("Depuis le, pour {name} (facultatif)", { name: account.name }));
        return dateInput;
    }

    /**
     * One linked account of the Import block.
     * @param {{connection: object, account: object}} item
     * @returns {HTMLTableRowElement}
     */
    function renderImportRow({ connection, account }) {
        const row = document.createElement("tr");
        row.appendChild(make("td", "", connection.bank_name));
        row.appendChild(make("td", "", account.name));
        row.appendChild(make("td", "", account.account_name || ""));
        row.appendChild(make("td", "", formatDateTime(account.last_import_at)));
        const dateCell = make("td");
        const actionCell = make("td", "actions");
        const actions = actionCell.appendChild(make("div", "bank-sync-import-actions"));
        if (connection.state === "authorized") {
            const dateInput = fetchDateInput(account);
            dateCell.appendChild(dateInput);
            const button = make("button", "small", window.t("Récupérer"));
            button.type = "button";
            button.addEventListener("click", () => fetchLink(account, dateInput, button, el("bank-sync-import-card")));
            actions.appendChild(button);
        } else {
            actions.appendChild(make("span", "pill warn", window.t("À reconnecter")));
            const open = make("button", "small", window.t("Ouvrir l'onglet Banques"));
            open.type = "button";
            open.addEventListener("click", () => {
                state.selectedId = connection.id;
                window.activateTab(BANKS_TAB);
            });
            actions.appendChild(open);
        }
        row.appendChild(dateCell);
        row.appendChild(actionCell);
        return row;
    }

    /**
     * Read a linked account at the bank and show its operations in the usual import preview,
     * from the Import block or from a bank's detail in the Banques tab: the preview lives in the
     * Import tab, which is opened when another tab is on screen. `zone` (the block or the
     * detail) is marked busy while the bank answers; errors come back as a toast.
     * @param {object} account the account line of the status
     * @param {HTMLInputElement} dateInput optional start date
     * @param {HTMLButtonElement} button
     * @param {HTMLElement} zone the area to mark busy
     * @returns {Promise<void>}
     */
    async function fetchLink(account, dateInput, button, zone) {
        const dateFrom = dateInput.value || null;
        await window.ui.busy(button, async () => {
            const release = holdBusy(zone);
            try {
                const apercu = await window.activity.track(window.api.fetchBankLink(account.link_id, dateFrom || null), window.t("Lecture de la banque..."));
                await window.importsUi.showAnalysis(apercu, apercu.account_id);
                if (!el("tab-import").classList.contains("active")) {
                    window.activateTab("tab-import");
                }
                const result = el("import-result");
                (result && !result.hidden ? result : el("import-preview-card"))?.scrollIntoView({ block: "start" });
            } catch (error) {
                window.showToast(errorText(error), true);
            } finally {
                release();
            }
        });
    }

    // ---- Wiring ----

    /** Wire the buttons and fields once, and reload the state each time Banques or Import is shown. */
    function init() {
        if (!el("bank-sync-card")) return;
        el("bank-sync-save").addEventListener("click", (event) => window.ui.busy(event.currentTarget, saveConfig));
        el("bank-sync-setup-cancel").addEventListener("click", cancelChangeForm);
        // Set here: the page itself holds no outside address (test_frontend).
        el("bank-sync-panel-link").href = CONTROL_PANEL_URL;
        el("bank-sync-change").addEventListener("click", showChangeForm);
        el("bank-sync-connect-cancel").addEventListener("click", closeConnectPanel);
        el("bank-sync-return-cancel").addEventListener("click", closeConnectPanel);
        el("bank-sync-country").addEventListener("change", () => loadBanks());
        el("bank-sync-bank-filter").addEventListener("input", renderBanks);
        el("bank-sync-bank").addEventListener("change", () => {
            setMessage("bank-sync-bank-info", "");
            showBankInfo();
        });
        el("bank-sync-start").addEventListener("click", startConnection);
        el("bank-sync-complete").addEventListener("click", completeConnection);
        el("bank-sync-returned-url").addEventListener("keydown", (event) => {
            if (event.key !== "Enter") return;
            event.preventDefault();
            // Same guard as a click: Enter does nothing while "Terminer" is disabled or a
            // completion is running (window.ui.busy marks the button aria-busy meanwhile).
            const button = el("bank-sync-complete");
            if (button.disabled || button.getAttribute("aria-busy") === "true") return;
            completeConnection();
        });
        el("bank-sync-forget").addEventListener("click", forgetAll);
        window.onTabShown(BANKS_TAB, () => reloadStatus());
        window.onTabShown("tab-import", () => reloadStatus({ accounts: false }));
        document.addEventListener("visibilitychange", checkConnectionDoneElsewhere);
        window.api.loadPreference(HIDE_UNLINKED_SETTING, applyHideUnlinked);
        finishReturnFromBank();
    }

    document.addEventListener("DOMContentLoaded", init);
})();

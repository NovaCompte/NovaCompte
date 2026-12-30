/**
 * Placements tab: the accounts that hold securities, the statement of one account (units, prices,
 * cost), its cash and its history, and the windows to enter a buy, a sale or an income.
 *
 * Units and prices stay text from the input to the server: a float would alter 12,3456789012.
 * Numbers are only used to show totals before saving; the server computes the real ones.
 * Exposes window.openPlacementsAccount(accountId) for the Comptes tab.
 */
(function () {
    const STALE_DAYS = 31;
    const UNUSUAL_CHANGE = 0.2;
    const KIND_LABELS = {
        action: window.t("Action"),
        etf: "ETF",
        fonds: window.t("Fonds (FCP, SICAV, FCPE)"),
        obligation: window.t("Obligation"),
        fonds_euros: window.t("Fonds en euros"),
        autre: window.t("Autre"),
    };
    const OPERATION_LABELS = { buy: window.t("Achat"), sell: window.t("Vente"), statement: window.t("Relevé") };
    /** Nature of a new security from the type of a Yahoo result (the others stay as chosen). */
    const KIND_OF_QUOTE_TYPE = { EQUITY: "action", ETF: "etf", MUTUALFUND: "fonds" };
    /** Same pace as the search of the Bourse tab. */
    const LOOKUP_DELAY_MS = 300;
    const LOOKUP_MIN_CHARS = 2;
    const ISIN_PATTERN = /^[A-Z]{2}[A-Z0-9]{9}[0-9]$/;
    const VIEWS = [["titres", window.t("Titres")], ["evaluation", window.t("Évaluation")], ["rendements", window.t("Rendements")], ["especes", window.t("Espèces")], ["historique", window.t("Historique")], ["variations", window.t("Variations")]];
    /** Views of the home: the list of accounts, or their returns over the periods. */
    const HOME_VIEWS = [["comptes", window.t("Comptes")], ["rendements", window.t("Rendements")]];
    /** Causes of a change of value (GET /portfolio/gains). */
    const CAUSE_LABELS = { price: window.t("Cours"), buy: window.t("Achat"), sell: window.t("Vente"), statement: window.t("Relevé") };
    /** Periods of the Rendements view, keys of the server. */
    const PERIOD_LABELS = [["week", window.t("Semaine")], ["weeks4", window.t("4 semaines")], ["months3", window.t("3 mois")], ["ytd", window.t("Année en cours")], ["year1", window.t("1 an")], ["years3", window.t("3 ans")]];
    const INCOME_LABELS = { Dividende: window.t("Dividende"), Intérêts: window.t("Intérêts"), "Autre revenu": window.t("Autre revenu") };
    /** Browser key remembering the "Grouper par type" option of the account views. */
    const GROUP_BY_KIND_KEY = "nm.placements.groupByKind";

    const state = {
        accountId: null,
        prices: false,
        /** The list of online prices, shown from the prices screen. */
        online: false,
        date: today(),
        view: "titres",
        portfolio: null,
        /** Instruments added to the statement but not held yet. */
        extra: [],
        /** Typed values to put back after a redraw, by "instrument:field". */
        draft: new Map(),
        instruments: [],
        seq: 0,
        /** The Variations view of every account (home), rather than the list of accounts. */
        gainsHome: false,
        /** The list of every security (I-164), rather than the list of accounts. */
        securities: false,
        /** Choices of the Variations view: accounts of the home view (null: all), period, security. */
        gains: { accountIds: null, period: "year", from: "", to: "", instrumentId: "" },
        /** "Grouper par type": securities shown under one heading row per kind, with its subtotals. */
        groupByKind: storedGroupByKind(),
        /** View of the home: the list of accounts, or their returns over the periods. */
        homeView: "comptes",
    };

    /** The "Grouper par type" choice kept in the browser; off when storage is unavailable. */
    function storedGroupByKind() {
        try {
            return localStorage.getItem(GROUP_BY_KIND_KEY) === "1";
        } catch (error) {
            return false;
        }
    }

    /** Today as YYYY-MM-DD in local time (toISOString would give yesterday around midnight). */
    function today() {
        const now = new Date();
        return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
    }

    /**
     * Build an element. Properties are set on the node, except class, data-* and aria-* attributes
     * and on* listeners. Text always goes through text nodes: names come from the user.
     * @param {string} tag
     * @param {object} [props]
     * @param {...(Node|string|null|false)} children
     * @returns {HTMLElement}
     */
    function h(tag, props = {}, ...children) {
        const node = document.createElement(tag);
        for (const [key, value] of Object.entries(props)) {
            if (key === "class") node.className = value;
            else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
            else if (key.includes("-") || key === "for" || key === "role" || key === "list") node.setAttribute(key, value);
            else node[key] = value;
        }
        node.append(...children.filter((child) => child !== null && child !== false && child !== undefined));
        return node;
    }

    /**
     * Plain decimal text of a number typed the French way: "1 234,50" gives "1234.5".
     * @param {string|number|null|undefined} text
     * @returns {string|null} null when it is not a positive number with at most 10 decimals
     */
    function decimalText(text) {
        const cleaned = String(text ?? "").replace(/\s/g, "").replace(",", ".");
        if (!/^(\d{1,12}(\.\d{0,10})?|\.\d{1,10})$/.test(cleaned)) {
            return null;
        }
        const [whole, fraction = ""] = cleaned.split(".");
        const digits = fraction.replace(/0+$/, "");
        return `${whole.replace(/^0+(?=\d)/, "") || "0"}${digits ? `.${digits}` : ""}`;
    }

    /** A number of the server as typed text: "12.3456" gives "12,3456" ("" when there is none). */
    function frenchText(value) {
        if (value === null || value === undefined) return "";
        return (decimalText(value) ?? String(Number(value))).replace(".", window.i18n.decimalMark);
    }

    /** The same with at least two decimals, for prices. */
    function priceText(value) {
        const text = frenchText(value);
        if (!text) return "";
        const [whole, fraction = ""] = text.split(",");
        return `${whole},${fraction.padEnd(2, "0")}`;
    }

    /** Units grouped by thousands, for reading. */
    function unitsText(value) {
        const [whole, fraction] = frenchText(value).split(",");
        const grouped = whole.replace(/\B(?=(\d{3})+$)/g, " ");
        return fraction ? `${grouped},${fraction}` : grouped;
    }

    function money(value) {
        return value === null || value === undefined ? window.t("inconnu") : window.ui.money(Number(value));
    }

    function button(label, onclick, options = {}) {
        const node = h("button", { type: "button", class: options.class ?? "", onclick });
        if (options.icon) node.append(window.ui.icon(options.icon));
        node.append(label);
        return node;
    }

    function iconButton(name, label, onclick, className = "") {
        const node = window.ui.iconButton(name, label, className);
        node.addEventListener("click", onclick);
        return node;
    }

    /**
     * Cell of a return given as a fraction by the server (0.126 is 12,6 %), red when negative.
     * Percentages are not money: the discreet mode leaves them readable (class num, not amount).
     * @param {string|null} value
     * @param {string} why tooltip of an empty cell
     */
    function rateCell(value, why) {
        if (value === null || value === undefined) {
            return h("td", { class: "num placements-muted", title: why }, "");
        }
        const number = Number(value) * 100;
        const text = `${number > 0 ? "+" : ""}${number.toFixed(1).replace(".", window.i18n.decimalMark)} %`;
        return h("td", { class: number < 0 ? "num negative" : "num" }, text);
    }

    /** Amount cell that may be unknown (empty with a tooltip) and is red when negative. */
    function moneyCell(value, why = window.t("Coût inconnu")) {
        if (value === null || value === undefined) return h("td", { class: "amount placements-muted", title: why }, "");
        return amountCell(window.ui.money(Number(value)), Number(value) < 0 ? "negative" : "");
    }

    function amountCell(text, extraClass = "") {
        return h("td", { class: `amount ${extraClass}`.trim() }, text);
    }

    function table(headers, rows, caption) {
        const head = h("tr", {}, ...headers.map(([label, cls]) => h("th", { class: cls ?? "", scope: "col" }, label)));
        return h("div", { class: "table-scroll" },
            h("table", { "aria-label": caption }, h("thead", {}, head), h("tbody", {}, ...rows)));
    }

    function box() {
        return document.getElementById("placements-body");
    }

    /**
     * Run a save with the screen locked: what is typed meanwhile would be lost by the redraw.
     * The heading buttons are locked too: "Retour" clicked while the saved screen is still being
     * redrawn would read the fields of the old screen and ask to abandon changes that are saved.
     * @param {function(): Promise<void>} action
     */
    async function locked(action) {
        const parts = [box(), document.getElementById("placements-actions")];
        parts.forEach((part) => { part.inert = true; });
        try {
            await action();
        } catch (error) {
            showError(error);
        } finally {
            parts.forEach((part) => { part.inert = false; });
        }
    }

    function showError(error) {
        window.showToast(error.message, true);
    }

    /** True when the statement on screen has changes that are not saved. */
    function isDirty() {
        return Boolean(box()?.querySelector("[data-changed='true']"));
    }

    /**
     * Ask before losing unsaved changes of the statement.
     * @returns {Promise<boolean>} true when it is fine to go on
     */
    async function leaveEdits() {
        if (!isDirty()) return true;
        return window.ui.confirm({
            title: window.t("Abandonner les changements ?"),
            message: window.t("Le relevé contient des changements non enregistrés."),
            confirmLabel: window.t("Abandonner"),
            danger: true,
        });
    }

    /** Redraw what the tab shows: home, prices or one account. A late answer of an older call is dropped. */
    async function render() {
        const seq = ++state.seq;
        const target = box();
        target.setAttribute("aria-busy", "true");
        target.inert = true;
        try {
            const content = state.accountId !== null ? await buildAccount()
                : state.online ? await buildOnline() : state.prices ? await buildPrices()
                    : state.gainsHome ? await buildGainsHome() : state.securities ? await buildSecurities() : await buildHome();
            if (seq !== state.seq) return;
            target.replaceChildren(...content);
        } catch (error) {
            if (seq !== state.seq) return;
            if (error.status === 404 && state.accountId !== null) {
                state.accountId = null;
                await render();
                return;
            }
            target.replaceChildren();
            window.ui.loadError(target, window.t("Impossible de charger les placements."), error, render);
        } finally {
            if (seq === state.seq) {
                target.removeAttribute("aria-busy");
                target.inert = false;
            }
        }
    }

    function setHeading(title, actions) {
        document.getElementById("placements-title").textContent = title;
        document.getElementById("placements-actions").replaceChildren(...actions);
    }

    async function goHome() {
        if (!(await leaveEdits())) return;
        state.accountId = null;
        state.prices = false;
        state.online = false;
        state.gainsHome = false;
        state.securities = false;
        await render();
    }

    /** Open the statement of an account at today's date. */
    async function openAccount(accountId) {
        state.accountId = accountId;
        state.prices = false;
        state.gainsHome = false;
        state.date = today();
        state.view = "titres";
        state.extra = [];
        await render();
    }

    // ---- Home: every account that holds securities ----

    function isStale(account) {
        if (account.is_closed || account.instrument_count === 0) return false;
        if (!account.last_date) return true;
        return (new Date(today()) - new Date(account.last_date)) / 86400000 > STALE_DAYS;
    }

    function tile(label, value, main = false) {
        return h("div", { class: main ? "tile tile-main" : "tile" },
            h("span", { class: "tile-label" }, label), h("span", { class: "tile-value" }, window.ui.money(value)));
    }

    async function buildHome() {
        const [accounts, all] = await Promise.all([window.api.listPortfolioAccounts(), window.api.listAccounts()]);
        const heldAny = accounts.some((account) => account.instrument_count > 0 && !account.is_closed);
        setHeading(window.t("Placements"), [
            accounts.length > 0 ? button(window.t("Variations"), () => {
                state.gainsHome = true;
                state.gains.accountIds = null;
                render();
            }, { icon: "chart-line" }) : null,
            button(window.t("Titres"), () => { state.securities = true; render(); }, { icon: "list" }),
            heldAny ? button(window.t("Actualiser tous les cours"), () => { state.prices = true; render(); }, { class: "primary", icon: "refresh-cw" }) : null,
        ].filter(Boolean));
        const others = all.filter((account) => !account.has_portfolio && !account.is_closed && account.currency === "EUR");
        const content = [];
        const open = accounts.filter((account) => !account.is_closed);
        if (accounts.length > 0) {
            const total = open.reduce((sum, account) => sum + Number(account.total), 0);
            const cash = open.reduce((sum, account) => sum + Number(account.cash), 0);
            // Plus-value of the accounts whose cost is known; the others (no cost entered) are named in the tooltip.
            const known = open.filter((account) => account.plus_value !== null && account.plus_value !== undefined);
            const unknown = open.filter((account) => !known.includes(account) && account.instrument_count > 0);
            const gainTile = known.length ? tile(window.t("Plus-value"), known.reduce((sum, account) => sum + Number(account.plus_value), 0)) : null;
            if (gainTile && unknown.length) {
                gainTile.title = window.t("Sans {names} : coût inconnu", { names: unknown.map((account) => account.account_name).join(", ") });
                gainTile.querySelector(".tile-label").textContent = window.t("Plus-value (partielle)");
            }
            content.push(h("div", { class: "card placements-tiles" },
                tile(window.t("Valeur totale"), total, true), tile(window.t("Titres"), total - cash), tile(window.t("Espèces"), cash), gainTile));
            const switcher = h("div", { class: "view-switch", role: "group", "aria-label": window.t("Vue de l'accueil") },
                ...HOME_VIEWS.map(([key, label]) => {
                    const choice = button(label, () => {
                        if (state.homeView === key) return;
                        state.homeView = key;
                        render();
                    }, { class: state.homeView === key ? "active" : "" });
                    choice.setAttribute("aria-pressed", String(state.homeView === key));
                    return choice;
                }));
            content.push(h("div", { class: "placements-home-switch" }, switcher));
            if (state.homeView === "rendements") {
                content.push(...await buildHomeReturns());
                return content.concat(followAccount(others, accounts));
            }
            const rows = accounts.map((account) => {
                const name = button(account.account_name + (account.is_closed ? " (clos)" : ""), () => openAccount(account.account_id),
                    { class: "account-name-link" });
                const date = account.last_date ? window.ui.date(account.last_date) : window.t("jamais");
                return h("tr", {},
                    h("td", {}, name),
                    h("td", { class: "num" }, String(account.instrument_count)),
                    amountCell(money(account.cash)),
                    amountCell(money(account.total)),
                    moneyCell(account.plus_value),
                    rateCell(account.rt_total, window.t("Coût inconnu ou rien d'investi")),
                    rateCell(account.rt_annual, window.t("Moins d'un an d'historique, ou coût inconnu")),
                    h("td", {}, date, " ", isStale(account) ? h("span", { class: "pill warn" }, window.t("À actualiser")) : null));
            });
            content.push(h("div", { class: "card flush" },
                table([[window.t("Compte")], [window.t("Titres"), "num"], [window.t("Espèces"), "amount"], [window.t("Valeur totale"), "amount"], [window.t("Plus-value"), "amount"], [window.t("RT tout"), "num"], [window.t("Rend. annuel"), "num"], [window.t("Dernière mise à jour")]], rows, window.t("Comptes qui contiennent des titres"))));
        } else {
            content.push(h("div", { class: "card" }, h("p", { class: "empty" },
                h("strong", {}, window.t("Aucun compte suivi ici.")),
                window.t("Choisissez un compte (PEA, PEE, PER, assurance vie, compte titres) pour y noter ses titres."))));
        }
        return content.concat(followAccount(others, accounts));
    }

    /**
     * Rendements view of the home: the returns over the periods of every open account, then the
     * total of all of them, computed by the server over every security held (not an average).
     * @returns {Promise<HTMLElement[]>}
     */
    async function buildHomeReturns() {
        const overview = await window.api.getReturnsOverview();
        const old = window.t("Pas de cours assez proche du début de la période");
        const rows = overview.accounts.map((row) => h("tr", {},
            h("td", {}, button(row.account_name, () => openAccount(row.account_id), { class: "account-name-link" })),
            amountCell(money(row.totals.value)),
            ...PERIOD_LABELS.map(([key]) => rateCell(row.totals.periods[key], old)),
            rateCell(row.totals.rt_total, window.t("Coût inconnu ou rien d'investi")),
            rateCell(row.totals.rt_annual, window.t("Moins d'un an d'historique, ou coût inconnu"))));
        const totals = overview.totals;
        const foot = h("tr", { class: "placements-total" }, h("td", {}, totals.partial ? window.t("Total (partiel)") : window.t("Total")),
            amountCell(money(totals.value)),
            ...PERIOD_LABELS.map(([key]) => rateCell(totals.periods[key], old)),
            rateCell(totals.rt_total, window.t("Coût inconnu")),
            rateCell(totals.rt_annual, window.t("Moins d'un an d'historique, ou coût inconnu")));
        return [
            h("div", { class: "card flush" }, overview.accounts.length
                ? table([[window.t("Compte")], [window.t("Valeur des titres"), "amount"], ...PERIOD_LABELS.map(([, label]) => [label, "num"]), [window.t("RT tout"), "num"], [window.t("Rend. annuel"), "num"]],
                    [...rows, foot], window.t("Rendements des comptes"))
                : h("p", { class: "empty" }, window.t("Aucun compte ouvert."))),
            h("p", { class: "hint" }, window.t("Périodes : évolution des titres détenus aujourd'hui, à leurs cours du début et de la fin. Le total porte sur tous les titres de tous les comptes, ce n'est pas une moyenne. Rendement annuel : taux de rendement interne, dès un an d'historique.")),
        ];
    }

    /**
     * Card to start following the securities of another account, or the hint to create one first.
     * @param {object[]} others accounts in euros not followed yet
     * @param {object[]} accounts accounts already followed
     * @returns {HTMLElement[]}
     */
    function followAccount(others, accounts) {
        const content = [];
        if (others.length > 0) {
            const select = h("select", { id: "placements-add-account" },
                ...others.map((account) => h("option", { value: String(account.id) }, account.name)));
            content.push(h("div", { class: "card placements-add" },
                h("label", { for: "placements-add-account" }, window.t("Suivre les titres d'un autre compte")), select,
                button(window.t("Suivre"), async (event) => {
                    const account = others.find((item) => String(item.id) === select.value);
                    const { id, ...body } = account;
                    await window.ui.busy(event.currentTarget, async () => {
                        try {
                            await window.api.updateAccount(id, { ...body, has_portfolio: true });
                            await openAccount(id);
                        } catch (error) {
                            showError(error);
                        }
                    });
                }, { icon: "plus" })));
        } else if (accounts.length === 0) {
            content.push(h("p", { class: "hint" }, window.t("Créez d'abord le compte dans l'onglet Comptes.")));
        }
        return content;
    }

    // ---- Every security ----

    /**
     * List of every security (I-164): name, place, ISIN, nature, accounts where it appears. The
     * name opens its sheet (fields, place, prices); a security nothing uses can be deleted from
     * here, which is the only way for one created by mistake and never on a statement.
     */
    async function buildSecurities() {
        const rows = await window.api.listInstrumentsOverview();
        setHeading(window.t("Titres"), [button(window.t("Retour"), goHome, { icon: "chevron-left" })]);
        const lines = rows.map((row) => {
            const used = [
                row.operation_count ? window.tn(row.operation_count, "{count} mouvement", "{count} mouvements") : null,
                row.income_count ? window.tn(row.income_count, "{count} revenu", "{count} revenus") : null,
            ].filter(Boolean).join(", ");
            const remove = iconButton("trash-2", window.t("Supprimer {name}", { name: row.instrument.name }), () => removeRow(
                row.price_count
                    ? window.t("Supprimer {name} et ses {count} cours ?", { name: row.instrument.name, count: row.price_count })
                    : window.t("Supprimer {name} ?", { name: row.instrument.name }),
                async () => {
                    await window.api.deleteInstrument(row.instrument.id);
                    await render();
                }), "danger");
            if (!row.deletable) {
                remove.disabled = true;
                remove.title = window.t("Encore utilisé : supprimez d'abord ses mouvements et ses revenus");
            }
            return h("tr", {},
                h("td", {}, instrumentButton(row.instrument)),
                h("td", {}, row.instrument.symbol ?? ""),
                h("td", {}, row.instrument.isin ?? ""),
                h("td", {}, KIND_LABELS[row.instrument.kind] ?? row.instrument.kind),
                h("td", { class: "placements-muted" }, row.accounts.join(", ") || window.t("aucun")),
                h("td", { class: "placements-muted" }, used || window.t("inutilisé")),
                h("td", { class: "actions" }, h("span", { class: "row-actions" }, remove)));
        });
        return [
            h("p", { class: "hint" }, window.t("Tous les titres enregistrés. Le nom ouvre la fiche (nature, ISIN, place de cotation, cours). Un titre sans mouvement ni revenu peut être supprimé.")),
            h("div", { class: "card flush" }, rows.length
                ? table([[window.t("Titre")], [window.t("Symbole")], [window.t("Code ISIN")], [window.t("Nature")], [window.t("Comptes")], [window.t("Utilisation")], [""]], lines, window.t("Tous les titres"))
                : h("p", { class: "empty" }, window.t("Aucun titre enregistré."))),
        ];
    }

    // ---- Prices of every held security ----

    async function buildPrices() {
        const quotes = await window.api.listHeldQuotes();
        const date = h("input", { type: "date", id: "placements-prices-date", value: today(), max: today() });
        const inputs = new Map();
        const rows = quotes.map((quote) => {
            const input = h("input", {
                type: "text", inputMode: "decimal", class: "placements-number",
                "aria-label": window.t("Nouveau cours de {name}", { name: quote.instrument.name }), placeholder: priceText(quote.price),
                oninput: () => { input.dataset.changed = String(input.value.trim() !== ""); input.setAttribute("aria-invalid", "false"); },
            });
            inputs.set(quote.instrument.id, { input, quote });
            return h("tr", {},
                h("td", {}, instrumentButton(quote.instrument)),
                h("td", { class: "num" }, quote.price === null ? window.t("aucun") : priceText(quote.price)),
                h("td", {}, quote.price_date ? window.ui.date(quote.price_date) : ""),
                h("td", { class: "num" }, input),
                h("td", { class: "placements-muted" }, quote.accounts.join(", ")));
        });
        const save = button(window.t("Enregistrer les cours"), (event) => window.ui.busy(event.currentTarget, async () => {
            const prices = {};
            const unusual = [];
            for (const [id, { input, quote }] of inputs) {
                if (!input.value.trim()) continue;
                const price = decimalText(input.value);
                input.setAttribute("aria-invalid", String(price === null));
                if (price === null) {
                    input.focus();
                    window.showToast(window.t("Cours illisible pour {name}", { name: quote.instrument.name }), true);
                    return;
                }
                prices[id] = price;
                noteUnusual(unusual, quote.instrument.name, window.t("cours"), quote.price, price);
            }
            if (Object.keys(prices).length === 0) {
                window.showToast(window.t("Aucun cours saisi"));
                return;
            }
            if (!date.value || !(await confirmUnusual(unusual))) return;
            await locked(async () => {
                await window.api.setPortfolioPrices(date.value, prices);
                window.showToast(window.t("{count} cours enregistré(s)", { count: Object.keys(prices).length }));
                await render();
            });
        }), { class: "primary" });
        const online = button(window.t("Cours en ligne"), () => { state.online = true; render(); }, { icon: "download" });
        online.title = window.t("Lire les cours sur internet (seuls les symboles partent)");
        setHeading(window.t("Actualiser les cours"), [button(window.t("Retour"), goHome, { icon: "chevron-left" }), online, save]);
        return [
            h("div", { class: "card toolbar placements-toolbar" },
                h("label", { for: "placements-prices-date" }, window.t("Cours du")), date,
                h("span", { class: "hint" }, window.t("Remplissez seulement ce qui a changé. Un cours vaut pour tous les comptes qui ont le titre."))),
            h("div", { class: "card flush" }, quotes.length
                ? table([[window.t("Titre")], [window.t("Dernier cours"), "num"], [window.t("Date")], [window.t("Nouveau cours"), "num"], [window.t("Comptes")]], rows, window.t("Cours des titres détenus"))
                : h("p", { class: "empty" }, window.t("Aucun titre détenu."))),
        ];
    }

    // ---- Online prices: read, checked, then kept by the user ----

    const ONLINE_PILLS = { ok: ["ok", window.t("À jour")], check: ["warn", window.t("À vérifier")], same: ["", window.t("Déjà enregistré")], error: ["err", window.t("Refusé")] };

    /** Change in percent, signed, the French way: "5.00" gives "+5,00 %". */
    function changeText(value) {
        if (value === null || value === undefined) return "";
        const number = Number(value);
        return `${number > 0 ? "+" : ""}${number.toFixed(2).replace(".", window.i18n.decimalMark)} %`;
    }

    /**
     * Cell of a change in percent: green when up, red when down, plain when flat or unknown.
     * Reuses the colours of the Variations view (.placements-gain, .negative).
     */
    function changeCell(value) {
        const number = Number(value);
        const known = value !== null && value !== undefined;
        const tone = !known || number === 0 ? "" : number > 0 ? " placements-gain" : " negative";
        return h("td", { class: `num${tone}` }, changeText(value));
    }

    /**
     * Screen of the online prices: "ok" lines ticked, "check" lines unticked, the others locked.
     * Each price is saved on its own day, the day of its market, not the day of the screen.
     * The server lists the securities without a place in the same answer ("noplace"), so the
     * portfolio is computed once; only when the reading fails are they asked separately.
     */
    async function buildOnline() {
        const back = button(window.t("Retour"), () => { state.online = false; render(); }, { icon: "chevron-left" });
        const reload = button(window.t("Relire"), () => render(), { icon: "refresh-cw" });
        let read = await window.activity.track(window.api.fetchOnlineQuotes(), window.t("Lecture des cours en ligne...")).catch((error) => error);
        let withoutPlace;
        if (read instanceof Error) {
            withoutPlace = (await window.api.listHeldQuotes()).filter((quote) => !quote.instrument.symbol);
        } else {
            withoutPlace = read.filter((quote) => quote.status === "noplace");
            read = read.filter((quote) => quote.status !== "noplace");
        }
        const content = [];
        const ticks = [];
        if (read instanceof Error) {
            setHeading(window.t("Cours en ligne"), [back, reload]);
            content.push(h("div", { class: "card" }, h("div", { class: "notice err", role: "alert" }, read.message)));
        } else {
            const rows = read.map((quote) => {
                const usable = quote.status === "ok" || quote.status === "check";
                const tick = h("input", { type: "checkbox", checked: quote.status === "ok", disabled: !usable,
                    "aria-label": window.t("Garder le cours de {name}", { name: quote.instrument.name }) });
                if (usable) ticks.push({ tick, quote });
                const [pillClass, pillText] = ONLINE_PILLS[quote.status];
                return h("tr", { class: usable ? "" : "placements-muted" },
                    h("td", {}, tick),
                    h("td", {}, instrumentButton(quote.instrument)),
                    h("td", {}, quote.symbol),
                    h("td", { class: "num" }, quote.price === null ? "" : priceText(quote.price)),
                    h("td", {}, quote.date ? window.ui.date(quote.date) : ""),
                    changeCell(quote.change_pct),
                    h("td", {}, h("span", { class: `pill ${pillClass}`.trim() }, pillText), quote.reason ? ` ${quote.reason}` : ""));
            });
            const save = button(window.t("Enregistrer les cours cochés"), (event) => window.ui.busy(event.currentTarget, async () => {
                const kept = ticks.filter(({ tick }) => tick.checked)
                    .map(({ quote }) => ({ instrument_id: quote.instrument.id, date: quote.date, price: String(quote.price) }));
                if (kept.length === 0) {
                    window.showToast(window.t("Aucun cours coché"));
                    return;
                }
                await locked(async () => {
                    await window.api.setDatedPrices(kept, "yahoo");
                    window.showToast(window.t("{count} cours enregistré(s)", { count: kept.length }));
                    state.online = false;
                    await render();
                });
            }), { class: "primary" });
            setHeading(window.t("Cours en ligne"), [back, reload, save]);
            content.push(h("div", { class: "card flush" }, read.length
                ? table([[""], [window.t("Titre")], [window.t("Place")], [window.t("Cours"), "num"], [window.t("Date")], [window.t("Variation"), "num"], [window.t("Remarque")]], rows, window.t("Cours lus en ligne"))
                : h("p", { class: "empty" }, window.t("Aucun titre n'a encore de place de cotation."))));
        }
        if (withoutPlace.length > 0) {
            content.push(h("div", { class: "card" },
                h("p", {}, window.t("Sans place de cotation (ouvrez la fiche du titre pour la choisir, ou gardez la saisie à la main) :")),
                h("p", { class: "placements-without-place" }, ...withoutPlace.map((quote) => instrumentButton(quote.instrument)))));
        }
        content.push(h("p", { class: "hint" },
            window.t("Cours lus sur Yahoo Finance, service non officiel et sans garantie. Seuls les symboles partent sur internet. Un cours à vérifier (ancien, ou très différent du dernier) reste décoché ; un cours dans une autre devise est converti en euros au dernier taux connu, approximatif.")));
        return content;
    }

    /** Add a line to the list when a value moves by more than 20 %, or falls to zero. */
    function noteUnusual(list, name, what, before, after) {
        if (before === null || before === undefined || Number(before) === 0) return;
        const change = Number(after) / Number(before) - 1;
        if (Math.abs(change) > UNUSUAL_CHANGE) {
            const sign = change > 0 ? "+" : "";
            list.push(window.t("{name}, {what} : {before} devient {after} ({percent} %)", {
                name, what, before: frenchText(before), after: frenchText(after), percent: `${sign}${Math.round(change * 100)}`,
            }));
        }
    }

    /**
     * Before a statement brings in securities the account did not hold: they are a starting
     * position, which adds to the net worth but shows in no gain, unlike a buy (I-333).
     * @param {string[]} names
     * @returns {Promise<boolean>} true to save the statement
     */
    async function confirmStartingPosition(names) {
        if (names.length === 0) return true;
        const more = names.length > 8 ? [window.t("et {more} autre(s)", { more: names.length - 8 })] : [];
        return window.ui.confirm({
            title: window.t("Position de départ, ou achat ?"),
            message: [
                ...names.slice(0, 8), ...more, "",
                window.t("Le compte n'avait pas encore ces titres. Le relevé ajoute leur valeur à votre patrimoine comme position de départ : elle n'apparaît pas dans les plus-values, et les espèces du compte ne bougent pas."),
                "",
                window.t("Vous les avez payés avec les espèces de ce compte ? Annulez, puis utilisez le bouton Achat."),
            ].join("\n"),
            confirmLabel: window.t("Position de départ, enregistrer"),
        });
    }

    async function confirmUnusual(list) {
        if (list.length === 0) return true;
        return window.ui.confirm({
            title: window.t("Variation inhabituelle"),
            message: [...list.slice(0, 8), ...(list.length > 8 ? [window.t("et {more} autre(s)", { more: list.length - 8 })] : [])].join("\n"),
            confirmLabel: window.t("C'est juste, enregistrer"),
        });
    }

    /**
     * Stop following the securities of an account (C-163): the account leaves the Placements
     * tab. The server refuses while the account still has securities operations, since they
     * would vanish from every screen; its message tells what to do.
     */
    async function stopFollowing(accountId, name) {
        if (!(await leaveEdits())) return;
        const ok = await window.ui.confirm({
            title: window.t("Ne plus suivre ce compte"),
            message: window.t("{name} quittera l'onglet Placements. Possible seulement s'il n'a aucun mouvement de titres (achat, vente, relevé). Le compte et ses opérations restent dans l'onglet Comptes.", { name }),
            confirmLabel: window.t("Ne plus suivre"),
        });
        if (!ok) return;
        try {
            const account = (await window.api.listAccounts()).find((item) => item.id === accountId);
            if (!account) throw new Error(window.t("Compte introuvable"));
            const { id, ...body } = account;
            await window.api.updateAccount(id, { ...body, has_portfolio: false });
            window.showToast(window.t("{name} n'est plus suivi dans Placements", { name }));
            goHome();
        } catch (error) {
            showError(error);
        }
    }

    // ---- One account ----

    async function buildAccount() {
        const accountId = state.accountId;
        const [portfolio, instruments, accounts] = await Promise.all([
            window.api.getPortfolio(accountId, state.date), window.api.listInstruments(), window.api.listPortfolioAccounts(),
        ]);
        state.portfolio = portfolio;
        state.instruments = instruments;
        const account = accounts.find((item) => item.account_id === accountId);
        if (!account) {
            const error = new Error(window.t("Ce compte ne suit plus de titres."));
            error.status = 404;
            throw error;
        }
        setHeading(portfolio.account_name + (account.is_closed ? " (clos)" : ""), [
            button(window.t("Tous les comptes"), goHome, { icon: "chevron-left" }),
            ...(account.is_closed ? [] : [
                button(window.t("Achat"), () => openTrade("buy")),
                button(window.t("Vente"), () => openTrade("sell")),
                button(window.t("Revenu"), () => openIncome()),
            ]),
            button(window.t("Ne plus suivre"), () => stopFollowing(accountId, portfolio.account_name), { icon: "eye-off" }),
        ]);
        const switcher = h("div", { class: "view-switch", role: "group", "aria-label": window.t("Vue") },
            ...VIEWS.map(([key, label]) => button(label, async () => {
                if (state.view === key || !(await leaveEdits())) return;
                state.view = key;
                state.extra = [];
                await render();
            }, { class: state.view === key ? "active" : "" })));
        for (const [index, [key]] of VIEWS.entries()) {
            switcher.children[index].setAttribute("aria-pressed", String(state.view === key));
        }
        const body = state.view === "titres" ? buildStatement(portfolio, account.is_closed)
            : state.view === "evaluation" ? buildEvaluation(portfolio)
                : state.view === "rendements" ? buildReturns(portfolio)
                    : state.view === "especes" ? await buildCash(portfolio)
                        : state.view === "variations" ? await buildGains(false) : await buildHistory();
        return [h("div", { class: "placements-switch" }, switcher), ...body];
    }

    function instrumentButton(instrument) {
        const node = button(instrument.name, async () => {
            if (await leaveEdits()) openInstrument(instrument);
        }, { class: "account-name-link" });
        node.title = instrument.isin ? `${KIND_LABELS[instrument.kind] ?? instrument.kind}, ${instrument.isin}` : KIND_LABELS[instrument.kind] ?? "";
        return node;
    }

    /** Date of the screen (statement, evaluation, returns): changing it redraws the view at that date. */
    function dateInput() {
        const date = h("input", {
            type: "date", id: "placements-date", value: state.date, max: today(),
            onchange: async () => {
                if (!date.value || !(await leaveEdits())) {
                    date.value = state.date;
                    return;
                }
                state.date = date.value;
                await render();
            },
        });
        return date;
    }

    /** Toolbar of the read-only views: the date, the "Grouper par type" option and a hint. */
    function viewToolbar(hint) {
        return h("div", { class: "card toolbar placements-toolbar" },
            h("label", { for: "placements-date" }, window.t("À la date du")), dateInput(), groupByKindToggle(), h("span", { class: "hint" }, hint));
    }

    /**
     * Checkbox of the "Grouper par type" option, shared by the Titres, Évaluation and Rendements
     * views: the choice is kept in the browser and redraws the view (after the usual question
     * when the statement has unsaved changes, since the redraw would lose them).
     */
    function groupByKindToggle() {
        const input = h("input", {
            type: "checkbox", id: "placements-group-kind", checked: state.groupByKind,
            onchange: async () => {
                if (!(await leaveEdits())) {
                    input.checked = state.groupByKind;
                    return;
                }
                state.groupByKind = input.checked;
                try {
                    localStorage.setItem(GROUP_BY_KIND_KEY, state.groupByKind ? "1" : "0");
                } catch (error) {
                    // Not remembered, still applied now.
                }
                await render();
            },
        });
        return h("label", { class: "check placements-group-toggle", title: window.t("Une ligne par type de titre (action, ETF, fonds...) avec son sous-total") },
            input, window.t("Grouper par type"));
    }

    /**
     * Rows of a table of securities, in kinds when the option is on: for each kind present (in the
     * order of KIND_LABELS), a heading row then the rows of its securities. Off, the rows as given.
     * @param {object[]} items things to draw, each with an instrument (portfolio lines, editors)
     * @param {function(object): HTMLElement} rowOf the row of one item
     * @param {function(string, string, object[]): HTMLElement} headOf heading row of a kind from
     *     (kind, label, items of that kind)
     * @returns {HTMLElement[]}
     */
    function groupedRows(items, rowOf, headOf) {
        if (!state.groupByKind) return items.map(rowOf);
        const order = Object.keys(KIND_LABELS);
        const rank = (kind) => (order.includes(kind) ? order.indexOf(kind) : order.length);
        const kinds = [...new Set(items.map((item) => item.instrument.kind))].sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
        return kinds.flatMap((kind) => {
            const own = items.filter((item) => item.instrument.kind === kind);
            const rows = own.map(rowOf);
            for (const row of rows) row.classList.add("placements-grouped");
            return [headOf(kind, KIND_LABELS[kind] ?? kind, own), ...rows];
        });
    }

    /** First cell of a heading row of a kind: its name and how many securities it holds. */
    function groupLabelCell(label, count, partial, colSpan = 1) {
        return h("td", { colSpan }, `${label}${partial ? " (partiel)" : ""} `,
            h("span", { class: "placements-group-count" }, count > 1 ? `${count} titres` : window.t("1 titre")));
    }

    /** Subtotals of a kind from the server (GET /portfolio), null when it has none (security not held yet). */
    function groupTotals(portfolio, kind) {
        return (portfolio.groups ?? []).find((group) => group.kind === kind)?.totals ?? null;
    }

    /** Évaluation view, as Money's portfolio manager: what was put in, what it is worth, what it gave. */
    function buildEvaluation(portfolio) {
        const totals = portfolio.totals;
        const rows = groupedRows(portfolio.lines, (line) => h("tr", {},
            h("td", {}, instrumentButton(line.instrument)),
            h("td", { class: "num" }, line.price === null ? "" : priceText(line.price)),
            // Blurred in discreet mode: quantity times the price would give the value.
            amountCell(unitsText(line.quantity)),
            moneyCell(line.cost),
            amountCell(money(line.value)),
            moneyCell(line.income),
            moneyCell(line.gain),
            moneyCell(line.plus_value),
            rateCell(line.rt_total, window.t("Coût inconnu")),
            rateCell(line.rt_annual, window.t("Moins d'un an d'historique, ou coût inconnu"))),
        (kind, label, lines) => {
            const group = groupTotals(portfolio, kind);
            // No known cost in the kind: an invested amount and a gain of 0 would be made up.
            const unknown = lines.every((line) => line.cost === null);
            return h("tr", { class: "placements-group" }, groupLabelCell(label, lines.length, group?.partial, 3),
                moneyCell(unknown ? null : group?.invested), moneyCell(group?.value, ""), moneyCell(group?.income, ""),
                moneyCell(unknown ? null : group?.gain),
                moneyCell(group?.plus_value), rateCell(group?.rt_total, window.t("Coût inconnu")),
                rateCell(group?.rt_annual, window.t("Moins d'un an d'historique, ou coût inconnu")));
        });
        const partial = totals.partial ? " (partiel)" : "";
        const sold = totals.sold_plus_value === null || totals.sold_plus_value === undefined ? null
            : h("tr", {}, h("td", { colSpan: 5, title: window.t("Titres vendus en entier : leur revenu et leur résultat restent dans le total") }, window.t("Titres vendus")),
                moneyCell(totals.sold_income), moneyCell(totals.sold_gain), moneyCell(totals.sold_plus_value), h("td", { colSpan: 2 }));
        const foot = [
            ...(sold ? [sold] : []),
            h("tr", {}, h("td", { colSpan: 4 }, window.t("Espèces")), amountCell(money(portfolio.cash)), h("td", { colSpan: 5 })),
            h("tr", { class: "placements-total" }, h("td", { colSpan: 3 }, window.t("Total{partial}", { partial })),
                moneyCell(totals.invested), amountCell(money(portfolio.total)), moneyCell(totals.income), moneyCell(totals.gain),
                moneyCell(totals.plus_value), rateCell(totals.rt_total, window.t("Coût inconnu")),
                rateCell(totals.rt_annual, window.t("Moins d'un an d'historique, ou coût inconnu"))),
        ];
        return [
            viewToolbar(window.t("Plus-value = gain sur cours + revenus. RT tout = (valeur + ventes + revenus - achats) / achats.")),
            h("div", { class: "card flush" }, portfolio.lines.length
                ? table([[window.t("Titre")], [window.t("Dernier cours"), "num"], [window.t("Quantité"), "num"], [window.t("Montant investi"), "amount"], [window.t("Valeur"), "amount"],
                    [window.t("Revenu"), "amount"], [window.t("Gain sur cours"), "amount"], [window.t("Plus-value"), "amount"], [window.t("RT tout"), "num"], [window.t("Rend. annuel"), "num"]],
                [...rows, ...foot], window.t("Évaluation des titres"))
                : h("p", { class: "empty" }, window.t("Aucun titre à cette date."))),
        ];
    }

    /** Rendements view: change of each price over the usual periods, then the returns since the start. */
    function buildReturns(portfolio) {
        const totals = portfolio.totals;
        const old = window.t("Pas de cours assez proche du début de la période");
        const rows = groupedRows(portfolio.lines, (line) => h("tr", {},
            h("td", {}, instrumentButton(line.instrument)),
            amountCell(money(line.value)),
            ...PERIOD_LABELS.map(([key]) => rateCell(line.periods[key], line.instrument.kind === "fonds_euros" ? window.t("Fonds en euros : cours fixe") : old)),
            rateCell(line.rt_total, window.t("Coût inconnu")),
            rateCell(line.rt_annual, window.t("Moins d'un an d'historique, ou coût inconnu"))),
        (kind, label, lines) => {
            const group = groupTotals(portfolio, kind);
            return h("tr", { class: "placements-group" }, groupLabelCell(label, lines.length, group?.partial),
                moneyCell(group?.value, ""),
                ...PERIOD_LABELS.map(([key]) => rateCell(group?.periods?.[key], kind === "fonds_euros" ? window.t("Fonds en euros : cours fixe") : old)),
                rateCell(group?.rt_total, window.t("Coût inconnu")),
                rateCell(group?.rt_annual, window.t("Moins d'un an d'historique, ou coût inconnu")));
        });
        const foot = h("tr", { class: "placements-total" }, h("td", {}, totals.partial ? window.t("Total (partiel)") : window.t("Total")),
            amountCell(money(totals.value)),
            ...PERIOD_LABELS.map(([key]) => rateCell(totals.periods[key], old)),
            rateCell(totals.rt_total, window.t("Coût inconnu")),
            rateCell(totals.rt_annual, window.t("Moins d'un an d'historique, ou coût inconnu")));
        return [
            viewToolbar(window.t("Périodes : évolution du cours ; pour le total, des titres détenus à cette date. Rendement annuel : taux de rendement interne, dès un an d'historique.")),
            h("div", { class: "card flush" }, portfolio.lines.length
                ? table([[window.t("Titre")], [window.t("Valeur"), "amount"], ...PERIOD_LABELS.map(([, label]) => [label, "num"]), [window.t("RT tout"), "num"], [window.t("Rend. annuel"), "num"]],
                    [...rows, foot], window.t("Rendements des titres"))
                : h("p", { class: "empty" }, window.t("Aucun titre à cette date."))),
        ];
    }

    function buildStatement(portfolio, closed) {
        const date = dateInput();
        const lines = [...portfolio.lines];
        for (const instrument of state.extra) {
            if (!lines.some((line) => line.instrument.id === instrument.id)) {
                lines.push({ instrument, quantity: null, price: instrument.kind === "fonds_euros" ? "1" : null, price_date: null, value: "0", cost: null, gain: null, priced: true });
            }
        }
        const total = h("td", { class: "amount" });
        /** Value cell of each kind heading (option "Grouper par type") with the editors of that kind. */
        const groupValues = [];
        const editors = lines.map((line) => lineEditor(line, closed, updateTotal));
        const rows = groupedRows(editors.map((editor) => ({ instrument: editor.line.instrument, editor })), (item) => item.editor.row,
            (kind, label, items) => {
                const own = items.map((item) => item.editor);
                const value = h("td", { class: "amount" });
                groupValues.push({ cell: value, editors: own });
                // Securities added but not held yet have no gain: left out, as in the total row.
                const gains = own.filter((editor) => portfolio.lines.includes(editor.line)).map((editor) => editor.line.gain);
                return h("tr", { class: "placements-group" }, groupLabelCell(label, own.length, false, 4), value, h("td"),
                    amountCell(gains.some((gain) => gain !== null) ? gainSum(gains) : ""));
            });
        for (const editor of editors) editor.restore(state.draft);
        state.draft = new Map();

        /** Show the totals with what is typed; the server gives the exact ones once saved. */
        function updateTotal() {
            const changed = editors.some((editor) => editor.changed());
            total.textContent = changed
                ? `environ ${window.ui.money(editors.reduce((sum, editor) => sum + editor.value(), Number(portfolio.cash)))}`
                : money(portfolio.total);
            for (const group of groupValues) {
                const sum = window.ui.money(group.editors.reduce((result, editor) => result + editor.value(), 0));
                group.cell.textContent = group.editors.some((editor) => editor.changed()) ? `environ ${sum}` : sum;
            }
        }
        updateTotal();

        const gainText = gainSum(portfolio.lines.map((line) => line.gain));
        const foot = [
            h("tr", {}, h("td", { colSpan: 4 }, window.t("Espèces")), amountCell(money(portfolio.cash)), h("td"), h("td")),
            h("tr", { class: "placements-total" }, h("td", { colSpan: 4 }, window.t("Total")), total, h("td"), amountCell(gainText)),
        ];
        const save = button(window.t("Enregistrer le relevé"), (event) => window.ui.busy(event.currentTarget, () => saveStatement(editors)), { class: "primary" });
        return [
            h("div", { class: "card toolbar placements-toolbar" },
                h("label", { for: "placements-date" }, window.t("Relevé du")), date,
                closed ? h("span", { class: "hint" }, window.t("Compte clos : le relevé ne se modifie plus. L'historique reste corrigeable.")) : null,
                closed ? null : button(window.t("Ajouter un titre"), openAddInstrument, { icon: "plus", class: "small" }),
                groupByKindToggle()),
            h("div", { class: "card flush" },
                lines.length
                    ? table([[window.t("Titre")], [window.t("Nombre"), "amount"], [window.t("Cours"), "num"], [window.t("Date du cours")], [window.t("Valeur"), "amount"], [window.t("Coût total"), "amount"], [window.t("Gain"), "amount"]],
                        [...rows, ...foot], window.t("Titres du compte"))
                    : h("div", {}, h("p", { class: "empty" }, h("strong", {}, window.t("Aucun titre à cette date.")), window.t("Ajoutez un titre, ou saisissez un achat.")),
                        h("p", { class: "placements-cash-only" }, `${window.t("Espèces :")} `, h("span", { class: "amount-inline" }, money(portfolio.cash)))),
                lines.length && !closed ? h("div", { class: "card-foot" }, save,
                    h("span", { class: "hint" }, window.t("Reprenez les nombres et les cours du relevé papier : seul ce qui change est enregistré."))) : null),
        ];
    }

    /**
     * Sum of the gains of the statement, "(partiel)" when one is unknown (null), "" when there is none.
     * @param {Array<string|null>} gains
     */
    function gainSum(gains) {
        const known = gains.filter((gain) => gain !== null).reduce((sum, gain) => sum + Number(gain), 0);
        return gains.length === 0 ? "" : `${window.ui.money(known)}${gains.includes(null) ? " (partiel)" : ""}`;
    }

    /**
     * Row of the statement with its inputs.
     * @returns {{row: HTMLElement, line: object, changed: function(): boolean, read: function(): object|null, value: function(): number, restore: function(Map): void}}
     */
    function lineEditor(line, closed, onInput) {
        const fixed = line.instrument.kind === "fonds_euros";
        const initial = { quantity: decimalText(line.quantity), price: decimalText(line.price), cost: decimalText(line.cost) };
        const inputs = {};
        const valueCell = amountCell(money(line.value));
        const make = (field, label, text) => {
            const input = h("input", {
                type: "text", inputMode: "decimal", class: "placements-number", value: text, disabled: closed,
                "aria-label": window.t("{label} de {name}", { label, name: line.instrument.name }),
                placeholder: field === "cost" ? window.t("inconnu") : field === "price" ? window.t("aucun") : "",
                oninput: () => {
                    input.dataset.changed = String(isChanged(field));
                    input.setAttribute("aria-invalid", "false");
                    valueCell.textContent = changed() ? window.ui.money(value()) : money(line.value);
                    onInput();
                },
            });
            input.dataset.key = `${line.instrument.id}:${field}`;
            inputs[field] = input;
            return input;
        };
        const isChanged = (field) => {
            const text = inputs[field].value.trim();
            if (text === "") return initial[field] !== null;
            return decimalText(text) !== initial[field];
        };
        const changed = () => Object.keys(inputs).some(isChanged);
        const number = (field) => Number(decimalText(inputs[field]?.value) ?? initial[field] ?? 0);
        const value = () => {
            if (!changed()) return Number(line.value);
            if (fixed) return number("quantity");
            const price = inputs.price ? decimalText(inputs.price.value) : null;
            return price === null ? Number(line.value) : number("quantity") * Number(price);
        };
        const gain = line.gain;
        const row = h("tr", {},
            h("td", {}, instrumentButton(line.instrument)),
            h("td", { class: "amount" }, make("quantity", window.t("Nombre"), frenchText(line.quantity))),
            h("td", { class: "num" }, fixed ? "1,00" : make("price", window.t("Cours"), priceText(line.price))),
            h("td", {}, fixed ? "" : line.price_date ? window.ui.date(line.price_date) : h("span", { class: "pill warn" }, window.t("Sans cours"))),
            valueCell,
            h("td", { class: "amount" }, make("cost", window.t("Coût total"), line.cost === null ? "" : priceText(line.cost))),
            amountCell(gain === null ? "" : money(gain), Number(gain) < 0 ? "negative" : ""));

        /** Changed fields as text, {} when nothing changed, null (with the input marked) when one is unreadable. */
        const read = () => {
            const result = {};
            for (const [field, input] of Object.entries(inputs)) {
                if (!isChanged(field)) continue;
                const text = decimalText(input.value);
                const tooPrecise = field === "cost" && text !== null && (text.split(".")[1] ?? "").length > 2;
                if (text === null || tooPrecise) {
                    input.setAttribute("aria-invalid", "true");
                    input.focus();
                    window.showToast(`${line.instrument.name} : ${tooPrecise ? window.t("coût au centime près") : window.t("nombre illisible ou manquant")}`, true);
                    return null;
                }
                result[field] = text;
            }
            return result;
        };
        /** Put back values typed before a redraw. */
        const restore = (draft) => {
            for (const input of Object.values(inputs)) {
                if (!draft.has(input.dataset.key)) continue;
                input.value = draft.get(input.dataset.key);
                input.dispatchEvent(new Event("input"));
            }
        };
        return { row, line, changed, read, value, restore };
    }

    async function saveStatement(editors) {
        const lines = [];
        const unusual = [];
        const opened = [];
        for (const { line, read } of editors) {
            const values = read();
            if (values === null) return;
            if (Object.keys(values).length === 0) continue;
            if (line.quantity === null && values.quantity === undefined) {
                window.showToast(window.t("{name} : indiquez le nombre", { name: line.instrument.name }), true);
                return;
            }
            lines.push({ instrument_id: line.instrument.id, ...values });
            if (Number(line.quantity ?? 0) === 0 && Number(values.quantity ?? 0) > 0) opened.push(line.instrument.name);
            if (values.quantity !== undefined) noteUnusual(unusual, line.instrument.name, window.t("nombre"), line.quantity, values.quantity);
            if (values.price !== undefined) noteUnusual(unusual, line.instrument.name, window.t("cours"), line.price, values.price);
        }
        if (lines.length === 0) {
            window.showToast(window.t("Rien n'a changé"));
            return;
        }
        if (!(await confirmStartingPosition(opened)) || !(await confirmUnusual(unusual))) return;
        await locked(async () => {
            await window.api.saveStatement(state.accountId, state.date, lines);
            state.extra = [];
            window.showToast(window.t("Relevé enregistré"));
            await render();
        });
    }

    async function buildCash(portfolio) {
        const { items, total } = await window.api.listAccountTransactions(state.accountId, {}, { limit: 100, sort: "date", order: "desc" });
        const names = new Map(state.instruments.map((instrument) => [instrument.id, instrument]));
        const rows = items.map((item) => {
            const instrument = names.get(item.instrument_id);
            const actions = h("span", { class: "row-actions" });
            if (instrument) {
                actions.append(iconButton("pencil", window.t("Modifier {payee}", { payee: item.payee }), () => openIncome(item)));
                actions.append(iconButton("trash-2", window.t("Supprimer {payee}", { payee: item.payee }), () => removeRow(
                    window.t("Supprimer ce revenu de {amount} ?", { amount: money(item.amount) }), () => window.api.deleteTransaction(item.id)), "danger"));
            }
            return h("tr", {},
                h("td", {}, window.ui.date(item.date)), h("td", {}, item.payee),
                h("td", {}, instrument ? instrumentButton(instrument) : ""),
                amountCell(money(item.amount), item.amount < 0 ? "negative" : ""),
                amountCell(money(item.running_balance)), h("td", { class: "actions" }, actions));
        });
        return [
            h("div", { class: "card toolbar placements-toolbar" },
                h("span", {}, `${window.t("Espèces au {date} :", { date: window.ui.date(state.date) })} `, h("strong", { class: "tile-value" }, money(portfolio.cash))),
                button(window.t("Ouvrir dans Transactions"), () => window.selectTransactionsAccount(state.accountId), { class: "small", icon: "arrow-right" })),
            h("div", { class: "card flush" }, items.length
                ? table([[window.t("Date")], [window.t("Libellé")], [window.t("Titre")], [window.t("Montant"), "amount"], [window.t("Espèces"), "amount"], [""]], rows, window.t("Opérations du compte"))
                : h("p", { class: "empty" }, window.t("Aucune opération.")),
            total > items.length ? h("p", { class: "hint card-pad" }, window.t("Les {count} plus récentes sur {total}.", { count: items.length, total })) : null),
            h("p", { class: "hint" }, window.t("Les achats et les ventes changent les espèces sans y créer d'opération : ils sont dans Historique. La colonne Espèces les compte à leur date.")),
        ];
    }

    async function buildHistory() {
        const operations = await window.api.listPortfolioOperations(state.accountId);
        const names = new Map(state.instruments.map((instrument) => [instrument.id, instrument]));
        const rows = operations.map((operation) => {
            const instrument = names.get(operation.instrument_id);
            const label = `${OPERATION_LABELS[operation.kind]} ${instrument.name}`;
            return h("tr", {},
                h("td", {}, window.ui.date(operation.date)), h("td", {}, OPERATION_LABELS[operation.kind]),
                h("td", {}, instrumentButton(instrument)),
                amountCell(unitsText(operation.quantity)),
                h("td", { class: "num" }, priceText(operation.unit_price)),
                amountCell(operation.kind === "statement" ? "" : money(operation.fees)),
                amountCell(operation.cost === null ? "" : money(operation.cost)),
                h("td", {}, operation.note ?? ""),
                h("td", { class: "actions" }, h("span", { class: "row-actions" },
                    iconButton("pencil", window.t("Modifier : {label}", { label }), () => openTrade(operation.kind, operation)),
                    iconButton("trash-2", window.t("Supprimer : {label}", { label }), () => removeRow(
                        window.t("Supprimer ce mouvement ? {label}, le {date}.", { label, date: window.ui.date(operation.date) }),
                        () => window.api.deletePortfolioOperation(operation.id)), "danger"))));
        });
        return [h("div", { class: "card flush" }, operations.length
            ? table([[window.t("Date")], [window.t("Mouvement")], [window.t("Titre")], [window.t("Nombre"), "amount"], [window.t("Cours"), "num"], [window.t("Frais"), "amount"], [window.t("Coût"), "amount"], [window.t("Note")], [""]], rows, window.t("Historique des mouvements"))
            : h("p", { class: "empty" }, window.t("Aucun mouvement.")))];
    }

    // ---- Variations: the journal of value changes, behind the gains rows of the Etats tab ----

    /** Variations view of every account (or of the accounts of a report, opened from Etats). */
    async function buildGainsHome() {
        setHeading(window.t("Variations des titres"), [button(window.t("Placements"), goHome, { icon: "chevron-left" })]);
        const content = await buildGains(true);
        if (state.gains.accountIds) {
            const all = button(window.t("Voir tous les comptes"), () => {
                state.gains.accountIds = null;
                render();
            }, { class: "small" });
            content.unshift(h("p", { class: "hint" }, `${window.t("Limité aux comptes de l'état.")} `, all));
        }
        return content;
    }

    /**
     * Table of the value changes of the period: one line per event (new price, buy, sale,
     * statement), with the old and new price, the change, the effect in euros and the totals.
     * Every figure is computed by the server from the prices: correcting a price corrects it here.
     * @param {boolean} home every account (or those of state.gains.accountIds), else the open account
     */
    async function buildGains(home) {
        const range = gainsRange();
        const accountIds = home ? state.gains.accountIds : [state.accountId];
        // An empty list (a report without any account holding securities) shows nothing, never all.
        const all = accountIds && accountIds.length === 0 ? []
            : await window.api.listPortfolioGains({ accountIds, dateFrom: range.from, dateTo: range.to });
        const securities = new Map(all.map((row) => [String(row.instrument.id), row.instrument]));
        const rows = state.gains.instrumentId && securities.has(state.gains.instrumentId)
            ? all.filter((row) => String(row.instrument.id) === state.gains.instrumentId) : all;
        const lines = rows.map((row) => {
            const fixPrice = () => iconButton("pencil", window.t("Corriger le cours : {name}", { name: row.instrument.name }), async () => {
                if (await leaveEdits()) openInstrument(row.instrument);
            });
            const actions = [];
            if (row.cause === "price") {
                const action = fixPrice();
                if (row.price_source === "trade") {
                    // The price of a buy or a sale of another account is not in the sheet (I-169).
                    action.disabled = true;
                    action.title = window.t("Cours d'un achat ou d'une vente d'un autre compte : il se corrige sur ce mouvement");
                }
                actions.push(action);
            } else {
                actions.push(iconButton("history", window.t("Voir le mouvement : {name}", { name: row.instrument.name }), () => openGainOperation(row)));
                // The line also follows a price entered that day, corrected in the sheet (I-191).
                if (row.entered_price) actions.push(fixPrice());
            }
            const cause = h("td", {}, gainCauseLabel(row));
            if (row.entered_price) {
                cause.title = window.t("Un cours a aussi été enregistré ce jour-là : la ligne réunit le mouvement et ce nouveau cours");
            }
            const effect = amountCell(money(row.effect), Number(row.effect) < 0 ? "negative" : "placements-gain");
            const detail = gainEffectDetail(row);
            if (detail) {
                // Set on hover and not once: the discreet mode must not give the amounts away in a tooltip.
                effect.addEventListener("mouseenter", () => {
                    effect.title = document.documentElement.dataset.privacy === "on" ? "" : detail;
                });
            }
            return h("tr", {},
                h("td", {}, window.ui.date(row.date)),
                h("td", {}, instrumentButton(row.instrument)),
                home ? h("td", {}, row.account_name) : null,
                cause,
                h("td", { class: "num" }, datedPrice(row.previous_price, row.previous_price_date)),
                h("td", { class: "num" }, datedPrice(row.price, row.price_date)),
                rateCell(row.change_pct, window.t("Pas de cours précédent")),
                h("td", {}, row.unusual ? h("span", { class: "pill warn", title: window.t("Le cours a varié de plus de 20 % : vérifiez-le") }, window.t("À vérifier")) : null),
                effect,
                h("td", { class: "actions" }, h("span", { class: "row-actions" }, ...actions)));
        });
        const plus = rows.reduce((sum, row) => sum + Math.max(Number(row.effect), 0), 0);
        const minus = rows.reduce((sum, row) => sum + Math.min(Number(row.effect), 0), 0);
        const span = home ? 8 : 7;
        const foot = [
            h("tr", { class: "placements-total" }, h("td", { colSpan: span }, window.t("Plus-values")), amountCell(money(plus), plus > 0 ? "placements-gain" : ""), h("td")),
            h("tr", { class: "placements-total" }, h("td", { colSpan: span }, window.t("Moins-values")),
                amountCell(money(minus), minus < 0 ? "negative" : ""), h("td")),
            h("tr", { class: "placements-total" }, h("td", { colSpan: span }, window.t("Solde")),
                amountCell(money(plus + minus), plus + minus < 0 ? "negative" : ""), h("td")),
        ];
        const headers = [[window.t("Date")], [window.t("Titre")], ...(home ? [[window.t("Compte")]] : []), [window.t("Cause")], [window.t("Ancien cours"), "num"], [window.t("Cours"), "num"],
            [window.t("Variation"), "num"], [""], [window.t("Effet"), "amount"], [""]];
        return [
            gainsToolbar([...securities.values()]),
            h("div", { class: "card flush" }, rows.length
                ? table(headers, [...lines, ...foot], window.t("Variations des titres"))
                : h("p", { class: "empty" }, window.t("Aucune variation sur la période."))),
        ];
    }

    /**
     * Cause shown on a line of the Variations view. A buy or a sale whose day also has an entered
     * price reads "Achat + cours": the view has one line per security and day, and without the
     * mention the new price looks missing (I-191).
     * @param {{cause: string, entered_price?: boolean}} row a line of GET /portfolio/gains
     * @returns {string}
     */
    function gainCauseLabel(row) {
        const label = CAUSE_LABELS[row.cause] ?? row.cause;
        return row.entered_price ? window.t("{label} + cours", { label }) : label;
    }

    /**
     * Tooltip of the effect of a buy, a sale or a statement: its parts, as computed by the server
     * (they add up to the effect). Parts at zero are left out; a line with a single part needs
     * no detail, nor does a price alone.
     * @param {object} row a line of GET /portfolio/gains
     * @returns {string} empty when there is nothing to detail
     */
    function gainEffectDetail(row) {
        if (row.cause === "price") return "";
        const traded = { buy: window.t("Parts achetées (écart avec le cours du jour)"), sell: window.t("Parts vendues (écart avec le cours du jour)"),
            statement: window.t("Parts ajoutées ou retirées par le relevé") }[row.cause];
        const parts = [[window.t("Parts déjà détenues"), row.held_effect], [traded, row.trade_effect], [window.t("Frais"), row.fees_effect]]
            .filter(([, value]) => Number(value) !== 0)
            .map(([label, value]) => `${label} : ${Number(value) > 0 ? "+" : ""}${money(value)}`);
        return parts.length > 1 ? parts.join("\n") : "";
    }

    /** Dates of the chosen period: named periods as in the Etats tab, "all", or two dates. */
    function gainsRange() {
        const { period, from, to } = state.gains;
        if (period === "all") return { from: null, to: null };
        if (period === "custom") return { from: from || null, to: to || null };
        return window.periods.range(period) ?? { from: null, to: null };
    }

    /** A price with its date ("108,90 le 31/05/2026"); empty without a price (fonds en euros). */
    function datedPrice(value, day) {
        if (value === null || value === undefined) return "";
        return day ? window.t("{value} le {day}", { value: priceText(value), day: window.ui.date(day) }) : priceText(value);
    }

    /** Toolbar of the Variations view: period, dates of a custom period, security, help. */
    function gainsToolbar(securities) {
        const choices = [...Object.entries(window.periods.LABELS), ["all", window.t("Tout")], ["custom", window.t("Plage personnalisée")]];
        const period = h("select", {
            id: "placements-gains-period",
            onchange: () => {
                state.gains.period = period.value;
                if (period.value === "custom" && !state.gains.from) {
                    const current = window.periods.range("year");
                    state.gains.from = current.from;
                    state.gains.to = current.to;
                }
                render();
            },
        }, ...choices.map(([key, label]) => h("option", { value: key }, label)));
        period.value = state.gains.period;
        const dates = state.gains.period !== "custom" ? [] : ["from", "to"].map((key) => {
            const input = h("input", {
                type: "date", "aria-label": key === "from" ? window.t("Du") : window.t("Au"), value: state.gains[key], max: today(),
                onchange: () => {
                    state.gains[key] = input.value;
                    render();
                },
            });
            return input;
        });
        const sorted = [...securities].sort((a, b) => a.name.localeCompare(b.name));
        const security = h("select", {
            id: "placements-gains-security",
            onchange: () => {
                state.gains.instrumentId = security.value;
                render();
            },
        }, h("option", { value: "" }, window.t("Tous les titres")), ...sorted.map((item) => h("option", { value: String(item.id) }, item.name)));
        security.value = sorted.some((item) => String(item.id) === state.gains.instrumentId) ? state.gains.instrumentId : "";
        const help = h("button", {
            type: "button", class: "help-link", "data-help": "guide-utilisateur#variations",
            title: window.t("Aide"), "aria-label": window.t("Aide sur la vue Variations"),
        }, window.ui.icon("circle-help"));
        return h("div", { class: "card toolbar placements-toolbar" },
            h("label", { for: "placements-gains-period" }, window.t("Période")), period, ...dates,
            h("label", { for: "placements-gains-security" }, window.t("Titre")), security, help,
            h("span", { class: "hint" }, window.t("Gains et pertes de valeur des titres, calculés depuis les cours. Rien n'est saisi.")));
    }

    /** Open the movement behind a line of the journal: its account, view Historique, then its window. */
    async function openGainOperation(row) {
        if (!(await leaveEdits())) return;
        state.accountId = row.account_id;
        state.prices = false;
        state.online = false;
        state.gainsHome = false;
        state.date = today();
        state.view = "historique";
        state.extra = [];
        await render();
        try {
            const operations = await window.api.listPortfolioOperations(row.account_id);
            const operation = operations.find((item) => item.id === row.operation_id);
            if (operation) await openTrade(operation.kind, operation);
        } catch (error) {
            showError(error);
        }
    }

    async function removeRow(message, action) {
        const confirmed = await window.ui.confirm({ title: window.t("Supprimer"), message, confirmLabel: window.t("Supprimer"), danger: true });
        if (!confirmed) return;
        try {
            await action();
            window.showToast(window.t("Supprimé"));
            document.dispatchEvent(new CustomEvent("transactions:changed"));
        } catch (error) {
            showError(error);
        }
        await render();
    }

    // ---- Windows ----

    /**
     * Show the entry window.
     * @param {{title: string, fields: Node[], submitLabel?: string, onSubmit?: function(): Promise<any>, extra?: Node}} options
     *     onSubmit throws to keep the window open with the message shown in it
     */
    function openWindow(options) {
        const dialog = document.getElementById("placements-dialog");
        const error = h("div", { class: "notice err", role: "alert", hidden: true });
        const form = h("form", {
            onsubmit: async (event) => {
                event.preventDefault();
                const submit = form.querySelector("button[type=submit]");
                await window.ui.busy(submit, async () => {
                    try {
                        error.hidden = true;
                        await options.onSubmit();
                        dialog.close();
                        await render();
                    } catch (failure) {
                        error.textContent = failure.message;
                        error.hidden = false;
                    }
                });
            },
        },
        h("h2", { id: "placements-dialog-title" }, options.title),
        h("div", { class: "form-grid" }, ...options.fields.filter(Boolean)),
        options.extra ?? null, error,
        h("div", { class: "dialog-actions" },
            button(window.t("Annuler"), () => dialog.close()),
            h("button", { type: "submit", class: "primary" }, options.submitLabel ?? window.t("Enregistrer"))));
        dialog.replaceChildren(form);
        if (dialog.open) dialog.close();
        dialog.showModal();
    }

    let fieldSeq = 0;

    function field(label, input, wide = false) {
        input.id = input.id || `placements-field-${++fieldSeq}`;
        return h("div", { class: wide ? "field span-2" : "field" }, h("label", { for: input.id }, label), input);
    }

    function numberInput(value = "", required = true) {
        return h("input", { type: "text", inputMode: "decimal", value, required, autocomplete: "off" });
    }

    /** Text of a number input, or an error naming the field. Empty gives fallback when there is one. */
    function readNumber(input, label, fallback) {
        if (input.value.trim() === "" && fallback !== undefined) return fallback;
        const text = decimalText(input.value);
        if (text === null) {
            input.focus();
            throw new Error(window.t("{label} : écrivez un nombre positif, par exemple 12,50.", { label }));
        }
        return text;
    }

    function kindSelect(value = "action") {
        return h("select", {}, ...Object.entries(KIND_LABELS).map(([key, label]) => h("option", { value: key, selected: key === value }, label)));
    }

    /**
     * Name field of a new security that looks it up on Yahoo as the user types (name, symbol or
     * ISIN), as the Bourse tab does. Picking a result fills the name and the nature, the ISIN (typed,
     * or found on Euronext for a Euronext place: Yahoo never gives it), and the place when its price is in euros. Typing
     * freely stays possible: nothing is required from the lookup, and its errors stay quiet.
     * Only the typed text leaves the machine.
     * @param {function({symbol: (string|null), isin: (string|null)}): boolean} [onKnown] called with what a pick
     *     brings; returns true when that security is already in the base and was chosen instead
     * @returns {{node: HTMLElement, symbol: function(): (string|null), price: function(): (number|null)}}
     *     price: the online price in euros of the picked place, null without one (I-180)
     */
    function securityLookup(name, kind, isin, onKnown = () => false) {
        const list = h("ul", { class: "market-suggestions placements-lookup-list", role: "listbox", "aria-label": window.t("Titres trouvés"), hidden: true });
        const note = h("p", { class: "hint placements-lookup-note", "aria-live": "polite" });
        let picked = null;
        let pickedPrice = null;
        let timer = null;
        let seq = 0;
        const hide = () => { list.hidden = true; list.replaceChildren(); };

        async function pick(result, query) {
            hide();
            name.value = result.name;
            if (KIND_OF_QUOTE_TYPE[result.quote_type]) kind.value = KIND_OF_QUOTE_TYPE[result.quote_type];
            const typed = ISIN_PATTERN.test(query.toUpperCase()) ? query.toUpperCase() : null;
            // A security already in the base is chosen, not created twice (the server would refuse its ISIN).
            if (onKnown({ symbol: result.symbol, isin: typed })) return;
            if (typed && !isin.value.trim()) isin.value = typed;
            else fillIsin(isin, result.symbol).then((filled) => { if (filled) onKnown({ symbol: null, isin: isin.value }); });
            picked = null;
            pickedPrice = null;
            note.textContent = window.t("{symbol} ({exchange}) : lecture du cours...", { symbol: result.symbol, exchange: result.exchange ?? window.t("place inconnue") });
            const mine = ++seq;
            try {
                const chart = await window.api.getMarketChart(result.symbol, "1M");
                if (mine !== seq) return;
                const euro = await euroPrice(chart).catch(() => null);
                if (mine !== seq) return;
                if (euro) {
                    picked = result.symbol;
                    pickedPrice = euro.price;
                    note.textContent = window.t("Cours en ligne : {symbol} ({exchange}), {text}.", { symbol: result.symbol, exchange: result.exchange ?? window.t("place inconnue"), text: euro.text });
                } else {
                    note.textContent = window.t("{symbol} est coté en {currency}, sans taux de change trouvé : cours à saisir à la main, ou choisissez une place en euros dans la fiche du titre.", { symbol: result.symbol, currency: chart.currency ?? window.t("monnaie inconnue") });
                }
            } catch {
                if (mine === seq) note.textContent = window.t("Cours en ligne indisponible : vous pourrez choisir la place dans la fiche du titre.");
            }
        }

        function show(results, query) {
            if (!results.length) {
                list.replaceChildren(h("li", { class: "market-sub" }, window.t("Rien trouvé : gardez votre saisie.")));
                list.hidden = false;
                return;
            }
            list.replaceChildren(...results.map((result) => {
                const option = h("li", { role: "option", tabIndex: 0 }, h("div", {}, result.name),
                    h("div", { class: "market-sub" }, [result.symbol, result.exchange, result.quote_type].filter(Boolean).join(" · ")));
                // mousedown would blur the field and close the list before the click.
                option.addEventListener("mousedown", (event) => event.preventDefault());
                option.addEventListener("click", () => pick(result, query));
                option.addEventListener("keydown", (event) => {
                    if (event.key === "Enter") {
                        event.preventDefault();
                        pick(result, query);
                    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                        event.preventDefault();
                        (event.key === "ArrowDown" ? option.nextElementSibling : option.previousElementSibling ?? name)?.focus();
                    } else if (event.key === "Escape") {
                        event.preventDefault();
                        name.focus();
                        hide();
                    }
                });
                return option;
            }));
            list.hidden = false;
        }

        name.placeholder = window.t("Nom, symbole ou ISIN : la recherche propose des titres");
        name.autocomplete = "off";
        name.addEventListener("input", () => {
            clearTimeout(timer);
            picked = null;
            pickedPrice = null;
            note.textContent = "";
            const query = name.value.trim();
            const mine = ++seq;
            if (query.length < LOOKUP_MIN_CHARS) {
                hide();
                return;
            }
            timer = setTimeout(async () => {
                try {
                    const results = await window.api.searchMarket(query);
                    if (mine === seq) show(results, query);
                } catch {
                    // Offline or Yahoo down: the entry by hand goes on, without a message at each key.
                    if (mine === seq) hide();
                }
            }, LOOKUP_DELAY_MS);
        });
        name.addEventListener("keydown", (event) => {
            if (event.key === "ArrowDown" && !list.hidden) {
                event.preventDefault();
                list.querySelector("li[role=option]")?.focus();
            } else if (event.key === "Escape" && !list.hidden) {
                event.preventDefault();
                hide();
            }
        });
        name.addEventListener("blur", () => setTimeout(() => {
            if (!list.contains(document.activeElement)) hide();
        }, 150));
        const node = h("div", { class: "field span-2 placements-lookup" },
            h("label", { for: name.id || (name.id = `placements-field-${++fieldSeq}`) }, window.t("Nom du titre")), name, list, note);
        return { node, symbol: () => picked, price: () => pickedPrice };
    }

    /**
     * Fill an empty ISIN field from Euronext (Yahoo never gives an ISIN). Quiet: nothing found,
     * offline or a field typed in meanwhile leaves the field as it is.
     * @returns {Promise<boolean>} whether the field was filled
     */
    async function fillIsin(input, symbol) {
        if (!symbol || input.value.trim()) return false;
        try {
            const { isin } = await window.api.findIsin(symbol);
            if (!isin || input.value.trim()) return false;
            input.value = isin;
            return true;
        } catch {
            return false;
        }
    }

    /** Select of the instruments of a list, with "Nouveau titre" when wanted, and the fields of a new one. */
    function instrumentChooser(instruments, selectedId, allowNew) {
        const select = h("select", {}, ...instruments.map((instrument) => h("option", {
            value: String(instrument.id), selected: instrument.id === selectedId,
        }, instrument.name)), allowNew ? h("option", { value: "new", selected: instruments.length === 0 }, window.t("Nouveau titre...")) : null);
        const name = h("input", { type: "text", maxLength: 200 });
        const isin = h("input", { type: "text", maxLength: 30, placeholder: "FR0000120073", autocomplete: "off" });
        const kind = kindSelect();
        const lookup = securityLookup(name, kind, isin, known);
        const added = [lookup.node, field(window.t("Nature"), kind), field(window.t("Code ISIN (facultatif)"), isin)];
        const sync = () => {
            const isNew = select.value === "new";
            for (const node of added) node.hidden = !isNew;
            name.required = isNew;
        };
        /** A pick of a security already in this list (same place or same ISIN) selects it. */
        function known({ symbol, isin: code }) {
            const match = instruments.find((instrument) => (symbol && instrument.symbol === symbol) || (code && instrument.isin === code));
            if (!match || select.value !== "new") return false;
            select.value = String(match.id);
            sync();
            window.showToast(window.t("Déjà dans vos titres : {name} est choisi", { name: match.name }));
            return true;
        }
        select.addEventListener("change", sync);
        sync();
        let created = null;
        return {
            select,
            fields: [field(window.t("Titre"), select, true), ...added],
            /** Online price in euros read for a new security, null for one chosen from the list. */
            onlinePrice: () => (select.value === "new" ? lookup.price() : null),
            /** The chosen instrument; a new one is created once, even if the rest of the entry is then refused. */
            async resolve() {
                if (select.value !== "new") return instruments.find((instrument) => String(instrument.id) === select.value);
                const body = { name: name.value, isin: isin.value || null, kind: kind.value, symbol: lookup.symbol() };
                created = created ? await window.api.updateInstrument(created.id, body) : await window.api.createInstrument(body);
                return created;
            },
        };
    }

    async function openAddInstrument() {
        const held = new Set([...state.portfolio.lines.map((line) => line.instrument), ...state.extra].map((instrument) => instrument.id));
        const chooser = instrumentChooser(state.instruments.filter((instrument) => !held.has(instrument.id)), null, true);
        openWindow({
            title: window.t("Ajouter un titre au relevé"),
            fields: chooser.fields,
            submitLabel: window.t("Ajouter"),
            onSubmit: async () => {
                const instrument = await chooser.resolve();
                // What is already typed on the statement survives the redraw.
                state.draft = new Map([...box().querySelectorAll("[data-changed='true']")].map((input) => [input.dataset.key, input.value]));
                // I-180: the price read online is today's, so it fills the line of a statement of
                // today only, as a typed value still to be saved with "Enregistrer le relevé".
                const online = chooser.onlinePrice();
                if (online !== null && state.date === today() && instrument.kind !== "fonds_euros") {
                    state.draft.set(`${instrument.id}:price`, priceText(online));
                }
                state.extra.push(instrument);
            },
            extra: h("p", { class: "hint" }, window.t("Indiquez ensuite son nombre, son cours et son coût dans le relevé. Le cours lu en ligne est prérempli si le relevé est daté du jour. Pour un achat payé avec les espèces du compte, utilisez plutôt Achat.")),
        });
    }

    /**
     * Window of a buy, a sale or a statement line: a new one (buy, sell) or an existing one.
     * @param {"buy"|"sell"|"statement"} kind
     * @param {object} [operation] the operation to correct
     */
    async function openTrade(kind, operation) {
        if (!(await leaveEdits())) return;
        const isStatement = kind === "statement";
        const choices = kind === "sell" && !operation ? state.portfolio.lines.map((line) => line.instrument) : state.instruments;
        if (kind === "sell" && choices.length === 0) {
            window.showToast(window.t("Aucun titre à vendre à cette date"), true);
            return;
        }
        const chooser = instrumentChooser(choices, operation?.instrument_id ?? null, kind === "buy" && !operation);
        const date = h("input", { type: "date", required: true, value: operation?.date ?? state.date });
        const quantity = numberInput(frenchText(operation?.quantity));
        const price = numberInput(priceText(operation?.unit_price));
        const fees = numberInput(operation ? priceText(operation.fees) : "", false);
        const cost = numberInput(operation?.cost ? priceText(operation.cost) : "", false);
        const note = h("input", { type: "text", maxLength: 500, value: operation?.note ?? "" });
        const effect = h("p", { class: "hint placements-effect", "aria-live": "polite" });
        /** The security chosen is quoted in % of its nominal (a new one never is yet). */
        const percentQuoted = () => Boolean(state.instruments.find((item) => String(item.id) === chooser.select.value)?.quoted_in_percent);
        const percentHint = h("p", { class: "hint placements-percent" },
            window.t("Titre coté en % du nominal : tapez le cours en pourcentage (103,85) ou par unité (1,0385). Le nombre est le nominal détenu."));
        const preview = () => {
            percentHint.hidden = isStatement || !percentQuoted();
            const values = [quantity, price].map((input) => decimalText(input.value));
            const charge = fees.value.trim() === "" ? "0" : decimalText(fees.value);
            if (isStatement || values.includes(null) || charge === null) {
                effect.textContent = "";
                return;
            }
            // Same rule as the server (portfolio_service._per_unit_price): a stored price resent is kept.
            const typed = Number(values[1]);
            const kept = operation && String(operation.instrument_id) === chooser.select.value && typed === Number(operation.unit_price);
            const unit = percentQuoted() && typed >= 10 && !kept ? typed / 100 : typed;
            const gross = Math.round(Number(values[0]) * unit * 100) / 100;
            const move = kind === "buy" ? -gross - Number(charge) : gross - Number(charge);
            const cash = operation ? "" : ` ${window.t("Espèces après : {amount}.", { amount: window.ui.money(Number(state.portfolio.cash) + move) })}`;
            effect.textContent = window.t("Effet sur les espèces : {move}.{cash}", { move: window.ui.money(move), cash });
        };
        for (const input of [quantity, price, fees]) input.addEventListener("input", preview);
        chooser.select.addEventListener("change", preview);
        preview();
        openWindow({
            title: operation ? window.t("Modifier : {label}", { label: OPERATION_LABELS[kind].toLowerCase() }) : kind === "buy" ? window.t("Acheter un titre") : window.t("Vendre un titre"),
            fields: [
                ...chooser.fields, field(window.t("Date"), date), field(window.t("Nombre"), quantity),
                isStatement ? null : field(window.t("Cours"), price), isStatement ? null : field(window.t("Frais"), fees),
                isStatement ? field(window.t("Coût total (facultatif)"), cost) : null, field(window.t("Note"), note, true),
            ],
            extra: h("div", {}, percentHint, effect),
            onSubmit: async () => {
                const body = { date: date.value, kind, quantity: readNumber(quantity, window.t("Nombre")), note: note.value.trim() || null };
                if (isStatement) {
                    body.cost = readNumber(cost, window.t("Coût total"), null);
                } else {
                    body.unit_price = readNumber(price, window.t("Cours"));
                    body.fees = readNumber(fees, window.t("Frais"), "0");
                }
                body.instrument_id = (await chooser.resolve()).id;
                if (operation) await window.api.updatePortfolioOperation(operation.id, body);
                else await window.api.addPortfolioOperation(state.accountId, body);
                window.showToast(window.t("Enregistré"));
            },
        });
    }

    /**
     * Window of an income: an ordinary operation of the account, tied to a security.
     * @param {object} [transaction] the income to correct
     */
    async function openIncome(transaction) {
        if (!(await leaveEdits())) return;
        if (state.instruments.length === 0) {
            window.showToast(window.t("Ajoutez d'abord un titre"), true);
            return;
        }
        let categories;
        try {
            categories = await window.api.listCategories();
        } catch (error) {
            showError(error);
            return;
        }
        const held = state.portfolio.lines[0]?.instrument.id ?? null;
        const chooser = instrumentChooser(state.instruments, transaction?.instrument_id ?? held, false);
        const date = h("input", { type: "date", required: true, value: transaction?.date ?? state.date });
        const amount = numberInput(transaction ? priceText(Math.abs(transaction.amount)) : "");
        const payee = transaction
            ? h("input", { type: "text", required: true, value: transaction.payee })
            : h("select", {}, ...Object.entries(INCOME_LABELS).map(([key, label]) => h("option", { value: key }, label)));
        const ordered = window.ui.orderCategories(categories.filter((category) => !category.is_archived
            && (category.kind === "revenu" || category.id === transaction?.category_id)));
        const guess = transaction ? transaction.category_id
            : ordered.map((item) => item.category ?? item).find((category) => /dividende/i.test(category.name))?.id ?? null;
        const category = h("select", {}, h("option", { value: "" }, window.t("(sans catégorie)")), ...ordered.map((item) => {
            const row = item.category ?? item;
            const parent = categories.find((other) => other.id === row.parent_id);
            return h("option", { value: String(row.id), selected: row.id === guess }, parent ? `${parent.name} : ${row.name}` : row.name);
        }));
        // A neutral movement (capital returned) has no category: giving one would make it an income.
        const neutral = Boolean(transaction?.is_transfer);
        openWindow({
            title: neutral ? window.t("Modifier le mouvement") : transaction ? window.t("Modifier le revenu") : window.t("Noter un revenu"),
            fields: [...chooser.fields, field(window.t("Date"), date), field(window.t("Montant reçu"), amount),
                field(transaction ? window.t("Libellé") : window.t("Sorte"), payee), neutral ? null : field(window.t("Catégorie"), category)],
            extra: h("p", { class: "hint" }, neutral ? window.t("Ce mouvement change les espèces sans compter dans les états.") : window.t("Le montant s'ajoute aux espèces du compte et compte comme un revenu dans les états.")),
            onSubmit: async () => {
                const value = Number(readNumber(amount, window.t("Montant reçu")));
                if (!(value > 0)) throw new Error(window.t("Montant reçu : indiquez un montant supérieur à zéro."));
                const instrument = await chooser.resolve();
                const negative = transaction && transaction.amount < 0;
                const body = {
                    date: date.value, amount: Math.round(value * 100) / 100 * (negative ? -1 : 1),
                    payee: transaction ? payee.value : `${payee.value} ${instrument.name}`,
                    memo: transaction?.memo ?? null, category_id: neutral ? transaction.category_id : category.value ? Number(category.value) : null, instrument_id: instrument.id,
                };
                if (transaction) await window.api.updateTransaction(transaction.id, body);
                else await window.api.createTransaction({ ...body, account_id: state.accountId });
                document.dispatchEvent(new CustomEvent("transactions:changed"));
                window.showToast(window.t("Enregistré"));
            },
        });
    }

    const ISIN_TEXT = /^[A-Z]{2}[A-Z0-9]{9}[0-9]$/;

    /**
     * Day of a Yahoo chart's price, as an ISO date (UTC, never after today): the time of the
     * last trade when Yahoo gives it, else the last point of the curve, as the server does.
     * @returns {string|null}
     */
    function chartDay(chart) {
        const stamp = chart.market_time ?? chart.points.at(-1)?.t;
        if (stamp === undefined || stamp === null) return null;
        const day = new Date(stamp * 1000).toISOString().slice(0, 10);
        return day > today() ? today() : day;
    }

    /**
     * Price of a chart in euros. A price in another currency (an American share in dollars) is
     * converted at the last rate Yahoo knows: approximate, which the note says.
     * @param {object} chart answer of getMarketChart
     * @returns {Promise<{price: number, converted: boolean, text: string}>} text: "364,10 EUR"
     *   or "400 USD x 0,9142 = 365,68 EUR (taux approximatif)"; rejects when no rate is found.
     */
    async function euroPrice(chart) {
        if (chart.currency === "EUR") return { price: chart.price, converted: false, text: `${frenchText(chart.price)} EUR` };
        const { rate } = await window.api.getEurRate(chart.currency ?? "");
        const price = Math.round(chart.price * rate * 10000) / 10000;
        return { price, converted: true,
            text: `${frenchText(chart.price)} ${chart.currency} x ${frenchText(rate)} = ${frenchText(price)} EUR (taux approximatif)` };
    }

    /**
     * Exchanges of the euro area as Yahoo names them (exchDisp). Only a hint to sort and mark
     * results: the currency is still checked on the price ("Choisir") before a place is kept.
     */
    const EURO_EXCHANGES = new Set(["paris", "xetra", "frankfurt", "amsterdam", "brussels", "milan", "madrid",
        "lisbon", "dublin", "vienna", "helsinki", "stuttgart", "munich", "berlin", "hamburg", "hanover",
        "dusseldorf stock exchange", "athens", "tallinn", "riga", "vilnius", "euronext"]);

    /** Whether a search result is on a euro-area exchange (by its displayed exchange name). */
    function euroPlace(result) {
        return EURO_EXCHANGES.has(String(result.exchange ?? "").toLowerCase());
    }

    /** Search results with the euro-area places first, the rest in Yahoo's order. */
    function euroFirst(found) {
        return [...found.filter(euroPlace), ...found.filter((result) => !euroPlace(result))];
    }

    /**
     * Place of quotation of a security: search Yahoo by ISIN (or by a text the user types),
     * check the price and currency of a result, keep its symbol. Only that text leaves the machine.
     *
     * Yahoo answers an ISIN with the main place only (Tesla: NASDAQ, in dollars), while a search
     * by name also gives the euro places (Xetra): an ISIN search is therefore followed by a
     * search with the name of the security, and the ISIN fills an empty ISIN field (I-166).
     * A checked price in euros can be kept as the price of its day ("Garder ce cours", I-165).
     * @param {object} instrument
     * @param {{name: HTMLInputElement, isin: HTMLInputElement, onPriceKept: function(): Promise<void>}} fields
     * @returns {{node: HTMLElement, symbol: function(): (string|null), input: HTMLInputElement}}
     */
    function placeChooser(instrument, { name, isin, onPriceKept }) {
        const symbol = h("input", { type: "text", maxLength: 40, value: instrument.symbol ?? "", autocomplete: "off",
            id: "placements-symbol", placeholder: window.t("aucun") });
        const query = h("input", { type: "search", maxLength: 60, value: instrument.isin ?? "", autocomplete: "off",
            id: "placements-place-query", "aria-label": window.t("Code ISIN ou texte à chercher") });
        const results = h("div", { class: "placements-places", "aria-live": "polite" });

        /** Save the price read for a result on its own day, as an online price. */
        async function keep(chart, day, row) {
            const note = row.querySelector(".placements-place-note");
            try {
                await window.api.setDatedPrices([{ instrument_id: instrument.id, date: day, price: String(chart.price) }], "yahoo");
                note.textContent = window.t("Cours du {day} enregistré.", { day: window.ui.date(day) });
                row.querySelector(".placements-keep")?.remove();
                await onPriceKept();
            } catch (error) {
                note.textContent = error.message;
                note.className = "placements-place-note err";
            }
        }

        /**
         * Check one result: price, currency and day of its last quote, before keeping it. A price
         * in another currency is shown converted to euros at the day's rate (approximate).
         */
        async function check(result, row) {
            const note = row.querySelector(".placements-place-note");
            row.querySelector(".placements-keep")?.remove();
            note.textContent = window.t("Lecture du cours...");
            try {
                const chart = await window.api.getMarketChart(result.symbol, "1M");
                const day = chartDay(chart);
                const shown = day ? window.ui.date(day) : window.t("date inconnue");
                let euro;
                try {
                    euro = await euroPrice(chart);
                } catch {
                    note.textContent = window.t("{price} {currency} au {shown} : taux de change introuvable, refusé.", { price: frenchText(chart.price), currency: chart.currency ?? "", shown });
                    note.className = "placements-place-note err";
                    return;
                }
                note.textContent = window.t("{text} au {shown}", { text: euro.text, shown });
                note.className = "placements-place-note";
                symbol.value = result.symbol;
                symbol.dispatchEvent(new Event("input"));
                if (day && euro.price > 0) {
                    row.append(button(window.t("Garder ce cours"), () => keep({ ...chart, price: euro.price }, day, row), { class: "small placements-keep" }));
                }
            } catch (error) {
                note.textContent = error.message;
                note.className = "placements-place-note err";
            }
        }

        function resultRow(result) {
            const euro = euroPlace(result);
            const row = h("div", { class: `placements-place${euro ? " placements-place-euro" : ""}` },
                h("span", {}, h("strong", {}, result.symbol), ` ${result.name} (${result.exchange ?? window.t("place inconnue")})`,
                    euro ? h("span", { class: "placements-place-tag" }, window.t("en euros en principe")) : ""),
                h("span", { class: "placements-place-note" }));
            row.prepend(button(window.t("Choisir"), () => check(result, row), { class: "small" }));
            return row;
        }

        const search = button(window.t("Chercher"), (event) => window.ui.busy(event.currentTarget, async () => {
            const text = query.value.trim();
            if (!text) return;
            try {
                const found = await window.api.searchMarket(text);
                const byIsin = ISIN_TEXT.test(text.toUpperCase());
                if (byIsin && !isin.value.trim()) isin.value = text.toUpperCase();
                const title = name.value.trim();
                let byName = [];
                if (byIsin && title) {
                    const seen = new Set(found.map((result) => result.symbol));
                    byName = (await window.api.searchMarket(title).catch(() => [])).filter((result) => !seen.has(result.symbol));
                }
                const rows = [...euroFirst(found).map(resultRow)];
                if (byName.length) rows.push(h("p", { class: "hint" }, window.t("Par le nom « {title} » (d'autres places, souvent en euros) :", { title })), ...euroFirst(byName).map(resultRow));
                if (rows.length && ![...found, ...byName].some(euroPlace)) {
                    rows.push(h("p", { class: "hint" }, window.t("Aucune place en euros dans ces réponses (Yahoo en donne sept au plus) : une place en dollars sera convertie au taux du jour. Pour un cours direct en euros, essayez le nom complet (« Tesla Inc ») ou le symbole allemand (« TL0 »).")));
                }
                results.replaceChildren(...(rows.length ? rows : [h("p", { class: "hint" }, window.t("Rien trouvé : gardez la saisie à la main."))]));
            } catch (error) {
                results.replaceChildren(h("p", { class: "notice err" }, error.message));
            }
        }), { class: "small" });
        const node = h("div", { class: "placements-place-chooser" },
            h("h3", {}, window.t("Place de cotation")),
            h("p", { class: "hint" }, window.t("Pour lire le cours en ligne. Un ISIN désigne le titre, pas la place : préférez une place en euros ; un cours en dollars est converti au taux du jour, approximatif. Seul le texte cherché part sur internet.")),
            h("div", { class: "toolbar" }, query, search),
            results,
            h("div", { class: "field" }, h("label", { for: "placements-symbol" }, window.t("Symbole retenu (vide : saisie à la main)")), symbol));
        return { node, symbol: () => symbol.value.trim() || null, input: symbol };
    }

    const PRICE_SOURCES = { manual: window.t("Saisi"), yahoo: window.t("En ligne"), money: "Money" };

    /**
     * "Ajouter à Bourse" button of a security sheet (I-171): follows the chosen symbol in the
     * Bourse tab, greyed when it is already followed or when there is no symbol. The list is
     * read without quotes, so opening the sheet does not reach Yahoo.
     * @param {HTMLInputElement} symbolInput
     * @param {HTMLInputElement} nameInput
     */
    function watchButton(symbolInput, nameInput) {
        let followed = new Set();
        const node = button(window.t("Ajouter à Bourse"), async () => {
            const symbol = symbolInput.value.trim().toUpperCase();
            if (!symbol) return;
            node.disabled = true;
            try {
                await window.api.addWatchlistItem({ symbol, name: nameInput.value.trim() || symbol, quote_type: null, exchange: null });
                followed.add(symbol);
                window.showToast(window.t("{symbol} ajouté à la liste de l'onglet Bourse", { symbol }));
            } catch (error) {
                window.showToast(error.status === 409 ? window.t("Déjà dans la liste de l'onglet Bourse") : error.message, true);
            }
            sync();
        }, { class: "small", icon: "plus" });
        function sync() {
            const symbol = symbolInput.value.trim().toUpperCase();
            node.disabled = !symbol || followed.has(symbol);
            node.title = !symbol ? window.t("Choisissez d'abord une place de cotation") : followed.has(symbol) ? window.t("Déjà suivi dans l'onglet Bourse") : window.t("Suivre {symbol} dans l'onglet Bourse", { symbol });
        }
        symbolInput.addEventListener("input", sync);
        sync();
        window.api.listWatchlist({ quotes: false })
            .then((items) => { followed = new Set(items.map((item) => item.symbol)); sync(); })
            .catch(() => {});
        return node;
    }

    /**
     * Window of one security: its fields, its recorded prices, and its deletion when nothing uses it.
     * @param {object} instrument
     * @param {function(): void} [onPricesChanged] called once the window closes, if a price was
     *     deleted or kept or the security saved meanwhile (the Etats tab regenerates its table)
     */
    async function openInstrument(instrument, onPricesChanged) {
        let prices;
        try {
            prices = await window.api.listInstrumentPrices(instrument.id);
        } catch (error) {
            showError(error);
            return;
        }
        const name = h("input", { type: "text", required: true, maxLength: 200, value: instrument.name });
        const isin = h("input", { type: "text", maxLength: 30, value: instrument.isin ?? "", autocomplete: "off" });
        const kind = kindSelect(instrument.kind);
        const percent = h("input", { type: "checkbox", checked: Boolean(instrument.quoted_in_percent) });
        const pricesBox = h("div");
        const place = placeChooser(instrument, { name, isin, onPriceKept: async () => {
            pricesChanged = true;
            pricesBox.replaceChildren(pricesTable(await window.api.listInstrumentPrices(instrument.id)));
            await render();
        } });
        const isinNote = h("p", { class: "hint placements-lookup-note", "aria-live": "polite" });
        fillIsin(isin, instrument.symbol).then((filled) => {
            if (filled) isinNote.textContent = window.t("ISIN trouvé sur Euronext d'après la place : enregistrez pour le garder.");
        });
        const dialog = document.getElementById("placements-dialog");
        /** Table of the recorded prices, with where each one comes from (I-168). */
        function pricesTable(list) {
            const rows = list.map((price) => {
                const row = h("tr", {}, h("td", {}, window.ui.date(price.date)), h("td", { class: "num" }, priceText(price.price)),
                    h("td", { class: "placements-muted" }, PRICE_SOURCES[price.source] ?? price.source),
                    h("td", { class: "actions" }, iconButton("trash-2", window.t("Supprimer le cours du {date}", { date: window.ui.date(price.date) }), async () => {
                        try {
                            await window.api.deleteInstrumentPrice(instrument.id, price.date);
                            row.remove();
                            pricesChanged = true;
                            await render();
                        } catch (error) {
                            showError(error);
                        }
                    }, "danger")));
                return row;
            });
            return list.length ? table([[window.t("Date")], [window.t("Cours"), "num"], [window.t("Source")], [""]], rows, window.t("Cours enregistrés"))
                : h("p", { class: "hint" }, window.t("Aucun cours saisi. Le cours d'un achat ou d'une vente compte aussi, à sa date."));
        }
        let pricesChanged = false;
        pricesBox.append(pricesTable(prices));
        const extra = h("div", { class: "placements-prices" },
            place.node,
            h("div", { class: "toolbar" }, watchButton(place.input, name)),
            h("h3", {}, window.t("Cours enregistrés")),
            pricesBox,
            button(window.t("Supprimer ce titre"), async () => {
                dialog.close();
                await removeRow(window.t("Supprimer {name} et ses cours ? Refusé tant qu'un mouvement ou un revenu l'utilise.", { name: instrument.name }),
                    async () => {
                        await window.api.deleteInstrument(instrument.id);
                        state.extra = state.extra.filter((item) => item.id !== instrument.id);
                    });
            }, { class: "small danger", icon: "trash-2" }));
        openWindow({
            title: instrument.name,
            fields: [field(window.t("Nom"), name, true), field(window.t("Nature"), kind), field(window.t("Code ISIN"), isin), isinNote,
                h("div", { class: "field field-check span-2" }, h("label", {}, percent, ` ${window.t("Coté en % du nominal (obligation) : un cours lu en ligne de 103,85 devient 1,0385")}`))],
            extra,
            onSubmit: async () => {
                const updated = await window.api.updateInstrument(instrument.id, {
                    name: name.value, isin: isin.value || null, kind: kind.value, symbol: place.symbol(),
                    quoted_in_percent: percent.checked,
                });
                pricesChanged = true;
                state.extra = state.extra.map((item) => (item.id === updated.id ? updated : item));
            },
        });
        if (onPricesChanged) {
            dialog.addEventListener("close", () => {
                if (pricesChanged) onPricesChanged();
            }, { once: true });
        }
    }

    /** Show the statement of an account (used by the Comptes tab), unless unsaved changes are kept. */
    window.openPlacementsAccount = async function openPlacementsAccount(accountId) {
        if (!(await leaveEdits())) return;
        window.activateTab("tab-placements", { notify: false });
        await openAccount(accountId);
    };

    /**
     * Show the journal of value changes (used by the Etats tab): one account opens its own screen,
     * several or none (null: all) the view of every account. The period becomes a custom one.
     * @param {{accountIds?: number[]|null, dateFrom?: string|null, dateTo?: string|null}} scope
     */
    window.openPlacementsGains = async function openPlacementsGains({ accountIds = null, dateFrom = null, dateTo = null } = {}) {
        if (!(await leaveEdits())) return;
        window.activateTab("tab-placements", { notify: false });
        state.gains = { ...state.gains, period: "custom", from: dateFrom ?? "", to: dateTo ?? "", instrumentId: "" };
        state.prices = false;
        state.online = false;
        state.securities = false;
        state.extra = [];
        if (accountIds && accountIds.length === 1) {
            state.accountId = accountIds[0];
            state.gainsHome = false;
            state.view = "variations";
            state.date = today();
        } else {
            state.accountId = null;
            state.gainsHome = true;
            state.gains.accountIds = accountIds;
        }
        await render();
    };

    /**
     * Open the sheet of a security from another tab (its prices are corrected or deleted there).
     * @param {number} instrumentId
     * @param {function(): void} [onPricesChanged] see openInstrument
     */
    window.openPlacementsInstrument = async function openPlacementsInstrument(instrumentId, onPricesChanged) {
        try {
            const instrument = (await window.api.listInstruments()).find((item) => item.id === instrumentId);
            if (instrument) await openInstrument(instrument, onPricesChanged);
            else window.showToast(window.t("Titre introuvable"), true);
        } catch (error) {
            showError(error);
        }
    };

    document.addEventListener("DOMContentLoaded", () => {
        if (!box()) return;
        // Unsaved changes stay on screen when the user comes back to the tab.
        window.onTabShown("tab-placements", () => {
            if (!isDirty()) render();
        });
        window.unsaved.watch("placements", isDirty);
    });
})();

/**
 * "Beneficiaires" section of the Regles tab: payee groups, rule creation from a group,
 * rename / merge of several payee names into one (GET /payees, POST /payees/rename-preview, /payees/rename).
 * Loaded after rules.js (uses window.openRuleEditor). All data is inserted with
 * textContent / createElement only (no HTML string building).
 */
(function () {
    "use strict";

    const SEARCH_DELAY_MS = 250;
    const RULE_LOOKUP_LIMIT = 50;
    const LIST_LIMIT = 1000; // keep in sync with the default of api.listPayees

    const state = {
        items: [],
        selected: new Set(), // payee names, in the order they were ticked
        autoName: true, // the merge name still follows the first selected payee
        loadToken: 0,
        busy: false,
    };
    let searchTimer = null;

    const byId = (id) => document.getElementById(id);

    /**
     * Create an element with an optional class and text content.
     * @param {string} tag
     * @param {string} [className]
     * @param {string|number} [text] set as textContent
     * @returns {HTMLElement}
     */
    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined && text !== null) node.textContent = text;
        return node;
    }

    /**
     * Create a table cell holding text.
     * @param {string} text
     * @param {string} [className]
     * @returns {HTMLTableCellElement}
     */
    function cell(text, className) {
        return el("td", className, text);
    }

    /**
     * Show a toast.
     * @param {string} message
     * @param {boolean} [isError]
     */
    function notify(message, isError = false) {
        window.showToast(message, isError);
    }

    /**
     * Format an amount with 2 decimals.
     * @param {number} value
     * @returns {string}
     */
    function formatMoney(value) {
        return window.ui.amount(Number(value));
    }

    /**
     * Enable the Renommer button only when payees are ticked and no action is running.
     */
    function updateMergeControls() {
        byId("payees-merge-button").disabled = state.busy || state.selected.size === 0;
    }

    /**
     * Prefill the target name with the first ticked payee, until the user types a name.
     */
    function syncMergeName() {
        if (!state.autoName) return;
        const first = state.selected.values().next();
        byId("payees-merge-name").value = first.done ? "" : first.value;
    }

    /**
     * Tick or untick a payee.
     * @param {string} name
     * @param {boolean} checked
     */
    function onSelectionChange(name, checked) {
        if (checked) {
            state.selected.add(name);
        } else {
            state.selected.delete(name);
        }
        syncMergeName();
        updateMergeControls();
    }

    /**
     * Open the rule editor for a payee: draft built from one of its transactions
     * (GET /rules/draft-from-transaction/{id}) or, when none is found, a "payee contains" draft.
     * @param {string} payee
     * @returns {Promise<void>}
     */
    async function createRuleForPayee(payee) {
        let draft = null;
        const found = await window.api.searchTransactions({ text: payee }, { limit: RULE_LOOKUP_LIMIT });
        const match = found.items.find((item) => item.payee === payee);
        if (match) {
            draft = await window.api.getRuleDraft(match.id);
        }
        if (!draft) {
            draft = { field: "payee", match_type: "contient", pattern: payee.toUpperCase() };
        }
        await window.openRuleEditor(draft);
    }

    /**
     * Run an action once at a time, disabling the controls and toasting errors.
     * @param {function(): Promise<void>} action
     * @returns {Promise<void>}
     */
    async function guarded(action) {
        if (state.busy) return;
        state.busy = true;
        updateMergeControls();
        try {
            await action();
        } catch (error) {
            notify(error.message, true);
        } finally {
            state.busy = false;
            updateMergeControls();
        }
    }

    /**
     * Draw the payee table, the empty message and the truncation hint.
     */
    function render() {
        const tbody = byId("payees-tbody");
        tbody.replaceChildren();
        byId("payees-empty").hidden = state.items.length > 0;
        byId("payees-table").hidden = state.items.length === 0;
        const hint = byId("payees-limit-hint");
        const truncated = state.items.length >= LIST_LIMIT;
        hint.hidden = !truncated;
        hint.textContent = truncated
            ? window.t("Liste limitée aux {LIST_LIMIT} premiers libellés, affinez la recherche.", { LIST_LIMIT })
            : "";
        for (const item of state.items) {
            const row = el("tr");

            const checkCell = el("td");
            const checkbox = el("input");
            checkbox.type = "checkbox";
            checkbox.checked = state.selected.has(item.payee);
            checkbox.setAttribute("aria-label", window.t("Sélectionner ce libellé"));
            checkbox.addEventListener("change", () => onSelectionChange(item.payee, checkbox.checked));
            checkCell.appendChild(checkbox);

            const total = cell(formatMoney(item.total), "num amount");
            total.classList.toggle("negative", item.total < 0);

            const actions = el("td", "actions");
            const ruleButton = el("button", "small", window.t("Créer une règle"));
            ruleButton.type = "button";
            ruleButton.addEventListener("click", () => guarded(() => createRuleForPayee(item.payee)));
            actions.appendChild(ruleButton);

            row.append(
                checkCell,
                cell(item.payee),
                cell(String(item.count), "num"),
                total,
                cell(window.ui.date(item.last_date)),
                cell(String(item.accounts), "num"),
                cell(item.top_category_path ?? ""),
                actions
            );
            tbody.appendChild(row);
        }
    }

    /**
     * Load the payees matching the search field; drop stale responses and forget
     * ticked names that are no longer listed.
     * @returns {Promise<void>}
     */
    async function loadPayees() {
        const token = ++state.loadToken;
        let items;
        try {
            items = await window.api.listPayees(byId("payees-search").value.trim(), LIST_LIMIT);
        } catch (error) {
            if (token === state.loadToken) notify(error.message, true);
            return;
        }
        if (token !== state.loadToken) return;
        state.items = items;
        const present = new Set(items.map((item) => item.payee));
        state.selected = new Set([...state.selected].filter((name) => present.has(name)));
        syncMergeName();
        updateMergeControls();
        render();
    }

    /**
     * Rename the ticked payees to the target name after a confirmation showing
     * the number of transactions, then reload the list and the Transactions table.
     * @returns {Promise<void>}
     */
    async function mergeSelection() {
        const names = [...state.selected];
        const target = byId("payees-merge-name").value.trim();
        if (names.length === 0) return;
        if (!target) {
            notify(window.t("Saisir le nouveau libellé"), true);
            return;
        }
        await guarded(async () => {
            const preview = await window.api.previewPayeeRename(names);
            const confirmed = await window.ui.confirm({
                title: window.t("Renommer en \"{target}\" ?", { target }),
                message: window.t("{count} libellé(s), {transactions} opération(s) concernée(s).", { count: names.length, transactions: preview.transactions }),
                confirmLabel: window.t("Renommer"),
            });
            if (!confirmed) return;
            const result = await window.activity.track(window.api.renamePayees(names, target), window.t("Renommage des libellés..."));
            notify(window.t("{updated} opération(s) renommée(s)", { updated: result.updated }));
            state.selected = new Set();
            state.autoName = true;
            syncMergeName();
            await loadPayees();
            // The Transactions tab does not reload on its own: keep its table in step.
            window.transactionsUi?.refreshTable().catch(() => {});
        });
    }

    /**
     * Wire the section: load each time the Regles page is shown, debounced search, merge button.
     */
    function initPayees() {
        if (!byId("payees-section")) return;
        window.onTabShown("tab-regles", () => loadPayees());

        byId("payees-search").addEventListener("input", () => {
            clearTimeout(searchTimer);
            searchTimer = setTimeout(loadPayees, SEARCH_DELAY_MS);
        });
        byId("payees-merge-name").addEventListener("input", (event) => {
            state.autoName = event.target.value === "";
        });
        byId("payees-merge-button").addEventListener("click", mergeSelection);
        updateMergeControls();
    }

    document.addEventListener("DOMContentLoaded", initPayees);
})();

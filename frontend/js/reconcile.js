/**
 * Bank statement reconciliation panel of the Transactions tab (GET/POST /accounts/{id}/reconcile).
 * Relies on transactions.js (loaded before) for the account select, formatAmount and window.transactionsUi.
 */
(function () {
    const TOLERANCE = 0.005;

    const state = {
        accountId: null,
        reconciledBalance: 0,
        items: [],
        checked: new Set(),
        loadToken: 0,
    };

    const el = (id) => document.getElementById(id);

    /**
     * Round to the cent.
     * @param {number} value
     * @returns {number}
     */
    function round2(value) {
        return Math.round(value * 100) / 100;
    }

    /**
     * Format an amount like the transactions table.
     * @param {number} value
     * @returns {string}
     */
    function format(value) {
        return window.transactionsUi.formatAmount(value);
    }

    /**
     * Today's local date as YYYY-MM-DD (default statement date).
     * @returns {string}
     */
    function todayIso() {
        const now = new Date();
        const month = String(now.getMonth() + 1).padStart(2, "0");
        const day = String(now.getDate()).padStart(2, "0");
        return `${now.getFullYear()}-${month}-${day}`;
    }

    /**
     * Account shown in the Transactions tab, or null in "Tous les comptes" mode (no reconciliation there).
     * @returns {number|null}
     */
    function selectedAccountId() {
        const value = el("transactions-account-select")?.value;
        if (!value || value === "all") {
            return null;
        }
        const id = Number(value);
        return Number.isFinite(id) ? id : null;
    }

    /**
     * Enable the Rapprocher button only when a single account is shown.
     */
    function updateStartButton() {
        const start = el("reconcile-start");
        if (start) {
            start.disabled = selectedAccountId() === null;
        }
    }

    /**
     * Sync the "Tout cocher" header checkbox: checked when every listed item is ticked,
     * indeterminate when only some are, disabled when the list is empty.
     */
    function updateCheckAll() {
        const checkAll = el("reconcile-check-all");
        if (!checkAll) {
            return;
        }
        const total = state.items.length;
        const ticked = state.items.filter((item) => state.checked.has(item.id)).length;
        checkAll.disabled = total === 0;
        checkAll.checked = total > 0 && ticked === total;
        checkAll.indeterminate = ticked > 0 && ticked < total;
    }

    /**
     * Tick or untick every listed operation ("Tout cocher").
     * @param {boolean} checked
     */
    function setAllChecked(checked) {
        state.checked = checked ? new Set(state.items.map((item) => item.id)) : new Set();
        for (const checkbox of el("reconcile-tbody").querySelectorAll('input[type="checkbox"]')) {
            checkbox.checked = checked;
        }
        updateSummary();
    }

    /**
     * Recompute the ticked total and the difference with the statement; enable Terminer
     * only when the difference is within half a cent.
     */
    function updateSummary() {
        updateCheckAll();
        const checkedSum = round2(
            state.items.filter((item) => state.checked.has(item.id)).reduce((sum, item) => sum + item.amount, 0)
        );
        el("reconcile-cleared-total").textContent = format(checkedSum);

        const statementBalance = window.ui.parseAmount(el("reconcile-statement-balance").value);
        const finish = el("reconcile-finish");
        if (statementBalance === null || !el("reconcile-statement-date").value) {
            el("reconcile-difference").textContent = "-";
            finish.disabled = true;
            return;
        }
        const difference = round2(statementBalance - round2(state.reconciledBalance + checkedSum));
        el("reconcile-difference").textContent = format(difference);
        finish.disabled = !(Math.abs(difference) <= TOLERANCE);
    }

    /**
     * Draw the pending operations with their checkbox.
     */
    function renderItems() {
        const tbody = el("reconcile-tbody");
        tbody.replaceChildren();
        for (const item of state.items) {
            const row = document.createElement("tr");

            const checkCell = document.createElement("td");
            const checkbox = document.createElement("input");
            checkbox.type = "checkbox";
            checkbox.checked = state.checked.has(item.id);
            checkbox.setAttribute("aria-label", window.t("Pointer l'opération"));
            checkbox.addEventListener("change", () => {
                if (checkbox.checked) {
                    state.checked.add(item.id);
                } else {
                    state.checked.delete(item.id);
                }
                updateSummary();
            });
            checkCell.appendChild(checkbox);
            row.appendChild(checkCell);

            const dateCell = document.createElement("td");
            dateCell.textContent = window.ui.date(item.date);
            row.appendChild(dateCell);

            const payeeCell = document.createElement("td");
            payeeCell.textContent = item.payee;
            row.appendChild(payeeCell);

            const memoCell = document.createElement("td");
            memoCell.textContent = item.memo ?? "";
            row.appendChild(memoCell);

            const amountCell = document.createElement("td");
            amountCell.className = `amount ${item.amount < 0 ? "negative" : "positive"}`;
            amountCell.textContent = format(item.amount);
            row.appendChild(amountCell);

            tbody.appendChild(row);
        }
    }

    /**
     * Text with the reconciled balance and the previous reconciliation.
     * @param {object} data reconciliation state
     * @returns {string}
     */
    function describeLast(data) {
        const balanceText = window.t("Solde rapproché : {reconciled_balance}", { reconciled_balance: format(data.reconciled_balance) });
        const last = data.last_reconciliation;
        const lastText = last
            ? window.t("Dernier rapprochement : {statement_date} (solde {statement_balance})", { statement_date: window.ui.date(last.statement_date), statement_balance: format(last.statement_balance) })
            : window.t("Aucun rapprochement précédent");
        return `${balanceText}. ${lastText}.`;
    }

    /**
     * Load the reconciliation state for the statement date.
     * @param {boolean} keepChecked true on a statement date change: keep the user's ticks for operations
     *     still listed; false on open: pre-tick the operations already cleared
     * @returns {Promise<void>}
     */
    async function loadState(keepChecked) {
        const token = ++state.loadToken;
        const statementDate = el("reconcile-statement-date").value;
        if (!statementDate || state.accountId === null) {
            return;
        }
        try {
            const data = await window.api.reconcileState(state.accountId, statementDate);
            if (token !== state.loadToken) {
                return;
            }
            const previous = state.checked;
            state.reconciledBalance = data.reconciled_balance;
            state.items = data.items;
            state.checked = new Set(
                data.items
                    .filter((item) => (keepChecked ? previous.has(item.id) : item.cleared_status === "cleared"))
                    .map((item) => item.id)
            );
            el("reconcile-last").textContent = describeLast(data);
            renderItems();
            updateSummary();
        } catch (error) {
            if (token === state.loadToken) {
                window.showToast(error.message, true);
            }
        }
    }

    /**
     * Hide the panel and reset its state; bumping loadToken drops in-flight loads.
     */
    function closePanel() {
        state.loadToken += 1;
        state.accountId = null;
        state.items = [];
        state.checked = new Set();
        el("reconcile-panel").hidden = true;
        el("reconcile-start").setAttribute("aria-expanded", "false");
        el("reconcile-tbody").replaceChildren();
    }

    /**
     * Open the panel for the shown account with today's date and an empty balance.
     * @returns {Promise<void>}
     */
    async function openPanel() {
        const accountId = selectedAccountId();
        if (accountId === null) {
            return;
        }
        state.accountId = accountId;
        el("reconcile-statement-date").value = todayIso();
        el("reconcile-statement-balance").value = "";
        el("reconcile-panel").hidden = false;
        el("reconcile-start").setAttribute("aria-expanded", "true");
        updateSummary();
        await loadState(false);
    }

    /**
     * Send the ticked operations to finish the reconciliation, then refresh the table.
     * @returns {Promise<void>}
     */
    async function finish() {
        const statementBalance = window.ui.parseAmount(el("reconcile-statement-balance").value);
        const statementDate = el("reconcile-statement-date").value;
        if (statementBalance === null || !statementDate || state.accountId === null) {
            return;
        }
        const button = el("reconcile-finish");
        button.disabled = true;
        try {
            const result = await window.api.finishReconciliation(state.accountId, {
                statement_date: statementDate,
                statement_balance: statementBalance,
                transaction_ids: [...state.checked],
            });
            window.showToast(window.tn(result.reconciled, "Rapprochement terminé : {count} opération", "Rapprochement terminé : {count} opérations"));
            closePanel();
        } catch (error) {
            window.showToast(error.message, true);
            updateSummary();
            return;
        }
        try {
            await window.transactionsUi.refreshTable();
        } catch (error) {
            window.showToast(error.message, true);
        }
    }

    /**
     * Keep the panel bound to the displayed account: close it when another account is shown
     * (the account can change without a change event on the select), reload it on same-account changes.
     */
    function syncPanel() {
        updateStartButton();
        if (el("reconcile-panel").hidden) {
            return;
        }
        if (selectedAccountId() !== state.accountId) {
            closePanel();
        } else {
            loadState(true);
        }
    }

    /**
     * Wire the panel buttons, fields and the transactions events.
     */
    function initReconcile() {
        if (!el("reconcile-panel")) {
            return;
        }
        el("reconcile-start").addEventListener("click", openPanel);
        el("reconcile-check-all").addEventListener("change", (event) => setAllChecked(event.target.checked));
        el("reconcile-cancel").addEventListener("click", closePanel);
        el("reconcile-finish").addEventListener("click", finish);
        el("reconcile-statement-balance").addEventListener("input", updateSummary);
        el("reconcile-statement-date").addEventListener("change", () => {
            updateSummary();
            loadState(true);
        });

        el("transactions-account-select").addEventListener("change", () => {
            if (!el("reconcile-panel").hidden) {
                closePanel();
            }
            updateStartButton();
        });
        document.addEventListener("transactions:rendered", syncPanel);
        document.addEventListener("transactions:changed", syncPanel);
        updateStartButton();
    }

    document.addEventListener("DOMContentLoaded", initReconcile);
})();

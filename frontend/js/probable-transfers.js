/**
 * "Virements probables" view of the Transactions tab: the pairs of operations that look like
 * one transfer between two of the user's accounts (GET /transfers/suggestions), each with
 * "Relier" (POST /transfers/link) and "Pas un virement" (POST /transfers/dismiss).
 *
 * Before this view the Summary counted these pairs but nothing in the interface could link
 * them: only the REST route did. Exposes window.openProbableTransfers for the Summary alert.
 * Labels are inserted with textContent, never innerHTML.
 */
(function () {
    "use strict";

    let probablePairs = [];

    /**
     * Create a table cell with text and an optional class.
     * @param {string|number|null} text
     * @param {string} [className]
     * @returns {HTMLTableCellElement}
     */
    function pairCell(text, className) {
        const td = document.createElement("td");
        if (className) td.className = className;
        td.textContent = text ?? "";
        return td;
    }

    /**
     * Show the number of pairs on the button of the Transactions tab.
     * @param {number} count
     */
    function updateProbableCounter(count) {
        const button = document.getElementById("probable-transfers-btn");
        if (!button) return;
        button.textContent = window.t("Virements probables ({count})", { count });
        button.classList.toggle("has-pending", count > 0);
    }

    /**
     * The side money leaves first (negative amount), then the side it reaches.
     * @param {{transaction_a: object, transaction_b: object}} pair
     * @returns {[object, object]}
     */
    function orderedSides(pair) {
        return pair.transaction_a.amount < 0
            ? [pair.transaction_a, pair.transaction_b]
            : [pair.transaction_b, pair.transaction_a];
    }

    /** Draw the table from probablePairs. */
    function renderProbableTable() {
        const tbody = document.getElementById("probable-transfers-tbody");
        const empty = document.getElementById("probable-transfers-empty");
        const table = document.getElementById("probable-transfers-table");
        if (!tbody) return;
        tbody.replaceChildren();
        if (empty) empty.hidden = probablePairs.length > 0;
        if (table) table.hidden = probablePairs.length === 0;
        for (const pair of probablePairs) {
            const [from, to] = orderedSides(pair);
            const row = document.createElement("tr");
            row.append(
                pairCell(window.ui.date(from.date)),
                pairCell(from.account_name ?? window.t("Compte {account_id}", { account_id: from.account_id })),
                pairCell(from.payee, "payee-col"),
                pairCell(to.account_name ?? window.t("Compte {account_id}", { account_id: to.account_id })),
                pairCell(to.payee, "payee-col"),
                pairCell(window.ui.amount(Math.abs(from.amount)), "amount"),
                pairCell(pair.date_diff_days === 0 ? window.t("même jour") : `${pair.date_diff_days} j`)
            );
            const actions = document.createElement("td");
            actions.className = "row-actions";
            const link = document.createElement("button");
            link.type = "button";
            link.className = "small primary";
            link.textContent = window.t("Relier");
            link.title = window.t("Faire un virement de {account_name} vers {account_name2}", { account_name: from.account_name ?? "", account_name2: to.account_name ?? "" });
            link.addEventListener("click", () => decide(link, () => window.api.linkTransfer(from.id, to.id), window.t("Virement relié")));
            const dismiss = document.createElement("button");
            dismiss.type = "button";
            dismiss.className = "small";
            dismiss.textContent = window.t("Pas un virement");
            dismiss.title = window.t("Ne plus proposer cette paire");
            dismiss.addEventListener("click", () =>
                decide(dismiss, () => window.api.dismissTransferSuggestion(from.id, to.id), window.t("Paire écartée"))
            );
            actions.append(link, dismiss);
            row.appendChild(actions);
            tbody.appendChild(row);
        }
    }

    /**
     * Run one decision (link or dismiss) with the button busy, then reload the pairs and the
     * operations list (a linked pair changes both lines).
     * @param {HTMLButtonElement} button
     * @param {() => Promise<unknown>} action
     * @param {string} doneMessage
     */
    function decide(button, action, doneMessage) {
        window.ui.busy(button, async () => {
            try {
                await action();
            } catch (error) {
                window.showToast(error.message, true);
                return;
            }
            window.showToast(doneMessage);
            await refreshProbableTransfers();
            window.transactionsUi?.refreshTable();
        });
    }

    /**
     * Reload the pairs and the counter; redraw the table when the view is open.
     * @returns {Promise<void>}
     */
    async function refreshProbableTransfers() {
        try {
            probablePairs = await window.api.listTransferSuggestions();
        } catch (error) {
            return; // locked or offline: the counter keeps its last value
        }
        updateProbableCounter(probablePairs.length);
        const view = document.getElementById("probable-transfers-view");
        if (view && !view.hidden) renderProbableTable();
    }

    /**
     * Show or hide the view (button of the Transactions tab).
     * @param {boolean} [show] forced state; toggles when omitted
     */
    async function toggleProbableView(show) {
        const view = document.getElementById("probable-transfers-view");
        const button = document.getElementById("probable-transfers-btn");
        if (!view) return;
        view.hidden = show === undefined ? !view.hidden : !show;
        if (button) button.setAttribute("aria-expanded", String(!view.hidden));
        if (!view.hidden) {
            await refreshProbableTransfers();
            renderProbableTable();
        }
    }

    /**
     * Open the Transactions tab on this view (Summary alert "transferts a confirmer").
     * @returns {Promise<void>}
     */
    async function openProbableTransfers() {
        window.activateTab("tab-transactions");
        await toggleProbableView(true);
        document.getElementById("probable-transfers-view")?.scrollIntoView({ block: "start" });
    }

    /** Wire the button and load the counter once the page is ready. */
    function initProbableTransfers() {
        const button = document.getElementById("probable-transfers-btn");
        if (!button) return;
        button.addEventListener("click", () => toggleProbableView());
        // The counter follows each visit of the tab (an import may have brought new pairs).
        if (typeof window.onTabShown === "function") {
            window.onTabShown("tab-transactions", () => refreshProbableTransfers());
        }
    }

    window.openProbableTransfers = openProbableTransfers;
    document.addEventListener("DOMContentLoaded", initProbableTransfers);
})();

// "A valider" view: category suggestions proposed by Claude or the local
// classifier, reviewed by the user.

const SUGGESTION_SOURCE_LABELS = { claude: "Claude", classifier: window.t("Classifieur") };

let pendingSuggestions = [];
// Value picked in a line's list and not yet accepted, by suggestion id: every decision redraws
// the table, and the other lines must not go back to the proposal behind the user's back.
const pickedCategories = new Map();

function updatePendingCounter(count) {
    const button = document.getElementById("transactions-pending-btn");
    const badge = document.getElementById("pending-badge");
    if (button) {
        button.textContent = window.t("À valider ({count})", { count });
        button.classList.toggle("has-pending", count > 0);
    }
    if (badge) {
        badge.textContent = String(count);
        badge.hidden = count === 0;
    }
}

/**
 * Options of the "Categorie proposee" select: every category (no "(sans categorie)", accepting
 * always sets something), then the "Virements" group of the transactions grid, so a line the
 * classifier took for an ordinary operation can be turned into a transfer right here.
 * @param {object} suggestion pending suggestion (category_id, account_id)
 * @returns {string}
 */
function suggestionCategoryOptions(suggestion) {
    const categories = window.transactionsUi
        .categoryOptionsHtml(suggestion.category_id)
        .replace(`<option value="">${window.t("(sans catégorie)")}</option>`, "");
    return categories + window.transactionsUi.transferOptionsHtml(suggestion.account_id, null);
}

function cell(text, className) {
    const td = document.createElement("td");
    if (className) {
        td.className = className;
    }
    td.textContent = text ?? "";
    return td;
}

function renderSuggestionsTable() {
    const tbody = document.getElementById("suggestions-tbody");
    const empty = document.getElementById("suggestions-empty");
    const acceptAll = document.getElementById("suggestions-accept-all");
    if (!tbody) {
        return;
    }
    tbody.innerHTML = "";
    if (empty) empty.hidden = pendingSuggestions.length > 0;
    if (acceptAll) acceptAll.disabled = pendingSuggestions.length === 0;

    for (const suggestion of pendingSuggestions) {
        const row = document.createElement("tr");
        row.dataset.suggestionId = suggestion.id;

        const amountCell = cell(window.ui.amount(suggestion.amount), "amount");
        amountCell.classList.toggle("negative", suggestion.amount < 0);

        const categoryCell = document.createElement("td");
        const select = document.createElement("select");
        select.setAttribute("aria-label", window.t("Catégorie proposée"));
        select.dataset.suggestionCategory = suggestion.id;
        select.dataset.combo = "";
        select.innerHTML = suggestionCategoryOptions(suggestion);
        select.value = pickedCategories.get(suggestion.id) ?? String(suggestion.category_id);
        select.addEventListener("change", () => pickedCategories.set(suggestion.id, select.value));
        categoryCell.appendChild(select);

        const actions = document.createElement("td");
        actions.className = "actions";
        const acceptButton = document.createElement("button");
        acceptButton.type = "button";
        acceptButton.className = "small primary";
        acceptButton.textContent = window.t("Accepter");
        acceptButton.addEventListener("click", () => acceptOne(suggestion, select.value));
        const rejectButton = document.createElement("button");
        rejectButton.type = "button";
        rejectButton.className = "small";
        rejectButton.textContent = window.t("Refuser");
        rejectButton.addEventListener("click", () => rejectOne(suggestion.id));
        actions.append(acceptButton, " ", rejectButton);

        row.append(
            cell(window.ui.date(suggestion.date)),
            cell(suggestion.account_name),
            cell(suggestion.payee, "payee-col"),
            cell(suggestion.memo),
            amountCell,
            categoryCell,
            cell(SUGGESTION_SOURCE_LABELS[suggestion.source] ?? suggestion.source),
            cell(suggestion.reason, "reason"),
            actions
        );
        tbody.appendChild(row);
    }
}

function suggestionIds(items) {
    return items.map((item) => item.id).join(",");
}

// renderTable: true (always re-render), false (counter only) or "ifChanged"
// (re-render only when the pending list differs, so a category picked but not
// yet accepted survives a background refresh).
async function refreshPendingSuggestions({ renderTable = true } = {}) {
    const previousIds = suggestionIds(pendingSuggestions);
    try {
        pendingSuggestions = await window.api.listPendingSuggestions();
    } catch (error) {
        return;
    }
    updatePendingCounter(pendingSuggestions.length);
    const view = document.getElementById("suggestions-view");
    const changed = suggestionIds(pendingSuggestions) !== previousIds;
    const shouldRender = renderTable === true || (renderTable === "ifChanged" && changed);
    if (shouldRender && view && !view.hidden) {
        await window.transactionsUi.loadCategories();
        renderSuggestionsTable();
    }
}

async function afterDecision(categorized) {
    await refreshPendingSuggestions();
    if (categorized) {
        await window.transactionsUi.refreshTable();
    }
}

/**
 * Accept one suggestion with the value chosen in its select. A "transfer:<account id>" value
 * makes the operation a transfer instead (POST /transfers/assign); the server then drops the
 * category suggestion itself, as for a transfer chosen in the grid.
 * @param {object} suggestion pending suggestion (id, transaction_id)
 * @param {string} categoryValue select value: a category id or a transfer option
 */
async function acceptOne(suggestion, categoryValue) {
    const prefix = window.transactionsUi.TRANSFER_VALUE_PREFIX;
    try {
        if (categoryValue.startsWith(prefix)) {
            const result = await window.api.assignTransfer(
                suggestion.transaction_id,
                Number(categoryValue.slice(prefix.length))
            );
            const messages = {
                linked: window.t("Virement relié à l'opération en face"),
                pending: window.t("Virement en attente : il sera relié à l'import de l'autre compte"),
            };
            window.showToast(messages[result.state] ?? window.t("Virement enregistré"));
            document.dispatchEvent(new CustomEvent("transactions:changed"));
            await afterDecision(true);
            return;
        }
        await window.api.acceptSuggestion(suggestion.id, categoryValue ? Number(categoryValue) : null);
        window.showToast(window.t("Catégorie appliquée"));
        await afterDecision(true);
    } catch (error) {
        window.showToast(error.message, true);
        await afterDecision(false);
    }
}

async function rejectOne(suggestionId) {
    try {
        await window.api.rejectSuggestion(suggestionId);
        window.showToast(window.t("Proposition refusée"));
        await afterDecision(false);
    } catch (error) {
        window.showToast(error.message, true);
        await afterDecision(false);
    }
}

async function acceptAll() {
    if (pendingSuggestions.length === 0) {
        return;
    }
    const confirmed = await window.ui.confirm({
        title: window.t("Accepter les {count} propositions ?", { count: pendingSuggestions.length }),
        message: window.t("Les catégories sont appliquées telles que proposées."),
        confirmLabel: window.t("Tout accepter"),
    });
    if (!confirmed) {
        return;
    }
    try {
        const result = await window.api.acceptAllSuggestions();
        if (result.failed.length > 0) {
            window.showToast(
                window.t("{accepted} acceptées, {count} en échec : {message}", { accepted: result.accepted, count: result.failed.length, message: result.failed[0].message }),
                true
            );
        } else {
            window.showToast(window.t("{accepted} propositions acceptées", { accepted: result.accepted }));
        }
    } catch (error) {
        window.showToast(error.message, true);
    }
    await afterDecision(true);
}

async function toggleSuggestionsView() {
    const view = document.getElementById("suggestions-view");
    const button = document.getElementById("transactions-pending-btn");
    if (!view) {
        return;
    }
    view.hidden = !view.hidden;
    if (button) button.setAttribute("aria-expanded", String(!view.hidden));
    if (!view.hidden) {
        await refreshPendingSuggestions();
    }
}

function initSuggestionsView() {
    const button = document.getElementById("transactions-pending-btn");
    if (!button) {
        return;
    }
    button.addEventListener("click", toggleSuggestionsView);
    document.getElementById("suggestions-accept-all")?.addEventListener("click", acceptAll);
    document
        .querySelector('[data-tab="tab-transactions"]')
        ?.addEventListener("click", () => refreshPendingSuggestions({ renderTable: "ifChanged" }));
    // Accounts or categories changed on another page (transactions.js reloaded them): the selects
    // of the open view list them, so they are rebuilt. A category picked but not yet accepted
    // goes back to the proposed one.
    document.addEventListener("transactions:lists-changed", () => {
        // A picked entry may no longer exist in the new lists.
        pickedCategories.clear();
        const view = document.getElementById("suggestions-view");
        if (view && !view.hidden) {
            renderSuggestionsTable();
        }
    });
    // Claude may propose while the app is open: recount when the window regains focus.
    window.addEventListener("focus", () => refreshPendingSuggestions({ renderTable: "ifChanged" }));

    refreshPendingSuggestions({ renderTable: false });
}

document.addEventListener("DOMContentLoaded", initSuggestionsView);

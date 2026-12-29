/**
 * Transactions tab: the transaction list of one account (or of all accounts in the
 * "Tous les comptes" search mode), inline editing, split editor, cleared-status pill,
 * paging (100 per page) and manual entry. Also exposes window.transactionsUi for suggestions.js
 * and window.selectTransactionsAccount / selectTransactionsCategory for the other tabs.
 */

/** Value of the account select that switches to cross-account search (GET /transactions/search). */
const ALL_ACCOUNTS = "all";
let currentAccountId = null; // an account id, ALL_ACCOUNTS (cross-account search) or null
let categoriesById = {};
/** Accounts known to the tab: the targets offered by the "Virements" group of the category select. */
let accountsList = [];
let currentPage = 0;
let renderToken = 0;
/** Page sizes offered under the table; the server accepts up to 500 rows per request. */
const TRANSACTIONS_PAGE_SIZES = [100, 200, 500];
const TRANSACTIONS_PAGE_SIZE_KEY = "nm.transactions.pageSize";

/**
 * Page size remembered in this browser, 100 when none (or an unknown value) is stored.
 * @returns {number}
 */
function storedTransactionsPageSize() {
    try {
        const stored = Number(localStorage.getItem(TRANSACTIONS_PAGE_SIZE_KEY));
        return TRANSACTIONS_PAGE_SIZES.includes(stored) ? stored : TRANSACTIONS_PAGE_SIZES[0];
    } catch (error) {
        // Storage can be unavailable (private window): keep the default.
        return TRANSACTIONS_PAGE_SIZES[0];
    }
}

/** Rows per page, chosen in the pager. */
let transactionsPageSize = storedTransactionsPageSize();
/** Same choice saved in the base, so it follows the backups and the full export. */
const TRANSACTIONS_PAGE_SIZE_SETTING = "ui.transactions_page_size";

document.addEventListener("DOMContentLoaded", () => {
    const orderSelect = document.getElementById("transactions-order-select");
    if (orderSelect) {
        orderSelect.value = transactionsOrder;
        orderSelect.addEventListener("change", () => setTransactionsOrder(orderSelect.value, { save: true }));
    }
    window.api.loadPreference(TRANSACTIONS_ORDER_SETTING, (value) => {
        if (value !== transactionsOrder) {
            setTransactionsOrder(value);
        }
    });
    window.api.loadPreference(TRANSACTIONS_PAGE_SIZE_SETTING, (value) => {
        const size = Number(value);
        if (TRANSACTIONS_PAGE_SIZES.includes(size) && size !== transactionsPageSize) {
            transactionsPageSize = size;
            try {
                localStorage.setItem(TRANSACTIONS_PAGE_SIZE_KEY, String(size));
            } catch (error) {
                // The base copy still applies for this visit.
            }
            // The list may already be drawn with the browser's size (none when the launcher
            // got another port, which empties localStorage): redraw it from its start page,
            // otherwise the pager kept the old size and the next page could fall past the end.
            /**
 * True from a startPage() call until the next draw: that draw opens the list at its start and
 * must show the first row (newest-first) or the last one (oldest-first), whatever the scroll
 * position left by the previous list. Other draws (an edit, a page change) keep the position.
 */
let startDrawPending = false;
currentPage = startPage();
            if (currentAccountId) renderTransactionsTable();
        }
    });
});
/**
 * Display order of the ledger (Options > Affichage): "newest-first" opens on page 1 with the
 * latest operations at the top; "oldest-first" lists them by ascending date and opens on the
 * last page scrolled to its last row, so the latest operation is at the bottom, as in Money.
 */
const TRANSACTIONS_ORDERS = ["newest-first", "oldest-first"];
const TRANSACTIONS_ORDER_KEY = "nm.transactions.order";
/** Same choice saved in the base, so it follows the backups and the full export. */
const TRANSACTIONS_ORDER_SETTING = "ui.transactions_order";
/** currentPage value meaning "the last page", resolved once the total is known. */
const LAST_PAGE = -1;

/**
 * Display order remembered in this browser, "newest-first" when none is stored.
 * @returns {"newest-first"|"oldest-first"}
 */
function storedTransactionsOrder() {
    try {
        const stored = localStorage.getItem(TRANSACTIONS_ORDER_KEY);
        return TRANSACTIONS_ORDERS.includes(stored) ? stored : TRANSACTIONS_ORDERS[0];
    } catch (error) {
        return TRANSACTIONS_ORDERS[0];
    }
}

let transactionsOrder = storedTransactionsOrder();

/**
 * Natural direction of the date column for the chosen display order.
 * @returns {"asc"|"desc"}
 */
function defaultDateOrder() {
    return transactionsOrder === "oldest-first" ? "asc" : "desc";
}

/** Sort of the list, sent to the server (it sorts before paging): column key and direction. */
let transactionsSort = { key: "date", order: defaultDateOrder() };
currentPage = startPage();
/**
 * Scroll waiting for the next showing of the Transactions page ("start", "end" or null): a list
 * drawn while the page is hidden (order changed in Options, preference read from the base at
 * start-up) has no height and cannot be scrolled yet.
 */
let pendingScroll = null;

/**
 * Show the first ("start") or the last ("end") row of the list, or remember to do it at the
 * next showing when the page is hidden, since a hidden list cannot be scrolled.
 * @param {"start"|"end"} where
 */
function scrollTransactionsTo(where) {
    const scroll = document.getElementById("transactions-scroll");
    if (!scroll) {
        return;
    }
    if (scroll.clientHeight === 0) {
        pendingScroll = where;
        return;
    }
    pendingScroll = null;
    scroll.scrollTop = where === "end" ? scroll.scrollHeight : 0;
}

/**
 * Page to show after a change of account, filter or sort: the last one when the list runs by
 * ascending date in "oldest-first" mode (the latest operations are there), the first otherwise.
 * Also asks the next draw to scroll to the matching end of the list (startDrawPending).
 * @returns {number} 0 or LAST_PAGE
 */
function startPage() {
    startDrawPending = true;
    const chronological = transactionsOrder === "oldest-first"
        && transactionsSort.key === "date" && transactionsSort.order === "asc";
    return chronological ? LAST_PAGE : 0;
}

/**
 * Apply a display order: remember it, reset the sort to the date column in its natural
 * direction and go back to the start page. Called by Options and by the base preference.
 * @param {string} order "newest-first" or "oldest-first" (anything else falls back to the first)
 * @param {{save?: boolean}} [options] save: also store it in the base (a choice made in Options)
 */
function setTransactionsOrder(order, { save = false } = {}) {
    transactionsOrder = TRANSACTIONS_ORDERS.includes(order) ? order : TRANSACTIONS_ORDERS[0];
    try {
        localStorage.setItem(TRANSACTIONS_ORDER_KEY, transactionsOrder);
    } catch (error) {
        // The base copy still applies it.
    }
    if (save) {
        window.api.savePreference(TRANSACTIONS_ORDER_SETTING, transactionsOrder);
    }
    const select = document.getElementById("transactions-order-select");
    if (select) select.value = transactionsOrder;
    transactionsSort = { key: "date", order: defaultDateOrder() };
    currentPage = startPage();
    renderSortIndicators();
    if (currentAccountId) renderTransactionsTable();
}
window.setTransactionsOrder = setTransactionsOrder;
/** Value of the category filter that keeps uncategorized transactions (no category, not split, not a transfer). */
const UNCATEGORIZED_FILTER = "uncategorized";
/** Entry of the category filter that keeps the transfers waiting for their other side. */
const PENDING_FILTER = "pending-transfers";

/**
 * True when the "Tous les comptes" (cross-account search) mode is selected.
 * @returns {boolean}
 */
function isAllMode() {
    return currentAccountId === ALL_ACCOUNTS;
}

/**
 * Import whose lines the list is limited to, set by the "Voir les operations importees"
 * button of the Import page: {id, label} or null. It is not a field of the filter bar, so it
 * has its own chip; changing account or clicking the chip's cross removes it.
 */
let transactionsImportFilter = null;

/** Show or hide the chip of the import filter. */
function syncImportFilterChip() {
    const chip = document.getElementById("transactions-import-filter");
    if (!chip) {
        return;
    }
    chip.hidden = transactionsImportFilter === null;
    document.getElementById("transactions-import-filter-label").textContent = transactionsImportFilter
        ? transactionsImportFilter.label
        : "";
}

/**
 * Escape a value for safe interpolation into HTML (null and undefined become "").
 * @param {*} value
 * @returns {string}
 */
function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (char) => (
        { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]
    ));
}

/**
 * Parse the exact-amount filter of the cross-account search.
 * Accepts "21,20", "21.20", "-21,20", "+21,20". A "-" restricts to expenses, a "+" to incomes.
 * The typographic minus (U+2212) of an amount pasted from a bank page counts as "-".
 * @param {string} text raw field value
 * @returns {{amount: (number|null), direction: string}|null} amount is null when the field is empty;
 *     null when the text is not a number
 */
function parseAmountFilter(text) {
    const cleaned = String(text ?? "").replace(/\s/g, "").replace("\u2212", "-").replace(",", ".");
    if (cleaned === "") {
        return { amount: null, direction: "any" };
    }
    const match = /^([+-]?)(\d+\.?\d*|\.\d+)$/.exec(cleaned);
    if (!match) {
        return null;
    }
    const amount = Math.abs(Number(match[2]));
    if (!Number.isFinite(amount)) {
        return null;
    }
    const direction = match[1] === "-" ? "expense" : match[1] === "+" ? "income" : "any";
    return { amount, direction };
}

/**
 * Show or hide the amount filter, the Compte column and the entry form depending on the mode:
 * the entry form needs a single account, so it is hidden in cross-account mode.
 */
function applyTransactionsMode() {
    const all = isAllMode();
    document.getElementById("transactions-amount")?.toggleAttribute("hidden", !all);
    document.getElementById("transactions-account-col")?.toggleAttribute("hidden", !all);
    document.getElementById("transactions-balance-col")?.toggleAttribute("hidden", !balanceColumnShown());
    renderSortIndicators();
    const newButton = document.getElementById("transaction-new");
    if (newButton) {
        newButton.disabled = all;
        newButton.title = all ? window.t("Choisir un compte pour ajouter une transaction") : "";
    }
    const formCard = document.getElementById("transaction-form-card");
    if (formCard) {
        formCard.hidden = all;
        if (all) {
            formCard.open = false;
        }
    }
    syncFormCategoryOptions();
}

/**
 * Mark the sorted column header (arrow and aria-sort) of the transactions table.
 */
function renderSortIndicators() {
    document.querySelectorAll("#transactions-table thead [data-sort]").forEach((button) => {
        const th = button.closest("th");
        const active = button.dataset.sort === transactionsSort.key;
        button.dataset.order = active ? transactionsSort.order : "";
        th?.setAttribute("aria-sort", active ? (transactionsSort.order === "asc" ? "ascending" : "descending") : "none");
    });
}

/**
 * Number of visible columns in the transactions table (for colspan of full-width rows).
 * @returns {number}
 */
function transactionsColumnCount() {
    return document.querySelectorAll("#transactions-table thead th:not([hidden])").length;
}

/**
 * Format an amount the French way with 2 decimals ("1 234,50"). Shared by the other
 * modules loaded after this one (pivot, reports, rules, reconcile).
 * @param {number} amount
 * @returns {string}
 */
function formatAmount(amount) {
    return window.ui.amount(amount);
}

/**
 * Display label of a category: "Parent > Child" for a subcategory.
 * @param {object} category
 * @returns {string}
 */
function categoryLabel(category) {
    return category.parent_id ? `${categoriesById[category.parent_id]?.name ?? "?"} > ${category.name}` : category.name;
}

/** Value prefix of the category select options that stand for a transfer to an account. */
const TRANSFER_VALUE_PREFIX = "transfer:";
const NO_CATEGORY_OPTION = `<option value="">${window.t("(sans catégorie)")}</option>`;

/**
 * Option group "Virements": one "Virement : <compte>" entry per open account other than the
 * row's own account. A closed account is listed only when it is already the row's partner, so
 * existing links stay readable while no new link can target it.
 * @param {number} ownAccountId account of the transaction being edited
 * @param {number|null} selectedAccountId partner or pending target of the row, if any
 * @returns {string} an optgroup, or "" when there is no target
 */
function transferOptionsHtml(ownAccountId, selectedAccountId) {
    const targets = accountsList.filter(
        (account) => account.id !== ownAccountId && (!account.is_closed || account.id === selectedAccountId)
    );
    if (targets.length === 0) {
        return "";
    }
    const options = targets.map((account) => (
        `<option value="${TRANSFER_VALUE_PREFIX}${account.id}">Virement : ${escapeHtml(account.name)}${account.is_closed ? " (clos)" : ""}</option>`
    ));
    return `<optgroup label="Virements">${options.join("")}</optgroup>`;
}

/**
 * Put the "Virements" group right under "(sans categorie)", before the real categories.
 * @param {string} categoryOptions option tags from categoryOptionsHtml
 * @param {string} transferGroup optgroup from transferOptionsHtml, or ""
 * @returns {string}
 */
function withTransferGroup(categoryOptions, transferGroup) {
    return categoryOptions.startsWith(NO_CATEGORY_OPTION)
        ? NO_CATEGORY_OPTION + transferGroup + categoryOptions.slice(NO_CATEGORY_OPTION.length)
        : transferGroup + categoryOptions;
}

/** Account the entry form's category list was last built for (its transfer targets depend on it). */
let formCategoryAccountId = null;

/**
 * Fill the category list of the entry form: the categories and, like on a row, the "Virements"
 * group for the account the entry goes to. Called at every draw of the table, so it only
 * rebuilds when the account changed (a rebuild would close a list the user has open); `force`
 * rebuilds anyway, after the accounts and categories were reloaded. The choice already made is
 * kept when it still exists.
 * @param {boolean} [force=false]
 */
function syncFormCategoryOptions(force = false) {
    const formCategory = document.getElementById("transaction-form-category");
    if (!formCategory || (!force && formCategoryAccountId === currentAccountId)) {
        return;
    }
    formCategoryAccountId = currentAccountId;
    const chosen = formCategory.value;
    // No single account in cross-account mode: the form is hidden there, no target to offer.
    const transferGroup = currentAccountId === null || isAllMode() ? "" : transferOptionsHtml(currentAccountId, null);
    formCategory.innerHTML = withTransferGroup(categoryOptionsHtml(null), transferGroup);
    if ([...formCategory.options].some((option) => option.value === chosen)) {
        formCategory.value = chosen;
    }
}

/**
 * Option tags of every category; archived ones only when already selected.
 * @param {number|string|null} selectedId
 * @returns {string}
 */
function categoryOptionsHtml(selectedId) {
    const options = [NO_CATEGORY_OPTION];
    // Each parent then its sub-categories, by name (categoriesById iterates in id order).
    for (const { category, depth } of window.ui.orderCategories(Object.values(categoriesById))) {
        const isSelected = String(category.id) === String(selectedId);
        if (category.is_archived && !isSelected) {
            continue;
        }
        options.push(
            `<option value="${category.id}" data-depth="${depth}" data-name="${escapeHtml(category.name)}" ${isSelected ? "selected" : ""}>` +
            `${escapeHtml(categoryLabel(category))}</option>`
        );
    }
    return options.join("");
}

/**
 * Read the filter fields of the tab. The "(non categorisees)" entry of the category filter
 * becomes uncategorizedOnly instead of a category id.
 * @returns {{categoryId, uncategorizedOnly, q, dateFrom, dateTo}}
 */
function currentFilters() {
    const categoryValue = document.getElementById("transactions-category-filter").value;
    const uncategorizedOnly = categoryValue === UNCATEGORIZED_FILTER;
    const pendingOnly = categoryValue === PENDING_FILTER;
    return {
        categoryId: uncategorizedOnly || pendingOnly ? null : categoryValue || null,
        uncategorizedOnly,
        pendingOnly,
        q: document.getElementById("transactions-search").value || null,
        dateFrom: document.getElementById("transactions-date-from").value || null,
        dateTo: document.getElementById("transactions-date-to").value || null,
        importBatchId: transactionsImportFilter ? transactionsImportFilter.id : null,
        flaggedOnly: Boolean(document.getElementById("transactions-flagged-only")?.checked),
    };
}

/** Ids of the filter fields a reset empties (the account choice is not a filter). */
const TRANSACTIONS_FILTER_IDS = [
    "transactions-category-filter",
    "transactions-search",
    "transactions-period",
    "transactions-date-from",
    "transactions-date-to",
    "transactions-amount",
];

/**
 * Follow the period select: a named period fills the two date fields (same days as the
 * Etats tab, see periods.js) and keeps them hidden, "Plage personnalisee" shows them for
 * typing, "Toutes dates" empties them.
 */
function applyTransactionsPeriod() {
    const period = document.getElementById("transactions-period").value;
    const from = document.getElementById("transactions-date-from");
    const to = document.getElementById("transactions-date-to");
    const custom = period === "custom";
    from.hidden = !custom;
    to.hidden = !custom;
    if (custom) {
        return;
    }
    const range = period ? window.periods.range(period) : null;
    from.value = range ? range.from : "";
    to.value = range ? range.to : "";
}

/** Empty every filter of the page (category, search, period, dates, amount). */
function clearTransactionsFilters() {
    for (const id of TRANSACTIONS_FILTER_IDS) {
        const field = document.getElementById(id);
        if (field) {
            field.value = "";
        }
    }
    const flaggedOnly = document.getElementById("transactions-flagged-only");
    if (flaggedOnly) {
        flaggedOnly.checked = false;
    }
    applyTransactionsPeriod();
}

/** Show the "Effacer les filtres" button only while a filter is set. */
function syncTransactionsFilterReset() {
    const button = document.getElementById("transactions-reset-filters");
    if (!button) {
        return;
    }
    const flaggedOnly = document.getElementById("transactions-flagged-only")?.checked;
    button.hidden = !flaggedOnly && !TRANSACTIONS_FILTER_IDS.some((id) => {
        const field = document.getElementById(id);
        // A hidden field (the amount, outside the all-accounts mode) does not filter.
        return field && field.value !== "" && !(field.hidden && id === "transactions-amount");
    });
}

/** Marker letter and tooltip for each category_source value. */
const CATEGORY_SOURCES = {
    rule: ["R", window.t("Règle")],
    memory: ["M", window.t("Mémoire")],
    classifier: ["C", window.t("Classifieur")],
    manual: ["U", window.t("Manuel")],
    import: ["I", window.t("Import")],
    suggestion: ["V", window.t("Validée")],
};

/**
 * Small letter badge telling where the category came from (rule, memory, classifier...).
 * @param {string|null} source category_source of the transaction
 * @returns {HTMLSpanElement|null} null when the source is unknown or empty
 */
function categorySourceMarker(source) {
    const entry = CATEGORY_SOURCES[source];
    if (!entry) {
        return null;
    }
    const marker = document.createElement("span");
    marker.className = "category-source";
    marker.textContent = entry[0];
    marker.title = entry[1];
    return marker;
}

/**
 * Replace the category source badge of a row, next to its category select.
 * @param {HTMLTableRowElement} row
 * @param {string|null} source
 */
function refreshCategorySourceMarker(row, source) {
    row.querySelector(".category-source")?.remove();
    const marker = categorySourceMarker(source);
    if (marker) {
        row.querySelector('select[data-field="category_id"]').after(marker);
    }
}

/** Pill letter and label per normalized cleared_status (null means not cleared). */
const CLEARED_STATES = {
    cleared: ["c", window.t("Pointé")],
    reconciled: ["R", window.t("Rapproché")],
};

/**
 * Update a cleared pill's letter, tooltip, aria-label and data-status.
 * @param {HTMLButtonElement} pill
 * @param {string|null} status "cleared", "reconciled" or null
 */
function applyClearedPill(pill, status) {
    const entry = CLEARED_STATES[status];
    pill.textContent = entry ? entry[0] : "";
    pill.title = entry ? entry[1] : window.t("Non pointé");
    pill.setAttribute("aria-label", pill.title);
    pill.dataset.status = status || "";
}

/**
 * Create the clickable cleared pill of a transaction row: a click toggles cleared via
 * PUT /transactions/{id}/cleared; un-clearing a reconciled row asks for confirmation
 * and sends confirm_reconciled=true.
 * @param {object} transaction mutated in place with the new cleared_status
 * @returns {HTMLButtonElement}
 */
function createClearedPill(transaction) {
    const pill = document.createElement("button");
    pill.type = "button";
    pill.className = "cleared-pill";
    applyClearedPill(pill, transaction.cleared_status);
    let busy = false;
    pill.addEventListener("click", async () => {
        if (busy) {
            return;
        }
        const status = transaction.cleared_status;
        const isReconciled = status === "reconciled";
        if (isReconciled) {
            const confirmed = await window.ui.confirm({
                title: window.t("Dépointer cette opération ?"),
                message: window.t("Cette opération est rapprochée."),
                confirmLabel: window.t("Dépointer"),
            });
            if (!confirmed || busy) {
                return;
            }
        }
        busy = true;
        try {
            const updated = await window.api.setCleared(transaction.id, !status, isReconciled);
            transaction.cleared_status = updated.cleared_status ?? null;
            applyClearedPill(pill, transaction.cleared_status);
            document.dispatchEvent(new CustomEvent("transactions:changed"));
        } catch (error) {
            window.showToast(error.message, true);
        } finally {
            busy = false;
        }
    });
    return pill;
}

/**
 * Open the rule editor prefilled from a transaction (Regle button).
 * @param {number} transactionId
 * @returns {Promise<void>}
 */
async function createRuleFromTransaction(transactionId) {
    try {
        const draft = await window.api.getRuleDraft(transactionId);
        // openRuleEditor activates the Rules tab (button click), fills the editor and scrolls to it.
        await window.openRuleEditor(draft);
    } catch (error) {
        window.showToast(error.message, true);
    }
}

/**
 * Open or close the split editor under a transaction row.
 * Saving requires a category on every part and parts that add up to the amount (to the cent).
 * @param {HTMLTableRowElement} row
 * @param {object} transaction
 */
async function toggleSplitEditor(row, transaction) {
    const existing = row.nextElementSibling;
    if (existing && existing.classList.contains("split-editor-row")) {
        existing.remove();
        return;
    }
    // A second click while the parts load would add a second editor under the row.
    if (row.dataset.splitLoading) {
        return;
    }

    let splits = [];
    if (transaction.is_split) {
        row.dataset.splitLoading = "1";
        try {
            splits = await window.api.listTransactionSplits(transaction.id);
        } catch (error) {
            window.showToast(error.message, true);
            return;
        } finally {
            delete row.dataset.splitLoading;
        }
    }
    const editorRow = document.createElement("tr");
    editorRow.className = "split-editor-row";
    const cell = document.createElement("td");
    cell.colSpan = transactionsColumnCount();
    cell.innerHTML = `
        <div class="split-editor">
            <div class="split-rows"></div>
            <button type="button" class="small" data-add-split>${window.t("Ajouter une ligne")}</button>
            <button type="button" class="small primary" data-save-splits>${window.t("Enregistrer la ventilation")}</button>
            <span class="split-total" role="status"></span>
        </div>
    `;
    editorRow.appendChild(cell);
    row.after(editorRow);

    const splitRows = cell.querySelector(".split-rows");
    const totalLabel = cell.querySelector(".split-total");

    const addSplitRow = (categoryId, amount, memo) => {
        const splitRow = document.createElement("div");
        splitRow.className = "split-row";
        splitRow.innerHTML = `
            <select data-split-category data-combo aria-label="${window.t("Catégorie")}">${categoryOptionsHtml(categoryId)}</select>
            <input type="number" step="0.01" data-split-amount aria-label="${window.t("Montant")}" value="${escapeHtml(amount)}">
            <input type="text" data-split-memo placeholder="${window.t("Mémo")}" aria-label="${window.t("Mémo")}" value="${escapeHtml(memo)}">
            <button type="button" class="icon-btn ghost danger" data-remove-split title="${window.t("Retirer cette ligne")}" aria-label="${window.t("Retirer cette ligne")}"><svg class="icon" aria-hidden="true"><use href="/static/assets/icons.svg#x"/></svg></button>
        `;
        splitRow.querySelector("[data-remove-split]").addEventListener("click", () => {
            splitRow.remove();
            updateTotal();
        });
        splitRow.querySelectorAll("[data-split-amount]").forEach((input) => input.addEventListener("input", updateTotal));
        splitRows.appendChild(splitRow);
    };

    const updateTotal = () => {
        const total = [...splitRows.querySelectorAll("[data-split-amount]")]
            .reduce((sum, input) => sum + (Number(input.value) || 0), 0);
        totalLabel.textContent = window.t("Total: {total} / {amount}", { total: formatAmount(total), amount: formatAmount(transaction.amount) });
    };

    if (splits.length > 0) {
        for (const split of splits) {
            addSplitRow(split.category_id, split.amount, split.memo);
        }
    } else {
        addSplitRow(transaction.category_id, transaction.amount, null);
    }
    updateTotal();

    cell.querySelector("[data-add-split]").addEventListener("click", () => {
        addSplitRow(null, "", null);
        updateTotal();
    });

    cell.querySelector("[data-save-splits]").addEventListener("click", async () => {
        const rows = [...splitRows.querySelectorAll(".split-row")];
        const hasUncategorizedRow = rows.some((r) => !r.querySelector("[data-split-category]").value);
        if (hasUncategorizedRow) {
            totalLabel.textContent = window.t("Chaque ligne de ventilation doit avoir une catégorie");
            return;
        }
        const payload = rows.map((r) => ({
            category_id: Number(r.querySelector("[data-split-category]").value),
            amount: Number(r.querySelector("[data-split-amount]").value),
            memo: r.querySelector("[data-split-memo]").value || null,
        }));
        const total = payload.reduce((sum, s) => sum + s.amount, 0);
        // No line left removes the split: nothing to add up.
        if (payload.length && Math.round((total - transaction.amount) * 100) !== 0) {
            totalLabel.textContent = window.t("La somme ({total}) doit égaler le montant ({amount})", { total: formatAmount(total), amount: formatAmount(transaction.amount) });
            return;
        }
        try {
            await window.api.setTransactionSplits(transaction.id, payload);
            window.showToast(window.t("Ventilation enregistrée"));
            await renderTransactionsTable();
        } catch (error) {
            window.showToast(error.message, true);
        }
    });
}

/**
 * Draw the pager: rows per page, the range shown, then first, previous, next and last page.
 * @param {number} total number of matching transactions
 */
function renderTransactionsPager(total) {
    const pager = document.getElementById("transactions-pager");
    if (!pager) {
        return;
    }
    pager.replaceChildren();
    if (total === 0) {
        // Nothing to page through: the empty state speaks for itself.
        return;
    }
    const pageCount = Math.max(1, Math.ceil(total / transactionsPageSize));
    const from = currentPage * transactionsPageSize + 1;
    const to = Math.min(total, (currentPage + 1) * transactionsPageSize);

    const sizeLabel = document.createElement("label");
    sizeLabel.className = "transactions-page-size";
    sizeLabel.append(window.t("Par page"));
    const sizeSelect = document.createElement("select");
    sizeSelect.id = "transactions-page-size";
    for (const size of TRANSACTIONS_PAGE_SIZES) {
        sizeSelect.add(new Option(String(size), String(size)));
    }
    sizeSelect.value = String(transactionsPageSize);
    sizeSelect.addEventListener("change", () => {
        const firstRow = currentPage * transactionsPageSize;
        transactionsPageSize = Number(sizeSelect.value);
        try {
            localStorage.setItem(TRANSACTIONS_PAGE_SIZE_KEY, String(transactionsPageSize));
        } catch (error) {
            // Not remembered, still applied now.
        }
        window.api.savePreference(TRANSACTIONS_PAGE_SIZE_SETTING, String(transactionsPageSize));
        // Stay on the page that holds the first row shown before the change.
        currentPage = Math.floor(firstRow / transactionsPageSize);
        renderTransactionsTable();
    });
    sizeLabel.appendChild(sizeSelect);

    const range = document.createElement("span");
    range.textContent = window.t("{from}-{to} sur {locale}", { from, to, locale: total.toLocaleString(window.i18n.locale) });
    const goTo = (iconName, label, id, target, disabled) => {
        const button = window.ui.iconButton(iconName, label);
        button.id = id;
        button.disabled = disabled;
        button.addEventListener("click", () => {
            currentPage = target;
            renderTransactionsTable();
        });
        return button;
    };
    const atStart = currentPage === 0;
    const atEnd = currentPage + 1 >= pageCount;
    pager.append(
        sizeLabel,
        range,
        goTo("chevrons-left", window.t("Première page"), "transactions-page-first", 0, atStart),
        goTo("chevron-left", window.t("Page précédente"), "transactions-page-prev", currentPage - 1, atStart),
        goTo("chevron-right", window.t("Page suivante"), "transactions-page-next", currentPage + 1, atEnd),
        goTo("chevrons-right", window.t("Dernière page"), "transactions-page-last", pageCount - 1, atEnd)
    );
}

/**
 * Append a cell to a row, optionally with a child element and a class.
 * @param {HTMLTableRowElement} row
 * @param {Node|null} child
 * @param {string} [className]
 * @returns {HTMLTableCellElement}
 */
function txAppendCell(row, child, className) {
    const cell = document.createElement("td");
    if (className) {
        cell.className = className;
    }
    if (child) {
        cell.appendChild(child);
    }
    row.appendChild(cell);
    return cell;
}

/**
 * Create an inline-edit input bound to a transaction field (value set as a property, not HTML).
 * @param {string} type input type (date, text, number)
 * @param {*} value initial value
 * @param {string} field transaction field name stored in data-field
 * @returns {HTMLInputElement}
 */
function txFieldInput(type, value, field) {
    const input = document.createElement("input");
    input.type = type;
    if (type === "number") {
        input.step = "0.01";
    }
    input.value = value ?? "";
    input.dataset.field = field;
    input.setAttribute("aria-label", TX_FIELD_LABELS[field] ?? field);
    // Value last saved, as displayed: leaving a field without changing it saves nothing.
    input.dataset.saved = input.value;
    return input;
}

/**
 * Field of the Depense or Revenu column: the amount without sign, empty on the other side.
 * Not a data-field input: saveAmount() turns it back into a signed amount.
 * @param {number|null} value positive amount, or null for an empty cell
 * @param {"debit"|"credit"} side
 * @returns {HTMLInputElement}
 */
function txAmountSideInput(value, side) {
    const input = document.createElement("input");
    input.type = "text";
    input.inputMode = "decimal";
    input.autocomplete = "off";
    input.value = value === null ? "" : formatAmount(value);
    input.dataset.amountSide = side;
    input.setAttribute("aria-label", side === "debit" ? window.t("Dépense") : window.t("Revenu"));
    input.dataset.saved = input.value;
    lockAmountInput(input);
    return input;
}

/** Hint shown on the amount fields and when someone types into a locked one. */
const AMOUNT_UNLOCK_HINT = window.t("Double-cliquez ou appuyez sur Entrée pour modifier le montant");

/**
 * Keep a Depense/Revenu field read-only until the user asks to edit it: a double-click, a
 * second click (or tap) on the field once it has the focus, or Enter. A stray click or a
 * few keys typed in the wrong column, the way an amount used to be changed by mistake, then
 * change nothing. While editing, Enter saves (through the row's blur handler, saveAmount)
 * and Escape puts the saved value back; leaving the field locks it again.
 * @param {HTMLInputElement} input field built by txAmountSideInput
 */
function lockAmountInput(input) {
    input.readOnly = true;
    input.title = AMOUNT_UNLOCK_HINT;
    let wasFocused = false;
    // Set while unlock() moves the focus out and back in, so that blur does not lock again.
    let unlocking = false;

    const unlock = () => {
        if (!input.readOnly) {
            return;
        }
        // Blur then focus again once editable: on a phone the keyboard only opens on a focus
        // into an editable field. The row's blur handler sees an unchanged value and saves nothing.
        unlocking = true;
        input.blur();
        input.readOnly = false;
        input.classList.add("is-editing");
        input.focus();
        input.select();
        unlocking = false;
    };

    input.addEventListener("pointerdown", () => {
        wasFocused = document.activeElement === input;
    });
    input.addEventListener("click", () => {
        if (wasFocused) {
            unlock();
        }
    });
    input.addEventListener("dblclick", unlock);
    input.addEventListener("keydown", (event) => {
        if (input.readOnly) {
            if (event.key === "Enter") {
                event.preventDefault();
                unlock();
            } else if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
                window.showToast(AMOUNT_UNLOCK_HINT);
            }
            return;
        }
        if (event.key === "Enter") {
            event.preventDefault();
            input.blur();
        } else if (event.key === "Escape") {
            event.preventDefault();
            input.value = input.dataset.saved;
            input.blur();
        }
    });
    input.addEventListener("blur", () => {
        if (unlocking) {
            return;
        }
        input.readOnly = true;
        input.classList.remove("is-editing");
    });
}

/**
 * Ask before an amount change that is easy to make by mistake: a depense that becomes a
 * revenu (or the reverse), typed in the wrong column, an amount emptied to 0, and any change
 * to a linked transfer, whose other side follows. A plain change of value on the same side
 * needs no confirmation (the toast still offers to undo it).
 * @param {object} transaction the row's transaction (amount, transfer_state, transfer_account_id)
 * @param {number} value new signed amount
 * @returns {Promise<boolean>} true to go on
 */
async function confirmAmountChange(transaction, value) {
    const kind = (amount) => (amount < 0 ? window.t("une dépense") : window.t("un revenu"));
    const directionChanged = transaction.amount !== 0 && value !== 0 && Math.sign(value) !== Math.sign(transaction.amount);
    const linked = transaction.transfer_state === "linked" && transaction.transfer_account_id;
    // Emptying the only filled column would silently set the amount to 0: ask too.
    const cleared = value === 0 && transaction.amount !== 0;
    if (!directionChanged && !linked && !cleared) {
        return true;
    }
    const lines = [];
    if (directionChanged) {
        lines.push(
            window.t("Cette opération est {kind} de {amount}. Elle deviendrait {newKind} de {newAmount}.", {
                kind: kind(transaction.amount), amount: formatAmount(Math.abs(transaction.amount)),
                newKind: kind(value), newAmount: formatAmount(Math.abs(value)),
            })
        );
    } else {
        lines.push(window.t("Montant : {amount} devient {newAmount}.", { amount: formatAmount(transaction.amount), newAmount: formatAmount(value) }));
    }
    if (linked) {
        const partner = accountsList.find((account) => account.id === transaction.transfer_account_id);
        lines.push(partner
            ? window.t("C'est un virement : l'opération en face ({name}) passera à {amount}.", { name: partner.name, amount: formatAmount(-value) })
            : window.t("C'est un virement : l'opération en face passera à {amount}.", { amount: formatAmount(-value) }));
    }
    return window.ui.confirm({
        title: directionChanged ? window.t("Changer le sens de l'opération ?") : window.t("Modifier le montant du virement ?"),
        message: lines.join(" "),
        confirmLabel: window.t("Modifier"),
        danger: true,
    });
}

/**
 * Save a new amount, redraw the page (the balance of every later line moves) and offer to undo.
 * @param {object} transaction the row's transaction, before the change
 * @param {number} value new signed amount
 * @param {boolean} offerUndo show an "Annuler" button that puts the previous amount back
 */
async function saveTransactionAmount(transaction, value, offerUndo) {
    const previous = transaction.amount;
    try {
        await window.api.updateTransaction(transaction.id, {
            date: transaction.date,
            amount: value,
            payee: transaction.payee,
            memo: transaction.memo,
            category_id: transaction.category_id,
        });
    } catch (error) {
        window.showToast(error.message, true);
        await renderTransactionsTable();
        return;
    }
    // A field save still queued on this row must send the new amount, not put the old one back.
    transaction.amount = value;
    const undo = offerUndo
        ? { label: window.t("Annuler"), onClick: () => saveTransactionAmount({ ...transaction, amount: value }, previous, false) }
        : null;
    window.showToast(offerUndo ? window.t("Transaction mise à jour") : window.t("Montant rétabli"), false, undo);
    document.dispatchEvent(new CustomEvent("transactions:changed"));
    await renderTransactionsTable();
}

/**
 * The Solde column is shown on a single account sorted by date: the running balance has no
 * meaning across accounts, nor when lines are ordered by name or amount.
 * @returns {boolean}
 */
function balanceColumnShown() {
    return !isAllMode() && transactionsSort.key === "date";
}

/** Accessible names of the inline-edit fields (the column headers are not linked to them). */
const TX_FIELD_LABELS = { date: window.t("Date"), payee: window.t("Libellé"), memo: window.t("Mémo"), category_id: window.t("Catégorie") };

/**
 * Build one editable transaction row with DOM APIs (no innerHTML for user data, XSS hardening).
 * Fields save on blur (inputs) or change (category select), and only when their value changed.
 * The amount is a text field shown the French way ("1 234,50") and parsed on save.
 * @param {object} transaction
 * @param {string} baseOptionsHtml category options HTML built from escaped names
 * @param {boolean} showAccount true in cross-account mode: adds the Compte cell and hides Ventiler
 * @returns {HTMLTableRowElement}
 */
/**
 * The "!" marker button of a row: keeps a doubtful operation aside with an optional note.
 * Unflagged, a click asks for the note (empty is fine) and sets the marker; flagged, a click
 * shows the note and offers to remove it. A flagged row is tinted and its button stays
 * visible (see .tx-flagged in style.css), the note is the button's tooltip.
 * @param {HTMLTableRowElement} row
 * @param {object} transaction  row data; flagged and flag_note are updated in place
 * @returns {HTMLButtonElement}
 */
function buildFlagButton(row, transaction) {
    const button = window.ui.iconButton("circle-alert", "", "flag-btn");
    const paint = () => {
        const flagged = Boolean(transaction.flagged);
        row.classList.toggle("tx-flagged", flagged);
        button.classList.toggle("is-flagged", flagged);
        const label = flagged
            ? transaction.flag_note
                ? window.t("Opération marquée : {note} (cliquer pour retirer)", { note: transaction.flag_note })
                : window.t("Opération marquée (cliquer pour retirer)")
            : window.t("Marquer cette opération pour y revenir");
        button.title = label;
        button.setAttribute("aria-label", label);
        button.setAttribute("aria-pressed", String(flagged));
    };
    paint();
    button.addEventListener("click", async () => {
        try {
            if (transaction.flagged) {
                const confirmed = await window.ui.confirm({
                    title: window.t("Retirer le marqueur ?"),
                    message: transaction.flag_note ? window.t("Note : {flag_note}", { flag_note: transaction.flag_note }) : window.t("Cette opération n'a pas de note."),
                    confirmLabel: window.t("Retirer"),
                });
                if (!confirmed) return;
                const saved = await window.api.setFlag(transaction.id, false);
                Object.assign(transaction, { flagged: saved.flagged, flag_note: saved.flag_note });
            } else {
                const note = await window.ui.promptText({
                    title: window.t("Marquer cette opération"),
                    message: window.t("Une note courte pour s'en souvenir (facultative)."),
                    placeholder: window.t("Ex. achat inconnu, demander à ..."),
                    maxLength: 200,
                    confirmLabel: window.t("Marquer"),
                });
                if (note === null) return;
                const saved = await window.api.setFlag(transaction.id, true, note);
                Object.assign(transaction, { flagged: saved.flagged, flag_note: saved.flag_note });
            }
            paint();
            if (document.getElementById("transactions-flagged-only")?.checked) {
                await renderTransactionsTable();
            }
        } catch (error) {
            window.showToast(error.message, true);
        }
    });
    return button;
}

function buildTransactionRow(transaction, baseOptionsHtml, showAccount) {
    const row = document.createElement("tr");
    const transactionCategory = transaction.category_id ? categoriesById[transaction.category_id] : null;
    const categoryOptions = transactionCategory && transactionCategory.is_archived
        ? categoryOptionsHtml(transaction.category_id)
        : baseOptionsHtml;
    const rowOptionsHtml = withTransferGroup(
        categoryOptions, transferOptionsHtml(transaction.account_id, transaction.transfer_account_id)
    );

    txAppendCell(row, createClearedPill(transaction), "cleared-cell");
    txAppendCell(row, txFieldInput("date", transaction.date, "date"), "date-cell");
    if (showAccount) {
        const accountCell = txAppendCell(row, null, "account-cell");
        accountCell.textContent = transaction.account_name ?? "";
    }
    const payeeCell = txAppendCell(row, txFieldInput("text", transaction.payee, "payee"), "payee-cell");
    payeeCell.dataset.field = "payee";

    const categorySelect = document.createElement("select");
    categorySelect.dataset.field = "category_id";
    categorySelect.dataset.combo = "";
    categorySelect.setAttribute("aria-label", TX_FIELD_LABELS.category_id);
    categorySelect.disabled = Boolean(transaction.is_split);
    categorySelect.innerHTML = rowOptionsHtml;
    categorySelect.value = transaction.transfer_state && transaction.transfer_state !== "none" && transaction.transfer_account_id
        ? `${TRANSFER_VALUE_PREFIX}${transaction.transfer_account_id}`
        : (transaction.category_id ?? "");
    categorySelect.dataset.saved = categorySelect.value;
    // The wrapper keeps the source badge on the select's line.
    const categoryWrap = document.createElement("div");
    categoryWrap.className = "cell-flex";
    categoryWrap.appendChild(categorySelect);
    if (transaction.transfer_state === "pending") {
        const pending = document.createElement("span");
        pending.className = "pill warn transfer-pending";
        pending.textContent = window.t("en attente");
        pending.title = window.t("En attente de l'opération en face : elle sera reliée à l'import de l'autre compte");
        categoryWrap.appendChild(pending);
    }
    txAppendCell(row, categoryWrap, "category-cell");

    txAppendCell(row, txFieldInput("text", transaction.memo, "memo"), "memo-cell");
    // Money-style register: the amount is typed in Depense (stored negative) or Revenu.
    const debitInput = txAmountSideInput(transaction.amount < 0 ? -transaction.amount : null, "debit");
    const creditInput = txAmountSideInput(transaction.amount > 0 ? transaction.amount : null, "credit");
    // other-side-filled lets the phone layout show only the side that holds the amount.
    txAppendCell(row, debitInput, "amount debit-cell" + (transaction.amount > 0 ? " other-side-filled" : ""));
    txAppendCell(row, creditInput, "amount credit-cell" + (transaction.amount < 0 ? " other-side-filled" : ""));
    const balanceCell = txAppendCell(row, null, "amount balance-cell");
    balanceCell.hidden = !balanceColumnShown();
    if (transaction.running_balance !== null && transaction.running_balance !== undefined) {
        balanceCell.textContent = formatAmount(transaction.running_balance);
        balanceCell.classList.toggle("negative", transaction.running_balance < 0);
    }

    const actionsCell = txAppendCell(row, null, "actions");
    const actions = document.createElement("span");
    actions.className = "row-actions";
    actionsCell.appendChild(actions);
    actions.appendChild(buildFlagButton(row, transaction));
    refreshCategorySourceMarker(row, transaction.category_source);
    if (!transaction.is_split && !transaction.is_transfer) {
        const ruleButton = window.ui.iconButton(
            "wand-sparkles", window.t("Créer une règle depuis cette opération"), "create-rule-btn"
        );
        ruleButton.addEventListener("click", () => createRuleFromTransaction(transaction.id));
        actions.appendChild(ruleButton);
    }
    if (!showAccount) {
        const splitButton = window.ui.iconButton(
            "split",
            transaction.is_split ? window.t("Opération ventilée : modifier la ventilation") : window.t("Ventiler cette opération"),
            transaction.is_split ? "is-active" : ""
        );
        splitButton.dataset.ventilerTransaction = transaction.id;
        splitButton.addEventListener("click", async () => {
            await toggleSplitEditor(row, transaction);
        });
        actions.appendChild(splitButton);
    }
    if (transaction.transfer_state === "pending" && transaction.transfer_account_id) {
        const mirrorButton = window.ui.iconButton(
            "arrow-left-right", window.t("Créer l'opération en face dans l'autre compte"), "create-mirror-btn"
        );
        mirrorButton.addEventListener("click", () => createTransferMirror(transaction));
        actions.appendChild(mirrorButton);
    }
    const deleteButton = window.ui.iconButton("trash-2", window.t("Supprimer cette opération"), "danger");
    deleteButton.dataset.deleteTransaction = transaction.id;
    deleteButton.addEventListener("click", async () => {
        const label = `${window.ui.date(transaction.date)} ${transaction.payee ?? ""}`.trim();
        const confirmed = await window.ui.confirm({
            title: window.t("Supprimer cette opération ?"),
            message: window.t("{label}, {amount}. Cette action est définitive.", { label, amount: formatAmount(transaction.amount) }),
            confirmLabel: window.t("Supprimer"),
            danger: true,
        });
        if (!confirmed) {
            return;
        }
        try {
            await window.api.deleteTransaction(transaction.id);
            window.showToast(window.t("Transaction supprimée"));
            await renderTransactionsTable();
        } catch (error) {
            window.showToast(error.message, true);
        }
    });
    actions.appendChild(deleteButton);

    // One save at a time per row. Each PUT sends every field, so a second one built before the
    // first had answered would put the old value of the first field back (label then category).
    let saving = Promise.resolve();
    const queued = (task) => {
        saving = saving.then(task).catch((error) => window.showToast(error.message, true));
        return saving;
    };

    const saveAmount = async (side) => {
        const input = side === "debit" ? debitInput : creditInput;
        const other = side === "debit" ? creditInput : debitInput;
        if (input.value === input.dataset.saved) {
            return;
        }
        let value;
        if (input.value.trim() === "") {
            // Emptying one side keeps the other one; emptying the only filled side means 0.
            value = other.value.trim() === "" ? 0 : transaction.amount;
            if (value === transaction.amount) {
                input.dataset.saved = input.value;
                return;
            }
        } else {
            const typed = window.ui.parseAmount(input.value);
            if (typed === null) {
                window.showToast(window.t("Montant invalide (exemple : 21,20)"), true);
                input.value = input.dataset.saved;
                return;
            }
            // The column gives the sign: a depense is stored negative, a revenu positive.
            value = side === "debit" ? -Math.abs(typed) : Math.abs(typed);
        }
        if (value === transaction.amount) {
            input.value = input.dataset.saved;
            return;
        }
        if (!(await confirmAmountChange(transaction, value))) {
            input.value = input.dataset.saved;
            return;
        }
        await saveTransactionAmount(transaction, value, true);
    };
    debitInput.addEventListener("blur", () => queued(() => saveAmount("debit")));
    creditInput.addEventListener("blur", () => queued(() => saveAmount("credit")));

    const saveField = async (field) => {
        const input = row.querySelector(`input[data-field="${field}"], select[data-field="${field}"]`);
        if (input.tagName === "INPUT" && input.value === input.dataset.saved) {
            return;
        }
        let value;
        if (field === "category_id") {
            if (input.value.startsWith(TRANSFER_VALUE_PREFIX)) {
                await assignTransferFromRow(transaction, Number(input.value.slice(TRANSFER_VALUE_PREFIX.length)));
                return;
            }
            value = input.value ? Number(input.value) : null;
            if (value === null && transaction.is_transfer) {
                // Clearing the category of a transfer undoes it (the backend only does so for a real category).
                await releaseTransferFromRow(transaction);
                return;
            }
        } else if (field === "payee") {
            // The server takes an empty label, not a missing one.
            value = input.value;
        } else if (field === "date" && !input.value) {
            window.showToast(window.t("La date est obligatoire"), true);
            input.value = input.dataset.saved;
            return;
        } else {
            value = input.value || null;
        }
        try {
            const updated = await window.api.updateTransaction(transaction.id, {
                date: field === "date" ? value : transaction.date,
                amount: field === "amount" ? value : transaction.amount,
                payee: field === "payee" ? value : transaction.payee,
                memo: field === "memo" ? value : transaction.memo,
                category_id: field === "category_id" ? value : transaction.category_id,
            });
            if (field === "category_id" && transaction.is_transfer) {
                // A real category turned the transfer back into an ordinary operation.
                window.showToast(window.t("Virement délié"));
                document.dispatchEvent(new CustomEvent("transactions:changed"));
                await renderTransactionsTable();
                return;
            }
            transaction[field] = value;
            transaction.category_source = updated.category_source ?? null;
            refreshCategorySourceMarker(row, transaction.category_source);
            input.dataset.saved = input.value;
            window.showToast(window.t("Transaction mise à jour"));
            document.dispatchEvent(new CustomEvent("transactions:changed"));
        } catch (error) {
            window.showToast(error.message, true);
            // A list shows its choice as settled: go back to what is saved. Typed text stays.
            if (field === "category_id") {
                input.value = input.dataset.saved;
            }
        }
    };

    row.querySelectorAll("input[data-field], select[data-field]").forEach((field) => {
        const eventName = field.tagName === "SELECT" ? "change" : "blur";
        field.addEventListener(eventName, () => queued(() => saveField(field.dataset.field)));
    });
    return row;
}

/**
 * Whether an account receives bank statements, that is whether a file was imported into it.
 * The full Money rebuild (format MNY, one batch per account) is history, not a statement: a base
 * rebuilt from Money would otherwise count every account. An import history that cannot be read
 * counts as "yes", the careful answer for offerTransferMirror.
 * @param {number} accountId
 * @returns {Promise<boolean>}
 */
async function receivesStatements(accountId) {
    try {
        const imports = await window.api.listImports(accountId);
        return imports.some((batch) => String(batch.format ?? "").toUpperCase() !== "MNY");
    } catch (error) {
        return true;
    }
}

/**
 * Offer to create the opposite operation of a transfer whose target account does not hold it.
 * The dialog follows the target account. One that never received a statement can only get the
 * operation by hand: "Creer" is the default answer. One that receives statements will get it at
 * its next import, and an operation made by hand would then come twice: the dialog says so and
 * the default answer (Enter, Escape) is to wait.
 * @param {object} transaction the transfer side that exists (amount)
 * @param {number} targetAccountId account the opposite operation would be created in
 * @returns {Promise<boolean>} true when the user asked for the creation
 */
async function offerTransferMirror(transaction, targetAccountId) {
    const target = accountsList.find((account) => account.id === targetAccountId);
    const where = target ? target.name : window.t("l'autre compte");
    const missing = window.t("Aucune opération de {amount} n'existe en face dans {where}.", { amount: formatAmount(-transaction.amount), where });
    if (await receivesStatements(targetAccountId)) {
        return window.ui.confirm({
            title: window.t("Créer l'opération en face ?"),
            message: `${missing} ${window.t("Ce compte reçoit des relevés : elle arrivera avec le prochain import et sera reliée toute seule. Si vous la créez maintenant, la ligne du relevé prendra sa place à l'import.")}`,
            confirmLabel: window.t("Créer quand même"),
            cancelLabel: window.t("Laisser en attente"),
            // Not a deletion, but the same need: the risky button never has the default focus.
            danger: true,
        });
    }
    return window.ui.confirm({
        title: window.t("Créer l'opération en face ?"),
        message: window.t("{missing} La créer maintenant relie le virement tout de suite ; sinon il attend l'import de ce compte.", { missing }),
        confirmLabel: window.t("Créer"),
        cancelLabel: window.t("Laisser en attente"),
    });
}

/**
 * Make a row a transfer to an account, then redraw the table because the other side may be in
 * the same list. When the target account does not hold the opposite operation, the transfer is
 * first recorded as pending, then the user is offered to create that operation (offerTransferMirror);
 * declining leaves the transfer pending. Shows a toast saying what happened.
 * @param {object} transaction row data
 * @param {number} targetAccountId
 * @param {boolean} [createMirror=false] create the opposite operation without asking (the caller
 *   already did)
 */
async function assignTransferFromRow(transaction, targetAccountId, createMirror = false) {
    try {
        let result = await window.api.assignTransfer(transaction.id, targetAccountId, createMirror);
        if (result.state === "pending" && !createMirror && (await offerTransferMirror(transaction, targetAccountId))) {
            result = await window.api.assignTransfer(transaction.id, targetAccountId, true);
        }
        const messages = {
            linked: window.t("Virement relié à l'opération en face"),
            pending: window.t("Virement en attente : il sera relié à l'import de l'autre compte"),
            mirror_created: window.t("Opération en face créée"),
        };
        window.showToast(messages[result.state] ?? window.t("Virement enregistré"));
        document.dispatchEvent(new CustomEvent("transactions:changed"));
    } catch (error) {
        window.showToast(error.message, true);
    }
    await renderTransactionsTable();
}

/**
 * Undo the transfer of a row (both sides become ordinary operations), then redraw the table.
 * @param {object} transaction row data
 */
async function releaseTransferFromRow(transaction) {
    try {
        await window.api.unlinkTransfer(transaction.id);
        window.showToast(window.t("Virement délié"));
        document.dispatchEvent(new CustomEvent("transactions:changed"));
    } catch (error) {
        window.showToast(error.message, true);
    }
    await renderTransactionsTable();
}

/**
 * Arrows button of a pending transfer: make the same offer as when the transfer was chosen
 * (offerTransferMirror), then create the opposite operation in the target account.
 * @param {object} transaction a pending transfer row
 */
async function createTransferMirror(transaction) {
    if (await offerTransferMirror(transaction, transaction.transfer_account_id)) {
        await assignTransferFromRow(transaction, transaction.transfer_account_id, true);
    }
}

/**
 * Fetch the current page: the account list in single-account mode, or GET /transactions/search
 * with the exact-amount filter (tolerance 0) in cross-account mode.
 * @returns {Promise<{items: object[], total: number}>}
 */
async function fetchTransactionsPage() {
    const filters = currentFilters();
    const page = {
        limit: transactionsPageSize,
        offset: currentPage * transactionsPageSize,
        sort: transactionsSort.key,
        order: transactionsSort.order,
    };
    if (!isAllMode()) {
        return window.api.listAccountTransactions(currentAccountId, filters, page);
    }
    const amountInput = document.getElementById("transactions-amount");
    const amountFilter = parseAmountFilter(amountInput ? amountInput.value : "");
    amountInput?.setAttribute("aria-invalid", amountFilter ? "false" : "true");
    return window.api.searchTransactions(
        {
            text: filters.q,
            categoryId: filters.categoryId,
            uncategorizedOnly: filters.uncategorizedOnly,
            // Across accounts, "(non categorisees)" counts like the Summary alert: the accounts
            // left out of the uncategorized total are left out here too.
            skipExcludedAccounts: filters.uncategorizedOnly,
            pendingOnly: filters.pendingOnly,
            flaggedOnly: filters.flaggedOnly,
            dateFrom: filters.dateFrom,
            dateTo: filters.dateTo,
            amount: amountFilter ? amountFilter.amount : null,
            tolerance: 0,
            direction: amountFilter ? amountFilter.direction : "any",
        },
        page
    );
}

/**
 * Load the current page of the selected account (or of the cross-account search) and draw editable rows.
 * A field is saved when it loses focus (inputs) or changes (category select).
 */
async function renderTransactionsTable() {
    const tbody = document.getElementById("transactions-tbody");
    if (!tbody || !currentAccountId) {
        return;
    }

    const token = ++renderToken;
    const showAccount = isAllMode();
    applyTransactionsMode();
    // Recomputed at each draw: "Mois en cours" chosen yesterday must end today.
    applyTransactionsPeriod();
    syncTransactionsFilterReset();
    let transactions;
    let total;
    // LAST_PAGE ("oldest-first" order): the page number needs the total, so the first page is
    // asked for, then the last one when there are several. Costs one extra request only then.
    const wantLast = currentPage === LAST_PAGE;
    const fromStart = startDrawPending || wantLast;
    startDrawPending = false;
    if (wantLast) {
        currentPage = 0;
    }
    try {
        ({ items: transactions, total } = await fetchTransactionsPage());
        const lastPage = Math.max(0, Math.ceil(total / transactionsPageSize) - 1);
        // Also when the page shown no longer exists: its last row was deleted or filtered out.
        if (((wantLast && lastPage > 0) || currentPage > lastPage) && token === renderToken) {
            currentPage = lastPage;
            ({ items: transactions, total } = await fetchTransactionsPage());
        }
    } catch (error) {
        if (token === renderToken) {
            window.showToast(error.message, true);
        }
        return;
    }
    if (token !== renderToken) {
        return;
    }
    renderTransactionsPager(total);

    const baseOptionsHtml = categoryOptionsHtml(null);

    tbody.replaceChildren();
    for (const transaction of transactions) {
        tbody.appendChild(buildTransactionRow(transaction, baseOptionsHtml, showAccount));
    }
    // An empty list shows a message instead of a table reduced to its header.
    document.getElementById("transactions-scroll")?.toggleAttribute("hidden", transactions.length === 0);
    document.getElementById("transactions-empty")?.toggleAttribute("hidden", transactions.length > 0);
    // Opened at its start: show the latest operation, last row of the last page (oldest-first)
    // or first row of the first page (newest-first). Other draws (an edit, a page change) keep
    // the scroll position as before.
    if (fromStart) {
        scrollTransactionsTo(wantLast ? "end" : "start");
    } else {
        pendingScroll = null;
    }
    document.dispatchEvent(new CustomEvent("transactions:rendered"));
}

/**
 * Fill the account and category selects, then draw the table.
 * @param {string} [categoryFilterValue] value given to the category filter, which is rebuilt
 *   here: "" (all categories), a category id or UNCATEGORIZED_FILTER
 */
async function renderTransactionsTab(categoryFilterValue = "") {
    if (!document.getElementById("transactions-account-select")) {
        return;
    }

    let accounts, categories;
    try {
        [accounts, categories] = await Promise.all([window.api.listAccounts(), window.api.listCategories()]);
    } catch (error) {
        window.showToast(window.t("Les comptes et catégories n'ont pas pu être chargés : {message}", { message: error.message }), true);
        return;
    }
    applyReferenceLists(accounts, categories, categoryFilterValue);

    await renderTransactionsTable();
}

/**
 * Accounts and categories as last loaded, serialized (null before the first load). A later
 * showing of the page compares it with a fresh load to know whether the lists changed elsewhere
 * (Comptes, Categories, Claude) and its selects must be rebuilt.
 */
let referenceListsSignature = null;

/**
 * Add to the category filter the option of a category it does not list (an archived one, left
 * out of the list), so the filter can stay on it.
 * @param {HTMLSelectElement} filter the category filter of the page
 * @param {number|string|null} categoryId
 */
function ensureCategoryFilterOption(filter, categoryId) {
    const category = categoryId == null ? null : categoriesById[categoryId];
    if (category && ![...filter.options].some((option) => option.value === String(category.id))) {
        filter.insertAdjacentHTML("beforeend", `<option value="${category.id}">${escapeHtml(categoryLabel(category))}</option>`);
    }
}

/**
 * Take freshly loaded accounts and categories and rebuild every list made from them: the account
 * menu, the category filter and the category list of the entry form. The rows are not redrawn
 * here. The current account is kept; when it no longer exists (deleted meanwhile) or none was
 * chosen yet, the first open account takes its place.
 * @param {object[]} accounts answer of GET /accounts
 * @param {object[]} categories answer of GET /categories
 * @param {string} categoryFilterValue value given to the rebuilt category filter
 */
function applyReferenceLists(accounts, categories, categoryFilterValue) {
    const accountSelect = document.getElementById("transactions-account-select");
    const categoryFilter = document.getElementById("transactions-category-filter");
    categoriesById = Object.fromEntries(categories.map((c) => [c.id, c]));
    accountsList = accounts;
    referenceListsSignature = JSON.stringify([accounts, categories]);

    const allOption = document.createElement("option");
    allOption.value = ALL_ACCOUNTS;
    allOption.textContent = window.t("Tous les comptes");
    accountSelect.replaceChildren(allOption);
    // Closed accounts stay reachable to consult their history, grouped at the end.
    // Starred accounts first, then by name, in both groups (window.ui.accountsMenuOrder).
    const openAccounts = window.ui.accountsMenuOrder(accounts.filter((a) => !a.is_closed));
    const closedAccounts = window.ui.accountsMenuOrder(accounts.filter((a) => a.is_closed));
    const closedGroup = document.createElement("optgroup");
    closedGroup.label = window.t("Comptes clôturés");
    for (const account of [...openAccounts, ...closedAccounts]) {
        const option = document.createElement("option");
        option.value = String(account.id);
        option.textContent = account.is_closed ? `${account.name} (clos)` : account.name;
        (account.is_closed ? closedGroup : accountSelect).appendChild(option);
    }
    if (closedAccounts.length > 0) {
        accountSelect.appendChild(closedGroup);
    }
    const accountKnown = currentAccountId === ALL_ACCOUNTS || accounts.some((account) => account.id === currentAccountId);
    if (!accountKnown) {
        currentAccountId = accounts.length > 0 ? (openAccounts[0] ?? accounts[0]).id : null;
    }
    if (currentAccountId !== null) {
        accountSelect.value = String(currentAccountId);
    }

    categoryFilter.innerHTML =
        `<option value="">${window.t("Toutes catégories")}</option>` +
        `<option value="${UNCATEGORIZED_FILTER}">${window.t("(non catégorisées)")}</option>` +
        `<option value="${PENDING_FILTER}">${window.t("(virements en attente)")}</option>` +
        categoryOptionsHtml(null).replace(NO_CATEGORY_OPTION, "");
    ensureCategoryFilterOption(categoryFilter, categoryFilterValue);
    categoryFilter.value = categoryFilterValue;
    syncFormCategoryOptions(true);
}

/**
 * Reload the accounts and the categories when the page is shown again, and rebuild its lists and
 * rows only when they changed. The page used to load them on its first showing only: an account
 * created meanwhile in Comptes was missing from the account menu and from the "Virement :
 * <compte>" targets until the window was reloaded (C-199). Nothing is redrawn when nothing
 * changed, so the usual return to the page keeps its rows and any list left open; a redraw keeps
 * the account, the filters, the page and the scroll position.
 * A failed load is silent: the lists on screen stay usable and the next showing tries again.
 */
async function refreshReferenceLists() {
    const categoryFilter = document.getElementById("transactions-category-filter");
    if (!categoryFilter) {
        return;
    }
    let accounts, categories;
    try {
        [accounts, categories] = await Promise.all([window.api.listAccounts(), window.api.listCategories()]);
    } catch (error) {
        return;
    }
    if (JSON.stringify([accounts, categories]) === referenceListsSignature) {
        return;
    }
    const previousAccountId = currentAccountId;
    applyReferenceLists(accounts, categories, categoryFilter.value);
    if (currentAccountId !== previousAccountId) {
        // The account shown was deleted: the list starts again on the one that replaces it.
        currentPage = startPage();
    }
    // For the views that build their own selects from these lists (suggestions.js).
    document.dispatchEvent(new CustomEvent("transactions:lists-changed"));
    await renderTransactionsTable();
}

/**
 * Wire the account select, the filters and the manual entry form, then render the tab.
 */
function initTransactionsTab() {
    const accountSelect = document.getElementById("transactions-account-select");
    if (accountSelect) {
        accountSelect.addEventListener("change", () => {
            currentAccountId = accountSelect.value === ALL_ACCOUNTS ? ALL_ACCOUNTS : Number(accountSelect.value);
            currentPage = startPage();
            // An import belongs to one account: its filter means nothing on another one.
            transactionsImportFilter = null;
            syncImportFilterChip();
            renderTransactionsTable();
        });
    }
    document.getElementById("transactions-import-filter-clear")?.addEventListener("click", () => {
        transactionsImportFilter = null;
        syncImportFilterChip();
        currentPage = startPage();
        renderTransactionsTable();
    });

    document.getElementById("transactions-period").addEventListener("change", () => {
        applyTransactionsPeriod();
        currentPage = startPage();
        renderTransactionsTable();
    });
    document.getElementById("transactions-flagged-only")?.addEventListener("change", () => {
        currentPage = startPage();
        renderTransactionsTable();
    });
    document.getElementById("transactions-reset-filters").addEventListener("click", () => {
        clearTransactionsFilters();
        currentPage = startPage();
        renderTransactionsTable();
    });

    ["transactions-category-filter", "transactions-search", "transactions-date-from", "transactions-date-to",
        "transactions-amount"].forEach(
        (id) => {
            const el = document.getElementById(id);
            if (el) {
                el.addEventListener("change", () => {
                    if (id === "transactions-amount" && !parseAmountFilter(el.value)) {
                        window.showToast(window.t("Montant invalide (exemples : 21,20 ou -21,20)"), true);
                    }
                    currentPage = startPage();
                    renderTransactionsTable();
                });
            }
        }
    );

    const transactionForm = document.getElementById("transaction-form");
    if (transactionForm) {
        transactionForm.addEventListener("submit", async (event) => {
            event.preventDefault();
            if (currentAccountId === null || isAllMode()) {
                return;
            }
            const formData = new FormData(transactionForm);
            // The list holds categories and "Virement : <compte>" entries (value "transfer:<id>").
            const choice = formData.get("category_id") || "";
            const transferTarget = choice.startsWith(TRANSFER_VALUE_PREFIX)
                ? Number(choice.slice(TRANSFER_VALUE_PREFIX.length))
                : null;
            // A double click on the button would otherwise create the operation twice.
            const button = transactionForm.querySelector('button[type="submit"]') ?? transactionForm;
            await window.ui.busy(button, async () => {
                try {
                    const created = await window.api.createTransaction({
                        account_id: currentAccountId,
                        date: formData.get("date"),
                        amount: Number(formData.get("amount")),
                        payee: formData.get("payee"),
                        memo: formData.get("memo") || null,
                        category_id: choice && transferTarget === null ? Number(choice) : null,
                    });
                    transactionForm.reset();
                    if (transferTarget !== null) {
                        // Same path as choosing the transfer on the row: linked to the opposite
                        // operation when it exists, else pending with the offer to create it. It says
                        // what happened and redraws.
                        await assignTransferFromRow(created, transferTarget);
                        return;
                    }
                    window.showToast(window.t("Transaction ajoutée"));
                    await renderTransactionsTable();
                } catch (error) {
                    window.showToast(error.message, true);
                }
            });
        });
    }

    document.querySelectorAll("#transactions-table thead [data-sort]").forEach((button) => {
        button.addEventListener("click", () => {
            const key = button.dataset.sort;
            // A new column starts in its natural order: dates as chosen in Options (newest first,
            // or oldest first in the Money-like order), names A to Z, amounts largest expense
            // first; clicking again reverses it.
            const firstOrder = key === "payee" || key === "category" || key === "amount" ? "asc" : defaultDateOrder();
            transactionsSort = transactionsSort.key === key
                ? { key, order: transactionsSort.order === "asc" ? "desc" : "asc" }
                : { key, order: firstOrder };
            currentPage = startPage();
            renderTransactionsTable();
        });
    });

    // Loaded the first time the page is shown; later showings keep the account, page and filters,
    // finish the scroll to the last row left pending by a draw made while hidden, then pick up
    // the accounts and categories changed on another page (refreshReferenceLists).
    window.onTabShown("tab-transactions", ({ first }) => {
        if (first) {
            renderTransactionsTab();
            return;
        }
        if (pendingScroll) {
            scrollTransactionsTo(pendingScroll);
        }
        refreshReferenceLists();
    });
}

/**
 * Reload the category lookup used by the selects.
 */
async function loadTransactionCategories() {
    const categories = await window.api.listCategories();
    categoriesById = Object.fromEntries(categories.map((c) => [c.id, c]));
}

// Minimal entry point for suggestions.js (the "A valider" view).
window.transactionsUi = {
    categoryOptionsHtml,
    transferOptionsHtml,
    TRANSFER_VALUE_PREFIX,
    formatAmount,
    loadCategories: loadTransactionCategories,
    refreshTable: () => renderTransactionsTable(),
};

/**
 * Open the Transactions page on one account (used by the Comptes and Summary pages).
 * With uncategorizedOnly (or pendingOnly), the list is filtered on "(non categorisees)" (or
 * "(virements en attente)") and the text, date and amount filters are emptied, so it shows
 * exactly the lines counted on the Comptes page or in the Summary alert.
 * @param {number|string} accountId an account id or ALL_ACCOUNTS ("all")
 * @param {{uncategorizedOnly?: boolean, pendingOnly?: boolean}} [options]
 */
window.selectTransactionsAccount = function selectTransactionsAccount(accountId, options = {}) {
    currentAccountId = accountId;
    currentPage = startPage();
    transactionsImportFilter = null;
    syncImportFilterChip();
    if (options.uncategorizedOnly || options.pendingOnly) {
        clearTransactionsFilters();
    }
    const filter = options.uncategorizedOnly ? UNCATEGORIZED_FILTER : options.pendingOnly ? PENDING_FILTER : "";
    // notify: false, the page is rendered right below with the requested account and filter.
    window.activateTab("tab-transactions", { notify: false });
    renderTransactionsTab(filter);
};

/**
 * Open the Transactions page on the lines written by one import (Import page, after a commit).
 * The other filters are emptied so the list shows exactly the imported lines.
 * @param {number} accountId
 * @param {number} importBatchId
 * @param {string} label  text of the filter chip, e.g. "Import : 31 operations"
 */
window.selectTransactionsImport = function selectTransactionsImport(accountId, importBatchId, label) {
    currentAccountId = accountId;
    currentPage = startPage();
    clearTransactionsFilters();
    transactionsImportFilter = { id: importBatchId, label };
    syncImportFilterChip();
    window.activateTab("tab-transactions", { notify: false });
    renderTransactionsTab();
};

/**
 * Open the Transactions page filtered on one category (used by the Categories page). The other
 * filters are emptied: a search or a period left over would hide operations of the category.
 * @param {number} categoryId
 */
window.selectTransactionsCategory = function selectTransactionsCategory(categoryId) {
    currentPage = startPage();
    // The count on the Categories page covers every line, not those of the last import only.
    transactionsImportFilter = null;
    syncImportFilterChip();
    clearTransactionsFilters();
    window.activateTab("tab-transactions", { notify: false });
    renderTransactionsTab().then(() => {
        const filter = document.getElementById("transactions-category-filter");
        if (filter) {
            ensureCategoryFilterOption(filter, categoryId);
            filter.value = String(categoryId);
            // The draw above resolved the last page of the unfiltered list: start again for
            // the filtered one, or the page asked for may lie past its end.
            currentPage = startPage();
            renderTransactionsTable();
        }
    });
};

document.addEventListener("DOMContentLoaded", initTransactionsTab);

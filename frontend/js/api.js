/**
 * REST client shared by every tab, exposed as window.api.
 * Each function maps to one backend route and is named after it. Errors are thrown as
 * Error with the server "detail" message when there is one and a French sentence otherwise
 * (never the route or the browser's own English text), except for the account folder
 * routes, which answer {ok, status, body} (see folderRequest). Also defines window.showToast.
 */

const API_BASE = "";

/**
 * Show the lock screen when the server refused a request because the application is locked
 * (423) or the browser holds no valid session (401). The screen reads the lock state itself.
 * @param {Response} response answer of a fetch call
 */
function lockIfRefused(response) {
    if ((response.status === 401 || response.status === 423) && window.lock) {
        window.lock.show();
    }
}

const UNREACHABLE_MESSAGE = window.t("NovaCompte ne répond pas : vérifiez que l'application est lancée");
const REFUSED_INPUT_MESSAGE = window.t("Saisie refusée : vérifiez les champs et réessayez");

/**
 * fetch with a French error when the server cannot be reached at all (the browser only says
 * "Failed to fetch").
 * @param {string} path route path
 * @param {RequestInit} [options]
 * @returns {Promise<Response>}
 */
async function send(path, options) {
    try {
        return await fetch(`${API_BASE}${path}`, options);
    } catch {
        throw new Error(UNREACHABLE_MESSAGE);
    }
}

/**
 * Turn a refused answer into the Error to throw, and show the lock screen on 401/423. The
 * message is the server's "detail" when it is a text; a validation list (422) or no body at all
 * gets a French sentence (C-226). The status lets a page word its own message (the Bourse tab
 * tells 503 from 409).
 * @param {Response} response a response that is not ok
 * @returns {Promise<Error>} with `status`
 */
async function responseError(response) {
    lockIfRefused(response);
    const body = window.i18n.fromServer(await response.json().catch(() => null));
    const detail = body && typeof body.detail === "string" ? body.detail : null;
    const fallback = response.status === 422 ? REFUSED_INPUT_MESSAGE : window.t("Erreur inattendue (code {status})", { status: response.status });
    const error = new Error(detail || fallback);
    error.status = response.status;
    return error;
}

/**
 * Call a JSON route and return the decoded body (null for 204).
 * @param {string} path route path, for example "/accounts"
 * @param {RequestInit} [options] fetch options (method, body...)
 * @returns {Promise<any>}
 * @throws {Error} see responseError and send
 */
async function request(path, options = {}) {
    const response = await send(path, {
        headers: { "Content-Type": "application/json", "Accept-Language": window.i18n.lang },
        ...options,
    });
    if (!response.ok) {
        throw await responseError(response);
    }
    if (response.status === 204) {
        return null;
    }
    return window.i18n.fromServer(await response.json());
}

async function getHealth() {
    return request("/health");
}

/**
 * Mark the page with the "server-mode" body class when the server runs in Docker server mode,
 * so that the CSS hides the elements flagged "exe-only" (explorer, local data folder, Claude
 * Code CLI buttons), and tell platform.js which system NovaCompte runs on. Read once at load, on every screen including the lock wizard. Failures
 * are silent: the page then keeps the executable layout.
 * @returns {Promise<void>}
 */
async function applyServerMode() {
    try {
        const health = await getHealth();
        if (health && health.server_mode === true) {
            document.body.classList.add("server-mode");
        }
        window.platform.learn(health);
    } catch {
        // Health unavailable: keep the default layout.
        window.platform.learn(null);
    }
}

document.addEventListener("DOMContentLoaded", applyServerMode);

async function listPersons() {
    return request("/persons");
}

async function createPerson(payload) {
    return request("/persons", { method: "POST", body: JSON.stringify(payload) });
}

async function updatePerson(id, payload) {
    return request(`/persons/${id}`, { method: "PUT", body: JSON.stringify(payload) });
}

async function deletePerson(id) {
    return request(`/persons/${id}`, { method: "DELETE" });
}

async function listAccounts() {
    return request("/accounts");
}

async function createAccount(payload) {
    return request("/accounts", { method: "POST", body: JSON.stringify(payload) });
}

async function updateAccount(id, payload) {
    return request(`/accounts/${id}`, { method: "PUT", body: JSON.stringify(payload) });
}

async function deleteAccount(id) {
    return request(`/accounts/${id}`, { method: "DELETE" });
}

/**
 * Current balance of every account in one call (GET /accounts/balances).
 * @returns {Promise<{account_id: number, balance: number}[]>}
 */
async function listAccountBalances() {
    return request("/accounts/balances");
}

async function getAccountBalance(id) {
    return request(`/accounts/${id}/balance`);
}

/**
 * Uncategorized transactions of every account (GET /accounts/uncategorized-counts).
 * @returns {Promise<{account_id: number, count: number, excluded: boolean}[]>} excluded mirrors
 *   the account's exclude_from_uncategorized flag
 */
async function listUncategorizedCounts() {
    return request("/accounts/uncategorized-counts");
}

/**
 * How up to date every account is (GET /accounts/freshness), closed ones included.
 * @returns {Promise<{account_id: number, last_operation_date: string|null, last_import_at: string|null}[]>}
 *   last_operation_date ignores operations dated after today; last_import_at is a naive UTC datetime
 */
async function listAccountFreshness() {
    return request("/accounts/freshness");
}

async function listCategories() {
    return request("/categories");
}

async function createCategory(payload) {
    return request("/categories", { method: "POST", body: JSON.stringify(payload) });
}

async function updateCategory(id, payload) {
    return request(`/categories/${id}`, { method: "PUT", body: JSON.stringify(payload) });
}

/**
 * How many operations, split parts, rules, payee memories and suggestions use a category (GET /categories/{id}/usage).
 * @param {number} id
 * @returns {Promise<{transactions: number, splits: number, rules: number, memories: number, suggestions: number}>}
 */
async function getCategoryUsage(id) {
    return request(`/categories/${id}/usage`);
}

/**
 * Rules filing operations under a category or its sub-categories (I-236).
 * @param {number} id category id
 * @returns {Promise<{id: number, label: string, category_path: string, status: string}[]>}
 */
async function getCategoryRules(id) {
    return request(`/categories/${id}/rules`);
}

/**
 * Merge a category into another: every use moves to targetId, then the category is deleted (POST /categories/{id}/merge).
 * @param {number} id category to merge (deleted)
 * @param {number} targetId category that takes over
 * @returns {Promise<{transactions_moved: number, splits_moved: number, rules_moved: number, backup: string|null}>}
 */
async function mergeCategory(id, targetId) {
    return request(`/categories/${id}/merge`, { method: "POST", body: JSON.stringify({ target_id: targetId }) });
}

async function deleteCategory(id) {
    return request(`/categories/${id}`, { method: "DELETE" });
}

async function archiveCategory(id, isArchived) {
    return request(`/categories/${id}/archive`, {
        method: "PATCH",
        body: JSON.stringify({ is_archived: isArchived }),
    });
}

async function seedCategories() {
    return request("/categories/seed", { method: "POST" });
}

/**
 * Download the category tree as a file (GET /categories/export).
 * @param {"csv"|"json"} format CSV for Excel or complete JSON
 * @returns {Promise<Blob>}
 */
async function exportCategories(format) {
    const response = await send(`/categories/export?format=${encodeURIComponent(format)}`);
    if (!response.ok) {
        throw await responseError(response);
    }
    return response.blob();
}

/**
 * Upload a CSV or JSON category file for analysis (POST /categories/import/analyze, multipart).
 * Nothing is written: the result lists what would be created, updated and lost.
 * @param {File} file
 * @returns {Promise<object>} {entries, created, updated, unchanged, lost, targets}
 * @throws {Error} with the server message when the file cannot be read
 */
async function analyzeCategoriesImport(file) {
    const formData = new FormData();
    formData.set("file", file);
    const response = await send("/categories/import/analyze", { method: "POST", body: formData });
    if (!response.ok) {
        throw await responseError(response);
    }
    return window.i18n.fromServer(await response.json());
}

/**
 * Replace the category tree by the analyzed entries (POST /categories/import/apply).
 * @param {object[]} entries the entries of the analysis, unchanged
 * @param {Object<string, string|null>} replacements lost category id -> entry key, or null for no category
 * @returns {Promise<object>} counts and the backup file name
 */
async function applyCategoriesImport(entries, replacements) {
    return request("/categories/import/apply", {
        method: "POST",
        body: JSON.stringify({ entries, replacements }),
    });
}

/**
 * Transactions of an account, filtered and paginated.
 * @param {number} accountId
 * @param {{categoryId?, uncategorizedOnly?, q?, dateFrom?, dateTo?}} [filters] uncategorizedOnly keeps
 *   the transactions without category that are neither split nor transfers
 * @param {{limit?, offset?, sort?, order?}} [page] sort: date | payee | amount | category, order: asc | desc
 * @returns {Promise<{items: object[], total: number}>} total comes from the X-Total-Count header;
 *   each item has running_balance, the account balance right after it
 */
async function listAccountTransactions(accountId, filters = {}, page = {}) {
    const params = new URLSearchParams();
    if (filters.categoryId) params.set("category_id", filters.categoryId);
    if (filters.uncategorizedOnly) params.set("uncategorized_only", "true");
    if (filters.importBatchId) params.set("import_batch_id", filters.importBatchId);
    if (filters.flaggedOnly) params.set("flagged_only", "true");
    if (filters.pendingOnly) params.set("pending_only", "true");
    if (filters.q) params.set("q", filters.q);
    if (filters.dateFrom) params.set("date_from", filters.dateFrom);
    if (filters.dateTo) params.set("date_to", filters.dateTo);
    if (page.limit) params.set("limit", page.limit);
    if (page.offset) params.set("offset", page.offset);
    if (page.sort) params.set("sort", page.sort);
    if (page.order) params.set("order", page.order);
    const query = params.toString();
    const response = await send(`/accounts/${accountId}/transactions${query ? `?${query}` : ""}`, {
        headers: { "Content-Type": "application/json" },
    });
    if (!response.ok) {
        throw await responseError(response);
    }
    const items = await response.json();
    const total = Number(response.headers.get("X-Total-Count") ?? items.length);
    return { items, total };
}

async function createTransaction(payload) {
    return request("/transactions", { method: "POST", body: JSON.stringify(payload) });
}

async function updateTransaction(id, payload) {
    return request(`/transactions/${id}`, { method: "PUT", body: JSON.stringify(payload) });
}

async function deleteTransaction(id) {
    return request(`/transactions/${id}`, { method: "DELETE" });
}

/**
 * Make a transaction a transfer to an account (POST /transfers/assign).
 * Links the opposite operation when it exists, otherwise leaves the transaction pending,
 * or creates the opposite operation when createMirror is true.
 * @param {number} transactionId
 * @param {number} targetAccountId
 * @param {boolean} [createMirror=false]
 * @returns {Promise<{state: string, linked_transaction_id: number|null}>} state: linked, pending or mirror_created
 */
async function assignTransfer(transactionId, targetAccountId, createMirror = false) {
    return request("/transfers/assign", {
        method: "POST",
        body: JSON.stringify({
            transaction_id: transactionId,
            target_account_id: targetAccountId,
            create_mirror: createMirror,
        }),
    });
}

/**
 * Probable transfer pairs: VIR label, opposite amounts, two accounts, 3 days apart at most (GET /transfers/suggestions).
 * @returns {Promise<Array<{transaction_a: object, transaction_b: object, date_diff_days: number}>>}
 */
async function listTransferSuggestions() {
    return request("/transfers/suggestions");
}

/**
 * Link two operations as the two sides of one transfer (POST /transfers/link).
 * @param {number} transactionId
 * @param {number} otherTransactionId
 */
async function linkTransfer(transactionId, otherTransactionId) {
    return request("/transfers/link", {
        method: "POST",
        body: JSON.stringify({ transaction_id: transactionId, linked_transaction_id: otherTransactionId }),
    });
}

/**
 * Set a probable pair aside: it is not a transfer and is no longer suggested (POST /transfers/dismiss).
 * @param {number} transactionId
 * @param {number} otherTransactionId
 */
async function dismissTransferSuggestion(transactionId, otherTransactionId) {
    return request("/transfers/dismiss", {
        method: "POST",
        body: JSON.stringify({ transaction_id: transactionId, other_transaction_id: otherTransactionId }),
    });
}

/**
 * Undo a transfer (POST /transfers/unlink): both sides become ordinary operations again.
 * @param {number} transactionId
 */
async function unlinkTransfer(transactionId) {
    return request("/transfers/unlink", {
        method: "POST",
        body: JSON.stringify({ transaction_id: transactionId }),
    });
}

// ---- Abonnements tab ----

/**
 * Query string of the /subscriptions routes.
 * @param {{account_ids?: number[], person_ids?: number[], tracked?: string}} choice the accounts looked at, as for netWorth
 */
function subscriptionQuery(choice) {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(choice)) [value].flat().forEach((item) => query.append(key, item));
    return query.size ? `?${query}` : "";
}

/**
 * Regular payments: followed, proposed, cancelled, dismissed, with their cost and alerts (GET /subscriptions).
 * Every write below returns this same overview.
 * @param {object} [choice] see subscriptionQuery
 * @returns {Promise<{items: object[], proposals: object[], ended: object[], dismissed: object[], totals: object[], alerts: object[], hidden: number}>}
 */
async function listSubscriptions(choice = {}) {
    return request(`/subscriptions${subscriptionQuery(choice)}`);
}

/**
 * Follow or dismiss payments, all or nothing (POST /subscriptions).
 * @param {object[]} decisions {rhythm, status, name?, kind?, note?} with key and amount (a proposal) or transaction_id
 * @param {object} [choice] see subscriptionQuery
 */
async function decideSubscriptions(decisions, choice = {}) {
    return request(`/subscriptions${subscriptionQuery(choice)}`, { method: "POST", body: JSON.stringify({ decisions }) });
}

/**
 * Change a followed payment (PATCH /subscriptions/{id}): name, kind, rhythm, note, status, ended_on, seen.
 * @param {number} id
 * @param {object} changes
 * @param {object} [choice] see subscriptionQuery
 */
async function updateSubscription(id, changes, choice = {}) {
    return request(`/subscriptions/${id}${subscriptionQuery(choice)}`, { method: "PATCH", body: JSON.stringify(changes) });
}

/**
 * Names, operations and candidates of a followed payment (GET /subscriptions/{id}/links).
 * @param {number} id
 * @param {string} [text] look for the candidates by their label instead
 * @returns {Promise<{names: object[], operations: object[], detached: object[], candidates: object[]}>}
 */
async function getSubscriptionLinks(id, text = "") {
    const query = new URLSearchParams({ text });
    return request(`/subscriptions/${id}/links?${query}`);
}

/**
 * Attach operations to a followed payment, or take them out (POST /subscriptions/{id}/links).
 * @param {number} id
 * @param {number[]} transactionIds
 * @param {boolean} attached
 * @param {object} [choice] see subscriptionQuery
 * @returns {Promise<object>} the whole overview
 */
async function linkSubscription(id, transactionIds, attached, choice = {}) {
    const body = JSON.stringify({ transaction_ids: transactionIds, attached });
    return request(`/subscriptions/${id}/links${subscriptionQuery(choice)}`, { method: "POST", body });
}

/**
 * Drop a name learned by attaching an operation (DELETE /subscriptions/{id}/names/{nameId}).
 * @param {number} id
 * @param {number} nameId
 * @param {object} [choice] see subscriptionQuery
 * @returns {Promise<object>} the whole overview
 */
async function forgetSubscriptionName(id, nameId, choice = {}) {
    return request(`/subscriptions/${id}/names/${nameId}${subscriptionQuery(choice)}`, { method: "DELETE" });
}

/**
 * Drop a decision (DELETE /subscriptions/{id}): the payment is proposed again.
 * @param {number} id
 * @param {object} [choice] see subscriptionQuery
 */
async function forgetSubscription(id, choice = {}) {
    return request(`/subscriptions/${id}${subscriptionQuery(choice)}`, { method: "DELETE" });
}

/**
 * Cross-account search (GET /transactions/search).
 * @param {object} filters text, amount, tolerance, direction (any, expense, income), accountId, dateFrom, dateTo, categoryId,
 *   uncategorizedOnly
 * @param {{limit?: number, offset?: number}} page
 * @returns {Promise<{total: number, items: object[]}>}
 */
async function searchTransactions(filters = {}, page = {}) {
    const params = new URLSearchParams();
    if (filters.text) params.set("text", filters.text);
    if (filters.amount !== undefined && filters.amount !== null) params.set("amount", filters.amount);
    if (filters.tolerance !== undefined && filters.tolerance !== null) params.set("tolerance", filters.tolerance);
    if (filters.direction) params.set("direction", filters.direction);
    if (filters.accountId) params.set("account_id", filters.accountId);
    if (filters.dateFrom) params.set("date_from", filters.dateFrom);
    if (filters.dateTo) params.set("date_to", filters.dateTo);
    if (filters.categoryId) params.set("category_id", filters.categoryId);
    if (filters.uncategorizedOnly) params.set("uncategorized_only", "true");
    if (filters.flaggedOnly) params.set("flagged_only", "true");
    if (filters.pendingOnly) params.set("pending_only", "true");
    if (filters.skipExcludedAccounts) params.set("skip_excluded_accounts", "true");
    if (page.limit) params.set("limit", page.limit);
    if (page.offset) params.set("offset", page.offset);
    if (page.sort) params.set("sort", page.sort);
    if (page.order) params.set("order", page.order);
    const query = params.toString();
    return request(`/transactions/search${query ? `?${query}` : ""}`);
}

/**
 * Set or remove the "!" marker of a transaction (PUT /transactions/{id}/flag).
 * @param {number} id
 * @param {boolean} flagged
 * @param {string|null} note  optional short note, dropped when the marker is removed
 */
async function setFlag(id, flagged, note = null) {
    return request(`/transactions/${id}/flag`, {
        method: "PUT",
        body: JSON.stringify({ flagged, note }),
    });
}

/**
 * Clear or un-clear a transaction (PUT /transactions/{id}/cleared).
 * @param {number} id
 * @param {boolean} cleared
 * @param {boolean} [confirmReconciled] required to un-clear a reconciled transaction (409 otherwise)
 * @returns {Promise<object>} the updated transaction
 */
async function setCleared(id, cleared, confirmReconciled = false) {
    return request(`/transactions/${id}/cleared`, {
        method: "PUT",
        body: JSON.stringify({ cleared, confirm_reconciled: confirmReconciled }),
    });
}

/**
 * Reconciliation state of an account for a statement date (GET /accounts/{id}/reconcile).
 * @param {number} accountId
 * @param {string} statementDate YYYY-MM-DD
 * @returns {Promise<object>} reconciled_balance, last_reconciliation, items
 */
async function reconcileState(accountId, statementDate) {
    return request(`/accounts/${accountId}/reconcile?statement_date=${encodeURIComponent(statementDate)}`);
}

/**
 * Finish a reconciliation (POST /accounts/{id}/reconcile).
 * @param {number} accountId
 * @param {{statement_date: string, statement_balance: number, transaction_ids: number[]}} payload
 * @returns {Promise<{reconciled: number, reconciliation_id: number}>}
 */
async function finishReconciliation(accountId, payload) {
    return request(`/accounts/${accountId}/reconcile`, { method: "POST", body: JSON.stringify(payload) });
}

async function listTransactionSplits(transactionId) {
    return request(`/transactions/${transactionId}/splits`);
}

async function setTransactionSplits(transactionId, splits) {
    return request(`/transactions/${transactionId}/splits`, {
        method: "PUT",
        body: JSON.stringify({ splits }),
    });
}

/**
 * Upload a QIF/OFX file for analysis (multipart form).
 * @param {number} accountId
 * @param {File} file
 * @returns {Promise<object>} preview with its token
 */
async function analyzeImport(accountId, file) {
    const formData = new FormData();
    formData.set("account_id", accountId);
    formData.set("file", file);
    const response = await send("/imports/analyze", { method: "POST", body: formData });
    if (!response.ok) {
        throw await responseError(response);
    }
    return window.i18n.fromServer(await response.json());
}

/**
 * Read an analyzed CSV again with other columns (POST /imports/analysis/{token}/columns).
 * @param {string} token token of the analysis, kept by the answer
 * @param {object} mapping column numbers: date, label, amount or debit and credit, balance, memo, account...
 * @returns {Promise<object>} same shape as analyzeImport
 */
async function rereadCsv(token, mapping) {
    return request(`/imports/analysis/${encodeURIComponent(token)}/columns`, {
        method: "POST",
        body: JSON.stringify(mapping),
    });
}

/**
 * Forget an analysis that will not be committed: the server deletes its cached file
 * (DELETE /imports/analysis/{token}). Harmless for an unknown or committed token.
 * @param {string} token token of the analysis
 * @returns {Promise<{removed: number}>}
 */
async function discardImportAnalysis(token) {
    return request(`/imports/analysis/${encodeURIComponent(token)}`, { method: "DELETE" });
}

/**
 * Write an analyzed file (POST /imports/commit).
 * @param {string} token token of the analysis
 * @param {number[]} [includeLines=[]] preview positions of probable duplicates to import anyway
 * @param {object[]} [edits=[]] corrections typed in the preview: {position, category_id?, memo?}
 * @returns {Promise<object>} {import_batch_id, summary}
 */
async function commitImport(token, includeLines = [], edits = []) {
    return request("/imports/commit", {
        method: "POST",
        body: JSON.stringify({ token, include_lines: includeLines, edits }),
    });
}

/**
 * Whether the Money import can be offered (GET /imports/money/available): the database holds no account
 * and no transaction (available), and this installation holds the Java runtime that reads the file (java).
 * running is true while an import runs (available is then false): the server answers it even while the
 * import has the database out, so a page whose answer was lost can wait for the end.
 * @param {{background?: boolean}} [options] background keeps the call out of the activity indicator (polling)
 * @returns {Promise<{available: boolean, java: boolean, running: boolean}>}
 */
async function getMoneyImportAvailability(options = {}) {
    return request("/imports/money/available", { background: Boolean(options.background) });
}

/**
 * Import a Microsoft Money file (.mny) and its password into the empty database (POST /imports/money, multipart).
 * The password travels in the request body only, never in the URL, and is not kept anywhere.
 * @param {File} file the .mny file
 * @param {string} password the Money file password, empty when the file has none
 * @returns {Promise<object>} counters and the balance of every account
 * @throws {Error} with the server message (non empty database, wrong password, not a Money file, operation running).
 *   The error carries lostAnswer = true when no answer can be trusted: the network failed without any HTTP
 *   response, or a gateway answered 502, 503 or 504. The import may then have finished on the server, so the
 *   caller must ask the server before offering a new try.
 */
async function importMoneyFile(file, password) {
    const formData = new FormData();
    formData.set("file", file);
    formData.set("password", password);
    const lostMessage = window.t("La connexion avec NovaCompte a été interrompue pendant la reprise.");
    let response;
    try {
        response = await fetch(`${API_BASE}/imports/money`, { method: "POST", body: formData });
    } catch (networkError) {
        const error = new Error(lostMessage);
        error.lostAnswer = true;
        throw error;
    }
    if (!response.ok) {
        lockIfRefused(response);
        const body = window.i18n.fromServer(await response.json().catch(() => null));
        const detail = body && typeof body.detail === "string" ? body.detail : null;
        const lostAnswer = [502, 503, 504].includes(response.status);
        // A gateway answers with its own page (no JSON detail): the user reads a French text, never the status line.
        const error = new Error(lostAnswer ? lostMessage : detail || window.t("Erreur inattendue pendant la reprise (code {status}).", { status: response.status }));
        error.status = response.status;
        error.lostAnswer = lostAnswer;
        throw error;
    }
    return window.i18n.fromServer(await response.json());
}

/**
 * The summary of the last successful Money import, given once (GET /imports/money/last-result).
 * Lets the page show the result of an import whose answer it never received (the first-run wizard
 * or a lost connection).
 * @returns {Promise<object|null>} the summary, or null (HTTP 204) when there is none
 */
async function takeMoneyImportResult() {
    return request("/imports/money/last-result");
}

/**
 * The original file of an encrypted statement copy of the imports folder (POST /imports/decrypt).
 * @param {File} file the .enc copy
 * @returns {Promise<Blob>}
 * @throws {Error} with the server message when the file is not a copy of this base
 */
async function decryptImportCopy(file) {
    const formData = new FormData();
    formData.set("file", file);
    const response = await send("/imports/decrypt", { method: "POST", body: formData });
    if (!response.ok) {
        throw await responseError(response);
    }
    return response.blob();
}

/**
 * Import history, newest first (GET /imports).
 * @param {number|null} accountId optional account filter
 * @returns {Promise<object[]>}
 */
async function listImports(accountId) {
    const query = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
    return request(`/imports${query}`);
}

/**
 * What undoing an import would delete (GET /imports/{id}/undo-preview).
 * @param {number} id import batch id
 * @returns {Promise<object>}
 */
async function undoImportPreview(id) {
    return request(`/imports/${id}/undo-preview`);
}

/**
 * Undo an import (DELETE /imports/{id}); a backup is made first.
 * @param {number} id import batch id
 * @returns {Promise<object>} deletion counts and backup file name
 */
async function undoImport(id) {
    return request(`/imports/${id}`, { method: "DELETE" });
}

async function runReport(params) {
    return request("/reports/run", { method: "POST", body: JSON.stringify(params) });
}

async function listSavedReports() {
    return request("/reports/saved");
}

async function createSavedReport(payload) {
    return request("/reports/saved", { method: "POST", body: JSON.stringify(payload) });
}

/**
 * Delete a saved report.
 * @param {number} id
 * @param {boolean} [force=false] also remove the dashboard blocks that draw it (the server
 *     answers 409 otherwise when there are some)
 */
async function deleteSavedReport(id, force = false) {
    return request(`/reports/saved/${id}${force ? "?force=true" : ""}`, { method: "DELETE" });
}

/**
 * Nodes and links of a Sankey diagram for pivot parameters.
 * @param {object} params pivot parameters
 * @param {"expense"|"income"|"flow"} direction
 * @param {1|2} depth 1 = categories, 2 = with sub-categories
 */
async function runSankey(params, direction, depth) {
    return request("/reports/sankey", { method: "POST", body: JSON.stringify({ params, direction, depth }) });
}

async function listDashboardBlocks() {
    return request("/dashboard/blocks");
}

/**
 * Add a dashboard block.
 * @param {object} payload one source (builtin_key, saved_report_id or report {name, config})
 *     plus display, width, options
 */
async function addDashboardBlock(payload) {
    return request("/dashboard/blocks", { method: "POST", body: JSON.stringify(payload) });
}

async function updateDashboardBlock(id, payload) {
    return request(`/dashboard/blocks/${id}`, { method: "PATCH", body: JSON.stringify(payload) });
}

/**
 * Set the reading order of the dashboard.
 * @param {number[]} blockIds every block id, in the new order
 */
async function orderDashboardBlocks(blockIds) {
    return request("/dashboard/blocks/order", { method: "PUT", body: JSON.stringify({ block_ids: blockIds }) });
}

/**
 * Remove a dashboard block.
 * @param {number} id
 * @param {boolean} [deleteReport=false] also delete its saved report when nothing else draws it
 */
async function removeDashboardBlock(id, deleteReport = false) {
    return request(`/dashboard/blocks/${id}${deleteReport ? "?delete_report=true" : ""}`, { method: "DELETE" });
}

async function runPivot(params) {
    return request("/reports/pivot", { method: "POST", body: JSON.stringify(params) });
}

/**
 * Lines behind one pivot cell.
 * @param {object} params pivot parameters of the displayed result
 * @param {string|null} rowKey row key, null for a total line
 * @param {string|null} columnKey column key, null for the Total column
 * @param {string|null} section "income" / "expense" to stay in one section, null for both
 */
async function pivotCell(params, rowKey, columnKey, section = null) {
    return request("/reports/pivot/cell", {
        method: "POST",
        body: JSON.stringify({ params, row_key: rowKey, column_key: columnKey, section }),
    });
}

async function listPivotFavorites() {
    return request("/reports/pivot/saved");
}

async function savePivotFavorite(name, config) {
    return request("/reports/pivot/saved", { method: "POST", body: JSON.stringify({ name, config }) });
}

async function updatePivotFavorite(id, name, config) {
    return request(`/reports/pivot/saved/${id}`, { method: "PUT", body: JSON.stringify({ name, config }) });
}

/**
 * Pivot report as CSV.
 * @param {object} params pivot parameters
 * @returns {Promise<Blob>}
 */
async function exportPivot(params) {
    const response = await send("/reports/pivot/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(params),
    });
    if (!response.ok) {
        throw await responseError(response);
    }
    return response.blob();
}

/**
 * Query string of the net worth routes: the missing values are left out, a list is repeated
 * once per value.
 * @param {{date_from: string, date_to: string, account_ids?: number[]}} params
 * @returns {string}
 */
function netWorthQuery(params) {
    if (!params.date_from || !params.date_to) {
        throw new Error(window.t("Renseignez les deux dates"));
    }
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
        for (const item of Array.isArray(value) ? value : [value]) {
            if (item !== null && item !== undefined) query.append(key, item);
        }
    }
    return query.toString();
}

/**
 * Net worth over a period, at each month end or on each day it changes.
 * @param {object} params date_from and date_to (YYYY-MM-DD), step (month or day), group_by (total,
 *     account, person, account_type or availability), and the choice of the accounts: account_ids,
 *     person_ids, account_types, availabilities, tracked (without, with or only)
 * @returns {Promise<object>} {series, points, accounts, currency, other_currencies}
 */
async function netWorth(params) {
    return request(`/reports/net-worth?${netWorthQuery(params)}`);
}

/**
 * Printable review of a period (GET /reports/review): key figures, net worth, income and expenses, largest
 * expenses, followed payments, securities, loans.
 * @param {object} params date_from, date_to, and the choice of the accounts, as for netWorth
 * @returns {Promise<object>}
 */
async function review(params) {
    return request(`/reports/review?${netWorthQuery(params)}`);
}

/**
 * A page of the operations that explain the daily curve, each with the balance after it.
 * @param {object} params those of netWorth, with offset, limit and day (page of that day)
 * @returns {Promise<object>} {rows, total, offset, initial_balance, final_balance, currency}
 */
async function netWorthOperations(params) {
    return request(`/reports/net-worth/operations?${netWorthQuery(params)}`);
}

/**
 * What the net worth view shows under its curve, as CSV.
 * @param {object} params those of netWorth
 * @returns {Promise<Blob>}
 */
async function exportNetWorth(params) {
    const response = await send(`/reports/net-worth/export?${netWorthQuery(params)}`);
    if (!response.ok) {
        throw await responseError(response);
    }
    return response.blob();
}

async function getSummary() {
    return request("/summary");
}

async function getSetting(key) {
    return request(`/settings/${key}`);
}

/** Saves of each display preference since the page opened (key -> count), read by loadPreference. */
const preferenceSaves = new Map();

/**
 * Save a display preference in the base too (settings table), so that it travels with the
 * backups and the full export. Fire and forget: a failure only means it is not saved there,
 * the browser copy (localStorage) still applies it.
 * @param {string} key setting key, "ui.<name>"
 * @param {string} value
 */
function savePreference(key, value) {
    preferenceSaves.set(key, (preferenceSaves.get(key) || 0) + 1);
    setSetting(key, value).catch(() => {});
}

/**
 * Read a display preference saved in the base and hand it to apply when there is one.
 * Used at start-up: the browser copy is applied first (no flash), then the base one wins,
 * which is what brings the preferences back after a restore on another computer. A reply that
 * comes after the user changed the preference is dropped: it would undo that choice.
 * @param {string} key setting key, "ui.<name>"
 * @param {function(string): void} apply called with the saved value (never with null)
 */
function loadPreference(key, apply) {
    const savesBefore = preferenceSaves.get(key) || 0;
    getSetting(key)
        .then((setting) => {
            if ((preferenceSaves.get(key) || 0) !== savesBefore) {
                return;
            }
            if (setting && typeof setting.value === "string") {
                apply(setting.value);
            }
        })
        .catch(() => {});
}

async function listPendingSuggestions() {
    return request("/suggestions?status=pending");
}

async function acceptSuggestion(id, categoryId = null) {
    return request(`/suggestions/${id}/accept`, {
        method: "POST",
        body: JSON.stringify({ category_id: categoryId }),
    });
}

async function rejectSuggestion(id) {
    return request(`/suggestions/${id}/reject`, { method: "POST" });
}

async function acceptAllSuggestions() {
    return request("/suggestions/accept-all", { method: "POST" });
}

async function getMcpInfo() {
    return request("/mcp/info");
}

/**
 * Create or regenerate the MCP access token of one client; the answer is the only time it is
 * returned. The other clients' tokens are kept (C-183).
 * @param {"claude_code"|"claude_desktop"|"other_assistant"} client
 * @returns {Promise<{token: string}>}
 */
async function createMcpToken(client) {
    return request("/security/mcp-token", { method: "POST", body: JSON.stringify({ client }) });
}

/**
 * Delete the MCP access token of one client: it stops working at once, in every account folder.
 * @param {"claude_code"|"claude_desktop"|"other_assistant"} client
 * @returns {Promise<null>}
 */
async function deleteMcpToken(client) {
    return request(`/security/mcp-token/${client}`, { method: "DELETE" });
}

/**
 * Create the Claude Code token and register NovaCompte in Claude Code through its CLI.
 * 409 (thrown) when Claude Code is not installed on this computer: no token is created then.
 * @returns {Promise<{connected: boolean, token: string, detail: string}>}
 */
async function connectClaudeCode() {
    return request("/mcp/claude-code/connect", { method: "POST" });
}

/**
 * Remove NovaCompte from Claude Code (its CLI) and delete the Claude Code token.
 * @returns {Promise<{removed: boolean, detail: string}>}
 */
async function disconnectClaudeCode() {
    return request("/mcp/claude-code/disconnect", { method: "POST" });
}

/**
 * Show the Claude Desktop extension file in the file explorer of the computer running NovaCompte.
 * @returns {Promise<{path: string, opened: boolean, bundled: boolean}>}
 */
async function showMcpExtension() {
    return request("/mcp/extension/show", { method: "POST" });
}

/**
 * Id and title of every help document.
 * @returns {Promise<{id: string, title: string}[]>}
 */
async function getHelpDocs() {
    return request(`/help/docs?lang=${window.i18n.lang}`);
}

/**
 * Markdown of a help document and its headings with anchors.
 * @param {string} docId
 * @returns {Promise<{id, title, content, headings: {level, text, anchor}[]}>}
 */
async function getHelpDoc(docId) {
    return request(`/help/docs/${encodeURIComponent(docId)}?lang=${window.i18n.lang}`);
}

/**
 * Help sections matching every word of the query, best first.
 * @param {string} query
 * @param {number} [limit=20]
 * @returns {Promise<{doc_id, doc_title, section, anchor, snippet, score}[]>}
 */
async function searchHelp(query, limit = 20) {
    const params = new URLSearchParams({ q: query, limit: String(limit), lang: window.i18n.lang });
    return request(`/help/search?${params}`);
}

/** Last save still running for each setting (key -> promise), read by setSetting. */
const settingSaves = new Map();

/**
 * Save a setting. The saves of one setting go one after the other: sent together, the first
 * could be written last and bring the former choice back at the next start (two quick clicks on
 * the eye button showed or hid the amounts again).
 * @param {string} key
 * @param {string} value
 * @returns {Promise<object>} the saved setting
 */
function setSetting(key, value) {
    const send = () => request(`/settings/${key}`, { method: "PUT", body: JSON.stringify({ value }) });
    const running = settingSaves.get(key);
    const save = running ? running.then(send, send) : send();
    const forget = () => {
        if (settingSaves.get(key) === save) {
            settingSaves.delete(key);
        }
    };
    settingSaves.set(key, save);
    save.then(forget, forget);
    return save;
}

async function listRules(withCounts = false) {
    return request(withCounts ? "/rules?with_counts=true" : "/rules");
}

async function createRule(payload) {
    return request("/rules", { method: "POST", body: JSON.stringify(payload) });
}

async function updateRule(id, payload) {
    return request(`/rules/${id}`, { method: "PUT", body: JSON.stringify(payload) });
}

async function deleteRule(id) {
    return request(`/rules/${id}`, { method: "DELETE" });
}

async function previewRule(payload) {
    return request("/rules/preview", { method: "POST", body: JSON.stringify(payload) });
}

async function applyRule(id, includeCategorized = false) {
    return request(`/rules/${id}/apply`, {
        method: "POST",
        body: JSON.stringify({ include_categorized: includeCategorized }),
    });
}

async function activateRule(id) {
    return request(`/rules/${id}/activate`, { method: "POST" });
}

async function disableRule(id) {
    return request(`/rules/${id}/disable`, { method: "POST" });
}

async function getRuleConflicts() {
    return request("/rules/conflicts");
}

async function listUnrecognizedPayees(limit = 100) {
    return request(`/rules/unrecognized-payees?limit=${limit}`);
}

async function getRuleDraft(transactionId) {
    return request(`/rules/draft-from-transaction/${transactionId}`);
}

/**
 * Payees with their counts (GET /payees).
 * @param {string} [q] text filter
 * @param {number} [limit]
 * @returns {Promise<object[]>}
 */
async function listPayees(q = "", limit = 1000) {
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    params.set("limit", limit);
    return request(`/payees?${params.toString()}`);
}

/**
 * Number of transactions a rename would change (POST /payees/rename-preview).
 * @param {string[]} fromNames
 * @returns {Promise<{transactions: number}>}
 */
async function previewPayeeRename(fromNames) {
    return request("/payees/rename-preview", { method: "POST", body: JSON.stringify({ from_names: fromNames }) });
}

/**
 * Rename or merge payees (POST /payees/rename).
 * @param {string[]} fromNames
 * @param {string} toName
 * @returns {Promise<{updated: number}>}
 */
async function renamePayees(fromNames, toName) {
    return request("/payees/rename", { method: "POST", body: JSON.stringify({ from_names: fromNames, to_name: toName }) });
}

async function evaluateClassifier() {
    return request("/classifier/evaluate");
}

/**
 * Take a backup now (POST /backup).
 * @param {string} [label] optional name, kept in the file name
 * @returns {Promise<{filename: string, created_at: string, label: string|null}>}
 */
async function createBackup(label = "") {
    return request("/backup", { method: "POST", body: JSON.stringify({ label }) });
}

/**
 * Give a backup a name, change it, or remove it with an empty label (PUT /backups/{filename}/label).
 * The name is part of the file name, so the answer carries the new file name.
 * @param {string} filename current name of a backup of the list
 * @param {string} label new name, empty to remove it
 * @returns {Promise<{filename: string, created_at: string, label: string|null}>}
 */
async function renameBackup(filename, label) {
    return request(`/backups/${encodeURIComponent(filename)}/label`, { method: "PUT", body: JSON.stringify({ label }) });
}

/**
 * Delete the automatic (unnamed) backups beyond the `keep` newest (POST /backups/prune).
 * Named backups are never deleted.
 * @param {number} keep how many automatic backups to keep, at least 1
 * @param {boolean} [dryRun] only count what would be deleted
 * @returns {Promise<{kept: number, deleted: string[], deleted_bytes: number}>}
 */
async function pruneBackups(keep, dryRun = false) {
    return request("/backups/prune", { method: "POST", body: JSON.stringify({ keep, dry_run: dryRun }) });
}

async function listBackups() {
    return request("/backups");
}

/** Absolute paths of the database file and the backups folder on the computer running NovaCompte. */
async function getBackupLocation() {
    return request("/backup/location");
}

/**
 * Address that downloads a backup file (to use as the href of a download link).
 * @param {string} filename name of a backup of the list
 * @returns {string}
 */
function backupDownloadUrl(filename) {
    return `${API_BASE}/backups/${encodeURIComponent(filename)}/download`;
}

/**
 * How many import files the full export can include.
 * @returns {Promise<{count: number}>}
 */
async function getExportImportsCount() {
    return request("/export/imports");
}

/**
 * Address that downloads a full export (to use as the href of a download link).
 * @param {number} imports how many of the newest import files to include
 * @returns {string}
 */
function fullExportUrl(imports) {
    return `${API_BASE}/export/full?imports=${encodeURIComponent(imports)}`;
}

/**
 * Replace the data in use with a full export (zip). The server checks the archive and the
 * password before touching anything, then restarts.
 * @param {File} file the NovaCompte-export-*.zip file
 * @param {string} password the password in use when the export was made
 * @returns {Promise<{restart?: boolean, message?: string}>}
 * @throws {Error} with the server detail (wrong password, not an export...)
 */
async function restoreFullExport(file, password) {
    const formData = new FormData();
    formData.set("file", file);
    formData.set("password", password);
    return request("/export/restore", { method: "POST", body: formData, headers: {} });
}

async function restoreBackup(filename) {
    return request(`/backups/${encodeURIComponent(filename)}/restore`, { method: "POST" });
}

/**
 * Upload a backup file and restore it.
 * @param {File} file
 * @returns {Promise<object>}
 */
async function restoreBackupUpload(file) {
    const formData = new FormData();
    formData.set("file", file);
    const response = await send("/backups/restore-upload", { method: "POST", body: formData });
    if (!response.ok) {
        throw await responseError(response);
    }
    return window.i18n.fromServer(await response.json());
}

// ---- Bourse (watchlist and quotes read from Yahoo by the server) ----

/**
 * Securities followed in the Bourse tab, with their quote (a security in error carries `error`).
 * @param {{quotes?: boolean, period?: string}} [options] quotes false: the list alone, without
 *   asking Yahoo; period: span of each row's small curve and change (1J by default)
 */
async function listWatchlist({ quotes = true, period = "1J" } = {}) {
    if (!quotes) {
        return request("/market/watchlist?quotes=false");
    }
    return request(`/market/watchlist?period=${encodeURIComponent(period)}`);
}

/**
 * Follow a security chosen in the search results.
 * @param {{symbol: string, name: string, quote_type?: string|null, exchange?: string|null}} payload
 */
async function addWatchlistItem(payload) {
    return request("/market/watchlist", { method: "POST", body: JSON.stringify(payload) });
}

/** Stop following a security. */
async function removeWatchlistItem(id) {
    return request(`/market/watchlist/${id}`, { method: "DELETE" });
}

/** New order of the list: every item id, once. */
async function reorderWatchlist(itemIds) {
    return request("/market/watchlist/order", { method: "PUT", body: JSON.stringify({ item_ids: itemIds }) });
}

/** Securities matching a name or a symbol. */
async function searchMarket(query) {
    return request(`/market/search?q=${encodeURIComponent(query)}`);
}

/**
 * Value in euros of one unit of a currency, read online ({currency, rate, market_time}).
 * Only the currency code leaves the machine.
 */
async function getEurRate(currency) {
    return request(`/market/eur-rate?currency=${encodeURIComponent(currency)}`);
}

/** ISIN of a symbol of a Euronext market ({isin: string|null}); null when unknown or offline. */
async function findIsin(symbol) {
    return request(`/market/isin?symbol=${encodeURIComponent(symbol)}`);
}

/**
 * Latest public release compared with the installed version ({current, latest, newer, url}).
 * Reaches GitHub, so it only runs from the click on the update button.
 */
async function checkUpdates() {
    return request("/updates/check");
}

/**
 * What the menu announces about new versions ({choice, latest, newer, url, due}), as the base
 * knows it. "due" asks for searchNewVersion.
 */
async function getUpdateNotice() {
    return request("/updates/notice", { background: true });
}

/**
 * Let the server ask GitHub (once a day at most, and only after the user agreed), then return
 * the same answer as getUpdateNotice. In the background: it can take several seconds.
 */
async function searchNewVersion() {
    return request("/updates/notice/search", { method: "POST", background: true });
}

/**
 * Quote and curve of one security over a period (1J, 1S, 1M, 6M, 1A, 5A, Max).
 * The symbol goes in the query string: ^FCHI or EURUSD=X would not survive a path.
 */
async function getMarketChart(symbol, period) {
    return request(`/market/chart?symbol=${encodeURIComponent(symbol)}&period=${encodeURIComponent(period)}`);
}

// ---- Placements (securities held in the accounts; units and prices travel as text) ----

/** Accounts that hold securities: cash, total, number of securities, last update. */
async function listPortfolioAccounts() {
    return request("/portfolio/accounts");
}

/** Returns of every open portfolio account over the periods, and of all of them together. */
async function getReturnsOverview() {
    return request("/portfolio/returns");
}

/**
 * Holdings, cash and total of an account at a date.
 * @param {number} accountId
 * @param {string} date YYYY-MM-DD
 */
async function getPortfolio(accountId, date) {
    return request(`/portfolio/accounts/${accountId}?as_of=${encodeURIComponent(date)}`);
}

/**
 * Record a statement: only the given fields of each line change.
 * @param {number} accountId
 * @param {string} date
 * @param {{instrument_id: number, quantity?: string, price?: string, cost?: string}[]} lines
 */
async function saveStatement(accountId, date, lines) {
    return request(`/portfolio/accounts/${accountId}/statement`, { method: "PUT", body: JSON.stringify({ date, lines }) });
}

/** Securities journal of an account, most recent first. */
async function listPortfolioOperations(accountId) {
    return request(`/portfolio/accounts/${accountId}/operations`);
}

async function addPortfolioOperation(accountId, payload) {
    return request(`/portfolio/accounts/${accountId}/operations`, { method: "POST", body: JSON.stringify(payload) });
}

async function updatePortfolioOperation(id, payload) {
    return request(`/portfolio/operations/${id}`, { method: "PUT", body: JSON.stringify(payload) });
}

async function deletePortfolioOperation(id) {
    return request(`/portfolio/operations/${id}`, { method: "DELETE" });
}

/** Every security, by name. */
async function listInstruments() {
    return request("/portfolio/instruments");
}

/** Every security with the accounts that use it, its counts and whether it can be deleted. */
async function listInstrumentsOverview() {
    return request("/portfolio/instruments/overview");
}

async function createInstrument(payload) {
    return request("/portfolio/instruments", { method: "POST", body: JSON.stringify(payload) });
}

async function updateInstrument(id, payload) {
    return request(`/portfolio/instruments/${id}`, { method: "PUT", body: JSON.stringify(payload) });
}

async function deleteInstrument(id) {
    return request(`/portfolio/instruments/${id}`, { method: "DELETE" });
}

/** Recorded prices of a security, most recent first. */
async function listInstrumentPrices(id) {
    return request(`/portfolio/instruments/${id}/prices`);
}

async function deleteInstrumentPrice(id, date) {
    return request(`/portfolio/instruments/${id}/prices/${encodeURIComponent(date)}`, { method: "DELETE" });
}

/** Securities held in the open accounts with their latest price. */
async function listHeldQuotes() {
    return request("/portfolio/quotes");
}

/**
 * Set the prices of several securities on one day.
 * @param {string} date
 * @param {Object<number, string>} prices price text by security id
 */
/**
 * Read online the price of every held security that has a symbol (nothing is saved).
 * @returns {Promise<Array<object>>} lines with price, date, change, status and reason
 */
async function fetchOnlineQuotes() {
    return request("/portfolio/online-quotes", { method: "POST" });
}

/**
 * Save prices each on its own day.
 * @param {Array<{instrument_id: number, date: string, price: string}>} prices
 * @param {"manual"|"yahoo"} source
 */
async function setDatedPrices(prices, source) {
    return request("/portfolio/prices/dated", { method: "PUT", body: JSON.stringify({ prices, source }) });
}

/**
 * Journal of the value changes of the securities (GET /portfolio/gains), newest first.
 * @param {{accountIds?: number[]|null, dateFrom?: string|null, dateTo?: string|null}} scope
 *     no accounts means every account with securities, no dates the whole history up to today
 */
async function listPortfolioGains({ accountIds = null, dateFrom = null, dateTo = null } = {}) {
    const query = new URLSearchParams();
    for (const id of accountIds ?? []) query.append("account_id", String(id));
    if (dateFrom) query.set("date_from", dateFrom);
    if (dateTo) query.set("date_to", dateTo);
    const text = query.toString();
    return request(`/portfolio/gains${text ? `?${text}` : ""}`);
}

async function setPortfolioPrices(date, prices) {
    return request("/portfolio/prices", { method: "PUT", body: JSON.stringify({ date, prices }) });
}

// ---- Credits (loans; amounts, rates and share travel as text) ----

/** Status of every loan: remaining capital, share, paid ratio, interest, end date, checks. */
async function listLoans() {
    return request("/loans");
}

/**
 * Create a loan with its credit account and schedule.
 * @param {object} payload LoanCreate fields, decimals as text
 * @returns {Promise<{loan: object, status: object, installments: object[]}>}
 */
async function createLoan(payload) {
    return request("/loans", { method: "POST", body: JSON.stringify(payload) });
}

/**
 * Monthly installment (insurance excluded) computed for a capital, a rate and a term.
 * @param {string} principal decimal text
 * @param {string} rate nominal annual rate in %, decimal text
 * @param {number} term number of monthly installments
 * @returns {Promise<{installment: string}>}
 */
async function getLoanInstallment(principal, rate, term) {
    const query = new URLSearchParams({ principal, rate, term: String(term) });
    return request(`/loans/installment?${query}`);
}

/** One loan with its status and its full schedule. */
async function getLoan(id) {
    return request(`/loans/${id}`);
}

/** Change a loan; the fields sent with their stored value count as not sent. */
async function updateLoan(id, payload) {
    return request(`/loans/${id}`, { method: "PUT", body: JSON.stringify(payload) });
}

/** Delete a loan with its credit account and its generated operations (409 when still used). */
async function deleteLoan(id) {
    return request(`/loans/${id}`, { method: "DELETE" });
}

/**
 * Replace the schedule by the bank's table.
 * @param {number} id
 * @param {{text?: string, rows?: object[]}} payload pasted text or lines; a refusal names the line
 */
async function setLoanSchedule(id, payload) {
    return request(`/loans/${id}/schedule`, { method: "PUT", body: JSON.stringify(payload) });
}

/**
 * What could pay each due installment of a loan, before and since the start of its tracking (I-254).
 * @param {number} id
 * @returns {Promise<{history_start: (string|null), start_number: (number|null), past: object[], current: object[], shifts: object[]}>}
 */
async function reviewLoanPayments(id) {
    return request(`/loans/${id}/payment-review`);
}

/**
 * Bank debits of any amount around an installment's due date, to designate its payment by hand.
 * @param {number} id
 * @param {number} installmentNumber
 * @param {number} [days] half width of the window, 45 by default
 * @returns {Promise<object[]>}
 */
async function searchLoanPayment(id, installmentNumber, days = 45) {
    return request(`/loans/${id}/payment-search?${new URLSearchParams({ installment: installmentNumber, days })}`);
}

/**
 * Turn bank debits into payments of the loan (transfers), after a safety backup.
 * @param {number} id
 * @param {{links?: {transaction_id: number, installment_number: number}[], outside?: number[], unfound?: number[], start_from?: (number|null), transaction_ids?: number[]}} body
 *   the validated review (links, installments paid from an unknown account, installments without statement, new first tracked installment)
 * @returns {Promise<{linked: number, outside: number, unfound: number, start_date: (string|null), backup: (string|null)}>}
 */
async function linkLoanPayments(id, body) {
    return request(`/loans/${id}/payments`, { method: "POST", body: JSON.stringify(body) });
}

/** Undo the linking of a payment: the bank debit becomes an ordinary operation again. */
async function unlinkLoanPayment(id, transactionId) {
    return request(`/loans/${id}/payments/${transactionId}`, { method: "DELETE" });
}

/**
 * Align the loan on the bank's remaining capital at a date.
 * @param {number} id
 * @param {string} date YYYY-MM-DD
 * @param {string} remaining decimal text
 * @returns {Promise<{difference: string, adjustment_id: (number|null), installments_recomputed: number}>}
 */
async function recalibrateLoan(id, date, remaining) {
    return request(`/loans/${id}/recalibrate`, { method: "POST", body: JSON.stringify({ date, remaining }) });
}

/**
 * Bank connection state, read from the database only (never calls Enable Banking).
 * @returns {Promise<{configured: boolean, application_id: (string|null), sessions: object[]}>}
 *   each session: {id, bank_name, country, state: "authorized"|"expired", valid_until, accounts}
 */
async function getBankSyncStatus() {
    return request("/bank-sync/status");
}

/**
 * Verify the Enable Banking application with Enable Banking, then store it. The key is sent
 * once and never comes back from any route.
 * @param {string} applicationId
 * @param {string} privateKeyPem content of the .pem file
 * @returns {Promise<{name: string, environment: string, active: boolean, redirect_urls: string[]}>}
 */
async function saveBankSyncConfig(applicationId, privateKeyPem) {
    return request("/bank-sync/config", {
        method: "PUT",
        body: JSON.stringify({ application_id: applicationId, private_key_pem: privateKeyPem }),
    });
}

/** Forget the application, every connection and every account link. */
async function deleteBankSyncConfig() {
    return request("/bank-sync/config", { method: "DELETE" });
}

/**
 * Banks of a country offering account information (calls Enable Banking).
 * @param {string} country two-letter code, for example "FR"
 * @returns {Promise<{banks: {name: string, country: string, max_days: (number|null), beta: boolean}[], redirect_urls: string[]}>}
 */
async function listBanks(country) {
    return request(`/bank-sync/banks?${new URLSearchParams({ country })}`);
}

/**
 * Ask a bank for a read consent (calls Enable Banking).
 * @param {string} bank bank name as listed by listBanks
 * @param {string} country two-letter code
 * @param {string|null} redirectUrl one of the registered return addresses, null for the first
 * @returns {Promise<{url: string, redirect_url: string}>} url: the bank page to open
 */
async function startBankConnection(bank, country, redirectUrl) {
    return request("/bank-sync/sessions", {
        method: "POST",
        body: JSON.stringify({ bank, country, redirect_url: redirectUrl || null }),
    });
}

/**
 * Finish a connection from the address the bank sent the user back to.
 * @param {string} returnedUrl the whole address, pasted as is
 * @returns {Promise<object>} the new status (same shape as getBankSyncStatus)
 */
async function completeBankConnection(returnedUrl) {
    return request("/bank-sync/sessions/complete", {
        method: "POST",
        body: JSON.stringify({ returned_url: returnedUrl }),
    });
}

/** Disconnect a bank: NovaCompte forgets it and its account links. */
async function deleteBankConnection(id) {
    return request(`/bank-sync/sessions/${id}`, { method: "DELETE" });
}

/**
 * Make a bank account feed a NovaCompte account, or none.
 * @param {number} linkId
 * @param {number|null} accountId null: "Ne pas importer"
 * @returns {Promise<object>} the account line of the status
 */
async function setBankLink(linkId, accountId) {
    return request(`/bank-sync/links/${linkId}`, { method: "PUT", body: JSON.stringify({ account_id: accountId }) });
}

/**
 * Read a linked account at the bank and get the usual import preview (commit with commitImport).
 * @param {number} linkId
 * @param {string|null} dateFrom YYYY-MM-DD, null to start after the last imported operation
 * @returns {Promise<object>} same shape as analyzeImport, plus account_id and date_notice
 */
async function fetchBankLink(linkId, dateFrom) {
    return request(`/bank-sync/links/${linkId}/fetch`, {
        method: "POST",
        body: JSON.stringify({ date_from: dateFrom || null }),
    });
}

// ---- Account folders (Options > Sécurité, card "Dossiers de comptes") ----

/**
 * Call a /security/folders route and hand back the whole answer instead of throwing.
 * The page must read more than the detail of these answers (network: true on a 409, retry_after
 * on a 429), and a 401 of the deletion for good means a wrong password, not an expired
 * session: so this never opens the lock screen itself, unlike request(). The caller does it,
 * after closing its dialog (a modal dialog would stay above the lock screen).
 * @param {string} path route path
 * @param {{method?: string, body?: object}} [options] body is sent as JSON; GET unless a method is given
 * @returns {Promise<{ok: boolean, status: number, body: any}>} status 0 when the server cannot be reached
 */
async function folderRequest(path, options = {}) {
    const init = { method: options.method ?? "GET" };
    if (options.body !== undefined) {
        init.headers = { "Content-Type": "application/json" };
        init.body = JSON.stringify(options.body);
    }
    try {
        const response = await fetch(`${API_BASE}${path}`, init);
        const body = response.status === 204 ? null : window.i18n.fromServer(await response.json().catch(() => null));
        return { ok: response.ok, status: response.status, body };
    } catch {
        return { ok: false, status: 0, body: { detail: window.t("NovaCompte ne répond pas : vérifiez que l'application est lancée") } };
    }
}

/**
 * List the account folders of this computer, the most recently opened first (GET /security/folders).
 * Another device of the network gets an empty list.
 * @returns {Promise<{ok: boolean, status: number, body: {folders: object[], new_folder_base?: string}|null}>}
 */
async function listFolders() {
    return folderRequest("/security/folders");
}

/**
 * Create a new folder, or add a folder that already holds a base, then restart on it (POST /security/folders).
 * @param {{mode: "new"|"existing", path: string, name?: string|null, confirm_network?: boolean}} body
 * @returns {Promise<{ok: boolean, status: number, body: any}>} body {restart, message?, folder_id?, folder_name?}
 *   on success; a 409 with network: true asks for confirm_network
 */
async function createFolder(body) {
    return folderRequest("/security/folders", { method: "POST", body });
}

/**
 * Open a listed folder, then restart on it (POST /security/folders/open; the id goes in the body).
 * @param {string} id folder id
 * @returns {Promise<{ok: boolean, status: number, body: any}>}
 */
async function openFolder(id) {
    return folderRequest("/security/folders/open", { method: "POST", body: { id } });
}

/**
 * Rename a listed folder, or give a missing folder its new location (PATCH /security/folders/{id}).
 * @param {string} id folder id
 * @param {{name?: string, path?: string}} body
 * @returns {Promise<{ok: boolean, status: number, body: any}>} body is the folder on success
 */
async function updateFolder(id, body) {
    return folderRequest(`/security/folders/${encodeURIComponent(id)}`, { method: "PATCH", body });
}

/**
 * Take a folder out of the list; its files stay on the disk (DELETE /security/folders/{id}, 204).
 * @param {string} id folder id
 * @returns {Promise<{ok: boolean, status: number, body: any}>}
 */
async function removeFolder(id) {
    return folderRequest(`/security/folders/${encodeURIComponent(id)}`, { method: "DELETE" });
}

/**
 * What deleting a listed folder for good would erase (GET /security/folders/{id}/contents).
 * @param {string} id id of the folder, open or not
 * @returns {Promise<{ok: boolean, status: number, body: any}>} body {name, path, database, keyfile,
 *   backups, imports, logs, foreign, network, others, confirmation, refusal?} on success;
 *   confirmation is "open", "password", "name" or "impossible" (refusal then gives the reason)
 */
async function folderContents(id) {
    return folderRequest(`/security/folders/${encodeURIComponent(id)}/contents`);
}

/**
 * Delete a listed folder for good (POST /security/folders/{id}/delete-forever). 422 wrong name,
 * 401 wrong password, 429 with retry_after, 409 or 500 with a detail. For the open folder, past
 * the name and password the server locks first, so a later refusal leaves the browser without a
 * session; another folder is checked with its own password and nothing is locked.
 * @param {string} id id of the folder
 * @param {{name: string, password: string}} body password of that folder ("" for a folder never initialised)
 * @returns {Promise<{ok: boolean, status: number, body: any}>} body {restart, message?, folder_id?,
 *   folder_name?} on success: restart false for a folder that was not open; otherwise naming the
 *   folder opened next (absent when none is left)
 */
async function deleteFolderForever(id, body) {
    return folderRequest(`/security/folders/${encodeURIComponent(id)}/delete-forever`, { method: "POST", body });
}

window.api = {
    listFolders,
    createFolder,
    openFolder,
    updateFolder,
    removeFolder,
    folderContents,
    deleteFolderForever,
    getBankSyncStatus,
    saveBankSyncConfig,
    deleteBankSyncConfig,
    listBanks,
    startBankConnection,
    completeBankConnection,
    deleteBankConnection,
    setBankLink,
    fetchBankLink,
    listLoans,
    createLoan,
    getLoanInstallment,
    getLoan,
    updateLoan,
    deleteLoan,
    setLoanSchedule,
    reviewLoanPayments,
    searchLoanPayment,
    linkLoanPayments,
    unlinkLoanPayment,
    recalibrateLoan,
    listPortfolioAccounts,
    getReturnsOverview,
    listPortfolioGains,
    fetchOnlineQuotes,
    setDatedPrices,
    listInstrumentsOverview,
    getPortfolio,
    saveStatement,
    listPortfolioOperations,
    addPortfolioOperation,
    updatePortfolioOperation,
    deletePortfolioOperation,
    listInstruments,
    createInstrument,
    updateInstrument,
    deleteInstrument,
    listInstrumentPrices,
    deleteInstrumentPrice,
    listHeldQuotes,
    setPortfolioPrices,
    listWatchlist,
    addWatchlistItem,
    removeWatchlistItem,
    reorderWatchlist,
    searchMarket,
    getEurRate,
    findIsin,
    getMarketChart,
    checkUpdates,
    getUpdateNotice,
    searchNewVersion,
    getHealth,
    listPersons,
    createPerson,
    updatePerson,
    deletePerson,
    listAccounts,
    createAccount,
    updateAccount,
    deleteAccount,
    getAccountBalance,
    listAccountBalances,
    listUncategorizedCounts,
    listAccountFreshness,
    listCategories,
    createCategory,
    updateCategory,
    deleteCategory,
    getCategoryUsage,
    getCategoryRules,
    mergeCategory,
    archiveCategory,
    seedCategories,
    exportCategories,
    analyzeCategoriesImport,
    applyCategoriesImport,
    listAccountTransactions,
    createTransaction,
    updateTransaction,
    deleteTransaction,
    setFlag,
    assignTransfer,
    unlinkTransfer,
    listTransferSuggestions,
    linkTransfer,
    dismissTransferSuggestion,
    listSubscriptions,
    decideSubscriptions,
    updateSubscription,
    forgetSubscription,
    getSubscriptionLinks,
    linkSubscription,
    forgetSubscriptionName,
    searchTransactions,
    setCleared,
    reconcileState,
    finishReconciliation,
    listTransactionSplits,
    setTransactionSplits,
    analyzeImport,
    rereadCsv,
    commitImport,
    discardImportAnalysis,
    getMoneyImportAvailability,
    importMoneyFile,
    takeMoneyImportResult,
    listImports,
    decryptImportCopy,
    undoImportPreview,
    undoImport,
    runReport,
    listSavedReports,
    createSavedReport,
    deleteSavedReport,
    runSankey,
    listDashboardBlocks,
    addDashboardBlock,
    updateDashboardBlock,
    orderDashboardBlocks,
    removeDashboardBlock,
    runPivot,
    pivotCell,
    listPivotFavorites,
    savePivotFavorite,
    updatePivotFavorite,
    exportPivot,
    netWorth,
    review,
    netWorthOperations,
    exportNetWorth,
    getSummary,
    getSetting,
    setSetting,
    savePreference,
    loadPreference,
    getMcpInfo,
    createMcpToken,
    deleteMcpToken,
    connectClaudeCode,
    disconnectClaudeCode,
    showMcpExtension,
    getHelpDocs,
    getHelpDoc,
    searchHelp,
    listPendingSuggestions,
    acceptSuggestion,
    rejectSuggestion,
    acceptAllSuggestions,
    createBackup,
    renameBackup,
    getBackupLocation,
    backupDownloadUrl,
    listBackups,
    pruneBackups,
    restoreBackup,
    restoreBackupUpload,
    getExportImportsCount,
    fullExportUrl,
    restoreFullExport,
    listRules,
    createRule,
    updateRule,
    deleteRule,
    previewRule,
    applyRule,
    activateRule,
    disableRule,
    getRuleConflicts,
    listUnrecognizedPayees,
    getRuleDraft,
    listPayees,
    previewPayeeRename,
    renamePayees,
    evaluateClassifier,
};

let toastTimer = null;

/**
 * Show a short message at the bottom of the window.
 * @param {string} message
 * @param {boolean} [isError=false] red dot instead of green
 * @param {{label: string, onClick: () => void}} [action] optional button (for example "Annuler");
 *   the message then stays 8 seconds instead of 2.6, to leave time to click it
 */
window.showToast = function showToast(message, isError = false, action = null) {
    const toast = document.getElementById("app-toast");
    if (!toast) {
        return;
    }
    toast.replaceChildren(document.createTextNode(message));
    if (action) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "small toast-action";
        button.textContent = action.label;
        button.addEventListener("click", () => {
            clearTimeout(toastTimer);
            toast.className = "toast";
            action.onClick();
        });
        toast.appendChild(button);
    }
    toast.className = "toast show" + (isError ? " err" : "");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
        toast.className = "toast";
    }, action ? 8000 : 2600);
};

/**
 * Import tab: analyze a QIF, OFX or CSV file for an account (columns of a CSV: csv-import.js), show the preview, then commit it.
 * Uses POST /imports/analyze then POST /imports/commit with the returned token.
 * Also the "Importer depuis Microsoft Money" card (GET /imports/money/available, POST /imports/money, GET /imports/money/last-result).
 */

let lastAnalysis = null;
/** Preview positions of the probable duplicates the user ticked "Importer quand meme". */
const forcedLines = new Set();
/** Token of the analysis being written by "Importer", null otherwise. */
let committingToken = null;
/**
 * Corrections typed in the preview, by line position: {category_id?, transfer_account_id?, memo?}.
 * A key is present only when the user changed that field, so the server keeps the automatic
 * value otherwise; category_id and transfer_account_id are never sent together.
 */
const lineEdits = new Map();
/** Categories offered by the preview selects, loaded with each analysis. */
let importCategories = [];
/** Accounts offered by the "Virements" group of the preview selects, loaded with each analysis. */
let importAccounts = [];
/** Account the analysis on screen imports into: never offered as a transfer target. */
let importAccountId = null;
/**
 * Value of the category select standing for a rule's transfer whose target is not in the
 * "Virements" group (closed account, or the imported account itself): the server leaves such
 * a line ordinary, the option only keeps the rule's label readable.
 */
const IMPORT_TRANSFER_VALUE = "transfer";
/** Prefix of the "Virement : <compte>" values, as in the Operations tab (transactions.js). */
const IMPORT_TRANSFER_PREFIX = "transfer:";
/** Browser key remembering the "Masquer les doublons" choice between imports. */
const IMPORT_HIDE_DUPLICATES_KEY = "nm.import.hideDuplicates";
/** Delay between two questions to the server while a Money import whose answer was lost is still running. */
const MONEY_POLL_MS = 3000;
/**
 * Longest wait for that import: the Java read stops itself after 5 minutes, and the rebuild of a
 * large file takes tens of seconds more.
 */
const MONEY_WAIT_MS = 10 * 60 * 1000;

/**
 * Whether the preview hides its exact duplicates, as last chosen in this browser (off by default).
 * @returns {boolean}
 */
function storedHideDuplicates() {
    try {
        return localStorage.getItem(IMPORT_HIDE_DUPLICATES_KEY) === "1";
    } catch (error) {
        // Storage unavailable (private window): show everything.
        return false;
    }
}

/**
 * Show or hide the preview rows of exact duplicates (lines already in the account, never
 * imported) and sync the checkbox. Probable duplicates stay visible on purpose: they wait for
 * the user's "Importer quand meme" decision. Hiding is display only: the counters keep them.
 * @param {boolean} hide
 */
function applyHideDuplicates(hide) {
    const checkbox = document.getElementById("import-hide-duplicates");
    if (checkbox) checkbox.checked = hide;
    document.querySelectorAll("#import-preview-tbody tr.exact-duplicate").forEach((row) => {
        row.hidden = hide;
    });
}

/**
 * Status label of a preview line (Doublon, Doublon probable, Virement deja saisi, Transfert, Ventile,
 * Non categorisee, Nouvelle).
 * @param {object} line preview line from the analysis
 * @returns {string}
 */
function lineStatusLabel(line) {
    if (line.is_duplicate) return window.t("Doublon");
    if (line.is_probable_duplicate) return window.t("Doublon probable");
    if (line.mirror_of) return window.t("Virement déjà saisi");
    if (line.is_transfer) return window.t("Transfert");
    if (line.is_split) return window.t("Ventilé");
    if (line.is_uncategorized) return window.t("Non catégorisée");
    return window.t("Nouvelle");
}

/**
 * CSS pill class matching the line status (warn, ok or none).
 * @param {object} line
 * @returns {string}
 */
function lineStatusPillClass(line) {
    if (line.is_duplicate) return "warn";
    if (line.is_probable_duplicate) return "warn";
    if (line.mirror_of) return "";
    if (line.is_uncategorized) return "warn";
    if (line.is_transfer) return "";
    if (line.is_split) return "";
    return "ok";
}

/**
 * Show the statement balance found in an OFX file, if any.
 * @param {object} analysis result of POST /imports/analyze
 */
function renderLedgerBalance(analysis) {
    const ledgerEl = document.getElementById("import-ledger-balance");
    if (analysis.ledger_balance === undefined || analysis.ledger_balance === null) {
        ledgerEl.textContent = "";
        return;
    }
    ledgerEl.textContent =
        window.t("Solde relevé ({format}) au {date} : {amount}", {
            format: analysis.csv ? "CSV" : "OFX", date: window.ui.date(analysis.ledger_balance_date), amount: window.ui.amount(analysis.ledger_balance),
        });
}

/**
 * Show the analysis' notice when it has one (date_notice), hidden otherwise. For a QIF file it
 * says how the dates were read when it is worth a look: month first (American format), or dates
 * that could be read both ways (no day above 12). An OFX file has none (its dates are
 * unambiguous, YYYYMMDD), except the OFX built from a bank fetch (POST /bank-sync/links/{id}/fetch):
 * there it lists the lines left out (pending, other currency, undated, unreadable amount).
 * @param {object} analysis answer of POST /imports/analyze or of a bank fetch (date_notice: string or null)
 */
function renderDateNotice(analysis) {
    const notice = document.getElementById("import-date-notice");
    notice.hidden = !analysis.date_notice;
    document.getElementById("import-date-notice-text").textContent = analysis.date_notice ?? "";
}

/**
 * Show the warning of a card statement whose purchases seem written as incomes, hidden otherwise.
 * @param {object} analysis answer of POST /imports/analyze or of a bank fetch (sign_notice: string, null or absent)
 */
function renderSignNotice(analysis) {
    document.getElementById("import-sign-notice").hidden = !analysis.sign_notice;
    document.getElementById("import-sign-notice-text").textContent = analysis.sign_notice ?? "";
}

/**
 * Append a text-only cell to a table row (textContent only, so payees and file names cannot inject HTML).
 * @param {HTMLTableRowElement} row
 * @param {string} text
 * @returns {HTMLTableCellElement} the new cell
 */
function appendCell(row, text) {
    const cell = document.createElement("td");
    cell.textContent = text;
    row.appendChild(cell);
    return cell;
}

/**
 * Build one counter of the analysis summary (label above its value).
 * @param {string} label
 * @param {number} value
 * @returns {HTMLDivElement}
 */
function importStat(label, value) {
    const stat = document.createElement("div");
    stat.className = "stat";
    const labelEl = document.createElement("span");
    labelEl.className = "stat-label";
    labelEl.textContent = label;
    const valueEl = document.createElement("span");
    valueEl.className = "stat-value";
    valueEl.textContent = String(value);
    stat.append(labelEl, valueEl);
    return stat;
}

/**
 * Show the analysis counters and preview table; enable Importer only when there are new lines.
 * @param {object} analysis
 */
function renderPreview(analysis) {
    const summaryEl = document.getElementById("import-summary");
    const { total, new: newCount, duplicates, uncategorized, transfers } = analysis.summary;
    // Money QIF analyses have no probable duplicates (the key is absent).
    const probable = analysis.summary.probable_duplicates ?? 0;
    // Lines that take the place of a transfer mirror created by the app (I-034); absent for Money QIF.
    const mirrors = analysis.summary.mirrors ?? 0;
    forcedLines.clear();
    lineEdits.clear();
    summaryEl.replaceChildren(
        importStat(window.t("Total"), total),
        importStat(window.t("Nouvelles"), newCount),
        importStat(window.t("Doublons"), duplicates),
        ...(probable > 0 ? [importStat(window.t("Doublons probables"), probable)] : []),
        ...(mirrors > 0 ? [importStat(window.t("Virements déjà saisis"), mirrors)] : []),
        importStat(window.t("Non catégorisées"), uncategorized),
        importStat(window.t("Transferts"), transfers)
    );
    renderProbableNotice(probable);
    // A CSV whose columns or account are still to be chosen has no line to show yet.
    const ready = window.csvImport.render(analysis);
    document.getElementById("import-result").hidden = !ready;
    document.getElementById("import-preview-card").hidden = !ready;

    renderLedgerBalance(analysis);
    renderDateNotice(analysis);
    renderSignNotice(analysis);

    const tbody = document.getElementById("import-preview-tbody");
    tbody.replaceChildren();
    analysis.lines.forEach((line, position) => {
        const row = document.createElement("tr");
        appendCell(row, window.ui.date(line.date));
        appendCell(row, line.payee);
        const pill = document.createElement("span");
        pill.className = `pill ${lineStatusPillClass(line)}`.trim();
        pill.textContent = lineStatusLabel(line);
        // Only bank files (category_label present) can be corrected; exact duplicates are never
        // imported, and a line that takes the place of a mirror keeps the mirror's transfer.
        const editable = line.category_label !== undefined && !line.is_duplicate && !line.mirror_of;
        if (editable) {
            row.appendChild(categoryEditorCell(line, position, pill));
        } else {
            // category_label: the category the line will get (rule, memory, classifier, transfer);
            // category_path: the category written in a Money file. A bank file has only the first.
            appendCell(row, line.mirror_of ? window.t("Virement") : (line.category_label ?? line.category_path ?? ""));
        }
        const amountCell = appendCell(row, window.ui.amount(line.amount));
        amountCell.className = line.amount < 0 ? "amount negative" : "amount";
        if (editable) row.appendChild(memoEditorCell(line, position));
        else appendCell(row, line.memo ?? "");
        const statusCell = document.createElement("td");
        statusCell.appendChild(pill);
        if (line.is_probable_duplicate) {
            statusCell.append(probableDuplicateDetail(line, position));
            row.classList.add("probable-duplicate");
        }
        if (line.mirror_of) statusCell.append(mirrorDetail(line, position));
        if (line.is_duplicate) row.classList.add("exact-duplicate");
        row.appendChild(statusCell);
        tbody.appendChild(row);
    });
    // The toggle only makes sense when the file holds lines already in the account.
    document.getElementById("import-hide-duplicates-label").hidden = duplicates === 0;
    applyHideDuplicates(duplicates > 0 && storedHideDuplicates());

    updateCommitButton();
}

/**
 * Record or forget one corrected field of a preview line; an empty edit is dropped.
 * @param {number} position line position in the preview
 * @param {"category_id"|"transfer_account_id"|"memo"} field
 * @param {*} value new value, ignored when changed is false
 * @param {boolean} changed whether the value differs from the analyzed one
 */
function setLineEdit(position, field, value, changed) {
    const edit = { ...(lineEdits.get(position) ?? {}) };
    if (changed) edit[field] = value;
    else delete edit[field];
    if (Object.keys(edit).length > 0) lineEdits.set(position, edit);
    else lineEdits.delete(position);
}

/**
 * Category cell of an importable line: a filterable select (data-combo) holding "(sans
 * categorie)", a "Virements" group (one "Virement : <compte>" per open account other than the
 * imported one, like the Operations tab), and every non archived category. A transfer set by a
 * rule is preselected in the group. Picking another value records a category_id or a
 * transfer_account_id edit (C-206); the status pill follows (Non categorisee, Transfert or
 * Nouvelle) for lines that are not probable duplicates.
 * @param {object} line preview line
 * @param {number} position line position in the preview
 * @param {HTMLSpanElement} pill status pill of the row
 * @returns {HTMLTableCellElement}
 */
function categoryEditorCell(line, position, pill) {
    const cell = document.createElement("td");
    const select = document.createElement("select");
    select.dataset.combo = "";
    select.className = "import-category";
    select.setAttribute("aria-label", window.t("Catégorie"));
    // Options built with textContent: category names never become HTML.
    const option = (value, text) => {
        const node = document.createElement("option");
        node.value = value;
        node.textContent = text;
        return node;
    };
    select.appendChild(option("", window.t("(sans catégorie)")));
    const targets = importAccounts.filter((account) => !account.is_closed && account.id !== importAccountId);
    const ruleTargetOffered = targets.some((account) => account.id === line.transfer_account_id);
    if (line.transfer_account_id && !ruleTargetOffered) {
        select.appendChild(option(IMPORT_TRANSFER_VALUE, line.category_label));
    }
    if (targets.length > 0) {
        const group = document.createElement("optgroup");
        group.label = window.t("Virements");
        for (const account of window.ui.accountsMenuOrder(targets)) {
            group.appendChild(option(`${IMPORT_TRANSFER_PREFIX}${account.id}`, window.t("Virement : {name}", { name: account.name })));
        }
        select.appendChild(group);
    }
    const byId = new Map(importCategories.map((category) => [category.id, category]));
    for (const { category, depth } of window.ui.orderCategories(importCategories)) {
        if (category.is_archived && category.id !== line.category_id) continue;
        const parent = category.parent_id ? byId.get(category.parent_id) : null;
        const node = option(String(category.id), parent ? `${parent.name} > ${category.name}` : category.name);
        // Same display as the Operations tab: sub-categories indented under their parent (combo.js).
        node.dataset.depth = String(depth);
        node.dataset.name = category.name;
        select.appendChild(node);
    }
    let initial = String(line.category_id ?? "");
    if (line.transfer_account_id) {
        initial = ruleTargetOffered ? `${IMPORT_TRANSFER_PREFIX}${line.transfer_account_id}` : IMPORT_TRANSFER_VALUE;
    }
    select.value = initial;
    select.addEventListener("change", () => {
        const value = select.value;
        const isTransfer = value === IMPORT_TRANSFER_VALUE || value.startsWith(IMPORT_TRANSFER_PREFIX);
        // Back on the analyzed value (or the rule's transfer): nothing to send.
        const changed = value !== initial && value !== IMPORT_TRANSFER_VALUE;
        if (value.startsWith(IMPORT_TRANSFER_PREFIX)) {
            const target = Number(value.slice(IMPORT_TRANSFER_PREFIX.length));
            setLineEdit(position, "category_id", null, false);
            setLineEdit(position, "transfer_account_id", target, changed);
        } else {
            setLineEdit(position, "transfer_account_id", null, false);
            setLineEdit(position, "category_id", value === "" ? null : Number(value), changed);
        }
        if (!line.is_probable_duplicate) {
            const uncategorized = value === "";
            pill.className = `pill ${uncategorized ? "warn" : isTransfer ? "" : "ok"}`.trim();
            pill.textContent = uncategorized ? window.t("Non catégorisée") : isTransfer ? window.t("Transfert") : window.t("Nouvelle");
        }
    });
    cell.appendChild(select);
    return cell;
}

/**
 * Comment cell of an importable line: a text field prefilled with the memo of the file.
 * A changed value records a memo edit (sent as typed; the server trims it).
 * @param {object} line preview line
 * @param {number} position line position in the preview
 * @returns {HTMLTableCellElement}
 */
function memoEditorCell(line, position) {
    const cell = document.createElement("td");
    const input = document.createElement("input");
    input.type = "text";
    input.className = "import-memo";
    input.maxLength = 1000;
    input.setAttribute("aria-label", window.t("Commentaire"));
    const initial = line.memo ?? "";
    input.value = initial;
    input.addEventListener("input", () => {
        setLineEdit(position, "memo", input.value, input.value.trim() !== initial.trim());
    });
    cell.appendChild(input);
    return cell;
}

/**
 * Warning above the preview when some lines look like operations already in the account.
 * @param {number} count number of probable duplicates
 */
function renderProbableNotice(count) {
    const stack = document.getElementById("import-probable-notice");
    if (!stack) return;
    if (count === 0) {
        stack.replaceChildren();
        return;
    }
    const notice = document.createElement("div");
    notice.className = "notice warn";
    const text = document.createElement("div");
    text.className = "notice-text";
    text.textContent =
        window.tn(count, "{count} ligne ressemble à des opérations déjà présentes", "{count} lignes ressemblent à des opérations déjà présentes") +
        ` ${window.t("(même montant, date proche, libellé voisin ou tronqué). Elles ne seront pas importées, sauf si vous cochez \"Importer quand même\" sur la ligne.")}`;
    notice.append(window.ui.icon("triangle-alert"), text);
    stack.replaceChildren(notice);
}

/**
 * Detail under a "Doublon probable" pill: the operation already present and the
 * "Importer quand meme" checkbox that adds the line to forcedLines.
 * @param {object} line preview line (duplicate_of = {id, date, payee, amount})
 * @param {number} position index of the line in the preview, sent back at commit
 * @returns {HTMLDivElement}
 */
function probableDuplicateDetail(line, position) {
    const detail = document.createElement("div");
    detail.className = "probable-duplicate-detail";
    const existing = document.createElement("div");
    existing.className = "hint";
    existing.textContent = window.t("Déjà présent : {date} {payee}", { date: window.ui.date(line.duplicate_of.date), payee: line.duplicate_of.payee ?? "" });
    const label = document.createElement("label");
    label.className = "check";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.addEventListener("change", () => {
        if (checkbox.checked) forcedLines.add(position);
        else forcedLines.delete(position);
        updateCommitButton();
    });
    label.append(checkbox, ` ${window.t("Importer quand même")}`);
    detail.append(existing, label);
    return detail;
}

/**
 * Detail under a "Virement deja saisi" pill (I-034): the transfer operation created earlier
 * by the app that this bank line will replace, and the "Importer a part" checkbox that adds the
 * line to forcedLines (imported as a new operation, the mirror left as it is).
 * @param {object} line preview line (mirror_of = {id, date, payee, amount})
 * @param {number} position index of the line in the preview, sent back at commit
 * @returns {HTMLDivElement}
 */
function mirrorDetail(line, position) {
    const detail = document.createElement("div");
    detail.className = "probable-duplicate-detail";
    const existing = document.createElement("div");
    existing.className = "hint";
    existing.textContent = window.t("Remplace : {date} {payee}", { date: window.ui.date(line.mirror_of.date), payee: line.mirror_of.payee ?? "" });
    const label = document.createElement("label");
    label.className = "check";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.addEventListener("change", () => {
        if (checkbox.checked) forcedLines.add(position);
        else forcedLines.delete(position);
        updateCommitButton();
    });
    label.append(checkbox, ` ${window.t("Importer à part")}`);
    detail.append(existing, label);
    return detail;
}

/**
 * Enable Importer when there is something to write (new lines, lines that replace a transfer
 * mirror, ticked probable duplicates) and show how many lines will be written. A ticked mirror
 * line is written either way (new operation instead of the mirror): it is not counted twice.
 */
function updateCommitButton() {
    const button = document.getElementById("import-commit-button");
    let count = 0;
    if (lastAnalysis) {
        const forcedProbable = [...forcedLines].filter((position) => lastAnalysis.lines[position]?.is_probable_duplicate);
        count = lastAnalysis.summary.new + (lastAnalysis.summary.mirrors ?? 0) + forcedProbable.length;
    }
    button.disabled = count === 0;
    button.textContent = count > 0 ? window.t("Importer ({count})", { count }) : window.t("Importer");
}

/**
 * Drop the current analysis and hide the result and preview cards, so the screen is back
 * to its state before "Analyser". Used by the Annuler button (nothing is written) and after
 * a successful commit.
 * @param {boolean} [discard=false] also ask the server to delete the cached file of the
 *   analysis (Annuler); after a commit the server has already deleted it.
 *   An analysis left without Annuler is purged by the server at the next lock or start.
 */
function clearImportPreview(discard = false) {
    if (discard && lastAnalysis) {
        window.api.discardImportAnalysis(lastAnalysis.token).catch(() => {});
    }
    lastAnalysis = null;
    forcedLines.clear();
    lineEdits.clear();
    document.getElementById("import-summary").replaceChildren();
    document.getElementById("import-ledger-balance").textContent = "";
    document.getElementById("import-date-notice").hidden = true;
    document.getElementById("import-sign-notice").hidden = true;
    window.csvImport.hide();
    renderProbableNotice(0);
    document.getElementById("import-preview-tbody").replaceChildren();
    document.getElementById("import-hide-duplicates-label").hidden = true;
    document.getElementById("import-result").hidden = true;
    document.getElementById("import-preview-card").hidden = true;
    document.getElementById("import-file-input").value = "";
    updateCommitButton();
}

/** Id of the import batch whose undo panel is open, or null. */
let pendingUndoId = null;
let historyRequestSeq = 0;

/**
 * Left-pad a number to two digits.
 * @param {number} value
 * @returns {string}
 */
function pad2(value) {
    return String(value).padStart(2, "0");
}

/**
 * Format an import timestamp as dd/mm/yyyy hh:mm in local time.
 * @param {string} isoString ISO datetime; treated as UTC when it has no offset
 * @returns {string} formatted date, or the input when unparsable
 */
// The backend stores naive UTC datetimes and serializes them without an offset.
function formatImportDate(isoString) {
    const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(isoString);
    const date = new Date(hasZone ? isoString : `${isoString}Z`);
    if (Number.isNaN(date.getTime())) {
        return isoString;
    }
    return (
        `${pad2(date.getDate())}/${pad2(date.getMonth() + 1)}/${date.getFullYear()} ` +
        `${pad2(date.getHours())}:${pad2(date.getMinutes())}`
    );
}

/**
 * Build the French confirmation text of the undo panel from the undo preview.
 * @param {object} preview result of GET /imports/{id}/undo-preview
 * @param {object|null} batch history row (filename, account, date), optional
 * @returns {string}
 */
function undoPanelText(preview, batch) {
    const parts = [];
    if (batch) {
        parts.push(window.t("Import {filename} ({account_name}, {imported_at}).", { filename: batch.filename, account_name: batch.account_name, imported_at: formatImportDate(batch.imported_at) }));
    }
    parts.push(window.t("{transactions} opérations seront supprimées", { transactions: preview.transactions }));
    const last = parts.length - 1;
    if (preview.modified_since_import > 0) {
        parts[last] += window.t(", dont {modified_since_import} modifiées depuis l'import", { modified_since_import: preview.modified_since_import });
    }
    if (preview.reconciled > 0) {
        parts[last] += window.t(", dont {reconciled} déjà rapprochées", { reconciled: preview.reconciled });
    }
    parts[last] += ".";
    if (preview.linked_transfers_outside > 0) {
        parts.push(window.t("{linked_transfers_outside} virements liés dans d'autres comptes repasseront en attente.", { linked_transfers_outside: preview.linked_transfers_outside }));
    }
    const removed = [];
    if (preview.splits > 0) {
        removed.push(`${preview.splits} ventilations`);
    }
    if (preview.suggestions > 0) {
        removed.push(`${preview.suggestions} propositions`);
    }
    if (removed.length > 0) {
        parts.push(window.t("{list} seront supprimées.", { list: removed.join(` ${window.t("et")} `) }));
    }
    parts.push(window.t("Une sauvegarde est créée avant."));
    return parts.join(" ");
}

/**
 * Hide the undo confirmation panel and forget the pending batch.
 */
function closeUndoPanel() {
    pendingUndoId = null;
    document.getElementById("import-undo-panel").hidden = true;
    document.getElementById("import-undo-text").textContent = "";
}

/**
 * Render the import history table with an Annuler button per batch (disabled when nothing remains).
 * @param {object[]} batches result of GET /imports
 */
function renderImportHistory(batches) {
    const tbody = document.getElementById("import-history-tbody");
    tbody.replaceChildren();
    document.getElementById("import-history-empty").hidden = batches.length > 0;
    document.getElementById("import-history-table").hidden = batches.length === 0;
    for (const batch of batches) {
        const row = document.createElement("tr");
        appendCell(row, formatImportDate(batch.imported_at));
        appendCell(row, batch.account_name);
        appendCell(row, batch.filename);
        appendCell(row, String(batch.format ?? "").toUpperCase());
        appendCell(row, String(batch.count_new)).className = "num";
        appendCell(row, String(batch.remaining)).className = "num";

        const actionCell = document.createElement("td");
        actionCell.className = "actions";
        const undoButton = document.createElement("button");
        undoButton.type = "button";
        undoButton.className = "small";
        undoButton.textContent = window.t("Annuler");
        undoButton.disabled = batch.remaining === 0;
        if (batch.remaining === 0) {
            undoButton.title = window.t("Plus aucune opération de cet import");
        }
        undoButton.addEventListener("click", () => openUndoPanel(batch));
        actionCell.appendChild(undoButton);
        row.appendChild(actionCell);
        tbody.appendChild(row);
    }
}

/**
 * Reload the import history for the selected account filter.
 * A sequence number drops stale responses when the filter changes quickly.
 * @returns {Promise<void>}
 */
async function refreshImportHistory() {
    const filter = document.getElementById("import-history-account");
    if (!filter) {
        return;
    }
    const requestSeq = ++historyRequestSeq;
    try {
        const batches = await window.api.listImports(filter.value ? Number(filter.value) : null);
        if (requestSeq !== historyRequestSeq) {
            return;
        }
        renderImportHistory(batches);
    } catch (error) {
        window.showToast(error.message, true);
    }
}

/**
 * Fetch the undo preview of a batch and show the confirmation panel.
 * @param {object} batch history row
 * @returns {Promise<void>}
 */
async function openUndoPanel(batch) {
    try {
        const preview = await window.api.undoImportPreview(batch.id);
        pendingUndoId = batch.id;
        document.getElementById("import-undo-text").textContent = undoPanelText(preview, batch);
        document.getElementById("import-undo-panel").hidden = false;
    } catch (error) {
        window.showToast(error.message, true);
    }
}

/**
 * Undo the pending import, then refresh the history and the transactions table.
 * @returns {Promise<void>}
 */
async function confirmUndo() {
    if (pendingUndoId === null) {
        return;
    }
    const confirmButton = document.getElementById("import-undo-confirm");
    confirmButton.disabled = true;
    try {
        const result = await window.api.undoImport(pendingUndoId);
        closeUndoPanel();
        window.showToast(window.t("Import annulé. Sauvegarde : {backup}", { backup: result.backup }));
        await refreshImportHistory();
        refreshFreshnessCard();
        if (window.transactionsUi) {
            window.transactionsUi.refreshTable();
        }
    } catch (error) {
        window.showToast(error.message, true);
    } finally {
        confirmButton.disabled = false;
    }
}

/**
 * Wire "Ouvrir une copie chiffrée": the user picks a .enc file of the imports folder, the
 * server decrypts it and the page saves the original under the name without ".enc".
 */
function initDecryptCopy() {
    const button = document.getElementById("import-decrypt-button");
    const input = document.getElementById("import-decrypt-input");
    button.addEventListener("click", () => input.click());
    input.addEventListener("change", () => {
        const file = input.files[0];
        if (!file) {
            return;
        }
        window.ui.busy(button, async () => {
            try {
                const link = document.createElement("a");
                link.href = URL.createObjectURL(await window.api.decryptImportCopy(file));
                link.download = file.name.replace(/\.enc$/i, "");
                document.body.appendChild(link);
                link.click();
                link.remove();
                setTimeout(() => URL.revokeObjectURL(link.href), 1000);
                window.showToast(window.t("Fichier d'origine téléchargé. Il n'est pas chiffré : supprimez-le après usage."));
            } catch (error) {
                window.showToast(error.message, true);
            } finally {
                // The same copy can be picked again.
                input.value = "";
            }
        });
    });
}

/**
 * Fill the "Fraicheur des comptes" card: the open accounts fed by imports, the oldest data
 * first, with the date and age of their last operation and the date of their last import.
 * Accounts never imported are only counted in a hint (kept by hand or taken from Money, an age
 * would mean nothing for them). The card stays hidden while no account has been imported.
 * A click on an account name picks it as the destination of the next import.
 * @param {object[]} accounts result of GET /accounts
 * @param {object[]} freshness result of GET /accounts/freshness
 */
function renderFreshnessCard(accounts, freshness) {
    const card = document.getElementById("import-freshness");
    const tbody = document.getElementById("import-freshness-tbody");
    const hint = document.getElementById("import-freshness-hint");
    const byId = Object.fromEntries(freshness.map((f) => [f.account_id, f]));
    const open = accounts.filter((a) => !a.is_closed);
    const imported = open.filter((a) => byId[a.id]?.last_import_at);
    // Oldest last operation first; an imported account without any operation leads.
    imported.sort((a, b) =>
        String(byId[a.id].last_operation_date ?? "").localeCompare(String(byId[b.id].last_operation_date ?? "")) ||
        a.name.localeCompare(b.name, "fr", { sensitivity: "base" })
    );
    tbody.replaceChildren();
    card.hidden = imported.length === 0;
    for (const account of imported) {
        const entry = byId[account.id];
        const row = document.createElement("tr");
        const nameCell = document.createElement("td");
        const pick = document.createElement("button");
        pick.type = "button";
        pick.className = "account-name-link";
        pick.textContent = account.name;
        pick.title = window.t("Choisir ce compte pour le prochain import");
        pick.addEventListener("click", () => {
            const select = document.getElementById("import-account-select");
            select.value = String(account.id);
            document.getElementById("import-file-input").focus();
        });
        nameCell.appendChild(pick);
        row.appendChild(nameCell);
        appendCell(row, entry.last_operation_date ? window.ui.date(entry.last_operation_date) : "-");
        const ageCell = document.createElement("td");
        ageCell.appendChild(window.ui.freshnessPill(entry));
        row.appendChild(ageCell);
        appendCell(row, formatImportDate(entry.last_import_at));
        tbody.appendChild(row);
    }
    const never = open.length - imported.length;
    hint.hidden = never === 0;
    hint.textContent =
        never === 0
            ? ""
            : window.tn(never,
                "{count} compte jamais importé (tenu à la main ou repris de Money) : leur âge est dans l'onglet Comptes.",
                "{count} comptes jamais importés (tenus à la main ou repris de Money) : leur âge est dans l'onglet Comptes.");
}

/**
 * Reload the "Fraicheur des comptes" card. Errors are silent: the card is a reminder, the
 * import itself does not depend on it.
 * @returns {Promise<void>}
 */
async function refreshFreshnessCard() {
    const card = document.getElementById("import-freshness");
    if (!card) {
        return;
    }
    card.setAttribute("aria-busy", "true");
    try {
        const [accounts, freshness] = await Promise.all([window.api.listAccounts(), window.api.listAccountFreshness()]);
        renderFreshnessCard(accounts, freshness);
    } catch (error) {
        // Left as it was (hidden at startup while the app is locked).
    } finally {
        card.removeAttribute("aria-busy");
    }
}

/**
 * Append one option per account to a select element.
 * @param {HTMLSelectElement} select
 * @param {object[]} accounts
 */
function fillAccountOptions(select, accounts) {
    // Starred accounts first, then by name (window.ui.accountsMenuOrder).
    for (const account of window.ui.accountsMenuOrder(accounts)) {
        const option = document.createElement("option");
        option.value = String(account.id);
        option.textContent = account.name;
        select.appendChild(option);
    }
}

/**
 * Show the right state of the Money import card. Priority: a result already on screen stays;
 * else an import running (its notice, shown again each time the tab is shown); else Java missing
 * (no-java notice); else the database holds data (explanation and a button to Options); else the
 * form. When the server cannot be asked, everything stays hidden.
 * @returns {Promise<void>}
 */
async function refreshMoneyImportCard() {
    const form = document.getElementById("money-import-form");
    const unavailable = document.getElementById("money-import-unavailable");
    const noJava = document.getElementById("money-import-no-java");
    const runningNotice = document.getElementById("money-import-running");
    try {
        const { available, java, running } = await window.api.getMoneyImportAvailability();
        // Read after the answer: a result rendered while the request was running must stay.
        const hasResult = !document.getElementById("money-import-result").hidden;
        runningNotice.hidden = hasResult || !running;
        noJava.hidden = hasResult || java !== false || running;
        unavailable.hidden = hasResult || java === false || available || running;
        form.hidden = hasResult || java === false || !available || running;
    } catch (error) {
        form.hidden = true;
        unavailable.hidden = true;
        noJava.hidden = true;
        runningNotice.hidden = true;
    }
}

/**
 * Open the Options tab and bring the "Dossiers de comptes" card into view, where a new folder is
 * created for a Money import. The card is unhidden asynchronously by the Options tab once the
 * folder list is loaded, so the function polls for it (every 100 ms, up to 2 s) and gives up
 * silently when it stays hidden (server mode, exe-only).
 */
function openDataFolderOptions() {
    window.activateTab("tab-options");
    let attempts = 0;
    const scrollWhenShown = () => {
        const card = document.getElementById("security-folders-card");
        if (card && !card.hidden) {
            card.scrollIntoView({ behavior: "smooth", block: "start" });
        } else if (++attempts < 20) {
            setTimeout(scrollWhenShown, 100);
        }
    };
    scrollWhenShown();
}

/**
 * Show the counters and the balance of every account after a Money import.
 * @param {object} result answer of POST /imports/money (or of GET /imports/money/last-result)
 */
function renderMoneyImportResult(result) {
    document.getElementById("money-import-summary").replaceChildren(
        importStat(window.t("Comptes"), result.accounts),
        importStat(window.t("Opérations"), result.transactions),
        importStat(window.t("Catégories"), result.categories),
        importStat(window.t("Virements liés"), result.transfers_linked),
        importStat(window.t("Non catégorisées"), result.uncategorized)
    );
    const tbody = document.getElementById("money-import-balances-tbody");
    tbody.replaceChildren();
    for (const account of result.balances) {
        const row = document.createElement("tr");
        appendCell(row, account.is_closed ? `${account.name} (clos)` : account.name);
        appendCell(row, window.ui.amount(account.balance)).className = account.balance < 0 ? "amount negative" : "amount";
        tbody.appendChild(row);
    }
    renderMoneyImportReport(result);
    document.getElementById("money-import-result").hidden = false;
    document.getElementById("money-import-form").hidden = true;
    document.getElementById("money-import-unavailable").hidden = true;
    document.getElementById("money-import-no-java").hidden = true;
}

/**
 * Show what the import did with the securities and with every row of the file: the check of each
 * securities account against Money, what to verify, and what was left out with the reason.
 * @param {object} result answer of POST /imports/money
 */
function renderMoneyImportReport(result) {
    const target = document.getElementById("money-import-report");
    const line = (tag, text, className = "") => {
        const node = document.createElement(tag);
        node.textContent = text;
        node.className = className;
        return node;
    };
    const list = (texts) => {
        const node = document.createElement("ul");
        node.append(...texts.map((text) => line("li", text)));
        return node;
    };
    const notice = (text, kind) => {
        const node = line("div", "", `notice ${kind}`);
        node.append(line("div", text, "notice-text"));
        return node;
    };
    const { rows, portfolio } = result;
    target.replaceChildren();
    if (portfolio.status === "included") {
        target.append(line("h3", window.t("Titres")),
            line("p", window.t("{accounts} compte(s), {instruments} titre(s), {operations} mouvement(s), {incomes} revenu(s) et frais, {prices} cours.", { accounts: portfolio.accounts, instruments: portfolio.instruments, operations: portfolio.operations, incomes: portfolio.incomes, prices: portfolio.prices })));
        for (const check of portfolio.checks) {
            const total = window.ui.money(Number(check.total));
            const money = check.total_money === null ? "" : window.t(", Money : {total_money}", { total_money: window.ui.money(Number(check.total_money)) });
            target.append({
                same: () => notice(window.t("{account} : {total}, identique à Money (recalcul séparé).", { account: check.account, total }), "ok"),
                partial: () => notice(window.t("{account} : {total}. Espèces et nombres de parts identiques à Money ; valeur non comparée, faute de cours assez récent ou en euros.", { account: check.account, total }), "warn"),
                different: () => notice(`${check.account} : ${total}${money}. ${check.differences.join(" ; ")}.`, "err"),
            }[check.status]());
        }
        if (portfolio.issues.length > 0) {
            target.append(line("h3", window.t("À vérifier ({issues_total})", { issues_total: portfolio.issues_total })),
                list(portfolio.issues.map((issue) => [issue.account, issue.date && window.ui.date(issue.date), issue.security, issue.message].filter(Boolean).join(", "))));
            if (portfolio.issues_total > portfolio.issues.length) {
                target.append(line("p", window.t("Seuls les {count} premiers cas sont affichés.", { count: portfolio.issues.length }), "hint"));
            }
        }
        if (portfolio.prices_aside.length > 0) {
            target.append(line("h3", window.t("Cours non repris")), list(portfolio.prices_aside.map((item) => `${item.reason} : ${item.count}`)));
        }
    }
    target.append(line("h3", window.t("Lignes du fichier")),
        line("p", window.t("{read} lues = {imported} reprises + {merged} fusionnées + {set_aside} écartées.", { read: rows.read, imported: rows.imported, merged: rows.merged, set_aside: rows.set_aside })));
    if (rows.reasons.length > 0) {
        target.append(list(rows.reasons.map((item) => `${item.reason} : ${item.count}`)));
    }
}

/**
 * Ask the server whether a Money import is still running, every MONEY_POLL_MS for at most
 * MONEY_WAIT_MS, until it ends. A lost answer most likely comes from a proxy timeout during the
 * rebuild, which goes on without the page. The calls stay out of the activity indicator: the
 * caller tracks the whole wait under one label.
 * @returns {Promise<{available: boolean, java: boolean, running: boolean}|null>} the last answer
 *   (running still true when the wait ran out), or null when the server could not be asked
 */
async function waitForMoneyImport() {
    for (let waited = 0; ; waited += MONEY_POLL_MS) {
        let state;
        try {
            state = await window.api.getMoneyImportAvailability({ background: true });
        } catch (askError) {
            return null;
        }
        if (!state.running || waited >= MONEY_WAIT_MS) {
            return state;
        }
        await new Promise((resolve) => setTimeout(resolve, MONEY_POLL_MS));
    }
}

/**
 * React to a failed Money import. An answer that never arrived (network error, 502, 503, 504:
 * error.lostAnswer) does not prove the import failed, since the server may have finished it or
 * still be at it. The server is then asked until the import ends (waitForMoneyImport): when the
 * database is no longer available the import did succeed, so the real result is fetched if the
 * server still holds it, else a notice tells the user to check the accounts; when it is still
 * available and nothing runs, the import did not happen and the user can retry. When the state
 * stays unknown (still running at the end of the wait, server unreachable), the page says so and
 * never claims a failure. Any other error shows the server's message.
 * @param {Error} error the error thrown by window.api.importMoneyFile
 * @param {() => Promise<void>} afterSuccess refreshes the lists, as after a normal success
 * @param {HTMLInputElement} fileInput the file field, emptied when the import turns out to have succeeded
 * @returns {Promise<void>}
 */
async function handleMoneyImportError(error, afterSuccess, fileInput) {
    if (!error.lostAnswer) {
        window.showToast(error.message, true);
        refreshMoneyImportCard();
        return;
    }
    const state = await window.activity.track(waitForMoneyImport(), window.t("Reprise du fichier Money..."));
    if (state === null || state.running) {
        window.showToast(window.t("Impossible de savoir pour l'instant si la reprise a abouti : NovaCompte travaille encore ou ne répond pas. Rechargez la page dans quelques minutes : l'onglet Import affichera le résultat."));
        refreshMoneyImportCard();
        return;
    }
    if (state.available) {
        window.showToast(window.t("La reprise n'a pas abouti : la réponse de NovaCompte s'est perdue et votre base est toujours vide. Vous pouvez réessayer."), true);
        refreshMoneyImportCard();
        return;
    }
    // Imported: the database is no longer empty and nothing runs any more.
    fileInput.value = "";
    let result = null;
    try {
        result = await window.api.takeMoneyImportResult();
    } catch (takeError) {
        result = null;
    }
    if (result) {
        renderMoneyImportResult(result);
    } else {
        window.showToast(window.t("La reprise a abouti, mais sa réponse s'est perdue : vérifiez vos comptes et leurs soldes dans l'onglet Comptes."));
        refreshMoneyImportCard();
    }
    await afterSuccess();
}

/**
 * Show the result of a Money import that this page never saw the answer of (done by the first-run
 * wizard, or whose connection dropped), when the server still holds it. A result already on screen
 * is left alone. Called at startup and each time the Import tab is shown, because at startup the
 * app may still be locked and the call refused. Then the card state is refreshed.
 * @param {() => Promise<void>} afterSuccess refreshes the lists after a result is shown
 * @param {boolean} activate open the Import tab for the result (not needed when it is already shown)
 * @returns {Promise<void>}
 */
async function showPendingMoneyResult(afterSuccess, activate) {
    if (document.getElementById("money-import-result").hidden) {
        try {
            const result = await window.api.takeMoneyImportResult();
            if (result) {
                if (activate) {
                    window.activateTab("tab-import");
                }
                renderMoneyImportResult(result);
                await afterSuccess();
            }
        } catch (error) {
            // Locked or unreachable: the next showing of the tab tries again.
        }
    }
    refreshMoneyImportCard();
}

/**
 * Wire the Money import card: send the chosen .mny file and its password, show the balances, refresh
 * what depends on the data. At startup it also shows the result of a reprise done elsewhere (the
 * first-run wizard) that the server still holds, and opens the Import tab for it.
 * The password is read when the button is clicked and the field is emptied in a finally, whatever
 * the outcome; it is never stored. After a success seen here, the copy of the summary the server
 * keeps is taken and dropped, so it does not show again at the next load.
 * @param {() => Promise<void>} reloadAccounts reload the account lists of this tab
 */
function initMoneyImport(reloadAccounts) {
    const button = document.getElementById("money-import-button");
    const fileInput = document.getElementById("money-import-file");
    const passwordInput = document.getElementById("money-import-password");
    if (!button) {
        return;
    }
    const afterSuccess = async () => {
        await reloadAccounts();
        refreshImportHistory();
        if (window.transactionsUi) {
            window.transactionsUi.refreshTable();
        }
    };
    document.getElementById("money-import-open-options").addEventListener("click", openDataFolderOptions);
    // The result of a reprise whose answer the page never saw comes first; the card state follows.
    showPendingMoneyResult(afterSuccess, true);
    window.onTabShown("tab-import", () => showPendingMoneyResult(afterSuccess, false));
    button.addEventListener("click", () => {
        const file = fileInput.files[0];
        if (!file) {
            window.showToast(window.t("Choisir votre fichier Money (.mny)"), true);
            return;
        }
        // The only copy of the password is this local variable: the field is emptied before any await.
        const password = passwordInput.value;
        passwordInput.value = "";
        window.ui.busy(button, async () => {
            let result;
            try {
                result = await window.activity.track(window.api.importMoneyFile(file, password), window.t("Reprise du fichier Money..."));
            } catch (error) {
                await handleMoneyImportError(error, afterSuccess, fileInput);
                return;
            }
            renderMoneyImportResult(result);
            fileInput.value = "";
            // The server keeps the summary for a page that missed the answer; this one saw it, so it is
            // dropped at once and does not come back at the next load (a failure there changes nothing).
            window.api.takeMoneyImportResult().catch(() => {});
            await afterSuccess();
        });
    });
}

/**
 * Reload what a written import changes: the history, the ages of the accounts and the operations.
 */
function refreshAfterImport() {
    closeUndoPanel();
    refreshImportHistory();
    refreshFreshnessCard();
    if (window.transactionsUi) {
        window.transactionsUi.refreshTable();
    }
}

/**
 * Fill the account list and wire the analyze and commit buttons.
 */
function initImportsTab() {
    const accountSelect = document.getElementById("import-account-select");
    const fileInput = document.getElementById("import-file-input");
    const analyzeButton = document.getElementById("import-analyze-button");
    const commitButton = document.getElementById("import-commit-button");
    const historyFilter = document.getElementById("import-history-account");
    if (!accountSelect) {
        return;
    }

    /**
     * Reload the destination list (open accounts only) and the history filter (all accounts),
     * keeping both current choices when the account still exists.
     */
    const reloadAccounts = async () => {
        const accounts = await window.api.listAccounts();
        const selectedAccount = accountSelect.value;
        accountSelect.replaceChildren();
        // Nothing is imported into a closed account; the history filter still lists them.
        fillAccountOptions(accountSelect, accounts.filter((a) => !a.is_closed));
        if ([...accountSelect.options].some((o) => o.value === selectedAccount)) {
            accountSelect.value = selectedAccount;
        }
        const selectedFilter = historyFilter.value;
        historyFilter.replaceChildren(historyFilter.options[0]);
        fillAccountOptions(historyFilter, accounts);
        historyFilter.value = selectedFilter;
    };
    // Fire and forget: at startup the app may still be locked (Session expiree), the tab
    // reloads the lists when it is shown again after unlocking. C-152.
    reloadAccounts().catch(() => {});
    // The lists were filled once at startup only, so an account created (or closed,
    // renamed) afterwards in Comptes stayed missing here until the app was restarted.
    window.onTabShown("tab-import", ({ first }) => {
        if (!first) {
            reloadAccounts().catch(() => {});
        }
        // Every time: an import, an undo or an operation typed elsewhere changes the ages.
        refreshFreshnessCard();
    });
    initMoneyImport(reloadAccounts);

    historyFilter.addEventListener("change", () => {
        closeUndoPanel();
        refreshImportHistory();
    });
    document.getElementById("import-undo-confirm").addEventListener("click", confirmUndo);
    initDecryptCopy();
    document.getElementById("import-undo-cancel").addEventListener("click", closeUndoPanel);
    refreshImportHistory();

    /**
     * Show an analysis in the import preview, exactly as after "Analyser" on a file.
     * Also used by the bank connection (bank-sync.js), which hands over an analysis of the
     * same shape as window.api.analyzeImport returns, so both sources share one preview and
     * one commit path.
     * @param {object} analysis Result of the analysis (token, summary, lines, ...).
     * @param {number} accountId Account the analysis was made for; the commit uses it, since
     *     the cached analysis belongs to that account whatever the destination list shows.
     * @throws If the categories or accounts cannot be loaded: nothing on screen or in state
     *     changes, the new analysis is discarded server-side and the error is rethrown.
     */
    async function showImportAnalysis(analysis, accountId) {
        // Fresh lists each time: categories or accounts may have been created since.
        // Loaded into locals first so a failure leaves the screen and the state untouched.
        let categories;
        let accounts;
        try {
            categories = await window.api.listCategories();
            accounts = await window.api.listAccounts();
        } catch (error) {
            // This analysis will never be shown: free its cached file, then report.
            window.api.discardImportAnalysis(analysis.token).catch(() => {});
            throw error;
        }
        const previous = lastAnalysis;
        importCategories = categories;
        importAccounts = accounts;
        lastAnalysis = analysis;
        importAccountId = accountId;
        // Keep the destination list in line with the preview on screen.
        if ([...accountSelect.options].some((o) => o.value === String(accountId))) {
            accountSelect.value = String(accountId);
        }
        // The analysis on screen is replaced: its cached file will never be committed, unless
        // "Importer" is writing it right now.
        if (previous && previous.token !== analysis.token && previous.token !== committingToken) {
            window.api.discardImportAnalysis(previous.token).catch(() => {});
        }
        renderPreview(analysis);
    }
    window.importsUi = { showAnalysis: showImportAnalysis };

    window.csvImport.init({
        reread: async (mapping) => {
            const shown = lastAnalysis;
            // Written meanwhile, or being written: its file no longer waits for columns.
            if (!shown || shown.token === committingToken) return;
            try {
                const analysis = await window.activity.track(window.api.rereadCsv(shown.token, mapping), window.t("Analyse du fichier..."));
                if (lastAnalysis === shown) await showImportAnalysis(analysis, importAccountId);
            } catch (error) {
                window.showToast(error.message, true);
            }
        },
        cancel: () => document.getElementById("import-cancel-button").click(),
    });

    analyzeButton.addEventListener("click", () => {
        const file = fileInput.files[0];
        if (!accountSelect.value) {
            window.showToast(window.t("Choisir le compte de destination"), true);
            return;
        }
        if (!file) {
            window.showToast(window.t("Choisir un fichier OFX, QIF ou CSV"), true);
            return;
        }
        window.ui.busy(analyzeButton, async () => {
            try {
                // Read before the awaits: the menu may change while the file is analyzed.
                const accountId = Number(accountSelect.value);
                const analysis = await window.activity.track(window.api.analyzeImport(accountId, file), window.t("Analyse du fichier..."));
                await showImportAnalysis(analysis, accountId);
            } catch (error) {
                window.showToast(error.message, true);
            }
        });
    });

    document.getElementById("import-hide-duplicates").addEventListener("change", (event) => {
        const hide = event.target.checked;
        try {
            localStorage.setItem(IMPORT_HIDE_DUPLICATES_KEY, hide ? "1" : "0");
        } catch (error) {
            // Not remembered, still applied now.
        }
        applyHideDuplicates(hide);
    });

    document.getElementById("import-cancel-button").addEventListener("click", () => {
        clearImportPreview(true);
        window.showToast(window.t("Import annulé, rien n'a été écrit."));
    });

    commitButton.addEventListener("click", () => {
        if (!lastAnalysis) {
            return;
        }
        const importedAccountId = importAccountId;
        window.ui.busy(commitButton, async () => {
            const committed = lastAnalysis;
            const cancelButton = document.getElementById("import-cancel-button");
            let result;
            try {
                const edits = [...lineEdits].map(([position, edit]) => ({ position, ...edit }));
                committingToken = committed.token;
                // "Annuler" cannot stop a write already sent: it would claim nothing was written.
                cancelButton.disabled = true;
                result = await window.activity.track(window.api.commitImport(committed.token, [...forcedLines], edits), window.t("Enregistrement des opérations..."));
            } catch (error) {
                window.showToast(error.message, true);
                return;
            } finally {
                committingToken = null;
                cancelButton.disabled = false;
            }
            if (lastAnalysis !== committed) {
                // Another preview was opened meanwhile (file or bank read): leave it on screen.
                window.showToast(window.t("Import précédent terminé."));
                refreshAfterImport();
                return;
            }
            lastAnalysis = null;
            const done = document.createElement("div");
            done.className = "notice ok";
            const doneText = document.createElement("div");
            doneText.className = "notice-text";
            const mirrorCount = result?.summary?.mirrors ?? 0;
            doneText.textContent =
                mirrorCount > 0
                    ? window.tn(mirrorCount,
                        "Import terminé. {count} virement déjà saisi complété par le relevé.",
                        "Import terminé. {count} virements déjà saisis complétés par le relevé.")
                    : window.t("Import terminé.");
            done.append(window.ui.icon("circle-check"), doneText);
            const importedCount = result?.summary?.new ?? 0;
            if (result?.import_batch_id && importedCount > 0) {
                const label = window.tn(importedCount, "Import : {count} opération", "Import : {count} opérations");
                const show = document.createElement("button");
                show.type = "button";
                show.className = "small";
                show.id = "import-show-imported";
                show.textContent = importedCount > 1 ? window.t("Voir les {importedCount} opérations importées", { importedCount }) : window.t("Voir l'opération importée");
                show.addEventListener("click", () =>
                    window.selectTransactionsImport(importedAccountId, result.import_batch_id, label)
                );
                done.appendChild(show);
            }
            clearImportPreview();
            document.getElementById("import-summary").replaceChildren(done);
            document.getElementById("import-result").hidden = false;
            refreshAfterImport();
        });
    });
}

document.addEventListener("DOMContentLoaded", initImportsTab);

/**
 * Import tab, card "Lecture du fichier CSV": how the columns of a CSV were understood, what proves it,
 * and the form that corrects them (POST /imports/analysis/{token}/columns, same preview, same token).
 * The card is folded when the balances of the file prove the reading; it opens by itself when the user
 * must decide something. Loaded before imports.js, which calls window.csvImport.
 */

/** Fields of the form that hold a column number; "" means no column. */
const CSV_COLUMN_FIELDS = ["date", "label", "amount", "debit", "credit", "direction", "balance", "memo", "account"];
/** Columns that must be chosen; the others offer "(aucune)". */
const CSV_REQUIRED_FIELDS = ["date", "label", "amount"];
/** Longest example shown next to a column name. */
const CSV_SAMPLE_LENGTH = 28;

/**
 * An element of the card by the end of its id.
 * @param {string} name e.g. "date" for #csv-date
 * @returns {HTMLElement}
 */
function csvElement(name) {
    return document.getElementById(`csv-${name}`);
}

/**
 * Whether the preview must wait: the columns are unknown, or the file holds several accounts and
 * none was chosen.
 * @param {object} csv "csv" part of the analysis
 * @returns {boolean}
 */
function csvNeedsAnswer(csv) {
    return !csv.mapping || csvNeedsAccount(csv);
}

/**
 * Whether the account to read is still to be chosen.
 * @param {object} csv
 * @returns {boolean}
 */
function csvNeedsAccount(csv) {
    return csv.accounts.length > 1 && !csv.accounts.includes(csv.mapping?.account_value);
}

/**
 * Text of a column in the lists: its name and its first example, which tells more than the name.
 * @param {{name: string, samples: string[]}} column
 * @returns {string}
 */
function csvColumnLabel(column) {
    const sample = column.samples[0];
    if (!sample) return `${column.name} (${window.t("vide")})`;
    const short = sample.length > CSV_SAMPLE_LENGTH ? `${sample.slice(0, CSV_SAMPLE_LENGTH)}...` : sample;
    return `${column.name} : ${short}`;
}

/**
 * Fill a list and select a value.
 * @param {HTMLSelectElement} select
 * @param {Array<[string, string]>} options [value, text]
 * @param {string} value
 */
function fillCsvSelect(select, options, value) {
    select.replaceChildren(...options.map(([key, text]) => {
        const option = document.createElement("option");
        option.value = key;
        option.textContent = text;
        return option;
    }));
    select.value = value;
}

/** Show the amount column, or the debit and credit ones, as chosen in "Montant". */
function syncCsvAmountMode() {
    const two = csvElement("mode").value === "two";
    csvElement("amount-field").hidden = two;
    csvElement("debit-field").hidden = !two;
    csvElement("credit-field").hidden = !two;
    csvElement("direction-field").hidden = two;
}

/**
 * Put the columns in use into the form.
 * @param {object} csv
 */
function fillCsvForm(csv) {
    const mapping = csv.mapping ?? {};
    const columns = csv.columns.map((column) => [String(column.index), csvColumnLabel(column)]);
    for (const field of CSV_COLUMN_FIELDS) {
        const empty = CSV_REQUIRED_FIELDS.includes(field) ? window.t("(à choisir)") : window.t("(aucune)");
        fillCsvSelect(csvElement(field), [["", empty], ...columns], String(mapping[field] ?? ""));
    }
    csvElement("mode").value = mapping.debit != null || mapping.credit != null ? "two" : "one";
    csvElement("date-order").value = mapping.date_order ?? "";
    csvElement("invert").checked = Boolean(mapping.invert);
    syncCsvAmountMode();
}

/**
 * Read the form.
 * @returns {object} body of the columns route; the server checks it
 */
function readCsvForm() {
    const two = csvElement("mode").value === "two";
    const unused = two ? ["amount", "direction"] : ["debit", "credit"];
    const mapping = { invert: csvElement("invert").checked, date_order: csvElement("date-order").value || null };
    for (const field of CSV_COLUMN_FIELDS) {
        const value = csvElement(field).value;
        mapping[field] = value === "" || unused.includes(field) ? null : Number(value);
    }
    mapping.account_value = mapping.account === null ? null : csvElement("account-value").value || null;
    return mapping;
}

/**
 * What is missing in the form, null when it can be sent.
 * @param {object} mapping
 * @returns {string|null}
 */
function csvFormProblem(mapping) {
    if (mapping.date === null) return window.t("Choisir la colonne de la date");
    if (mapping.label === null) return window.t("Choisir la colonne du libellé");
    if (mapping.amount === null && mapping.debit === null && mapping.credit === null) {
        return window.t("Choisir la colonne du montant");
    }
    return null;
}

/**
 * One notice of the card.
 * @param {"ok"|"warn"} tone
 * @param {string} text
 * @param {string[]} [lines] details listed under the text
 * @returns {HTMLElement}
 */
function csvNotice(tone, text, lines = []) {
    const notice = document.createElement("div");
    notice.className = `notice ${tone}`;
    const body = document.createElement("div");
    body.className = "notice-text";
    const sentence = document.createElement("div");
    sentence.textContent = text;
    body.appendChild(sentence);
    for (const line of lines) {
        const detail = document.createElement("div");
        detail.className = "hint csv-unread";
        detail.textContent = line;
        body.appendChild(detail);
    }
    notice.append(window.ui.icon(tone === "ok" ? "circle-check" : "triangle-alert"), body);
    return notice;
}

/**
 * What the user should know about the reading, most important first.
 * @param {object} csv
 * @param {string|null} [signNotice] warning of a card statement, which says more than "only incomes"
 * @returns {HTMLElement[]}
 */
function csvNotices(csv, signNotice) {
    const notices = [];
    if (!csv.mapping) {
        notices.push(csvNotice("warn", window.t("NovaCompte n'a pas reconnu les colonnes de ce fichier. Choisissez-les ci-dessous, puis « Relire le fichier ».")));
        return notices;
    }
    if (csvNeedsAccount(csv)) {
        notices.push(csvNotice("warn", window.t("Ce fichier contient plusieurs comptes. Choisissez celui à importer, puis « Relire le fichier ».")));
        return notices;
    }
    const check = csv.balance_check;
    if (check?.proven && check.gaps.length === 0) {
        notices.push(csvNotice("ok", window.t("Lecture vérifiée : les soldes écrits dans le fichier se recalculent tous à partir des montants.")));
    } else if (check?.proven) {
        const dates = check.gaps.map((day) => window.ui.date(day)).join(", ");
        notices.push(csvNotice("warn", window.t("Le solde écrit dans le fichier ne suit pas les montants à ces dates : {dates}. Il manque peut-être une opération dans le fichier.", { dates })));
    } else if (check) {
        notices.push(csvNotice("warn", window.t("La colonne « Solde » choisie ne correspond pas aux montants. Vérifiez les colonnes, ou choisissez « (aucune) » pour le solde.")));
    } else if (csv.origin === "doubtful") {
        notices.push(csvNotice("warn", window.t("NovaCompte a deviné les colonnes sans pouvoir les vérifier. Contrôlez-les ci-dessous et dans l'aperçu avant d'importer.")));
    }
    if (csv.only_income && !check?.proven && !signNotice) {
        notices.push(csvNotice("warn", window.t("Toutes les opérations lues sont des recettes. Si ce relevé contient des dépenses, choisissez la colonne du sens (débit ou crédit), ou cochez « Inverser les signes ».")));
    }
    if (csv.unread_count > 0) {
        const lines = csv.unread.map((row) => window.t("Ligne {line} : {text}", row));
        if (csv.unread_count > csv.unread.length) lines.push("...");
        notices.push(csvNotice("warn", window.tn(csv.unread_count, "{count} ligne n'a pas pu être lue. Elle ne sera pas importée.", "{count} lignes n'ont pas pu être lues. Elles ne seront pas importées."), lines));
    }
    return notices;
}

/**
 * Where the columns come from, in the title of the card.
 * @param {string} origin "remembered", "guessed", "doubtful", "chosen" or "missing"
 * @returns {string}
 */
function csvOriginLabel(origin) {
    if (origin === "remembered") return window.t("colonnes retenues du dernier import");
    if (origin === "chosen") return window.t("colonnes choisies");
    if (origin === "guessed") return window.t("colonnes reconnues");
    return window.t("colonnes à vérifier");
}

/** Hide the card: no analysis on screen, or not a CSV. */
function hideCsvCard() {
    csvElement("card").hidden = true;
    csvElement("notices").replaceChildren();
}

/**
 * Show how a CSV was read, or hide the card for another format.
 * @param {object} analysis answer of the analysis
 * @returns {boolean} whether a preview can be shown; false when the user must answer first
 */
function renderCsvCard(analysis) {
    const csv = analysis.csv;
    if (!csv) {
        hideCsvCard();
        return true;
    }
    const waiting = csvNeedsAnswer(csv);
    const notices = csvNotices(csv, analysis.sign_notice);
    csvElement("card").hidden = false;
    csvElement("origin").textContent = csvOriginLabel(csv.origin);
    csvElement("notices").replaceChildren(...notices);
    fillCsvForm(csv);
    const several = csv.accounts.length > 1;
    csvElement("account-value-field").hidden = !several;
    fillCsvSelect(
        csvElement("account-value"),
        [["", window.t("(à choisir)")], ...csv.accounts.map((name) => [name, name])],
        csv.mapping?.account_value ?? "",
    );
    // Open when there is something to decide or to check, folded when the balances prove the reading.
    const trusted = csv.balance_check?.proven || ["remembered", "guessed"].includes(csv.origin);
    csvElement("card").open = waiting || !trusted || Boolean(analysis.sign_notice);
    // Without a preview there is no "Annuler" elsewhere on the page.
    csvElement("cancel").hidden = !waiting;
    return !waiting;
}

/**
 * Wire the form.
 * @param {{reread: (mapping: object) => Promise<void>, cancel: () => void}} actions given by imports.js
 */
function initCsvCard(actions) {
    csvElement("mode").addEventListener("change", syncCsvAmountMode);
    csvElement("cancel").addEventListener("click", actions.cancel);
    csvElement("reread").addEventListener("click", () => {
        const mapping = readCsvForm();
        const problem = csvFormProblem(mapping);
        if (problem) {
            window.showToast(problem, true);
            return;
        }
        window.ui.busy(csvElement("reread"), () => actions.reread(mapping));
    });
}

window.csvImport = { init: initCsvCard, render: renderCsvCard, hide: hideCsvCard };

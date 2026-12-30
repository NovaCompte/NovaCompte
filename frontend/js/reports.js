// Etats tab: owns the pivot form, its state and the API calls.
// Rendering of the table is delegated to window.renderPivot (pivot.js).

const PIVOT_MULTI_IDS = [
    "pivot-accounts",
    "pivot-persons",
    "pivot-account-types",
    "pivot-availabilities",
    "pivot-categories",
    "pivot-exclude-categories",
];
const UNCATEGORIZED_ID = 0;
/** Value of the availability filter for the accounts whose availability is not filled in. */
const NO_AVAILABILITY = "none";

let pivotInitialized = false;
let pivotLastParams = null;
let pivotLastResult = null;
// Incremented by every report run: a response that is not the latest is ignored.
let pivotRunCounter = 0;
// Incremented by every detail open/close: same guard for the drill-down panel.
let pivotDetailCounter = 0;
// Scope of the displayed drill-down for the journal of value changes (null: no gains box).
let pivotDetailJournal = null;
/** Causes of a securities gain line of the drill-down. */
const GAIN_CAUSE_LABELS = { price: window.t("Nouveau cours"), buy: window.t("Achat"), sell: window.t("Vente"), statement: window.t("Relevé") };

/**
 * Shortcut for document.getElementById.
 * @param {string} id
 * @returns {HTMLElement}
 */
function pivotEl(id) {
    return document.getElementById(id);
}

/**
 * Values of the ticked checkboxes in a container, as text (account types, availabilities).
 * @param {string} containerId
 * @returns {string[]}
 */
function checkedValues(containerId) {
    return Array.from(pivotEl(containerId).querySelectorAll('input[type="checkbox"]:checked')).map(
        (input) => input.value
    );
}

/**
 * Ids of the ticked checkboxes in a container.
 * @param {string} containerId
 * @returns {number[]}
 */
function checkedIds(containerId) {
    return checkedValues(containerId).map(Number);
}

/**
 * Number typed in an input, or null when empty.
 * @param {string} id
 * @returns {number|null}
 */
function numberOrNull(id) {
    const raw = pivotEl(id).value;
    return raw === "" ? null : Number(raw);
}

/**
 * Build the POST /reports/pivot parameters from the form.
 * An empty multi-select means no filter (null).
 * @returns {object}
 */
function collectPivotParams() {
    const period = pivotEl("pivot-period").value;
    const params = {
        period,
        account_ids: checkedIds("pivot-accounts"),
        person_ids: checkedIds("pivot-persons"),
        account_types: checkedValues("pivot-account-types"),
        availabilities: checkedValues("pivot-availabilities"),
        category_ids: checkedIds("pivot-categories"),
        exclude_category_ids: checkedIds("pivot-exclude-categories"),
        direction: pivotEl("pivot-direction").value,
        text: pivotEl("pivot-text").value.trim() || null,
        amount_min: numberOrNull("pivot-amount-min"),
        amount_max: numberOrNull("pivot-amount-max"),
        exclude_transfers: pivotEl("pivot-exclude-transfers").checked,
        include_closed_accounts: pivotEl("pivot-include-closed").checked,
        include_securities_gains: pivotEl("pivot-securities-gains").checked,
        // Without excluded transfers the payments are already there: the box has no effect.
        include_loan_principal: pivotEl("pivot-exclude-transfers").checked && pivotEl("pivot-loan-principal").checked,
        rows: pivotEl("pivot-rows").value,
        columns: pivotEl("pivot-columns").value,
        compare: pivotEl("pivot-compare").value,
        // The server accepts 0..100: clamp what the user typed instead of failing with a 422.
        small_threshold_pct: Math.min(100, Math.max(0, numberOrNull("pivot-small-threshold") ?? 0)),
    };
    // Empty selection means "no filter".
    const multiKeys = [
        "account_ids", "person_ids", "account_types", "availabilities", "category_ids", "exclude_category_ids",
    ];
    for (const key of multiKeys) {
        if (params[key].length === 0) {
            params[key] = null;
        }
    }
    if (period === "custom") {
        params.date_from = pivotEl("pivot-date-from").value || null;
        params.date_to = pivotEl("pivot-date-to").value || null;
    }
    return params;
}

/**
 * Tick exactly the given ids (or text values) in a checkbox list.
 * @param {string} containerId
 * @param {Array<number|string>|null} ids
 */
function setChecked(containerId, ids) {
    const wanted = new Set((ids || []).map(String));
    pivotEl(containerId)
        .querySelectorAll('input[type="checkbox"]')
        .forEach((input) => {
            input.checked = wanted.has(input.value);
        });
    updateMultiBadges();
}

/**
 * Fill the form from saved pivot parameters (used to load a favorite).
 * @param {object} config
 */
function applyPivotConfig(config) {
    pivotEl("pivot-period").value = config.period;
    pivotEl("pivot-date-from").value = config.date_from || "";
    pivotEl("pivot-date-to").value = config.date_to || "";
    pivotEl("pivot-rows").value = config.rows;
    pivotEl("pivot-columns").value = config.columns;
    pivotEl("pivot-compare").value = config.compare;
    pivotEl("pivot-direction").value = config.direction;
    pivotEl("pivot-small-threshold").value = config.small_threshold_pct ?? 1;
    pivotEl("pivot-text").value = config.text || "";
    pivotEl("pivot-amount-min").value = config.amount_min ?? "";
    pivotEl("pivot-amount-max").value = config.amount_max ?? "";
    pivotEl("pivot-exclude-transfers").checked = config.exclude_transfers;
    pivotEl("pivot-include-closed").checked = config.include_closed_accounts;
    // Reports saved before the box have no such key: unticked, as they were.
    pivotEl("pivot-securities-gains").checked = Boolean(config.include_securities_gains);
    pivotEl("pivot-loan-principal").checked = Boolean(config.include_loan_principal);
    syncLoanPrincipal();
    setChecked("pivot-accounts", config.account_ids);
    setChecked("pivot-persons", config.person_ids);
    // Reports saved before these two lists have no such key: nothing ticked, as they were.
    setChecked("pivot-account-types", config.account_types);
    setChecked("pivot-availabilities", config.availabilities);
    setChecked("pivot-categories", config.category_ids);
    setChecked("pivot-exclude-categories", config.exclude_category_ids);
    syncAccountChoices(false);
    syncCustomDates();
}

/**
 * Show the date fields only for the custom period.
 */
function syncCustomDates() {
    const custom = pivotEl("pivot-period").value === "custom";
    pivotEl("pivot-date-from-field").hidden = !custom;
    pivotEl("pivot-date-to-field").hidden = !custom;
}

/**
 * Show the number of ticked items next to each multi-select.
 */
function updateMultiBadges() {
    document.querySelectorAll("[data-count-for]").forEach((badge) => {
        const count = checkedIds(badge.dataset.countFor).length;
        badge.textContent = count > 0 ? String(count) : "";
    });
}

/**
 * Build one checkbox with its label.
 * @returns {HTMLLabelElement}
 */
function checkItem(value, label, className = "") {
    const wrapper = document.createElement("label");
    wrapper.className = `pivot-check ${className}`.trim();
    const input = document.createElement("input");
    input.type = "checkbox";
    input.value = String(value);
    wrapper.appendChild(input);
    wrapper.appendChild(document.createTextNode(` ${label}`));
    return { wrapper, input };
}

/**
 * Rebuild a checkbox list, keeping what was ticked before.
 * @param {string} containerId
 * @param {{id: number|string, label: string, data?: object}[]} items  data goes to the label's dataset
 */
function fillFlatChecks(containerId, items) {
    const container = pivotEl(containerId);
    const previous = new Set(checkedValues(containerId));
    container.replaceChildren();
    for (const item of items) {
        const { wrapper, input } = checkItem(item.id, item.label);
        Object.assign(wrapper.dataset, item.data || {});
        input.checked = previous.has(String(item.id));
        container.appendChild(wrapper);
    }
}

/**
 * Show in the Comptes list of a view only the accounts it can use: the accounts of the ticked
 * persons, types and availabilities (the server intersects them with the accounts, so an
 * account outside them would give an empty report) and, when "Inclure les comptes clos" is
 * unticked, only open accounts (the net worth view always keeps the closed ones: they are part
 * of its past).
 * A ticked account always stays visible, so no hidden box can filter the report.
 * @param {boolean} uncheckHidden  true after a user change: untick the accounts that leave the
 *   list (then they hide). False when a saved report is loaded, which must not be altered.
 * @param {"pivot"|"networth"} view  prefix of the ids of its lists
 */
function syncAccountChoices(uncheckHidden, view = "pivot") {
    const container = pivotEl(`${view}-accounts`);
    if (!container) return;
    const persons = new Set(checkedValues(`${view}-persons`));
    const types = new Set(checkedValues(`${view}-account-types`));
    const availabilities = new Set(checkedValues(`${view}-availabilities`));
    const includeClosed = view === "networth" || pivotEl("pivot-include-closed").checked;
    let shown = 0;
    container.querySelectorAll("label.pivot-check").forEach((wrapper) => {
        const input = wrapper.querySelector('input[type="checkbox"]');
        const usable =
            (includeClosed || wrapper.dataset.closed !== "1") &&
            (persons.size === 0 || persons.has(wrapper.dataset.personId || "")) &&
            (types.size === 0 || types.has(wrapper.dataset.type || "")) &&
            (availabilities.size === 0 || availabilities.has(wrapper.dataset.availability || NO_AVAILABILITY));
        if (!usable && uncheckHidden) input.checked = false;
        wrapper.hidden = !usable && !input.checked;
        if (!wrapper.hidden) shown += 1;
    });
    let empty = container.querySelector(".pivot-checks-empty");
    if (!empty) {
        empty = document.createElement("p");
        empty.className = "pivot-checks-empty";
        container.appendChild(empty);
    }
    empty.textContent =
        types.size === 0 && availabilities.size === 0
            ? window.t("Aucun compte rattaché aux personnes cochées.")
            : window.t("Aucun compte ne correspond aux personnes, types et disponibilités cochés.");
    empty.hidden = shown > 0;
    updateMultiBadges();
}

/**
 * Add a search field at the top of a category checklist. It filters as the user types, on any
 * part of the name, without case or accents (window.ui.fold, like combo.js): a matching
 * sub-category keeps its parent visible, a matching parent shows all its sub-categories.
 * Hidden boxes keep their ticks; the field only changes what is shown.
 * @param {HTMLElement} container  the .pivot-checks element, already filled
 * @param {string} query  text to restore after a rebuild
 */
function addCategorySearch(container, query) {
    const search = document.createElement("input");
    search.type = "search";
    search.className = "pivot-checks-search";
    search.placeholder = window.t("Rechercher...");
    search.setAttribute("aria-label", window.t("Rechercher une catégorie"));
    search.value = query;
    // Typing must not count as a form change (badges, favorites) nor submit the form.
    search.addEventListener("change", (event) => event.stopPropagation());
    search.addEventListener("keydown", (event) => {
        if (event.key === "Enter") event.preventDefault();
    });
    search.addEventListener("input", () => filterCategoryChecks(container, search.value));
    container.prepend(search);
    filterCategoryChecks(container, query);
}

/**
 * Apply a search text to a category checklist built by fillCategoryTree.
 * @param {HTMLElement} container
 * @param {string} query
 */
function filterCategoryChecks(container, query) {
    const words = window.ui.fold(query).trim().split(/\s+/).filter(Boolean);
    const matches = (wrapper) => words.every((word) => window.ui.fold(wrapper.textContent).includes(word));
    const items = Array.from(container.querySelectorAll("label.pivot-check"));
    let rootWrapper = null;
    let rootMatched = false;
    let rootHasVisibleChild = false;
    const closeRoot = () => {
        if (rootWrapper) rootWrapper.hidden = !(rootMatched || rootHasVisibleChild);
    };
    for (const wrapper of items) {
        if (words.length === 0) {
            wrapper.hidden = false;
            continue;
        }
        if (wrapper.classList.contains("pivot-check-child")) {
            wrapper.hidden = !(rootMatched || matches(wrapper));
            if (!wrapper.hidden) rootHasVisibleChild = true;
            continue;
        }
        closeRoot();
        rootWrapper = wrapper.classList.contains("pivot-check-root") ? wrapper : null;
        rootMatched = matches(wrapper);
        rootHasVisibleChild = false;
        if (!rootWrapper) wrapper.hidden = !rootMatched;
    }
    if (words.length > 0) closeRoot();
}

/**
 * Build a checkbox list of categories, children indented under their parent.
 */
function fillCategoryTree(containerId, categories) {
    const container = pivotEl(containerId);
    const previous = new Set(checkedIds(containerId).map(String));
    const query = container.querySelector(".pivot-checks-search")?.value ?? "";
    container.replaceChildren();

    const label = (category) => category.name + (category.is_archived ? ` ${window.t("(archivée)")}` : "");
    const add = (value, text, className) => {
        const { wrapper, input } = checkItem(value, text, className);
        input.checked = previous.has(String(value));
        container.appendChild(wrapper);
        return input;
    };

    add(UNCATEGORIZED_ID, window.t("(non catégorisé)"), "pivot-check-uncategorized");
    const childrenByParent = {};
    for (const category of categories) {
        if (category.parent_id !== null) {
            (childrenByParent[category.parent_id] ||= []).push(category);
        }
    }
    const byName = (a, b) => a.name.localeCompare(b.name, "fr");
    const roots = categories.filter((c) => c.parent_id === null).sort(byName);
    for (const root of roots) {
        const rootInput = add(root.id, label(root), "pivot-check-root");
        const childInputs = (childrenByParent[root.id] || []).sort(byName).map((child) => {
            return add(child.id, label(child), "pivot-check-child");
        });
        // Ticking a root ticks its sub-categories (the backend includes them anyway).
        rootInput.addEventListener("change", () => {
            childInputs.forEach((input) => {
                input.checked = rootInput.checked;
            });
        });
    }
    addCategorySearch(container, query);
}

/**
 * Type of an account as the reports compare it: trimmed, without case (see pivot.py).
 * @param {object} account
 * @returns {string}
 */
function accountTypeKey(account) {
    return (account.type || "").trim().toLowerCase();
}

/**
 * Choices of the "Types de compte" list: the types of the form of the Comptes tab that at
 * least one account uses, in the order of that form, then any other type found in the base
 * (accounts.type is free text, an import or Claude can write another one), by name.
 * @param {object[]} accounts
 * @returns {{id: string, label: string}[]}
 */
function accountTypeChoices(accounts) {
    const known = typeof ACCOUNT_TYPE_LABELS === "undefined" ? {} : ACCOUNT_TYPE_LABELS;
    const typed = new Map();
    for (const account of accounts) {
        const key = accountTypeKey(account);
        if (key && !typed.has(key)) typed.set(key, known[key] ?? account.type.trim());
    }
    const choices = Object.keys(known)
        .filter((key) => typed.has(key))
        .map((key) => ({ id: key, label: known[key] }));
    const others = [...typed.keys()].filter((key) => !(key in known));
    others.sort((a, b) => typed.get(a).localeCompare(typed.get(b), "fr", { sensitivity: "base" }));
    return choices.concat(others.map((key) => ({ id: key, label: typed.get(key) })));
}

/**
 * Choices of the "Disponibilites" list: the four availabilities, then "Non renseigne".
 * @returns {{id: string, label: string}[]}
 */
function availabilityChoices() {
    const labels = typeof AVAILABILITY_LABELS === "undefined" ? {} : AVAILABILITY_LABELS;
    const choices = Object.entries(labels).map(([id, label]) => ({ id, label }));
    return choices.concat([{ id: NO_AVAILABILITY, label: window.t("Non renseigné") }]);
}

/** Name of an account in the lists, saying when it is closed. */
function accountLabel(account) {
    return account.name + (account.is_closed ? " (clos)" : "");
}

/**
 * Load accounts, persons and categories into the filter lists of both views.
 */
async function loadFormChoices() {
    const [accounts, persons, categories] = await Promise.all([
        window.api.listAccounts(),
        window.api.listPersons(),
        window.api.listCategories(),
    ]);
    for (const view of ["pivot", "networth"]) {
        fillFlatChecks(
            `${view}-accounts`,
            window.ui.accountsMenuOrder(accounts).map((a) => ({
                id: a.id,
                label: accountLabel(a),
                data: {
                    personId: a.person_id === null ? "" : String(a.person_id),
                    closed: a.is_closed ? "1" : "0",
                    type: accountTypeKey(a),
                    availability: a.availability || NO_AVAILABILITY,
                },
            }))
        );
        fillFlatChecks(`${view}-account-types`, accountTypeChoices(accounts));
        fillFlatChecks(`${view}-availabilities`, availabilityChoices());
        fillFlatChecks(
            `${view}-persons`,
            persons.map((p) => ({ id: p.id, label: p.name }))
        );
    }
    fillCategoryTree("pivot-categories", categories);
    fillCategoryTree("pivot-exclude-categories", categories);
    syncAccountChoices(false);
    syncAccountChoices(false, "networth");
    syncNetworthFilters();
}

/**
 * Show the date range of the result and of the comparison, and its currency when it matters.
 * @param {object} result
 */
function renderPivotMeta(result) {
    let text = window.t("Du {start} au {end}", { start: window.ui.date(result.start), end: window.ui.date(result.end) });
    if (result.compare) {
        text += ` ${window.t("(comparé à {start} - {end})", { start: window.ui.date(result.compare.start), end: window.ui.date(result.compare.end) })}`;
    }
    const currencies = window.ui.currencyNote(result);
    pivotEl("pivot-meta").textContent = currencies ? `${text}. ${currencies}` : text;
}

/**
 * Label of a row in the last result: "Solde" for the balance line, "Total <section>" for a
 * section total line, else the row label.
 * @param {string|null} rowKey
 * @param {string|null} sectionKey
 */
function pivotRowLabel(rowKey, sectionKey) {
    const section = (pivotLastResult.sections || []).find((item) => item.key === sectionKey);
    if (rowKey === null) {
        return section ? window.t("Total {label}", { label: section.label }) : window.t("Solde");
    }
    const row = section ? section.rows.find((candidate) => candidate.key === rowKey) : null;
    return row ? row.label : rowKey;
}

/**
 * Label of a column key in the last result ("Total" for null).
 */
function pivotColumnLabel(columnKey) {
    if (columnKey === null) {
        return window.t("Total");
    }
    const column = pivotLastResult.columns.find((candidate) => candidate.key === columnKey);
    return column ? column.label : columnKey;
}

/**
 * Hide the drill-down panel and invalidate pending loads.
 */
function closePivotDetail() {
    pivotDetailCounter += 1;
    pivotDetailJournal = null;
    pivotEl("pivot-detail-journal").hidden = true;
    pivotEl("pivot-detail").hidden = true;
    pivotEl("pivot-detail-tbody").replaceChildren();
}

/**
 * Table cell holding plain text.
 */
function detailTextCell(text) {
    const cell = document.createElement("td");
    cell.textContent = text;
    return cell;
}

/**
 * A price of the server ("108.9") the French way with two decimals at least, and its date.
 * @param {string|null} value
 * @param {string|null} day ISO date
 * @returns {string}
 */
function gainPriceText(value, day) {
    if (value === null || value === undefined) return "?";
    const [whole, fraction = ""] = String(value).split(".");
    const text = `${whole},${fraction.padEnd(2, "0")}`;
    return day ? window.t("{text} le {day}", { text, day: window.ui.date(day) }) : text;
}

/**
 * Libelle and memo cells of a securities gain line: the name of the security opens its sheet
 * (where a wrong price is corrected), the memo tells the cause and the old and new price.
 * @param {object} item a drill-down item with "gain"
 * @returns {HTMLTableCellElement[]}
 */
function gainDetailCells(item) {
    const gain = item.gain;
    const name = document.createElement("td");
    const link = document.createElement("button");
    link.type = "button";
    link.className = "account-name-link";
    link.title = window.t("Ouvrir la fiche du titre");
    link.textContent = item.payee;
    if (gain.price_source === "trade") {
        // The price of a buy or a sale is not in the sheet: it is corrected on that operation.
        link.disabled = true;
        link.title = window.t("Cours d'un achat ou d'une vente : il se corrige sur ce mouvement, dans l'onglet Placements");
    } else {
        // A corrected or deleted price changes the figures: the table is generated again.
        link.addEventListener("click", () => window.openPlacementsInstrument(gain.instrument_id, () => {
            closePivotDetail();
            runPivotReport();
        }));
    }
    name.appendChild(link);
    const prices = gain.previous_price === null
        ? gainPriceText(gain.price, gain.price_date)
        : `${gainPriceText(gain.previous_price, gain.previous_price_date)} → ${gainPriceText(gain.price, gain.price_date)}`;
    // A buy or a sale valued by a price entered the same day says so, as in the Variations view (I-191).
    const cause = `${GAIN_CAUSE_LABELS[gain.cause] ?? gain.cause}${gain.entered_price ? ` ${window.t("+ cours")}` : ""}`;
    return [name, detailTextCell(`${cause} : ${prices}`)];
}

/**
 * Fill the drill-down panel with the lines behind a cell.
 */
function renderPivotDetail(title, detail) {
    pivotEl("pivot-detail-title").textContent = title;
    const count = detail.items.length;
    pivotEl("pivot-detail-summary").textContent =
        window.tn(count, "{count} ligne, total {total}", "{count} lignes, total {total}", { total: formatAmount(detail.total) });
    const tbody = pivotEl("pivot-detail-tbody");
    tbody.replaceChildren();
    if (count === 0) {
        const tr = document.createElement("tr");
        const cell = document.createElement("td");
        cell.className = "pivot-empty";
        cell.colSpan = 6;
        cell.textContent = window.t("Aucune transaction.");
        tr.appendChild(cell);
        tbody.appendChild(tr);
    }
    for (const item of detail.items) {
        const tr = document.createElement("tr");
        tr.appendChild(detailTextCell(window.ui.date(item.date)));
        tr.appendChild(detailTextCell(item.account_name));
        if (item.gain) {
            tr.append(...gainDetailCells(item));
        } else {
            tr.appendChild(detailTextCell(item.payee));
            tr.appendChild(detailTextCell(item.memo || ""));
        }
        tr.appendChild(detailTextCell(item.category_path || window.t("(non catégorisé)")));
        const amount = detailTextCell(formatAmount(item.amount));
        amount.className = "amount";
        if (item.amount < 0) {
            amount.classList.add("negative");
        }
        tr.appendChild(amount);
        tbody.appendChild(tr);
    }
    pivotDetailJournal = detail.gains_journal ?? null;
    pivotEl("pivot-detail-journal").hidden = pivotDetailJournal === null;
    const panel = pivotEl("pivot-detail");
    panel.hidden = false;
    panel.scrollIntoView({ block: "nearest" });
}

// Opens (or replaces) the drill-down panel for a cell of the displayed result.
// sectionKey is "income" / "expense" for a cell inside a section, null for the balance line.
async function openPivotDetail(rowKey, columnKey, sectionKey = null) {
    if (!pivotLastParams || !pivotLastResult) {
        return;
    }
    pivotDetailCounter += 1;
    const token = pivotDetailCounter;
    const params = pivotLastParams;
    const title = `${pivotRowLabel(rowKey, sectionKey)} / ${pivotColumnLabel(columnKey)}`;
    try {
        const detail = await window.api.pivotCell(params, rowKey, columnKey, sectionKey);
        if (token !== pivotDetailCounter) {
            return;
        }
        renderPivotDetail(title, detail);
    } catch (error) {
        if (token === pivotDetailCounter) {
            window.showToast(error.message, true);
        }
    }
}

/**
 * Run the report from the form and draw table and chart.
 * A response that is not the latest run is ignored.
 * @returns {Promise<object|null>}
 */
async function runPivotReport() {
    pivotRunCounter += 1;
    const token = pivotRunCounter;
    const params = collectPivotParams();
    const meta = pivotEl("pivot-meta");
    const previousMeta = meta.textContent;
    meta.textContent = window.t("Calcul en cours...");
    try {
        const result = await window.api.runPivot(params);
        if (token !== pivotRunCounter) {
            return null;
        }
        pivotLastParams = params;
        pivotLastResult = result;
        closePivotDetail();
        renderPivotMeta(result);
        window.renderPivot(pivotEl("pivot-container"), result, { onCellClick: openPivotDetail });
        window.ui.stickyHScroll(pivotEl("pivot-table").closest(".pivot-scroll"));
        syncPivotDisplayChoices(params);
        drawPivotVisual();
        pivotEl("pivot-export").disabled = false;
        return result;
    } catch (error) {
        if (token === pivotRunCounter) {
            // The table still shows the previous result: so does its caption.
            meta.textContent = previousMeta === window.t("Calcul en cours...") ? "" : previousMeta;
            window.showToast(error.message, true);
        }
        return null;
    }
}

// ---- Chart card: the display tried here is the one sent to the dashboard ----

/** Displays that draw one section of the report (the others ignore the section choice). */
const PIVOT_SECTION_DISPLAYS = ["bars", "line", "area", "donut", "kpi"];

// Sankey chart drawn in the chart card (the other charts belong to pivot.js).
let pivotSankeyChart = null;
// Incremented by every draw of the chart card: a late Sankey response is ignored.
let pivotVisualCounter = 0;

/**
 * Replace the options of a select, keeping its value when it is still offered.
 * @param {HTMLSelectElement} select
 * @param {[string, string][]} entries value and label pairs
 * @param {string} fallback value used when the current one is gone
 */
function fillSelect(select, entries, fallback) {
    const previous = select.value;
    select.replaceChildren();
    for (const [value, label] of entries) {
        select.add(new Option(label, value));
    }
    const values = entries.map(([value]) => value);
    select.value = values.includes(previous) ? previous : values.includes(fallback) ? fallback : values[0];
}

/**
 * Offer the displays and Sankey shapes that suit the report just run.
 * @param {object} params pivot parameters of the report
 */
function syncPivotDisplayChoices(params) {
    const displays = window.charts
        .compatibleDisplays(params)
        .map((key) => [key, key === "table" ? window.t("Tableau seul") : window.charts.DISPLAY_LABELS[key]]);
    fillSelect(pivotEl("pivot-display"), displays, "bars");
    const directions = window.charts
        .sankeyDirections(params)
        .map((key) => [key, window.charts.SANKEY_DIRECTION_LABELS[key]]);
    fillSelect(pivotEl("pivot-sankey-direction"), directions, directions[0][0]);
}

/**
 * Display chosen in the chart card and its options, in the shape of a dashboard block.
 * @returns {{display: string, options: object}}
 */
function pivotVisualChoice() {
    const display = pivotEl("pivot-display").value || "bars";
    const options = {};
    if (display === "sankey") {
        options.direction = pivotEl("pivot-sankey-direction").value;
        options.depth = Number(pivotEl("pivot-sankey-depth").value);
    } else if (PIVOT_SECTION_DISPLAYS.includes(display) && pivotLastParams && pivotLastParams.direction === "all") {
        options.section = pivotEl("pivot-section").value;
    }
    return { display, options };
}

/**
 * Draw the chart card for the last report run, with the display chosen in its header.
 * The whole card is hidden when the report has no line.
 */
async function drawPivotVisual() {
    if (!pivotLastResult || !pivotLastParams) {
        return;
    }
    pivotVisualCounter += 1;
    const token = pivotVisualCounter;
    const card = pivotEl("pivot-visual");
    const hasData = pivotLastResult.sections.length > 0;
    card.hidden = !hasData;
    if (!hasData) {
        return;
    }
    const display = pivotEl("pivot-display").value || "bars";
    const sectionSelect = pivotEl("pivot-section");
    const balanceOption = sectionSelect.querySelector('option[value="balance"]');
    balanceOption.hidden = display !== "kpi";
    balanceOption.disabled = display !== "kpi";
    if (display !== "kpi" && sectionSelect.value === "balance") {
        sectionSelect.value = "expense";
    }
    // "Depenses et revenus" draws both sides on one chart: bars and curves only.
    const bothAllowed = window.charts.BOTH_DISPLAYS.includes(display);
    const bothOption = sectionSelect.querySelector('option[value="both"]');
    bothOption.hidden = !bothAllowed;
    bothOption.disabled = !bothAllowed;
    if (!bothAllowed && sectionSelect.value === "both") {
        sectionSelect.value = "expense";
    }
    sectionSelect.hidden = !PIVOT_SECTION_DISPLAYS.includes(display) || pivotLastParams.direction !== "all";
    pivotEl("pivot-sankey-direction").hidden = display !== "sankey";
    pivotEl("pivot-sankey-depth").hidden = display !== "sankey";

    const wrap = pivotEl("pivot-chart-wrap");
    const kpi = pivotEl("pivot-kpi");
    const notes = pivotEl("pivot-visual-notes");
    // A note is a sentence, or a Sankey note {text, amounts} (amounts: blurred in discreet mode).
    const note = (item) => {
        const line = document.createElement("p");
        line.className = typeof item === "object" && item.amounts ? "hint dash-note-amounts" : "hint";
        line.textContent = typeof item === "object" ? item.text : item;
        notes.appendChild(line);
    };
    notes.replaceChildren();
    window.charts.destroy(pivotSankeyChart);
    pivotSankeyChart = null;
    wrap.hidden = display === "table" || display === "kpi";
    wrap.classList.toggle("sankey-wrap", display === "sankey");
    kpi.hidden = display !== "kpi";
    const section = pivotLastParams.direction === "all" ? sectionSelect.value : pivotLastParams.direction;

    if (display === "table") {
        window.clearPivotChart();
        note(window.t("Le tableau ci-dessus sera envoyé tel quel au tableau de bord."));
        return;
    }
    if (display === "kpi") {
        window.clearPivotChart();
        window.charts.renderKpi(kpi, pivotLastResult, { section });
        return;
    }
    if (display === "sankey") {
        window.clearPivotChart();
        let sankey;
        try {
            sankey = await window.api.runSankey(
                pivotLastParams,
                pivotEl("pivot-sankey-direction").value,
                Number(pivotEl("pivot-sankey-depth").value)
            );
        } catch (error) {
            if (token === pivotVisualCounter) {
                window.showToast(error.message, true);
            }
            return;
        }
        if (token !== pivotVisualCounter) {
            return;
        }
        pivotSankeyChart = window.charts.renderSankey(pivotEl("pivot-chart"), sankey);
        if (!pivotSankeyChart) {
            note(window.t("Aucun flux à dessiner pour cette période."));
        }
        window.dashboardSankeyNotes(sankey).forEach(note);
        return;
    }
    if (!window.renderPivotChart(pivotEl("pivot-chart"), pivotLastResult, pivotLastParams.columns, display, section)) {
        note(window.t("Aucune donnée à dessiner pour cette partie de l'état."));
    }
}

/**
 * Hand a file made by the server to the browser.
 * @param {Blob} blob
 * @param {string} name file name proposed
 */
function downloadBlob(blob, name) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
}

/**
 * Download the last run report as etat.csv.
 */
async function exportPivotCsv() {
    if (!pivotLastParams) {
        return;
    }
    try {
        const blob = await window.activity.track(window.api.exportPivot(pivotLastParams), window.t("Préparation du fichier..."));
        downloadBlob(blob, "etat.csv");
    } catch (error) {
        window.showToast(error.message, true);
    }
}

// Favorite loaded from the list: saving under the same name updates it instead of duplicating it.
let loadedFavorite = null;

/**
 * Save the form as a favorite; saving a loaded favorite under the same name updates it.
 * Updating a favorite shown on the dashboard changes its blocks too, so it asks first.
 * @param {{quiet?: boolean}} [options] quiet: no toast and no list refresh (the caller does both)
 * @returns {Promise<object|null>} the saved favorite, null when nothing was saved
 */
async function saveCurrentFavorite(options = {}) {
    const nameInput = pivotEl("pivot-favorite-name");
    const name = nameInput.value.trim();
    if (!name) {
        window.showToast(window.t("Donnez un nom au favori"), true);
        nameInput.focus();
        return null;
    }
    const updating = loadedFavorite !== null && loadedFavorite.name === name;
    if (updating && loadedFavorite.onDashboard) {
        const confirmed = await window.ui.confirm({
            title: window.t("Modifier l'état \"{name}\" ?", { name }),
            message: window.t("Il est affiché sur le tableau de bord : son bloc changera aussi."),
            confirmLabel: window.t("Enregistrer"),
        });
        if (!confirmed) {
            return null;
        }
    }
    let saved;
    try {
        if (updating) {
            saved = await window.api.updatePivotFavorite(loadedFavorite.id, name, collectPivotParams());
        } else {
            saved = await window.api.savePivotFavorite(name, collectPivotParams());
        }
    } catch (error) {
        window.showToast(error.message, true);
        return null;
    }
    if (!updating) {
        loadedFavorite = null;
        nameInput.value = "";
    }
    if (!options.quiet) {
        window.showToast(updating ? window.t("Favori mis à jour") : window.t("Favori enregistré"));
        await renderFavoritesList();
    }
    return saved;
}

/**
 * Save the form as a favorite (see saveCurrentFavorite), then add it to the Summary dashboard
 * with the display chosen in the chart card.
 */
async function sendToDashboard() {
    if (!pivotLastParams) {
        return;
    }
    const saved = await saveCurrentFavorite({ quiet: true });
    if (!saved) {
        return;
    }
    const choice = pivotVisualChoice();
    // The choices follow the last report run: fall back to the table if the form changed since.
    const display = window.charts.compatibleDisplays(saved.config).includes(choice.display) ? choice.display : "table";
    try {
        await window.api.addDashboardBlock({
            saved_report_id: saved.id,
            display,
            width: display === "kpi" ? "third" : display === "sankey" ? "full" : "half",
            options: display === choice.display ? choice.options : {},
        });
    } catch (error) {
        window.showToast(error.message, true);
        await renderFavoritesList();
        return;
    }
    // The loaded favorite now has a block: a later change must be confirmed, as after a reload.
    if (loadedFavorite !== null && loadedFavorite.id === saved.id) {
        loadedFavorite.onDashboard = true;
    }
    await renderFavoritesList();
    const hidden = !pivotEl("pivot-show-dashboard-reports").checked;
    window.showToast(
        hidden
            ? window.t("Envoyé au tableau de bord. L'état est maintenant masqué dans cette liste.")
            : window.t("Envoyé au tableau de bord")
    );
}

/**
 * Delete a favorite after confirmation.
 * @param {{id: number, name: string}} favorite
 */
async function deleteFavorite(favorite) {
    const confirmed = await window.ui.confirm({
        title: window.t("Supprimer le favori \"{name}\" ?", { name: favorite.name }),
        message: favorite.on_dashboard
            ? window.t("Il est affiché sur le tableau de bord : son bloc sera retiré aussi.")
            : undefined,
        confirmLabel: window.t("Supprimer"),
        danger: true,
    });
    if (!confirmed) {
        return;
    }
    try {
        // The confirmation above covers the dashboard block, hence the forced deletion.
        await window.api.deleteSavedReport(favorite.id, Boolean(favorite.on_dashboard));
    } catch (error) {
        window.showToast(error.message, true);
        return;
    }
    if (loadedFavorite !== null && loadedFavorite.id === favorite.id) {
        loadedFavorite = null;
    }
    window.showToast(window.t("Favori supprimé"));
    await renderFavoritesList();
}

const SHOW_DASHBOARD_REPORTS_KEY = "nm.etats.showDashboardReports";

/**
 * Load a favorite into the form and run it.
 * @param {{id: number, name: string, config: object, on_dashboard: boolean}} favorite
 */
async function loadFavorite(favorite) {
    applyPivotConfig(favorite.config);
    loadedFavorite = { id: favorite.id, name: favorite.name, onDashboard: Boolean(favorite.on_dashboard) };
    pivotEl("pivot-favorite-name").value = favorite.name;
    await runPivotReport();
}

// Favorite to load at the next opening of the tab (asked from a dashboard block title).
let pendingFavoriteId = null;

/**
 * Open the Etats tab on a saved report (used by the titles of the dashboard blocks).
 * @param {number} savedReportId
 */
window.openSavedReport = function openSavedReport(savedReportId) {
    pendingFavoriteId = savedReportId;
    window.activateTab("tab-etats");
};

/**
 * Bring what is remembered about the loaded favorite up to date with the server list. It can
 * change outside this page (dashboard dialog or bin, Claude): a block added since the load must
 * still be confirmed before saving, and a deleted report must not be updated any more, or every
 * save under its name would answer "not found".
 * @param {{id: number, on_dashboard: boolean}[]} favorites
 */
function syncLoadedFavorite(favorites) {
    if (loadedFavorite === null) {
        return;
    }
    const current = favorites.find((favorite) => favorite.id === loadedFavorite.id);
    if (current) {
        loadedFavorite.onDashboard = Boolean(current.on_dashboard);
    } else {
        loadedFavorite = null;
    }
}

/**
 * List favorites as chips; a click loads one into the form and runs it, the cross deletes it.
 * The favorites shown on the dashboard are hidden unless the checkbox asks for them, so
 * they are not changed by accident; when listed they carry a "Tableau de bord" tag.
 */
async function renderFavoritesList() {
    const list = pivotEl("report-favorites-list");
    let favorites;
    try {
        favorites = await window.api.listPivotFavorites();
    } catch (error) {
        window.showToast(error.message, true);
        return;
    }
    syncLoadedFavorite(favorites);
    list.replaceChildren();
    const showDashboard = pivotEl("pivot-show-dashboard-reports").checked;
    for (const favorite of favorites) {
        if (favorite.on_dashboard && !showDashboard) {
            continue;
        }
        const item = document.createElement("li");
        item.className = "chip";
        const button = document.createElement("button");
        button.type = "button";
        button.className = "chip-main";
        button.title = window.t("Charger ce favori");
        button.textContent = favorite.name;
        if (favorite.on_dashboard) {
            const tag = document.createElement("span");
            tag.className = "chip-tag";
            tag.textContent = window.t("Tableau de bord");
            button.appendChild(tag);
        }
        button.addEventListener("click", () => loadFavorite(favorite));
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "chip-remove";
        remove.title = window.t("Supprimer ce favori");
        remove.setAttribute("aria-label", window.t("Supprimer le favori {name}", { name: favorite.name }));
        remove.appendChild(window.ui.icon("x"));
        remove.addEventListener("click", () => deleteFavorite(favorite));
        item.appendChild(button);
        item.appendChild(remove);
        list.appendChild(item);
    }
}

// ---- Net worth view ----

const NETWORTH_MONTHS_BACK = 23;

let networthChartInstance = null;
// Last month ends and grouping drawn, kept to redraw the chart when the theme changes.
let networthLast = null;
// Parameters of the result on screen: the export takes them, not a form changed since.
let networthShown = null;
// Incremented by every load: a response that is not the latest is ignored.
let networthRunCounter = 0;
// Waits for the last tick when several accounts are chosen in a row.
let networthAccountsTimer = null;
// Number of ticked accounts, to follow it with the grouping only when it changes.
let networthAccountCount = 0;
/** Lists that choose the accounts of the net worth view, as in the Tableau croisé. */
const NETWORTH_FILTER_IDS = ["networth-accounts", "networth-persons", "networth-account-types", "networth-availabilities"];

/** Step of the curve (day or month), remembered in the browser and in the base. */
const NETWORTH_STEP_KEY = "nm.networth.step";
const NETWORTH_STEP_SETTING = "ui.networth_step";

/**
 * Format a Date as YYYY-MM-DD (local time).
 * @param {Date} date
 * @returns {string}
 */
function isoDate(date) {
    const month = String(date.getMonth() + 1).padStart(2, "0");
    const day = String(date.getDate()).padStart(2, "0");
    return `${date.getFullYear()}-${month}-${day}`;
}

// Default range: first day of the month 23 months ago up to today (24 monthly points).
function defaultNetworthRange() {
    const today = new Date();
    const start = new Date(today.getFullYear(), today.getMonth() - NETWORTH_MONTHS_BACK, 1);
    return { from: isoDate(start), to: isoDate(today) };
}

/**
 * Date range of a choice of the Patrimoine "Periode" list, or null for "Plage personnalisee".
 * The two long ranges are specific to this view (a net worth reads over years) and start on
 * the first day of a month up to today; the others are the named periods of periods.js, so
 * they mean the same days as in the Tableau croise.
 * @param {string} period
 * @returns {{from: string, to: string}|null}
 */
function networthPeriodRange(period) {
    if (period === "last_24_months") {
        return defaultNetworthRange();
    }
    if (period === "last_5_years") {
        const today = new Date();
        return { from: isoDate(new Date(today.getFullYear(), today.getMonth() - 59, 1)), to: isoDate(today) };
    }
    return window.periods.range(period);
}

/** Fill the two dates from the chosen period ("Plage personnalisee" leaves them as typed). */
function applyNetworthPeriod() {
    const range = networthPeriodRange(pivotEl("networth-period").value);
    if (range) {
        pivotEl("networth-date-from").value = range.from;
        pivotEl("networth-date-to").value = range.to;
    }
}

/**
 * Table cell for a net worth amount: empty for a missing value and for zero (reading rule 1,
 * as in the pivot table), red when negative.
 */
function networthAmountCell(value) {
    const cell = document.createElement("td");
    cell.className = "amount";
    if (value === null || value === undefined) {
        cell.classList.add("pivot-none");
        cell.textContent = "";
        return cell;
    }
    if (value === 0) {
        return cell;
    }
    cell.textContent = formatAmount(value);
    if (value < 0) {
        cell.classList.add("negative");
    }
    return cell;
}

/**
 * Draw the net worth table: one row per point, one column per series.
 */
function renderNetworthTable(table, result, groupBy) {
    table.replaceChildren();
    const showTotal = groupBy !== "total";

    const headRow = document.createElement("tr");
    const labels = [window.t("Date"), ...result.series.map((serie) => serie.label)];
    if (showTotal) {
        labels.push(window.t("Total"));
    }
    labels.forEach((text, index) => {
        const th = document.createElement("th");
        th.scope = "col";
        th.textContent = text;
        if (index > 0) {
            th.className = "amount";
        }
        if (showTotal && index === labels.length - 1) {
            th.classList.add("networth-total");
        }
        headRow.appendChild(th);
    });
    const thead = document.createElement("thead");
    thead.appendChild(headRow);
    table.appendChild(thead);

    const tbody = document.createElement("tbody");
    if (result.points.length === 0) {
        const tr = document.createElement("tr");
        const cell = document.createElement("td");
        cell.className = "pivot-empty";
        cell.colSpan = labels.length;
        cell.textContent = window.t("Aucune donnée.");
        tr.appendChild(cell);
        tbody.appendChild(tr);
    }
    for (const point of result.points) {
        const tr = document.createElement("tr");
        const dateCell = document.createElement("td");
        dateCell.textContent = window.ui.date(point.date);
        tr.appendChild(dateCell);
        for (const serie of result.series) {
            // Accounts not open yet at this date have no key: leave the cell empty.
            tr.appendChild(networthAmountCell(point.values[serie.key]));
        }
        if (showTotal) {
            const totalCell = networthAmountCell(point.total);
            totalCell.classList.add("networth-total");
            tr.appendChild(totalCell);
        }
        tbody.appendChild(tr);
    }
    table.appendChild(tbody);
}

/**
 * Write above the month ends the balance of the evening before the period, the last one and the
 * change between them. The first row of the table is the end of the first month: a change read
 * from it would leave that month out.
 * @param {object} result body of GET /reports/net-worth
 */
function renderNetworthChange(result) {
    const last = result.points[result.points.length - 1];
    pivotEl("networth-month-start-label").textContent = window.t("Solde au {date}", { date: window.ui.date(result.start.date) });
    pivotEl("networth-month-start").textContent = window.ui.money(result.start.total, result.currency);
    pivotEl("networth-month-end").textContent = window.ui.money(last.total, result.currency);
    pivotEl("networth-month-change").textContent = window.networthDaily.signedMoney(result.change, result.currency);
}

/**
 * Destroy the net worth chart, if any.
 */
function networthDestroyChart() {
    if (networthChartInstance) {
        networthChartInstance.destroy();
        networthChartInstance = null;
    }
}

/**
 * Chart.js config for the net worth series (line chart).
 */
/** Lines drawn before the smaller series are folded into "Autres" (the palette has 8 colours). */
const NETWORTH_MAX_SERIES = 8;

/**
 * Series of the net worth chart, at most NETWORTH_MAX_SERIES plus "Autres". Past the limit the
 * series are ranked by their last known balance (absolute value) and the smaller ones are
 * added up point by point; a point where none of them has a value stays a gap. The table is
 * not folded: it keeps one row per series.
 * @param {object} result body of GET /reports/net-worth
 * @returns {{label: string, data: (number|null)[], other?: boolean}[]}
 */
function networthChartSeries(result) {
    const valuesOf = (serie) =>
        result.points.map((point) => (serie.key in point.values ? point.values[serie.key] : null));
    const series = result.series.map((serie) => ({ label: serie.label, data: valuesOf(serie) }));
    if (series.length <= NETWORTH_MAX_SERIES) {
        return series;
    }
    const lastValue = (serie) => {
        for (let index = serie.data.length - 1; index >= 0; index -= 1) {
            if (serie.data[index] !== null) return Math.abs(serie.data[index]);
        }
        return 0;
    };
    const ranked = [...series].sort((a, b) => lastValue(b) - lastValue(a));
    const kept = ranked.slice(0, NETWORTH_MAX_SERIES);
    const rest = ranked.slice(NETWORTH_MAX_SERIES);
    const data = result.points.map((_, index) => {
        const present = rest.map((serie) => serie.data[index]).filter((value) => value !== null);
        return present.length === 0 ? null : Math.round(present.reduce((sum, value) => sum + value, 0) * 100) / 100;
    });
    kept.push({ label: window.t("Autres ({count})", { count: rest.length }), data, other: true });
    return kept;
}

function networthChartConfig(result, groupBy) {
    const theme = window.ui.chartTheme();
    const single = groupBy === "total";
    const datasets = networthChartSeries(result).map((serie, index) => {
        // A single series wears the accent; several take the categorical colours in order,
        // and the folded "Autres" the neutral colour, as in charts.js.
        const color = single ? theme.accent : serie.other ? theme.other : theme.series[index % theme.series.length];
        return {
            label: serie.label,
            // A missing key is a gap in the line, not a zero.
            data: serie.data,
            borderColor: color,
            backgroundColor: color,
            borderWidth: 2,
            pointRadius: 0,
            pointHoverRadius: 4,
            tension: 0,
            spanGaps: false,
        };
    });
    if (!single) {
        datasets.push({
            label: window.t("Total"),
            data: result.points.map((point) => point.total),
            borderColor: theme.text,
            backgroundColor: theme.text,
            borderWidth: 2.5,
            pointRadius: 0,
            pointHoverRadius: 4,
            tension: 0,
        });
    }
    return {
        type: "line",
        data: { labels: result.points.map((point) => window.ui.date(point.date)), datasets },
        options: window.ui.chartOptions(theme, { legend: !single }),
    };
}

/**
 * Draw (or redraw) the net worth chart.
 */
function renderNetworthChart(canvas, result, groupBy) {
    networthDestroyChart();
    const hasData = result.points.length > 0;
    canvas.parentElement.parentElement.hidden = !hasData;
    if (!hasData || typeof Chart === "undefined") {
        return;
    }
    networthChartInstance = new Chart(canvas, networthChartConfig(result, groupBy));
}

/**
 * Parameters of the net worth routes, from the form.
 * @returns {object}
 */
function networthQuery() {
    return {
        date_from: pivotEl("networth-date-from").value,
        date_to: pivotEl("networth-date-to").value,
        group_by: pivotEl("networth-group-by").value,
        step: pivotEl("networth-step").value,
        account_ids: checkedIds("networth-accounts"),
        person_ids: checkedIds("networth-persons"),
        account_types: checkedValues("networth-account-types"),
        availabilities: checkedValues("networth-availabilities"),
        tracked: pivotEl("networth-tracked").value,
    };
}

/**
 * Draw a daily result: the curve and, under it, the operations (networth-daily.js).
 */
function renderNetworthDays(result, query) {
    networthDestroyChart();
    const daily = window.networthDaily.everyDay(result);
    const canvas = pivotEl("networth-chart");
    canvas.parentElement.parentElement.hidden = false;
    networthChartInstance = window.networthDaily.show({
        canvas,
        query,
        dates: daily.points.map((point) => point.date),
        config: () => networthChartConfig(daily, query.group_by),
    });
}

/**
 * Download what the view shows under its curve, for the visible zone in daily steps.
 */
async function exportNetworthCsv() {
    const query = networthShown?.step === "day" ? window.networthDaily.visibleQuery() : networthShown;
    if (!query) {
        return;
    }
    try {
        const blob = await window.activity.track(window.api.exportNetWorth(query), window.t("Préparation du fichier..."));
        downloadBlob(blob, `patrimoine_${query.date_from}_${query.date_to}.csv`);
    } catch (error) {
        window.showToast(error.message, true);
    }
}

/**
 * Say how many accounts the curve adds up, with their names in a list that opens.
 * @param {{name: string, is_closed: boolean}[]} accounts
 */
function renderNetworthAccounts(accounts) {
    const details = pivotEl("networth-counted");
    const count = accounts.length;
    details.hidden = false;
    details.querySelector("summary").textContent =
        count === 0 ? window.t("Aucun compte compté") : count === 1 ? window.t("1 compte compté") : window.t("{count} comptes comptés", { count });
    details.querySelector("ul").replaceChildren(
        ...(count === 0 ? [window.t("Aucun compte ne correspond à ces choix.")] : accounts.map(accountLabel)).map((text) => {
            const item = document.createElement("li");
            item.textContent = text;
            return item;
        })
    );
}

/**
 * Load the net worth series from the form and draw it; stale responses are ignored.
 */
async function loadNetworth() {
    clearTimeout(networthAccountsTimer);
    networthRunCounter += 1;
    const token = networthRunCounter;
    const query = networthQuery();
    const groupBy = query.group_by;
    const days = query.step === "day";
    try {
        const result = await window.api.netWorth(query);
        if (token !== networthRunCounter) {
            return;
        }
        networthShown = query;
        networthLast = days ? null : { result, groupBy };
        const note = pivotEl("networth-currencies");
        note.textContent = window.ui.currencyNote(result);
        note.hidden = note.textContent === "";
        renderNetworthAccounts(result.accounts);
        pivotEl("networth-export").disabled = false;
        pivotEl("networth-operations-card").hidden = !days;
        pivotEl("networth-zoom-hint").hidden = !days;
        pivotEl("networth-table-card").hidden = days;
        if (days) {
            renderNetworthDays(result, query);
            return;
        }
        window.networthDaily.hide();
        renderNetworthChange(result);
        renderNetworthTable(pivotEl("networth-table"), result, groupBy);
        window.ui.stickyHScroll(pivotEl("networth-table").closest(".pivot-scroll"));
        renderNetworthChart(pivotEl("networth-chart"), result, groupBy);
    } catch (error) {
        if (token === networthRunCounter) {
            window.showToast(error.message, true);
        }
    }
}

/**
 * Switch between the pivot, net worth and review views.
 * @param {"pivot"|"networth"|"review"} view
 */
function showEtatsView(view) {
    for (const name of ["pivot", "networth", "review"]) {
        pivotEl(`${name}-view`).hidden = name !== view;
        pivotEl(`etats-view-${name}`).classList.toggle("active", name === view);
    }
    // Read again at each display: an import or an entry made elsewhere must show.
    if (view === "networth") {
        loadNetworth();
    }
    if (view === "review") {
        window.reviewUi.show();
    }
}

/**
 * Bring the net worth form in line with its ticked filters: the counts, "Tout effacer", and the
 * choice of the accounts tracked separately, without effect once a person or an account is
 * named (the server shows them whatever they are).
 */
function syncNetworthFilters() {
    updateMultiBadges();
    const ticked = NETWORTH_FILTER_IDS.filter((id) => checkedValues(id).length > 0);
    const tracked = pivotEl("networth-tracked");
    tracked.disabled = ticked.includes("networth-accounts") || ticked.includes("networth-persons");
    pivotEl("networth-clear").hidden = ticked.length === 0 && tracked.value === "without";
    networthAccountCount = checkedIds("networth-accounts").length;
}

/**
 * A filter ticked or unticked. When the number of ticked accounts changes, one account reads
 * best as a total, several as one curve each; the grouping can still be changed, and the other
 * lists leave it alone, as in the Tableau croisé.
 * @param {Event} event
 */
function onNetworthFiltersChanged(event) {
    if (event.currentTarget.id !== "networth-accounts") {
        syncAccountChoices(true, "networth");
    }
    const before = networthAccountCount;
    syncNetworthFilters();
    if (networthAccountCount !== before) {
        pivotEl("networth-group-by").value = networthAccountCount > 1 ? "account" : "total";
    }
    clearTimeout(networthAccountsTimer);
    networthAccountsTimer = setTimeout(loadNetworth, 400);
}

/** "Tout effacer": back to the user's own accounts, in total. */
function clearNetworthFilters() {
    for (const id of NETWORTH_FILTER_IDS) {
        setChecked(id, []);
    }
    pivotEl("networth-tracked").value = "without";
    pivotEl("networth-group-by").value = "total";
    syncAccountChoices(false, "networth");
    syncNetworthFilters();
    loadNetworth();
}

/**
 * Restore the step chosen last time and remember the next choices.
 */
function initNetworthStep() {
    const select = pivotEl("networth-step");
    const known = (value) => value === "day" || value === "month";
    const store = (value) => {
        try {
            localStorage.setItem(NETWORTH_STEP_KEY, value);
        } catch (error) {
            // Not remembered in the browser, still applied and saved in the base.
        }
    };
    let stored = null;
    try {
        stored = localStorage.getItem(NETWORTH_STEP_KEY);
    } catch (error) {
        stored = null;
    }
    if (known(stored)) select.value = stored;
    select.addEventListener("change", () => {
        store(select.value);
        window.api.savePreference(NETWORTH_STEP_SETTING, select.value);
        loadNetworth();
    });
    window.api.loadPreference(NETWORTH_STEP_SETTING, (value) => {
        if (!known(value) || value === select.value) return;
        select.value = value;
        store(value);
        if (!pivotEl("networth-view").hidden) loadNetworth();
    });
}

/**
 * Set the default range and wire the net worth form and view buttons.
 */
function initNetworthView() {
    const range = defaultNetworthRange();
    pivotEl("networth-date-from").value = range.from;
    pivotEl("networth-date-to").value = range.to;
    pivotEl("etats-view-pivot").addEventListener("click", () => showEtatsView("pivot"));
    pivotEl("etats-view-networth").addEventListener("click", () => showEtatsView("networth"));
    pivotEl("etats-view-review").addEventListener("click", () => showEtatsView("review"));
    pivotEl("networth-form").addEventListener("submit", (event) => {
        event.preventDefault();
        loadNetworth();
    });
    // Choosing a period fills the dates and shows the result; typing a date means a custom range.
    pivotEl("networth-period").addEventListener("change", () => {
        applyNetworthPeriod();
        if (pivotEl("networth-period").value !== "custom") {
            loadNetworth();
        }
    });
    pivotEl("networth-tracked").addEventListener("change", () => {
        syncNetworthFilters();
        loadNetworth();
    });
    pivotEl("networth-clear").addEventListener("click", clearNetworthFilters);
    pivotEl("networth-group-by").addEventListener("change", () => loadNetworth());
    for (const id of NETWORTH_FILTER_IDS) {
        pivotEl(id).addEventListener("change", onNetworthFiltersChanged);
    }
    pivotEl("networth-export").addEventListener("click", (event) =>
        window.ui.busy(event.currentTarget, exportNetworthCsv)
    );
    pivotEl("networth-zoom-reset").addEventListener("click", () => window.networthDaily.resetZoom());
    initNetworthStep();
    for (const id of ["networth-date-from", "networth-date-to"]) {
        pivotEl(id).addEventListener("input", () => {
            pivotEl("networth-period").value = "custom";
        });
    }
}

/**
 * On each opening of the tab: reload filter choices, run the first report once, list favorites,
 * and read the net worth view again when it is the one shown.
 */
async function onEtatsTabOpened() {
    if (!pivotEl("networth-view").hidden) {
        loadNetworth();
    }
    if (!pivotEl("review-view").hidden) {
        window.reviewUi.show();
    }
    try {
        await loadFormChoices();
    } catch (error) {
        window.showToast(error.message, true);
    }
    if (pendingFavoriteId !== null) {
        const wanted = pendingFavoriteId;
        pendingFavoriteId = null;
        try {
            const favorite = (await window.api.listPivotFavorites()).find((item) => item.id === wanted);
            if (favorite) {
                pivotInitialized = true;
                showEtatsView("pivot");
                // It comes from the dashboard: show it in the list it would otherwise be hidden from.
                pivotEl("pivot-show-dashboard-reports").checked = true;
                await loadFavorite(favorite);
            }
        } catch (error) {
            window.showToast(error.message, true);
        }
    }
    if (!pivotInitialized) {
        pivotInitialized = true;
        await runPivotReport();
    }
    await renderFavoritesList();
}

/**
 * Wire the pivot form, export, favorites and drill-down, then the net worth view.
 */
/**
 * Grey out the "Capital remboursé des crédits" box while transfers are kept: the loan payments
 * are then already in the report, so the option would change nothing (the server ignores it too).
 */
function syncLoanPrincipal() {
    pivotEl("pivot-loan-principal").disabled = !pivotEl("pivot-exclude-transfers").checked;
}

function initReportsTab() {
    const form = pivotEl("pivot-form");
    if (!form) {
        return;
    }

    pivotEl("pivot-period").addEventListener("change", syncCustomDates);
    form.addEventListener("change", updateMultiBadges);
    pivotEl("pivot-persons").addEventListener("change", () => syncAccountChoices(true));
    pivotEl("pivot-account-types").addEventListener("change", () => syncAccountChoices(true));
    pivotEl("pivot-availabilities").addEventListener("change", () => syncAccountChoices(true));
    pivotEl("pivot-include-closed").addEventListener("change", () => syncAccountChoices(true));
    pivotEl("pivot-exclude-transfers").addEventListener("change", syncLoanPrincipal);
    form.addEventListener("submit", (event) => {
        event.preventDefault();
        const submit = form.querySelector('button[type="submit"]');
        window.ui.busy(submit, runPivotReport);
    });

    pivotEl("pivot-detail-close").addEventListener("click", closePivotDetail);
    pivotEl("pivot-detail-journal").addEventListener("click", () => {
        if (!pivotDetailJournal) return;
        const { account_ids: accountIds, date_from: dateFrom, date_to: dateTo } = pivotDetailJournal;
        window.openPlacementsGains({ accountIds, dateFrom, dateTo });
    });
    pivotEl("pivot-export").addEventListener("click", exportPivotCsv);
    pivotEl("pivot-save-favorite").addEventListener("click", () => saveCurrentFavorite());
    pivotEl("pivot-send-dashboard").addEventListener("click", (event) =>
        window.ui.busy(event.currentTarget, sendToDashboard)
    );
    const showDashboardReports = pivotEl("pivot-show-dashboard-reports");
    try {
        showDashboardReports.checked = localStorage.getItem(SHOW_DASHBOARD_REPORTS_KEY) === "1";
    } catch (error) {
        // Storage can be unavailable (private window): the box simply starts unchecked.
    }
    showDashboardReports.addEventListener("change", () => {
        try {
            localStorage.setItem(SHOW_DASHBOARD_REPORTS_KEY, showDashboardReports.checked ? "1" : "0");
        } catch (error) {
            // Not remembered, still applied to the list below.
        }
        window.api.savePreference("ui.show_dashboard_reports", showDashboardReports.checked ? "1" : "0");
        renderFavoritesList();
    });
    // The base copy wins over the browser one: it is what a restore on another computer brings back.
    window.api.loadPreference("ui.show_dashboard_reports", (value) => {
        if (showDashboardReports.checked !== (value === "1")) {
            showDashboardReports.checked = value === "1";
            renderFavoritesList();
        }
    });
    for (const id of ["pivot-display", "pivot-section", "pivot-sankey-direction", "pivot-sankey-depth"]) {
        pivotEl(id).addEventListener("change", drawPivotVisual);
    }
    pivotEl("pivot-favorite-name").addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
            event.preventDefault();
            saveCurrentFavorite();
        }
    });

    window.onTabShown("tab-etats", () => onEtatsTabOpened());
    syncCustomDates();
    initNetworthView();
}

document.addEventListener("DOMContentLoaded", initReportsTab);
// A canvas does not follow CSS: redraw the charts in the colours of the new theme.
document.addEventListener("theme:changed", () => {
    drawPivotVisual();
    if (networthLast) {
        renderNetworthChart(pivotEl("networth-chart"), networthLast.result, networthLast.groupBy);
    } else if (networthShown) {
        networthDestroyChart();
        networthChartInstance = window.networthDaily.redraw();
    }
});

/**
 * Comptes page: persons and accounts grouped by owner, with balances and group totals,
 * add/edit/delete forms. Names are inserted with textContent, never innerHTML.
 */

let accountsById = {};

const AVAILABILITY_LABELS = {
    daily: window.t("Compte courant"),
    immediate: window.t("Épargne disponible"),
    locked: window.t("Épargne bloquée"),
    invested: window.t("Investissements"),
    debt: window.t("Dettes"),
};

/**
 * Account types, in the order of the form, with the availability each one implies (I-097).
 * Same list as ACCOUNT_TYPES in backend/services/account_types.py (tests/test_account_types.py
 * checks it). The availability stays editable in the form for a special case.
 */
const ACCOUNT_TYPES = {
    courant: { label: window.t("Courant"), availability: "daily" },
    carte: { label: window.t("Carte"), availability: "daily" },
    especes: { label: window.t("Espèces"), availability: "daily" },
    epargne: { label: window.t("Livret / épargne disponible"), availability: "immediate" },
    epargne_bloquee: { label: window.t("Épargne bloquée (PEL, CEL, CAT)"), availability: "locked" },
    assurance_vie: { label: window.t("Assurance vie"), availability: "invested" },
    pea: { label: "PEA", availability: "invested" },
    per: { label: window.t("PER (retraite)"), availability: "locked" },
    pee: { label: window.t("PEE / épargne salariale"), availability: "locked" },
    titres: { label: window.t("Compte titres"), availability: "invested" },
    credit: { label: window.t("Crédit"), availability: "debt" },
};

/** Labels of the account types, also read by the "Types de compte" filter of the Etats tab. */
const ACCOUNT_TYPE_LABELS = Object.fromEntries(
    Object.entries(ACCOUNT_TYPES).map(([key, type]) => [key, type.label]),
);

/**
 * Fill the Type select of the account form from ACCOUNT_TYPES. Credit is left out: a credit
 * account is created with its loan in the Credits tab.
 * @param {HTMLSelectElement} select
 */
function fillAccountTypeOptions(select) {
    select.replaceChildren(...Object.entries(ACCOUNT_TYPES)
        .filter(([key]) => key !== "credit")
        .map(([key, type]) => {
            const option = document.createElement("option");
            option.value = key;
            option.textContent = type.label;
            return option;
        }));
}

/**
 * Put in the Disponibilite select of the account form the availability of the chosen type.
 * A type outside the list (free text from an import or Claude) leaves it as it is.
 * @param {HTMLFormElement} form
 */
function applyTypeAvailability(form) {
    const availability = ACCOUNT_TYPES[form.elements.type.value]?.availability;
    if (availability) {
        setAccountFormSelect(form.elements.availability, availability);
    }
}

/**
 * French label of an account availability.
 * @param {string|null} value daily, immediate, locked, invested, debt or null
 * @returns {string}
 */
function availabilityLabel(value) {
    return AVAILABILITY_LABELS[value] ?? window.t("Non renseigné");
}
let editingAccount = null;
/** Person being edited in the person form, or null in add mode. */
let editingPerson = null;

/**
 * Create an element with an optional class and text (textContent, so names cannot inject HTML).
 * @param {string} tag
 * @param {string} [className]
 * @param {string} [text]
 * @returns {HTMLElement}
 */
function accountsEl(tag, className, text) {
    const node = document.createElement(tag);
    if (className) {
        node.className = className;
    }
    if (text !== undefined && text !== null) {
        node.textContent = text;
    }
    return node;
}

/**
 * Counter of the uncategorized transactions of an account: a pill that opens the account in
 * Transactions filtered on "(non categorisees)", or an empty cell when there are none (the
 * row grid keeps its columns aligned). An excluded account (flagged, or closed) keeps its
 * counter, greyed.
 * @param {object} account
 * @param {number} count
 * @returns {HTMLElement}
 */
function buildUncategorizedCounter(account, count) {
    if (!count) {
        return accountsEl("span", "account-uncategorized");
    }
    const excluded = account.exclude_from_uncategorized || account.is_closed;
    const button = accountsEl(
        "button",
        "pill warn account-uncategorized" + (excluded ? " is-excluded" : ""),
        window.t("{count} à classer", { count })
    );
    button.type = "button";
    button.title =
        window.tn(count, "{count} transaction non catégorisée : cliquer pour les afficher", "{count} transactions non catégorisées : cliquer pour les afficher") +
        (excluded ? ` ${account.is_closed ? window.t("(compte clos, hors total)") : window.t("(compte exclu du total)")}` : "");
    button.addEventListener("click", () => window.selectTransactionsAccount(account.id, { uncategorizedOnly: true }));
    return button;
}

/**
 * Build the list row of one account: name (opens its transactions), type, availability,
 * institution, uncategorized counter, age of its data, balance and the edit / delete actions.
 * @param {object} account
 * @param {number} balance
 * @param {number} uncategorizedCount
 * @param {string} [personName] owner name, searched by the filter field
 * @param {object} [freshness] line of GET /accounts/freshness for this account
 * @returns {HTMLLIElement}
 */
function buildAccountRow(account, balance, uncategorizedCount, personName = "", freshness = undefined) {
    const item = accountsEl("li", "account-item account-row" + (account.is_closed ? " account-closed" : ""));
    // Searched by the "Filtrer les comptes" field: name, institution and owner.
    item.dataset.search = window.ui.fold(`${account.name} ${account.institution ?? ""} ${personName}`);

    const nameButton = accountsEl("button", "account-name-link", account.name + (account.is_closed ? " (clos)" : ""));
    nameButton.type = "button";
    nameButton.title = window.t("Voir les transactions de ce compte");
    nameButton.addEventListener("click", () => window.selectTransactionsAccount(account.id));

    const meta = accountsEl("span", "account-meta");
    meta.appendChild(accountsEl("span", "account-type", ACCOUNT_TYPE_LABELS[account.type] ?? account.type));
    const availability = accountsEl("span", "account-availability", availabilityLabel(account.availability));
    availability.title = window.t("Disponibilité");
    meta.appendChild(availability);
    if (account.institution) {
        meta.appendChild(accountsEl("span", "account-institution", account.institution));
    }
    if (account.exclude_from_uncategorized) {
        const excluded = accountsEl("span", "account-excluded", window.t("Hors total non catégorisées"));
        excluded.title = window.t("Ses opérations non catégorisées ne comptent pas dans le total du tableau de bord");
        meta.appendChild(excluded);
    }
    if (account.tracked_separately) {
        // Same pill style as the exclusion mention: both say "this account is set apart".
        const tracked = accountsEl("span", "account-excluded", window.t("Suivi à part"));
        tracked.title = window.t("Compte suivi sans être à vous (compte commun, compte d'un enfant) : hors patrimoine, hors virements probables et hors épargne disponible. Les états ne changent pas : choisissez les comptes dans leur filtre.");
        meta.appendChild(tracked);
    }

    if (account.has_portfolio) {
        const portfolio = accountsEl("button", "account-name-link account-portfolio-link", window.t("Voir les titres"));
        portfolio.type = "button";
        portfolio.title = window.t("Voir les titres de ce compte dans Placements");
        portfolio.addEventListener("click", () => window.openPlacementsAccount(account.id));
        meta.appendChild(portfolio);
    }

    const balanceEl = accountsEl("span", "account-balance", window.ui.money(balance, account.currency));
    balanceEl.classList.toggle("negative", balance < 0);

    const actions = accountsEl("span", "row-actions");
    const starLabel = account.is_favorite
        ? window.t("Retirer {name} des favoris", { name: account.name })
        : window.t("Mettre {name} en favori (en tête des listes)", { name: account.name });
    const starButton = window.ui.iconButton("star", starLabel, "favorite-btn" + (account.is_favorite ? " is-favorite" : ""));
    starButton.setAttribute("aria-pressed", String(Boolean(account.is_favorite)));
    starButton.addEventListener("click", () => toggleFavorite(account));
    actions.appendChild(starButton);
    const editButton = window.ui.iconButton("pencil", window.t("Modifier le compte {name}", { name: account.name }));
    editButton.addEventListener("click", () => startEditAccount(account));
    const deleteButton = window.ui.iconButton("trash-2", window.t("Supprimer le compte {name}", { name: account.name }), "danger");
    deleteButton.addEventListener("click", () => deleteAccountWithConfirmation(account));
    actions.append(editButton, deleteButton);

    // A closed account no longer receives anything: its age stays grey.
    const freshnessCell = accountsEl("span", "account-freshness");
    freshnessCell.appendChild(window.ui.freshnessPill(freshness, { colored: !account.is_closed }));

    item.append(nameButton, meta, buildUncategorizedCounter(account, uncategorizedCount), freshnessCell, balanceEl, actions);
    return item;
}

/**
 * Star or unstar an account (full PUT /accounts body with is_favorite flipped), then redraw.
 * The other pages read the order again the next time they load their account lists.
 * @param {object} account
 * @returns {Promise<void>}
 */
async function toggleFavorite(account) {
    const { id, ...body } = account;
    try {
        await window.api.updateAccount(id, { ...body, is_favorite: !account.is_favorite });
        await renderComptesTab();
    } catch (error) {
        window.showToast(error.message, true);
    }
}

/**
 * Sort the accounts of one owner group. Sorting stays inside each group so the owner
 * grouping and its totals are kept. Ties fall back on the name.
 * @param {object[]} accounts
 * @param {Object<number, number>} balanceById account id to balance
 * @param {string} mode default (original order), name, name-desc, type, type-desc, amount-desc or amount-asc
 * @returns {object[]} a new sorted array
 */
function sortAccounts(accounts, balanceById, mode) {
    const byName = (a, b) => a.name.localeCompare(b.name, "fr", { sensitivity: "base", numeric: true });
    const balance = (account) => balanceById[account.id] ?? 0;
    const typeLabel = (account) => ACCOUNT_TYPE_LABELS[account.type] ?? account.type;
    const sorted = [...accounts];
    const byType = (a, b) => typeLabel(a).localeCompare(typeLabel(b), "fr", { sensitivity: "base" });
    if (mode === "name") {
        sorted.sort(byName);
    } else if (mode === "name-desc") {
        sorted.sort((a, b) => byName(b, a));
    } else if (mode === "type") {
        sorted.sort((a, b) => byType(a, b) || byName(a, b));
    } else if (mode === "type-desc") {
        sorted.sort((a, b) => byType(b, a) || byName(a, b));
    } else if (mode === "amount-desc") {
        sorted.sort((a, b) => balance(b) - balance(a) || byName(a, b));
    } else if (mode === "amount-asc") {
        sorted.sort((a, b) => balance(a) - balance(b) || byName(a, b));
    }
    // Starred accounts lead their group whatever the sort; the sort is stable, so the order
    // chosen above is kept among favorites and among the others.
    sorted.sort((a, b) => Number(Boolean(b.is_favorite)) - Number(Boolean(a.is_favorite)));
    return sorted;
}

/**
 * Clickable column headers above the account groups: Compte, Type and Solde. A click sorts by
 * that column (a second click reverses the order) through the "Tri" select, so both stay in
 * step and the sort keeps applying inside each owner group, favorites first.
 * @param {string} sortMode the current value of the "Tri" select
 * @returns {HTMLElement}
 */
function buildAccountColumns(sortMode) {
    const header = accountsEl("div", "card flush account-columns");
    const row = accountsEl("div", "account-item account-row account-columns-row");
    /** [label, ascending mode, descending mode, mode of the first click] */
    const columns = {
        name: [window.t("Compte"), "name", "name-desc", "name"],
        type: [window.t("Type"), "type", "type-desc", "type"],
        balance: [window.t("Solde"), "amount-asc", "amount-desc", "amount-desc"],
    };
    const cells = {};
    for (const [key, [label, asc, desc, first]] of Object.entries(columns)) {
        const button = accountsEl("button", "sort-btn", label);
        button.type = "button";
        const order = sortMode === asc ? "asc" : sortMode === desc ? "desc" : "";
        button.dataset.order = order;
        button.title = order
            ? window.t("Trier par {column} (cliquer pour inverser)", { column: label.toLowerCase() })
            : window.t("Trier par {column}", { column: label.toLowerCase() });
        button.setAttribute("aria-label", button.title);
        button.addEventListener("click", () => {
            const select = document.getElementById("accounts-sort");
            select.value = order === "" ? first : order === "asc" ? desc : asc;
            saveAccountsSort(select.value);
            renderComptesTab();
        });
        const cell = accountsEl("span", `account-column account-column-${key}`);
        cell.setAttribute("role", "columnheader");
        cell.setAttribute("aria-sort", order === "asc" ? "ascending" : order === "desc" ? "descending" : "none");
        cell.appendChild(button);
        cells[key] = cell;
    }
    // Same widths as a real row: the counter column and invisible copies of the three action buttons.
    const spacer = accountsEl("span", "row-actions account-columns-spacer");
    spacer.setAttribute("aria-hidden", "true");
    for (const icon of ["star", "pencil", "trash-2"]) {
        const ghost = window.ui.iconButton(icon, "");
        ghost.tabIndex = -1;
        spacer.appendChild(ghost);
    }
    row.setAttribute("role", "row");
    const freshnessHead = accountsEl("span", "account-column account-column-freshness", window.t("Dernière opération"));
    freshnessHead.setAttribute("role", "columnheader");
    freshnessHead.title = window.t("Âge de la dernière opération du compte. En couleur pour les comptes alimentés par import : vert jusqu'à 7 jours, orange jusqu'à 30, rouge au-delà.");
    row.append(cells.name, cells.type, accountsEl("span", "account-uncategorized"), freshnessHead, cells.balance, spacer);
    header.appendChild(row);
    return header;
}

/**
 * Delete an account after confirmation, then redraw the list.
 * @param {object} account
 * @returns {Promise<void>}
 */
async function deleteAccountWithConfirmation(account) {
    const confirmed = await window.ui.confirm({
        title: window.t("Supprimer le compte \"{name}\" ?", { name: account.name }),
        message: window.t('Cette action est définitive. Pour garder l\'historique, cochez plutôt "Compte clôturé".'),
        confirmLabel: window.t("Supprimer"),
        danger: true,
    });
    if (!confirmed) {
        return;
    }
    try {
        await window.api.deleteAccount(account.id);
        window.showToast(window.t("Compte supprimé"));
        await renderComptesTab();
    } catch (error) {
        window.showToast(error.message, true);
    }
}

/**
 * Fill the owner select of the account form, keeping the current choice.
 * @param {object[]} persons
 */
function fillPersonSelect(persons) {
    const personSelect = document.getElementById("account-form-person");
    if (!personSelect) {
        return;
    }
    const selected = personSelect.value;
    const none = accountsEl("option", null, window.t("(sans propriétaire)"));
    none.value = "";
    personSelect.replaceChildren(none);
    for (const person of persons) {
        const option = accountsEl("option", null, person.name);
        option.value = String(person.id);
        personSelect.appendChild(option);
    }
    personSelect.value = selected;
}

/**
 * Total of a group of accounts, one amount per currency: amounts in different currencies are
 * never added (the application stores no exchange rate). Euros come first; a group without any
 * account shows zero euros.
 * @param {{id: number, currency?: string}[]} accounts
 * @param {Object<number, number>} balanceById current balance by account id
 * @returns {HTMLElement}
 */
function accountsGroupTotal(accounts, balanceById) {
    const totals = new Map();
    for (const account of accounts) {
        const currency = (account.currency || "EUR").toUpperCase();
        totals.set(currency, (totals.get(currency) ?? 0) + (balanceById[account.id] ?? 0));
    }
    if (totals.size === 0) {
        totals.set("EUR", 0);
    }
    const node = accountsEl("span", "list-group-total");
    const currencies = [...totals.keys()].sort((a, b) => (b === "EUR") - (a === "EUR") || a.localeCompare(b));
    currencies.forEach((currency, index) => {
        const total = totals.get(currency);
        const amount = accountsEl("span", total < 0 ? "negative" : null, window.ui.money(total, currency));
        node.append(index > 0 ? " · " : "", amount);
    });
    return node;
}

/**
 * Load persons, accounts and balances and render accounts grouped by owner, each group
 * with its total. Closed accounts are hidden unless "Afficher les comptes clotures" is
 * checked; they are then shown dimmed with "(clos)", as in Money.
 * Clicking an account name opens its transactions in the Transactions page; clicking its
 * uncategorized counter opens them filtered on "(non categorisees)".
 */
async function renderComptesTab() {
    const container = document.getElementById("comptes-list");
    if (!container) {
        return;
    }

    let persons, allAccounts, balances, uncategorizedCounts, freshness;
    try {
        // Five calls in parallel; the balances come in one request for every account.
        [persons, allAccounts, balances, uncategorizedCounts, freshness] = await Promise.all([
            window.api.listPersons(),
            window.api.listAccounts(),
            window.api.listAccountBalances(),
            window.api.listUncategorizedCounts(),
            window.api.listAccountFreshness(),
        ]);
    } catch (error) {
        window.ui.loadError(container, window.t("Les comptes n'ont pas pu être chargés"), error, () => {
            container.setAttribute("aria-busy", "true");
            renderComptesTab();
        });
        return;
    }
    accountsById = Object.fromEntries(allAccounts.map((a) => [a.id, a]));
    const showClosed = document.getElementById("accounts-show-closed")?.checked ?? false;
    const accounts = allAccounts.filter((a) => showClosed || !a.is_closed);

    fillPersonSelect(persons);

    const personsById = Object.fromEntries(persons.map((p) => [p.id, p]));
    const balanceByAccountId = Object.fromEntries(balances.map((b) => [b.account_id, b.balance]));
    const uncategorizedByAccountId = Object.fromEntries(uncategorizedCounts.map((c) => [c.account_id, c.count]));
    const freshnessByAccountId = Object.fromEntries(freshness.map((f) => [f.account_id, f]));

    const sortMode = document.getElementById("accounts-sort")?.value ?? "default";
    const groups = new Map();
    for (const account of accounts) {
        const key = account.person_id ?? "none";
        if (!groups.has(key)) {
            groups.set(key, []);
        }
        groups.get(key).push(account);
    }

    container.removeAttribute("aria-busy");
    container.replaceChildren();
    renderPersonAccountChoices();
    if (accounts.length === 0) {
        const empty = accountsEl("div", "card empty");
        empty.appendChild(accountsEl("strong", null, window.t("Aucun compte.")));
        empty.append(
            allAccounts.length > 0
                ? window.t('Tous les comptes sont clôturés : cochez "Afficher les comptes clôturés" pour les voir.')
                : window.t("Créez votre premier compte avec Ajouter un compte.")
        );
        container.appendChild(empty);
        return;
    }
    container.appendChild(buildAccountColumns(sortMode));
    // A person without any account still gets a group, so it can be edited and given accounts.
    for (const person of persons) {
        if (!groups.has(person.id)) {
            groups.set(person.id, []);
        }
    }
    for (const [personKey, groupAccounts] of groups) {
        const personName = personKey === "none" ? window.t("Sans propriétaire") : personsById[personKey]?.name ?? "?";
        const groupEl = accountsEl("section", "person-group card flush");
        const head = accountsEl("header", "list-group-head");
        head.appendChild(accountsEl("h2", null, personName));
        if (personKey !== "none" && personsById[personKey]) {
            const editButton = window.ui.iconButton("pencil", window.t("Modifier {personName}", { personName }), "person-edit");
            editButton.addEventListener("click", () => startEditPerson(personsById[personKey]));
            head.appendChild(editButton);
        }
        head.appendChild(accountsGroupTotal(groupAccounts, balanceByAccountId));
        groupEl.appendChild(head);

        const list = accountsEl("ul", "account-list");
        if (groupAccounts.length === 0) {
            list.appendChild(accountsEl("li", "account-empty", window.t("Aucun compte. Le crayon permet de lui rattacher des comptes.")));
        }
        for (const account of sortAccounts(groupAccounts, balanceByAccountId, sortMode)) {
            list.appendChild(
                buildAccountRow(
                    account,
                    balanceByAccountId[account.id] ?? 0,
                    uncategorizedByAccountId[account.id] ?? 0,
                    personName,
                    freshnessByAccountId[account.id]
                )
            );
        }
        groupEl.appendChild(list);
        container.appendChild(groupEl);
    }
    applyAccountsFilter();
}

/**
 * Hide the accounts that do not match the "Filtrer les comptes" field, and the empty groups.
 */
function applyAccountsFilter() {
    const container = document.getElementById("comptes-list");
    const field = document.getElementById("accounts-filter");
    if (container && field) {
        window.ui.filterList(container, field.value, "li.account-item", "section.person-group");
    }
}

/**
 * Values the account form never offers for a new account: a credit account (type "credit",
 * availability "debt") is created with its loan in the Credits tab. Editing one from the
 * Comptes tab still has to send them back, so they are added as temporary options.
 */
const ACCOUNT_FORM_TEMP_OPTIONS = { type: { credit: window.t("Crédit") }, availability: { debt: window.t("Dettes") } };

/**
 * Remove the temporary options (data-temp) added by setAccountFormSelect, so the form of a new
 * account, or of another account, never offers credit or debt.
 * @param {HTMLFormElement} form
 */
function removeTempAccountOptions(form) {
    form.querySelectorAll("option[data-temp]").forEach((option) => option.remove());
}

/**
 * Select a value in a select of the account form. A value with no option (credit, debt, or a
 * free-text type written by an import or Claude) gets a temporary option marked data-temp:
 * without it the select would read back as "" and the save would send no type (422), drop the
 * Dettes availability or replace the free-text type.
 * @param {HTMLSelectElement} select
 * @param {string} value
 */
function setAccountFormSelect(select, value) {
    const known = [...select.options].some((option) => option.value === value);
    const label = ACCOUNT_FORM_TEMP_OPTIONS[select.name]?.[value] ?? (select.name === "type" && value ? value : null);
    if (!known && label) {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = label;
        option.dataset.temp = "true";
        select.appendChild(option);
    }
    select.value = value;
}

/**
 * Open the account form filled with an existing account, bring it into view and focus the name.
 * The type and availability of a credit account (the account of a loan) are shown but locked.
 * @param {object} account
 */
function startEditAccount(account) {
    const details = document.getElementById("account-form-details");
    const form = document.getElementById("account-form");
    const cancelButton = document.getElementById("account-form-cancel");
    const submitButton = document.getElementById("account-form-submit");
    if (!details || !form) {
        return;
    }
    details.open = true;
    editingAccount = account;
    form.elements.id.value = account.id;
    form.elements.name.value = account.name;
    form.elements.person_id.value = account.person_id ?? "";
    removeTempAccountOptions(form);
    setAccountFormSelect(form.elements.type, account.type);
    setAccountFormSelect(form.elements.availability, account.availability ?? "");
    // A credit account carries a loan: its type and availability are locked (the server refuses
    // a change too). The type is the test, as no credit account is created without its loan.
    const locked = account.type === "credit";
    form.elements.type.disabled = locked;
    form.elements.availability.disabled = locked;
    form.elements.institution.value = account.institution ?? "";
    form.elements.opening_balance.value = account.opening_balance;
    form.elements.opening_date.value = account.opening_date;
    form.elements.is_closed.checked = account.is_closed;
    form.elements.exclude_from_uncategorized.checked = account.exclude_from_uncategorized;
    form.elements.tracked_separately.checked = account.tracked_separately;
    form.elements.has_portfolio.checked = Boolean(account.has_portfolio);
    if (submitButton) submitButton.textContent = window.t("Enregistrer");
    if (cancelButton) cancelButton.style.display = "";
    details.scrollIntoView({ block: "nearest" });
    form.elements.name.focus({ preventScroll: true });
}

/**
 * Fill the account checklist of the person form: the accounts of the person being edited
 * (ticked) and the accounts without owner (unticked), closed ones included with "(clos)".
 * Accounts of other persons are left out: moving them is done from the account form.
 */
function renderPersonAccountChoices() {
    const container = document.getElementById("person-form-accounts");
    if (!container) {
        return;
    }
    const ownerId = editingPerson ? editingPerson.id : null;
    const choices = Object.values(accountsById)
        .filter((account) => account.person_id === null || (ownerId !== null && account.person_id === ownerId))
        .sort((a, b) => a.name.localeCompare(b.name, "fr"));
    container.replaceChildren();
    for (const account of choices) {
        const label = accountsEl("label", "check");
        const input = document.createElement("input");
        input.type = "checkbox";
        input.value = String(account.id);
        input.checked = ownerId !== null && account.person_id === ownerId;
        label.append(input, ` ${account.name}${account.is_closed ? " (clos)" : ""}`);
        container.appendChild(label);
    }
    if (choices.length === 0) {
        container.appendChild(accountsEl("p", "hint", window.t("Aucun compte sans propriétaire.")));
    }
}

/**
 * Open the person form filled with an existing person, with its accounts ticked.
 * @param {object} person
 */
function startEditPerson(person) {
    const details = document.getElementById("person-form-details");
    const form = document.getElementById("person-form");
    if (!details || !form) {
        return;
    }
    editingPerson = person;
    form.elements.id.value = person.id;
    form.elements.name.value = person.name;
    form.elements.color.value = person.color || "#4753d9";
    document.getElementById("person-form-submit").textContent = window.t("Enregistrer");
    document.getElementById("person-form-cancel").style.display = "";
    renderPersonAccountChoices();
    details.open = true;
    details.scrollIntoView({ block: "nearest" });
    form.elements.name.focus({ preventScroll: true });
}

/**
 * Empty the person form and go back to add mode.
 */
function resetPersonForm() {
    const form = document.getElementById("person-form");
    if (!form) {
        return;
    }
    form.reset();
    form.elements.id.value = "";
    editingPerson = null;
    document.getElementById("person-form-submit").textContent = window.t("Ajouter");
    document.getElementById("person-form-cancel").style.display = "none";
    renderPersonAccountChoices();
}

/**
 * Give the ticked accounts to the person and take the unticked ones back to "no owner".
 * Only the accounts whose box differs from their current owner are sent, with the full
 * account body that PUT /accounts/{id} expects (every field kept but person_id).
 * @param {number} personId
 * @returns {Promise<number>} number of accounts changed
 */
async function savePersonAccounts(personId) {
    const boxes = document.querySelectorAll('#person-form-accounts input[type="checkbox"]');
    let changed = 0;
    for (const box of boxes) {
        const account = accountsById[Number(box.value)];
        if (!account) continue;
        const wanted = box.checked ? personId : null;
        if (account.person_id === wanted) continue;
        const { id, ...body } = account;
        await window.api.updateAccount(id, { ...body, person_id: wanted });
        changed += 1;
    }
    return changed;
}

/**
 * Empty the account form and go back to add mode, unlocking the type and availability that
 * the edit of a credit account locked.
 */
function resetAccountForm() {
    const form = document.getElementById("account-form");
    const cancelButton = document.getElementById("account-form-cancel");
    const submitButton = document.getElementById("account-form-submit");
    if (!form) {
        return;
    }
    form.reset();
    removeTempAccountOptions(form);
    applyTypeAvailability(form);
    form.elements.type.disabled = false;
    form.elements.availability.disabled = false;
    form.elements.id.value = "";
    editingAccount = null;
    if (submitButton) submitButton.textContent = window.t("Ajouter");
    if (cancelButton) cancelButton.style.display = "none";
}

/**
 * Wire the person and account forms, then render the page.
 * On edit, fields not shown in the form (notes, sort_order) are kept.
 * A saved edit or a cancel closes the form panel; after an addition it stays open
 * so several accounts can be entered in a row.
 */
/** Browser key remembering the sort of the Comptes page between visits. */
const ACCOUNTS_SORT_KEY = "nm.accounts.sort";
/** Same choice saved in the base, so it survives a new browser profile, a backup and the export. */
const ACCOUNTS_SORT_SETTING = "ui.accounts_sort";

/**
 * Whether a value is one of the sort modes offered by the select (guards stale stored values).
 * @param {string|null} value
 * @returns {boolean}
 */
function isAccountsSortMode(value) {
    const select = document.getElementById("accounts-sort");
    return Boolean(select && value && [...select.options].some((option) => option.value === value));
}

/**
 * Remember the sort of the Comptes page in the browser and in the base.
 * @param {string} value sort mode (an option value of #accounts-sort)
 */
function saveAccountsSort(value) {
    try {
        localStorage.setItem(ACCOUNTS_SORT_KEY, value);
    } catch (error) {
        // Storage unavailable (private window): the base copy still keeps it.
    }
    window.api.savePreference(ACCOUNTS_SORT_SETTING, value);
}

/**
 * Put back the remembered sort: the browser copy at once (no flash), then the base copy, which
 * wins and redraws the page when it differs (same order as the Transactions preferences).
 */
function restoreAccountsSort() {
    const select = document.getElementById("accounts-sort");
    if (!select) return;
    let stored = null;
    try {
        stored = localStorage.getItem(ACCOUNTS_SORT_KEY);
    } catch (error) {
        stored = null;
    }
    if (isAccountsSortMode(stored)) select.value = stored;
    window.api.loadPreference(ACCOUNTS_SORT_SETTING, (value) => {
        if (!isAccountsSortMode(value) || value === select.value) return;
        select.value = value;
        try {
            localStorage.setItem(ACCOUNTS_SORT_KEY, value);
        } catch (error) {
            // Applied for this visit anyway.
        }
        renderComptesTab();
    });
}

function initAccountsTab() {
    const personForm = document.getElementById("person-form");
    if (personForm) {
        const save = async () => {
            const formData = new FormData(personForm);
            const body = {
                name: formData.get("name"),
                color: formData.get("color"),
                sort_order: editingPerson ? editingPerson.sort_order ?? 0 : 0,
            };
            try {
                const person = editingPerson
                    ? await window.api.updatePerson(editingPerson.id, body)
                    : await window.api.createPerson(body);
                const changed = await savePersonAccounts(person.id);
                const verb = editingPerson ? window.t("mise à jour") : window.t("ajoutée");
                window.showToast(changed > 0 ? window.t("Personne {verb}, {changed} compte(s) modifié(s)", { verb, changed }) : window.t("Personne {verb}", { verb }));
                if (editingPerson) {
                    window.ui.closePanel("person-form-details");
                }
                resetPersonForm();
                await renderComptesTab();
            } catch (error) {
                window.showToast(error.message, true);
                // Part of the accounts may have changed: show the real state.
                await renderComptesTab();
            }
        };
        // Busy while it saves: a second click must not create the person twice.
        personForm.addEventListener("submit", (event) => {
            event.preventDefault();
            window.ui.busy(document.getElementById("person-form-submit"), save);
        });
        // "Ajouter une personne" in the page header always opens an empty form, not the last edit.
        document.querySelector('[data-open-panel="person-form-details"]')?.addEventListener("click", resetPersonForm);
        document.getElementById("person-form-cancel")?.addEventListener("click", () => {
            resetPersonForm();
            window.ui.closePanel("person-form-details");
        });
    }

    document.getElementById("accounts-show-closed")?.addEventListener("change", renderComptesTab);
    restoreAccountsSort();
    document.getElementById("accounts-sort")?.addEventListener("change", (event) => {
        saveAccountsSort(event.target.value);
        renderComptesTab();
    });
    // Coming back to the page refreshes the counters, which change as transactions get categorized.
    window.onTabShown("tab-comptes", () => renderComptesTab());
    document.getElementById("accounts-filter")?.addEventListener("input", applyAccountsFilter);

    const accountForm = document.getElementById("account-form");
    if (accountForm) {
        fillAccountTypeOptions(accountForm.elements.type);
        applyTypeAvailability(accountForm);
        // A new type brings its availability; the user can still change it afterwards.
        accountForm.elements.type.addEventListener("change", () => applyTypeAvailability(accountForm));
        const save = async () => {
            const formData = new FormData(accountForm);
            const personId = formData.get("person_id");
            const payload = {
                name: formData.get("name"),
                person_id: personId ? Number(personId) : null,
                // Read from the selects: a disabled one (account of a loan) is left out of FormData.
                type: accountForm.elements.type.value,
                availability: accountForm.elements.availability.value || null,
                institution: formData.get("institution") || null,
                // Not in the form: an account in another currency (created through MCP) keeps it.
                currency: editingAccount ? editingAccount.currency : "EUR",
                opening_balance: Number(formData.get("opening_balance")) || 0,
                opening_date: formData.get("opening_date"),
                is_closed: formData.get("is_closed") === "on",
                exclude_from_uncategorized: formData.get("exclude_from_uncategorized") === "on",
                tracked_separately: formData.get("tracked_separately") === "on",
                has_portfolio: formData.get("has_portfolio") === "on",
                notes: editingAccount ? editingAccount.notes : null,
                sort_order: editingAccount ? editingAccount.sort_order : 0,
            };
            const id = formData.get("id");
            try {
                if (id) {
                    await window.api.updateAccount(Number(id), payload);
                    window.showToast(window.t("Compte mis à jour"));
                    window.ui.closePanel("account-form-details");
                } else {
                    await window.api.createAccount(payload);
                    window.showToast(window.t("Compte ajouté"));
                }
                resetAccountForm();
                await renderComptesTab();
            } catch (error) {
                window.showToast(error.message, true);
            }
        };
        // Busy while it saves: a second click must not create the account twice.
        accountForm.addEventListener("submit", (event) => {
            event.preventDefault();
            window.ui.busy(document.getElementById("account-form-submit"), save);
        });
    }

    // "Ajouter un compte" always opens an empty form, even over an edit in progress: ui.openPanel
    // only opens the panel (no toggle event when it is already open), so without this reset the
    // edited account (id, temporary Crédit / Dettes options) would stay and be updated instead.
    // This listener on the button runs before the document-level opener of ui.js.
    document.querySelector('[data-open-panel="account-form-details"]')?.addEventListener("click", resetAccountForm);

    const cancelButton = document.getElementById("account-form-cancel");
    if (cancelButton) {
        cancelButton.addEventListener("click", () => {
            resetAccountForm();
            window.ui.closePanel("account-form-details");
        });
    }

    // Closing the panel abandons a pending edit: the next opening starts a new account.
    document.getElementById("account-form-details")?.addEventListener("toggle", (event) => {
        if (!event.target.open) {
            resetAccountForm();
        }
    });
}

document.addEventListener("DOMContentLoaded", initAccountsTab);

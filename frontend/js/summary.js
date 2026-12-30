/**
 * Built-in blocks of the Summary dashboard, exposed as window.summaryBuiltins: net worth and
 * its recent change, to-do notices, 12-month balance chart, top categories of the month,
 * balances by account and by person. They all read the one payload of GET /summary; the
 * layout around them (cards, order, edit mode) belongs to dashboard.js.
 * The "Par compte" block is sorted here, by a click on its column headers (name, type, balance);
 * the choice is remembered like the sort of the Comptes page.
 * Every value is inserted with textContent, never innerHTML.
 */

/**
 * Create an element with an optional class and text.
 * @param {string} tag
 * @param {string} [className]
 * @param {string} [text]
 * @returns {HTMLElement}
 */
function summaryEl(tag, className, text) {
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
 * French label of a "YYYY-MM" month key.
 * @param {string} monthKey e.g. "2026-03"
 * @param {"short"|"long"} [style="short"] short: "mars 26", long: "mars 2026"
 * @returns {string} the key itself when it cannot be parsed
 */
function summaryMonthLabel(monthKey, style = "short") {
    const match = /^(\d{4})-(\d{2})$/.exec(monthKey);
    if (!match) {
        return monthKey;
    }
    const date = new Date(Number(match[1]), Number(match[2]) - 1, 1);
    return new Intl.DateTimeFormat(window.i18n.locale, {
        month: "short",
        year: style === "long" ? "numeric" : "2-digit",
    }).format(date);
}

/**
 * Format a change with an explicit sign in front of a gain.
 * @param {number} value
 * @param {string} [currency] euros by default
 * @returns {string}
 */
function summarySignedMoney(value, currency) {
    return `${value > 0 ? "+" : ""}${window.ui.money(value, currency)}`;
}

/**
 * Build one figure of the headline row.
 * @param {string} label
 * @param {string} value
 * @param {{main?: boolean, negative?: boolean}} [options]
 * @returns {HTMLElement}
 */
function summaryTile(label, value, options = {}) {
    const tile = summaryEl("div", options.main ? "tile tile-main" : "tile");
    tile.appendChild(summaryEl("div", "tile-label", label));
    const valueEl = summaryEl("div", "tile-value", value);
    valueEl.classList.toggle("negative", Boolean(options.negative));
    tile.appendChild(valueEl);
    return tile;
}

/**
 * Build a label + amount row.
 * @param {Node|string} label
 * @param {number} value
 * @param {string} [currency] of a row that is not in euros
 * @returns {HTMLTableRowElement}
 */
function summaryAmountRow(label, value, currency) {
    const row = document.createElement("tr");
    const labelCell = document.createElement("td");
    labelCell.append(label);
    const amountCell = summaryEl("td", value < 0 ? "amount negative" : "amount", window.ui.money(value, currency));
    row.append(labelCell, amountCell);
    return row;
}

/**
 * Build a to-do notice.
 * @param {string} text
 * @param {...{label: string, onClick: function}} actions optional buttons, in order
 * @returns {HTMLElement}
 */
function summaryNotice(text, ...actions) {
    const notice = summaryEl("div", "notice warn");
    notice.appendChild(window.ui.icon("circle-alert"));
    notice.appendChild(summaryEl("div", "notice-text", text));
    for (const action of actions) {
        const button = summaryEl("button", "small", action.label);
        button.type = "button";
        button.addEventListener("click", action.onClick);
        notice.appendChild(button);
    }
    return notice;
}

/** Setting that lists the cards whose positive balance is normal (backend/services/card_checks.py). */
const POSITIVE_CARDS_SETTING = "ui.positive_cards_accepted";

/**
 * Stop warning about the positive balance of a card, for good (a prepaid card).
 * @param {number} accountId
 * @param {HTMLElement} notice removed once the choice is saved
 */
async function acceptPositiveCard(accountId, notice) {
    try {
        const known = (await window.api.getSetting(POSITIVE_CARDS_SETTING)).value ?? "";
        const ids = new Set([...known.split(",").filter(Boolean), String(accountId)]);
        await window.api.setSetting(POSITIVE_CARDS_SETTING, [...ids].join(","));
        notice.remove();
    } catch (error) {
        window.showToast(error.message, true);
    }
}

/**
 * To-do notice of a card whose balance is above zero after its settlement.
 * @param {{account_id: number, account_name: string}} card
 * @returns {HTMLElement}
 */
function positiveCardNotice(card) {
    const notice = summaryNotice(
        window.t("La carte « {account} » a un solde positif : il manque des achats, ou un règlement est en trop.", { account: card.account_name }),
        { label: window.t("Voir ce compte"), onClick: () => window.selectTransactionsAccount(card.account_id) },
        { label: window.t("Que vérifier ?"), onClick: () => window.openHelp("guide-utilisateur", "si-la-carte-a-un-solde-positif") },
        { label: window.t("C'est normal"), onClick: () => acceptPositiveCard(card.account_id, notice) }
    );
    return notice;
}

/**
 * Fill a block body with a table (label and amount, plus the columns a block adds), or one
 * muted line when there is nothing to list.
 * @param {HTMLElement} body
 * @param {HTMLTableRowElement[]} rows
 * @param {string} emptyText
 * @param {HTMLTableRowElement} [headRow] header row; the block has no header without it
 */
function summaryTableInto(body, rows, emptyText, headRow) {
    const table = summaryEl("table", "summary-table");
    if (headRow) {
        const thead = document.createElement("thead");
        thead.appendChild(headRow);
        table.appendChild(thead);
    }
    const tbody = document.createElement("tbody");
    if (rows.length === 0) {
        const row = document.createElement("tr");
        const cell = summaryEl("td", "muted", emptyText);
        cell.colSpan = headRow ? headRow.cells.length : 2;
        row.appendChild(cell);
        tbody.appendChild(row);
    } else {
        tbody.append(...rows);
    }
    table.appendChild(tbody);
    body.replaceChildren(table);
}

/** Browser key remembering the sort of the "Par compte" block between visits. */
const SUMMARY_ACCOUNTS_SORT_KEY = "nm.summary.accountsSort";
/** Same choice saved in the base, so it survives a new browser profile, a backup and the export. */
const SUMMARY_ACCOUNTS_SORT_SETTING = "ui.summary_accounts_sort";
/**
 * Sortable columns of the "Par compte" block, same modes as the Comptes page: a text column
 * starts from A to Z, the balance from the largest (what one looks for first).
 */
const SUMMARY_ACCOUNT_COLUMNS = [
    { label: window.t("Compte"), asc: "name", desc: "name-desc", first: "name" },
    { label: window.t("Type"), asc: "type", desc: "type-desc", first: "type" },
    { label: window.t("Solde"), asc: "amount-asc", desc: "amount-desc", first: "amount-desc", amount: true },
];
const SUMMARY_ACCOUNT_SORT_MODES = SUMMARY_ACCOUNT_COLUMNS.flatMap((column) => [column.asc, column.desc]);

/** Current sort of the "Par compte" block: "default" (order of the server) or one of the modes above. */
let summaryAccountsSort = "default";
/** True once the copy saved in the base has been asked for (once per page load). */
let summaryAccountsSortAsked = false;
try {
    const stored = localStorage.getItem(SUMMARY_ACCOUNTS_SORT_KEY);
    if (SUMMARY_ACCOUNT_SORT_MODES.includes(stored)) {
        summaryAccountsSort = stored;
    }
} catch (error) {
    // Storage unavailable (private window): the base copy is read at the first draw.
}

/**
 * French label of the type of an account row of GET /summary (labels of the Comptes page,
 * accounts.js; a type without a label, such as "PEA", is shown as it is).
 * @param {{account_type?: string}} row
 * @returns {string}
 */
function summaryAccountTypeLabel(row) {
    const type = row.account_type ?? "";
    return (typeof ACCOUNT_TYPE_LABELS !== "undefined" && ACCOUNT_TYPE_LABELS[type]) || type;
}

/**
 * Sort the rows of the "Par compte" block. Ties fall back on the name, A to Z.
 * @param {{account_name: string, account_type?: string, balance: number}[]} rows
 * @param {string} mode default (order received), name, name-desc, type, type-desc, amount-desc or amount-asc
 * @returns {object[]} a new array
 */
function summarySortAccounts(rows, mode) {
    const byName = (a, b) => a.account_name.localeCompare(b.account_name, "fr", { sensitivity: "base", numeric: true });
    const byType = (a, b) =>
        summaryAccountTypeLabel(a).localeCompare(summaryAccountTypeLabel(b), "fr", { sensitivity: "base" });
    const sorted = [...rows];
    if (mode === "name") {
        sorted.sort(byName);
    } else if (mode === "name-desc") {
        sorted.sort((a, b) => byName(b, a));
    } else if (mode === "type") {
        sorted.sort((a, b) => byType(a, b) || byName(a, b));
    } else if (mode === "type-desc") {
        sorted.sort((a, b) => byType(b, a) || byName(a, b));
    } else if (mode === "amount-desc") {
        sorted.sort((a, b) => b.balance - a.balance || byName(a, b));
    } else if (mode === "amount-asc") {
        sorted.sort((a, b) => a.balance - b.balance || byName(a, b));
    }
    return sorted;
}

/**
 * Header row of the "Par compte" block: one sort button per column. A click sorts by that
 * column, a second click reverses the order; the choice is saved in the browser and in the base.
 * @param {function(): void} redraw draws the block again with the new sort
 * @returns {HTMLTableRowElement}
 */
function summaryAccountsHead(redraw) {
    const row = document.createElement("tr");
    for (const column of SUMMARY_ACCOUNT_COLUMNS) {
        const order = summaryAccountsSort === column.asc ? "asc" : summaryAccountsSort === column.desc ? "desc" : "";
        const button = summaryEl("button", "sort-btn", column.label);
        button.type = "button";
        button.dataset.order = order;
        button.title = order
            ? window.t("Trier par {column} (cliquer pour inverser)", { column: column.label.toLowerCase() })
            : window.t("Trier par {column}", { column: column.label.toLowerCase() });
        button.setAttribute("aria-label", button.title);
        button.addEventListener("click", () => {
            summaryAccountsSort = order === "" ? column.first : order === "asc" ? column.desc : column.asc;
            try {
                localStorage.setItem(SUMMARY_ACCOUNTS_SORT_KEY, summaryAccountsSort);
            } catch (error) {
                // Storage unavailable (private window): the base copy still keeps it.
            }
            window.api.savePreference(SUMMARY_ACCOUNTS_SORT_SETTING, summaryAccountsSort);
            redraw();
        });
        const cell = summaryEl("th", column.amount ? "amount" : null);
        cell.scope = "col";
        cell.setAttribute("aria-sort", order === "asc" ? "ascending" : order === "desc" ? "descending" : "none");
        cell.appendChild(button);
        row.appendChild(cell);
    }
    return row;
}

/**
 * Ask once for the sort saved in the base; it wins over the browser copy (same order as the
 * sort of the Comptes page), which brings the choice back after a restore on another computer.
 * @param {function(): void} redraw called when the saved sort differs from the one drawn
 */
function summaryRestoreAccountsSort(redraw) {
    if (summaryAccountsSortAsked) {
        return;
    }
    summaryAccountsSortAsked = true;
    window.api.loadPreference(SUMMARY_ACCOUNTS_SORT_SETTING, (value) => {
        if (!SUMMARY_ACCOUNT_SORT_MODES.includes(value) || value === summaryAccountsSort) {
            return;
        }
        summaryAccountsSort = value;
        try {
            localStorage.setItem(SUMMARY_ACCOUNTS_SORT_KEY, value);
        } catch (error) {
            // Applied for this visit anyway.
        }
        redraw();
    });
}

/**
 * Renderers of the built-in blocks, by builtin_key. Each fills `body` from the payload of
 * GET /summary and may return {chart} (a Chart.js instance the dashboard must destroy) or
 * {empty: true} (nothing to show: the dashboard hides the block outside the edit mode).
 * @type {Object<string, function(HTMLElement, object): ({chart?: Chart, empty?: boolean}|void)>}
 */
window.summaryBuiltins = {
    /**
     * Total net worth, then its change over the current month and since the first month of
     * the balance history (both derived from balance_history, no extra request).
     */
    net_worth(body, summary) {
        body.classList.add("card-pad");
        const grid = summaryEl("div", "kpi-grid");
        grid.appendChild(
            summaryTile(window.t("Patrimoine total"), window.ui.money(summary.total_net_worth, summary.currency), {
                main: true,
                negative: summary.total_net_worth < 0,
            })
        );
        // Accounts in another currency are not converted: each currency has its own figure.
        for (const other of summary.other_currency_totals ?? []) {
            grid.appendChild(
                summaryTile(window.t("Comptes en {currency}", { currency: other.currency }), window.ui.money(other.total, other.currency), {
                    negative: other.total < 0,
                })
            );
        }
        const history = summary.balance_history;
        if (history.length >= 2) {
            const last = history[history.length - 1].balance;
            const monthChange = last - history[history.length - 2].balance;
            grid.appendChild(summaryTile(window.t("Ce mois-ci"), summarySignedMoney(monthChange, summary.currency), { negative: monthChange < 0 }));
            const first = history[0];
            const periodChange = last - first.balance;
            grid.appendChild(
                summaryTile(window.t("Depuis fin {month}", { month: summaryMonthLabel(first.month, "long") }), summarySignedMoney(periodChange, summary.currency), {
                    negative: periodChange < 0,
                })
            );
        }
        body.replaceChildren(grid);
    },

    /** To-do alerts: uncategorized transactions, transfers to confirm, pending transfers, cards above zero, subscriptions. */
    alerts(body, summary) {
        body.classList.add("card-pad");
        const stack = summaryEl("div", "notice-stack");
        if (summary.uncategorized_count > 0) {
            stack.appendChild(
                summaryNotice(window.t("{uncategorized_count} transactions non catégorisées", { uncategorized_count: summary.uncategorized_count }), {
                    label: window.t("Voir ces transactions"),
                    // All accounts, filtered like the count (excluded accounts left out).
                    onClick: () => window.selectTransactionsAccount("all", { uncategorizedOnly: true }),
                })
            );
        }
        if (summary.transfer_suggestions_count > 0) {
            stack.appendChild(
                summaryNotice(
                    summary.transfer_suggestions_count === 1
                        ? window.t("1 virement probable à confirmer")
                        : window.t("{transfer_suggestions_count} virements probables à confirmer", { transfer_suggestions_count: summary.transfer_suggestions_count }),
                    { label: window.t("Voir ces virements"), onClick: () => window.openProbableTransfers() }
                )
            );
        }
        if (summary.pending_transfers_count > 0) {
            stack.appendChild(
                summaryNotice(
                    summary.pending_transfers_count === 1
                        ? window.t("1 virement en attente de sa contrepartie")
                        : window.t("{pending_transfers_count} virements en attente de leur contrepartie", { pending_transfers_count: summary.pending_transfers_count }),
                    {
                        label: window.t("Voir ces virements"),
                        onClick: () => window.selectTransactionsAccount("all", { pendingOnly: true }),
                    }
                )
            );
        }
        for (const card of summary.positive_cards ?? []) {
            stack.appendChild(positiveCardNotice(card));
        }
        const subscriptions = summary.subscriptions ?? { alerts: [], proposals: 0 };
        const showSubscriptions = { label: window.t("Voir les abonnements"), onClick: () => window.activateTab("tab-abonnements") };
        for (const alert of subscriptions.alerts) {
            stack.appendChild(summaryNotice(window.subscriptionsUi.alertText(alert), showSubscriptions));
        }
        if (subscriptions.proposals > 0) {
            stack.appendChild(
                summaryNotice(
                    window.tn(subscriptions.proposals, "{count} nouveau paiement régulier à examiner", "{count} nouveaux paiements réguliers à examiner"),
                    showSubscriptions
                )
            );
        }
        if (stack.children.length === 0) {
            body.replaceChildren(summaryEl("p", "hint", window.t("Rien à signaler.")));
            return { empty: true };
        }
        body.replaceChildren(stack);
        return {};
    },

    /** 12-month balance line chart. */
    balance_history(body, summary) {
        body.classList.add("card-pad");
        const wrap = summaryEl("div", "chart-wrap");
        const canvas = document.createElement("canvas");
        wrap.appendChild(canvas);
        body.replaceChildren(wrap);
        if (typeof Chart === "undefined") {
            return {};
        }
        const theme = window.ui.chartTheme();
        const chart = new Chart(canvas, {
            type: "line",
            data: {
                labels: summary.balance_history.map((point) => summaryMonthLabel(point.month)),
                datasets: [
                    {
                        label: window.t("Solde"),
                        data: summary.balance_history.map((point) => point.balance),
                        borderColor: theme.accent,
                        backgroundColor: `${theme.accent}1a`,
                        pointBackgroundColor: theme.accent,
                        borderWidth: 2,
                        pointRadius: 0,
                        pointHoverRadius: 4,
                        tension: 0.25,
                        fill: true,
                    },
                ],
            },
            // One series: the card title names it, no legend.
            options: window.ui.chartOptions(theme, { legend: false }),
        });
        return { chart };
    },

    /** Top categories of the month: label, a bar proportional to the largest one, amount. */
    top_categories(body, summary) {
        const largest = Math.max(...summary.top_categories.map((row) => Math.abs(row.total)), 0);
        const rows = summary.top_categories.map((row) => {
            const label = document.createDocumentFragment();
            label.append(row.label);
            const meter = summaryEl("div", "meter");
            const bar = document.createElement("span");
            bar.style.width = `${largest > 0 ? (Math.abs(row.total) / largest) * 100 : 0}%`;
            meter.appendChild(bar);
            label.append(meter);
            return summaryAmountRow(label, row.total, summary.currency);
        });
        summaryTableInto(body, rows, window.t("Aucune dépense catégorisée ce mois-ci."));
        if ((summary.other_currency_totals ?? []).length > 0) {
            body.appendChild(summaryEl("p", "hint", (summary.currency ?? "EUR") === "EUR"
                ? window.t("Comptes en euros seulement.")
                : window.t("Comptes en {currency} seulement.", { currency: summary.currency })));
        }
    },

    /**
     * Balances by account, with the type of each account. An account name opens its
     * transactions; the column headers sort the list (name, type or balance).
     */
    by_account(body, summary) {
        // The block draws itself again on a sort; a body that left the page is left alone.
        const redraw = () => {
            if (body.isConnected) {
                window.summaryBuiltins.by_account(body, summary);
            }
        };
        const rows = summarySortAccounts(summary.by_account, summaryAccountsSort).map((account) => {
            const link = summaryEl("button", "row-link", account.account_name);
            link.type = "button";
            link.title = window.t("Voir les transactions de ce compte");
            link.addEventListener("click", () => window.selectTransactionsAccount(account.account_id));
            const row = summaryAmountRow(link, account.balance, account.currency);
            row.insertBefore(summaryEl("td", "muted summary-type", summaryAccountTypeLabel(account)), row.lastChild);
            return row;
        });
        summaryTableInto(body, rows, window.t("Aucun compte. Ajoutez-en un dans Comptes."), summaryAccountsHead(redraw));
        summaryRestoreAccountsSort(redraw);
    },

    /** Balances by person. */
    by_person(body, summary) {
        const rows = summary.by_person.map((row) => summaryAmountRow(row.person_name === "(sans personne)" ? window.t("(sans personne)") : row.person_name, row.total_balance, row.currency));
        summaryTableInto(body, rows, window.t("Aucune personne."));
    },
};

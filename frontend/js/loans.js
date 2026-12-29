/**
 * Credits tab (beta): the list of loans, the sheet of one loan (terms, progress, checks,
 * amortization schedule) and the windows to create or change a loan, search and link its bank debits
 * (before and since the start of its tracking),
 * recalibrate it on the bank's figure and import the bank's schedule.
 *
 * Amounts, rates and share stay text from the input to the server, as in placements.js: a
 * float would turn 3,445 % or 312,64 into an approximation. Numbers are only used to show.
 * Every write changes operations (generated interest, transfers), so it tells the other tabs.
 */
(function () {
    const KIND_LABELS = { immobilier: window.t("Immobilier"), consommation: window.t("Consommation"), vehicule: window.t("Véhicule"), autre: window.t("Autre") };
    /** Pause before asking the server for the computed installment while the user types. */
    const INSTALLMENT_DELAY_MS = 300;

    const state = { loanId: null, seq: 0 };

    /** Today as YYYY-MM-DD in local time (toISOString would give yesterday around midnight). */
    function today() {
        const now = new Date();
        return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
    }

    /**
     * Build an element. Properties are set on the node, except class, data-* and aria-* attributes
     * and on* listeners. Text always goes through text nodes: names come from the user.
     * @param {string} tag
     * @param {object} [props]
     * @param {...(Node|string|null|false)} children
     * @returns {HTMLElement}
     */
    function h(tag, props = {}, ...children) {
        const node = document.createElement(tag);
        for (const [key, value] of Object.entries(props)) {
            if (key === "class") node.className = value;
            else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
            else if (key.includes("-") || key === "for" || key === "role") node.setAttribute(key, value);
            else node[key] = value;
        }
        node.append(...children.filter((child) => child !== null && child !== false && child !== undefined));
        return node;
    }

    /**
     * Plain decimal text of a number typed the French way: "1 234,50" gives "1234.5".
     * @param {string|number|null|undefined} text
     * @returns {string|null} null when it is not a non-negative number with at most 10 decimals
     */
    function decimalText(text) {
        const cleaned = String(text ?? "").replace(/\s/g, "").replace(",", ".");
        if (!/^(\d{1,12}(\.\d{0,10})?|\.\d{1,10})$/.test(cleaned)) return null;
        const [whole, fraction = ""] = cleaned.split(".");
        const digits = fraction.replace(/0+$/, "");
        return `${whole.replace(/^0+(?=\d)/, "") || "0"}${digits ? `.${digits}` : ""}`;
    }

    /**
     * Move the decimal point of a plain decimal text, without a float: the share is typed in
     * percent (50) and stored as a fraction (0.5). shiftDecimal("50", -2) gives "0.5".
     * @param {string} text plain decimal text (see decimalText)
     * @param {number} places positive to the right, negative to the left
     * @returns {string|null}
     */
    function shiftDecimal(text, places) {
        const [whole, fraction = ""] = String(text).split(".");
        let digits = whole + fraction;
        let point = whole.length + places;
        if (point <= 0) {
            digits = "0".repeat(1 - point) + digits;
            point = 1;
        }
        digits = digits.padEnd(point, "0");
        return decimalText(`${digits.slice(0, point)}.${digits.slice(point)}`);
    }

    /** A number of the server as typed text: "3.445" gives "3,445" ("" when there is none). */
    function frenchText(value) {
        if (value === null || value === undefined) return "";
        return (decimalText(value) ?? String(value)).replace(".", window.i18n.decimalMark);
    }

    /** The same with at least two decimals, for amounts put back in a field. */
    function amountText(value) {
        const text = frenchText(value);
        if (!text) return "";
        const [whole, fraction = ""] = text.split(",");
        return `${whole},${fraction.padEnd(2, "0")}`;
    }

    /**
     * An amount of the server (decimal text or number) formatted like every amount of the app.
     * @param {string|number} value
     * @returns {string}
     */
    function money(value) {
        return window.ui.money(Number(value));
    }

    /** An amount inside a sentence, blurred in discreet mode like every other amount. */
    function amount(value) {
        return h("span", { class: "amount" }, money(value));
    }

    /** A fraction of the server as a percentage: "0.4823" gives "48 %" (or "48,2 %" with one digit). */
    function percent(fraction, digits = 0) {
        return `${(Number(fraction) * 100).toFixed(digits).replace(".", window.i18n.decimalMark)} %`;
    }

    /** The share (0.5) as typed in the form (50). */
    function sharePercentText(share) {
        return frenchText(shiftDecimal(decimalText(share) ?? "1", 2));
    }

    /** "2028-10-07" gives "10/2028", for the end of a loan. */
    function monthYear(iso) {
        return iso ? `${iso.slice(5, 7)}/${iso.slice(0, 4)}` : "";
    }

    /**
     * A button of the tab, with an optional icon before its label.
     * @param {string} label
     * @param {function(Event): void} onclick
     * @param {{class?: string, icon?: string}} [options] icon: an id of icons.svg
     * @returns {HTMLButtonElement}
     */
    function button(label, onclick, options = {}) {
        const node = h("button", { type: "button", class: options.class ?? "", onclick });
        if (options.icon) node.append(window.ui.icon(options.icon));
        node.append(label);
        return node;
    }

    /**
     * A table cell holding an amount (td.amount, blurred in discreet mode).
     * @param {string|number} value
     * @returns {HTMLTableCellElement}
     */
    function amountCell(value) {
        return h("td", { class: "amount" }, money(value));
    }

    /**
     * A scrollable table.
     * @param {Array<[string, string?, string?]>} headers label, optional class and optional sort
     *     type of each column ("text", "number" or "date", see sortable.js)
     * @param {HTMLTableRowElement[]} rows
     * @param {string} caption accessible name of the table
     * @param {{sortable?: boolean}} [options] sortable: headers sort the rows on a click. The
     *     table is built after the page has loaded, so sortable.js is called here rather than
     *     picking it up from data-sortable at DOMContentLoaded.
     * @returns {HTMLDivElement}
     */
    function table(headers, rows, caption, options = {}) {
        const head = h("tr", {}, ...headers.map(([label, cls, sortType]) =>
            h("th", { class: cls ?? "", scope: "col", ...(sortType ? { "data-sort-type": sortType } : {}) }, label)));
        const node = h("table", { "aria-label": caption }, h("thead", {}, head), h("tbody", {}, ...rows));
        if (options.sortable) {
            node.setAttribute("data-sortable", "");
            window.sortableTable(node);
        }
        return h("div", { class: "table-scroll" }, node);
    }

    /**
     * The repaid share of the capital as a bar.
     * @param {string|number} fraction paid_ratio of the server, from 0 to 1
     * @param {string} [extraClass] class added to the bar (credits-progress-mini in the list)
     * @returns {HTMLDivElement}
     */
    function progressBar(fraction, extraClass = "") {
        const ratio = Math.min(1, Math.max(0, Number(fraction) || 0));
        const fill = h("div", { class: "credits-progress-fill" });
        fill.style.width = `${(ratio * 100).toFixed(2)}%`;
        return h("div", { class: `credits-progress-bar ${extraClass}`.trim(), role: "progressbar",
            "aria-label": window.t("Capital remboursé"), "aria-valuemin": "0", "aria-valuemax": "100",
            "aria-valuenow": String(Math.round(ratio * 100)) }, fill);
    }

    /**
     * A small status label (Payée, Manquante, Écart...).
     * @param {string} text
     * @param {string} [kind] "ok", "warn", "err" or "" for the neutral one
     * @returns {HTMLSpanElement}
     */
    function pill(text, kind = "") {
        return h("span", { class: `pill ${kind}`.trim() }, text);
    }

    /** The container of the tab's content (list or sheet), null outside the main page. */
    function box() {
        return document.getElementById("credits-body");
    }

    /**
     * Show a failed call as an error toast (its message is already in French).
     * @param {Error} error
     */
    function showError(error) {
        window.showToast(error.message, true);
    }

    /** Operations changed (generated interest, transfers): the other tabs reload what they show. */
    function changed() {
        document.dispatchEvent(new CustomEvent("transactions:changed"));
    }

    /** Redraw the list or the sheet of a loan. A late answer of an older call is dropped. */
    async function render() {
        const seq = ++state.seq;
        const target = box();
        target.setAttribute("aria-busy", "true");
        try {
            const content = state.loanId === null ? await buildList() : await buildSheet();
            if (seq !== state.seq) return;
            target.replaceChildren(...content);
        } catch (error) {
            if (seq !== state.seq) return;
            if (error.status === 404 && state.loanId !== null) {
                state.loanId = null;
                await render();
                return;
            }
            target.replaceChildren();
            window.ui.loadError(target, window.t("Impossible de charger les crédits."), error, render);
        } finally {
            if (seq === state.seq) target.removeAttribute("aria-busy");
        }
    }

    /**
     * Set the heading of the tab and its buttons.
     * @param {string} title
     * @param {Array<Node|null|false>} actions falsy entries are skipped
     */
    function setHeading(title, actions) {
        document.getElementById("credits-title").textContent = title;
        document.getElementById("credits-actions").replaceChildren(...actions.filter(Boolean));
    }

    /**
     * Show the sheet of one loan.
     * @param {number} loanId
     */
    function openLoan(loanId) {
        state.loanId = loanId;
        render();
    }

    // ---- List of the loans ----

    /**
     * Content of the list of the loans (or of the empty state), with its heading.
     * @returns {Promise<Node[]>}
     */
    async function buildList() {
        const loans = await window.api.listLoans();
        setHeading(window.t("Crédits"), [button(window.t("Nouveau crédit"),
            (event) => window.ui.busy(event.currentTarget, () => openLoanForm(null)), { class: "primary", icon: "plus" })]);
        if (loans.length === 0) {
            return [h("div", { class: "card" }, h("p", { class: "empty" },
                h("strong", {}, window.t("Aucun crédit.")),
                window.t("Cliquez sur « Nouveau crédit » et saisissez les chiffres de votre contrat : NovaCompte crée le compte Crédit et son tableau d'amortissement.")))];
        }
        // data-sort-value gives each column its raw value, so the sort does not depend on the
        // French display (or on the blur of discreet mode). Interest sorts on what is still due.
        const rows = loans.map((loan) => h("tr", {},
            h("td", { "data-sort-value": loan.name }, button(loan.name, () => openLoan(loan.loan_id), { class: "account-name-link" })),
            h("td", { class: "amount", "data-sort-value": String(loan.remaining) }, money(loan.remaining)),
            h("td", { class: "num", "data-sort-value": String(loan.share) }, percent(loan.share)),
            h("td", { class: "num", "data-sort-value": String(loan.paid_ratio) },
                h("div", { class: "credits-paid" }, progressBar(loan.paid_ratio, "credits-progress-mini"),
                    h("span", {}, percent(loan.paid_ratio)))),
            h("td", { class: "amount", "data-sort-value": String(loan.interest_remaining) },
                `${money(loan.interest_paid)} / ${money(loan.interest_remaining)}`),
            h("td", { "data-sort-value": loan.end_date ?? "" }, monthYear(loan.end_date)),
            h("td", { class: "num", "data-sort-value": String(loan.checks.length) },
                loan.checks.length ? pill(String(loan.checks.length), "warn") : "")));
        return [h("div", { class: "card flush" }, table(
            [[window.t("Crédit")], [window.t("Reste dû"), "amount", "number"], [window.t("Part"), "num", "number"], [window.t("Remboursé"), "num", "number"],
                [window.t("Intérêts payés / restants"), "amount", "number"], [window.t("Fin"), "", "date"], [window.t("Contrôles"), "num", "number"]],
            rows, window.t("Crédits"), { sortable: true }))];
    }

    // ---- Sheet of one loan ----

    /**
     * Content of the sheet of the loan in ``state.loanId``: closing notice, progress, checks,
     * actions, terms and schedule. The accounts are read too, for the paying account's name and
     * the credit account's closing state.
     * @returns {Promise<Node[]>}
     */
    async function buildSheet() {
        const [detail, accounts] = await Promise.all([window.api.getLoan(state.loanId), window.api.listAccounts()]);
        const { loan, status } = detail;
        const account = accounts.find((item) => item.id === loan.account_id) ?? null;
        setHeading(status.name, [
            button(window.t("Tous les crédits"), () => { state.loanId = null; render(); }, { icon: "chevron-left" }),
            button(window.t("Modifier"), () => openLoanForm(detail, accounts), { icon: "pencil" }),
            button(window.t("Supprimer"), () => removeLoan(loan, status.name), { class: "danger", icon: "trash-2" }),
        ]);
        const content = [];
        if (Number(status.remaining) === 0 && account && !account.is_closed) content.push(closeNotice(account));
        content.push(progressCard(status), checksCard(loan, status));
        const unfound = unfoundNotice(status, detail.installments);
        if (unfound) content.push(unfound);
        content.push(h("div", { class: "credits-toolbar" },
            account?.is_closed ? null : button(window.t("Rechercher les prélèvements"),
                (event) => window.ui.busy(event.currentTarget, () => openPayments(loan, status.name)), { class: "primary", icon: "search" }),
            button(window.t("Recaler"), () => openRecalibrate(loan, status.name), { icon: "scale" }),
            button(window.t("Reprendre le tableau de la banque"), () => openSchedule(loan, status.name), { icon: "table-2" })));
        content.push(termsCard(loan, status, account, accounts), scheduleCard(detail));
        return content;
    }

    /** Offer to close the credit account of a loan fully repaid (an ordinary account closing). */
    function closeNotice(account) {
        const { id, ...fields } = account;
        return h("div", { class: "notice ok" }, window.ui.icon("circle-check"),
            h("p", { class: "notice-text" }, window.t("Ce crédit est remboursé : le capital restant dû est nul. Clôturez son compte pour qu'il quitte le présent (il reste dans l'historique).")),
            button(window.t("Clôturer le compte"), async (event) => {
                await window.ui.busy(event.currentTarget, async () => {
                    try {
                        await window.api.updateAccount(id, { ...fields, is_closed: true });
                        window.showToast(window.t("Compte clôturé"));
                        await render();
                    } catch (error) {
                        showError(error);
                    }
                });
            }, { class: "small" }));
    }

    /**
     * One figure of the progress card.
     * @param {string} label
     * @param {string|number} value an amount
     * @param {boolean} [main] the larger, first tile
     * @returns {HTMLDivElement}
     */
    function tile(label, value, main = false) {
        return h("div", { class: main ? "tile tile-main" : "tile" },
            h("span", { class: "tile-label" }, label), h("span", { class: "tile-value" }, money(value)));
    }

    /**
     * Progress card: remaining capital, user's share, interest, total cost, the repaid share as
     * a bar, the last and the next installment.
     * @param {object} status the status of GET /loans/{id}
     * @returns {HTMLDivElement}
     */
    function progressCard(status) {
        const next = status.next_installment;
        return h("div", { class: "card credits-progress" },
            h("div", { class: "credits-tiles" },
                tile(window.t("Reste dû"), status.remaining, true),
                Number(status.share) !== 1 ? tile(window.t("Votre part ({share})", { share: percent(status.share) }), status.remaining_share) : null,
                tile(window.t("Intérêts payés"), status.interest_paid),
                tile(window.t("Intérêts restants"), status.interest_remaining),
                tile(window.t("Coût total"), status.total_cost)),
            progressBar(status.paid_ratio),
            h("p", { class: "hint" }, window.t("Remboursé : {paid_ratio} du capital.", { paid_ratio: percent(status.paid_ratio, 1) }),
                status.end_date ? ` ${window.t("Dernière échéance : {date}.", { date: window.ui.date(status.end_date) })}` : "",
                ...(next ? [" ", ...window.i18n.nodes(window.t("Prochaine échéance : n° {number} le {date}, {amount}."), {
                    number: String(next.number), date: window.ui.date(next.due_date), amount: amount(next.amount),
                })] : [])));
    }

    /** One line of the checks: what is wrong, with "Délier" on a payment that is there but off. */
    function checkItem(loan, check) {
        const head = `${window.t("Échéance {number} du {date} :", { number: check.installment_number, date: window.ui.date(check.due_date) })} `;
        const values = { number: String(check.installment_number), actual: amount(check.actual ?? 0), expected: amount(check.expected ?? 0) };
        const parts = {
            missing: [pill(window.t("Manquant"), "err"), head, ...window.i18n.nodes(window.t("aucun prélèvement rattaché (attendu {expected})."), values)],
            amount: [pill(window.t("Montant"), "warn"), head, ...window.i18n.nodes(
                window.t("prélèvement de {actual} au lieu de {expected} (écart {gap})."),
                { ...values, gap: amount(Number(check.actual) - Number(check.expected)) })],
            date: [pill(window.t("Date"), "warn"), head, window.t("prélèvement du {actual}, à plus de 7 jours de l'échéance.", { actual: window.ui.date(check.actual) })],
            balance: [pill(window.t("Solde"), "warn"), ...window.i18n.nodes(
                window.t("Après l'échéance {number}, le solde du compte Crédit ({actual}) diffère du capital restant dû du tableau ({expected}). Recalez sur le chiffre de votre banque."), values)],
        }[check.kind] ?? [pill(check.kind, "warn"), head];
        const unlink = check.transaction_id ? button(window.t("Délier"), async () => {
            const confirmed = await window.ui.confirm({
                title: window.t("Délier ce prélèvement ?"),
                message: window.t("Le prélèvement redevient une opération ordinaire, avec la catégorie qu'il avait avant d'être rattaché, et son échéance redevient manquante."),
                confirmLabel: window.t("Délier"),
            });
            if (!confirmed) return;
            try {
                await window.api.unlinkLoanPayment(loan.id, check.transaction_id);
                window.showToast(window.t("Prélèvement délié"));
                changed();
            } catch (error) {
                showError(error);
            }
            await render();
        }, { class: "small", icon: "undo-2" }) : null;
        return h("li", {}, ...parts, unlink);
    }

    /**
     * The checks of a loan: a green notice when there is none, else the list (folded when long).
     * @param {object} loan
     * @param {object} status
     * @returns {HTMLElement}
     */
    function checksCard(loan, status) {
        const checks = status.checks;
        if (checks.length === 0) {
            return h("div", { class: "notice ok" }, window.ui.icon("circle-check"),
                h("p", { class: "notice-text" }, status.unfound.length || status.elsewhere.length
                    ? window.t("Contrôles : aucun écart. Le solde suit le tableau.")
                    : window.t("Contrôles : aucun écart. Chaque échéance échue a son prélèvement et le solde suit le tableau.")));
        }
        // A long list (loan followed from the origin, nothing linked yet) starts folded.
        return h("details", { class: "card", open: checks.length <= 6 },
            h("summary", {}, window.tn(checks.length, "Contrôles : {count} écart", "Contrôles : {count} écarts")),
            h("ul", { class: "credits-checks" }, ...checks.map((check) => checkItem(loan, check))));
    }

    /** "octobre 2021" for an ISO date. */
    function monthOf(iso) {
        return new Intl.DateTimeFormat(window.i18n.locale, { month: "long", year: "numeric" }).format(new Date(`${iso}T00:00:00`));
    }

    /** "octobre 2021, novembre 2021 et 4 de plus": the months of installments, six at most. */
    function monthsText(rows) {
        const months = rows.slice(0, 6).map((row) => monthOf(row.due_date)).join(", ");
        return rows.length > 6 ? window.t("{months} et {count} de plus", { months, count: rows.length - 6 }) : months;
    }

    /**
     * Reminder of the installments whose statement is missing: the balance is right, but their
     * payment still has to be found. Null when there is none.
     * @param {object} status
     * @param {object[]} installments
     * @returns {HTMLElement|null}
     */
    function unfoundNotice(status, installments) {
        const rows = installments.filter((row) => status.unfound.includes(row.number));
        if (rows.length === 0) return null;
        return h("div", { class: "notice warn" }, window.ui.icon("search"), h("p", { class: "notice-text" },
            `${window.tn(rows.length, "{count} échéance a un relevé manquant", "{count} échéances ont un relevé manquant")} : ${monthsText(rows)}. ${window.t("Importez le relevé de votre banque, puis cliquez sur « Rechercher les prélèvements » : le vrai prélèvement sera proposé.")}`));
    }

    /**
     * The terms of a loan. The duration is the contract's (a recalibration never changes it, the
     * real end is in the progress card), and the last recalibration is shown when there is one.
     * The gap between the typed and the computed installment is explained on a computed schedule.
     * @param {object} loan
     * @param {object} status
     * @param {object|null} account the credit account
     * @param {object[]} accounts every account, for the paying account's name
     * @returns {HTMLDivElement}
     */
    function termsCard(loan, status, account, accounts) {
        const payer = accounts.find((item) => item.id === loan.paying_account_id);
        const line = (label, ...value) => h("div", {}, h("dt", {}, label), h("dd", {}, ...value));
        const gap = Number(status.installment_gap);
        return h("div", { class: "card" },
            h("dl", { class: "credits-terms" },
                line(window.t("Type"), KIND_LABELS[loan.kind] ?? loan.kind),
                line(window.t("Établissement"), account?.institution || window.t("non renseigné")),
                line(window.t("Compte de prélèvement"), payer ? payer.name : window.t("non renseigné")),
                line(window.t("Capital emprunté"), amount(loan.principal)),
                line(window.t("Taux nominal"), `${frenchText(loan.nominal_rate)} %`),
                loan.apr !== null ? line(window.t("TAEG"), `${frenchText(loan.apr)} %`) : null,
                line(window.t("Première échéance"), window.ui.date(loan.first_due_date)),
                line(window.t("Durée du contrat"), window.t("{count} mois", { count: loan.term_months })),
                line(window.t("Mensualité hors assurance"), amount(loan.installment)),
                line(window.t("Assurance par mois"), amount(loan.insurance_monthly)),
                line(window.t("Quotité"), `${sharePercentText(loan.share)} %`),
                line(window.t("Point de départ"), loan.start_date
                    ? h("span", {}, ...window.i18n.nodes(window.t("en cours de route, le {date} ({amount} restant dû)"), { date: window.ui.date(loan.start_date), amount: amount(loan.start_balance) }))
                    : window.t("depuis l'origine")),
                line(window.t("Tableau"), loan.schedule_source === "banque" ? window.t("repris de la banque") : window.t("calculé")),
                loan.recalibrated_on
                    ? line(window.t("Dernier recalage"), h("span", {}, ...window.i18n.nodes(window.t("le {date}, sur {amount} restant dû"), { date: window.ui.date(loan.recalibrated_on), amount: amount(loan.recalibrated_capital) })))
                    : null,
                line(window.t("Suivi à part"), account?.tracked_separately ? window.t("oui") : window.t("non")),
                loan.notes ? line(window.t("Notes"), loan.notes) : null),
            gap !== 0 && loan.schedule_source === "calcul"
                ? h("p", { class: "hint" }, ...window.i18n.nodes(
                    window.t("La mensualité saisie diffère de la mensualité calculée de {amount} : un arrondi de la banque, le plus souvent. Le tableau garde la mensualité saisie."), { amount: amount(gap) }))
                : null);
    }

    /**
     * The amortization schedule, each past installment marked paid, missing or off from the
     * checks, the next one highlighted.
     * @param {object} detail GET /loans/{id} answer
     * @returns {HTMLDivElement}
     */
    function scheduleCard(detail) {
        const { loan, status, installments } = detail;
        const problems = new Map();
        for (const check of status.checks) {
            if (check.kind !== "balance") problems.set(check.installment_number, [...(problems.get(check.installment_number) ?? []), check.kind]);
        }
        const day = today();
        const next = status.next_installment?.number ?? null;
        const rows = installments.map((row) => {
            let mark = "";
            let rowClass = "";
            if (loan.start_date && row.due_date <= loan.start_date) {
                mark = window.t("avant le suivi");
                rowClass = "credits-before";
            } else if (row.due_date <= day) {
                const kinds = problems.get(row.number) ?? [];
                mark = kinds.includes("missing") ? pill(window.t("Manquante"), "err") : kinds.length ? pill(window.t("Écart"), "warn")
                    : status.unfound.includes(row.number) ? pill(window.t("Relevé manquant"), "warn")
                        : status.elsewhere.includes(row.number) ? pill(window.t("Payée ailleurs")) : pill(window.t("Payée"), "ok");
            } else if (row.number === next) {
                mark = pill(window.t("Prochaine"));
                rowClass = "credits-next";
            }
            return h("tr", { class: rowClass },
                h("td", { class: "num" }, String(row.number)), h("td", {}, window.ui.date(row.due_date)),
                amountCell(row.payment), amountCell(row.principal), amountCell(row.interest), amountCell(row.insurance),
                amountCell(row.remaining), h("td", {}, mark));
        });
        return h("div", { class: "card flush" },
            h("p", { class: "hint card-pad" }, window.t("Pour chaque échéance échue, NovaCompte écrit les intérêts et l'assurance dans le compte Crédit, d'après ce tableau."), " ",
                window.t("Les modifier à la main ne sert à rien : ils sont réécrits depuis le tableau.")),
            table([["N°", "num"], [window.t("Échéance")], [window.t("Mensualité"), "amount"], [window.t("Capital"), "amount"], [window.t("Intérêts"), "amount"], [window.t("Assurance"), "amount"], [window.t("Reste dû"), "amount"], [window.t("État")]],
                rows, window.t("Tableau d'amortissement")));
    }

    /**
     * Delete a loan after confirmation, then go back to the list.
     * @param {object} loan
     * @param {string} name shown in the confirmation
     */
    async function removeLoan(loan, name) {
        const confirmed = await window.ui.confirm({
            title: window.t("Supprimer ce crédit ?"),
            message: window.t("Le crédit « {name} », son compte Crédit, son tableau et les intérêts et assurances écrits par NovaCompte seront supprimés. Les prélèvements rattachés redeviennent des opérations ordinaires, sans catégorie.", { name }),
            confirmLabel: window.t("Supprimer"),
            danger: true,
        });
        if (!confirmed) return;
        try {
            await window.api.deleteLoan(loan.id);
            window.showToast(window.t("Crédit supprimé"));
            changed();
            state.loanId = null;
        } catch (error) {
            showError(error);
        }
        await render();
    }

    // ---- Windows ----

    /**
     * Show one of the windows of the tab.
     * @param {string} dialogId credit-dialog, credit-schedule-dialog, credit-payments-dialog or credit-recalibrate-dialog
     * @param {{title: string, intro?: Node[], fields?: Node[], extra?: Node, submitLabel?: string,
     *     onSubmit: function(): Promise<void|false>}} options onSubmit throws to keep the window open with its
     *     message, or returns false to keep it open without one (the user went back)
     */
    function openWindow(dialogId, options) {
        const dialog = document.getElementById(dialogId);
        const error = h("div", { class: "notice err", role: "alert", hidden: true });
        const form = h("form", {
            onsubmit: async (event) => {
                event.preventDefault();
                await window.ui.busy(form.querySelector("button[type=submit]"), async () => {
                    try {
                        error.hidden = true;
                        if (await options.onSubmit() === false) return;
                        dialog.close();
                        changed();
                        await render();
                    } catch (failure) {
                        error.textContent = failure.message;
                        error.hidden = false;
                    }
                });
            },
        },
        h("h2", { id: `${dialogId}-title` }, options.title),
        ...(options.intro ?? []),
        options.fields ? h("div", { class: "form-grid" }, ...options.fields.filter(Boolean)) : null,
        options.extra ?? null, error,
        h("div", { class: "dialog-actions" },
            button(window.t("Annuler"), () => dialog.close()),
            h("button", { type: "submit", class: "primary" }, options.submitLabel ?? window.t("Enregistrer"))));
        dialog.replaceChildren(form);
        if (dialog.open) dialog.close();
        dialog.showModal();
    }

    let fieldSeq = 0;

    /**
     * A labelled field of a window; gives the input an id when it has none, for the label.
     * @param {string} label
     * @param {HTMLElement} input
     * @param {boolean} [wide] spans two columns
     * @returns {HTMLDivElement}
     */
    function field(label, input, wide = false) {
        input.id = input.id || `credits-field-${++fieldSeq}`;
        return h("div", { class: wide ? "field span-2" : "field" }, h("label", { for: input.id }, label), input);
    }

    /**
     * A text input for a decimal number (text, not type=number: the French comma must be kept
     * and the value must reach the server as text).
     * @param {string} [value]
     * @param {boolean} [required]
     * @returns {HTMLInputElement}
     */
    function numberInput(value = "", required = true) {
        return h("input", { type: "text", inputMode: "decimal", value, required, autocomplete: "off" });
    }

    /** Text of a number input, or an error naming the field. Empty gives fallback when there is one. */
    function readNumber(input, label, fallback) {
        if (input.value.trim() === "" && fallback !== undefined) return fallback;
        const text = decimalText(input.value);
        if (text === null) {
            input.focus();
            throw new Error(window.t("{label} : écrivez un nombre positif, par exemple 12,50.", { label }));
        }
        return text;
    }

    /**
     * Window to create a loan (detail null) or change one. The installment is filled with the
     * computed one while the user has not typed one, and a gap with the typed one is shown: the
     * bank's figure, rounded its own way, is the one to keep. A loan that follows the bank's
     * table only changes its descriptive fields, so its terms are shown but locked.
     * @param {object|null} detail GET /loans/{id} answer
     * @param {object[]} [known] accounts already loaded by the sheet
     */
    async function openLoanForm(detail, known) {
        let accounts;
        try {
            accounts = known ?? await window.api.listAccounts();
        } catch (error) {
            showError(error);
            return;
        }
        const loan = detail?.loan ?? null;
        const account = loan ? accounts.find((item) => item.id === loan.account_id) : null;
        const bank = loan?.schedule_source === "banque";
        const payers = accounts.filter((item) => item.type !== "credit" && (!item.is_closed || item.id === loan?.paying_account_id));
        const name = h("input", { type: "text", required: true, maxLength: 100, value: detail?.status.name ?? "" });
        const institution = h("input", { type: "text", maxLength: 100, value: account?.institution ?? "" });
        const paying = h("select", {}, h("option", { value: "" }, window.t("(non renseigné)")),
            ...payers.map((item) => h("option", { value: String(item.id), selected: item.id === loan?.paying_account_id }, item.name)));
        const kind = h("select", {}, ...Object.entries(KIND_LABELS).map(([key, label]) => h("option", { value: key, selected: key === (loan?.kind ?? "immobilier") }, label)));
        const principal = numberInput(loan ? amountText(loan.principal) : "");
        const rate = numberInput(frenchText(loan?.nominal_rate));
        const apr = numberInput(frenchText(loan?.apr), false);
        const firstDue = h("input", { type: "date", required: true, value: loan?.first_due_date ?? "" });
        const term = h("input", { type: "number", min: "1", step: "1", required: true, value: loan ? String(loan.term_months) : "" });
        const installment = numberInput(loan ? amountText(loan.installment) : "", false);
        const insurance = numberInput(loan ? amountText(loan.insurance_monthly) : "", false);
        const share = numberInput(loan ? sharePercentText(loan.share) : "100");
        const start = h("select", {}, h("option", { value: "origin" }, window.t("Depuis l'origine")),
            h("option", { value: "midway", selected: Boolean(loan?.start_date) }, window.t("En cours de route")));
        const startDate = h("input", { type: "date", value: loan?.start_date ?? "" });
        const startBalance = numberInput(loan?.start_balance ? amountText(loan.start_balance) : "", false);
        const tracked = h("input", { type: "checkbox", checked: Boolean(account?.tracked_separately) });
        const notes = h("input", { type: "text", maxLength: 500, value: loan?.notes ?? "" });
        const computedHint = h("p", { class: "hint", "aria-live": "polite" });
        const startFields = [field(window.t("Date de départ"), startDate), field(window.t("Capital restant dû à cette date"), startBalance)];
        const syncStart = () => startFields.forEach((node) => { node.hidden = start.value !== "midway"; });
        start.addEventListener("change", syncStart);
        syncStart();
        for (const input of [principal, rate, firstDue, term, installment, insurance, start, startDate, startBalance]) input.disabled = bank;

        // New loan: separate tracking follows the paying account until the box is ticked by hand.
        let trackedTouched = Boolean(loan);
        tracked.addEventListener("change", () => { trackedTouched = true; });
        paying.addEventListener("change", () => {
            const payer = accounts.find((item) => String(item.id) === paying.value);
            if (!trackedTouched) tracked.checked = Boolean(payer?.tracked_separately);
        });

        let computed = null;
        let typedByUser = Boolean(loan);
        let lookup = 0;
        let timer = null;
        const showGap = () => {
            computedHint.replaceChildren();
            if (computed === null) return;
            computedHint.append(...window.i18n.nodes(window.t("Mensualité calculée : {amount}."), { amount: amount(computed) }));
            const typed = decimalText(installment.value);
            if (typed !== null && typed !== decimalText(computed)) {
                computedHint.append(" ", ...window.i18n.nodes(
                    window.t("Écart avec la mensualité saisie : {amount}. Gardez le chiffre de votre contrat."), { amount: amount(Number(typed) - Number(computed)) }));
            }
        };
        const refreshInstallment = async () => {
            const capital = decimalText(principal.value);
            const yearly = decimalText(rate.value);
            const months = Number.parseInt(term.value, 10);
            const seq = ++lookup;
            if (capital === null || Number(capital) <= 0 || yearly === null || !(months >= 1)) {
                computed = null;
                showGap();
                return;
            }
            try {
                const answer = await window.api.getLoanInstallment(capital, yearly, months);
                if (seq !== lookup) return;
                computed = answer.installment;
                if (!typedByUser || installment.value.trim() === "") installment.value = amountText(computed);
            } catch (error) {
                if (seq !== lookup) return;
                computed = null;
            }
            showGap();
        };
        installment.addEventListener("input", () => { typedByUser = installment.value.trim() !== ""; showGap(); });
        for (const input of [principal, rate, term]) {
            input.addEventListener("input", () => {
                if (loan && !bank) typedByUser = false;  // new terms: the stored installment no longer holds
                clearTimeout(timer);
                timer = setTimeout(refreshInstallment, INSTALLMENT_DELAY_MS);
            });
        }
        if (!bank) refreshInstallment();

        openWindow("credit-dialog", {
            title: loan ? window.t("Modifier : {name}", { name: detail.status.name }) : window.t("Nouveau crédit"),
            intro: bank ? [h("p", { class: "hint" }, window.t("Ce crédit suit le tableau de la banque : ses conditions se changent en reprenant le nouveau tableau."))] : [],
            fields: [
                field(window.t("Nom"), name), field(window.t("Établissement"), institution), field(window.t("Compte de prélèvement"), paying), field(window.t("Type"), kind),
                field(window.t("Capital emprunté"), principal), field(window.t("Taux nominal annuel (%)"), rate), field(window.t("TAEG (%, facultatif)"), apr),
                field(window.t("Première échéance"), firstDue), field(window.t("Nombre d'échéances"), term),
                field(window.t("Mensualité hors assurance"), installment), field(window.t("Assurance par mois"), insurance), field(window.t("Quotité (%)"), share),
                field(window.t("Point de départ"), start), ...startFields,
                h("div", { class: "field field-check" }, h("label", {}, tracked, ` ${window.t("Suivi à part")}`)),
                field(window.t("Notes"), notes, true),
            ],
            extra: computedHint,
            submitLabel: loan ? window.t("Enregistrer") : window.t("Créer le crédit"),
            onSubmit: async () => {
                const months = term.value.trim();
                if (!/^\d+$/.test(months) || Number(months) < 1) throw new Error(window.t("Nombre d'échéances : un nombre entier, par exemple 48."));
                const midway = start.value === "midway";
                if (midway && !startDate.value) throw new Error(window.t("Point de départ : indiquez la date du capital restant dû."));
                const body = {
                    name: name.value.trim(),
                    institution: institution.value.trim() || null,
                    paying_account_id: paying.value ? Number(paying.value) : null,
                    kind: kind.value,
                    principal: readNumber(principal, window.t("Capital emprunté")),
                    nominal_rate: readNumber(rate, window.t("Taux nominal")),
                    apr: readNumber(apr, window.t("TAEG"), null),
                    first_due_date: firstDue.value,
                    term_months: Number(months),
                    installment: readNumber(installment, window.t("Mensualité"), null),
                    insurance_monthly: readNumber(insurance, window.t("Assurance"), "0"),
                    share: shiftDecimal(readNumber(share, window.t("Quotité")), -2),
                    start_date: midway ? startDate.value : null,
                    start_balance: midway ? readNumber(startBalance, window.t("Capital restant dû")) : null,
                    tracked_separately: tracked.checked,
                    notes: notes.value.trim() || null,
                };
                if (loan) {
                    await window.api.updateLoan(loan.id, body);
                    window.showToast(window.t("Crédit enregistré"));
                } else {
                    const payer = accounts.find((item) => item.id === body.paying_account_id);
                    const created = await window.api.createLoan({ ...body, person_id: payer?.person_id ?? null });
                    state.loanId = created.loan.id;
                    window.showToast(window.t("Crédit créé"));
                }
            },
        });
    }

    /** Words of the reasons why a candidate is doubtful. */
    const REASON_LABELS = { amount: window.t("montant"), date: window.t("date"), payee: window.t("libellé") };

    /**
     * Window "Rechercher les prélèvements" (I-254): every due installment of a loan, before and
     * since the start of its tracking, with the bank debits that could pay it, on every account.
     * One choice per installment: an operation, "Payée ailleurs" (from an account NovaCompte does not
     * know), "Relevé manquant" (nothing proves the payment, it stays to be found) or nothing. A found operation alone in front of its installment is
     * chosen beforehand, a doubtful one never. Only these are folded, under a line that counts the
     * choices live; an installment waiting for a choice is always in view. The start moves back to the first installment of
     * an unbroken run of choices up to the current start, shown live at the top with the
     * installments that block older choices; validating while older ones wait asks first. Linked installments can be
     * undone one by one. Nothing is written before "Valider" (one backup first, on the server).
     * @param {object} loan
     * @param {string} loanName
     */
    async function openPayments(loan, loanName) {
        let review;
        let accounts;
        try {
            [review, accounts] = await window.activity.track(
                Promise.all([window.api.reviewLoanPayments(loan.id), window.api.listAccounts()]), window.t("Recherche des prélèvements..."));
        } catch (error) {
            showError(error);
            return;
        }
        const items = [...review.past, ...review.current];
        if (items.length === 0) {
            await window.ui.alert({ title: window.t("Rechercher les prélèvements"), message: window.t("Aucune échéance n'est encore échue.") });
            return;
        }
        const dialogId = "credit-payments-dialog";
        const names = new Map(accounts.map((item) => [item.id, item.name]));
        const byNumber = new Map(items.map((item) => [item.installment_number, item]));
        const choices = new Map(); // installment number -> transaction id, "outside" or "unfound"
        const groups = new Map(); // installment number -> element holding its radio buttons
        const startBox = h("div", { class: "credits-start", "aria-live": "polite" });
        const foundCounts = []; // functions updating the line of each folded group of found installments

        /** First tracked installment once the choices are applied: the unbroken run of choices before the start. */
        function firstTracked() {
            if (review.start_number === null) return null;
            let first = review.start_number;
            for (let number = review.start_number - 1; number >= 1; number--) {
                const item = byNumber.get(number);
                if (!item || item.status === "before_history" || !choices.has(number)) break;
                first = number;
            }
            return first;
        }

        /** The chosen installments older than the new start: they wait for a month without choice. */
        function waitingNumbers() {
            const first = firstTracked();
            return first === null ? [] : [...choices.keys()].filter((number) => number < first);
        }

        /** The installments without choice that keep the older ones waiting. */
        function missingMonths() {
            const waiting = waitingNumbers();
            if (waiting.length === 0) return [];
            const oldest = Math.min(...waiting);
            return review.past.filter((item) => item.installment_number > oldest && !choices.has(item.installment_number));
        }

        function refreshStart() {
            if (review.past.length === 0) return;
            const first = firstTracked();
            const waiting = waitingNumbers();
            if (waiting.length === 0) {
                startBox.replaceChildren(h("p", { class: "hint" }, first < review.start_number
                    ? window.t("Le suivi commencera à l'échéance {first} ({due_date}).", { first, due_date: window.ui.date(byNumber.get(first).due_date) })
                    : window.t("Le suivi commence à l'échéance {start_number}. Pour remonter plus loin, donnez un choix aux échéances qui la précèdent.", { start_number: review.start_number })));
                return;
            }
            const gaps = missingMonths();
            const one = gaps.length === 1;
            startBox.replaceChildren(h("div", { class: "notice warn" },
                h("div", {},
                    h("p", {}, h("strong", {}, one
                        ? window.t("Il manque un mois : {months}.", { months: monthsText(gaps) })
                        : window.t("Il manque {count} mois : {months}.", { count: gaps.length, months: monthsText(gaps) }))),
                    h("p", {}, [
                        waiting.length > 1
                            ? window.t("Les {count} échéances plus anciennes sont bien trouvées, mais elles attendent : le suivi avance mois par mois, sans en sauter.", { count: waiting.length })
                            : window.t("L'échéance plus ancienne est bien trouvée, mais elle attend : le suivi avance mois par mois, sans en sauter."),
                        one
                            ? window.t("Si vous n'avez pas le relevé, marquez ce mois « Relevé manquant » : le suivi continue, et il reste à retrouver.")
                            : window.t("Si vous n'avez pas le relevé, marquez ces mois « Relevé manquant » : le suivi continue, et ils restent à retrouver."),
                    ].join(" "))),
                button(one ? window.t("Relevé manquant") : window.t("Les {count} mois : Relevé manquant", { count: gaps.length }), () => {
                    for (const item of gaps) choose(item.installment_number, "unfound");
                }, { class: "small", icon: "list-checks" })));
        }

        /** Record the choice of an installment (a transaction id, "outside", "unfound" or null) and tick its radio button. */
        function choose(number, value) {
            if (value === null) choices.delete(number);
            else choices.set(number, value);
            const group = groups.get(number);
            if (group) {
                for (const input of group.querySelectorAll("input[type=radio]")) input.checked = input.value === String(value ?? "none");
            }
            for (const update of foundCounts) update();
            refreshStart();
        }

        function candidateLine(number, candidate) {
            const input = h("input", { type: "radio", name: `credit-pay-${number}`, value: String(candidate.transaction_id),
                onchange: () => choose(number, candidate.transaction_id) });
            const why = candidate.reasons.length
                ? pill(window.t("douteuse : {reasons}", { reasons: candidate.reasons.map((reason) => REASON_LABELS[reason] ?? reason).join(", ") }), "warn") : null;
            return h("label", { class: "check" }, input,
                h("span", {}, window.ui.date(candidate.date)),
                h("span", {}, h("strong", {}, candidate.payee ?? window.t("sans libellé")),
                    ` (${names.get(candidate.account_id) ?? window.t("compte inconnu")})`,
                    candidate.category_path ? `, ${candidate.category_path}` : "", " ", why),
                amount(candidate.amount));
        }

        /** Whether an installment has one found operation only: chosen beforehand, and folded. */
        function isSure(item) {
            return item.status === "found" && item.candidates.length === 1;
        }

        function installmentBox(item) {
            const number = item.installment_number;
            const group = h("div", { class: "credits-choices" });
            group.append(...item.candidates.map((candidate) => candidateLine(number, candidate)));
            if (item.candidates.length === 0) group.append(h("p", { class: "hint" }, window.t("Aucune opération trouvée.")));
            if (item.postponed_hint) {
                group.append(h("p", { class: "hint" },
                    window.t("Aucun prélèvement ce mois-là. Le relevé n'est pas dans NovaCompte ? Choisissez « Relevé manquant ». Votre banque a repoussé l'échéance (report) ? Reprenez son tableau d'amortissement, puis relancez la recherche."), " ",
                    button(window.t("Reprendre le tableau de la banque"), () => {
                        document.getElementById(dialogId).close();
                        openSchedule(loan, loanName);
                    }, { class: "small", icon: "table-2" })));
            }
            // Already marked "relevé manquant": it stays so unless its payment is chosen.
            const held = item.linked !== null;
            const other = (value, label, title) => h("label", { class: "check", title },
                h("input", { type: "radio", name: `credit-pay-${number}`, value, checked: value === "none",
                    onchange: () => choose(number, value === "none" ? null : value) }), label);
            const others = h("div", { class: "credits-others" },
                held ? null : other("unfound", window.t("Relevé manquant"),
                    window.t("Le relevé de ce mois n'est pas dans NovaCompte : la dette baisse, mais le prélèvement reste à retrouver")),
                other("outside", window.t("Payée ailleurs"), window.t("Vous savez que cette échéance a été payée depuis un compte absent de NovaCompte")),
                other("none", held ? window.t("Garder « Relevé manquant »") : window.t("Ne rien faire"), ""));
            const designate = button(window.t("Désigner une opération"), (event) => window.ui.busy(event.currentTarget, async () => {
                try {
                    const found = await window.activity.track(window.api.searchLoanPayment(loan.id, number), window.t("Recherche des opérations..."));
                    const known = new Set([...box.querySelectorAll("input")].map((input) => input.value));
                    const extra = found.filter((candidate) => !known.has(String(candidate.transaction_id)))
                        .map((candidate) => candidateLine(number, candidate));
                    designate.remove();
                    group.append(...(extra.length
                        ? [h("p", { class: "hint" }, window.t("Opérations de tout montant, à 45 jours de l'échéance au plus :")), ...extra]
                        : [h("p", { class: "hint" }, window.t("Aucune autre opération à 45 jours de l'échéance."))]));
                } catch (error) {
                    showError(error);
                }
            }), { class: "small", icon: "search" });
            others.append(designate);
            const box = h("fieldset", { "aria-label": window.t("Échéance {number} du {due_date}", { number, due_date: window.ui.date(item.due_date) }) },
                h("div", { class: "credits-due" }, h("strong", {}, window.t("Échéance {number}", { number })),
                    h("span", {}, `${window.ui.date(item.due_date)}, `, amount(item.expected), " attendus")),
                group, others);
            groups.set(number, box);
            return box;
        }

        function linkedLine(item) {
            const linked = item.linked;
            const outside = item.status !== "linked"; // held without bank operation: paid elsewhere, or no statement
            const undo = button(outside ? window.t("Annuler") : window.t("Délier"), async () => {
                const confirmed = await window.ui.confirm({
                    title: outside ? window.t("Annuler cette déclaration ?") : window.t("Délier ce prélèvement ?"),
                    message: outside
                        ? window.t("L'échéance redevient manquante.")
                        : window.t("Le prélèvement redevient une opération ordinaire, avec la catégorie qu'il avait avant d'être rattaché, et son échéance redevient manquante."),
                    confirmLabel: outside ? window.t("Annuler la déclaration") : window.t("Délier"),
                });
                if (!confirmed) return;
                try {
                    await window.activity.track(window.api.unlinkLoanPayment(loan.id, linked.transaction_id), window.t("Annulation..."));
                    changed();
                    document.getElementById(dialogId).close();
                    await render();
                    await openPayments(loan, loanName);
                } catch (error) {
                    showError(error);
                }
            }, { class: "small", icon: "undo-2" });
            return h("li", {}, `${window.t("Échéance {number} du {date} :", { number: item.installment_number, date: window.ui.date(item.due_date) })} `,
                outside ? `${item.status === "unfound" ? window.t("relevé manquant") : window.t("payée ailleurs")}, `
                    : `${window.ui.date(linked.date)}, ${linked.payee ?? window.t("sans libellé")} (${names.get(linked.account_id) ?? window.t("compte inconnu")}), `,
                amount(linked.amount), " ", undo);
        }

        function shiftLine(shift) {
            const values = {
                number: shift.from_number, days: Math.abs(shift.days),
                installments: window.tn(shift.to_number - shift.from_number + 1, "{count} échéance", "{count} échéances"),
            };
            return h("p", { class: "notice" },
                shift.days >= 0
                    ? window.t("À partir de l'échéance {number}, les prélèvements arrivent {days} jours après la date prévue ({installments}).", values)
                    : window.t("À partir de l'échéance {number}, les prélèvements arrivent {days} jours avant la date prévue ({installments}).", values),
                " ",
                button(window.t("Tout accepter"), () => {
                    shift.transaction_ids.forEach((transactionId, index) => choose(shift.from_number + index, transactionId));
                }, { class: "small", icon: "list-checks" }));
        }

        function part(title, list) {
            const nodes = [h("h3", {}, title)];
            if (list === review.past) nodes.push(startBox);
            const before = list.filter((item) => item.status === "before_history");
            if (before.length) {
                nodes.push(h("p", { class: "hint" }, window.tn(before.length,
                    "Votre historique commence le {date} : {count} échéance plus ancienne n'est pas examinée.",
                    "Votre historique commence le {date} : {count} échéances plus anciennes ne sont pas examinées.",
                    { date: window.ui.date(review.history_start) })));
            }
            const numbers = new Set(list.map((item) => item.installment_number));
            nodes.push(...review.shifts.filter((shift) => numbers.has(shift.from_number)).map(shiftLine));
            const found = list.filter(isSure);
            if (found.length) {
                const perAccount = new Map();
                for (const item of found) {
                    const name = names.get(item.candidates[0].account_id) ?? window.t("compte inconnu");
                    perAccount.set(name, (perAccount.get(name) ?? 0) + 1);
                }
                const detail = [...perAccount].map(([name, n]) => `${name} : ${n}`).join(", ");
                const summary = h("summary", {});
                foundCounts.push(() => {
                    const waiting = new Set(waitingNumbers());
                    const chosen = found.filter((item) => choices.has(item.installment_number));
                    const late = chosen.filter((item) => waiting.has(item.installment_number)).length;
                    const kept = chosen.length - late;
                    const title = window.tn(found.length, "{count} échéance trouvée", "{count} échéances trouvées");
                    const gaps = missingMonths().length;
                    const states = [kept ? window.t("{kept} à rattacher", { kept }) : "",
                        late ? window.tn(gaps, "{late} en attente d'un mois manquant", "{late} en attente de {count} mois manquants", { late }) : ""].filter(Boolean);
                    summary.textContent = (kept === found.length ? `${title}, ${kept > 1 ? window.t("toutes à rattacher") : window.t("à rattacher")}`
                        : `${title} : ${states.join(", ") || window.t("aucune choisie")}`) + ` (${detail})`;
                });
                nodes.push(h("details", {}, summary, ...found.map(installmentBox)));
            }
            const open = list.filter((item) => !isSure(item) && ["found", "doubtful", "missing"].includes(item.status));
            // Nothing at all before the first payment known: usually an account not followed yet, folded away.
            const firstKnown = list.findIndex((item) => item.status !== "missing" && item.status !== "before_history");
            const early = list !== review.past ? []
                : open.filter((item) => firstKnown === -1 || list.indexOf(item) < firstKnown);
            const waiting = open.filter((item) => !early.includes(item));
            if (waiting.length) {
                nodes.push(h("p", {}, h("strong", {}, window.tn(waiting.length, "{count} échéance attend votre choix :", "{count} échéances attendent votre choix :"))),
                    ...waiting.map(installmentBox));
            }
            if (early.length) {
                nodes.push(h("details", { open: early.length <= 3 }, h("summary", {},
                    `${window.tn(early.length, "{count} échéance sans opération trouvée", "{count} échéances sans opération trouvée")}${firstKnown === -1 ? "" : window.t(", avant le premier prélèvement connu")}`),
                ...early.map(installmentBox)));
            }
            const unfound = list.filter((item) => item.status === "unfound");
            if (unfound.length) {
                nodes.push(h("details", {}, h("summary", {}, `${window.tn(unfound.length, "{count} échéance à retrouver (relevé manquant)", "{count} échéances à retrouver (relevé manquant)")} : ${monthsText(unfound)}`),
                    ...unfound.map(installmentBox), h("ul", {}, ...unfound.map(linkedLine))));
            }
            const done = list.filter((item) => item.status === "linked" || item.status === "outside");
            if (done.length) {
                nodes.push(h("details", {}, h("summary", {}, window.tn(done.length, "{count} échéance déjà rattachée", "{count} échéances déjà rattachées")),
                    h("ul", {}, ...done.map(linkedLine))));
            }
            if (nodes.length === 1) nodes.push(h("p", { class: "hint" }, window.t("Aucune échéance.")));
            return nodes;
        }

        const sections = [];
        if (review.past.length) {
            sections.push(...part(window.t("Avant le début du suivi (échéance {start_number})", { start_number: review.start_number }), review.past));
        }
        sections.push(...part(window.t("Depuis le début du suivi"), review.current));
        const list = h("div", { class: "credits-candidates" }, ...sections);
        openWindow(dialogId, {
            title: window.t("Rechercher les prélèvements : {loanName}", { loanName }),
            intro: [h("p", { class: "hint" },
                window.t("Tous vos comptes sont examinés. Une opération choisie devient un virement vers le compte Crédit : elle quitte les dépenses."), " ",
                window.t("« Relevé manquant » : vous n'avez pas le relevé de ce mois, son prélèvement reste à retrouver."), " ",
                window.t("« Payée ailleurs » : vous savez qu'un compte absent de NovaCompte l'a payée. Ces deux choix font baisser la dette sans toucher à vos comptes."), " ",
                window.t("Une sauvegarde est faite avant."))],
            extra: list,
            submitLabel: window.t("Valider"),
            onSubmit: async () => {
                const first = firstTracked();
                const waiting = waitingNumbers();
                const links = [];
                const outside = [];
                const unfound = [];
                for (const [number, value] of choices) {
                    if (first !== null && number < first) continue;
                    if (value === "outside") outside.push(number);
                    else if (value === "unfound") unfound.push(number);
                    else links.push({ transaction_id: value, installment_number: number });
                }
                const total = links.length + outside.length + unfound.length;
                if (total === 0 && waiting.length) {
                    throw new Error(window.t("Rien à rattacher pour l'instant : donnez d'abord un choix à {missingMonths}.", { missingMonths: monthsText(missingMonths()) }));
                }
                if (total === 0) throw new Error(window.t("Choisissez au moins un prélèvement, « Payée ailleurs » ou « Relevé manquant »."));
                const used = links.map((link) => link.transaction_id);
                if (new Set(used).size !== used.length) throw new Error(window.t("Une même opération est choisie pour deux échéances."));
                if (waiting.length) {
                    const goOn = await window.ui.confirm({
                        title: window.tn(waiting.length, "{count} échéance restera en attente", "{count} échéances resteront en attente"),
                        message: window.t("Il manque un choix pour {months}. Les échéances plus anciennes restent des opérations ordinaires. Vous pourrez les rattacher plus tard avec le même bouton.", { months: monthsText(missingMonths()) }),
                        confirmLabel: total > 1 ? window.t("Rattacher les {total} autres", { total }) : window.t("Rattacher l'autre"),
                        cancelLabel: window.t("Revenir"),
                    });
                    if (!goOn) return false;
                }
                const startFrom = first !== null && first < review.start_number ? first : null;
                const result = await window.activity.track(
                    window.api.linkLoanPayments(loan.id, { links, outside, unfound, start_from: startFrom }), window.t("Rattachement des prélèvements..."));
                const parts = [window.tn(result.linked, "{count} prélèvement rattaché", "{count} prélèvements rattachés")];
                if (result.outside) parts.push(window.tn(result.outside, "{count} échéance payée ailleurs", "{count} échéances payées ailleurs"));
                if (result.unfound) parts.push(window.tn(result.unfound, "{count} relevé manquant", "{count} relevés manquants"));
                if (startFrom !== null) parts.push(result.start_date ? window.t("suivi depuis le {start_date}", { start_date: window.ui.date(result.start_date) }) : window.t("suivi depuis l'origine"));
                if (waiting.length) parts.push(window.tn(waiting.length, "{count} échéance en attente", "{count} échéances en attente"));
                if (result.backup) parts.push(window.t("sauvegarde « {backup} »", { backup: result.backup }));
                window.showToast(parts.join(", "));
            },
        });
        for (const item of items) {
            if (isSure(item)) choose(item.installment_number, item.candidates[0].transaction_id);
        }
        refreshStart();
    }

    /** Window to align the loan on the remaining capital given by the bank at a date. */
    function openRecalibrate(loan, loanName) {
        const date = h("input", { type: "date", required: true, max: today(), value: today() });
        const remaining = numberInput();
        const how = loan.schedule_source === "banque"
            ? window.t("Le tableau de la banque n'est pas recalculé : un écart de plus d'un euro est refusé, reprenez alors le nouveau tableau de la banque.")
            : window.t("Les échéances suivantes sont recalculées depuis ce capital, avec la même mensualité : la durée peut raccourcir (remboursement anticipé).");
        openWindow("credit-recalibrate-dialog", {
            title: window.t("Recaler : {loanName}", { loanName }),
            intro: [h("p", { class: "hint" }, window.t("Donnez le capital restant dû indiqué par votre banque à une date. NovaCompte écrit l'écart dans le compte Crédit (opération « Recalage »)."), " ", how, " ",
                window.t("Le dernier chiffre saisi fait foi : un « Recalage » daté plus tard est retiré."))],
            fields: [field(window.t("Date du chiffre de la banque"), date), field(window.t("Capital restant dû"), remaining)],
            submitLabel: window.t("Recaler"),
            onSubmit: async () => {
                const result = await window.api.recalibrateLoan(loan.id, date.value, readNumber(remaining, window.t("Capital restant dû")));
                const recomputed = result.installments_recomputed ? window.t(", {installments_recomputed} échéances recalculées", { installments_recomputed: result.installments_recomputed }) : "";
                // The toast cannot be blurred: in discreet mode it leaves the amount out, as placements.js does for its tooltips.
                const hidden = document.documentElement.dataset.privacy === "on";
                const gap = hidden ? window.t("Recalé") : window.t("Recalé : écart de {difference}", { difference: money(result.difference) });
                window.showToast(Number(result.difference) === 0 ? window.t("Aucun écart{recomputed}", { recomputed }) : `${gap}${recomputed}`);
            },
        });
    }

    /** Window to paste the bank's amortization table, which then replaces the schedule. */
    function openSchedule(loan, loanName) {
        const text = h("textarea", { class: "credits-schedule-text", required: true, spellcheck: false,
            placeholder: "07/11/2024\t312,64\t272,45\t40,19\t5,72\t13 727,55" });
        openWindow("credit-schedule-dialog", {
            title: window.t("Reprendre le tableau de la banque : {loanName}", { loanName }),
            intro: [
                h("p", { class: "hint" }, window.t("Copiez le tableau d'amortissement de votre banque (depuis Excel ou un PDF) et collez-le ci-dessous, une ligne par échéance : date, mensualité hors assurance, capital, intérêts, assurance (facultative) et capital restant dû, séparés par des tabulations ou des points-virgules."), " ",
                    window.t("Une ligne de titres en tête est ignorée. Claude peut aussi lire le tableau dans un PDF ou une capture.")),
                h("p", { class: "hint" }, window.t("Le tableau remplace celui du crédit, qui suit ensuite la banque : ses conditions ne se changent plus qu'en reprenant un nouveau tableau."), " ",
                    window.t("Les intérêts et l'assurance écrits par NovaCompte sont réécrits d'après lui.")),
            ],
            fields: [field(window.t("Tableau"), text, true)],
            submitLabel: window.t("Reprendre le tableau"),
            onSubmit: async () => {
                const detail = await window.api.setLoanSchedule(loan.id, { text: text.value });
                window.showToast(window.t("Tableau repris : {count} échéances", { count: detail.installments.length }));
            },
        });
    }

    document.addEventListener("DOMContentLoaded", () => {
        if (!box()) return;
        window.onTabShown("tab-credits", () => render());
    });
})();

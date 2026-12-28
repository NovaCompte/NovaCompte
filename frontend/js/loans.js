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
    const KIND_LABELS = { immobilier: "Immobilier", consommation: "Consommation", vehicule: "Véhicule", autre: "Autre" };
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
        return (decimalText(value) ?? String(value)).replace(".", ",");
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
        return `${(Number(fraction) * 100).toFixed(digits).replace(".", ",")} %`;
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
            "aria-label": "Capital remboursé", "aria-valuemin": "0", "aria-valuemax": "100",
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
            window.ui.loadError(target, "Impossible de charger les crédits.", error, render);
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
        setHeading("Crédits", [button("Nouveau crédit",
            (event) => window.ui.busy(event.currentTarget, () => openLoanForm(null)), { class: "primary", icon: "plus" })]);
        if (loans.length === 0) {
            return [h("div", { class: "card" }, h("p", { class: "empty" },
                h("strong", {}, "Aucun crédit."),
                "Cliquez sur « Nouveau crédit » et saisissez les chiffres de votre contrat : NovaCompte crée le compte Crédit et son tableau d'amortissement."))];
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
            [["Crédit"], ["Reste dû", "amount", "number"], ["Part", "num", "number"], ["Remboursé", "num", "number"],
                ["Intérêts payés / restants", "amount", "number"], ["Fin", "", "date"], ["Contrôles", "num", "number"]],
            rows, "Crédits", { sortable: true }))];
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
            button("Tous les crédits", () => { state.loanId = null; render(); }, { icon: "chevron-left" }),
            button("Modifier", () => openLoanForm(detail, accounts), { icon: "pencil" }),
            button("Supprimer", () => removeLoan(loan, status.name), { class: "danger", icon: "trash-2" }),
        ]);
        const content = [];
        if (Number(status.remaining) === 0 && account && !account.is_closed) content.push(closeNotice(account));
        content.push(progressCard(status), checksCard(loan, status));
        const unfound = unfoundNotice(status, detail.installments);
        if (unfound) content.push(unfound);
        content.push(h("div", { class: "credits-toolbar" },
            account?.is_closed ? null : button("Rechercher les prélèvements",
                (event) => window.ui.busy(event.currentTarget, () => openPayments(loan, status.name)), { class: "primary", icon: "search" }),
            button("Recaler", () => openRecalibrate(loan, status.name), { icon: "scale" }),
            button("Reprendre le tableau de la banque", () => openSchedule(loan, status.name), { icon: "table-2" })));
        content.push(termsCard(loan, status, account, accounts), scheduleCard(detail));
        return content;
    }

    /** Offer to close the credit account of a loan fully repaid (an ordinary account closing). */
    function closeNotice(account) {
        const { id, ...fields } = account;
        return h("div", { class: "notice ok" }, window.ui.icon("circle-check"),
            h("p", { class: "notice-text" }, "Ce crédit est remboursé : le capital restant dû est nul. Clôturez son compte pour qu'il quitte le présent (il reste dans l'historique)."),
            button("Clôturer le compte", async (event) => {
                await window.ui.busy(event.currentTarget, async () => {
                    try {
                        await window.api.updateAccount(id, { ...fields, is_closed: true });
                        window.showToast("Compte clôturé");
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
                tile("Reste dû", status.remaining, true),
                Number(status.share) !== 1 ? tile(`Votre part (${percent(status.share)})`, status.remaining_share) : null,
                tile("Intérêts payés", status.interest_paid),
                tile("Intérêts restants", status.interest_remaining),
                tile("Coût total", status.total_cost)),
            progressBar(status.paid_ratio),
            h("p", { class: "hint" }, `Remboursé : ${percent(status.paid_ratio, 1)} du capital.`,
                status.end_date ? ` Dernière échéance : ${window.ui.date(status.end_date)}.` : "",
                next ? ` Prochaine échéance : n° ${next.number} le ${window.ui.date(next.due_date)}, ` : "",
                next ? amount(next.amount) : null, next ? "." : ""));
    }

    /** One line of the checks: what is wrong, with "Délier" on a payment that is there but off. */
    function checkItem(loan, check) {
        const head = `Échéance ${check.installment_number} du ${window.ui.date(check.due_date)} : `;
        const parts = {
            missing: [pill("Manquant", "err"), head, "aucun prélèvement rattaché (attendu ", amount(check.expected), ")."],
            amount: [pill("Montant", "warn"), head, "prélèvement de ", amount(check.actual), " au lieu de ", amount(check.expected),
                " (écart ", amount(Number(check.actual) - Number(check.expected)), ")."],
            date: [pill("Date", "warn"), head, `prélèvement du ${window.ui.date(check.actual)}, à plus de 7 jours de l'échéance.`],
            balance: [pill("Solde", "warn"), `Après l'échéance ${check.installment_number}, le solde du compte Crédit (`, amount(check.actual),
                ") diffère du capital restant dû du tableau (", amount(check.expected), "). Recalez sur le chiffre de votre banque."],
        }[check.kind] ?? [pill(check.kind, "warn"), head];
        const unlink = check.transaction_id ? button("Délier", async () => {
            const confirmed = await window.ui.confirm({
                title: "Délier ce prélèvement ?",
                message: "Le prélèvement redevient une opération ordinaire, avec la catégorie qu'il avait avant d'être rattaché, et son échéance redevient manquante.",
                confirmLabel: "Délier",
            });
            if (!confirmed) return;
            try {
                await window.api.unlinkLoanPayment(loan.id, check.transaction_id);
                window.showToast("Prélèvement délié");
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
                    ? "Contrôles : aucun écart. Le solde suit le tableau."
                    : "Contrôles : aucun écart. Chaque échéance échue a son prélèvement et le solde suit le tableau."));
        }
        // A long list (loan followed from the origin, nothing linked yet) starts folded.
        return h("details", { class: "card", open: checks.length <= 6 },
            h("summary", {}, `Contrôles : ${checks.length} ${checks.length > 1 ? "écarts" : "écart"}`),
            h("ul", { class: "credits-checks" }, ...checks.map((check) => checkItem(loan, check))));
    }

    /** "octobre 2021" for an ISO date. */
    function monthOf(iso) {
        return new Intl.DateTimeFormat(window.i18n.locale, { month: "long", year: "numeric" }).format(new Date(`${iso}T00:00:00`));
    }

    /** "octobre 2021, novembre 2021 et 4 de plus": the months of installments, six at most. */
    function monthsText(rows) {
        return rows.slice(0, 6).map((row) => monthOf(row.due_date)).join(", ") + (rows.length > 6 ? ` et ${rows.length - 6} de plus` : "");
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
            `${count(rows.length, "échéance a un relevé manquant", "échéances ont un relevé manquant")} : ${monthsText(rows)}. `
            + "Importez le relevé de votre banque, puis cliquez sur « Rechercher les prélèvements » : le vrai prélèvement sera proposé."));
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
                line("Type", KIND_LABELS[loan.kind] ?? loan.kind),
                line("Établissement", account?.institution || "non renseigné"),
                line("Compte de prélèvement", payer ? payer.name : "non renseigné"),
                line("Capital emprunté", amount(loan.principal)),
                line("Taux nominal", `${frenchText(loan.nominal_rate)} %`),
                loan.apr !== null ? line("TAEG", `${frenchText(loan.apr)} %`) : null,
                line("Première échéance", window.ui.date(loan.first_due_date)),
                line("Durée du contrat", `${loan.term_months} mois`),
                line("Mensualité hors assurance", amount(loan.installment)),
                line("Assurance par mois", amount(loan.insurance_monthly)),
                line("Quotité", `${sharePercentText(loan.share)} %`),
                line("Point de départ", loan.start_date
                    ? h("span", {}, `en cours de route, le ${window.ui.date(loan.start_date)} (`, amount(loan.start_balance), " restant dû)")
                    : "depuis l'origine"),
                line("Tableau", loan.schedule_source === "banque" ? "repris de la banque" : "calculé"),
                loan.recalibrated_on
                    ? line("Dernier recalage", h("span", {}, `le ${window.ui.date(loan.recalibrated_on)}, sur `, amount(loan.recalibrated_capital), " restant dû"))
                    : null,
                line("Suivi à part", account?.tracked_separately ? "oui" : "non"),
                loan.notes ? line("Notes", loan.notes) : null),
            gap !== 0 && loan.schedule_source === "calcul"
                ? h("p", { class: "hint" }, "La mensualité saisie diffère de la mensualité calculée de ", amount(gap),
                    " : un arrondi de la banque, le plus souvent. Le tableau garde la mensualité saisie.")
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
                mark = "avant le suivi";
                rowClass = "credits-before";
            } else if (row.due_date <= day) {
                const kinds = problems.get(row.number) ?? [];
                mark = kinds.includes("missing") ? pill("Manquante", "err") : kinds.length ? pill("Écart", "warn")
                    : status.unfound.includes(row.number) ? pill("Relevé manquant", "warn")
                        : status.elsewhere.includes(row.number) ? pill("Payée ailleurs") : pill("Payée", "ok");
            } else if (row.number === next) {
                mark = pill("Prochaine");
                rowClass = "credits-next";
            }
            return h("tr", { class: rowClass },
                h("td", { class: "num" }, String(row.number)), h("td", {}, window.ui.date(row.due_date)),
                amountCell(row.payment), amountCell(row.principal), amountCell(row.interest), amountCell(row.insurance),
                amountCell(row.remaining), h("td", {}, mark));
        });
        return h("div", { class: "card flush" },
            h("p", { class: "hint card-pad" }, "Pour chaque échéance échue, NovaCompte écrit les intérêts et l'assurance dans le compte Crédit, d'après ce tableau. ",
                "Les modifier à la main ne sert à rien : ils sont réécrits depuis le tableau."),
            table([["N°", "num"], ["Échéance"], ["Mensualité", "amount"], ["Capital", "amount"], ["Intérêts", "amount"], ["Assurance", "amount"], ["Reste dû", "amount"], ["État"]],
                rows, "Tableau d'amortissement"));
    }

    /**
     * Delete a loan after confirmation, then go back to the list.
     * @param {object} loan
     * @param {string} name shown in the confirmation
     */
    async function removeLoan(loan, name) {
        const confirmed = await window.ui.confirm({
            title: "Supprimer ce crédit ?",
            message: `Le crédit « ${name} », son compte Crédit, son tableau et les intérêts et assurances écrits par NovaCompte seront supprimés. Les prélèvements rattachés redeviennent des opérations ordinaires, sans catégorie.`,
            confirmLabel: "Supprimer",
            danger: true,
        });
        if (!confirmed) return;
        try {
            await window.api.deleteLoan(loan.id);
            window.showToast("Crédit supprimé");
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
            button("Annuler", () => dialog.close()),
            h("button", { type: "submit", class: "primary" }, options.submitLabel ?? "Enregistrer")));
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
            throw new Error(`${label} : écrivez un nombre positif, par exemple 12,50.`);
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
        const paying = h("select", {}, h("option", { value: "" }, "(non renseigné)"),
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
        const start = h("select", {}, h("option", { value: "origin" }, "Depuis l'origine"),
            h("option", { value: "midway", selected: Boolean(loan?.start_date) }, "En cours de route"));
        const startDate = h("input", { type: "date", value: loan?.start_date ?? "" });
        const startBalance = numberInput(loan?.start_balance ? amountText(loan.start_balance) : "", false);
        const tracked = h("input", { type: "checkbox", checked: Boolean(account?.tracked_separately) });
        const notes = h("input", { type: "text", maxLength: 500, value: loan?.notes ?? "" });
        const computedHint = h("p", { class: "hint", "aria-live": "polite" });
        const startFields = [field("Date de départ", startDate), field("Capital restant dû à cette date", startBalance)];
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
            computedHint.append("Mensualité calculée : ", amount(computed), ".");
            const typed = decimalText(installment.value);
            if (typed !== null && typed !== decimalText(computed)) {
                computedHint.append(" Écart avec la mensualité saisie : ", amount(Number(typed) - Number(computed)),
                    ". Gardez le chiffre de votre contrat.");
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
            title: loan ? `Modifier : ${detail.status.name}` : "Nouveau crédit",
            intro: bank ? [h("p", { class: "hint" }, "Ce crédit suit le tableau de la banque : ses conditions se changent en reprenant le nouveau tableau.")] : [],
            fields: [
                field("Nom", name), field("Établissement", institution), field("Compte de prélèvement", paying), field("Type", kind),
                field("Capital emprunté", principal), field("Taux nominal annuel (%)", rate), field("TAEG (%, facultatif)", apr),
                field("Première échéance", firstDue), field("Nombre d'échéances", term),
                field("Mensualité hors assurance", installment), field("Assurance par mois", insurance), field("Quotité (%)", share),
                field("Point de départ", start), ...startFields,
                h("div", { class: "field field-check" }, h("label", {}, tracked, " Suivi à part")),
                field("Notes", notes, true),
            ],
            extra: computedHint,
            submitLabel: loan ? "Enregistrer" : "Créer le crédit",
            onSubmit: async () => {
                const months = term.value.trim();
                if (!/^\d+$/.test(months) || Number(months) < 1) throw new Error("Nombre d'échéances : un nombre entier, par exemple 48.");
                const midway = start.value === "midway";
                if (midway && !startDate.value) throw new Error("Point de départ : indiquez la date du capital restant dû.");
                const body = {
                    name: name.value.trim(),
                    institution: institution.value.trim() || null,
                    paying_account_id: paying.value ? Number(paying.value) : null,
                    kind: kind.value,
                    principal: readNumber(principal, "Capital emprunté"),
                    nominal_rate: readNumber(rate, "Taux nominal"),
                    apr: readNumber(apr, "TAEG", null),
                    first_due_date: firstDue.value,
                    term_months: Number(months),
                    installment: readNumber(installment, "Mensualité", null),
                    insurance_monthly: readNumber(insurance, "Assurance", "0"),
                    share: shiftDecimal(readNumber(share, "Quotité"), -2),
                    start_date: midway ? startDate.value : null,
                    start_balance: midway ? readNumber(startBalance, "Capital restant dû") : null,
                    tracked_separately: tracked.checked,
                    notes: notes.value.trim() || null,
                };
                if (loan) {
                    await window.api.updateLoan(loan.id, body);
                    window.showToast("Crédit enregistré");
                } else {
                    const payer = accounts.find((item) => item.id === body.paying_account_id);
                    const created = await window.api.createLoan({ ...body, person_id: payer?.person_id ?? null });
                    state.loanId = created.loan.id;
                    window.showToast("Crédit créé");
                }
            },
        });
    }

    /** Words of the reasons why a candidate is doubtful. */
    const REASON_LABELS = { amount: "montant", date: "date", payee: "libellé" };

    /** "1 échéance" or "3 échéances". */
    function count(n, singular, plural) {
        return `${n} ${n > 1 ? plural : singular}`;
    }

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
                Promise.all([window.api.reviewLoanPayments(loan.id), window.api.listAccounts()]), "Recherche des prélèvements...");
        } catch (error) {
            showError(error);
            return;
        }
        const items = [...review.past, ...review.current];
        if (items.length === 0) {
            await window.ui.alert({ title: "Rechercher les prélèvements", message: "Aucune échéance n'est encore échue." });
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
                    ? `Le suivi commencera à l'échéance ${first} (${window.ui.date(byNumber.get(first).due_date)}).`
                    : `Le suivi commence à l'échéance ${review.start_number}. Pour remonter plus loin, donnez un choix aux échéances qui la précèdent.`));
                return;
            }
            const gaps = missingMonths();
            const one = gaps.length === 1;
            startBox.replaceChildren(h("div", { class: "notice warn" },
                h("div", {},
                    h("p", {}, h("strong", {}, `Il manque ${one ? "un" : gaps.length} mois : ${monthsText(gaps)}.`)),
                    h("p", {}, (waiting.length > 1
                        ? `Les ${waiting.length} échéances plus anciennes sont bien trouvées, mais elles attendent : `
                        : "L'échéance plus ancienne est bien trouvée, mais elle attend : ")
                        + `le suivi avance mois par mois, sans en sauter. Si vous n'avez pas le relevé, marquez ${one ? "ce mois" : "ces mois"} `
                        + `« Relevé manquant » : le suivi continue, et ${one ? "il reste" : "ils restent"} à retrouver.`)),
                button(one ? "Relevé manquant" : `Les ${gaps.length} mois : Relevé manquant`, () => {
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
                ? pill(`douteuse : ${candidate.reasons.map((reason) => REASON_LABELS[reason] ?? reason).join(", ")}`, "warn") : null;
            return h("label", { class: "check" }, input,
                h("span", {}, window.ui.date(candidate.date)),
                h("span", {}, h("strong", {}, candidate.payee ?? "sans libellé"),
                    ` (${names.get(candidate.account_id) ?? "compte inconnu"})`,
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
            if (item.candidates.length === 0) group.append(h("p", { class: "hint" }, "Aucune opération trouvée."));
            if (item.postponed_hint) {
                group.append(h("p", { class: "hint" },
                    "Aucun prélèvement ce mois-là. Le relevé n'est pas dans NovaCompte ? Choisissez « Relevé manquant ». Votre banque a repoussé "
                    + "l'échéance (report) ? Reprenez son tableau d'amortissement, puis relancez la recherche. ",
                    button("Reprendre le tableau de la banque", () => {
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
                held ? null : other("unfound", "Relevé manquant",
                    "Le relevé de ce mois n'est pas dans NovaCompte : la dette baisse, mais le prélèvement reste à retrouver"),
                other("outside", "Payée ailleurs", "Vous savez que cette échéance a été payée depuis un compte absent de NovaCompte"),
                other("none", held ? "Garder « Relevé manquant »" : "Ne rien faire", ""));
            const designate = button("Désigner une opération", (event) => window.ui.busy(event.currentTarget, async () => {
                try {
                    const found = await window.activity.track(window.api.searchLoanPayment(loan.id, number), "Recherche des opérations...");
                    const known = new Set([...box.querySelectorAll("input")].map((input) => input.value));
                    const extra = found.filter((candidate) => !known.has(String(candidate.transaction_id)))
                        .map((candidate) => candidateLine(number, candidate));
                    designate.remove();
                    group.append(...(extra.length
                        ? [h("p", { class: "hint" }, "Opérations de tout montant, à 45 jours de l'échéance au plus :"), ...extra]
                        : [h("p", { class: "hint" }, "Aucune autre opération à 45 jours de l'échéance.")]));
                } catch (error) {
                    showError(error);
                }
            }), { class: "small", icon: "search" });
            others.append(designate);
            const box = h("fieldset", { "aria-label": `Échéance ${number} du ${window.ui.date(item.due_date)}` },
                h("div", { class: "credits-due" }, h("strong", {}, `Échéance ${number}`),
                    h("span", {}, `${window.ui.date(item.due_date)}, `, amount(item.expected), " attendus")),
                group, others);
            groups.set(number, box);
            return box;
        }

        function linkedLine(item) {
            const linked = item.linked;
            const outside = item.status !== "linked"; // held without bank operation: paid elsewhere, or no statement
            const undo = button(outside ? "Annuler" : "Délier", async () => {
                const confirmed = await window.ui.confirm({
                    title: outside ? "Annuler cette déclaration ?" : "Délier ce prélèvement ?",
                    message: outside
                        ? "L'échéance redevient manquante."
                        : "Le prélèvement redevient une opération ordinaire, avec la catégorie qu'il avait avant d'être rattaché, et son échéance redevient manquante.",
                    confirmLabel: outside ? "Annuler la déclaration" : "Délier",
                });
                if (!confirmed) return;
                try {
                    await window.activity.track(window.api.unlinkLoanPayment(loan.id, linked.transaction_id), "Annulation...");
                    changed();
                    document.getElementById(dialogId).close();
                    await render();
                    await openPayments(loan, loanName);
                } catch (error) {
                    showError(error);
                }
            }, { class: "small", icon: "undo-2" });
            return h("li", {}, `Échéance ${item.installment_number} du ${window.ui.date(item.due_date)} : `,
                outside ? (item.status === "unfound" ? "relevé manquant, " : "payée ailleurs, ")
                    : `${window.ui.date(linked.date)}, ${linked.payee ?? "sans libellé"} (${names.get(linked.account_id) ?? "compte inconnu"}), `,
                amount(linked.amount), " ", undo);
        }

        function shiftLine(shift) {
            const late = shift.days >= 0;
            return h("p", { class: "notice" },
                `À partir de l'échéance ${shift.from_number}, les prélèvements arrivent ${Math.abs(shift.days)} jours `
                + `${late ? "après" : "avant"} la date prévue (${count(shift.to_number - shift.from_number + 1, "échéance", "échéances")}). `,
                button("Tout accepter", () => {
                    shift.transaction_ids.forEach((transactionId, index) => choose(shift.from_number + index, transactionId));
                }, { class: "small", icon: "list-checks" }));
        }

        function part(title, list) {
            const nodes = [h("h3", {}, title)];
            if (list === review.past) nodes.push(startBox);
            const before = list.filter((item) => item.status === "before_history");
            if (before.length) {
                nodes.push(h("p", { class: "hint" }, `Votre historique commence le ${window.ui.date(review.history_start)} : `
                    + `${count(before.length, "échéance plus ancienne n'est", "échéances plus anciennes ne sont")} pas examinée${before.length > 1 ? "s" : ""}.`));
            }
            const numbers = new Set(list.map((item) => item.installment_number));
            nodes.push(...review.shifts.filter((shift) => numbers.has(shift.from_number)).map(shiftLine));
            const found = list.filter(isSure);
            if (found.length) {
                const perAccount = new Map();
                for (const item of found) {
                    const name = names.get(item.candidates[0].account_id) ?? "compte inconnu";
                    perAccount.set(name, (perAccount.get(name) ?? 0) + 1);
                }
                const detail = [...perAccount].map(([name, n]) => `${name} : ${n}`).join(", ");
                const summary = h("summary", {});
                foundCounts.push(() => {
                    const waiting = new Set(waitingNumbers());
                    const chosen = found.filter((item) => choices.has(item.installment_number));
                    const late = chosen.filter((item) => waiting.has(item.installment_number)).length;
                    const kept = chosen.length - late;
                    const title = count(found.length, "échéance trouvée", "échéances trouvées");
                    const gaps = missingMonths().length;
                    const states = [kept ? `${kept} à rattacher` : "",
                        late ? `${late} en attente ${gaps > 1 ? `de ${gaps} mois manquants` : "d'un mois manquant"}` : ""].filter(Boolean);
                    summary.textContent = (kept === found.length ? `${title}, ${kept > 1 ? "toutes à rattacher" : "à rattacher"}`
                        : `${title} : ${states.join(", ") || "aucune choisie"}`) + ` (${detail})`;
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
                nodes.push(h("p", {}, h("strong", {}, count(waiting.length, "échéance attend votre choix :", "échéances attendent votre choix :"))),
                    ...waiting.map(installmentBox));
            }
            if (early.length) {
                nodes.push(h("details", { open: early.length <= 3 }, h("summary", {},
                    `${count(early.length, "échéance sans opération trouvée", "échéances sans opération trouvée")}${firstKnown === -1 ? "" : ", avant le premier prélèvement connu"}`),
                ...early.map(installmentBox)));
            }
            const unfound = list.filter((item) => item.status === "unfound");
            if (unfound.length) {
                nodes.push(h("details", {}, h("summary", {}, `${count(unfound.length, "échéance à retrouver", "échéances à retrouver")} (relevé manquant) : ${monthsText(unfound)}`),
                    ...unfound.map(installmentBox), h("ul", {}, ...unfound.map(linkedLine))));
            }
            const done = list.filter((item) => item.status === "linked" || item.status === "outside");
            if (done.length) {
                nodes.push(h("details", {}, h("summary", {}, count(done.length, "échéance déjà rattachée", "échéances déjà rattachées")),
                    h("ul", {}, ...done.map(linkedLine))));
            }
            if (nodes.length === 1) nodes.push(h("p", { class: "hint" }, "Aucune échéance."));
            return nodes;
        }

        const sections = [];
        if (review.past.length) {
            sections.push(...part(`Avant le début du suivi (échéance ${review.start_number})`, review.past));
        }
        sections.push(...part("Depuis le début du suivi", review.current));
        const list = h("div", { class: "credits-candidates" }, ...sections);
        openWindow(dialogId, {
            title: `Rechercher les prélèvements : ${loanName}`,
            intro: [h("p", { class: "hint" },
                "Tous vos comptes sont examinés. Une opération choisie devient un virement vers le compte Crédit : elle quitte les dépenses. ",
                "« Relevé manquant » : vous n'avez pas le relevé de ce mois, son prélèvement reste à retrouver. ",
                "« Payée ailleurs » : vous savez qu'un compte absent de NovaCompte l'a payée. Ces deux choix font baisser la dette sans toucher à vos comptes. ",
                "Une sauvegarde est faite avant.")],
            extra: list,
            submitLabel: "Valider",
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
                    throw new Error(`Rien à rattacher pour l'instant : donnez d'abord un choix à ${monthsText(missingMonths())}.`);
                }
                if (total === 0) throw new Error("Choisissez au moins un prélèvement, « Payée ailleurs » ou « Relevé manquant ».");
                const used = links.map((link) => link.transaction_id);
                if (new Set(used).size !== used.length) throw new Error("Une même opération est choisie pour deux échéances.");
                if (waiting.length) {
                    const goOn = await window.ui.confirm({
                        title: count(waiting.length, "échéance restera en attente", "échéances resteront en attente"),
                        message: `Il manque un choix pour ${monthsText(missingMonths())}. Les échéances plus anciennes restent des `
                            + "opérations ordinaires. Vous pourrez les rattacher plus tard avec le même bouton.",
                        confirmLabel: total > 1 ? `Rattacher les ${total} autres` : "Rattacher l'autre",
                        cancelLabel: "Revenir",
                    });
                    if (!goOn) return false;
                }
                const startFrom = first !== null && first < review.start_number ? first : null;
                const result = await window.activity.track(
                    window.api.linkLoanPayments(loan.id, { links, outside, unfound, start_from: startFrom }), "Rattachement des prélèvements...");
                const parts = [count(result.linked, "prélèvement rattaché", "prélèvements rattachés")];
                if (result.outside) parts.push(count(result.outside, "échéance payée ailleurs", "échéances payées ailleurs"));
                if (result.unfound) parts.push(count(result.unfound, "relevé manquant", "relevés manquants"));
                if (startFrom !== null) parts.push(result.start_date ? `suivi depuis le ${window.ui.date(result.start_date)}` : "suivi depuis l'origine");
                if (waiting.length) parts.push(count(waiting.length, "échéance en attente", "échéances en attente"));
                if (result.backup) parts.push(`sauvegarde « ${result.backup} »`);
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
            ? "Le tableau de la banque n'est pas recalculé : un écart de plus d'un euro est refusé, reprenez alors le nouveau tableau de la banque."
            : "Les échéances suivantes sont recalculées depuis ce capital, avec la même mensualité : la durée peut raccourcir (remboursement anticipé).";
        openWindow("credit-recalibrate-dialog", {
            title: `Recaler : ${loanName}`,
            intro: [h("p", { class: "hint" }, "Donnez le capital restant dû indiqué par votre banque à une date. NovaCompte écrit l'écart dans le compte Crédit (opération « Recalage »). ", how,
                " Le dernier chiffre saisi fait foi : un « Recalage » daté plus tard est retiré.")],
            fields: [field("Date du chiffre de la banque", date), field("Capital restant dû", remaining)],
            submitLabel: "Recaler",
            onSubmit: async () => {
                const result = await window.api.recalibrateLoan(loan.id, date.value, readNumber(remaining, "Capital restant dû"));
                const recomputed = result.installments_recomputed ? `, ${result.installments_recomputed} échéances recalculées` : "";
                // The toast cannot be blurred: in discreet mode it leaves the amount out, as placements.js does for its tooltips.
                const hidden = document.documentElement.dataset.privacy === "on";
                const gap = hidden ? "Recalé" : `Recalé : écart de ${money(result.difference)}`;
                window.showToast(Number(result.difference) === 0 ? `Aucun écart${recomputed}` : `${gap}${recomputed}`);
            },
        });
    }

    /** Window to paste the bank's amortization table, which then replaces the schedule. */
    function openSchedule(loan, loanName) {
        const text = h("textarea", { class: "credits-schedule-text", required: true, spellcheck: false,
            placeholder: "07/11/2024\t312,64\t272,45\t40,19\t5,72\t13 727,55" });
        openWindow("credit-schedule-dialog", {
            title: `Reprendre le tableau de la banque : ${loanName}`,
            intro: [
                h("p", { class: "hint" }, "Copiez le tableau d'amortissement de votre banque (depuis Excel ou un PDF) et collez-le ci-dessous, une ligne par échéance : ",
                    "date, mensualité hors assurance, capital, intérêts, assurance (facultative) et capital restant dû, séparés par des tabulations ou des points-virgules. ",
                    "Une ligne de titres en tête est ignorée. Claude peut aussi lire le tableau dans un PDF ou une capture."),
                h("p", { class: "hint" }, "Le tableau remplace celui du crédit, qui suit ensuite la banque : ses conditions ne se changent plus qu'en reprenant un nouveau tableau. ",
                    "Les intérêts et l'assurance écrits par NovaCompte sont réécrits d'après lui."),
            ],
            fields: [field("Tableau", text, true)],
            submitLabel: "Reprendre le tableau",
            onSubmit: async () => {
                const detail = await window.api.setLoanSchedule(loan.id, { text: text.value });
                window.showToast(`Tableau repris : ${detail.installments.length} échéances`);
            },
        });
    }

    document.addEventListener("DOMContentLoaded", () => {
        if (!box()) return;
        window.onTabShown("tab-credits", () => render());
    });
})();

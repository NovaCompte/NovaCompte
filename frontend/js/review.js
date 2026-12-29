/**
 * Review view of the Etats tab (Bilan): one period on a few sheets of paper, made to be printed or saved as PDF.
 *
 * GET /reports/review sends every figure at once; the options only choose what is drawn, so ticking a box asks
 * nothing of the server. The options are kept in the base (ui.review). The charts are drawn in SVG, not with
 * Chart.js: sharp on paper, and always in light colors, like the sheet, whatever the theme.
 */
(function () {
    const t = (...args) => window.t(...args);
    const SVG = "http://www.w3.org/2000/svg";
    const PREFERENCE = "ui.review";
    const PERIODS = ["previous_year", "year", "last_12_months", "previous_quarter", "current_quarter", "previous_month", "custom"];
    const ZONES = ["key", "worth", "cashflow", "categories", "largest", "subscriptions", "placements", "loans"];
    /** Beyond this many months the bars and the table go by year: they would not fit the width of a sheet. */
    const MAX_MONTHS = 24;
    /** Chart colors of the light theme (--series-1, --series-2 of style.css): the sheet is always white. */
    const BLUE = "#2a78d6";
    const ORANGE = "#eb6834";

    const DEFAULTS = { period: "previous_year", from: "", to: "", who: "without", hidden: [], compare: true, details: false, accounts: true, title: "", note: "" };
    const state = { options: { ...DEFAULTS }, data: null, persons: [], seq: 0, ready: false };

    /** Names of the zones, for the options and the headings. */
    function zoneLabel(zone) {
        return {
            key: t("Chiffres clés"), worth: t("Patrimoine"), cashflow: t("Revenus et dépenses par mois"), categories: t("Catégories"),
            largest: t("Plus grosses dépenses"), subscriptions: t("Abonnements et factures"), placements: t("Placements"), loans: t("Crédits"),
        }[zone];
    }

    function periodLabel(period) {
        return {
            previous_year: t("Année précédente"), year: t("Année en cours"), last_12_months: t("12 derniers mois"),
            previous_quarter: t("Trimestre précédent"), current_quarter: t("Trimestre en cours"), previous_month: t("Mois précédent"),
            custom: t("Plage personnalisée"),
        }[period];
    }

    /** Name of an availability, the key sent by the server. */
    function groupLabel(group) {
        return {
            daily: t("Comptes courants"), immediate: t("Épargne disponible"), locked: t("Épargne bloquée"), invested: t("Investissements"),
            debt: t("Dettes"), none: t("Non renseigné"),
        }[group];
    }

    // ---- Small builders ----

    /**
     * Build an element. Attributes with a dash, "for", "role" and "scope" are set as attributes, on* as listeners, the
     * rest as properties; children are nodes or text, never HTML.
     */
    function h(tag, props = {}, ...children) {
        const node = document.createElement(tag);
        for (const [key, value] of Object.entries(props)) {
            if (key === "class") node.className = value;
            else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
            else if (key.includes("-") || key === "for" || key === "role" || key === "scope") node.setAttribute(key, value);
            else node[key] = value;
        }
        node.append(...children.filter((child) => child !== null && child !== false && child !== undefined));
        return node;
    }

    /** Build an SVG element. */
    function s(tag, attributes = {}, ...children) {
        const node = document.createElementNS(SVG, tag);
        for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
        node.append(...children);
        return node;
    }

    const money = (value) => window.ui.money(value, state.data.currency);

    /** Amount with its sign, for a change. */
    function signed(value) {
        return value > 0 ? `+${money(value)}` : money(value);
    }

    /** Percentage in the language of the page, with its sign when asked. */
    function percent(value, withSign = false) {
        const text = new Intl.NumberFormat(window.i18n.locale, { maximumFractionDigits: 1, signDisplay: withSign ? "exceptZero" : "auto" }).format(value);
        return window.i18n.lang === "fr" ? `${text} %` : `${text}%`;
    }

    /** "2026-03" as "mars 2026" or "mars"; a year key stays as it is. */
    function monthLabel(key, style = "short", withYear = true) {
        if (key.length === 4) return key;
        const [year, month] = key.split("-").map(Number);
        return new Intl.DateTimeFormat(window.i18n.locale, { month: style, ...(withYear ? { year: "numeric" } : {}) }).format(new Date(year, month - 1, 1));
    }

    /**
     * A table of the sheet.
     * @param {Array<[string, boolean?]>} columns label, and true for a column of amounts
     * @param {Array<{cells: Array<string|Node>, class?: string}>} rows
     * @param {Array<string>} [total] last line
     */
    function table(columns, rows, total) {
        const line = (cells, name = "", tag = "td") => h("tr", { class: name }, ...cells.map((cell, index) =>
            h(tag, { class: columns[index][1] ? "amount" : "" }, cell ?? "")));
        return h("table", {},
            h("thead", {}, h("tr", {}, ...columns.map(([label, numeric]) => h("th", { scope: "col", class: numeric ? "amount" : "" }, label)))),
            h("tbody", {}, ...rows.map((row) => line(row.cells, row.class))),
            total ? h("tfoot", {}, line(total)) : null);
    }

    /** A zone of the sheet: its heading and its content. */
    function zone(name, ...content) {
        return h("section", { class: `review-zone review-${name}` }, h("h2", {}, zoneLabel(name)), ...content);
    }

    const nothing = (text) => h("p", { class: "review-empty" }, text);

    // ---- Charts ----

    /** Round steps of an axis that covers [low, high]: about four of them. */
    function ticks(low, high) {
        const span = high - low || Math.abs(high) || 1;
        const raw = span / 4;
        const power = 10 ** Math.floor(Math.log10(raw));
        const step = [1, 2, 2.5, 5, 10].map((factor) => factor * power).find((value) => value >= raw);
        const values = [];
        for (let value = Math.floor(low / step) * step; value < high + step; value += step) values.push(Math.round(value * 100) / 100);
        return values;
    }

    /** "12,5 k" on the axes. */
    const compact = (value) => new Intl.NumberFormat(window.i18n.locale, { notation: "compact", maximumFractionDigits: 1 }).format(value);

    /** The horizontal lines of a chart with their values; returns the scale. */
    function drawAxis(svg, low, high, box) {
        const steps = ticks(low, high);
        const [first, last] = [steps[0], steps[steps.length - 1]];
        const y = (value) => box.bottom - ((value - first) / (last - first || 1)) * (box.bottom - box.top);
        for (const value of steps) {
            svg.append(
                s("line", { x1: box.left, x2: box.right, y1: y(value), y2: y(value), class: value === 0 ? "axis" : "grid" }),
                s("text", { x: box.left - 6, y: y(value) + 3, "text-anchor": "end" }, compact(value)));
        }
        return y;
    }

    /** Net worth day by day, as steps: it stays the same between two operations. */
    function worthChart(points) {
        const box = { left: 48, right: 690, top: 14, bottom: 180 };
        const svg = s("svg", { viewBox: "0 0 700 204", role: "img", "aria-label": t("Évolution du patrimoine") });
        const values = points.map((point) => point.total);
        const y = drawAxis(svg, Math.min(...values), Math.max(...values), box);
        const days = points.map((point) => Date.parse(`${point.date}T00:00:00Z`));
        const [from, to] = [days[0], days[days.length - 1]];
        const x = (day) => box.left + ((day - from) / (to - from || 1)) * (box.right - box.left);
        let path = `M${x(days[0]).toFixed(1)} ${y(values[0]).toFixed(1)}`;
        for (let index = 1; index < days.length; index += 1) path += `H${x(days[index]).toFixed(1)}V${y(values[index]).toFixed(1)}`;
        const months = [];
        for (const day = new Date(from); day.getTime() <= to; day.setUTCMonth(day.getUTCMonth() + 1, 1)) {
            if (day.getUTCDate() === 1) months.push(new Date(day));
        }
        const every = Math.ceil(months.length / 12);
        months.filter((_, index) => index % every === 0).forEach((day) => {
            const key = day.toISOString().slice(0, 7);
            svg.append(s("text", { x: x(day.getTime()), y: 197, "text-anchor": "middle" }, monthLabel(key, "short", months.length > 12)));
        });
        svg.append(s("path", { d: path, class: "line", stroke: BLUE }));
        return svg;
    }

    /** Income and expenses side by side, one pair by month (or by year). */
    function monthsChart(months) {
        const box = { left: 48, right: 690, top: 14, bottom: 180 };
        const svg = s("svg", { viewBox: "0 0 700 204", role: "img", "aria-label": t("Revenus et dépenses par mois") });
        const values = months.flatMap((month) => [month.income, month.expense]);
        const y = drawAxis(svg, Math.min(0, ...values), Math.max(...values, 1), box);
        const slot = (box.right - box.left) / months.length;
        const width = Math.min(18, slot * 0.36);
        const every = Math.ceil(months.length / 12);
        months.forEach((month, index) => {
            const middle = box.left + slot * (index + 0.5);
            [[month.income, middle - width - 1, BLUE], [month.expense, middle + 1, ORANGE]].forEach(([value, left, fill]) => {
                const [top, bottom] = [Math.min(y(value), y(0)), Math.max(y(value), y(0))];
                if (bottom - top > 0.2) svg.append(s("rect", { x: left.toFixed(1), y: top.toFixed(1), width: width.toFixed(1), height: (bottom - top).toFixed(1), rx: 2, fill }));
            });
            if (index % every === 0) svg.append(s("text", { x: middle.toFixed(1), y: 197, "text-anchor": "middle" }, monthLabel(month.key, "short", false)));
        });
        return svg;
    }

    /** Legend of the income and expense bars. */
    function legend() {
        const entry = (color, label) => h("span", {}, s("svg", { viewBox: "0 0 10 10", class: "swatch", "aria-hidden": "true" }, s("rect", { width: 10, height: 10, rx: 2, fill: color })), label);
        return h("p", { class: "review-legend" }, entry(BLUE, t("Revenus")), entry(ORANGE, t("Dépenses")));
    }

    /** Bar of a share of the total, in a cell. */
    function shareBar(share, color) {
        const width = Math.max(0, Math.min(100, share ?? 0));
        return s("svg", { viewBox: "0 0 100 8", class: "share", preserveAspectRatio: "none", "aria-hidden": "true" }, s("rect", { width: width.toFixed(1), height: 8, fill: color }));
    }

    // ---- Zones ----

    /** Whether the period of the year before is shown. */
    const comparing = () => state.options.compare && state.data.compare !== null;

    /** Change against the year before, under a figure. */
    function against(now, before) {
        if (!comparing()) return null;
        const difference = now - before;
        const rate = before ? ` (${percent((difference / Math.abs(before)) * 100, true)})` : "";
        return h("span", { class: "review-before" }, `${signed(difference)}${rate} ${t("sur un an")}`);
    }

    function keyZone({ key, explained }) {
        const tile = (label, value, more) => h("div", { class: "review-tile" }, h("span", { class: "review-label" }, label), h("strong", {}, value), more);
        const before = key.before ?? {};
        const parts = [
            [t("Revenus moins dépenses"), explained.left],
            ...(explained.gains ? [[t("Plus ou moins-values des titres"), explained.gains]] : []),
            ...(Math.abs(explained.other) >= 0.01 ? [[t("Autres mouvements"), explained.other]] : []),
        ];
        return zone("key",
            h("div", { class: "review-tiles" },
                tile(t("Patrimoine à la fin"), money(key.net_worth_end), h("span", { class: "review-before" }, t("{change} sur la période", { change: signed(key.change) }))),
                tile(t("Revenus"), money(key.income), against(key.income, before.income)),
                tile(t("Dépenses"), money(key.expense), against(key.expense, before.expense)),
                tile(t("Reste"), money(key.left), key.left_rate === null ? null : h("span", { class: "review-before" }, t("{percent} des revenus", { percent: percent(key.left_rate) })))),
            h("h3", {}, t("Pourquoi le patrimoine a changé")),
            table([[t("Origine")], [t("Montant"), true]], parts.map(([label, value]) => ({ cells: [label, signed(value)] })), [t("Variation du patrimoine"), signed(key.change)]),
            Math.abs(explained.other) >= 0.01 && h("p", { class: "review-hint" },
                t("Autres mouvements : ni revenu ni dépense. Par exemple un virement vers un compte non compté ici, le capital d'un crédit, ou un compte ouvert avec un solde.")));
    }

    function worthZone({ net_worth: worth }) {
        const columns = [[state.options.accounts ? t("Compte") : t("Disponibilité")], [t("Au début"), true], [t("À la fin"), true], [t("Variation"), true]];
        const cells = (label, row) => [label, money(row.start), money(row.end), signed(row.change)];
        const rows = worth.groups.flatMap((group) => {
            const accounts = state.options.accounts ? worth.accounts.filter((account) => account.group === group.group) : [];
            return [
                { cells: cells(groupLabel(group.group), group), class: accounts.length ? "group" : "" },
                ...accounts.map((account) => ({ cells: cells(account.name, account), class: "child" })),
            ];
        });
        if (!rows.length) return zone("worth", nothing(t("Aucun compte sur cette période.")));
        return zone("worth", worthChart(worth.points), table(columns, rows, cells(t("Total"), worth)));
    }

    /** Months of the period, or its years when it is long. */
    function monthRows(months) {
        if (months.length <= MAX_MONTHS) return months;
        const years = new Map();
        for (const month of months) {
            const key = month.key.slice(0, 4);
            const year = years.get(key) ?? { key, income: 0, expense: 0 };
            year.income += month.income;
            year.expense += month.expense;
            years.set(key, year);
        }
        return [...years.values()];
    }

    function cashflowZone({ cashflow, key }) {
        const months = monthRows(cashflow.months);
        if (!cashflow.income.total && !cashflow.expense.total) return zone("cashflow", nothing(t("Aucune opération sur cette période.")));
        return zone("cashflow", legend(), monthsChart(months),
            table([[t("Mois")], [t("Revenus"), true], [t("Dépenses"), true], [t("Reste"), true]],
                months.map((month) => ({ cells: [monthLabel(month.key, "long"), money(month.income), money(month.expense), signed(month.income - month.expense)] })),
                [t("Total"), money(key.income), money(key.expense), signed(key.left)]));
    }

    /** Income or expenses by category, with their share and the year before. */
    function categoryTable(side, title, color) {
        const rows = side.rows.filter((row) => row.level === 0 || state.options.details).filter((row) => row.total || (comparing() && row.compare_total));
        if (!rows.length) return [];
        const columns = [[title], [t("Montant"), true], [t("Part"), true], [""], ...(comparing() ? [[t("Un an avant"), true], [t("Écart"), true]] : [])];
        const difference = (row) => (comparing() ? [money(row.compare_total), signed(row.total - row.compare_total)] : []);
        return [table(columns, rows.map((row) => ({
            class: row.level ? "child" : "",
            cells: [row.key === "uncat" ? t("Non catégorisé") : row.label, money(row.total), row.share === null ? "" : percent(row.share), row.level ? "" : shareBar(row.share, color), ...difference(row)],
        })), [t("Total"), money(side.total), "", "", ...difference(side)])];
    }

    function categoriesZone({ cashflow }) {
        const tables = [...categoryTable(cashflow.expense, t("Dépenses"), ORANGE), ...categoryTable(cashflow.income, t("Revenus"), BLUE)];
        return zone("categories", ...(tables.length ? tables : [nothing(t("Aucune opération sur cette période."))]));
    }

    function largestZone({ largest }) {
        if (!largest.length) return zone("largest", nothing(t("Aucune dépense sur cette période.")));
        return zone("largest", table([[t("Date")], [t("Libellé")], [t("Catégorie")], [t("Compte")], [t("Montant"), true]],
            largest.map((row) => ({ cells: [window.ui.date(row.date), row.payee, row.category ?? "", row.account, money(row.amount)] }))));
    }

    function subscriptionsZone({ subscriptions }) {
        if (!subscriptions.items.length) return zone("subscriptions", nothing(t("Aucun paiement suivi. Choisissez ceux à suivre dans l'onglet Abonnements.")));
        const { rhythmLabel, evolutionText } = window.subscriptionsUi;
        return zone("subscriptions",
            table([[t("Nom")], [t("Rythme")], [t("Prix"), true], [t("Par an"), true], [t("Évolution")]],
                subscriptions.items.map((item) => ({ cells: [
                    item.name, rhythmLabel(item.rhythm),
                    item.steady ? window.ui.money(item.amount, item.currency) : t("env. {amount}", { amount: window.ui.money(item.amount, item.currency) }),
                    window.ui.money(item.yearly, item.currency), evolutionText(item)] }))),
            ...subscriptions.totals.map((total) => h("p", { class: "review-sum" }, t("Total : {yearly} par an, soit {monthly} par mois.", {
                yearly: window.ui.money(total.yearly, total.currency), monthly: window.ui.money(total.monthly, total.currency) }))));
    }

    function placementsZone({ placements }) {
        if (!placements.accounts.length) return zone("placements", nothing(t("Aucun compte de titres sur cette période.")));
        return zone("placements", table(
            [[t("Compte")], [t("Valeur"), true], [t("Plus-value depuis l'achat"), true], [t("Rendement annuel"), true], [t("Gain sur la période"), true]],
            placements.accounts.map((row) => ({ cells: [row.name, money(row.total), row.plus_value === null ? "" : signed(row.plus_value),
                row.annual_return === null ? "" : percent(row.annual_return, true), signed(row.period_gain)] })),
            [t("Total"), money(placements.total), "", "", signed(placements.period_gain)]),
        h("p", { class: "review-hint" }, t("Les performances passées ne disent rien des performances futures.")));
    }

    function loansZone({ loans }) {
        if (!loans.items.length) return zone("loans", nothing(t("Aucun crédit sur cette période.")));
        return zone("loans", table(
            [[t("Crédit")], [t("Reste à rembourser"), true], [t("Déjà remboursé"), true], [t("Capital remboursé sur la période"), true], [t("Intérêts et assurance"), true], [t("Échéance"), true], [t("Fin")]],
            loans.items.map((row) => ({ cells: [row.share < 1 ? t("{name} (compté à {percent})", { name: row.name, percent: percent(row.share * 100) }) : row.name,
                money(row.remaining), percent(row.paid_ratio), money(row.repaid), money(row.interest), row.installment === null ? "" : money(row.installment),
                row.end_date ? window.ui.date(row.end_date) : ""] }))));
    }

    const DRAW = { key: keyZone, worth: worthZone, cashflow: cashflowZone, categories: categoriesZone, largest: largestZone, subscriptions: subscriptionsZone, placements: placementsZone, loans: loansZone };

    /** Default title: "Bilan 2025" for a whole year or the current one, else "Bilan". */
    function defaultTitle() {
        const { from, to } = dates();
        const year = from.endsWith("-01-01") && from.slice(0, 4) === to.slice(0, 4);
        return year && (to.endsWith("-12-31") || state.options.period === "year") ? t("Bilan {year}", { year: from.slice(0, 4) }) : t("Bilan");
    }

    /** Whose accounts the figures cover, under the title. */
    function whoText() {
        const { who } = state.options;
        if (who === "with") return t("Tous les comptes, avec ceux suivis à part");
        if (who.startsWith("person:")) return t("Comptes de {name}", { name: state.persons.find((person) => `person:${person.id}` === who)?.name ?? "" });
        return t("Mes comptes, sans ceux suivis à part");
    }

    /** Draw the sheet from the data and the options. */
    function draw() {
        const { data, options } = state;
        const sheet = document.getElementById("review-sheet");
        if (!data) return;
        const notes = [
            t("Établi le {date} avec NovaCompte.", { date: window.ui.date(todayIso()) }),
            data.other_currencies.length ? t("Les comptes en {currencies} ne sont pas comptés.", { currencies: data.other_currencies.join(", ") }) : "",
            comparing() ? t("Comparaison avec la période du {from} au {to}.", { from: window.ui.date(data.compare.start), to: window.ui.date(data.compare.end) }) : "",
        ].filter(Boolean);
        sheet.replaceChildren(
            h("header", { class: "review-title" },
                h("h1", {}, options.title.trim() || defaultTitle()),
                h("p", {}, `${t("Du {from} au {to}", { from: window.ui.date(data.start), to: window.ui.date(data.end) })}. ${whoText()}.`),
                h("p", { class: "review-hint" }, notes.join(" ")),
                options.note.trim() ? h("p", { class: "review-note" }, options.note.trim()) : null),
            ...ZONES.filter((name) => !options.hidden.includes(name)).map((name) => DRAW[name](data)));
    }

    // ---- Options and loading ----

    function todayIso() {
        const now = new Date();
        return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
    }

    /** First and last day of the period asked for. */
    function dates() {
        const { period, from, to } = state.options;
        return period === "custom" ? { from, to } : window.periods.range(period);
    }

    /** Ask the figures and draw the sheet. */
    async function load() {
        const seq = ++state.seq;
        const sheet = document.getElementById("review-sheet");
        const { from, to } = dates();
        if (!from || !to) return;
        const { who } = state.options;
        const choice = who.startsWith("person:") ? { person_ids: [Number(who.slice(7))] } : { tracked: who };
        sheet.setAttribute("aria-busy", "true");
        // The sheet on screen keeps its figures and its titles while waiting: a box ticked meanwhile must
        // not draw the old figures under the new choice.
        state.data = null;
        try {
            const data = await window.activity.track(window.api.review({ date_from: from, date_to: to, ...choice }), t("Calcul du bilan..."));
            if (seq !== state.seq) return;
            state.data = data;
            draw();
        } catch (error) {
            if (seq === state.seq) window.ui.loadError(sheet, t("Impossible de calculer le bilan"), error, load);
        } finally {
            if (seq === state.seq) sheet.removeAttribute("aria-busy");
        }
    }

    /** Change options, keep them, then load again or only draw. */
    function change(options, reload = false) {
        Object.assign(state.options, options);
        window.api.savePreference(PREFERENCE, JSON.stringify(state.options));
        if (reload) load();
        else draw();
    }

    let fieldSeq = 0;

    function field(label, input) {
        input.id = `review-field-${++fieldSeq}`;
        return h("div", { class: "field" }, h("label", { for: input.id }, label), input);
    }

    function choice(choices, value, onchange) {
        const node = h("select", { onchange: () => onchange(node.value) }, ...choices.map(([key, label]) => h("option", { value: key }, label)));
        node.value = value;
        return node;
    }

    function check(label, checked, onchange) {
        const input = h("input", { type: "checkbox", checked, onchange: () => onchange(input.checked) });
        return h("label", { class: "check" }, input, ` ${label}`);
    }

    /** Draw the options panel. */
    function drawOptions() {
        const { options } = state;
        const custom = options.period === "custom";
        const day = (name) => h("input", { type: "date", value: options[name], onchange: (event) => change({ [name]: event.target.value }, true) });
        const print = h("button", { type: "button", class: "primary", onclick: () => window.print() }, window.ui.icon("printer"), t("Imprimer ou enregistrer en PDF"));
        const who = [["without", t("Mes comptes")], ["with", t("Avec les comptes suivis à part")], ...state.persons.map((person) => [`person:${person.id}`, person.name])];
        document.getElementById("review-form").replaceChildren(
            h("div", { class: "form-grid" },
                field(t("Période"), choice(PERIODS.map((period) => [period, periodLabel(period)]), options.period, (period) => {
                    // A custom range starts from the dates shown, ready to be adjusted.
                    const shown = dates();
                    change(period === "custom" ? { period, from: shown.from, to: shown.to } : { period }, true);
                    drawOptions();
                })),
                custom && field(t("Du"), day("from")), custom && field(t("Au"), day("to")),
                field(t("Comptes"), choice(who, options.who, (value) => change({ who: value }, true))),
                field(t("Titre"), h("input", { type: "text", maxLength: 100, value: options.title, placeholder: defaultTitle(), oninput: (event) => change({ title: event.target.value }) })),
                field(t("Note en tête"), h("input", { type: "text", maxLength: 500, value: options.note, oninput: (event) => change({ note: event.target.value }) }))),
            h("fieldset", { class: "review-choices" }, h("legend", {}, t("Zones à montrer")),
                ...ZONES.map((name) => check(zoneLabel(name), !options.hidden.includes(name), (shown) =>
                    change({ hidden: shown ? options.hidden.filter((item) => item !== name) : [...options.hidden, name] })))),
            h("fieldset", { class: "review-choices" }, h("legend", {}, t("Détails")),
                check(t("Comparer à l'année d'avant"), options.compare, (compare) => change({ compare })),
                check(t("Sous-catégories"), options.details, (details) => change({ details })),
                check(t("Détail par compte"), options.accounts, (accounts) => change({ accounts }))),
            h("div", { class: "toolbar" }, print, h("span", { class: "hint review-privacy" }, t("Les montants sont masqués : ils le seront aussi sur le papier."))));
    }

    /** Keep only known values of a saved choice: it may come from another version. */
    function readPreference(text) {
        try {
            const saved = JSON.parse(text);
            const known = Object.fromEntries(Object.entries(saved ?? {}).filter(([key, value]) => key in DEFAULTS && typeof value === typeof DEFAULTS[key]));
            Object.assign(state.options, known);
            if (!PERIODS.includes(state.options.period)) state.options.period = DEFAULTS.period;
            state.options.hidden = Array.isArray(state.options.hidden) ? state.options.hidden.filter((name) => ZONES.includes(name)) : [];
        } catch {
            // An unreadable preference: the default options stay.
        }
    }

    /** Show the view: the options once, the figures at each display (an import made elsewhere must show). */
    async function show() {
        if (!state.ready) {
            const [saved, persons] = await Promise.all([
                window.api.getSetting(PREFERENCE).catch(() => null), window.api.listPersons().catch(() => [])]);
            state.persons = persons;
            if (saved?.value) readPreference(saved.value);
            if (state.options.who.startsWith("person:") && !persons.some((person) => `person:${person.id}` === state.options.who)) state.options.who = "without";
            state.ready = true;
        }
        drawOptions();
        await load();
    }

    window.reviewUi = { show };
})();

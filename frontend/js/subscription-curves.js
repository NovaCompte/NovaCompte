/**
 * "Courbes" card of the Abonnements tab: what the followed payments cost over time (window.subscriptionCurves).
 *
 * The figures come from the payments already sent with the overview (five years at most), so nothing is asked to the
 * server. One point a month: the price in force, brought back to a month to compare a yearly payment with a monthly
 * one, or as paid. With nothing ticked, the card shows the total, cancelled payments included: without them, the past
 * would look cheaper than it was.
 */
(function (root) {
    const t = (...args) => root.t(...args);

    /** Days, payments a year and months covered by one payment, for each rhythm (backend/services/recurring.py). */
    const RHYTHMS = {
        weekly: { days: 7, perYear: 52, months: 1 }, monthly: { days: 30.44, perYear: 12, months: 1 },
        bimonthly: { days: 60.88, perYear: 6, months: 2 }, quarterly: { days: 91.31, perYear: 4, months: 3 },
        semiannual: { days: 182.62, perYear: 2, months: 6 }, yearly: { days: 365.25, perYear: 1, months: 12 },
    };
    /** Longest gap between two payments, in periods, still covered by the first: a fixed price may skip some, a bill not. */
    const STEADY_GAP = 3.2;
    const BILL_GAP = 1.4;
    /** Months sent by the server (HISTORY_DAYS). */
    const MOST_MONTHS = 60;
    /** Colours of the application that can be told apart. The curves after them take the same ones, dashed. */
    const COLOURS = 8;
    const MOST_CURVES = 2 * COLOURS;
    /** Dashes of the second set of curves, and the width of the legend line they fit in (Chart.js draws it both ways). */
    const DASH = [6, 4];
    const LEGEND_LINE = 18;
    const PERIODS = ["12", "36", "60", "custom"];
    const SETTING = "ui.subscriptions_curves";

    // ---- Figures ----

    /** Number of the month of an ISO date, so that months can be counted. */
    const monthOf = (day) => Number(day.slice(0, 4)) * 12 + Number(day.slice(5, 7)) - 1;
    const daysBetween = (first, second) => (Date.parse(second) - Date.parse(first)) / 86400000;
    const cents = (value) => Math.round(value * 100) / 100;

    /**
     * Price in force at the end of a month: the one of the last payment, as long as it covers the month.
     * @param {object} item a payment of the overview, its payments the latest first
     * @param {number} month
     * @returns {number|null} null before the first payment, in a break and after the last one
     */
    function priceAt(item, month) {
        const index = item.payments.findIndex((payment) => monthOf(payment.date) <= month);
        if (index < 0) return null;
        const { date, amount } = item.payments[index];
        const rhythm = RHYTHMS[item.rhythm];
        const next = item.payments[index - 1];
        const goesOn = next
            ? daysBetween(date, next.date) <= rhythm.days * (item.steady ? STEADY_GAP : BILL_GAP)
            : ["ok", "late"].includes(item.state);
        return goesOn || month - monthOf(date) < rhythm.months ? amount : null;
    }

    /** The price at a month, brought back to a month: 69.90 a year is 5.83. */
    function costAt(item, month) {
        const price = priceAt(item, month);
        return price === null ? null : cents((price * RHYTHMS[item.rhythm].perYear) / 12);
    }

    /** What was really paid in a month. */
    function paidIn(item, month) {
        return item.payments.reduce((sum, payment) => (monthOf(payment.date) === month ? sum + payment.amount : sum), 0);
    }

    /** Sum of several payments at each month; null before the very first payment. */
    function totalOf(items, months, valueAt) {
        const first = Math.min(...items.flatMap((item) => item.payments.slice(-1).map((payment) => monthOf(payment.date))));
        return months.map((month) => (month < first ? null : cents(items.reduce((sum, item) => sum + (valueAt(item, month) ?? 0), 0))));
    }

    /**
     * Months to show, whole ones: dates only choose the first and the last.
     * @param {{period: string, from: string, to: string}} view
     * @param {string} today ISO date
     * @returns {number[]} empty when the dates are missing or the wrong way round
     */
    function monthsShown({ period, from, to }, today) {
        const last = period === "custom" ? Math.min(to ? monthOf(to) : NaN, monthOf(today)) : monthOf(today);
        const first = period === "custom" ? Math.max(from ? monthOf(from) : NaN, monthOf(today) - MOST_MONTHS + 1) : last - Number(period) + 1;
        return last >= first ? Array.from({ length: last - first + 1 }, (_, index) => first + index) : [];
    }

    /** First or last day of a month, as a date field wants it. */
    function dayOf(month, end = false) {
        return new Date(Date.UTC(Math.floor(month / 12), (month % 12) + (end ? 1 : 0), end ? 0 : 1)).toISOString().slice(0, 10);
    }

    /**
     * The saved choices, without what this version does not know.
     * @param {string} text JSON
     * @returns {{open: boolean, period: string, from: string, to: string, mode: "cost"|"paid", shown: (number|null)[]}}
     *     shown: the ticked payments; the place of each is its colour and its line, kept when another one is unticked
     */
    function readView(text) {
        let saved = null;
        try {
            saved = JSON.parse(text);
        } catch (error) {
            // Unreadable: the first choices.
        }
        const day = (value) => (/^\d{4}-\d{2}-\d{2}$/.test(value) ? value : "");
        const shown = Array.isArray(saved?.shown) ? saved.shown.slice(0, MOST_CURVES).map((id) => (Number.isInteger(id) ? id : null)) : [];
        return {
            open: saved?.open === true, period: PERIODS.includes(saved?.period) ? saved.period : "12",
            from: day(saved?.from), to: day(saved?.to), mode: saved?.mode === "paid" ? "paid" : "cost", shown,
        };
    }

    /**
     * What the chart draws.
     * @param {{items: object[], ended: object[], totals: object[]}} data the overview
     * @param {object} view see readView
     * @param {object|null} preview a payment that is not followed, shown alone
     * @param {string} today ISO date
     * @returns {{months: number[], curves: {label: string, currency: string, color: number, values: (number|null)[]}[], total: boolean, left: string[]}}
     *     left: currencies that the total leaves out, since amounts of two currencies are never added up
     */
    function curvesOf(data, view, preview, today) {
        const months = monthsShown(view, today);
        const valueAt = view.mode === "paid" ? priceAt : costAt;
        const chosen = preview ? [[preview, 0]] : view.shown.map((id, color) => [data.items.find((item) => item.id === id), color]).filter(([item]) => item?.payments.length);
        if (chosen.length) {
            const curves = chosen.map(([item, color]) => ({ label: item.name, currency: item.currency, color, values: months.map((month) => valueAt(item, month)) }));
            return { months, curves, total: false, left: [] };
        }
        const all = [...data.items, ...data.ended].filter((item) => item.payments.length);
        const currency = data.totals[0]?.currency ?? all[0]?.currency;
        const counted = all.filter((item) => item.currency === currency);
        if (!counted.length) return { months, curves: [], total: true, left: [] };
        const values = totalOf(counted, months, view.mode === "paid" ? paidIn : costAt);
        return { months, curves: [{ label: t("Total"), currency, color: 0, values }], total: true, left: [...new Set(all.map((item) => item.currency))].filter((other) => other !== currency) };
    }

    // ---- Card ----

    /**
     * The card and what the rows of the lists need from it.
     * @param {{h: function, button: function, idOf: function(object): string, redraw: function(): void}} tools the
     *     builders of subscriptions.js, what tells a payment that is not followed, and what draws the page again
     */
    function create({ h, button, idOf, redraw }) {
        let view = readView("{}");
        let data = null;
        let preview = null;
        let chart = null;
        /** Nodes of the card on the page, null without one. */
        let nodes = null;
        /** Box of each followed payment. */
        const boxes = new Map();

        const save = () => root.api.savePreference(SETTING, JSON.stringify(view));
        const today = () => {
            const now = new Date();
            return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
        };
        const isDrawn = (id) => id !== null && data.items.some((item) => item.id === id);

        /** Put the boxes, the fields and the chart in line with the choices. */
        function refresh() {
            const count = view.shown.filter(isDrawn).length;
            for (const [id, box] of boxes) {
                box.checked = view.shown.includes(id);
                box.disabled = !box.checked && count >= MOST_CURVES;
                box.title = box.disabled ? t("Seize courbes au plus : décochez-en une.") : "";
            }
            if (!nodes) return;
            nodes.node.open = view.open;
            const months = monthsShown(view, today());
            nodes.period.value = view.period;
            nodes.from.value = view.period === "custom" ? view.from : dayOf(months[0]);
            nodes.to.value = view.period === "custom" ? view.to : dayOf(months.at(-1), true);
            for (const [mode, node] of Object.entries(nodes.modes)) {
                node.className = mode === view.mode ? "active" : "";
                node.setAttribute("aria-pressed", String(mode === view.mode));
            }
            nodes.clear.hidden = !preview && !count;
            draw();
        }

        /** One sentence that says what the lines are. */
        function captionOf({ months, curves, total, left }) {
            if (!months.length) return t("Choisissez une date de début avant la date de fin.");
            if (!curves.length) return "";
            const parts = [];
            if (total) {
                parts.push(view.mode === "paid" ? t("Total payé chaque mois, paiements suivis et résiliés.") : t("Total des paiements suivis et résiliés, ramené au mois."));
                if (view.mode === "paid" && months.at(-1) === monthOf(today())) parts.push(t("Le mois en cours n'est pas terminé."));
                if (left.length) parts.push(t("Les paiements en {currencies} n'y sont pas.", { currencies: left.join(", ") }));
                if (data.items.length) parts.push(t("Cochez des paiements suivis pour voir leur courbe."));
            } else {
                parts.push(view.mode === "paid" ? t("Dernier prix payé.") : t("Prix ramené au mois : un paiement annuel compte pour un douzième."));
                if (preview) parts.push(t("{name} n'est pas suivi : sa courbe s'affiche seule.", { name: preview.name }));
            }
            return parts.join(" ");
        }

        /** Draw the chart, only when the card is open: a folded card has no size. */
        function draw() {
            chart?.destroy();
            chart = null;
            if (!view.open) return;
            const drawn = curvesOf(data, view, preview, today());
            const caption = captionOf(drawn);
            nodes.caption.textContent = caption;
            const { months, curves } = drawn;
            nodes.plot.hidden = !months.length || !curves.length;
            // A long legend and a long tooltip need more room.
            nodes.plot.className = curves.length > COLOURS ? "curves-plot tall" : "curves-plot";
            if (nodes.plot.hidden || typeof Chart === "undefined") return;
            nodes.canvas.setAttribute("aria-label", `${curves.map((curve) => curve.label).join(", ")}. ${caption}`);
            const theme = root.ui.chartTheme();
            const options = root.ui.chartOptions(theme, { legend: curves.length > 1 || !drawn.total });
            options.scales.y.beginAtZero = true;
            const dashed = curves.some((curve) => curve.color >= COLOURS);
            if (dashed) Object.assign(options.plugins.legend.labels, { usePointStyle: false, boxWidth: LEGEND_LINE, boxHeight: 0 });
            // Hollow marks stand for the dashed lines, which a mark cannot show.
            options.plugins.tooltip.callbacks.labelColor = ({ dataset }) => ({ borderColor: dataset.borderColor, backgroundColor: dataset.borderDash.length ? theme.surface : dataset.borderColor, borderWidth: 2 });
            options.plugins.tooltip.callbacks.label = ({ dataset, parsed }) => `${dataset.label}: ${parsed.y === null ? "-" : root.ui.money(parsed.y, dataset.currency)}`;
            const label = new Intl.DateTimeFormat(root.i18n.locale, { month: "short", year: "numeric", timeZone: "UTC" });
            const alone = ({ dataset, dataIndex }) => (dataset.data[dataIndex - 1] ?? dataset.data[dataIndex + 1] ?? null) === null;
            const mixed = new Set(curves.map((curve) => curve.currency)).size > 1;
            chart = new Chart(nodes.canvas, {
                type: "line",
                data: {
                    labels: months.map((month) => label.format(new Date(dayOf(month)))),
                    datasets: curves.map(({ label: name, currency, color, values }) => ({
                        // Steps change halfway between two months: the last month would otherwise have no width.
                        label: mixed ? `${name} (${currency})` : name, currency, data: values, stepped: "middle", borderWidth: 2,
                        borderColor: theme.series[color % COLOURS], backgroundColor: theme.series[color % COLOURS],
                        borderDash: color < COLOURS ? [] : DASH,
                        // A month between two breaks has no line: its point is then the only trace of it.
                        pointRadius: (context) => (alone(context) ? 3 : 0), pointHoverRadius: 4,
                    })),
                },
                options,
            });
        }

        /** Change the choices, keep them in the base and draw. */
        function change(changes) {
            Object.assign(view, changes);
            save();
            refresh();
        }

        /** A labelled field on one line. */
        const field = (label, input) => h("label", { class: "curves-field" }, h("span", {}, label), input);

        /**
         * Build the card for a new overview; null when nothing is followed, cancelled or looked at.
         * Called before the lists, which then register their boxes: sync() ends the drawing.
         */
        function card(overview) {
            data = overview;
            boxes.clear();
            nodes = null;
            if (preview) preview = [...data.proposals, ...data.ended, ...data.dismissed].find((item) => idOf(item) === idOf(preview)) ?? null;
            if (!preview && !data.items.length && !data.ended.length) return null;
            const period = h("select", { onchange: () => {
                // Free dates start from those on the screen.
                change({ period: period.value, from: from.value, to: to.value });
            } }, h("option", { value: "12" }, t("12 mois")), h("option", { value: "36" }, t("3 ans")), h("option", { value: "60" }, t("5 ans")), h("option", { value: "custom" }, t("Dates libres")));
            const dates = () => change({ period: "custom", from: from.value, to: to.value });
            const limits = { min: dayOf(monthOf(today()) - MOST_MONTHS + 1), max: dayOf(monthOf(today()), true) };
            const from = h("input", { type: "date", ...limits, onchange: dates });
            const to = h("input", { type: "date", ...limits, onchange: dates });
            const mode = (key, label) => h("button", { type: "button", onclick: () => change({ mode: key }) }, label);
            const modes = { cost: mode("cost", t("Par mois")), paid: mode("paid", t("Prix payé")) };
            const clear = button(t("Tout décocher"), () => {
                preview = null;
                change({ shown: [] });
            }, { class: "small" });
            const canvas = h("canvas", { role: "img" });
            const plot = h("div", { class: "curves-plot" }, canvas);
            const caption = h("p", { class: "hint curves-caption" });
            const node = h("details", { class: "card", id: "subscriptions-curves", open: view.open }, h("summary", {}, t("Courbes")),
                h("div", { class: "curves-tools" }, field(t("Période"), period), field(t("Du"), from), field(t("Au"), to),
                    h("div", { class: "view-switch", role: "group", "aria-label": t("Montants de la courbe") }, modes.cost, modes.paid), clear),
                plot, caption);
            node.addEventListener("toggle", () => {
                if (node.open === view.open) return; // also fired when the card is drawn open
                change({ open: node.open });
            });
            nodes = { node, period, from, to, modes, clear, canvas, plot, caption };
            return node;
        }

        /** Box that shows the curve of a followed payment with the others. */
        function box(item) {
            const input = h("input", { type: "checkbox", class: "curves-box", "aria-label": t("Ajouter {name} aux courbes", { name: item.name }), disabled: !item.payments.length });
            input.addEventListener("change", () => {
                preview = null;
                const shown = view.shown.map((id) => (id === item.id ? null : id));
                if (input.checked) {
                    // The first free colour, or the one of a payment that the page no longer shows.
                    const free = shown.findIndex((id) => !isDrawn(id));
                    shown[free < 0 ? shown.length : free] = item.id;
                }
                while (shown.length && shown.at(-1) === null) shown.pop();
                change({ shown, ...(input.checked && { open: true }) });
            });
            if (item.payments.length) boxes.set(item.id, input);
            return input;
        }

        /** Button of a row: the curve of this payment alone. */
        function show(item) {
            const followed = item.status === "active";
            preview = followed ? null : item;
            change({ open: true, ...(followed && { shown: [item.id] }) });
            if (!nodes) redraw();
            nodes.node.scrollIntoView?.({ block: "nearest" });
        }

        /** Take the choices read from the base. */
        function restore(text) {
            view = readView(text);
            if (data) refresh();
        }

        root.api.loadPreference(SETTING, restore);
        document.addEventListener("theme:changed", () => { if (nodes) draw(); });
        return { card, box, show, sync: refresh };
    }

    root.subscriptionCurves = { create, readView, curvesOf, dayOf };
})(window);

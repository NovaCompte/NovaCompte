/**
 * Curves of the Abonnements tab: what the followed payments cost over time (window.subscriptionCurves).
 *
 * The figures come from the payments already sent with the overview (five years at most), so nothing is asked to the
 * server. One point a month: the price in force, brought back to a month to compare a yearly payment with a monthly
 * one, or as paid. With no payment chosen, the curve is the total, cancelled payments included: without them, the past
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
     * @returns {{period: string, from: string, to: string, mode: "cost"|"paid", shown: (number|null)[]}}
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
            period: PERIODS.includes(saved?.period) ? saved.period : "36",
            from: day(saved?.from), to: day(saved?.to), mode: saved?.mode === "paid" ? "paid" : "cost", shown,
        };
    }

    /**
     * What the chart draws.
     * @param {{items: object[], ended: object[], totals: object[]}} data the overview
     * @param {object} view see readView
     * @param {[object, number][]} chosen payments to draw, each with the place of its colour; empty for the total
     * @param {string} today ISO date
     * @returns {{months: number[], curves: {label: string, currency: string, color: number, values: (number|null)[]}[], total: boolean, left: string[]}}
     *     left: currencies that the total leaves out, since amounts of two currencies are never added up
     */
    function curvesOf(data, view, chosen, today) {
        const months = monthsShown(view, today);
        const valueAt = view.mode === "paid" ? priceAt : costAt;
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

    // ---- On the page ----

    /**
     * The block of the panel that draws the curves, and the boxes of the list that choose them. There is one block at a
     * time: a new one replaces the last.
     * @param {{h: function, button: function}} tools the builders of subscriptions.js
     */
    function create({ h, button }) {
        let view = readView("{}");
        let data = null;
        let chart = null;
        /** What the block shows: a payment, "ticked" for those of the boxes, null for the total. */
        let what = null;
        /** Nodes of the block, null without one. */
        let nodes = null;
        /** Box of each followed payment. */
        const boxes = new Map();

        const save = () => root.api.savePreference(SETTING, JSON.stringify(view));
        const today = () => {
            const now = new Date();
            return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
        };
        const followed = (id) => (id === null ? undefined : data.items.find((item) => item.id === id));
        /** The payments to draw, each with the place of its colour. */
        function chosen() {
            if (what === "ticked") return view.shown.map((id, color) => [followed(id), color]).filter(([item]) => item?.payments.length);
            return what ? [[what, 0]] : [];
        }

        /** Put the boxes, the fields and the chart in line with the choices. */
        function sync() {
            const count = view.shown.filter(followed).length;
            for (const [id, box] of boxes) {
                box.checked = view.shown.includes(id);
                box.disabled = !box.checked && count >= MOST_CURVES;
                box.title = box.disabled ? t("Seize courbes au plus : décochez-en une.") : "";
            }
            if (!nodes) return;
            nodes.mode.value = view.mode;
            for (const [period, node] of nodes.periods) {
                node.className = period === view.period ? "active" : "";
                node.setAttribute("aria-pressed", String(period === view.period));
            }
            nodes.dates.hidden = view.period !== "custom";
            nodes.from.value = view.from;
            nodes.to.value = view.to;
            nodes.clear.hidden = what !== "ticked" || !count;
            draw();
        }

        /** One sentence that says what the lines are, "" when they speak for themselves. */
        function captionOf({ months, curves, total, left }) {
            if (!months.length) return t("Choisissez une date de début avant la date de fin.");
            if (!curves.length) return "";
            const paid = view.mode === "paid";
            if (!total) {
                if (paid) return what === "ticked" ? t("Dernier prix payé.") : "";
                return what === "ticked" || what.rhythm !== "monthly" ? t("Prix ramené au mois : un paiement annuel compte pour un douzième.") : "";
            }
            return [
                paid ? t("Total payé chaque mois, paiements suivis et résiliés.") : t("Total des paiements suivis et résiliés, ramené au mois."),
                paid && months.at(-1) === monthOf(today()) && t("Le mois en cours n'est pas terminé."),
                left.length > 0 && t("Les paiements en {currencies} n'y sont pas.", { currencies: left.join(", ") }),
            ].filter(Boolean).join(" ");
        }

        /** Draw the chart; the block must be on the page, since the chart takes its size from it. */
        function draw() {
            chart?.destroy();
            chart = null;
            const drawn = curvesOf(data, view, chosen(), today());
            const caption = captionOf(drawn);
            nodes.caption.textContent = caption;
            nodes.caption.hidden = !caption;
            const { months, curves } = drawn;
            nodes.plot.hidden = !months.length || !curves.length;
            // A long legend and a long tooltip need more room.
            nodes.plot.className = curves.length > COLOURS ? "curves-plot tall" : "curves-plot";
            if (nodes.plot.hidden || typeof Chart === "undefined") return;
            nodes.canvas.setAttribute("aria-label", `${curves.map((curve) => curve.label).join(", ")}. ${caption}`.trim());
            const theme = root.ui.chartTheme();
            const options = root.ui.chartOptions(theme, { legend: what === "ticked" && !drawn.total });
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
            sync();
        }

        /** Choose a period; free dates start from those on the screen. */
        function choosePeriod(period) {
            const months = monthsShown(view, today());
            const dates = period === "custom" && view.period !== "custom" ? { from: dayOf(months[0]), to: dayOf(months.at(-1), true) } : {};
            change({ period, ...dates });
        }

        /**
         * Build the block. sync() draws it, once it is on the page.
         * @param {object|"ticked"|null} shown a payment, those of the boxes, or null for the total
         * @returns {HTMLElement}
         */
        function block(shown) {
            what = shown;
            const mode = h("select", { "aria-label": t("Montants de la courbe"), onchange: () => change({ mode: mode.value }) },
                h("option", { value: "cost" }, t("Par mois")), h("option", { value: "paid" }, t("Prix payé")));
            const labels = { 12: t("1 an"), 36: t("3 ans"), 60: t("5 ans"), custom: t("Dates") };
            const periods = PERIODS.map((period) => [period, h("button", { type: "button", onclick: () => choosePeriod(period) }, labels[period])]);
            const limits = { min: dayOf(monthOf(today()) - MOST_MONTHS + 1), max: dayOf(monthOf(today()), true) };
            const pickDates = () => change({ from: from.value, to: to.value });
            const from = h("input", { type: "date", ...limits, onchange: pickDates });
            const to = h("input", { type: "date", ...limits, onchange: pickDates });
            const field = (label, input) => h("label", { class: "curves-field" }, h("span", {}, label), input);
            const dates = h("div", { class: "curves-tools" }, field(t("Du"), from), field(t("Au"), to));
            const clear = button(t("Tout décocher"), () => change({ shown: [] }), { class: "small" });
            const canvas = h("canvas", { role: "img" });
            const plot = h("div", { class: "curves-plot" }, canvas);
            const caption = h("p", { class: "hint curves-caption" });
            nodes = { mode, periods, dates, from, to, clear, canvas, plot, caption };
            return h("div", { class: "curves", id: "subscriptions-curves" },
                h("div", { class: "curves-tools" }, mode, h("div", { class: "view-switch", role: "group", "aria-label": t("Période") }, ...periods.map(([, node]) => node)), clear),
                dates, plot, caption);
        }

        /** The block leaves the page. */
        function release() {
            chart?.destroy();
            chart = null;
            nodes = null;
        }

        /** Take a new overview; the lists then register their boxes again. */
        function setData(overview) {
            data = overview;
            boxes.clear();
        }

        /** Add the curve of a followed payment to the others, or take it away. */
        function toggle(item) {
            if (!item.payments.length || boxes.get(item.id)?.disabled) return;
            const added = !view.shown.includes(item.id);
            const shown = view.shown.map((id) => (id === item.id ? null : id));
            if (added) {
                // The first free colour, or the one of a payment that the page no longer shows.
                const free = shown.findIndex((id) => !followed(id));
                shown[free < 0 ? shown.length : free] = item.id;
            }
            while (shown.length && shown.at(-1) === null) shown.pop();
            change({ shown });
        }

        /** Box of a followed payment: its curve with the others. */
        function box(item) {
            const input = h("input", { type: "checkbox", class: "curves-box", "aria-label": t("Ajouter {name} aux courbes", { name: item.name }), disabled: !item.payments.length, onchange: () => toggle(item) });
            if (item.payments.length) boxes.set(item.id, input);
            return input;
        }

        root.api.loadPreference(SETTING, (text) => {
            view = readView(text);
            if (data) sync();
        });
        document.addEventListener("theme:changed", () => { if (nodes) draw(); });
        return { setData, block, release, box, toggle, sync };
    }

    root.subscriptionCurves = { create, readView, curvesOf, dayOf };
})(window);

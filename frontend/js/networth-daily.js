/**
 * Net worth day by day (Etats, Patrimoine, step "Jour"): the stepped curve with its zone zoom,
 * and under it the operations of the visible zone, each with the balance after it.
 *
 * reports.js owns the form and the choice between month ends and days; it hands over the result
 * and gets the chart back. The curve and the list come from the same calculation on the server
 * (backend/services/net_worth_daily.py): the last balance listed for a day is the value drawn.
 *
 * Days are handled as UTC midnights, in milliseconds: the axis is a plain numeric one, no date
 * library is needed, and no clock change shifts a day.
 */
(function () {
    "use strict";

    const DAY_MS = 86400000;
    const PAGE_SIZE = 100;
    /** Shortest zone the zoom goes down to, in days. */
    const MIN_ZONE_DAYS = 5;
    /** Room a date label needs under the curve, in pixels. */
    const TICK_WIDTH = 64;

    const state = {
        /** What is shown (see show), kept to draw again when the theme changes. */
        shown: null,
        chart: null,
        /** Zoomed zone, {from, to} in ISO days, null for the whole period. */
        zone: null,
        /** First line of the page listed. */
        offset: 0,
        /** Number of the latest read of the list; an older answer is dropped. */
        listSeq: 0,
        zoomTimer: null,
    };

    const el = (id) => document.getElementById(id);

    // ---- Days ----

    /** Milliseconds of an ISO day (YYYY-MM-DD), at midnight UTC. */
    function dayMs(iso) {
        return Date.parse(`${iso}T00:00:00Z`);
    }

    /** ISO day of a number of milliseconds at midnight UTC. */
    function isoDay(ms) {
        return new Date(ms).toISOString().slice(0, 10);
    }

    /**
     * Give a point to every day: the server only sends the days with a change, and a day in
     * between has the values of the one before. Nothing is interpolated.
     * @param {object} result body of GET /reports/net-worth with step=day
     * @returns {object} the same result, one point per day
     */
    function everyDay(result) {
        const points = [];
        result.points.forEach((point, index) => {
            points.push(point);
            const next = result.points[index + 1];
            if (!next) return;
            const end = dayMs(next.date);
            for (let ms = dayMs(point.date) + DAY_MS; ms < end; ms += DAY_MS) {
                points.push({ ...point, date: isoDay(ms) });
            }
        });
        return { ...result, points };
    }

    /**
     * Whole days inside a zone of the axis, kept inside the period (the zone drawn with the mouse
     * starts and ends anywhere).
     * @param {number} min
     * @param {number} max
     * @param {{date_from: string, date_to: string}} period
     * @returns {{from: string, to: string}}
     */
    function wholeDays(min, max, period) {
        const first = dayMs(period.date_from);
        const last = dayMs(period.date_to);
        const from = Math.min(Math.max(Math.ceil(min / DAY_MS) * DAY_MS, first), last);
        const to = Math.min(Math.max(Math.floor(max / DAY_MS) * DAY_MS, from), last);
        return { from: isoDay(from), to: isoDay(to) };
    }

    /**
     * Dates written under the curve: the closest regular step that fits (days, then starts of
     * month, then starts of year), so a zoom goes from years down to days.
     * @param {number} min
     * @param {number} max
     * @param {number} count most labels that fit
     * @returns {{value: number, label: string}[]}
     */
    function dateTicks(min, max, count) {
        const two = (number) => String(number).padStart(2, "0");
        const days = (step) => {
            const ticks = [];
            for (let ms = Math.ceil(min / DAY_MS) * DAY_MS; ms <= max; ms += step * DAY_MS) {
                const day = new Date(ms);
                ticks.push({ value: ms, label: `${two(day.getUTCDate())}/${two(day.getUTCMonth() + 1)}` });
            }
            return ticks;
        };
        const months = (step) => {
            const ticks = [];
            const start = new Date(min);
            // From the first month of its year that is a multiple of the step.
            for (let month = 0; ; month += step) {
                const ms = Date.UTC(start.getUTCFullYear(), month, 1);
                if (ms > max) return ticks;
                const day = new Date(ms);
                const label = step >= 12 ? String(day.getUTCFullYear()) : `${two(day.getUTCMonth() + 1)}/${day.getUTCFullYear()}`;
                if (ms >= min) ticks.push({ value: ms, label });
            }
        };
        const span = (max - min) / DAY_MS;
        const limit = Math.max(count, 2);
        for (const step of [1, 2, 7, 14]) {
            if (span / step < limit) return days(step);
        }
        for (const step of [1, 2, 3, 6, 12, 24, 60]) {
            if (span / 30.4 / step < limit) return months(step);
        }
        return months(120);
    }

    /**
     * Highest and lowest points of a curve between two positions of the axis.
     * @param {{x: number, y: number|null}[]} data
     * @returns {{high: object, low: object}|null} null when the curve is flat or empty there
     */
    function extremes(data, min, max) {
        let high = null;
        let low = null;
        for (const point of data) {
            if (point.y === null || point.x < min || point.x > max) continue;
            if (!high || point.y > high.y) high = point;
            if (!low || point.y < low.y) low = point;
        }
        return high && high.y !== low.y ? { high, low } : null;
    }

    // ---- Curve ----

    /** Chart.js plugin of this chart alone: writes the highest and lowest amounts of a single curve. */
    const extremeLabels = {
        id: "networthExtremes",
        afterDatasetsDraw(chart) {
            if (chart.data.datasets.length !== 1) return;
            const { x, y } = chart.scales;
            const found = extremes(chart.data.datasets[0].data, x.min, x.max);
            if (!found) return;
            const theme = window.ui.chartTheme();
            const { ctx, chartArea } = chart;
            ctx.save();
            ctx.font = `600 12px ${theme.font}`;
            ctx.fillStyle = theme.text;
            ctx.textAlign = "center";
            for (const [point, above] of [[found.high, true], [found.low, false]]) {
                const text = window.ui.amount(point.y);
                const half = ctx.measureText(text).width / 2;
                const left = Math.min(Math.max(x.getPixelForValue(point.x), chartArea.left + half), chartArea.right - half);
                ctx.textBaseline = above ? "bottom" : "top";
                ctx.fillText(text, left, y.getPixelForValue(point.y) + (above ? -6 : 6));
            }
            ctx.restore();
        },
    };

    /**
     * Turn the config of the monthly chart, fed with every day, into the daily one: steps on a
     * numeric axis, a single curve filled, zoom on a zone.
     * @param {object} config result of networthChartConfig(everyDay(result), groupBy)
     * @param {string[]} dates ISO day of each point
     * @param {{date_from: string, date_to: string}} query
     */
    function dailyConfig(config, dates, query) {
        const theme = window.ui.chartTheme();
        const positions = dates.map(dayMs);
        const single = config.data.datasets.length === 1;
        const datasets = config.data.datasets.map((dataset) => ({
            ...dataset,
            data: dataset.data.map((value, index) => ({ x: positions[index], y: value })),
            stepped: "before",
            ...(single ? { fill: "start", backgroundColor: `${theme.accent}26` } : {}),
        }));
        const min = dayMs(query.date_from);
        const max = Math.max(dayMs(query.date_to), min + DAY_MS);
        const { options } = config;
        const dayOf = (items) => isoDay(items[0].parsed.x);
        return {
            type: "line",
            data: { datasets },
            plugins: [extremeLabels],
            options: {
                ...options,
                // Room for the amount written above the highest point.
                layout: { padding: { top: single ? 18 : 4 } },
                scales: {
                    y: { ...options.scales.y, grace: single ? "8%" : 0 },
                    x: {
                        ...options.scales.x,
                        type: "linear",
                        min,
                        max,
                        // The labels are made with the ticks, below.
                        ticks: { ...options.scales.x.ticks, autoSkip: false, callback: (value, index, ticks) => ticks[index].label },
                        afterBuildTicks: (axis) => {
                            axis.ticks = dateTicks(axis.min, axis.max, Math.floor(axis.chart.width / TICK_WIDTH));
                        },
                    },
                },
                plugins: {
                    ...options.plugins,
                    tooltip: {
                        ...options.plugins.tooltip,
                        callbacks: {
                            ...options.plugins.tooltip.callbacks,
                            title: (items) => (items.length ? window.ui.date(dayOf(items)) : ""),
                            // Day's change of the total (the last curve), or of the only curve.
                            footer: (items) => {
                                if (!items.length) return "";
                                const { data } = datasets[datasets.length - 1];
                                const index = items[0].dataIndex;
                                const change = index > 0 ? (data[index].y ?? 0) - (data[index - 1].y ?? 0) : 0;
                                const cents = Math.round(change * 100) / 100;
                                return cents === 0 ? "" : window.t("Variation du jour : {amount}", { amount: `${cents > 0 ? "+" : ""}${window.ui.amount(cents)}` });
                            },
                        },
                        footerColor: theme.text,
                    },
                    zoom: {
                        limits: { x: { min, max, minRange: Math.min(MIN_ZONE_DAYS * DAY_MS, max - min) } },
                        zoom: {
                            mode: "x",
                            drag: {
                                enabled: true,
                                threshold: 8,
                                backgroundColor: `${theme.accent}33`,
                                borderColor: theme.accent,
                                borderWidth: 1,
                            },
                            // The wheel alone keeps scrolling the page.
                            wheel: { enabled: true, modifierKey: "ctrl" },
                            pinch: { enabled: true },
                            onZoomComplete: () => followZoom(),
                        },
                    },
                },
                onClick: (event, items, chart) => openDay(event, chart),
            },
        };
    }

    /** Draw the curve of state.shown, on its zone when there is one, and return the chart. */
    function draw() {
        const { canvas, config, dates, query } = state.shown;
        state.chart = new Chart(canvas, dailyConfig(config(), dates, query));
        // One finger keeps scrolling the page over the curve; two fingers zoom.
        canvas.style.touchAction = "pan-y";
        if (state.zone) {
            state.chart.zoomScale("x", { min: dayMs(state.zone.from), max: dayMs(state.zone.to) }, "none");
        }
        return state.chart;
    }

    /** After a zoom: the list follows the zone once the gesture is over. */
    function followZoom() {
        clearTimeout(state.zoomTimer);
        state.zoomTimer = setTimeout(() => {
            if (!state.chart?.ctx) return; // destroyed meanwhile
            const { query } = state.shown;
            const { min, max } = state.chart.scales.x;
            const zone = wholeDays(min, max, query);
            const whole = zone.from === query.date_from && zone.to === query.date_to;
            const wanted = whole ? null : zone;
            if (wanted?.from === state.zone?.from && wanted?.to === state.zone?.to) return;
            state.zone = wanted;
            state.offset = 0;
            loadOperations();
        }, 150);
    }

    /** Back to the whole period. */
    function resetZoom() {
        state.chart?.resetZoom("none");
        state.zone = null;
        state.offset = 0;
        loadOperations();
    }

    // ---- Operations ----

    /** The query with the visible zone in place of the period. */
    function visibleQuery() {
        const { query } = state.shown;
        return state.zone ? { ...query, date_from: state.zone.from, date_to: state.zone.to } : query;
    }

    /** A click on the curve: list the operations from that day on. */
    function openDay(event, chart) {
        const { left, right } = chart.chartArea;
        if (event.x < left || event.x > right) return;
        // The nearest day, the one the tooltip describes.
        const at = Math.round(chart.scales.x.getValueForPixel(event.x) / DAY_MS) * DAY_MS;
        loadOperations({ day: wholeDays(at, at, visibleQuery()).from });
    }

    /**
     * Read and draw one page of the operations of the visible zone.
     * @param {{day?: string}} [options] day: show the page of the first operation from that day,
     *     and point it out
     * @returns {Promise<void>}
     */
    async function loadOperations({ day = null } = {}) {
        const seq = ++state.listSeq;
        const card = el("networth-operations-card");
        el("networth-zoom-reset").hidden = !state.zone;
        card.setAttribute("aria-busy", "true");
        const query = visibleQuery();
        try {
            const page = await window.api.netWorthOperations({ ...query, offset: state.offset, limit: PAGE_SIZE, day });
            if (seq !== state.listSeq) return;
            state.offset = page.offset;
            renderOperations(page, query, day);
        } catch (error) {
            if (seq === state.listSeq) window.showToast(error.message, true);
        } finally {
            if (seq === state.listSeq) card.removeAttribute("aria-busy");
        }
    }

    /** Share of a loan as a percentage: 0.335 gives "33,5 %". */
    function sharePercent(share) {
        return `${(share * 100).toLocaleString(window.i18n.locale, { maximumFractionDigits: 2 })} %`;
    }

    /** Amount with its sign: a rise starts with "+". */
    function signedMoney(value, currency) {
        return `${value > 0 ? "+" : ""}${window.ui.money(value, currency)}`;
    }

    /** Text cell. */
    function cell(text, className = "") {
        const td = document.createElement("td");
        td.className = className;
        td.textContent = text;
        return td;
    }

    /** Amount cell, red when negative. */
    function amountCell(value) {
        return cell(window.ui.amount(value), value < 0 ? "amount negative" : "amount");
    }

    /**
     * Draw a page of operations: title, balances of the zone, rows, pager.
     * @param {object} page body of GET /reports/net-worth/operations
     * @param {{date_from: string, date_to: string}} query the zone asked for
     * @param {string|null} day day clicked on the curve, whose first row is brought into view
     */
    function renderOperations(page, query, day) {
        el("networth-operations-title").textContent =
            window.t("Opérations du {date_from} au {date_to}", { date_from: window.ui.date(query.date_from), date_to: window.ui.date(query.date_to) });
        el("networth-initial-balance").textContent = window.ui.money(page.initial_balance, page.currency);
        el("networth-final-balance").textContent = window.ui.money(page.final_balance, page.currency);
        el("networth-change").textContent = signedMoney(page.change, page.currency);
        const body = el("networth-operations-tbody");
        let wanted = null;
        const rows = page.rows.map((row) => {
            const tr = document.createElement("tr");
            const account = row.share === null ? row.account_name : `${row.account_name} (${sharePercent(row.share)})`;
            tr.append(
                cell(window.ui.date(row.date)),
                cell(row.label, row.kind === "transaction" ? "" : "networth-operations-note"),
                cell(account),
                amountCell(row.amount),
                amountCell(row.balance),
            );
            if (day && !wanted && row.date >= day) wanted = tr;
            return tr;
        });
        if (rows.length === 0) {
            const tr = document.createElement("tr");
            const empty = cell(window.t("Aucune opération : le solde ne change pas sur cette période."), "pivot-empty");
            empty.colSpan = 5;
            tr.appendChild(empty);
            rows.push(tr);
        }
        body.replaceChildren(...rows);
        renderPager(page.total);
        if (wanted) {
            wanted.classList.add("networth-operations-day");
            wanted.scrollIntoView({ block: "center" });
        }
    }

    /** Draw the range shown and the four page buttons; nothing when one page holds everything. */
    function renderPager(total) {
        const pager = el("networth-operations-pager");
        pager.replaceChildren();
        if (total <= PAGE_SIZE) return;
        const last = Math.floor((total - 1) / PAGE_SIZE) * PAGE_SIZE;
        const range = document.createElement("span");
        range.textContent = window.t("{offset}-{total} sur {locale}", { offset: state.offset + 1, total: Math.min(total, state.offset + PAGE_SIZE), locale: total.toLocaleString(window.i18n.locale) });
        const goTo = (icon, label, offset, disabled) => {
            const button = window.ui.iconButton(icon, label);
            button.disabled = disabled;
            button.addEventListener("click", () => {
                state.offset = offset;
                loadOperations();
            });
            return button;
        };
        const atStart = state.offset === 0;
        const atEnd = state.offset >= last;
        pager.append(
            range,
            goTo("chevrons-left", window.t("Première page"), 0, atStart),
            goTo("chevron-left", window.t("Page précédente"), state.offset - PAGE_SIZE, atStart),
            goTo("chevron-right", window.t("Page suivante"), state.offset + PAGE_SIZE, atEnd),
            goTo("chevrons-right", window.t("Dernière page"), last, atEnd),
        );
    }

    // ---- For reports.js ----

    /**
     * Show a daily result: draw its curve and list its operations.
     * @param {object} shown
     * @param {HTMLCanvasElement} shown.canvas
     * @param {function(): object} shown.config builds the Chart.js config of the monthly chart
     *     from everyDay(result), in the colours of the current theme
     * @param {string[]} shown.dates ISO day of each point of that config
     * @param {object} shown.query parameters of the request: date_from, date_to, account_ids...
     * @returns {Chart|null} null without Chart.js
     */
    function show(shown) {
        clearTimeout(state.zoomTimer);
        // Same question read again (back on the tab after a change elsewhere): same zone, same page.
        const again = JSON.stringify(state.shown?.query) === JSON.stringify(shown.query);
        Object.assign(state, { shown, chart: null }, again ? {} : { zone: null, offset: 0 });
        loadOperations();
        return typeof Chart === "undefined" ? null : draw();
    }

    /** Draw again in the colours of the new theme, on the same zone. */
    function redraw() {
        return typeof Chart === "undefined" ? null : draw();
    }

    /** Forget what was shown: the page is back to the month ends. */
    function hide() {
        clearTimeout(state.zoomTimer);
        state.listSeq += 1;
        Object.assign(state, { shown: null, zone: null, chart: null });
        el("networth-operations-card").removeAttribute("aria-busy");
        el("networth-zoom-reset").hidden = true;
    }

    window.networthDaily = { show, redraw, hide, resetZoom, visibleQuery, everyDay, wholeDays, dateTicks, extremes, sharePercent, signedMoney };
})();

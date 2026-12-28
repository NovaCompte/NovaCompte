/**
 * Displays of a pivot report shared by the Etats tab and the Summary dashboard, exposed as
 * window.charts: bars, line, area, donut (Chart.js canvases), the key figure (plain HTML)
 * and the Sankey diagram (chartjs-chart-sankey).
 *
 * A caller owns the Chart instance it gets back: it destroys it before drawing again in the
 * same canvas and when the canvas goes away. Nothing is kept here, so several blocks can
 * each hold their own chart.
 */
(function () {
    /** Series drawn before the smaller ones are folded into "Autres" (the palette has 8 colours). */
    const MAX_SERIES = 8;
    /** Horizontal bars drawn when the report has no time columns. */
    const MAX_BARS = 15;
    const TIME_COLUMNS = ["month", "quarter", "year"];

    /** Display key -> French label, in the order offered to the user. */
    const DISPLAY_LABELS = {
        table: window.t("Tableau"),
        bars: window.t("Barres"),
        line: window.t("Courbe"),
        area: window.t("Aires"),
        donut: window.t("Anneau"),
        kpi: window.t("Chiffre clé"),
        sankey: "Sankey",
    };

    const SECTION_LABELS = { expense: window.t("Dépenses"), income: window.t("Revenus"), balance: window.t("Solde"), both: window.t("Dépenses et revenus") };
    /** Displays that can draw income and expenses together (section "both"). */
    const BOTH_DISPLAYS = ["bars", "line"];
    const SANKEY_DIRECTION_LABELS = { expense: window.t("Dépenses"), income: window.t("Revenus"), flow: window.t("Flux complet") };

    /**
     * Displays that make sense for report parameters. Mirrors compatible_displays() of
     * backend/services/dashboard.py, which stays the authority (the server refuses the rest).
     * @param {{rows: string, columns: string}} config pivot parameters
     * @returns {string[]}
     */
    function compatibleDisplays(config) {
        const displays = ["table", "bars"];
        if (TIME_COLUMNS.includes(config.columns)) {
            displays.push("line", "area");
        }
        displays.push("donut", "kpi");
        if (config.rows === "category_tree") {
            displays.push("sankey");
        }
        return displays;
    }

    /**
     * Sankey shapes allowed for report parameters (the full flow needs income and expenses).
     * @param {{direction: string}} config
     * @returns {string[]}
     */
    function sankeyDirections(config) {
        return config.direction === "all" ? ["expense", "income", "flow"] : [config.direction];
    }

    /**
     * The section of a pivot result a chart draws: the one asked, else the only one there is.
     * @param {object} result body of POST /reports/pivot
     * @param {string} [sectionKey="expense"]
     * @returns {object|null}
     */
    function sectionOf(result, sectionKey = "expense") {
        const sections = result.sections || [];
        return sections.find((section) => section.key === sectionKey) || sections[0] || null;
    }

    /**
     * Level 0 rows of a section, largest first, the ones beyond `limit` folded into "Autres".
     * @param {object} section
     * @param {object[]} columns result.columns
     * @param {number} limit
     * @returns {{label: string, values: object, total: number, other?: boolean}[]}
     */
    function topRoots(section, columns, limit) {
        const roots = section.rows
            .filter((row) => row.level === 0)
            .sort((a, b) => Math.abs(b.total) - Math.abs(a.total));
        const kept = roots.slice(0, limit).map((row) => ({ label: row.label, values: row.values, total: row.total }));
        const rest = roots.slice(limit);
        if (rest.length > 0) {
            const values = {};
            for (const column of columns) {
                values[column.key] = rest.reduce((sum, row) => sum + (row.values[column.key] || 0), 0);
            }
            kept.push({ label: window.t("Autres"), values, total: rest.reduce((sum, row) => sum + row.total, 0), other: true });
        }
        return kept;
    }

    const cents = (value) => Math.round((value || 0) * 100) / 100;

    /** Colour of a series: the neutral one for the folded "Autres", else the palette in order. */
    function seriesColor(theme, root, index) {
        return root.other ? theme.other : theme.series[index % theme.series.length];
    }

    /** Stacked bars over time: one dataset per root row. */
    function timeBarsConfig(section, columns, theme) {
        const roots = topRoots(section, columns, MAX_SERIES);
        return {
            type: "bar",
            data: {
                labels: columns.map((column) => column.label),
                datasets: roots.map((root, index) => ({
                    label: root.label,
                    data: columns.map((column) => cents(root.values[column.key])),
                    backgroundColor: seriesColor(theme, root, index),
                    // A hairline in the surface colour separates the stacked segments.
                    borderColor: theme.surface,
                    borderWidth: 1,
                    borderRadius: 2,
                    maxBarThickness: 48,
                })),
            },
            options: window.ui.chartOptions(theme, { stacked: true }),
        };
    }

    /**
     * Income, expenses and balance per period of a pivot result, for the "Depenses et revenus"
     * displays. Expenses keep the sign of the report (positive for spending, negative for a
     * period where refunds outweigh it); the balance
     * is income minus expenses. Without time columns, a single "Total" point.
     * @param {object} result body of POST /reports/pivot
     * @param {object[]} columns result.columns
     * @param {boolean} temporal whether the columns are periods
     * @returns {{labels: string[], income: number[], expense: number[], balance: number[]}}
     */
    function incomeExpenseSeries(result, columns, temporal) {
        const sections = result.sections || [];
        const incomeSection = sections.find((section) => section.key === "income");
        const expenseSection = sections.find((section) => section.key === "expense");
        const keys = temporal ? columns.map((column) => column.key) : [null];
        const labels = temporal ? columns.map((column) => column.label) : [window.t("Total")];
        const value = (section, key) => {
            if (!section) return 0;
            return key === null ? section.total || 0 : section.column_totals?.[key] || 0;
        };
        const income = keys.map((key) => cents(value(incomeSection, key)));
        const expense = keys.map((key) => cents(value(expenseSection, key)));
        const balance = income.map((amount, index) => cents(amount - expense[index]));
        return { labels, income, expense, balance };
    }

    /**
     * "Depenses et revenus" curves: income in green and expenses in red, both positive so the
     * gap between them reads directly, and the balance (income minus expenses) as a line
     * filled down to zero, green above and red below, with the zero line drawn stronger than
     * the grid: the periods spent beyond what came in stand out at a glance.
     * @param {object} result body of POST /reports/pivot
     * @param {object[]} columns result.columns (periods)
     * @param {object} theme window.ui.chartTheme()
     */
    function bothLineConfig(result, columns, theme) {
        const { labels, income, expense, balance } = incomeExpenseSeries(result, columns, true);
        const options = window.ui.chartOptions(theme);
        options.scales.y.beginAtZero = true;
        options.scales.y.grid = {
            color: (context) => (context.tick && context.tick.value === 0 ? theme.muted : theme.grid),
            lineWidth: (context) => (context.tick && context.tick.value === 0 ? 1.5 : 1),
        };
        const curve = (label, data, color) => ({
            label,
            data,
            borderColor: color,
            backgroundColor: color,
            pointBackgroundColor: color,
            borderWidth: 2,
            pointRadius: 0,
            pointHoverRadius: 4,
            tension: 0.25,
            fill: false,
        });
        const balanceCurve = curve(window.t("Solde"), balance, theme.text);
        // Hex theme colours with an alpha suffix, as the area display does.
        balanceCurve.fill = { target: "origin", above: `${theme.income}33`, below: `${theme.expense}33` };
        balanceCurve.borderDash = [5, 3];
        return {
            type: "line",
            data: {
                labels,
                datasets: [curve(window.t("Revenus"), income, theme.income), curve(window.t("Dépenses"), expense, theme.expense), balanceCurve],
            },
            options,
        };
    }

    /**
     * "Depenses et revenus" bars: per period, income above zero in green and expenses below in
     * red (theme.income / theme.expense, fixed meaning colours rather than series colours, whose
     * second entry is an orange-red that read as an expense), stacked on the same column, with the balance (income minus expenses) as a line.
     * Without time columns, a single "Total" column. Expenses, positive in a pivot, are
     * negated here.
     * @param {object} result body of POST /reports/pivot
     * @param {object[]} columns result.columns
     * @param {boolean} temporal whether the columns are periods
     * @param {object} theme window.ui.chartTheme()
     */
    function bothBarsConfig(result, columns, temporal, theme) {
        const { labels, income, expense, balance } = incomeExpenseSeries(result, columns, temporal);
        // Expenses go below zero on the bars.
        const expenseData = expense.map((amount) => cents(-amount));
        const options = window.ui.chartOptions(theme, { stacked: true });
        options.scales.y.beginAtZero = true;
        return {
            type: "bar",
            data: {
                labels,
                datasets: [
                    {
                        label: window.t("Revenus"),
                        data: income,
                        backgroundColor: theme.income,
                        borderRadius: 2,
                        maxBarThickness: 48,
                        order: 2,
                    },
                    {
                        label: window.t("Dépenses"),
                        data: expenseData,
                        backgroundColor: theme.expense,
                        borderRadius: 2,
                        maxBarThickness: 48,
                        order: 2,
                    },
                    {
                        // A line drawn over the bars, on its own stack so it is not added to them.
                        type: "line",
                        label: window.t("Solde"),
                        data: balance,
                        stack: "balance",
                        borderColor: theme.text,
                        backgroundColor: theme.text,
                        borderWidth: 2,
                        pointRadius: 3,
                        pointHoverRadius: 5,
                        tension: 0,
                        order: 1,
                    },
                ],
            },
            options,
        };
    }

    /** Horizontal bars of the biggest root rows, for a report without time columns. */
    function flatBarsConfig(section, theme) {
        const bars = section.rows
            .filter((row) => row.level === 0)
            .sort((a, b) => Math.abs(b.total) - Math.abs(a.total))
            .slice(0, MAX_BARS);
        return {
            type: "bar",
            data: {
                labels: bars.map((row) => row.label),
                datasets: [
                    {
                        label: window.t("Total"),
                        data: bars.map((row) => row.total),
                        backgroundColor: theme.series[0],
                        borderRadius: 3,
                        maxBarThickness: 22,
                    },
                ],
            },
            // One series: the axis labels name the bars, no legend.
            options: window.ui.chartOptions(theme, { legend: false, horizontal: true }),
        };
    }

    /** One curve per root row over time; stacked and filled for the "area" display. */
    function lineConfig(section, columns, theme, filled) {
        const roots = topRoots(section, columns, MAX_SERIES);
        const options = window.ui.chartOptions(theme, { stacked: filled });
        // Stacked areas are read by their thickness: an axis cut above zero would distort them.
        options.scales.y.beginAtZero = filled;
        return {
            type: "line",
            data: {
                labels: columns.map((column) => column.label),
                datasets: roots.map((root, index) => {
                    const color = seriesColor(theme, root, index);
                    return {
                        label: root.label,
                        data: columns.map((column) => cents(root.values[column.key])),
                        borderColor: color,
                        backgroundColor: filled ? `${color}b3` : color,
                        pointBackgroundColor: color,
                        borderWidth: filled ? 1 : 2,
                        pointRadius: 0,
                        pointHoverRadius: 4,
                        tension: 0.25,
                        fill: filled,
                    };
                }),
            },
            options,
        };
    }

    /** Share of each root row in the section total. Rows with a negative total cannot be a slice. */
    function donutConfig(section, columns, theme) {
        const roots = topRoots(section, columns, MAX_SERIES).filter((root) => root.total > 0);
        const options = window.ui.chartOptions(theme);
        // A doughnut has no axes, and each slice is its own tooltip.
        delete options.scales;
        delete options.indexAxis;
        options.interaction = { mode: "nearest", intersect: true };
        options.cutout = "62%";
        options.plugins.legend.position = "right";
        options.plugins.legend.align = "center";
        const total = roots.reduce((sum, root) => sum + root.total, 0);
        options.plugins.tooltip.callbacks = {
            label: (context) => {
                const share = total > 0 ? Math.round((context.parsed / total) * 100) : 0;
                return `${context.label}: ${window.ui.amount(context.parsed)} (${share} %)`;
            },
        };
        return {
            type: "doughnut",
            data: {
                labels: roots.map((root) => root.label),
                datasets: [
                    {
                        data: roots.map((root) => cents(root.total)),
                        backgroundColor: roots.map((root, index) => seriesColor(theme, root, index)),
                        borderColor: theme.surface,
                        borderWidth: 2,
                    },
                ],
            },
            options,
        };
    }

    /**
     * Draw a pivot result on a canvas with one of the chart displays.
     * @param {HTMLCanvasElement} canvas
     * @param {"bars"|"line"|"area"|"donut"} display
     * @param {object} result body of POST /reports/pivot
     * @param {{columns?: string, section?: string}} [options] columns: the report's column
     *     mode (month, account...), section: "expense" (default), "income", or "both" for
     *     the bars display (income up, expenses down, balance line) and the line display
     *     (income, expenses and balance curves, the balance filled down to zero)
     * @returns {Chart|null} null when there is nothing to draw (no row, or Chart.js missing)
     */
    function render(canvas, display, result, options = {}) {
        if ((display === "bars" || display === "line") && options.section === "both") {
            if (!(result.sections || []).length || typeof Chart === "undefined") {
                return null;
            }
            const columns = result.columns || [];
            const temporal = TIME_COLUMNS.includes(options.columns) && columns.length > 0;
            const theme = window.ui.chartTheme();
            // A curve needs periods: without them the line display falls back to bars, as below.
            const config =
                display === "line" && temporal
                    ? bothLineConfig(result, columns, theme)
                    : bothBarsConfig(result, columns, temporal, theme);
            return new Chart(canvas, config);
        }
        const section = sectionOf(result, options.section);
        if (!section || !section.rows.some((row) => row.level === 0) || typeof Chart === "undefined") {
            return null;
        }
        const theme = window.ui.chartTheme();
        const columns = result.columns || [];
        const temporal = TIME_COLUMNS.includes(options.columns) && columns.length > 0;
        let config;
        if (display === "donut") {
            config = donutConfig(section, columns, theme);
            if (config.data.labels.length === 0) {
                return null;
            }
        } else if ((display === "line" || display === "area") && temporal) {
            config = lineConfig(section, columns, theme, display === "area");
        } else {
            config = temporal ? timeBarsConfig(section, columns, theme) : flatBarsConfig(section, theme);
        }
        return new Chart(canvas, config);
    }

    /**
     * Destroy a chart returned by render() or renderSankey(); null is accepted.
     * @param {Chart|null} chart
     */
    function destroy(chart) {
        if (chart) {
            chart.destroy();
        }
    }

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) {
            node.className = className;
        }
        if (text !== undefined) {
            node.textContent = text;
        }
        return node;
    }

    /**
     * Show the key figure of a pivot result: the total of a section (or the balance), the
     * period, and the change when the report compares with another period.
     * @param {HTMLElement} container emptied and filled
     * @param {object} result body of POST /reports/pivot
     * @param {{section?: string}} [options] "expense" (default), "income" or "balance"
     */
    function renderKpi(container, result, options = {}) {
        const key = options.section || "expense";
        let total;
        let compareTotal = null;
        let delta = null;
        let deltaPct = null;
        let label;
        if (key === "balance") {
            total = result.grand_total;
            label = SECTION_LABELS.balance;
            if (result.compare) {
                compareTotal = result.compare.grand_total;
                delta = cents(total - compareTotal);
                deltaPct = compareTotal === 0 ? null : Math.round((delta / Math.abs(compareTotal)) * 1000) / 10;
            }
        } else {
            const section = (result.sections || []).find((item) => item.key === key);
            total = section ? section.total : 0;
            label = SECTION_LABELS[key] || key;
            if (section && result.compare) {
                compareTotal = section.compare_total;
                delta = section.delta;
                deltaPct = section.delta_pct;
            }
        }
        const box = el("div", "kpi-block");
        box.appendChild(el("div", "tile-label", label));
        const value = el("div", "kpi-value", window.ui.money(total, result.currency));
        value.classList.toggle("negative", total < 0);
        box.appendChild(value);
        if (delta !== null && delta !== undefined) {
            const sign = delta > 0 ? "+" : "";
            const percent = deltaPct === null || deltaPct === undefined ? "" : ` (${sign}${deltaPct.toFixed(1).replace(".", window.i18n.decimalMark)} %)`;
            const change = el("div", "kpi-delta", `${sign}${window.ui.money(delta, result.currency)}${percent}`);
            // Red ink convention of the app: only the bad direction is coloured (more
            // spending, less income, a worse balance); a good change stays neutral.
            const bad = key === "expense" ? delta > 0 : delta < 0;
            change.classList.toggle("negative", bad);
            box.appendChild(change);
            box.appendChild(
                el(
                    "div",
                    "hint kpi-compare",
                    window.t("contre {compareTotal} du {start} au {end}", { compareTotal: window.ui.money(compareTotal, result.currency), start: window.ui.date(result.compare.start), end: window.ui.date(result.compare.end) })
                )
            );
        }
        box.appendChild(el("div", "hint", window.t("Du {start} au {end}", { start: window.ui.date(result.start), end: window.ui.date(result.end) })));
        container.replaceChildren(box);
    }

    /**
     * Colour of every Sankey node: a palette colour per category, inherited by its
     * sub-categories, neutral for the hub and the remainder, the accent for savings.
     */
    function sankeyColors(nodes, theme) {
        const colors = {};
        let next = 0;
        const special = {
            total: theme.other,
            rest: theme.other,
            balance: theme.other,
            from_accounts: theme.other,
            savings: theme.accent,
            from_savings: theme.accent,
        };
        for (const node of nodes) {
            if (node.key in special) {
                colors[node.key] = special[node.key];
            } else if (!node.key.includes("/")) {
                colors[node.key] = theme.series[next % theme.series.length];
                next += 1;
            }
        }
        for (const node of nodes) {
            if (!(node.key in colors)) {
                colors[node.key] = colors[node.key.split("/")[0]] || theme.other;
            }
        }
        return colors;
    }

    /**
     * Draw a Sankey diagram.
     * @param {HTMLCanvasElement} canvas
     * @param {object} result body of POST /reports/sankey
     * @returns {Chart|null} null when there is no flow to draw or the plugin is missing
     */
    /** Gap between two nodes of a column, in pixels (nodePadding of the Sankey dataset). */
    const SANKEY_NODE_PADDING = 20;
    /** Under this estimated height a node keeps no label: tiny neighbours' labels overlapped. */
    const SANKEY_MIN_LABEL_HEIGHT = 6;

    /**
     * Keys of the nodes too thin to carry a readable label. The height of a node is estimated
     * as the plugin lays it out with size "max": the fullest column fills the height left once
     * the gaps are taken, every node is scaled the same way. The tooltip of the flows still
     * names these nodes.
     * @param {object[]} nodes  {key, column, total}
     * @param {number} height  drawing height in pixels
     * @returns {Set<string>}
     */
    function sankeyUnlabeledNodes(nodes, height) {
        const columns = {};
        for (const node of nodes) {
            const entry = (columns[node.column] ||= { total: 0, count: 0 });
            entry.total += Math.abs(node.total);
            entry.count += 1;
        }
        let scale = Infinity;
        for (const entry of Object.values(columns)) {
            const room = height - SANKEY_NODE_PADDING * (entry.count - 1);
            if (entry.total > 0 && room > 0) {
                scale = Math.min(scale, room / entry.total);
            }
        }
        const hidden = new Set();
        if (!Number.isFinite(scale)) {
            return hidden;
        }
        for (const node of nodes) {
            if (Math.abs(node.total) * scale < SANKEY_MIN_LABEL_HEIGHT) {
                hidden.add(node.key);
            }
        }
        return hidden;
    }

    function renderSankey(canvas, result) {
        if (!result.links.length || typeof Chart === "undefined" || !Chart.registry.controllers.get("sankey")) {
            return null;
        }
        const theme = window.ui.chartTheme();
        const colors = sankeyColors(result.nodes, theme);
        const unlabeled = sankeyUnlabeledNodes(result.nodes, canvas.parentElement?.clientHeight || canvas.clientHeight || 340);
        const labels = {};
        const plain = {};
        const column = {};
        const priority = {};
        result.nodes.forEach((node, index) => {
            plain[node.key] = node.label;
            // An empty label draws nothing (the plugin only falls back to the key on null).
            labels[node.key] = unlabeled.has(node.key) ? "" : `${node.label}  ${window.ui.amount(node.total)}`;
            column[node.key] = node.column;
            // Keeps the server order (largest first) inside each column.
            priority[node.key] = index;
        });
        const font = { family: theme.font, size: 12 };
        const tooltip = { ...window.ui.chartOptions(theme, { legend: false }).plugins.tooltip };
        tooltip.callbacks = {
            title: () => "",
            label: (context) =>
                `${plain[context.raw.from]} > ${plain[context.raw.to]} : ${window.ui.money(context.raw.flow, result.currency)}`,
        };
        return new Chart(canvas, {
            type: "sankey",
            data: {
                datasets: [
                    {
                        data: result.links.map((link) => ({ from: link.source, to: link.target, flow: link.value })),
                        labels,
                        column,
                        priority,
                        colorFrom: (context) => colors[context.raw.from],
                        colorTo: (context) => colors[context.raw.to],
                        colorMode: "gradient",
                        alpha: 0.45,
                        color: theme.text,
                        font,
                        borderWidth: 0,
                        nodeWidth: 10,
                        nodePadding: SANKEY_NODE_PADDING,
                        size: "max",
                    },
                ],
            },
            options: {
                maintainAspectRatio: false,
                animation: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? false : { duration: 240 },
                plugins: { legend: { display: false }, tooltip },
            },
        });
    }

    window.charts = {
        TIME_COLUMNS,
        DISPLAY_LABELS,
        SECTION_LABELS,
        BOTH_DISPLAYS,
        SANKEY_DIRECTION_LABELS,
        compatibleDisplays,
        sankeyDirections,
        sectionOf,
        render,
        renderKpi,
        renderSankey,
        destroy,
    };
})();

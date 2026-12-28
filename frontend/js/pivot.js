// Pivot table renderer. It only draws a result into the DOM: the form, the
// state and the API calls live in reports.js.

const pivotExpandedKeys = new Set();

/**
 * Table cell for an amount: "-" for null, red when negative, empty when zero.
 * A zero is left blank (reading rule 1: "0,00" in every other cell hides the real amounts),
 * but the cell keeps its pivot-zero class and stays clickable: a zero can be the balance of
 * an expense and its refund, which the detail still lists.
 * @param {number|null} value
 * @returns {HTMLTableCellElement}
 */
function pivotAmountCell(value) {
    const cell = document.createElement("td");
    cell.className = "amount";
    if (value === null || value === undefined) {
        cell.classList.add("pivot-none");
        cell.textContent = "-";
        return cell;
    }
    if (value === 0) {
        cell.classList.add("pivot-zero");
        return cell;
    }
    cell.textContent = formatAmount(value);
    if (value < 0) {
        cell.classList.add("negative");
    }
    return cell;
}

/**
 * Table cell for a percentage change ("-" for null).
 * @param {number|null} value
 * @returns {HTMLTableCellElement}
 */
function pivotPercentCell(value) {
    const cell = document.createElement("td");
    cell.className = "amount";
    if (value === null || value === undefined) {
        cell.classList.add("pivot-none");
        cell.textContent = "-";
        return cell;
    }
    cell.textContent = `${value > 0 ? "+" : ""}${value.toFixed(1).replace(".", window.i18n.decimalMark)} %`;
    if (value < 0) {
        cell.classList.add("negative");
    }
    return cell;
}

/**
 * Table cell for a line count.
 * @param {number} value
 * @returns {HTMLTableCellElement}
 */
function pivotCountCell(value) {
    const cell = document.createElement("td");
    cell.className = "count";
    cell.textContent = String(value);
    return cell;
}

/**
 * Make an amount cell open the drill-down, by click or keyboard.
 * @param {HTMLTableCellElement} cell
 * @param {Function} onCellClick called with (rowKey, columnKey, sectionKey)
 * @param {string|null} rowKey
 * @param {string|null} columnKey
 * @param {string|null} sectionKey
 */
function pivotMakeClickable(cell, onCellClick, rowKey, columnKey, sectionKey) {
    if (!onCellClick) {
        return;
    }
    cell.classList.add("pivot-cell");
    cell.tabIndex = 0;
    cell.addEventListener("click", () => onCellClick(rowKey, columnKey, sectionKey));
    cell.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            onCellClick(rowKey, columnKey, sectionKey);
        }
    });
}

/**
 * Header row: label, one column per result column, total, count, average and comparison columns.
 * @param {object} result
 */
function pivotHeaderRow(result) {
    const row = document.createElement("tr");
    const labels = [window.t("Libellé"), ...result.columns.map((c) => c.label), window.t("Total"), window.t("Moy. mensuelle"), window.t("Nombre")];
    if (result.compare) {
        labels.push(window.t("Période comparée"), window.t("Écart"), window.t("Écart %"));
    }
    labels.forEach((text, index) => {
        const th = document.createElement("th");
        th.textContent = text;
        th.scope = "col";
        if (index > 0 && text !== window.t("Nombre")) {
            th.className = "amount";
        }
        // Total and monthly average follow the period columns: marked so the CSS sets them apart.
        if (text === window.t("Total") || text === window.t("Moy. mensuelle")) {
            th.classList.add("pivot-sum");
        }
        if (text === window.t("Total")) {
            th.classList.add("pivot-total");
        }
        row.appendChild(th);
    });
    return row;
}

/**
 * Expansion state key of a row: row keys are only unique inside their section.
 * @param {string} sectionKey
 * @param {string} rowKey
 * @returns {string}
 */
function pivotExpandKey(sectionKey, rowKey) {
    return `${sectionKey}|${rowKey}`;
}

/**
 * Row label cell, with an expand/collapse button for roots that have children.
 */
function pivotLabelCell(row, sectionKey, hasChildren, onToggle) {
    const cell = document.createElement("td");
    cell.className = `pivot-label level-${row.level}`;
    if (hasChildren) {
        const caret = document.createElement("button");
        caret.type = "button";
        caret.className = "pivot-caret";
        const expanded = pivotExpandedKeys.has(pivotExpandKey(sectionKey, row.key));
        caret.setAttribute("aria-expanded", String(expanded));
        caret.setAttribute("aria-label", `${expanded ? window.t("Replier") : window.t("Déplier")} ${row.label}`);
        caret.addEventListener("click", () => onToggle(pivotExpandKey(sectionKey, row.key)));
        cell.appendChild(caret);
    }
    const text = document.createElement("span");
    text.textContent = row.label;
    cell.appendChild(text);
    return cell;
}

/**
 * Append the total, average, count and comparison cells shared by every row kind.
 * @param {HTMLTableRowElement} tr
 * @param {object} result
 * @param {object} figures {total, monthly_average, count, compare_total, delta, delta_pct}
 * @param {Function} onTotalCell decorates the Total cell (drill-down)
 */
function pivotAppendFigures(tr, result, figures, onTotalCell) {
    const totalCell = pivotAmountCell(figures.total);
    totalCell.classList.add("pivot-total", "pivot-sum");
    onTotalCell(totalCell);
    tr.appendChild(totalCell);
    const averageCell = pivotAmountCell(figures.monthly_average);
    averageCell.classList.add("pivot-sum");
    tr.appendChild(averageCell);
    tr.appendChild(pivotCountCell(figures.count));
    if (result.compare) {
        tr.appendChild(pivotAmountCell(figures.compare_total));
        tr.appendChild(pivotAmountCell(figures.delta));
        tr.appendChild(pivotPercentCell(figures.delta_pct));
    }
}

/**
 * One body row of a section.
 */
function pivotBodyRow(result, sectionKey, row, hasChildren, onCellClick, onToggle) {
    const tr = document.createElement("tr");
    tr.className = `pivot-row level-${row.level}`;
    if (row.key === "small") {
        tr.classList.add("pivot-small");
    }
    tr.dataset.rowKey = row.key;
    tr.appendChild(pivotLabelCell(row, sectionKey, hasChildren, onToggle));
    for (const column of result.columns) {
        const cell = pivotAmountCell(row.values[column.key]);
        pivotMakeClickable(cell, onCellClick, row.key, column.key, sectionKey);
        tr.appendChild(cell);
    }
    pivotAppendFigures(tr, result, row, (cell) =>
        pivotMakeClickable(cell, onCellClick, row.key, null, sectionKey)
    );
    return tr;
}

/**
 * Full width title line of a section ("Revenus", "Depenses").
 */
function pivotSectionTitleRow(result, section) {
    const tr = document.createElement("tr");
    tr.className = "pivot-section-title";
    const th = document.createElement("th");
    th.scope = "rowgroup";
    th.colSpan = pivotColumnCount(result);
    th.textContent = section.label;
    tr.appendChild(th);
    return tr;
}

/**
 * Total line of a section ("Total Depenses"); rowKey null + sectionKey for the drill-down.
 */
function pivotSectionTotalRow(result, section, onCellClick) {
    const tr = document.createElement("tr");
    tr.className = "pivot-section-total";
    const label = document.createElement("td");
    label.className = "pivot-label level-0";
    label.textContent = window.t("Total {label}", { label: section.label });
    tr.appendChild(label);
    for (const column of result.columns) {
        const cell = pivotAmountCell(section.column_totals[column.key]);
        pivotMakeClickable(cell, onCellClick, null, column.key, section.key);
        tr.appendChild(cell);
    }
    pivotAppendFigures(tr, result, section, (cell) =>
        pivotMakeClickable(cell, onCellClick, null, null, section.key)
    );
    return tr;
}

/**
 * Balance line ("Solde" = income - expenses, data sign); rowKey and sectionKey null.
 */
function pivotBalanceRow(result, onCellClick) {
    const tr = document.createElement("tr");
    tr.className = "pivot-grand-total";
    const label = document.createElement("td");
    label.className = "pivot-label level-0";
    label.textContent = window.t("Solde");
    tr.appendChild(label);
    for (const column of result.columns) {
        const cell = pivotAmountCell(result.column_totals[column.key]);
        pivotMakeClickable(cell, onCellClick, null, column.key, null);
        tr.appendChild(cell);
    }
    const figures = {
        total: result.grand_total,
        monthly_average: null,
        count: result.grand_count,
        compare_total: null,
        delta: null,
        delta_pct: null,
    };
    if (result.compare) {
        const compareTotal = result.compare.grand_total;
        const delta = Math.round((result.grand_total - compareTotal) * 100) / 100;
        figures.compare_total = compareTotal;
        figures.delta = delta;
        figures.delta_pct = compareTotal === 0 ? null : Math.round((delta / Math.abs(compareTotal)) * 1000) / 10;
    }
    pivotAppendFigures(tr, result, figures, (cell) => pivotMakeClickable(cell, onCellClick, null, null, null));
    return tr;
}

/**
 * Number of table columns, used for colspans.
 * @param {object} result
 * @returns {number}
 */
function pivotColumnCount(result) {
    return 1 + result.columns.length + 3 + (result.compare ? 3 : 0);
}

/**
 * Get or create the table element inside the container.
 * @param {HTMLElement} container
 * @returns {HTMLTableElement}
 */
function pivotTable(container) {
    let table = container.querySelector("table");
    if (!table) {
        table = document.createElement("table");
        table.id = "pivot-table";
        container.appendChild(table);
    }
    return table;
}

/**
 * Draw the whole table: one tbody per section (title, rows, total), the balance in tfoot.
 * Collapsed children are hidden.
 */
function drawPivot(container, result, options) {
    const table = pivotTable(container);
    table.classList.add("pivot-table");
    table.replaceChildren();
    // pivot-tree: some rows fold, so labels without a caret are shifted to line up with the
    // others (CSS). pivot-has-columns: period columns exist, Total and average are set apart.
    table.classList.toggle(
        "pivot-tree",
        result.sections.some((section) => section.rows.some((row) => row.parent_key !== null))
    );
    table.classList.toggle("pivot-has-columns", result.columns.length > 0);

    const thead = document.createElement("thead");
    thead.appendChild(pivotHeaderRow(result));
    table.appendChild(thead);

    if (result.sections.length === 0) {
        const tbody = document.createElement("tbody");
        const tr = document.createElement("tr");
        const cell = document.createElement("td");
        cell.className = "pivot-empty";
        cell.colSpan = pivotColumnCount(result);
        cell.textContent = window.t("Aucune transaction pour ces critères.");
        tr.appendChild(cell);
        tbody.appendChild(tr);
        table.appendChild(tbody);
        return;
    }

    const onToggle = (expandKey) => {
        if (pivotExpandedKeys.has(expandKey)) {
            pivotExpandedKeys.delete(expandKey);
        } else {
            pivotExpandedKeys.add(expandKey);
        }
        drawPivot(container, result, options);
    };
    for (const section of result.sections) {
        const tbody = document.createElement("tbody");
        tbody.className = `pivot-section pivot-section-${section.key}`;
        tbody.appendChild(pivotSectionTitleRow(result, section));
        const parentKeys = new Set(section.rows.map((row) => row.parent_key).filter((key) => key !== null));
        for (const row of section.rows) {
            if (row.level > 0 && !pivotExpandedKeys.has(pivotExpandKey(section.key, row.parent_key))) {
                continue;
            }
            tbody.appendChild(
                pivotBodyRow(result, section.key, row, parentKeys.has(row.key), options.onCellClick, onToggle)
            );
        }
        tbody.appendChild(pivotSectionTotalRow(result, section, options.onCellClick));
        table.appendChild(tbody);
    }

    const tfoot = document.createElement("tfoot");
    tfoot.appendChild(pivotBalanceRow(result, options.onCellClick));
    table.appendChild(tfoot);
}

// Draws `result` (the body of POST /reports/pivot) in the table inside `container`.
// options.onCellClick(rowKey, columnKey, sectionKey) is called when an amount cell is
// activated; rowKey is null on total lines, columnKey null on the Total column, and
// sectionKey null on the balance line.
window.renderPivot = function renderPivot(container, result, options = {}) {
    drawPivot(container, result, options);
};

// ---- Chart ----

let pivotChartInstance = null;

// Draws one section of `fullResult` on `canvas` with the given display ("bars" by default:
// stacked bars per root row when the columns are time periods, otherwise horizontal bars).
// The drawing itself lives in charts.js, shared with the Summary dashboard. Returns false
// when there was nothing to draw.
window.renderPivotChart = function renderPivotChart(canvas, fullResult, columnsMode, display = "bars", section = "expense") {
    window.charts.destroy(pivotChartInstance);
    pivotChartInstance = window.charts.render(canvas, display, fullResult, { columns: columnsMode, section });
    return pivotChartInstance !== null;
};

// Removes the chart drawn by renderPivotChart, so the canvas can be used for something else.
window.clearPivotChart = function clearPivotChart() {
    window.charts.destroy(pivotChartInstance);
    pivotChartInstance = null;
};

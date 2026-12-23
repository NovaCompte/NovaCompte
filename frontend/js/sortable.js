/**
 * Click-to-sort column headers for the tables rendered entirely in the browser
 * (rules, payees, unrecognized payees, rule conflicts, import history).
 *
 * A table opts in with data-sortable. Each header with text becomes a button; a header with
 * data-nosort stays plain. data-sort-type on the header picks the comparison: "text"
 * (default, without case or accents), "number" (French amounts such as "-1 234,50" too) or
 * "date" (dd/mm/yyyy as displayed, or ISO). A cell can give its own value in data-sort-value
 * (useful when it holds a control rather than text).
 *
 * Rows are sorted in place, and sorted again when the module re-renders the body (a
 * MutationObserver watches it), so a refresh keeps the chosen order. The Transactions table
 * is not handled here: it is paged, so the server sorts it (transactions.js).
 *
 * Exposes window.sortableTable(table).
 */
(function () {
    const STATE = new WeakMap();

    /**
     * Comparable value of a cell for a column type.
     * @param {HTMLTableCellElement|undefined} cell
     * @param {string} type text | number | date
     * @returns {string|number}
     */
    function cellValue(cell, type) {
        const raw = (cell?.dataset.sortValue ?? cell?.textContent ?? "").trim();
        if (type === "number") {
            const parsed = window.ui.parseAmount(raw.replace(/[^\d,.\-\s]/g, ""));
            return parsed === null ? Number.NEGATIVE_INFINITY : parsed;
        }
        if (type === "date") {
            const french = raw.match(/^(\d{2})\/(\d{2})\/(\d{4})/);
            // The time that may follow ("15/11/2026 17:53") keeps ordering the same day.
            return french ? `${french[3]}-${french[2]}-${french[1]}${raw.slice(10)}` : raw;
        }
        return window.ui.fold(raw);
    }

    function sortRows(table) {
        const state = STATE.get(table);
        if (!state || state.column === null) {
            return;
        }
        const tbody = table.tBodies[0];
        if (!tbody) {
            return;
        }
        const { column, order, type } = state;
        const rows = [...tbody.rows];
        const keyed = rows.map((row, index) => ({ row, index, value: cellValue(row.cells[column], type) }));
        keyed.sort((a, b) => {
            let result;
            if (typeof a.value === "number" && typeof b.value === "number") {
                result = a.value - b.value;
            } else {
                result = String(a.value).localeCompare(String(b.value), "fr", { numeric: true });
            }
            return (order === "asc" ? result : -result) || a.index - b.index;
        });
        if (keyed.every((entry, index) => entry.row === rows[index])) {
            return;
        }
        state.observer.disconnect();
        tbody.append(...keyed.map((entry) => entry.row));
        state.observer.observe(tbody, { childList: true });
    }

    function renderIndicators(table) {
        const state = STATE.get(table);
        table.tHead.querySelectorAll("th").forEach((th, index) => {
            const button = th.querySelector(".sort-btn");
            if (!button) {
                return;
            }
            const active = state.column === index;
            button.dataset.order = active ? state.order : "";
            th.setAttribute("aria-sort", active ? (state.order === "asc" ? "ascending" : "descending") : "none");
        });
    }

    /**
     * Make a table's headers sortable. Idempotent.
     * @param {HTMLTableElement} table
     */
    function sortableTable(table) {
        if (STATE.has(table) || !table.tHead) {
            return;
        }
        const state = { column: null, order: "asc", type: "text", observer: null };
        STATE.set(table, state);
        const headerCells = [...table.tHead.rows[0].cells];
        headerCells.forEach((th, index) => {
            const label = th.textContent.trim();
            if (!label || th.hasAttribute("data-nosort") || th.querySelector("input, button")) {
                return;
            }
            const button = document.createElement("button");
            button.type = "button";
            button.className = "sort-btn";
            button.textContent = label;
            th.replaceChildren(button);
            th.setAttribute("aria-sort", "none");
            button.addEventListener("click", () => {
                const type = th.dataset.sortType || "text";
                if (state.column === index) {
                    state.order = state.order === "asc" ? "desc" : "asc";
                } else {
                    // Names A to Z first; numbers and dates largest / newest first.
                    state.column = index;
                    state.type = type;
                    state.order = type === "text" ? "asc" : "desc";
                }
                renderIndicators(table);
                sortRows(table);
            });
        });
        state.observer = new MutationObserver(() => sortRows(table));
        if (table.tBodies[0]) {
            state.observer.observe(table.tBodies[0], { childList: true });
        }
    }

    document.addEventListener("DOMContentLoaded", () => {
        document.querySelectorAll("table[data-sortable]").forEach(sortableTable);
    });

    window.sortableTable = sortableTable;
})();

/**
 * Summary page: a dashboard of blocks the user composes. Data: GET /dashboard/blocks for
 * the layout, GET /summary for the built-in blocks (one call shared by all of them, see
 * summary.js), POST /reports/pivot or /reports/sankey for each block fed by a saved report.
 *
 * Blocks follow a reading order (left to right, then the next row): the place on screen
 * comes from the order and the widths, there is no free grid. Each block loads on its own,
 * so a slow or failing report never blocks the others.
 * Every value is inserted with textContent, never innerHTML.
 */
(function () {
    const WIDTH_LABELS = { third: "1/3", half: "1/2", full: window.t("Pleine largeur") };
    /** Built-in blocks and their titles; mirrors BUILTIN_BLOCKS of backend/services/dashboard.py. */
    const BUILTIN_LABELS = {
        net_worth: window.t("Patrimoine"),
        alerts: window.t("À faire"),
        balance_history: window.t("Évolution du solde"),
        top_categories: window.t("Top catégories du mois"),
        by_account: window.t("Par compte"),
        by_person: window.t("Par personne"),
    };
    const BUILTIN_HINTS = { balance_history: window.t("12 derniers mois") };
    /** Displays that draw one section of the report, so the block offers a section choice. */
    const SECTION_DISPLAYS = ["bars", "line", "area", "donut", "kpi"];
    /**
     * Displays that can show the balance of the period in the block head (option
     * show_period_total): the table already has its totals, the key figure is a total and the
     * Sankey answers another endpoint without grand_total.
     */
    const PERIOD_TOTAL_DISPLAYS = ["bars", "line", "area", "donut"];
    /**
     * localStorage key of the table blocks shown in full (JSON array of block ids). A reading
     * choice of this browser, like the sort of the accounts, so it is not a block setting saved
     * on the server.
     */
    const EXPANDED_KEY = "dashboard-expanded-blocks";

    /** Read the ids of the table blocks shown in full; an unreadable value counts as none. */
    function loadExpanded() {
        try {
            const ids = JSON.parse(localStorage.getItem(EXPANDED_KEY) || "[]");
            return new Set(Array.isArray(ids) ? ids.map(Number) : []);
        } catch {
            return new Set();
        }
    }

    const state = {
        /** Blocks in reading order, as returned by the server. */
        blocks: [],
        editing: false,
        /** Promise of GET /summary, shared by the built-in blocks of one load. */
        summary: null,
        /** Block id -> card element. */
        cards: new Map(),
        /** Block id -> Chart.js instance to destroy before a redraw. */
        charts: new Map(),
        /** Block id -> last data fetched, kept to redraw when the theme changes. */
        data: new Map(),
        /** Block id -> counter; a response that is not the latest for its block is ignored. */
        tokens: new Map(),
        /** Incremented by every full load: a stale block list is ignored. */
        generation: 0,
        /** True while the block list is being read by the latest full load. */
        loading: false,
        /** Ids of the table blocks shown in full height instead of their scroll box. */
        expanded: loadExpanded(),
        /**
         * Watches the scroll box of each table block and its table, so the "show all" button
         * appears as soon as the table gets taller than the box: after the first layout (the
         * tab may be hidden while it draws), a width change, or a group of rows unfolded.
         */
        sizeWatcher:
            "ResizeObserver" in window
                ? new ResizeObserver((entries) => {
                      for (const entry of entries) {
                          const card = entry.target.closest(".dash-block");
                          if (card) {
                              syncExpandButton(card);
                          }
                      }
                  })
                : null,
    };

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) {
            node.className = className;
        }
        if (text !== undefined && text !== null) {
            node.textContent = text;
        }
        return node;
    }

    const grid = () => document.getElementById("dashboard-grid");

    function destroyChart(blockId) {
        window.charts.destroy(state.charts.get(blockId) || null);
        state.charts.delete(blockId);
    }

    /** Build a <select> from value -> label pairs. */
    function select(label, entries, value, onChange) {
        const node = document.createElement("select");
        node.setAttribute("aria-label", label);
        node.title = label;
        for (const [optionValue, optionLabel] of entries) {
            node.add(new Option(optionLabel, optionValue));
        }
        node.value = String(value);
        node.addEventListener("change", () => onChange(node.value));
        return node;
    }

    // ---- Loading and drawing one block ----

    function summaryData() {
        state.summary ??= window.api.getSummary();
        return state.summary;
    }

    /** Show a load failure inside a block, with a retry button. */
    function blockError(block, body, error) {
        body.className = "dash-body card-pad";
        window.ui.loadError(body, window.t("Ce bloc n'a pas pu être chargé"), error, () => fillBlock(block));
    }

    /**
     * Fetch the data of a block, then draw it. Only the latest call for a block draws.
     * @param {object} block
     */
    async function fillBlock(block) {
        const card = state.cards.get(block.id);
        if (!card) {
            return;
        }
        const body = card.querySelector(".dash-body");
        const token = (state.tokens.get(block.id) || 0) + 1;
        state.tokens.set(block.id, token);
        destroyChart(block.id);
        unwatchTable(body);
        card.querySelector(".dash-expand").hidden = true;
        body.className = "dash-body card-pad";
        body.setAttribute("aria-busy", "true");
        body.replaceChildren(el("span", "skeleton"));

        let data;
        try {
            if (block.kind === "builtin") {
                data = await summaryData();
            } else if (!block.report) {
                data = null;
            } else if (effectiveDisplay(block) === "sankey") {
                data = await window.api.runSankey(block.report.config, block.options.direction, block.options.depth);
            } else {
                data = await window.api.runPivot(block.report.config);
            }
        } catch (error) {
            if (state.tokens.get(block.id) === token) {
                if (block.kind === "builtin") {
                    // Let the retry ask the server again instead of reusing the failed promise.
                    state.summary = null;
                }
                body.removeAttribute("aria-busy");
                blockError(block, body, error);
            }
            return;
        }
        if (state.tokens.get(block.id) !== token) {
            return;
        }
        body.removeAttribute("aria-busy");
        state.data.set(block.id, data);
        drawBlock(block);
    }

    /** The display actually drawn: the table when the stored one no longer suits the report. */
    function effectiveDisplay(block) {
        return block.compatible_displays.includes(block.display) ? block.display : "table";
    }

    /**
     * Draw a block from the data already fetched (also used when the theme changes).
     * @param {object} block
     */
    function drawBlock(block) {
        const card = state.cards.get(block.id);
        const data = state.data.get(block.id);
        if (!card || data === undefined) {
            return;
        }
        const body = card.querySelector(".dash-body");
        const meta = card.querySelector(".dash-meta");
        destroyChart(block.id);
        unwatchTable(body);
        card.querySelector(".dash-expand").hidden = true;
        body.className = "dash-body";
        card.classList.remove("is-empty");

        if (block.kind === "builtin") {
            const renderer = window.summaryBuiltins[block.builtin_key];
            if (!renderer) {
                body.classList.add("card-pad");
                body.replaceChildren(el("p", "hint", window.t("Bloc inconnu.")));
                return;
            }
            const outcome = renderer(body, data) || {};
            if (outcome.chart) {
                state.charts.set(block.id, outcome.chart);
            }
            card.classList.toggle("is-empty", Boolean(outcome.empty));
            return;
        }
        if (!data) {
            body.classList.add("card-pad");
            body.replaceChildren(el("p", "hint", window.t("L'état de ce bloc n'existe plus. Retirez le bloc.")));
            return;
        }

        const display = effectiveDisplay(block);
        renderMeta(meta, block, display, data);
        const parts = [];
        if (display !== block.display) {
            parts.push(
                el(
                    "p",
                    "hint dash-note",
                    window.t("Affichage {display} incompatible avec cet état : tableau affiché.", { display: window.charts.DISPLAY_LABELS[block.display] || block.display })
                )
            );
        }

        if (display === "table") {
            const scroll = el("div", "pivot-scroll");
            scroll.appendChild(document.createElement("table"));
            window.renderPivot(scroll, data, {});
            parts.push(scroll);
            body.replaceChildren(...parts);
            // Shown in full, a long table puts its own horizontal scrollbar far below.
            window.ui.stickyHScroll(scroll);
            watchTable(scroll);
            syncExpandButton(card);
            return;
        }
        body.classList.add("card-pad");
        if (display === "kpi") {
            const holder = el("div");
            window.charts.renderKpi(holder, data, { section: block.options.section });
            parts.push(holder);
            body.replaceChildren(...parts);
            return;
        }

        const wrap = el("div", display === "sankey" ? "chart-wrap sankey-wrap" : "chart-wrap");
        const canvas = document.createElement("canvas");
        wrap.appendChild(canvas);
        parts.push(wrap);
        // The canvas must be in the page before Chart.js measures it.
        body.replaceChildren(...parts);
        const chart =
            display === "sankey"
                ? window.charts.renderSankey(canvas, data)
                : window.charts.render(canvas, display, data, {
                      columns: block.report.config.columns,
                      section: block.options.section,
                  });
        if (!chart) {
            wrap.replaceWith(el("p", "hint", window.t("Aucune donnée à dessiner pour cette période.")));
        } else {
            state.charts.set(block.id, chart);
        }
        if (display === "sankey") {
            for (const note of sankeyNotes(data)) {
                body.appendChild(el("p", note.amounts ? "hint dash-note dash-note-amounts" : "hint dash-note", note.text));
            }
        }
    }

    // ---- Table blocks shown in full ----

    /** Start watching the size of a table block's scroll box and of its table. */
    function watchTable(scroll) {
        if (!state.sizeWatcher) {
            return;
        }
        state.sizeWatcher.observe(scroll);
        if (scroll.firstElementChild) {
            state.sizeWatcher.observe(scroll.firstElementChild);
        }
    }

    /** Stop watching the table a block body is about to lose, so the observer keeps no dead node. */
    function unwatchTable(body) {
        const scroll = body.querySelector(":scope > .pivot-scroll");
        if (!state.sizeWatcher || !scroll) {
            return;
        }
        state.sizeWatcher.unobserve(scroll);
        if (scroll.firstElementChild) {
            state.sizeWatcher.unobserve(scroll.firstElementChild);
        }
    }

    /**
     * Show the "show all" button of a card only when it is useful: the table is taller than its
     * scroll box, or the block is already shown in full (to bring the box back). The label and
     * the icon follow the state.
     * @param {HTMLElement} card
     */
    function syncExpandButton(card) {
        const button = card.querySelector(".dash-expand");
        const scroll = card.querySelector(".dash-body > .pivot-scroll");
        const expanded = card.classList.contains("is-expanded");
        const overflows = Boolean(scroll) && scroll.scrollHeight > scroll.clientHeight + 1;
        button.hidden = !scroll || (!expanded && !overflows);
        const label = expanded ? window.t("Réduire le tableau") : window.t("Afficher tout le tableau");
        button.title = label;
        button.setAttribute("aria-label", label);
        button.setAttribute("aria-expanded", String(expanded));
        const iconName = expanded ? "chevrons-down-up" : "chevrons-up-down";
        if (button.dataset.icon !== iconName) {
            button.dataset.icon = iconName;
            button.replaceChildren(window.ui.icon(iconName));
        }
    }

    /** Switch a table block between its scroll box and its full height, and remember it. */
    function toggleExpanded(block) {
        const card = state.cards.get(block.id);
        if (!card) {
            return;
        }
        const expanded = !state.expanded.has(block.id);
        if (expanded) {
            state.expanded.add(block.id);
        } else {
            state.expanded.delete(block.id);
        }
        localStorage.setItem(EXPANDED_KEY, JSON.stringify([...state.expanded]));
        card.classList.toggle("is-expanded", expanded);
        syncExpandButton(card);
        if (!expanded) {
            // Back to the box: keep the head of the table in view, not the page far below it.
            card.scrollIntoView({ block: "nearest" });
        }
    }

    /**
     * Fill the head of a report block: the dates of the period and, when the block asks for it
     * (I-134), one more line "Solde de la periode +X EUR" with the balance of the whole period
     * (grand_total, income minus expenses), for a chart drawn month by month that shows no total.
     * @param {HTMLElement} meta the .dash-meta element of the card head
     * @param {object} block
     * @param {string} display the display actually drawn
     * @param {object} data body of POST /reports/pivot
     */
    function renderMeta(meta, block, display, data) {
        const currencies = window.ui.currencyNote(data);
        const dates = window.t("Du {start} au {end}", { start: window.ui.date(data.start), end: window.ui.date(data.end) }) + (currencies ? `. ${currencies}` : "");
        if (!block.options.show_period_total || !PERIOD_TOTAL_DISPLAYS.includes(display)) {
            meta.textContent = dates;
            return;
        }
        const total = data.grand_total ?? 0;
        const line = el("span", "dash-period-total", window.t("Solde de la période {amount}", { amount: `${total > 0 ? "+" : ""}${window.ui.money(total, data.currency)}` }));
        line.classList.toggle("negative", total < 0);
        meta.replaceChildren(el("span", null, dates), line);
    }

    /**
     * Sentences shown under a Sankey: what could not be drawn, and why savings are not detailed.
     * @param {object} result body of POST /reports/sankey
     * @returns {{text: string, amounts: boolean}[]} amounts is true when the sentence quotes
     *     amounts, so that the discreet mode blurs it like the other figures
     */
    function sankeyNotes(result) {
        const notes = [];
        if (result.omitted.length > 0) {
            const items = result.omitted.map((item) => `${item.label} ${window.ui.money(item.amount, result.currency)}`);
            notes.push({ text: window.t("Non représenté (montant de signe contraire) : {list}.", { list: items.join(", ") }), amounts: true });
        }
        if (result.direction === "flow" && result.savings_mode === "remainder") {
            notes.push({
                text: window.t("Épargne non détaillée : aucun compte n'a une disponibilité d'épargne, ou l'état filtre par catégorie, texte ou montant."),
                amounts: false,
            });
        }
        if (result.direction === "flow" && result.unspecified_accounts.length > 0) {
            const names = result.unspecified_accounts.map((account) => account.name);
            notes.push({ text: window.t("Comptes sans disponibilité renseignée (onglet Comptes) : {list}.", { list: names.join(", ") }), amounts: false });
        }
        return notes;
    }

    window.dashboardSankeyNotes = sankeyNotes;

    // ---- Cards and edit tools ----

    /** Fill the edit tools of a card for the current state of its block. */
    function buildTools(block, tools) {
        const nodes = [];
        const before = window.ui.iconButton("chevron-left", window.t("Déplacer avant"), "small");
        before.dataset.move = "-1";
        before.addEventListener("click", () => moveBlock(block, -1));
        const after = window.ui.iconButton("chevron-right", window.t("Déplacer après"), "small");
        after.dataset.move = "1";
        after.addEventListener("click", () => moveBlock(block, 1));
        nodes.push(before, after);
        nodes.push(
            select(window.t("Largeur"), Object.entries(WIDTH_LABELS), block.width, (width) => patchBlock(block, { width }, false))
        );
        if (block.kind === "report" && block.report) {
            const displays = block.compatible_displays.map((key) => [key, window.charts.DISPLAY_LABELS[key]]);
            if (!block.compatible_displays.includes(block.display)) {
                displays.unshift([block.display, `${window.charts.DISPLAY_LABELS[block.display] || block.display} (incompatible)`]);
            }
            nodes.push(select(window.t("Affichage"), displays, block.display, (display) => patchBlock(block, { display }, true)));
            const display = effectiveDisplay(block);
            if (display === "sankey") {
                const directions = block.sankey_directions.map((key) => [key, window.charts.SANKEY_DIRECTION_LABELS[key]]);
                nodes.push(
                    select(window.t("Sens du Sankey"), directions, block.options.direction, (direction) =>
                        patchBlock(block, { options: { direction } }, true)
                    ),
                    select(
                        window.t("Profondeur"),
                        [
                            ["1", window.t("Catégories")],
                            ["2", window.t("Avec sous-catégories")],
                        ],
                        block.options.depth,
                        (depth) => patchBlock(block, { options: { depth: Number(depth) } }, true)
                    )
                );
            } else if (SECTION_DISPLAYS.includes(display) && block.report.config.direction === "all") {
                const sections = [
                    ["expense", window.t("Dépenses")],
                    ["income", window.t("Revenus")],
                ];
                if (display === "kpi") {
                    sections.push(["balance", window.t("Solde")]);
                }
                if (window.charts.BOTH_DISPLAYS.includes(display)) {
                    sections.push(["both", window.t("Dépenses et revenus")]);
                }
                nodes.push(
                    select(window.t("Partie de l'état"), sections, block.options.section, (section) =>
                        patchBlock(block, { options: { section } }, true)
                    )
                );
            }
            if (PERIOD_TOTAL_DISPLAYS.includes(display)) {
                const label = el("label", "check dash-period-check");
                label.title = window.t("Affiche le solde de toute la période sous les dates");
                const box = document.createElement("input");
                box.type = "checkbox";
                box.checked = Boolean(block.options.show_period_total);
                box.addEventListener("change", () =>
                    patchBlock(block, { options: { show_period_total: box.checked } }, true)
                );
                label.append(box, ` ${window.t("Solde de la période")}`);
                nodes.push(label);
            }
        }
        const remove = window.ui.iconButton("trash-2", window.t("Retirer ce bloc"), "small");
        remove.addEventListener("click", () => removeBlock(block));
        nodes.push(remove);
        tools.replaceChildren(...nodes);
    }

    /**
     * Build the card of a block (head, edit tools, empty body). The head also holds the "show
     * all" button of a table block, hidden until the table overflows its box (syncExpandButton).
     */
    function buildCard(block) {
        const card = el("section", `card flush dash-block w-${block.width}`);
        card.classList.toggle("is-expanded", state.expanded.has(block.id));
        card.dataset.blockId = String(block.id);
        const head = el("div", "card-head");
        head.appendChild(el("span", "badge dash-rank"));
        const title = el("h2");
        if (block.kind === "report" && block.report) {
            const link = el("button", "dash-title-link", block.label);
            link.type = "button";
            link.title = window.t("Ouvrir cet état dans l'onglet États");
            // A visible sign that the title opens the report (I-134: nothing showed it before).
            const icon = window.ui.icon("external-link");
            icon.classList.add("dash-title-icon");
            link.appendChild(icon);
            link.addEventListener("click", () => {
                if (!state.editing) {
                    window.openSavedReport(block.report.id);
                }
            });
            title.appendChild(link);
        } else {
            title.textContent = block.label;
        }
        head.appendChild(title);
        head.appendChild(el("span", "hint dash-meta", BUILTIN_HINTS[block.builtin_key] || ""));
        const expand = window.ui.iconButton("chevrons-up-down", window.t("Afficher tout le tableau"), "dash-expand");
        expand.hidden = true;
        expand.addEventListener("click", () => toggleExpanded(block));
        head.appendChild(expand);
        const tools = el("div", "dash-tools");
        head.appendChild(tools);
        card.appendChild(head);
        card.appendChild(el("div", "dash-body"));
        buildTools(block, tools);
        return card;
    }

    /** Number the cards in reading order and disable the move buttons at both ends. */
    function syncRanks() {
        state.blocks.forEach((block, index) => {
            const card = state.cards.get(block.id);
            if (!card) {
                return;
            }
            card.querySelector(".dash-rank").textContent = String(index + 1);
            card.querySelector('[data-move="-1"]').disabled = index === 0;
            card.querySelector('[data-move="1"]').disabled = index === state.blocks.length - 1;
        });
    }

    /** Draw every card of the dashboard and load each block. */
    function renderGrid() {
        const container = grid();
        for (const blockId of state.charts.keys()) {
            destroyChart(blockId);
        }
        state.cards.clear();
        state.data.clear();
        state.sizeWatcher?.disconnect();
        if (state.blocks.length === 0) {
            container.replaceChildren(
                el("p", "hint dash-empty", window.t("Le tableau de bord est vide. Utilisez Personnaliser, puis Ajouter un bloc."))
            );
            return;
        }
        const cards = state.blocks.map((block) => {
            const card = buildCard(block);
            state.cards.set(block.id, card);
            return card;
        });
        container.replaceChildren(...cards);
        syncRanks();
        state.blocks.forEach((block) => fillBlock(block));
    }

    /**
     * Load the block list and draw the dashboard. A failure is shown in place of the grid,
     * with a button to try again.
     */
    async function loadDashboard() {
        const container = grid();
        if (!container) {
            return;
        }
        state.generation += 1;
        const generation = state.generation;
        state.loading = true;
        let blocks;
        try {
            blocks = await window.api.listDashboardBlocks();
        } catch (error) {
            if (generation !== state.generation) {
                return;
            }
            state.loading = false;
            window.ui.loadError(container, window.t("Le tableau de bord n'a pas pu être chargé"), error, loadDashboard);
            return;
        }
        if (generation !== state.generation) {
            return;
        }
        state.loading = false;
        state.blocks = blocks;
        state.summary = null;
        renderGrid();
    }

    // ---- Edit actions (each one is saved at once) ----

    /** Swap a block with its neighbour in reading order. */
    async function moveBlock(block, delta) {
        const index = state.blocks.findIndex((item) => item.id === block.id);
        const target = index + delta;
        if (index < 0 || target < 0 || target >= state.blocks.length) {
            return;
        }
        const order = state.blocks.slice();
        [order[index], order[target]] = [order[target], order[index]];
        try {
            await window.api.orderDashboardBlocks(order.map((item) => item.id));
        } catch (error) {
            window.showToast(error.message, true);
            return;
        }
        state.blocks = order;
        const container = grid();
        for (const item of order) {
            container.appendChild(state.cards.get(item.id));
        }
        syncRanks();
        // Moving the card in the page drops the focus: put it back on the button used,
        // or on its opposite when the block reached an end.
        const card = state.cards.get(block.id);
        const used = card.querySelector(`[data-move="${delta}"]`);
        (used.disabled ? card.querySelector(`[data-move="${-delta}"]`) : used).focus();
    }

    /**
     * Save a change to a block and refresh its card.
     * @param {object} block
     * @param {object} payload body of PATCH /dashboard/blocks/{id}
     * @param {boolean} refill true when the data or the drawing changes
     */
    async function patchBlock(block, payload, refill) {
        const card = state.cards.get(block.id);
        let updated;
        try {
            updated = await window.api.updateDashboardBlock(block.id, payload);
        } catch (error) {
            window.showToast(error.message, true);
            buildTools(block, card.querySelector(".dash-tools"));
            syncRanks();
            return;
        }
        Object.assign(block, updated);
        // Only the width class changes: rewriting className would drop is-expanded and is-empty.
        card.classList.remove(...Object.keys(WIDTH_LABELS).map((width) => `w-${width}`));
        card.classList.add(`w-${block.width}`);
        buildTools(block, card.querySelector(".dash-tools"));
        syncRanks();
        if (refill) {
            fillBlock(block);
        }
    }

    /** Remove a block; offers to delete its report when no other block draws it. */
    async function removeBlock(block) {
        let deleteReport = false;
        const shared = state.blocks.some((item) => item.id !== block.id && item.saved_report_id === block.saved_report_id);
        if (block.kind === "report" && block.report && !shared) {
            deleteReport = await window.ui.confirm({
                title: window.t("Supprimer aussi l'état \"{name}\" ?", { name: block.report.name }),
                message: window.t("Le bloc est retiré dans les deux cas. Garder l'état le laisse disponible dans l'onglet États."),
                confirmLabel: window.t("Supprimer l'état"),
                cancelLabel: window.t("Garder l'état"),
                danger: true,
            });
        }
        try {
            await window.api.removeDashboardBlock(block.id, deleteReport);
        } catch (error) {
            window.showToast(error.message, true);
            return;
        }
        destroyChart(block.id);
        state.cards.get(block.id)?.remove();
        state.cards.delete(block.id);
        state.data.delete(block.id);
        // By id: a reload during the call replaced the objects of state.blocks.
        state.blocks = state.blocks.filter((item) => item.id !== block.id);
        if (state.loading) {
            // The reload under way read the list before the removal: its answer would bring the block back.
            loadDashboard();
        }
        if (state.blocks.length === 0) {
            renderGrid();
        } else {
            syncRanks();
        }
        window.showToast(deleteReport ? window.t("Bloc retiré, état supprimé") : window.t("Bloc retiré"));
    }

    /** Switch the edit mode on or off. */
    function setEditing(editing) {
        state.editing = editing;
        grid().classList.toggle("editing", editing);
        const toggle = document.getElementById("dashboard-edit-toggle");
        toggle.textContent = editing ? window.t("Terminer") : window.t("Personnaliser");
        toggle.classList.toggle("primary", editing);
        document.getElementById("dashboard-add").hidden = !editing;
    }

    // ---- "Add a block" dialog ----

    const field = (id) => document.getElementById(id);

    /** Copy the options of a select of the Etats form, so both forms offer the same choices. */
    function copyOptions(sourceId, target, skip = []) {
        target.replaceChildren();
        for (const option of field(sourceId).options) {
            if (!skip.includes(option.value)) {
                target.add(new Option(option.text, option.value));
            }
        }
    }

    /** Pivot parameters of the report described in the dialog ("new report" source). */
    function newReportConfig() {
        return {
            period: field("dashboard-add-period").value,
            rows: field("dashboard-add-rows").value,
            columns: field("dashboard-add-columns").value,
            direction: field("dashboard-add-direction").value,
        };
    }

    /** Show the fields of the chosen source and refresh the display choices. */
    function syncAddDialog() {
        const source = field("dashboard-add-source").value;
        for (const node of document.querySelectorAll("#dashboard-add-dialog [data-source]")) {
            node.hidden = !node.dataset.source.split(" ").includes(source);
        }
        const displaySelect = field("dashboard-add-display");
        const previous = displaySelect.value;
        let config = null;
        if (source === "new") {
            config = newReportConfig();
        } else if (source === "report") {
            const option = field("dashboard-add-report").selectedOptions[0];
            config = option ? JSON.parse(option.dataset.config) : null;
        }
        displaySelect.replaceChildren();
        if (config) {
            for (const key of window.charts.compatibleDisplays(config)) {
                displaySelect.add(new Option(window.charts.DISPLAY_LABELS[key], key));
            }
            displaySelect.value = [...displaySelect.options].some((option) => option.value === previous) ? previous : "table";
        }
        if (source === "builtin") {
            const option = field("dashboard-add-builtin").selectedOptions[0];
            field("dashboard-add-width").value = option ? option.dataset.width : "half";
        }
    }

    /** Open the dialog with the current saved reports and the built-in blocks not shown yet. */
    async function openAddDialog() {
        let reports;
        try {
            reports = await window.api.listPivotFavorites();
        } catch (error) {
            window.showToast(error.message, true);
            return;
        }
        const reportSelect = field("dashboard-add-report");
        reportSelect.replaceChildren();
        for (const report of reports) {
            const option = new Option(report.name, String(report.id));
            option.dataset.config = JSON.stringify(report.config);
            reportSelect.add(option);
        }
        const builtinSelect = field("dashboard-add-builtin");
        builtinSelect.replaceChildren();
        const shown = new Set(state.blocks.map((block) => block.builtin_key));
        for (const [key, label] of Object.entries(BUILTIN_LABELS)) {
            if (!shown.has(key)) {
                const option = new Option(label, key);
                option.dataset.width = key === "net_worth" || key === "alerts" ? "full" : "half";
                builtinSelect.add(option);
            }
        }
        copyOptions("pivot-period", field("dashboard-add-period"), ["custom"]);
        copyOptions("pivot-rows", field("dashboard-add-rows"));
        copyOptions("pivot-columns", field("dashboard-add-columns"));
        copyOptions("pivot-direction", field("dashboard-add-direction"));
        field("dashboard-add-period").value = "year";
        field("dashboard-add-rows").value = "category_tree";
        field("dashboard-add-columns").value = "month";
        field("dashboard-add-direction").value = "all";
        field("dashboard-add-name").value = "";
        field("dashboard-add-width").value = "half";

        const source = field("dashboard-add-source");
        source.querySelector('option[value="report"]').disabled = reports.length === 0;
        source.querySelector('option[value="builtin"]').disabled = builtinSelect.options.length === 0;
        source.value = reports.length > 0 ? "report" : "new";
        syncAddDialog();
        field("dashboard-add-dialog").showModal();
    }

    /** Create the block described in the dialog; the dialog stays open on a refusal. */
    async function submitAddDialog() {
        const source = field("dashboard-add-source").value;
        const payload = { width: field("dashboard-add-width").value };
        if (source === "builtin") {
            payload.builtin_key = field("dashboard-add-builtin").value;
        } else {
            payload.display = field("dashboard-add-display").value;
            if (source === "report") {
                payload.saved_report_id = Number(field("dashboard-add-report").value);
            } else {
                const name = field("dashboard-add-name").value.trim();
                if (!name) {
                    window.showToast(window.t("Donnez un nom à l'état"), true);
                    field("dashboard-add-name").focus();
                    return;
                }
                payload.report = { name, config: newReportConfig() };
            }
        }
        let block;
        try {
            block = await window.api.addDashboardBlock(payload);
        } catch (error) {
            window.showToast(error.message, true);
            return;
        }
        field("dashboard-add-dialog").close();
        const wasEmpty = state.blocks.length === 0;
        state.blocks.push(block);
        if (wasEmpty) {
            renderGrid();
        } else {
            const card = buildCard(block);
            state.cards.set(block.id, card);
            grid().appendChild(card);
            syncRanks();
            fillBlock(block);
        }
        state.cards.get(block.id).scrollIntoView({ block: "nearest", behavior: "smooth" });
        window.showToast(window.t("Bloc ajouté"));
    }

    function initDashboard() {
        if (!grid()) {
            return;
        }
        field("dashboard-edit-toggle").addEventListener("click", () => setEditing(!state.editing));
        field("dashboard-add").addEventListener("click", openAddDialog);
        const dialog = field("dashboard-add-dialog");
        dialog.addEventListener("change", syncAddDialog);
        dialog.addEventListener("click", (event) => {
            if (event.target === dialog) {
                dialog.close();
            }
        });
        field("dashboard-add-cancel").addEventListener("click", () => dialog.close());
        field("dashboard-add-form").addEventListener("submit", (event) => {
            event.preventDefault();
            window.ui.busy(field("dashboard-add-submit"), submitAddDialog);
        });
        // A canvas does not follow CSS: redraw the charts in the colours of the new theme.
        document.addEventListener("theme:changed", () => state.blocks.forEach((block) => drawBlock(block)));
    }

    // Registered while the script loads, before tabs.js shows the first page at DOMContentLoaded.
    // Reloaded each time the page is shown, so figures follow imports and edits made elsewhere.
    window.onTabShown("tab-summary", () => loadDashboard());
    document.addEventListener("DOMContentLoaded", initDashboard);
})();

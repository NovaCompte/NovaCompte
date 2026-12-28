// "Regles" page: proposed rules, rules list, editor with live preview (sub-view Regles),
// conflicts and unrecognized payees (sub-view Diagnostic) and classifier settings
// (sub-view Classifieur). The editor is hidden until a rule is created or edited.
// All data is inserted with textContent / createElement, never innerHTML.
(function () {
    "use strict";

    const FIELD_LABELS = { payee: window.t("Libellé"), memo: window.t("Mémo"), raw_payee: window.t("Libellé brut") };
    const MATCH_LABELS = {
        contient: window.t("contient"),
        exact: window.t("est exactement"),
        regex: window.t("correspond à (regex)"),
        commence: window.t("commence par"),
    };
    const DIRECTION_LABELS = { any: window.t("Tous"), expense: window.t("Dépense"), income: window.t("Revenu") };
    const SOURCE_LABELS = { user: window.t("Utilisateur"), claude: "Claude" };
    const PREVIEW_DELAY_MS = 400;
    const THRESHOLD_DEFAULTS = {
        classifier_auto_threshold: 0.95,
        classifier_suggest_threshold: 0.6,
    };
    const THRESHOLD_INPUTS = {
        classifier_auto_threshold: "classifier-auto-threshold",
        classifier_suggest_threshold: "classifier-suggest-threshold",
    };

    let categories = [];
    let categoriesById = {};
    let accounts = [];
    let accountsById = {};
    let rules = [];
    let referencePromise = null;
    let tabLoaded = false;
    let editingRule = null; // { id, status } of the saved rule in the editor, or null
    let previewTimer = null;
    let previewSeq = 0;
    let busy = false;
    const savedThresholds = {};

    const byId = (id) => document.getElementById(id);

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined && text !== null) node.textContent = text;
        return node;
    }

    function cell(text, className) {
        return el("td", className, text);
    }

    function actionButton(label, className, onClick) {
        const button = el("button", className, label);
        button.type = "button";
        button.addEventListener("click", onClick);
        return button;
    }

    function notify(message, isError = false) {
        window.showToast(message, isError);
    }

    // ---- Labels ----

    function categoryLabel(category) {
        const parent = category.parent_id ? categoriesById[category.parent_id] : null;
        return parent ? `${parent.name} > ${category.name}` : category.name;
    }

    const TRANSFER_PREFIX = "transfer:";

    /** What a rule does in plain words: "Virement : <compte>" or the category path. */
    function ruleTarget(rule) {
        if (rule.transfer_account_id) {
            return window.t("Virement : {name}", { name: accountsById[rule.transfer_account_id]?.name ?? "?" });
        }
        return categoryPath(rule.category_id);
    }

    /** True when a rule payload names a target (a category or a transfer account). */
    function hasTarget(payload) {
        return payload.category_id !== null || payload.transfer_account_id !== null;
    }

    function categoryPath(categoryId) {
        const category = categoriesById[categoryId];
        return category ? categoryLabel(category) : "?";
    }

    function describeConditions(rule) {
        const all = [{ field: rule.field, match_type: rule.match_type, pattern: rule.pattern }].concat(
            rule.extra_conditions || []
        );
        let text = all
            .map((c) => `${FIELD_LABELS[c.field] ?? c.field} ${MATCH_LABELS[c.match_type] ?? c.match_type} ${c.pattern}`)
            .join(` ${window.t("et")} `);
        const extras = [];
        if (rule.direction && rule.direction !== "any") {
            extras.push(DIRECTION_LABELS[rule.direction] ?? rule.direction);
        }
        if (rule.amount_min !== null && rule.amount_min !== undefined) {
            extras.push(`montant >= ${rule.amount_min}`);
        }
        if (rule.amount_max !== null && rule.amount_max !== undefined) {
            extras.push(`montant <= ${rule.amount_max}`);
        }
        if (extras.length) {
            text += ` (${extras.join(", ")})`;
        }
        return text;
    }

    // ---- Reference data and selects ----

    function fillSelect(select, firstLabel, items, selectedValue) {
        select.replaceChildren();
        const first = el("option", null, firstLabel);
        first.value = "";
        select.appendChild(first);
        for (const item of items) {
            const option = el("option", null, item.label);
            option.value = String(item.value);
            if (item.depth !== undefined) {
                // Read by combo.js: sub-categories indented under their parent.
                option.dataset.depth = String(item.depth);
                option.dataset.name = item.name;
            }
            select.appendChild(option);
        }
        select.value = selectedValue === null || selectedValue === undefined ? "" : String(selectedValue);
    }

    /**
     * Fill the rule target select: active categories (plus the selected one, which may be
     * archived) and, under "Virements", one entry per open account (plus the selected one,
     * which may have been closed since). Option values are a category id or "transfer:<id>".
     * @param {number|null} selectedId selected category id
     * @param {number|null} selectedTransferId selected transfer account id
     */
    function fillEditorCategories(selectedId, selectedTransferId = null) {
        const items = orderedCategoryItems(categories.filter((c) => !c.is_archived || c.id === selectedId));
        const select = byId("rule-category");
        fillSelect(select, window.t("(choisir une catégorie ou un virement)"), items, selectedId);
        const targets = accounts.filter((a) => !a.is_closed || a.id === selectedTransferId);
        if (targets.length > 0) {
            const group = document.createElement("optgroup");
            group.label = window.t("Virements");
            for (const account of targets) {
                const option = el("option", null, `${window.t("Virement : {name}", { name: account.name })}${account.is_closed ? ` ${window.t("(clos)")}` : ""}`);
                option.value = `${TRANSFER_PREFIX}${account.id}`;
                group.appendChild(option);
            }
            select.insertBefore(group, select.children[1] ?? null);
        }
        if (selectedTransferId) {
            select.value = `${TRANSFER_PREFIX}${selectedTransferId}`;
        }
    }

    /**
     * Select items for categories: each parent then its sub-categories, by name.
     * @param {object[]} list categories
     * @returns {{value: number, label: string, depth: number, name: string}[]}
     */
    function orderedCategoryItems(list) {
        return window.ui.orderCategories(list).map(({ category, depth }) => ({
            value: category.id,
            label: categoryLabel(category),
            depth,
            name: category.name,
        }));
    }

    function selectedNumber(id) {
        const value = byId(id).value;
        return value === "" ? null : Number(value);
    }

    // Fetches categories and accounts again and rebuilds the selects, keeping what
    // is currently selected. The editor content is left alone.
    async function loadReference() {
        [categories, accounts] = await Promise.all([window.api.listCategories(), window.api.listAccounts()]);
        categoriesById = Object.fromEntries(categories.map((c) => [c.id, c]));
        accountsById = Object.fromEntries(accounts.map((a) => [a.id, a]));
        const filterItems = orderedCategoryItems(categories);
        fillSelect(byId("rules-filter-category"), window.t("Toutes catégories"), filterItems, selectedNumber("rules-filter-category"));
        fillSelect(
            byId("rule-account"),
            window.t("(tous les comptes)"),
            // Closed accounts last, marked, so an existing scope stays selectable.
            [
                ...window.ui.accountsMenuOrder(accounts.filter((a) => !a.is_closed)),
                ...window.ui.accountsMenuOrder(accounts.filter((a) => a.is_closed)),
            ].map((a) => ({
                value: a.id,
                label: a.is_closed ? `${a.name} (clos)` : a.name,
            })),
            selectedNumber("rule-account")
        );
        // The editor's list holds categories and transfer targets ("transfer:<id>").
        const target = targetFromSelect(byId("rule-category").value);
        fillEditorCategories(target.category_id, target.transfer_account_id);
    }

    // First use only: loads the reference data and blanks the editor.
    function ensureReference() {
        if (!referencePromise) {
            referencePromise = (async () => {
                await loadReference();
                loadRuleIntoEditor({});
            })().catch((error) => {
                referencePromise = null;
                throw error;
            });
        }
        return referencePromise;
    }

    // ---- Rules: proposed cards and table ----

    function updateProposedBadge(list) {
        const badge = byId("rules-proposed-badge");
        if (!badge) return;
        const count = list.filter((r) => r.status === "proposed").length;
        badge.textContent = String(count);
        badge.hidden = count === 0;
    }

    function renderProposed() {
        const container = byId("rules-proposed");
        const proposed = rules.filter((r) => r.status === "proposed");
        container.replaceChildren();
        byId("rules-proposed-empty").hidden = proposed.length > 0;
        // Nothing proposed: the whole block steps aside.
        byId("rules-proposed-card").hidden = proposed.length === 0;
        for (const rule of proposed) {
            const card = el("div", "rule-card");
            card.dataset.ruleId = rule.id;
            card.appendChild(el("div", "rule-card-title", describeConditions(rule)));
            const meta = window.tn(rule.match_count ?? 0, "Cible : {target} - {count} opération correspondante", "Cible : {target} - {count} opérations correspondantes", { target: ruleTarget(rule) });
            card.appendChild(el("div", "rule-card-meta", meta));
            if (rule.note) {
                card.appendChild(el("p", "rule-card-note", rule.note));
            }
            if (rule.problem) {
                card.appendChild(el("p", "rule-problem", rule.problem));
            }
            const buttons = el("div", "rule-card-actions");
            buttons.append(
                actionButton(window.t("Activer"), "small primary", () => activateRule(rule.id)),
                actionButton(window.t("Modifier"), "small", () => window.openRuleEditor(rule)),
                actionButton(window.t("Rejeter"), "small danger", () => rejectRule(rule.id))
            );
            card.appendChild(buttons);
            container.appendChild(card);
        }
    }

    function ruleMatchesFilters(rule, text, categoryId) {
        if (categoryId && rule.category_id !== categoryId) return false;
        if (!text) return true;
        const account = rule.scope_account_id ? accountsById[rule.scope_account_id]?.name ?? "" : "";
        const haystack = [rule.name ?? "", describeConditions(rule), ruleTarget(rule), account]
            .join(" ")
            .toLowerCase();
        return haystack.includes(text);
    }

    function renderTable() {
        const tbody = byId("rules-tbody");
        const text = byId("rules-filter-text").value.trim().toLowerCase();
        const categoryId = Number(byId("rules-filter-category").value) || null;
        const visible = rules
            .filter((r) => r.status !== "proposed" && ruleMatchesFilters(r, text, categoryId))
            .sort((a, b) => b.priority - a.priority || a.id - b.id);
        tbody.replaceChildren();
        byId("rules-empty").hidden = visible.length > 0;
        byId("rules-table").hidden = visible.length === 0;
        for (const rule of visible) {
            const row = el("tr");
            row.dataset.ruleId = rule.id;
            row.classList.toggle("rule-disabled", rule.status !== "active");

            const toggleCell = el("td");
            const toggle = el("input");
            toggle.type = "checkbox";
            toggle.className = "switch";
            toggle.checked = rule.status === "active";
            toggle.setAttribute("aria-label", window.t("Règle active"));
            toggle.addEventListener("change", () => toggleRule(rule, toggle.checked));
            toggleCell.appendChild(toggle);

            const conditionCell = el("td", "rule-conditions-cell");
            if (rule.name) {
                conditionCell.appendChild(el("strong", null, rule.name));
                conditionCell.appendChild(el("br"));
            }
            conditionCell.appendChild(document.createTextNode(describeConditions(rule)));
            if (rule.problem) {
                conditionCell.appendChild(el("div", "rule-problem", rule.problem));
            }

            const actions = el("td", "actions");
            const actionGroup = el("span", "row-actions");
            const editButton = window.ui.iconButton("pencil", window.t("Modifier cette règle"));
            editButton.addEventListener("click", () => window.openRuleEditor(rule));
            const deleteButton = window.ui.iconButton("trash-2", window.t("Supprimer cette règle"), "danger");
            deleteButton.addEventListener("click", () => deleteRule(rule.id));
            actionGroup.append(editButton, deleteButton);
            actions.appendChild(actionGroup);

            row.append(
                toggleCell,
                conditionCell,
                cell(ruleTarget(rule)),
                cell(rule.scope_account_id ? accountsById[rule.scope_account_id]?.name ?? "?" : window.t("Tous")),
                cell(String(rule.priority), "num"),
                cell(String(rule.match_count ?? 0), "num"),
                cell(SOURCE_LABELS[rule.source] ?? rule.source),
                actions
            );
            tbody.appendChild(row);
        }
    }

    // After a change from elsewhere, keep the editor in step with the saved status.
    function syncEditorWithRules() {
        if (!editingRule) return;
        const current = rules.find((r) => r.id === editingRule.id);
        if (!current) {
            loadRuleIntoEditor({});
            return;
        }
        editingRule.status = current.status;
        updateEditorChrome();
    }

    async function refreshRules() {
        rules = await window.api.listRules(true);
        updateProposedBadge(rules);
        renderProposed();
        renderTable();
        syncEditorWithRules();
    }

    function loadSideLists() {
        return Promise.all([loadConflicts(), loadUnrecognized()]);
    }

    async function refreshSideLists() {
        await loadSideLists();
        const refresh = window.transactionsUi && window.transactionsUi.refreshTable;
        if (refresh) {
            refresh();
        }
    }

    async function guarded(action) {
        try {
            await action();
        } catch (error) {
            notify(error.message, true);
        }
    }

    function activateRule(id) {
        return guarded(async () => {
            await window.api.activateRule(id);
            notify(window.t("Règle activée"));
            await refreshRules();
            await refreshSideLists();
        });
    }

    /**
     * Activate every proposed rule after one confirmation. The rules are activated one
     * by one with the existing route (no bulk endpoint): a failure stops the loop and
     * the list is re-read so it shows what was really activated.
     */
    async function activateAllProposed() {
        const proposed = rules.filter((r) => r.status === "proposed");
        if (proposed.length === 0) return;
        const confirmed = await window.ui.confirm({
            title: window.tn(proposed.length, "Activer la règle proposée ?", "Activer les {count} règles proposées ?"),
            message: window.t("Elles s'appliqueront aux prochains imports. Les opérations déjà présentes ne changent pas."),
            confirmLabel: window.t("Tout activer"),
        });
        if (!confirmed) return;
        let done = 0;
        try {
            for (const rule of proposed) {
                await window.api.activateRule(rule.id);
                done += 1;
            }
            notify(window.tn(done, "{count} règle activée", "{count} règles activées"));
        } catch (error) {
            notify(window.t("{done} sur {count} activée(s) : {message}", { done, count: proposed.length, message: error.message }), true);
        }
        await guarded(async () => {
            await refreshRules();
            await refreshSideLists();
        });
    }

    async function rejectRule(id) {
        const confirmed = await window.ui.confirm({
            title: window.t("Rejeter cette règle proposée ?"),
            message: window.t("La proposition est supprimée."),
            confirmLabel: window.t("Rejeter"),
            danger: true,
        });
        if (!confirmed) return;
        await guarded(async () => {
            await window.api.deleteRule(id);
            notify(window.t("Règle rejetée"));
            await refreshRules();
        });
    }

    async function deleteRule(id) {
        const confirmed = await window.ui.confirm({
            title: window.t("Supprimer cette règle ?"),
            message: window.t("Les opérations déjà catégorisées gardent leur catégorie."),
            confirmLabel: window.t("Supprimer"),
            danger: true,
        });
        if (!confirmed) return;
        await guarded(async () => {
            await window.api.deleteRule(id);
            notify(window.t("Règle supprimée"));
            await refreshRules();
            await refreshSideLists();
        });
    }

    function toggleRule(rule, active) {
        return guarded(async () => {
            try {
                await (active ? window.api.activateRule(rule.id) : window.api.disableRule(rule.id));
            } catch (error) {
                notify(error.message, true);
            }
            // Re-read either way so the switch shows the real status.
            await refreshRules();
            await refreshSideLists();
        });
    }

    // ---- Editor ----

    function conditionRows() {
        return Array.from(byId("rule-conditions").querySelectorAll(".rule-condition-row"));
    }

    function refreshConditionRows() {
        const rows = conditionRows();
        rows.forEach((row, index) => {
            row.querySelector(".rule-condition-join").textContent = index === 0 ? window.t("Si") : window.t("Et");
            row.querySelector("[data-remove-condition]").disabled = rows.length === 1;
        });
    }

    function optionSelect(labels, ariaLabel, selected) {
        const select = el("select");
        select.setAttribute("aria-label", ariaLabel);
        for (const [value, label] of Object.entries(labels)) {
            const option = el("option", null, label);
            option.value = value;
            select.appendChild(option);
        }
        select.value = selected;
        return select;
    }

    function addConditionRow(condition) {
        const row = el("div", "rule-condition-row");
        const fieldSelect = optionSelect(FIELD_LABELS, window.t("Champ"), condition.field || "payee");
        fieldSelect.dataset.part = "field";
        const matchSelect = optionSelect(MATCH_LABELS, window.t("Type de correspondance"), condition.match_type || "contient");
        matchSelect.dataset.part = "match_type";
        const pattern = el("input");
        pattern.type = "text";
        pattern.placeholder = window.t("Motif");
        pattern.setAttribute("aria-label", window.t("Motif"));
        pattern.dataset.part = "pattern";
        pattern.value = condition.pattern || "";
        const remove = actionButton(window.t("Retirer"), "small", () => {
            row.remove();
            refreshConditionRows();
            schedulePreview();
        });
        remove.dataset.removeCondition = "1";
        row.append(el("span", "rule-condition-join"), fieldSelect, matchSelect, pattern, remove);
        byId("rule-conditions").appendChild(row);
        refreshConditionRows();
    }

    function updateEditorChrome() {
        const title = byId("rule-editor-title");
        const hint = byId("rule-editor-hint");
        const notActive = editingRule && editingRule.status !== "active";
        title.textContent = editingRule ? window.t("Modifier la règle #{id}", { id: editingRule.id }) : window.t("Nouvelle règle");
        hint.hidden = !notActive;
        if (editingRule && editingRule.status === "proposed") {
            hint.textContent =
                window.t("Règle proposée : l'enregistrer ne l'active pas. Utiliser Activer dans la liste des règles proposées.");
        } else if (notActive) {
            hint.textContent = window.t("Règle désactivée : l'enregistrer ne la reactive pas. Utiliser l'interrupteur de la liste.");
        }
        for (const id of ["rule-apply-uncategorized", "rule-apply-all"]) {
            byId(id).disabled = busy || Boolean(notActive);
            byId(id).title = notActive ? window.t("Une règle doit être active pour être appliquée") : "";
        }
        byId("rule-save").disabled = busy;
    }

    // draft: a saved rule (has id) or a draft from /draft-from-transaction.
    function loadRuleIntoEditor(draft) {
        previewSeq += 1;
        clearTimeout(previewTimer);
        editingRule = draft.id ? { id: draft.id, status: draft.status } : null;
        const container = byId("rule-conditions");
        container.replaceChildren();
        const first = { field: draft.field, match_type: draft.match_type, pattern: draft.pattern };
        for (const condition of [first].concat(draft.extra_conditions || [])) {
            addConditionRow(condition);
        }
        byId("rule-direction").value = draft.direction || "any";
        byId("rule-amount-min").value = draft.amount_min ?? "";
        byId("rule-amount-max").value = draft.amount_max ?? "";
        byId("rule-account").value = draft.scope_account_id ? String(draft.scope_account_id) : "";
        fillEditorCategories(draft.category_id ?? null, draft.transfer_account_id ?? null);
        byId("rule-priority").value = String(draft.priority ?? 0);
        byId("rule-name").value = draft.name ?? "";
        byId("rule-note").value = draft.note ?? "";
        updateEditorChrome();
        runPreview();
    }

    function numberOrNull(value) {
        return value === "" ? null : Number(value);
    }

    // Returns the RuleCreate body (without status), or null while the main pattern is blank.
    function buildPayload() {
        const conditions = conditionRows().map((row) => ({
            field: row.querySelector('[data-part="field"]').value,
            match_type: row.querySelector('[data-part="match_type"]').value,
            pattern: row.querySelector('[data-part="pattern"]').value.trim(),
        }));
        if (conditions.length === 0 || !conditions[0].pattern) {
            return null;
        }
        const [main, ...extras] = conditions;
        return {
            field: main.field,
            match_type: main.match_type,
            pattern: main.pattern,
            extra_conditions: extras.filter((c) => c.pattern),
            direction: byId("rule-direction").value,
            amount_min: numberOrNull(byId("rule-amount-min").value),
            amount_max: numberOrNull(byId("rule-amount-max").value),
            scope_account_id: numberOrNull(byId("rule-account").value),
            ...targetFromSelect(byId("rule-category").value),
            priority: parseInt(byId("rule-priority").value, 10) || 0,
            name: byId("rule-name").value.trim() || null,
            note: byId("rule-note").value.trim() || null,
        };
    }

    /** Split the target select value into {category_id, transfer_account_id}, one of them null. */
    function targetFromSelect(value) {
        if (value.startsWith(TRANSFER_PREFIX)) {
            return { category_id: null, transfer_account_id: Number(value.slice(TRANSFER_PREFIX.length)) };
        }
        return { category_id: numberOrNull(value), transfer_account_id: null };
    }

    function renderPreviewMessage(text, isError = false) {
        const box = byId("rule-preview");
        box.replaceChildren(el("p", isError ? "mcp-hint err" : "mcp-hint", text));
    }

    function renderPreview(result, hasCategory) {
        const box = byId("rule-preview");
        box.replaceChildren();
        const parts = [
            window.tn(result.match_count, "{count} opération correspondante", "{count} opérations correspondantes"),
            window.tn(result.uncategorized_count, "dont {count} non catégorisée", "dont {count} non catégorisées"),
        ];
        if (hasCategory) {
            parts.push(window.tn(result.would_change_count, "{count} changerait de catégorie", "{count} changeraient de catégorie"));
        }
        const summary = parts.join(", ");
        box.appendChild(el("p", "rule-preview-summary", summary));
        const samples = (result.samples || []).slice(0, 20);
        if (samples.length === 0) return;
        const wrapper = el("div", "table-scroll");
        const table = el("table", "rule-preview-table");
        const head = el("tr");
        for (const label of [window.t("Date"), window.t("Compte"), window.t("Libellé"), window.t("Mémo"), window.t("Montant"), window.t("Catégorie actuelle")]) {
            head.appendChild(el("th", label === window.t("Montant") ? "num" : null, label));
        }
        const thead = el("thead");
        thead.appendChild(head);
        const tbody = el("tbody");
        for (const sample of samples) {
            const row = el("tr");
            const amount = cell(formatAmount(sample.amount), "num amount");
            amount.classList.toggle("negative", sample.amount < 0);
            row.append(
                cell(window.ui.date(sample.date)),
                cell(sample.account_name),
                cell(sample.payee),
                cell(sample.memo),
                amount,
                cell(sample.current_category_path || window.t("(aucune)"))
            );
            tbody.appendChild(row);
        }
        table.append(thead, tbody);
        wrapper.appendChild(table);
        box.appendChild(wrapper);
    }

    // The preview endpoint requires a target: when none is chosen yet, any category
    // stands in and the "would change" counter is left out.
    function previewBody(payload) {
        if (hasTarget(payload)) return payload;
        if (categories.length === 0) return null;
        return { ...payload, category_id: categories[0].id };
    }

    async function fetchPreview(payload) {
        const body = previewBody(payload);
        if (!body) throw new Error(window.t("Aucune catégorie disponible"));
        return window.api.previewRule(body);
    }

    async function runPreview() {
        const seq = ++previewSeq;
        const payload = buildPayload();
        if (!payload) {
            renderPreviewMessage(window.t("Saisir un motif pour voir l'aperçu."));
            return;
        }
        try {
            const result = await fetchPreview(payload);
            if (seq !== previewSeq) return;
            renderPreview(result, hasTarget(payload));
        } catch (error) {
            if (seq !== previewSeq) return;
            renderPreviewMessage(window.t("Aperçu indisponible : {message}", { message: error.message }), true);
        }
    }

    function schedulePreview() {
        previewSeq += 1; // a response still in flight is now stale
        clearTimeout(previewTimer);
        previewTimer = setTimeout(runPreview, PREVIEW_DELAY_MS);
    }

    function validatedPayload() {
        const payload = buildPayload();
        if (!payload) {
            notify(window.t("Saisir un motif"), true);
            return null;
        }
        if (!hasTarget(payload)) {
            notify(window.t("Choisir une catégorie ou un virement"), true);
            return null;
        }
        return payload;
    }

    // Saves the form. The status is always sent so a proposed or disabled rule is
    // never reactivated by an edit.
    async function saveRule(payload) {
        const status = editingRule ? editingRule.status : "active";
        const body = { ...payload, status, enabled: status === "active" };
        const saved = editingRule
            ? await window.api.updateRule(editingRule.id, body)
            : await window.api.createRule(body);
        editingRule = { id: saved.id, status: saved.status };
        updateEditorChrome();
        return saved;
    }

    async function withBusy(action) {
        if (busy) return;
        busy = true;
        updateEditorChrome();
        try {
            await action();
        } catch (error) {
            notify(error.message, true);
        } finally {
            busy = false;
            updateEditorChrome();
        }
    }

    function submitRule(event) {
        event.preventDefault();
        return withBusy(async () => {
            const payload = validatedPayload();
            if (!payload) return;
            await saveRule(payload);
            notify(window.t("Règle enregistrée"));
            await refreshRules();
            await refreshSideLists();
            runPreview();
        });
    }

    function applyRule(includeCategorized) {
        return withBusy(async () => {
            const payload = validatedPayload();
            if (!payload) return;
            if (editingRule && editingRule.status !== "active") {
                notify(window.t("Une règle doit être active pour être appliquée"), true);
                return;
            }
            if (includeCategorized) {
                const fresh = await fetchPreview(payload);
                const changed = fresh.would_change_count;
                const added = fresh.uncategorized_count;
                const message = [
                    window.tn(changed, "{count} opération déjà catégorisée changera de catégorie", "{count} opérations déjà catégorisées changeront de catégorie"),
                    window.tn(added, "{count} non catégorisée sera catégorisée.", "{count} non catégorisées seront catégorisées."),
                ].join(", ");
                const confirmed = await window.ui.confirm({
                    title: window.t("Appliquer la règle à toutes les opérations ?"),
                    message,
                    confirmLabel: window.t("Appliquer"),
                });
                if (!confirmed) return;
            }
            const saved = await saveRule(payload);
            const result = await window.activity.track(window.api.applyRule(saved.id, includeCategorized), window.t("Application de la règle..."));
            notify(window.tn(result.updated, "{count} opération catégorisée", "{count} opérations catégorisées"));
            await refreshRules();
            await refreshSideLists();
            runPreview();
        });
    }

    // Shows the editor in the Regles sub-view, brings it into view and focuses the first pattern.
    function revealEditor() {
        window.ui.showSubview("rules-view-rules");
        const editor = byId("rule-editor");
        editor.hidden = false;
        editor.scrollIntoView({ block: "start" });
        const pattern = editor.querySelector('[data-part="pattern"]');
        if (pattern) pattern.focus({ preventScroll: true });
    }

    // Public entry point for other pages: open the editor on a draft or a saved rule.
    window.openRuleEditor = async function openRuleEditor(draft) {
        try {
            await ensureReference();
        } catch (error) {
            notify(error.message, true);
            return;
        }
        document.querySelector('.tab-bar button[data-tab="tab-regles"]').click();
        loadRuleIntoEditor(draft || {});
        revealEditor();
    };

    // ---- Conflicts and unrecognized payees ----

    async function loadConflicts() {
        const tbody = byId("rules-conflicts").querySelector("tbody");
        let conflicts;
        try {
            conflicts = await window.api.getRuleConflicts();
        } catch (error) {
            notify(error.message, true);
            return;
        }
        tbody.replaceChildren();
        byId("rules-conflicts-empty").hidden = conflicts.length > 0;
        byId("rules-conflicts").hidden = conflicts.length === 0;
        for (const conflict of conflicts) {
            const row = el("tr");
            const amount = cell(formatAmount(conflict.amount), "num amount");
            amount.classList.toggle("negative", conflict.amount < 0);
            const ruleText = conflict.rules
                .map((r) => `#${r.id} ${r.category_path ?? window.t("(sans catégorie)")}`)
                .join(" ; ");
            row.append(
                cell(window.ui.date(conflict.date)),
                cell(conflict.payee),
                cell(conflict.memo),
                amount,
                cell(ruleText),
                cell(`#${conflict.winner_rule_id}`)
            );
            tbody.appendChild(row);
        }
    }

    async function loadUnrecognized() {
        const tbody = byId("rules-unrecognized").querySelector("tbody");
        let payees;
        try {
            payees = await window.api.listUnrecognizedPayees(100);
        } catch (error) {
            notify(error.message, true);
            return;
        }
        tbody.replaceChildren();
        byId("rules-unrecognized-empty").hidden = payees.length > 0;
        byId("rules-unrecognized").hidden = payees.length === 0;
        for (const payee of payees) {
            const row = el("tr");
            const total = cell(formatAmount(payee.total), "num amount");
            total.classList.toggle("negative", payee.total < 0);
            const actions = el("td", "actions");
            actions.appendChild(
                actionButton(window.t("Créer une règle"), "small", () =>
                    guarded(async () => {
                        const draft = await window.api.getRuleDraft(payee.sample_transaction_id);
                        await window.openRuleEditor(draft);
                    })
                )
            );
            row.append(
                cell(payee.normalized_payee),
                cell(String(payee.count), "num"),
                total,
                cell(window.ui.date(payee.last_date)),
                actions
            );
            tbody.appendChild(row);
        }
    }

    // ---- Classifier settings ----

    function parseThreshold(text) {
        const value = Number(text);
        return text !== "" && Number.isFinite(value) && value >= 0 && value <= 1 ? value : null;
    }

    async function loadThresholds() {
        for (const [key, inputId] of Object.entries(THRESHOLD_INPUTS)) {
            let value = THRESHOLD_DEFAULTS[key];
            try {
                const setting = await window.api.getSetting(key);
                const parsed = parseThreshold(String(setting.value).trim());
                if (parsed !== null) value = parsed;
            } catch (error) {
                // A missing setting answers 404: the default applies.
            }
            savedThresholds[key] = value;
            byId(inputId).value = String(value);
        }
    }

    function saveThreshold(key, input) {
        const value = parseThreshold(input.value.trim());
        if (value === null) {
            notify(window.t("Le seuil doit être un nombre entre 0 et 1"), true);
            input.value = String(savedThresholds[key]);
            return Promise.resolve();
        }
        return guarded(async () => {
            await window.api.setSetting(key, String(value));
            savedThresholds[key] = value;
            notify(window.t("Seuil enregistré"));
        });
    }

    async function evaluateClassifier() {
        const info = byId("classifier-evaluation-info");
        const table = byId("classifier-evaluation");
        const button = byId("classifier-evaluate");
        button.disabled = true;
        info.textContent = window.t("Évaluation en cours...");
        try {
            const result = await window.api.evaluateClassifier();
            const tbody = table.querySelector("tbody");
            tbody.replaceChildren();
            table.hidden = result.rows.length === 0;
            info.textContent = result.message
                ? result.message
                : window.t("Entraînement : {train}, test : {test}.", {
                    train: window.tn(result.train_size, "{count} opération", "{count} opérations"),
                    test: window.tn(result.test_size, "{count} opération", "{count} opérations"),
                });
            for (const item of result.rows) {
                const percent = (value) => (value === null || value === undefined ? "-" : `${(value * 100).toFixed(1).replace(".", window.i18n.decimalMark)} %`);
                const row = el("tr");
                row.append(cell(String(item.threshold), "num"), cell(percent(item.coverage), "num"), cell(percent(item.precision), "num"));
                tbody.appendChild(row);
            }
        } catch (error) {
            table.hidden = true;
            info.textContent = "";
            notify(error.message, true);
        } finally {
            button.disabled = false;
        }
    }

    // ---- Tab wiring ----

    function loadTab() {
        return guarded(async () => {
            await ensureReference();
            await refreshRules();
            await Promise.all([loadSideLists(), loadThresholds()]);
        });
    }

    function onTabOpened() {
        if (!tabLoaded) {
            tabLoaded = true;
            loadTab();
        } else {
            guarded(async () => {
                await loadReference();
                await Promise.all([refreshRules(), loadSideLists()]);
            });
        }
    }

    function initRulesTab() {
        if (!document.querySelector('.tab-bar button[data-tab="tab-regles"]')) return;
        window.onTabShown("tab-regles", () => onTabOpened());

        // The proposed badge must be right before the tab is ever opened.
        window.api
            .listRules()
            .then(updateProposedBadge)
            .catch(() => {});

        byId("rules-activate-all").addEventListener("click", activateAllProposed);
        byId("rules-filter-text").addEventListener("input", renderTable);
        byId("rules-filter-category").addEventListener("change", renderTable);
        byId("rule-new").addEventListener("click", () => guarded(async () => {
            await ensureReference();
            loadRuleIntoEditor({});
            revealEditor();
        }));
        byId("rule-editor-close").addEventListener("click", () => {
            byId("rule-editor").hidden = true;
        });
        byId("rule-add-condition").addEventListener("click", () => {
            addConditionRow({});
            schedulePreview();
        });
        const form = byId("rule-form");
        form.addEventListener("input", schedulePreview);
        form.addEventListener("change", schedulePreview);
        form.addEventListener("submit", submitRule);
        byId("rule-apply-uncategorized").addEventListener("click", () => applyRule(false));
        byId("rule-apply-all").addEventListener("click", () => applyRule(true));

        for (const [key, inputId] of Object.entries(THRESHOLD_INPUTS)) {
            const input = byId(inputId);
            input.addEventListener("change", () => saveThreshold(key, input));
        }
        byId("classifier-evaluate").addEventListener("click", evaluateClassifier);
    }

    document.addEventListener("DOMContentLoaded", initRulesTab);
})();

/**
 * Categories page: the category tree by kind, with add, edit, archive, merge, delete, default
 * seed, and the export and import of the tree (CSV or JSON) with the replacement of lost categories.
 * Names are inserted with textContent, never innerHTML.
 */

const KIND_LABELS = { depense: "Dépenses", revenu: "Revenus", transfert: "Transferts" };

/** Categories of the last render of the tab, used to fill the merge dialog. */
let categoriesShown = [];

/**
 * Create an element with an optional class and text.
 * @param {string} tag
 * @param {string} [className]
 * @param {string} [text]
 * @returns {HTMLElement}
 */
function categoriesEl(tag, className, text) {
    const node = document.createElement(tag);
    if (className) {
        node.className = className;
    }
    if (text !== undefined && text !== null) {
        node.textContent = text;
    }
    return node;
}

/**
 * Show a message next to the page actions (seed result, delete error).
 * @param {string} message "" clears it
 */
function setCategoriesStatus(message) {
    const statusEl = document.getElementById("categories-status");
    if (statusEl) {
        statusEl.textContent = message;
    }
}

/**
 * Load categories and render them by kind, children under their parent.
 * Also refreshes the parent list of the form, filtered on the selected kind.
 */
async function renderCategoriesTab() {
    const container = document.getElementById("categories-list");
    if (!container) {
        return;
    }

    let categories;
    try {
        categories = await window.api.listCategories();
    } catch (error) {
        window.ui.loadError(container, "Les catégories n'ont pas pu être chargées", error, () => renderCategoriesTab());
        return;
    }
    categoriesShown = categories;

    const parentSelect = document.getElementById("category-form-parent");
    const kindSelect = document.getElementById("category-form-kind");
    if (parentSelect && kindSelect) {
        const refreshParentOptions = () => {
            const kind = kindSelect.value;
            // The parent of the category being edited stays listed even when archived: without
            // its entry the list is blank, and saving moves the category to the top level.
            const parents = categories.filter(
                (c) => c.parent_id === null && c.kind === kind
                    && (!c.is_archived || String(c.id) === parentSelect.dataset.keep)
            );
            const current = parentSelect.value;
            const none = categoriesEl("option", null, "(catégorie principale)");
            none.value = "";
            parentSelect.replaceChildren(none);
            for (const parent of parents) {
                const option = categoriesEl("option", null, parent.is_archived ? `${parent.name} (archivée)` : parent.name);
                option.value = String(parent.id);
                parentSelect.appendChild(option);
            }
            parentSelect.value = current;
        };
        kindSelect.onchange = refreshParentOptions;
        refreshParentOptions();
    }

    const byKind = new Map();
    for (const category of categories) {
        if (category.parent_id !== null) {
            continue;
        }
        if (!byKind.has(category.kind)) {
            byKind.set(category.kind, []);
        }
        byKind.get(category.kind).push(category);
    }
    const byName = (a, b) => a.name.localeCompare(b.name, "fr", { sensitivity: "base" });
    for (const parents of byKind.values()) {
        parents.sort(byName);
    }
    const childrenByParentId = new Map();
    for (const category of categories) {
        if (category.parent_id === null) {
            continue;
        }
        if (!childrenByParentId.has(category.parent_id)) {
            childrenByParentId.set(category.parent_id, []);
        }
        childrenByParentId.get(category.parent_id).push(category);
    }

    container.removeAttribute("aria-busy");
    container.replaceChildren();
    if (categories.length === 0) {
        const empty = categoriesEl("div", "card empty");
        empty.appendChild(categoriesEl("strong", null, "Aucune catégorie."));
        empty.append("Importez les catégories par défaut ou créez la première avec Ajouter une catégorie.");
        container.appendChild(empty);
        return;
    }
    for (const [kind, parents] of byKind) {
        const groupEl = categoriesEl("section", "person-group card flush");
        const head = categoriesEl("header", "list-group-head");
        head.appendChild(categoriesEl("h2", null, KIND_LABELS[kind] ?? kind));
        const count = parents.reduce((sum, parent) => sum + 1 + (childrenByParentId.get(parent.id)?.length ?? 0), 0);
        head.appendChild(categoriesEl("span", "list-group-count", `${count} catégorie${count > 1 ? "s" : ""}`));
        groupEl.appendChild(head);

        const list = categoriesEl("ul", "account-list");
        for (const parent of parents) {
            list.appendChild(renderCategoryRow(parent));
            for (const child of (childrenByParentId.get(parent.id) ?? []).sort(byName)) {
                list.appendChild(renderCategoryRow(child, true));
            }
        }
        groupEl.appendChild(list);
        container.appendChild(groupEl);
    }
    applyCategoriesFilter();
}

/**
 * Hide the categories that do not match the "Filtrer les categories" field: a matching
 * sub-category keeps its parent visible, a matching parent shows its sub-categories.
 */
function applyCategoriesFilter() {
    const container = document.getElementById("categories-list");
    const field = document.getElementById("categories-filter");
    if (container && field) {
        window.ui.filterList(container, field.value, "li.account-item", "section.person-group");
    }
}

/**
 * Build the list item of one category with its action buttons.
 * @param {object} category
 * @param {boolean} [isChild=false] indent as a subcategory
 * @returns {HTMLLIElement}
 */
function renderCategoryRow(category, isChild = false) {
    const item = categoriesEl("li", "account-item" + (isChild ? " category-child" : ""));
    // Read by the "Filtrer les categories" field (window.ui.filterList).
    item.dataset.key = String(category.id);
    item.dataset.search = window.ui.fold(category.name);
    if (category.parent_id) {
        item.dataset.parent = String(category.parent_id);
    }

    const name = categoriesEl("span", "account-name");
    const dot = categoriesEl("span", "color-dot");
    if (category.color) {
        dot.style.background = category.color;
    }
    name.append(dot, category.name);

    const meta = categoriesEl("span", "account-meta");
    if (category.report_group) {
        meta.appendChild(categoriesEl("span", "account-type", category.report_group));
    }

    const state = categoriesEl("span", "category-state");
    if (category.is_archived) {
        state.appendChild(categoriesEl("span", "pill", "archivée"));
    }

    const actions = categoriesEl("span", "row-actions");
    const viewButton = window.ui.iconButton("list", `Voir les transactions de ${category.name}`);
    viewButton.addEventListener("click", () => window.selectTransactionsCategory(category.id));
    const editButton = window.ui.iconButton("pencil", `Modifier ${category.name}`);
    editButton.addEventListener("click", () => startEditCategory(category));
    const archiveButton = window.ui.iconButton(
        category.is_archived ? "archive-restore" : "archive",
        `${category.is_archived ? "Desarchiver" : "Archiver"} ${category.name}`
    );
    archiveButton.addEventListener("click", async () => {
        try {
            await window.api.archiveCategory(category.id, !category.is_archived);
            await renderCategoriesTab();
        } catch (error) {
            window.showToast(error.message, true);
        }
    });
    const mergeButton = window.ui.iconButton("merge", `Fusionner ${category.name} dans une autre catégorie`);
    mergeButton.addEventListener("click", () => mergeCategoryWithDialog(category));
    const deleteButton = window.ui.iconButton("trash-2", `Supprimer ${category.name}`, "danger");
    deleteButton.addEventListener("click", () => deleteCategoryWithConfirmation(category));
    actions.append(viewButton, editButton, archiveButton, mergeButton, deleteButton);

    item.append(name, meta, state, actions);
    return item;
}

/**
 * Message after "Importer les categories par defaut": counts, then the default names found
 * under another name in the base ("Assurances = Assurance"), which were not created again.
 * @param {{created: number, skipped: number, matched?: {default: string, existing: string}[]}} result
 * @returns {string}
 */
function seedResultText(result) {
    let text = `${result.created} catégorie(s) ajoutée(s), ${result.skipped} déjà présente(s)`;
    const matched = result.matched || [];
    if (matched.length) {
        text += `. Rapprochées de vos catégories, sans doublon : ${matched
            .map((pair) => `${pair.default} = ${pair.existing}`)
            .join(" ; ")}`;
    }
    return text;
}

/**
 * Text of what uses a category, for the merge dialog ("12 operations, 1 regle...").
 * @param {{transactions: number, splits: number, rules: number, memories: number}} usage
 * @returns {string}
 */
function categoryUsageText(usage) {
    const parts = [
        [usage.transactions, "opération", "opérations"],
        [usage.splits, "partie de ventilation", "parties de ventilation"],
        [usage.rules, "règle", "règles"],
        [usage.memories, "tiers mémorisé", "tiers mémorisés"],
    ]
        .filter(([count]) => count > 0)
        .map(([count, one, many]) => `${count} ${count > 1 ? many : one}`);
    return parts.length ? `Utilisée par ${parts.join(", ")}.` : "Utilisée par aucune opération.";
}

/** Most rules named in a confirmation before "et N autre(s)". */
const RULES_SHOWN_MAX = 8;

/**
 * One line naming the rules of a category ("Regles concernees : Free (vers Factures > Internet) ; ...").
 * @param {{label: string, category_path: string}[]} rules
 * @returns {string} empty when there is no rule
 */
function categoryRulesText(rules) {
    if (!rules.length) return "";
    const shown = rules.slice(0, RULES_SHOWN_MAX).map((rule) => `${rule.label} (vers ${rule.category_path})`);
    const more = rules.length - shown.length;
    return `Règles concernées : ${shown.join(" ; ")}${more > 0 ? ` ; et ${more} autre(s)` : ""}.`;
}

/**
 * Before saving a category whose name, type or parent changes, list the rules that file
 * operations under it (or under its sub-categories) and ask to go on (I-236). A rule keeps
 * pointing at the category by its id: the change applies to it at once, which is what the
 * user confirms.
 * @param {object} original the category as last rendered
 * @param {{name: string, kind: string, parent_id: number|null}} payload the edited fields
 * @returns {Promise<boolean>} true to save
 */
async function confirmRulesBeforeEdit(original, payload) {
    const changed = original.name !== payload.name
        || original.kind !== payload.kind
        || (original.parent_id ?? null) !== payload.parent_id;
    if (!changed) return true;
    const rules = await window.api.getCategoryRules(original.id);
    if (!rules.length) return true;
    const what = [
        original.name !== payload.name ? "le nom" : null,
        original.kind !== payload.kind ? "le type" : null,
        (original.parent_id ?? null) !== payload.parent_id ? "la catégorie parente" : null,
    ].filter(Boolean).join(", ");
    return window.ui.confirm({
        title: `${rules.length} règle(s) utilisent "${original.name}"`,
        message: `Vous changez ${what}. Ces règles classeront leurs opérations dans la catégorie modifiée. ${categoryRulesText(rules)}`,
        confirmLabel: "Enregistrer quand même",
    });
}

/**
 * Merge a category into another one chosen in a dialog: same kind, not archived, not itself.
 * Made to clean up a second tree naming the same things (old Money tree next to the new one).
 * The server moves every use, deletes the merged category and takes a backup first.
 * @param {object} category the category to merge (it disappears)
 * @returns {Promise<void>}
 */
async function mergeCategoryWithDialog(category) {
    if (categoriesShown.some((c) => c.parent_id === category.id)) {
        await window.ui.alert({
            title: `"${category.name}" a des sous-catégories`,
            message: "Fusionnez d'abord chacune de ses sous-catégories (ou déplacez-les), puis la catégorie elle-même.",
        });
        return;
    }
    let usage;
    let rules;
    try {
        [usage, rules] = await Promise.all([
            window.api.getCategoryUsage(category.id),
            window.api.getCategoryRules(category.id),
        ]);
    } catch (error) {
        window.showToast(error.message, true);
        return;
    }
    const dialog = document.getElementById("category-merge-dialog");
    const select = document.getElementById("category-merge-target");
    const byId = new Map(categoriesShown.map((c) => [c.id, c]));
    const label = (c) => (c.parent_id && byId.has(c.parent_id) ? `${byId.get(c.parent_id).name} > ${c.name}` : c.name);
    const candidates = categoriesShown.filter((c) => c.kind === category.kind && !c.is_archived && c.id !== category.id);
    const empty = categoriesEl("option", null, "(choisir une catégorie)");
    empty.value = "";
    select.replaceChildren(empty);
    for (const { category: candidate, depth } of window.ui.orderCategories(candidates)) {
        const option = categoriesEl("option", null, label(candidate));
        option.value = String(candidate.id);
        option.dataset.depth = String(depth);
        option.dataset.name = candidate.name;
        select.appendChild(option);
    }
    select.value = "";
    window.combo?.sync(select);
    document.getElementById("category-merge-title").textContent = `Fusionner "${label(category)}"`;
    document.getElementById("category-merge-usage").textContent =
        [categoryUsageText(usage), categoryRulesText(rules)].filter(Boolean).join(" ");

    dialog.returnValue = "";
    const confirmed = await new Promise((resolve) => {
        dialog.addEventListener("close", () => resolve(dialog.returnValue === "confirm"), { once: true });
        dialog.showModal();
    });
    const targetId = Number(select.value);
    if (!confirmed || !targetId) {
        if (confirmed) window.showToast("Choisissez la catégorie qui remplace celle-ci", true);
        return;
    }
    try {
        const result = await window.activity.track(window.api.mergeCategory(category.id, targetId), "Fusion des catégories...");
        setCategoriesStatus("");
        window.showToast(
            `"${category.name}" fusionnée dans "${label(byId.get(targetId))}" : ` +
            `${result.transactions_moved} opération(s), ${result.splits_moved} ventilation(s), ${result.rules_moved} règle(s) déplacées`
        );
        await renderCategoriesTab();
    } catch (error) {
        setCategoriesStatus(error.message);
        window.showToast(error.message, true);
    }
}

/**
 * What deleting a category does to the operations that use it, for the confirmation.
 * @param {{transactions: number, splits: number}} usage
 * @returns {string}
 */
function categoryDeletionText(usage) {
    const parts = [
        [usage.transactions, "opération", "opérations"],
        [usage.splits, "partie de ventilation", "parties de ventilation"],
    ]
        .filter(([count]) => count > 0)
        .map(([count, one, many]) => `${count} ${count > 1 ? many : one}`);
    if (!parts.length) return "Aucune opération ne l'utilise. Cette action est définitive.";
    const several = usage.transactions + usage.splits > 1;
    return `${parts.join(" et ")} ${several ? "deviendront" : "deviendra"} sans catégorie. Cette action est définitive.`;
}

/**
 * Delete a category after confirmation, which says how many operations will lose it. A refusal from the server (category in use)
 * is shown next to the page actions.
 * @param {object} category
 * @returns {Promise<void>}
 */
async function deleteCategoryWithConfirmation(category) {
    let usage;
    try {
        usage = await window.api.getCategoryUsage(category.id);
    } catch (error) {
        window.showToast(error.message, true);
        return;
    }
    const confirmed = await window.ui.confirm({
        title: `Supprimer la catégorie "${category.name}" ?`,
        message: categoryDeletionText(usage),
        confirmLabel: "Supprimer",
        danger: true,
    });
    if (!confirmed) {
        return;
    }
    try {
        await window.api.deleteCategory(category.id);
        setCategoriesStatus("");
        window.showToast("Catégorie supprimée");
        await renderCategoriesTab();
    } catch (error) {
        setCategoriesStatus(error.message);
        window.showToast(error.message, true);
    }
}

/**
 * Open the category form filled with an existing category, bring it into view and focus the name.
 * @param {object} category
 */
function startEditCategory(category) {
    const details = document.getElementById("category-form-details");
    const form = document.getElementById("category-form");
    const cancelButton = document.getElementById("category-form-cancel");
    if (!details || !form) {
        return;
    }
    details.open = true;
    form.elements.id.value = category.id;
    form.elements.name.value = category.name;
    form.elements.kind.value = category.kind;
    form.elements.parent_id.dataset.keep = String(category.parent_id ?? "");
    form.elements.kind.dispatchEvent(new Event("change"));
    form.elements.parent_id.value = category.parent_id ?? "";
    form.elements.report_group.value = category.report_group ?? "";
    form.elements.color.value = category.color ?? "#4753d9";
    document.getElementById("category-form-no-color").checked = !category.color;
    syncCategoryColorField();
    if (cancelButton) cancelButton.style.display = "";
    details.scrollIntoView({ block: "nearest" });
    form.elements.name.focus({ preventScroll: true });
}

/**
 * Empty the category form and go back to add mode.
 */
function resetCategoryForm() {
    const form = document.getElementById("category-form");
    const cancelButton = document.getElementById("category-form-cancel");
    if (!form) {
        return;
    }
    form.reset();
    form.elements.id.value = "";
    delete form.elements.parent_id.dataset.keep;
    syncCategoryColorField();
    if (cancelButton) cancelButton.style.display = "none";
}

/**
 * Enable the colour picker only when "Aucune couleur" is unticked. A type=color input always
 * holds a colour, so the box is the only way to save a category without one from the screen;
 * the disabled picker is left out of the form data and the payload sends null.
 */
function syncCategoryColorField() {
    const noColor = document.getElementById("category-form-no-color");
    const picker = document.getElementById("category-form-color");
    if (noColor && picker) {
        picker.disabled = noColor.checked;
    }
}

/** Last analysis of an imported category file, kept until "Importer" or a new analysis. */
let categoriesImportReport = null;

/**
 * Download the category tree in the format chosen in the export list.
 * @returns {Promise<void>}
 */
async function exportCategoriesFile() {
    const format = document.getElementById("categories-export-format")?.value || "csv";
    try {
        const blob = await window.activity.track(window.api.exportCategories(format), "Préparation du fichier...");
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        // The local day: toISOString gives the UTC one, yesterday just after midnight.
        const now = new Date();
        const day = [now.getFullYear(), now.getMonth() + 1, now.getDate()].map((part) => String(part).padStart(2, "0")).join("-");
        link.download = `categories-${day}.${format}`;
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(url);
    } catch (error) {
        window.showToast(error.message, true);
    }
}

/**
 * Send the chosen file for analysis and show what the import would change.
 * @returns {Promise<void>}
 */
async function analyzeCategoriesFile() {
    const input = document.getElementById("categories-import-file");
    const file = input?.files?.[0];
    if (!file) {
        window.showToast("Choisissez d'abord un fichier CSV ou JSON", true);
        return;
    }
    try {
        categoriesImportReport = await window.api.analyzeCategoriesImport(file);
        renderCategoriesImportReport();
    } catch (error) {
        categoriesImportReport = null;
        const report = document.getElementById("categories-import-report");
        if (report) {
            report.hidden = false;
            report.replaceChildren(categoriesEl("p", "status-text categories-import-error", error.message));
        }
    }
}

/**
 * Build the select of replacement categories: "Sans categorie" then the file's categories by kind.
 * @param {object[]} targets {key, path, kind} of every category of the file
 * @param {string} [lostKind] kind of the lost category, whose group comes first
 * @returns {HTMLSelectElement}
 */
function replacementSelect(targets, lostKind) {
    const select = document.createElement("select");
    const none = categoriesEl("option", null, "Sans catégorie");
    none.value = "";
    select.appendChild(none);
    const kinds = Object.keys(KIND_LABELS).sort((a, b) => (a === lostKind ? -1 : b === lostKind ? 1 : 0));
    for (const kind of kinds) {
        const ofKind = targets.filter((target) => target.kind === kind);
        if (ofKind.length === 0) {
            continue;
        }
        const group = document.createElement("optgroup");
        group.label = KIND_LABELS[kind];
        for (const target of ofKind) {
            const option = categoriesEl("option", null, target.path);
            option.value = target.key;
            group.appendChild(option);
        }
        select.appendChild(group);
    }
    return select;
}

/**
 * A list of lines in a collapsible block, for the created and updated categories.
 * @param {string} title
 * @param {string[]} lines
 * @returns {HTMLDetailsElement}
 */
function categoriesReportList(title, lines) {
    const details = document.createElement("details");
    details.appendChild(categoriesEl("summary", null, title));
    const list = categoriesEl("ul", "categories-report-list");
    for (const line of lines) {
        list.appendChild(categoriesEl("li", null, line));
    }
    details.appendChild(list);
    return details;
}

/**
 * Count with its word, plural when above one ("2 nouvelles").
 * @param {number} count
 * @param {string} word singular
 * @returns {string}
 */
function categoriesPlural(count, word) {
    return `${count} ${word}${count > 1 ? "s" : ""}`;
}

/**
 * Show the last analysis: counts, created and updated lists, and the table of lost categories
 * with a replacement per line, check boxes and "Appliquer à la sélection".
 */
function renderCategoriesImportReport() {
    const container = document.getElementById("categories-import-report");
    const report = categoriesImportReport;
    if (!container || !report) {
        return;
    }
    container.hidden = false;
    container.replaceChildren();

    container.appendChild(categoriesEl("h3", null, "Analyse du fichier"));
    container.appendChild(categoriesEl("p", null,
        `${categoriesPlural(report.entries.length, "catégorie")} dans le fichier : ` +
        `${categoriesPlural(report.created.length, "nouvelle")}, ${categoriesPlural(report.updated.length, "modifiée")}, ` +
        `${categoriesPlural(report.unchanged, "inchangée")}, ${categoriesPlural(report.lost.length, "perdue")}.`));
    if (report.created.length) {
        container.appendChild(categoriesReportList(`Nouvelles catégories (${report.created.length})`,
            report.created.map((c) => `${KIND_LABELS[c.kind] ?? c.kind} : ${c.path}`)));
    }
    if (report.updated.length) {
        container.appendChild(categoriesReportList(`Catégories modifiées (${report.updated.length})`,
            report.updated.map((c) => `${c.path} (${c.changes.join(", ")})`)));
    }

    const selects = new Map();
    if (report.lost.length) {
        container.appendChild(categoriesEl("h3", null, `Catégories perdues (${report.lost.length})`));
        container.appendChild(categoriesEl("p", "hint",
            "Ces catégories sont dans la base mais pas dans le fichier : elles seront supprimées. " +
            "Choisissez par quoi remplacer chacune. Avec \"Sans catégorie\", ses opérations deviennent " +
            "non catégorisées et ses règles sont supprimées."));

        const bulk = categoriesEl("div", "categories-bulk");
        const bulkSelect = replacementSelect(report.targets);
        bulkSelect.setAttribute("aria-label", "Remplacement pour les lignes cochées");
        const bulkButton = categoriesEl("button", null, "Appliquer à la sélection");
        bulkButton.type = "button";
        bulk.append(categoriesEl("span", null, "Pour les lignes cochées :"), bulkSelect, bulkButton);
        container.appendChild(bulk);

        const table = document.createElement("table");
        const headRow = document.createElement("tr");
        const allBox = document.createElement("input");
        allBox.type = "checkbox";
        allBox.setAttribute("aria-label", "Tout cocher");
        const allCell = document.createElement("th");
        allCell.appendChild(allBox);
        headRow.appendChild(allCell);
        for (const [label, cls] of [["Catégorie perdue", null], ["Type", null], ["Opérations", "num"], ["Règles", "num"], ["Remplacer par", null]]) {
            headRow.appendChild(categoriesEl("th", cls, label));
        }
        const head = document.createElement("thead");
        head.appendChild(headRow);
        table.appendChild(head);

        const body = document.createElement("tbody");
        const boxes = [];
        for (const lost of report.lost) {
            const box = document.createElement("input");
            box.type = "checkbox";
            box.dataset.id = String(lost.id);
            box.setAttribute("aria-label", `Cocher ${lost.path}`);
            boxes.push(box);
            const boxCell = document.createElement("td");
            boxCell.appendChild(box);
            const nameCell = categoriesEl("td", null, lost.path);
            if (lost.is_archived) {
                nameCell.append(" ", categoriesEl("span", "pill", "archivée"));
            }
            const select = replacementSelect(report.targets, lost.kind);
            select.setAttribute("aria-label", `Remplacer ${lost.path} par`);
            selects.set(String(lost.id), select);
            const selectCell = document.createElement("td");
            selectCell.appendChild(select);
            const row = document.createElement("tr");
            row.append(
                boxCell,
                nameCell,
                categoriesEl("td", null, KIND_LABELS[lost.kind] ?? lost.kind),
                categoriesEl("td", "num", String(lost.transactions + lost.splits)),
                categoriesEl("td", "num", String(lost.rules)),
                selectCell
            );
            body.appendChild(row);
        }
        table.appendChild(body);
        const scroll = categoriesEl("div", "table-scroll");
        scroll.appendChild(table);
        container.appendChild(scroll);

        allBox.addEventListener("change", () => {
            for (const box of boxes) {
                box.checked = allBox.checked;
            }
        });
        bulkButton.addEventListener("click", () => {
            const checked = boxes.filter((box) => box.checked);
            if (checked.length === 0) {
                window.showToast("Cochez d'abord les catégories à remplacer", true);
                return;
            }
            for (const box of checked) {
                selects.get(box.dataset.id).value = bulkSelect.value;
            }
            window.showToast(`${checked.length} remplacement(s) mis à jour`);
        });
    }

    const actions = categoriesEl("div", "form-actions");
    const applyButton = categoriesEl("button", "primary", "Importer");
    applyButton.type = "button";
    const cancelButton = categoriesEl("button", null, "Annuler");
    cancelButton.type = "button";
    actions.append(applyButton, cancelButton);
    container.appendChild(actions);

    cancelButton.addEventListener("click", () => {
        categoriesImportReport = null;
        container.hidden = true;
        container.replaceChildren();
    });
    applyButton.addEventListener("click", () =>
        window.ui.busy(applyButton, () => applyCategoriesImportReport(selects))
    );
}

/**
 * Confirm, then replace the category tree by the analyzed file with the chosen replacements.
 * @param {Map<string, HTMLSelectElement>} selects replacement select of each lost category id
 * @returns {Promise<void>}
 */
async function applyCategoriesImportReport(selects) {
    const report = categoriesImportReport;
    if (!report) {
        return;
    }
    const replacements = {};
    for (const [id, select] of selects) {
        replacements[id] = select.value || null;
    }
    const lostCount = report.lost.length;
    const confirmed = await window.ui.confirm({
        title: "Importer ces catégories ?",
        message: lostCount
            ? `Les catégories du fichier remplacent celles de la base. ${lostCount} catégorie(s) perdue(s) seront supprimées après le remplacement choisi. Une sauvegarde de la base est faite avant.`
            : "Les catégories du fichier remplacent celles de la base. Une sauvegarde de la base est faite avant.",
        confirmLabel: "Importer",
        danger: lostCount > 0,
    });
    if (!confirmed) {
        return;
    }
    try {
        const result = await window.api.applyCategoriesImport(report.entries, replacements);
        categoriesImportReport = null;
        const container = document.getElementById("categories-import-report");
        if (container) {
            container.hidden = true;
            container.replaceChildren();
        }
        const fileInput = document.getElementById("categories-import-file");
        if (fileInput) {
            fileInput.value = "";
        }
        setCategoriesStatus(
            `Import terminé : ${result.created} créée(s), ${result.updated} modifiée(s), ${result.deleted} supprimée(s), ` +
            `${result.transactions_moved + result.splits_moved} opération(s) réaffectée(s), ` +
            `${result.rules_moved} règle(s) déplacée(s), ${result.rules_deleted} règle(s) supprimée(s)`
        );
        window.showToast("Catégories importées");
        window.ui.closePanel("categories-transfer-details");
        await renderCategoriesTab();
    } catch (error) {
        window.showToast(error.message, true);
    }
}

/**
 * Wire the category form, the default seed button and the export and import panel, then render the page.
 * A saved edit or a cancel closes the form panel; after an addition it stays open.
 */
function initCategoriesTab() {
    const form = document.getElementById("category-form");
    if (form) {
        document.getElementById("category-form-no-color")?.addEventListener("change", syncCategoryColorField);
        syncCategoryColorField();
        form.addEventListener("submit", async (event) => {
            event.preventDefault();
            const formData = new FormData(form);
            const payload = {
                name: formData.get("name"),
                kind: formData.get("kind"),
                parent_id: formData.get("parent_id") ? Number(formData.get("parent_id")) : null,
                report_group: formData.get("report_group") || null,
                color: formData.get("color") || null,
                icon: null,
            };
            const id = formData.get("id");
            try {
                if (id) {
                    const original = categoriesShown.find((c) => c.id === Number(id));
                    // No field shows the icon (it comes with a JSON import): send the stored one
                    // back, or saving would erase it.
                    payload.icon = original?.icon ?? null;
                    if (original && !(await confirmRulesBeforeEdit(original, payload))) {
                        return;
                    }
                    await window.api.updateCategory(Number(id), payload);
                    window.showToast("Catégorie mise à jour");
                    window.ui.closePanel("category-form-details");
                } else {
                    await window.api.createCategory(payload);
                    window.showToast("Catégorie ajoutée");
                }
                resetCategoryForm();
                await renderCategoriesTab();
            } catch (error) {
                window.showToast(error.message, true);
            }
        });
    }

    const cancelButton = document.getElementById("category-form-cancel");
    if (cancelButton) {
        cancelButton.addEventListener("click", () => {
            resetCategoryForm();
            window.ui.closePanel("category-form-details");
        });
    }

    // Closing the panel abandons a pending edit: the next opening starts a new category.
    document.getElementById("category-form-details")?.addEventListener("toggle", (event) => {
        if (!event.target.open) {
            resetCategoryForm();
        }
    });

    const seedButton = document.getElementById("categories-seed-button");
    if (seedButton) {
        seedButton.addEventListener("click", () =>
            window.ui.busy(seedButton, async () => {
                try {
                    const result = await window.api.seedCategories();
                    setCategoriesStatus(seedResultText(result));
                    await renderCategoriesTab();
                } catch (error) {
                    window.showToast(error.message, true);
                }
            })
        );
    }

    document.getElementById("categories-export-button")?.addEventListener("click", exportCategoriesFile);
    const analyzeButton = document.getElementById("categories-analyze-button");
    analyzeButton?.addEventListener("click", () => window.ui.busy(analyzeButton, analyzeCategoriesFile));

    window.onTabShown("tab-categories", () => renderCategoriesTab());
    document.getElementById("categories-filter")?.addEventListener("input", applyCategoriesFilter);
}

document.addEventListener("DOMContentLoaded", initCategoriesTab);

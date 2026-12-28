/**
 * Filterable drop-down list ("combobox") laid over a native <select data-combo>.
 *
 * A native select only jumps to the options that START with the typed letters. Here the user
 * types any part of the label ("cour" finds "Alimentation > Courses"), without case or accents,
 * and picks with the mouse or the arrows + Enter (Escape cancels).
 *
 * The <select> stays in the page, hidden, and keeps being the source of truth: the code that
 * builds options, reads .value or listens to "change" works unchanged. Picking an entry sets
 * select.value and fires "change". Any select carrying data-combo is enhanced automatically
 * when it enters the page (MutationObserver), so table rows rendered later need nothing.
 *
 * Options may carry data-depth="1" (sub-category, shown indented under its parent) and
 * data-name (short name shown in the list); an <optgroup> becomes a group heading.
 * Filtering keeps a matching sub-category's parent visible, and a matching parent shows all
 * its sub-categories.
 *
 * Exposes window.combo = { enhance, sync }.
 */
(function () {
    const ENHANCED = new WeakMap();
    const SELECT_VALUE = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
    const SELECT_INDEX = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "selectedIndex");
    let popup = null;
    let current = null; // { select, input, items, visible, highlighted }

    /**
     * Label shown in the closed field: the selected option's text, or "" when none.
     * @param {HTMLSelectElement} select
     * @returns {string}
     */
    function selectedLabel(select) {
        const option = select.options[SELECT_INDEX.get.call(select)];
        return option ? option.textContent : "";
    }

    /**
     * Refresh the visible field of an enhanced select from its current value and state.
     * Called on every value change, option rebuild and form reset.
     * @param {HTMLSelectElement} select
     */
    function sync(select) {
        const state = ENHANCED.get(select);
        if (!state) {
            return;
        }
        if (current && current.select === select) {
            return; // being edited: the typed text stays until the list closes
        }
        state.input.value = selectedLabel(select);
        state.input.disabled = select.disabled;
        state.input.title = state.input.value;
    }

    /**
     * Read the select's entries in order, as list items.
     * @param {HTMLSelectElement} select
     * @returns {object[]} {kind: "group"|"option", label, name, depth, value, option, parent}
     */
    function readItems(select) {
        const items = [];
        let parent = null;
        for (const child of select.children) {
            if (child.tagName === "OPTGROUP") {
                const group = { kind: "group", label: child.label };
                items.push(group);
                parent = null;
                for (const option of child.children) {
                    items.push({ ...optionItem(option, null, true), group });
                }
            } else if (child.tagName === "OPTION") {
                const item = optionItem(child, parent, false);
                if (item.depth === 0) {
                    parent = item;
                }
                items.push(item);
            }
        }
        return items;
    }

    function optionItem(option, parent, inGroup) {
        const depth = option.dataset.depth === "1" ? 1 : 0;
        return {
            kind: "option",
            label: option.textContent,
            name: option.dataset.name || option.textContent,
            depth: inGroup ? 1 : depth,
            value: option.value,
            disabled: option.disabled,
            parent: depth === 1 ? parent : null,
            folded: window.ui.fold(option.textContent),
            group: null,
        };
    }

    /**
     * Items to show for a query: every item when empty; otherwise the matches, plus the parent
     * of a matching sub-category and the sub-categories of a matching parent.
     * @param {object[]} items
     * @param {string} query
     * @returns {object[]}
     */
    function filterItems(items, query) {
        const needle = window.ui.fold(query).trim();
        if (!needle) {
            items.forEach((item) => {
                item.matched = false;
            });
            return items;
        }
        const words = needle.split(/\s+/);
        const matches = (item) => item.kind === "option" && words.every((word) => item.folded.includes(word));
        const keep = new Set();
        let lastParentMatched = false;
        for (const item of items) {
            if (item.kind === "group") {
                lastParentMatched = false;
                continue;
            }
            if (item.depth === 0 && !item.group) {
                lastParentMatched = matches(item);
            }
            const direct = matches(item);
            item.matched = direct;
            if (direct || (item.depth === 1 && !item.group && lastParentMatched)) {
                keep.add(item);
                if (item.parent) {
                    keep.add(item.parent);
                }
                if (item.group) {
                    keep.add(item.group);
                }
            }
        }
        return items.filter((item) => keep.has(item));
    }

    function ensurePopup() {
        if (popup) {
            return popup;
        }
        popup = document.createElement("div");
        popup.className = "combo-popup";
        popup.id = "combo-popup";
        popup.setAttribute("role", "listbox");
        popup.hidden = true;
        // mousedown, not click: keeps the focus in the field until the choice is applied.
        popup.addEventListener("mousedown", (event) => {
            event.preventDefault();
            const entry = event.target.closest("[data-index]");
            if (entry && current) {
                choose(current.visible[Number(entry.dataset.index)]);
            }
        });
        document.body.appendChild(popup);
        return popup;
    }

    function position() {
        if (!current || !popup) {
            return;
        }
        const rect = current.input.getBoundingClientRect();
        const width = Math.max(rect.width, 280);
        const left = Math.min(rect.left, window.innerWidth - width - 8);
        const below = window.innerHeight - rect.bottom;
        popup.style.width = `${width}px`;
        popup.style.left = `${Math.max(8, left)}px`;
        if (below < 220 && rect.top > below) {
            popup.style.top = "";
            popup.style.bottom = `${window.innerHeight - rect.top + 2}px`;
            popup.style.maxHeight = `${Math.min(320, rect.top - 12)}px`;
        } else {
            popup.style.bottom = "";
            popup.style.top = `${rect.bottom + 2}px`;
            popup.style.maxHeight = `${Math.min(320, below - 12)}px`;
        }
    }

    function render() {
        const list = ensurePopup();
        list.replaceChildren();
        current.visible.forEach((item, index) => {
            const entry = document.createElement("div");
            if (item.kind === "group") {
                entry.className = "combo-group";
                entry.textContent = item.label;
            } else {
                entry.className = `combo-option depth-${item.depth}`;
                entry.setAttribute("role", "option");
                entry.id = `combo-option-${index}`;
                entry.dataset.index = String(index);
                entry.textContent = item.depth === 1 ? item.name : item.label;
                entry.title = item.label;
                if (item.value === SELECT_VALUE.get.call(current.select)) {
                    entry.classList.add("selected");
                    entry.setAttribute("aria-selected", "true");
                }
                if (item.disabled) {
                    entry.setAttribute("aria-disabled", "true");
                }
            }
            list.appendChild(entry);
        });
        if (current.visible.every((item) => item.kind !== "option")) {
            const empty = document.createElement("div");
            empty.className = "combo-empty";
            empty.textContent = window.t("Aucun résultat");
            list.appendChild(empty);
        }
        highlight(current.highlighted);
    }

    function selectable(index) {
        const item = current.visible[index];
        return item && item.kind === "option" && !item.disabled;
    }

    function highlight(index) {
        if (!current) {
            return;
        }
        current.highlighted = index;
        popup.querySelectorAll(".combo-option.active").forEach((node) => node.classList.remove("active"));
        const node = index >= 0 ? popup.querySelector(`[data-index="${index}"]`) : null;
        if (node) {
            node.classList.add("active");
            node.scrollIntoView({ block: "nearest" });
            current.input.setAttribute("aria-activedescendant", node.id);
        } else {
            current.input.removeAttribute("aria-activedescendant");
        }
    }

    function move(step) {
        let index = current.highlighted;
        for (let tries = 0; tries < current.visible.length; tries += 1) {
            index += step;
            if (index < 0 || index >= current.visible.length) {
                return;
            }
            if (selectable(index)) {
                highlight(index);
                return;
            }
        }
    }

    function open(select, input) {
        if (current && current.select === select) {
            return;
        }
        close();
        const items = readItems(select);
        current = { select, input, items, visible: items, highlighted: -1 };
        const selectedIndex = items.findIndex((item) => item.kind === "option" && item.value === SELECT_VALUE.get.call(select));
        current.highlighted = selectedIndex;
        // A modal <dialog> sits in the top layer, above anything in the body: the list must be
        // inside the open dialog of its field to show (category merge dialog), in the body otherwise.
        const host = input.closest("dialog[open]") ?? document.body;
        if (ensurePopup().parentElement !== host) {
            host.appendChild(popup);
        }
        popup.hidden = false;
        input.setAttribute("aria-expanded", "true");
        position();
        render();
    }

    function close() {
        if (!current) {
            return;
        }
        const { select, input } = current;
        current = null;
        if (popup) {
            popup.hidden = true;
            popup.replaceChildren();
        }
        input.setAttribute("aria-expanded", "false");
        input.removeAttribute("aria-activedescendant");
        sync(select);
    }

    function choose(item) {
        if (!current || !item || item.kind !== "option" || item.disabled) {
            return;
        }
        const { select } = current;
        const changed = SELECT_VALUE.get.call(select) !== item.value;
        close();
        if (changed) {
            SELECT_VALUE.set.call(select, item.value);
            sync(select);
            select.dispatchEvent(new Event("change", { bubbles: true }));
        }
    }

    function onInput(select, input) {
        open(select, input);
        current.visible = filterItems(current.items, input.value);
        // Highlight the first real match, not the parent shown above it for context. A field
        // emptied of its text has no match: the current value stays highlighted, so that leaving
        // it with Tab or Enter does not pick the first entry ("(sans catégorie)") instead.
        const value = SELECT_VALUE.get.call(select);
        let firstMatch = input.value.trim()
            ? current.visible.findIndex((item) => item.kind === "option" && !item.disabled && item.matched)
            : current.visible.findIndex((item) => item.kind === "option" && !item.disabled && item.value === value);
        if (firstMatch < 0) {
            firstMatch = current.visible.findIndex((item) => item.kind === "option" && !item.disabled);
        }
        current.highlighted = firstMatch;
        render();
    }

    function onKeyDown(event, select, input) {
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            if (!current) {
                open(select, input);
                return;
            }
            move(event.key === "ArrowDown" ? 1 : -1);
        } else if (event.key === "Enter") {
            if (current) {
                event.preventDefault();
                choose(current.visible[current.highlighted]);
            }
        } else if (event.key === "Escape") {
            if (current) {
                event.preventDefault();
                event.stopPropagation();
                close();
                input.select();
            }
        } else if (event.key === "Tab" && current) {
            // Tab accepts the highlighted entry only after typing a filter.
            const typed = input.value !== selectedLabel(select);
            if (typed) {
                choose(current.visible[current.highlighted]);
            } else {
                close();
            }
        }
    }

    /**
     * Lay a filterable field over a select. Idempotent.
     * @param {HTMLSelectElement} select
     */
    function enhance(select) {
        if (ENHANCED.has(select) || select.multiple) {
            return;
        }
        const wrapper = document.createElement("span");
        wrapper.className = "combo";
        const input = document.createElement("input");
        input.type = "text";
        input.className = "combo-input";
        input.autocomplete = "off";
        input.spellcheck = false;
        input.setAttribute("role", "combobox");
        input.setAttribute("aria-autocomplete", "list");
        input.setAttribute("aria-expanded", "false");
        input.setAttribute("aria-controls", "combo-popup");
        // An aria-label hides the visible label from screen readers: "Choisir" only when there is none.
        const ownLabel = select.getAttribute("aria-label");
        if (ownLabel || !(select.labels && select.labels.length)) {
            input.setAttribute("aria-label", ownLabel || window.t("Choisir"));
        }
        input.placeholder = window.t("Taper pour filtrer");
        if (select.id) {
            input.id = `${select.id}-combo`;
            document.querySelectorAll(`label[for="${select.id}"]`).forEach((label) => {
                label.htmlFor = input.id;
            });
        }
        select.parentNode.insertBefore(wrapper, select);
        wrapper.append(input, select);
        select.hidden = true;
        select.tabIndex = -1;
        ENHANCED.set(select, { input });

        // Programmatic changes (select.value = ..., option rebuilds) refresh the field.
        Object.defineProperty(select, "value", {
            configurable: true,
            get() {
                return SELECT_VALUE.get.call(this);
            },
            set(value) {
                SELECT_VALUE.set.call(this, value);
                sync(this);
            },
        });
        Object.defineProperty(select, "selectedIndex", {
            configurable: true,
            get() {
                return SELECT_INDEX.get.call(this);
            },
            set(value) {
                SELECT_INDEX.set.call(this, value);
                sync(this);
            },
        });
        new MutationObserver(() => sync(select)).observe(select, {
            childList: true,
            subtree: true,
            attributes: true,
            attributeFilter: ["disabled"],
        });
        select.addEventListener("change", () => sync(select));
        select.form?.addEventListener("reset", () => setTimeout(() => sync(select), 0));

        input.addEventListener("focus", () => input.select());
        input.addEventListener("mousedown", (event) => {
            if (current && current.select === select) {
                return; // list already open: the click places the caret in the typed filter
            }
            // The browser would place the caret at the click point after our handlers, undoing
            // any select(): take over the default action so the whole label ends up selected
            // and the first typed letter replaces it instead of being inserted in the middle.
            event.preventDefault();
            input.focus();
            open(select, input);
            input.select();
        });
        input.addEventListener("input", () => onInput(select, input));
        input.addEventListener("keydown", (event) => onKeyDown(event, select, input));
        input.addEventListener("blur", () => {
            if (current && current.select === select) {
                close();
            }
        });
        sync(select);
    }

    function enhanceWithin(root) {
        if (root.matches?.("select[data-combo]")) {
            enhance(root);
        }
        root.querySelectorAll?.("select[data-combo]").forEach(enhance);
    }

    document.addEventListener("DOMContentLoaded", () => {
        enhanceWithin(document.body);
        new MutationObserver((mutations) => {
            for (const mutation of mutations) {
                for (const node of mutation.addedNodes) {
                    if (node.nodeType === Node.ELEMENT_NODE) {
                        enhanceWithin(node);
                    }
                }
            }
        }).observe(document.body, { childList: true, subtree: true });
        // The list is positioned under its field: scrolling something that moves the field (the
        // page, a scrolling table) closes it. The field's own text scroll (select() of a long
        // label) and the list's scroll must not.
        document.addEventListener("scroll", (event) => {
            if (!current) {
                return;
            }
            const target = event.target;
            const movesField = target === document
                || (target instanceof Element && target !== current.input && target.contains(current.input));
            if (movesField) {
                close();
            }
        }, true);
        window.addEventListener("resize", close);
    });

    window.combo = { enhance, sync };
})();

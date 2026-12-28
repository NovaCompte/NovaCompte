/**
 * Shared UI helpers, exposed as window.ui and loaded right after api.js:
 * icons, number and date formats, the confirmation dialog, busy buttons, the sidebar
 * (collapse and mobile drawer), entry panels, sub-views, floating checklists and the
 * Chart.js theme. Page modules use these instead of re-implementing them, so every
 * screen behaves and looks the same.
 */
(function () {
    "use strict";

    const ICONS_URL = "/static/assets/icons.svg";
    const SVG_NS = "http://www.w3.org/2000/svg";

    // ---- Icons ----

    /**
     * Build an icon from the sprite frontend/assets/icons.svg (Lucide).
     * @param {string} name symbol id in the sprite, e.g. "trash-2"
     * @returns {SVGSVGElement} decorative icon (aria-hidden)
     */
    function icon(name) {
        const svg = document.createElementNS(SVG_NS, "svg");
        svg.setAttribute("class", "icon");
        svg.setAttribute("aria-hidden", "true");
        const use = document.createElementNS(SVG_NS, "use");
        use.setAttribute("href", `${ICONS_URL}#${name}`);
        svg.appendChild(use);
        return svg;
    }

    /**
     * Build an icon-only button. The label is exposed as aria-label and tooltip,
     * since the icon alone says nothing to a screen reader.
     * @param {string} iconName symbol id in the sprite
     * @param {string} label accessible name and tooltip
     * @param {string} [className] extra classes, e.g. "danger"
     * @returns {HTMLButtonElement}
     */
    function iconButton(iconName, label, className = "") {
        const button = document.createElement("button");
        button.type = "button";
        button.className = `icon-btn ghost small ${className}`.trim();
        button.title = label;
        button.setAttribute("aria-label", label);
        button.appendChild(icon(iconName));
        return button;
    }

    // ---- Formats ----

    const amountFormat = new Intl.NumberFormat(window.i18n.locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    const compactFormat = new Intl.NumberFormat(window.i18n.locale, { notation: "compact", maximumFractionDigits: 1 });

    /**
     * Format an amount with two decimals, in the language of the interface: 1234.5 becomes
     * "1 234,50" in French and "1,234.50" in English.
     * @param {number|null|undefined} value
     * @returns {string} "" when the value is not a finite number
     */
    function amount(value) {
        const number = Number(value);
        if (value === null || value === undefined || !Number.isFinite(number)) {
            return "";
        }
        // Rounding first avoids "-0,00" for tiny negative float residues.
        const rounded = Math.round(number * 100) / 100;
        return amountFormat.format(rounded === 0 ? 0 : rounded);
    }

    /**
     * Format an amount followed by its currency: the euro sign for EUR, the currency code otherwise.
     * @param {number} value
     * @param {string} [currency="EUR"]
     * @returns {string}
     */
    function money(value, currency = "EUR") {
        const symbol = currency === "EUR" ? "€" : currency;
        return `${amount(value)} ${symbol}`;
    }

    /**
     * Sentence naming the currency of a report, when there is something to say: amounts in
     * different currencies are never added, so a report covers one of them.
     * @param {{currency?: string, other_currencies?: string[]}} result
     * @returns {string} "" for a report in euros that leaves nothing out
     */
    function currencyNote(result) {
        const currency = result.currency ?? "EUR";
        const others = result.other_currencies ?? [];
        const name = currency === "EUR" ? window.t("euros") : currency;
        if (others.length > 0) {
            return window.t("Montants en {name}. Les comptes en {list} ne sont pas comptés.", { name, list: others.join(", ") });
        }
        return currency === "EUR" ? "" : window.t("Montants en {name}.", { name });
    }

    /**
     * Short form of a large number for chart axes: 125000 becomes "125 k".
     * @param {number} value
     * @returns {string}
     */
    function compact(value) {
        return compactFormat.format(value);
    }

    /**
     * Parse an amount typed by the user: accepts "1 234,50", "1234.5", "-12,3", "+5". In English a
     * comma followed by three digits separates thousands ("1,234.50"); a comma alone stays decimal.
     * @param {string} text
     * @returns {number|null} null when the text is not a number
     */
    function parseAmount(text) {
        const typed = window.i18n.lang === "en" ? String(text ?? "").replace(/,(?=\d{3}(\D|$))/g, "") : String(text ?? "");
        const cleaned = typed
            .replace(/[\s  ]/g, "")
            .replace("−", "-")
            .replace(",", ".");
        if (!/^[+-]?(\d+\.?\d*|\.\d+)$/.test(cleaned)) {
            return null;
        }
        const number = Number(cleaned);
        return Number.isFinite(number) ? number : null;
    }

    /**
     * Show an ISO date (YYYY-MM-DD) as DD/MM/YYYY. Anything else is returned unchanged,
     * so month keys ("2026-03") and already formatted values pass through.
     * @param {string|null|undefined} iso
     * @returns {string}
     */
    function date(iso) {
        const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso ?? ""));
        return match ? `${match[3]}/${match[2]}/${match[1]}` : String(iso ?? "");
    }

    /** Freshness thresholds in days: up to FRESH_OK_DAYS is up to date, up to FRESH_WARN_DAYS is late. */
    const FRESH_OK_DAYS = 7;
    const FRESH_WARN_DAYS = 30;

    /**
     * Age of an account's data from the date of its last operation (Comptes column, Import card).
     * Days are counted between local calendar dates, so the result does not move during the day.
     * @param {string|null} lastOperationDate ISO date YYYY-MM-DD, null when the account has no operation
     * @returns {{days: number|null, age: string, level: "ok"|"warn"|"err"|null}} level is null
     *   without operation; age is "aujourd'hui", "hier", "il y a 5 j", "il y a 3 mois", "il y a 2 ans"
     */
    function freshness(lastOperationDate) {
        const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(lastOperationDate ?? ""));
        if (!match) {
            return { days: null, age: window.t("aucune opération"), level: null };
        }
        const now = new Date();
        const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
        const last = Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
        const days = Math.max(0, Math.round((today - last) / 86400000));
        let age;
        if (days === 0) {
            age = window.t("aujourd'hui");
        } else if (days === 1) {
            age = window.t("hier");
        } else if (days < 60) {
            age = window.t("il y a {days} j", { days });
        } else if (days < 365) {
            age = window.tn(Math.floor(days / 30), "il y a {count} mois", "il y a {count} mois");
        } else {
            const years = Math.floor(days / 365);
            age = window.tn(years, "il y a {count} an", "il y a {count} ans");
        }
        const level = days <= FRESH_OK_DAYS ? "ok" : days <= FRESH_WARN_DAYS ? "warn" : "err";
        return { days, age, level };
    }

    /**
     * Pill showing the age of an account's data, with the exact dates in its tooltip.
     * Only an account fed by imports is coloured (green, orange, red): an account kept by hand
     * or a savings account that rarely moves would otherwise always look late.
     * @param {{last_operation_date: string|null, last_import_at: string|null}|undefined} entry
     *   one line of GET /accounts/freshness
     * @param {{colored?: boolean}} [options] colored false keeps the pill grey (closed account)
     * @returns {HTMLSpanElement}
     */
    function freshnessPill(entry, options = {}) {
        const info = freshness(entry?.last_operation_date ?? null);
        const imported = Boolean(entry?.last_import_at);
        const colored = (options.colored ?? true) && imported && info.level;
        const pill = document.createElement("span");
        pill.className = "pill freshness-pill" + (colored ? ` ${info.level}` : "");
        pill.textContent = info.days === null ? "-" : info.age;
        const lines = [
            info.days === null ? window.t("Aucune opération") : window.t("Dernière opération le {last_operation_date}", { last_operation_date: date(entry.last_operation_date) }),
        ];
        if (imported) {
            const when = new Date(/(Z|[+-]\d{2}:?\d{2})$/.test(entry.last_import_at) ? entry.last_import_at : `${entry.last_import_at}Z`);
            lines.push(window.t("Dernier import le {locale} à {locale2}", { locale: when.toLocaleDateString(window.i18n.locale), locale2: when.toLocaleTimeString(window.i18n.locale, { hour: "2-digit", minute: "2-digit" }) }));
        } else {
            lines.push(window.t("Jamais importé (compte tenu à la main ou repris de Money)"));
        }
        pill.title = lines.join("\n");
        return pill;
    }

    // ---- Dialog (replaces window.confirm and window.alert) ----

    /** Refuses the question the dialog is showing, or null when it shows none. */
    let refuseShownDialog = null;

    /**
     * Open the shared modal dialog. A question already on screen is refused: the new one takes
     * its place.
     * @param {{title: string, message?: string, confirmLabel?: string, cancelLabel?: string,
     *     danger?: boolean, alert?: boolean}} options alert: a single button, nothing to cancel
     * @returns {Promise<boolean>} true when the confirm button was used
     */
    function openDialog(options) {
        const dialog = document.getElementById("app-dialog");
        const text = [options.title, options.message].filter(Boolean).join("\n\n");
        if (!dialog || typeof dialog.showModal !== "function") {
            if (options.alert) {
                window.alert(text);
                return Promise.resolve(true);
            }
            return Promise.resolve(window.confirm(text));
        }
        const confirmButton = document.getElementById("app-dialog-confirm");
        const cancelButton = document.getElementById("app-dialog-cancel");
        const message = document.getElementById("app-dialog-message");
        document.getElementById("app-dialog-title").textContent = options.title;
        message.textContent = options.message || "";
        message.hidden = !options.message;
        confirmButton.textContent = options.confirmLabel || (options.alert ? "OK" : window.t("Confirmer"));
        confirmButton.className = options.danger ? "primary danger" : "primary";
        cancelButton.textContent = options.cancelLabel || window.t("Annuler");
        cancelButton.hidden = Boolean(options.alert);
        // Optional text field (promptText): shown only when asked, emptied otherwise.
        const input = document.getElementById("app-dialog-input");
        if (input) {
            input.hidden = !options.input;
            input.value = options.input ? options.input.value ?? "" : "";
            input.placeholder = options.input ? options.input.placeholder ?? "" : "";
            input.maxLength = options.input && options.input.maxLength ? options.input.maxLength : 524288;
            // Enter would submit the form with its first button, which is "Annuler".
            input.onkeydown = (event) => {
                if (event.key === "Enter") {
                    event.preventDefault();
                    dialog.close("confirm");
                }
            };
        }
        refuseShownDialog?.();
        if (dialog.open) {
            dialog.close("cancel");
        }
        dialog.returnValue = "";
        return new Promise((resolve) => {
            const answer = (confirmed) => {
                dialog.removeEventListener("close", onClose);
                refuseShownDialog = null;
                resolve(confirmed);
            };
            // The close event of the dialog replaced above is delivered late, with the new one open.
            const onClose = () => {
                if (!dialog.open) {
                    answer(dialog.returnValue === "confirm");
                }
            };
            dialog.addEventListener("close", onClose);
            refuseShownDialog = () => answer(false);
            dialog.showModal();
            // A destructive action never has the default focus: Enter must not delete.
            if (options.input && input) {
                input.focus();
                input.select();
            } else {
                (options.danger ? cancelButton : confirmButton).focus();
            }
        });
    }

    /**
     * Accounts in the order of every account list (selects, checklists): starred accounts
     * first, then by name (French order, numbers compared as numbers). Returns a new array.
     * @param {object[]} accounts  items with name and is_favorite
     * @returns {object[]}
     */
    function accountsMenuOrder(accounts) {
        const byName = (a, b) => a.name.localeCompare(b.name, "fr", { sensitivity: "base", numeric: true });
        return [...accounts].sort((a, b) => Number(Boolean(b.is_favorite)) - Number(Boolean(a.is_favorite)) || byName(a, b));
    }

    /**
     * Ask the user for a short text in the shared dialog (replaces window.prompt).
     * Enter in the field confirms, like the confirm button.
     * @param {{title: string, message?: string, confirmLabel?: string, value?: string,
     *     placeholder?: string, maxLength?: number}} options
     * @returns {Promise<string|null>} the text typed (possibly empty), or null when cancelled
     */
    async function promptText(options) {
        const { value, placeholder, maxLength, ...dialogOptions } = options;
        const confirmed = await openDialog({ ...dialogOptions, input: { value, placeholder, maxLength } });
        const input = document.getElementById("app-dialog-input");
        if (!input) {
            return confirmed ? "" : null;
        }
        return confirmed ? input.value : null;
    }

    /**
     * Ask the user to confirm an action.
     * @param {{title: string, message?: string, confirmLabel?: string, danger?: boolean}} options
     * @returns {Promise<boolean>}
     */
    function confirm(options) {
        return openDialog(options);
    }

    /**
     * Tell the user something that needs to be acknowledged.
     * @param {{title: string, message?: string}} options
     * @returns {Promise<void>}
     */
    async function alert(options) {
        await openDialog({ ...options, alert: true });
    }

    /**
     * Close the dialog when its backdrop is clicked (a click on the dialog box itself
     * targets one of its children, never the dialog element).
     */
    function initDialog() {
        const dialog = document.getElementById("app-dialog");
        if (!dialog) {
            return;
        }
        dialog.addEventListener("click", (event) => {
            if (event.target === dialog) {
                dialog.close("cancel");
            }
        });
    }

    // ---- Busy buttons ----

    /**
     * Run an async action while its button shows a spinner (aria-busy). A second click
     * during the action is ignored. Errors propagate to the caller.
     * @param {HTMLButtonElement} button
     * @param {function(): Promise<*>} action
     * @returns {Promise<*>} the action result, undefined when it was already running
     */
    async function busy(button, action) {
        if (button.getAttribute("aria-busy") === "true") {
            return undefined;
        }
        button.setAttribute("aria-busy", "true");
        try {
            return await action();
        } finally {
            button.removeAttribute("aria-busy");
        }
    }

    // ---- Entry panels (details.form-panel) ----

    /**
     * Open an entry panel, bring it into view and focus its first field.
     * @param {string} id id of the <details> element
     */
    function openPanel(id) {
        const panel = document.getElementById(id);
        if (!panel || panel.hidden) {
            return;
        }
        panel.open = true;
        panel.scrollIntoView({ block: "nearest" });
        const field = panel.querySelector("input:not([type='hidden']), select, textarea");
        if (field) {
            field.focus({ preventScroll: true });
        }
    }

    /**
     * Close an entry panel.
     * @param {string} id id of the <details> element
     */
    function closePanel(id) {
        const panel = document.getElementById(id);
        if (panel) {
            panel.open = false;
        }
    }

    // ---- Sub-views (segmented navigation inside a page) ----

    /**
     * Show one .subview of a page, hide its siblings and mark the matching button.
     * @param {string} id id of the .subview element to show
     */
    function showSubview(id) {
        const target = document.getElementById(id);
        if (!target) {
            return;
        }
        for (const view of target.parentElement.querySelectorAll(":scope > .subview")) {
            view.hidden = view !== target;
        }
        const page = target.closest(".tab-panel") || document;
        for (const button of page.querySelectorAll("[data-subview]")) {
            const active = button.dataset.subview === id;
            button.classList.toggle("active", active);
            button.setAttribute("aria-pressed", String(active));
        }
    }

    // ---- Floating checklists (details.pivot-multi) ----

    /**
     * Close every open checklist except the given one.
     * @param {Element|null} [except]
     */
    function closeChecklists(except = null) {
        for (const open of document.querySelectorAll("details.pivot-multi[open]")) {
            if (open !== except) {
                open.open = false;
            }
        }
    }

    // ---- Sidebar: collapsed rail on desktop, drawer on small screens ----

    /**
     * Apply the sidebar state and keep the toggle button's accessible state in step.
     * @param {"expanded"|"collapsed"} state
     * @param {boolean} [remember=true] store the choice in localStorage and in the base (setting ui.sidebar)
     */
    function setSidebar(state, remember = true) {
        document.documentElement.setAttribute("data-sidebar", state);
        if (remember) {
            localStorage.setItem("sidebar", state);
            window.api?.savePreference("ui.sidebar", state);
        }
        const toggle = document.getElementById("sidebar-toggle");
        if (toggle) {
            const label = state === "collapsed" ? window.t("Agrandir le menu") : window.t("Réduire le menu");
            toggle.setAttribute("aria-expanded", String(state !== "collapsed"));
            toggle.setAttribute("aria-label", label);
            toggle.title = label;
        }
    }

    /**
     * Open or close the mobile navigation drawer, moving the focus with it.
     * @param {boolean} open
     */
    function setDrawer(open) {
        const root = document.documentElement;
        const wasOpen = root.getAttribute("data-drawer") === "open";
        if (open === wasOpen) {
            return;
        }
        const opener = document.getElementById("sidebar-open");
        if (open) {
            root.setAttribute("data-drawer", "open");
            document.querySelector(".tab-bar button.active")?.focus();
        } else {
            root.removeAttribute("data-drawer");
            opener?.focus();
        }
        opener?.setAttribute("aria-expanded", String(open));
    }

    /**
     * Wire the collapse button, the mobile menu button, the scrim and the page buttons.
     */
    function initSidebar() {
        const root = document.documentElement;
        setSidebar(root.getAttribute("data-sidebar") === "collapsed" ? "collapsed" : "expanded", false);
        // The base copy wins over the browser one: it is what a restore on another computer brings back.
        window.api?.loadPreference("ui.sidebar", (value) => {
            if (value === "collapsed" || value === "expanded") {
                setSidebar(value, false);
                localStorage.setItem("sidebar", value);
            }
        });
        document.getElementById("sidebar-toggle")?.addEventListener("click", () => {
            setSidebar(root.getAttribute("data-sidebar") === "collapsed" ? "expanded" : "collapsed");
        });
        document.getElementById("sidebar-open")?.addEventListener("click", () => setDrawer(true));
        document.getElementById("sidebar-scrim")?.addEventListener("click", () => setDrawer(false));
        // Choosing a page closes the drawer.
        document.querySelector(".tab-bar")?.addEventListener("click", (event) => {
            if (event.target.closest("button[data-tab]")) {
                setDrawer(false);
            }
        });
    }

    // ---- Chart.js theme ----

    /**
     * Read a CSS custom property of the root element.
     * @param {string} name e.g. "--fg"
     * @returns {string}
     */
    function cssVar(name) {
        return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    }

    /**
     * Colours and font of the current theme for Chart.js. Read at draw time: charts are
     * redrawn on the "theme:changed" event because a canvas does not follow CSS.
     * @returns {{text: string, muted: string, grid: string, surface: string, border: string,
     *     accent: string, other: string, income: string, expense: string, series: string[],
     *     font: string}} income and expense are fixed meaning colours (green, red) taken from
     *     --ok and --err, so money in and money out never depend on the series order.
     */
    function chartTheme() {
        const series = [];
        for (let index = 1; index <= 8; index += 1) {
            series.push(cssVar(`--series-${index}`));
        }
        return {
            text: cssVar("--fg"),
            muted: cssVar("--muted"),
            grid: cssVar("--chart-grid"),
            surface: cssVar("--panel"),
            border: cssVar("--border"),
            accent: cssVar("--accent"),
            other: cssVar("--series-other"),
            income: cssVar("--ok"),
            expense: cssVar("--err"),
            series,
            font: getComputedStyle(document.body).fontFamily,
        };
    }

    /**
     * Chart.js options shared by every chart: quiet axes, horizontal grid only, themed
     * tooltip showing every series of the hovered position, French amounts.
     * @param {object} theme result of chartTheme()
     * @param {{legend?: boolean, horizontal?: boolean, stacked?: boolean}} [settings]
     * @returns {object} options to spread into a Chart.js config
     */
    function chartOptions(theme, settings = {}) {
        const { legend = true, horizontal = false, stacked = false } = settings;
        const font = { family: theme.font, size: 12 };
        const valueAxis = {
            stacked,
            ticks: { color: theme.muted, font, callback: (value) => compact(value) },
            grid: { color: theme.grid },
            border: { display: false },
        };
        const labelAxis = {
            stacked,
            ticks: { color: theme.muted, font, maxRotation: 0, autoSkipPadding: 14 },
            grid: { display: false },
            border: { color: theme.border },
        };
        return {
            maintainAspectRatio: false,
            indexAxis: horizontal ? "y" : "x",
            animation: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? false : { duration: 240 },
            interaction: { mode: "index", intersect: false, axis: horizontal ? "y" : "x" },
            plugins: {
                legend: {
                    display: legend,
                    position: "bottom",
                    align: "start",
                    labels: {
                        color: theme.muted,
                        font,
                        boxWidth: 8,
                        boxHeight: 8,
                        usePointStyle: true,
                        pointStyle: "rectRounded",
                        padding: 14,
                    },
                },
                tooltip: {
                    backgroundColor: theme.surface,
                    titleColor: theme.text,
                    bodyColor: theme.text,
                    borderColor: theme.border,
                    borderWidth: 1,
                    padding: 10,
                    cornerRadius: 8,
                    boxPadding: 4,
                    usePointStyle: true,
                    titleFont: { ...font, weight: "600" },
                    bodyFont: font,
                    callbacks: {
                        label: (context) => {
                            const value = horizontal ? context.parsed.x : context.parsed.y;
                            return `${context.dataset.label}: ${value === null ? "-" : amount(value)}`;
                        },
                    },
                },
            },
            scales: horizontal ? { x: valueAxis, y: labelAxis } : { x: labelAxis, y: valueAxis },
        };
    }

    // ---- Wiring ----

    /**
     * Wire the dialog, the sidebar and the page-wide behaviours driven by data attributes:
     * data-open-panel (entry panels), data-subview (sub-views) and the floating checklists.
     */
    /**
     * Give every filter field marked data-clear a cross that empties it.
     * The cross sits inside the field and only shows while it holds text (CSS, through
     * :placeholder-shown, so a value set by code is followed without any bookkeeping). A
     * click empties the field and fires "input" and "change", the events filters listen to.
     */
    function initClearButtons() {
        for (const input of document.querySelectorAll("input[data-clear]")) {
            let holder = input.closest(".search-field");
            if (!holder) {
                // No wrapper yet: make one that takes the place and the sizing class of the field.
                holder = document.createElement("span");
                holder.className = "clear-wrap";
                for (const sizing of ["list-filter", "search"]) {
                    if (input.classList.contains(sizing)) {
                        input.classList.remove(sizing);
                        holder.classList.add(sizing);
                    }
                }
                input.parentNode.insertBefore(holder, input);
                holder.appendChild(input);
            }
            holder.classList.add("has-clear");
            const button = iconButton("x", window.t("Effacer"), "small clear-btn");
            button.addEventListener("click", () => {
                input.value = "";
                input.dispatchEvent(new Event("input", { bubbles: true }));
                input.dispatchEvent(new Event("change", { bubbles: true }));
                input.focus();
            });
            input.insertAdjacentElement("afterend", button);
        }
    }

    function init() {
        initDialog();
        initSidebar();
        initClearButtons();

        document.addEventListener("click", (event) => {
            const opener = event.target.closest("[data-open-panel]");
            if (opener) {
                openPanel(opener.dataset.openPanel);
                return;
            }
            const subviewButton = event.target.closest("[data-subview]");
            if (subviewButton) {
                showSubview(subviewButton.dataset.subview);
            }
        });

        // Checklists behave like menus: one at a time, closed by an outside click or Escape.
        document.addEventListener("pointerdown", (event) => {
            closeChecklists(event.target.closest?.("details.pivot-multi") ?? null);
        });
        document.addEventListener("keydown", (event) => {
            if (event.key !== "Escape") {
                return;
            }
            const openList = document.querySelector("details.pivot-multi[open]");
            if (openList) {
                openList.open = false;
                openList.querySelector("summary")?.focus();
                return;
            }
            setDrawer(false);
        });
    }

    // ---- Text and category helpers ----

    /**
     * Fold a text for searching: lower case, accents removed ("Électricité" -> "electricite").
     * @param {string|null|undefined} text
     * @returns {string}
     */
    function fold(text) {
        return String(text ?? "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
    }

    /**
     * Categories in display order: each parent (by name) followed by its sub-categories (by name).
     * The API returns them in id order, which is the import order of the Money file: lists
     * looked shuffled (Sante > Pharmacie next to Logement > Piscine).
     * @param {object[]} categories items with id, name, parent_id
     * @returns {{category: object, depth: number}[]} depth 0 = parent, 1 = sub-category;
     *   a sub-category whose parent is missing comes last, at depth 0
     */
    function orderCategories(categories) {
        const byName = (a, b) => a.name.localeCompare(b.name, "fr", { sensitivity: "base" });
        const ids = new Set(categories.map((c) => c.id));
        const children = new Map();
        for (const category of categories) {
            if (category.parent_id && ids.has(category.parent_id)) {
                if (!children.has(category.parent_id)) {
                    children.set(category.parent_id, []);
                }
                children.get(category.parent_id).push(category);
            }
        }
        const ordered = [];
        const roots = categories.filter((c) => !c.parent_id).sort(byName);
        for (const root of roots) {
            ordered.push({ category: root, depth: 0 });
            for (const child of (children.get(root.id) ?? []).sort(byName)) {
                ordered.push({ category: child, depth: 1 });
            }
        }
        const orphans = categories.filter((c) => c.parent_id && !ids.has(c.parent_id)).sort(byName);
        for (const orphan of orphans) {
            ordered.push({ category: orphan, depth: 0 });
        }
        return ordered;
    }

    // ---- List filter ----

    /**
     * Filter a grouped list (Comptes, Categories) on the text typed in a field.
     * Each item carries data-search (its folded searchable text) and, for a sub-item,
     * data-parent (the data-key of its parent item). An item is shown when it matches, when
     * its parent matches (sub-categories of a matching category) or when one of its children
     * matches (the parent stays visible above a matching sub-category). A group
     * (groupSelector) with no visible item is hidden. All words must match, in any order.
     * @param {HTMLElement} container list container
     * @param {string} query typed text
     * @param {string} itemSelector items to filter, e.g. "li.account-item"
     * @param {string} groupSelector groups to hide when empty, e.g. "section"
     * @returns {number} number of visible items
     */
    function filterList(container, query, itemSelector, groupSelector) {
        const words = fold(query).trim().split(/\s+/).filter(Boolean);
        const items = [...container.querySelectorAll(itemSelector)];
        const matches = (item) => words.every((word) => (item.dataset.search ?? "").includes(word));
        const matchedKeys = new Set();
        const parentsOfMatches = new Set();
        for (const item of items) {
            if (words.length === 0 || matches(item)) {
                if (item.dataset.key) {
                    matchedKeys.add(item.dataset.key);
                }
                if (item.dataset.parent) {
                    parentsOfMatches.add(item.dataset.parent);
                }
            }
        }
        let visible = 0;
        for (const item of items) {
            const show = words.length === 0
                || matches(item)
                || (item.dataset.parent && matchedKeys.has(item.dataset.parent))
                || (item.dataset.key && parentsOfMatches.has(item.dataset.key));
            item.hidden = !show;
            visible += show ? 1 : 0;
        }
        container.querySelectorAll(groupSelector).forEach((group) => {
            group.hidden = ![...group.querySelectorAll(itemSelector)].some((item) => !item.hidden);
        });
        return visible;
    }

    // ---- Load errors ----

    /**
     * Replace a container's content with an error notice and a "Reessayer" button.
     * A page whose data request fails used to stay on its loading skeleton with no message.
     * @param {HTMLElement} container element to fill (its aria-busy is removed)
     * @param {string} message what could not be loaded, shown before the error text
     * @param {Error|string} error the failure
     * @param {() => void} onRetry called when the user clicks "Reessayer"
     */
    function loadError(container, message, error, onRetry) {
        container.removeAttribute("aria-busy");
        const notice = document.createElement("div");
        notice.className = "notice err";
        notice.setAttribute("role", "alert");
        notice.appendChild(icon("triangle-alert"));
        const text = document.createElement("div");
        text.className = "notice-text";
        text.textContent = `${message} : ${error instanceof Error ? error.message : error}`;
        notice.appendChild(text);
        const retry = document.createElement("button");
        retry.type = "button";
        retry.className = "small";
        retry.textContent = window.t("Réessayer");
        retry.addEventListener("click", onRetry);
        notice.appendChild(retry);
        container.replaceChildren(notice);
    }

    // ---- Horizontal scrollbar kept on screen ----

    /**
     * Give a scroll box (overflow: auto) a second horizontal scrollbar stuck to the bottom of
     * the screen, shown only while the box is wider than its content area and its own bottom
     * edge (where the native scrollbar sits) is out of view.
     *
     * Why: the Etats table sits under a tall form, so its native scrollbar was below the fold
     * and the user had to scroll the page down to reach it. A proxy bar is used rather than a
     * height fitted to the window, because the box still has to fit when the form is unfolded.
     * Calling it again on the same box only refreshes the widths (after a new render).
     * @param {HTMLElement|null} box the scroll container (e.g. .pivot-scroll)
     */
    function stickyHScroll(box) {
        if (!box) return;
        if (box._hscroll) {
            box._hscroll.refresh();
            return;
        }
        // The sentinel marks the box's bottom edge: when it is visible, so is the native bar.
        const sentinel = document.createElement("div");
        sentinel.className = "hscroll-sentinel";
        const bar = document.createElement("div");
        bar.className = "hscroll-proxy";
        bar.setAttribute("aria-hidden", "true");
        bar.hidden = true;
        const inner = document.createElement("div");
        bar.appendChild(inner);
        box.after(sentinel, bar);

        let bottomInView = true;
        const refresh = () => {
            inner.style.width = `${box.scrollWidth}px`;
            const overflows = box.scrollWidth > box.clientWidth + 1;
            bar.hidden = !overflows || bottomInView;
            if (!bar.hidden) bar.scrollLeft = box.scrollLeft;
        };
        bar.addEventListener("scroll", () => {
            if (box.scrollLeft !== bar.scrollLeft) box.scrollLeft = bar.scrollLeft;
        });
        box.addEventListener("scroll", () => {
            if (!bar.hidden && bar.scrollLeft !== box.scrollLeft) bar.scrollLeft = box.scrollLeft;
        });
        if ("IntersectionObserver" in window) {
            new IntersectionObserver((entries) => {
                bottomInView = entries[entries.length - 1].isIntersecting;
                refresh();
            }).observe(sentinel);
        }
        if ("ResizeObserver" in window) {
            const resize = new ResizeObserver(refresh);
            resize.observe(box);
            if (box.firstElementChild) resize.observe(box.firstElementChild);
        }
        box._hscroll = { refresh };
        refresh();
    }

    window.ui = {
        stickyHScroll,
        fold,
        orderCategories,
        filterList,
        loadError,
        icon,
        iconButton,
        amount,
        money,
        currencyNote,
        compact,
        parseAmount,
        date,
        freshness,
        freshnessPill,
        confirm,
        promptText,
        accountsMenuOrder,
        alert,
        busy,
        openPanel,
        closePanel,
        showSubview,
        setDrawer,
        chartTheme,
        chartOptions,
    };

    document.addEventListener("DOMContentLoaded", init);
})();

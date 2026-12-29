/**
 * Abonnements tab: the regular payments found among the operations (GET /subscriptions), those the user
 * follows, what they cost over a year, what changed, and the windows to follow, change or add one.
 *
 * One list at a time (followed, to sort, cancelled, dismissed) on the left, and on the right a panel with the payment
 * that was clicked: its price, its curve, its operations and what can be done with it. Without one, the panel shows
 * the total; in comparison, the curves of the ticked payments.
 *
 * The server computes everything from the operations and sends the whole overview back after each write, so the
 * page is simply drawn again. Nothing here touches an operation. Written with t() from the start.
 */
(function () {
    const t = (...args) => window.t(...args);
    const tn = (...args) => window.tn(...args);

    /** Value of the "Nouveau type..." choice; no kind can have it, the server trims the names. */
    const NEW_KIND = " new";
    const RHYTHMS = ["weekly", "monthly", "bimonthly", "quarterly", "semiannual", "yearly"];
    const VIEW_SETTING = "ui.subscriptions_list";
    const FILTER_SETTING = "ui.subscriptions_filter";
    /** The four lists, in the order of their tabs. */
    const LISTS = ["followed", "proposals", "ended", "dismissed"];
    /** Columns shown before the user chooses; the name is always there, the rest is in the panel. */
    const DEFAULT_COLUMNS = {
        followed: ["count", "price", "yearly", "next"],
        proposals: ["count", "price", "yearly"],
        ended: ["count", "price", "ended"],
        dismissed: ["count", "price", "last"],
    };
    /** Columns the user may show in each list, in their order. The last two lists have no choice. */
    const CHOICES = {
        followed: ["category", "account", "kind", "rhythm", "count", "price", "monthly", "yearly", "evolution", "last", "next", "state", "label", "note"],
        proposals: ["category", "account", "kind", "rhythm", "count", "price", "monthly", "yearly", "evolution", "last", "next", "label"],
    };
    /** Operations of a payment shown in the panel before "Voir tous les paiements". */
    const FIRST_PAYMENTS = 6;
    /** An increase older than this many days is no news: it stays in the panel. */
    const RECENT_DAYS = 366;
    const SEARCH_DELAY_MS = 300;
    const SEARCH_LIMIT = 20;

    const state = { data: null, kind: "all", filter: readFilter("{}"), accounts: [], persons: [], seq: 0, picked: new Map(), view: defaultView(),
        /** List on the screen, and the one the user asked for: it comes back once it has payments again. */
        list: null, wanted: null, selected: null, comparing: false };
    /** What draw() put on the page: the split, its panel and the table of the list. */
    const page = { split: null, panel: null, table: null };

    /** How the lists are shown until the user changes it: tight rows, the most expensive first. */
    function defaultView() {
        const lists = Object.entries(DEFAULT_COLUMNS).map(([list, columns]) => [list, { columns: [...columns], by: "yearly", order: "desc" }]);
        return { dense: true, ...Object.fromEntries(lists) };
    }

    /**
     * The saved view, without what this version does not know.
     * @param {string} text JSON written by saveView
     */
    function readView(text) {
        const view = defaultView();
        let saved;
        try {
            saved = JSON.parse(text);
        } catch (error) {
            return view;
        }
        if (typeof saved?.dense === "boolean") view.dense = saved.dense;
        for (const list of Object.keys(DEFAULT_COLUMNS)) {
            const { columns, by, order } = saved?.[list] ?? {};
            if (Array.isArray(columns) && CHOICES[list]) view[list].columns = CHOICES[list].filter((id) => columns.includes(id));
            if ((by === "name" || by in columnSet()) && ["asc", "desc"].includes(order)) Object.assign(view[list], { by, order });
        }
        return view;
    }

    /** Keep the view in the base, for every device. */
    function saveView() {
        window.api.savePreference(VIEW_SETTING, JSON.stringify(state.view));
    }

    /** Every kind, in the order of the filter and of the totals, with those just given to a proposal. */
    function kinds() {
        const known = state.data.kinds;
        const added = [...state.picked.values()].filter((kind, index, all) => !known.includes(kind) && all.indexOf(kind) === index);
        return [...known.slice(0, -1), ...added, ...known.slice(-1)];
    }

    /** Name of one payment of a kind, for its row; a kind added by the user is its own name. */
    function kindLabel(kind) {
        return { subscription: t("Abonnement"), bill: t("Facture"), insurance: t("Assurance"), loan: t("Prêt"), other: t("Autre") }[kind] ?? kind;
    }

    /** Name of the group of a kind, for the filter and the totals. */
    function kindGroupLabel(kind) {
        return { subscription: t("Abonnements"), bill: t("Factures"), insurance: t("Assurances"), loan: t("Prêts"), other: t("Autres") }[kind] ?? kind;
    }

    /** "Tous les mois", "Tous les ans"... */
    function rhythmLabel(rhythm) {
        return {
            weekly: t("Chaque semaine"), monthly: t("Chaque mois"), bimonthly: t("Tous les 2 mois"),
            quarterly: t("Chaque trimestre"), semiannual: t("Tous les 6 mois"), yearly: t("Chaque année"),
        }[rhythm];
    }

    /** After a price: "/ mois", "/ an"... */
    function perRhythm(rhythm) {
        return {
            weekly: t("/ semaine"), monthly: t("/ mois"), bimonthly: t("/ 2 mois"),
            quarterly: t("/ trimestre"), semiannual: t("/ 6 mois"), yearly: t("/ an"),
        }[rhythm];
    }

    /**
     * Build an element. Properties are set on the node, except class, data-*, aria-* and on* listeners. Text
     * always goes through text nodes: names come from the user and from the bank.
     * @param {string} tag
     * @param {object} [props]
     * @param {...(Node|string|null|false)} children
     * @returns {HTMLElement}
     */
    function h(tag, props = {}, ...children) {
        const node = document.createElement(tag);
        for (const [key, value] of Object.entries(props)) {
            if (key === "class") node.className = value;
            else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
            else if (key.includes("-") || key === "for" || key === "role") node.setAttribute(key, value);
            else node[key] = value;
        }
        node.append(...children.filter((child) => child !== null && child !== false && child !== undefined));
        return node;
    }

    /** A button, with an optional icon before its label. */
    function button(label, onclick, options = {}) {
        const node = h("button", { type: "button", class: options.class ?? "", onclick });
        if (options.icon) node.append(window.ui.icon(options.icon));
        node.append(label);
        return node;
    }

    /** An amount in a sentence, blurred in discreet mode. */
    function amount(value, currency) {
        return h("span", { class: "amount" }, window.ui.money(value, currency));
    }

    /** A translated sentence with a node in place of its {node}. */
    function sentence(text, node) {
        const [before, after] = text.split("{node}");
        return [before, node, after];
    }

    /** Whole percentage with its sign: "+13 %". */
    function percent(value) {
        const text = new Intl.NumberFormat(window.i18n.locale, { maximumFractionDigits: 0, signDisplay: "exceptZero" }).format(value);
        return window.i18n.lang === "fr" ? `${text} %` : `${text}%`;
    }

    /** Change of price in percent, from the price before to the price after. */
    function changePercent(change) {
        return percent((change.after / change.before - 1) * 100);
    }

    /** What an alert says, without any amount: the dashboard shows it too, in discreet mode or not. */
    function alertText(alert) {
        const values = { name: alert.name, date: window.ui.date(alert.date) };
        if (alert.type === "increase") return t("{name} a augmenté : {percent} le {date}.", { ...values, percent: changePercent(alert) });
        if (alert.type === "after_end") return t("{name} est noté résilié, mais un paiement est passé le {date}.", values);
        return t("{name} : paiement attendu le {date}, pas encore vu.", values);
    }

    // ---- Accounts looked at ----

    /** Boxes, counters and buttons of the filter bar; null until it is drawn. */
    let filterNodes = null;

    /**
     * The saved filter, without what this version does not know.
     * @param {string} text JSON written by setFilter
     * @returns {{accounts: number[], persons: number[], tracked: "without"|"with"|"only"}} empty lists ask for any
     */
    function readFilter(text) {
        let saved = null;
        try {
            saved = JSON.parse(text);
        } catch (error) {
            // Unreadable: the user's own accounts.
        }
        const ids = (value) => (Array.isArray(value) ? value.filter(Number.isInteger) : []);
        return { accounts: ids(saved?.accounts), persons: ids(saved?.persons), tracked: ["with", "only"].includes(saved?.tracked) ? saved.tracked : "without" };
    }

    /** The filter as the server reads it. A ticked account or person is shown even when it is tracked separately. */
    function choice() {
        const { accounts, persons, tracked } = state.filter;
        return { ...(accounts.length && { account_ids: accounts }), ...(persons.length && { person_ids: persons }), ...(tracked !== "without" && { tracked }) };
    }

    /** Change the filter, keep it in the base and read the payments again. */
    function setFilter(changes) {
        Object.assign(state.filter, changes);
        window.api.savePreference(FILTER_SETTING, JSON.stringify(state.filter));
        syncFilters();
        load();
    }

    /** The account of this id, undefined when it is gone. */
    function accountOf(id) {
        return state.accounts.find((account) => account.id === id);
    }

    /** One list of boxes of the filter, kept in filterNodes for syncFilters. */
    function filterList(key, label, items) {
        const badge = h("span", { class: "badge" });
        filterNodes.badges[key] = badge;
        const lines = items.map(({ id, name }) => {
            const input = h("input", { type: "checkbox", onchange: () => {
                const others = state.filter[key].filter((known) => known !== id);
                const changes = { [key]: input.checked ? [...others, id] : others };
                // An account of a person who is not ticked would leave nothing to show.
                const { persons } = changes;
                if (persons?.length) changes.accounts = state.filter.accounts.filter((number) => persons.includes(accountOf(number)?.person_id));
                setFilter(changes);
            } });
            const line = h("label", { class: "pivot-check" }, input, name);
            filterNodes.boxes.push({ key, id, input, line });
            return line;
        });
        return h("details", { class: "pivot-multi" }, h("summary", {}, label, " ", badge), h("div", { class: "pivot-checks" }, ...lines));
    }

    /** Build the filter bar; nothing to choose with a single account. */
    function drawFilters() {
        const { accounts, persons } = state;
        const bar = document.getElementById("subscriptions-filters");
        bar.hidden = accounts.length < 2;
        const tracked = h("select", { id: "subscriptions-tracked", onchange: () => setFilter({ tracked: tracked.value }) },
            h("option", { value: "without" }, t("Sans")), h("option", { value: "with" }, t("Avec")), h("option", { value: "only" }, t("Seulement")));
        const clear = button(t("Tout effacer"), () => setFilter(readFilter("{}")), { class: "ghost small" });
        filterNodes = { boxes: [], badges: {}, tracked, clear };
        const names = window.ui.accountsMenuOrder(accounts).map((account) => ({ id: account.id, name: account.name + (account.is_closed ? ` ${t("(clos)")}` : "") }));
        bar.replaceChildren(...[
            filterList("accounts", t("Comptes"), names),
            persons.length > 1 && filterList("persons", t("Personnes"), persons),
            accounts.some((account) => account.tracked_separately) && h("label", { class: "check" }, t("Comptes suivis à part"), tracked),
            clear,
        ].filter(Boolean));
        syncFilters();
    }

    /** Tick the boxes of the filter in use, count them, and show only the accounts of the ticked persons. */
    function syncFilters() {
        if (!filterNodes) return;
        const { filter } = state;
        for (const { key, id, input, line } of filterNodes.boxes) {
            input.checked = filter[key].includes(id);
            line.hidden = key === "accounts" && filter.persons.length > 0 && !filter.persons.includes(accountOf(id)?.person_id);
        }
        for (const [key, badge] of Object.entries(filterNodes.badges)) badge.textContent = filter[key].length || "";
        filterNodes.tracked.value = filter.tracked;
        filterNodes.tracked.disabled = filter.accounts.length + filter.persons.length > 0;
        filterNodes.clear.hidden = !Object.keys(choice()).length;
    }

    /** Says how many followed payments the filter hides, with the way to see them; null when it hides none. */
    function hiddenNote(count) {
        if (!count) return null;
        return h("p", { class: "hint subscription-hidden" }, tn(count, "{count} paiement suivi est sur un autre compte.", "{count} paiements suivis sont sur d'autres comptes."), " ",
            h("button", { type: "button", class: "link-button", onclick: () => {
                state.wanted = "followed";
                setFilter({ accounts: [], persons: [], tracked: "with" });
            } }, t("Voir tous les comptes")));
    }

    // ---- Server ----

    /** Load the overview and draw the page. */
    async function load() {
        const seq = ++state.seq;
        const body = document.getElementById("subscriptions-body");
        body.setAttribute("aria-busy", "true");
        try {
            const [data, accounts, persons] = await Promise.all([window.api.listSubscriptions(choice()), window.api.listAccounts(), window.api.listPersons()]);
            if (seq !== state.seq) return;
            const known = JSON.stringify([state.accounts, state.persons]);
            Object.assign(state, { data, accounts, persons });
            if (known !== JSON.stringify([accounts, persons])) drawFilters(); // not at each choice: it would close the open list
            draw();
        } catch (error) {
            if (seq === state.seq) window.ui.loadError(body, t("Impossible de charger les abonnements"), error, load);
        } finally {
            if (seq === state.seq) body.removeAttribute("aria-busy");
        }
    }

    /**
     * Send a change and draw the overview it returns.
     * @param {Promise<object>} request
     * @param {string} [message] toast once written
     */
    async function apply(request, message) {
        const seq = ++state.seq;
        const data = await request;
        if (seq === state.seq) {
            state.data = data;
            draw();
        }
        if (message) window.showToast(message);
    }

    /** apply() for a button of the page: the error goes to the toast. */
    function run(node, request, message) {
        return window.ui.busy(node, async () => {
            try {
                await apply(request(), message);
            } catch (error) {
                window.showToast(error.message, true);
            }
        });
    }

    /**
     * Body of a decision about a proposal. Its last operation tells it from another one of the same name and price: a
     * bank takes the same fee on two accounts.
     */
    function decision(item, status) {
        return { key: item.key, amount: item.amount, transaction_id: lastOperation(item), rhythm: item.rhythm, kind: item.kind, name: item.name, status };
    }

    /** Follow or dismiss proposals. */
    function decide(items, status) {
        return window.api.decideSubscriptions(items.map((item) => decision(item, status)), choice());
    }

    // ---- Page ----

    /** What tells a payment from the others: the id of its decision, or its last operation while it has none. */
    function idOf(item) {
        return item.id ?? proposalId(item);
    }

    /** Payments of a list, as last sent by the server. */
    function itemsOf(list) {
        const { items, proposals, ended, dismissed } = state.data;
        return { followed: items, proposals, ended, dismissed }[list];
    }

    /** Draw the page from state.data: the cost, the alerts, then the list and its panel. */
    function draw() {
        const { data } = state;
        const body = document.getElementById("subscriptions-body");
        const lists = LISTS.filter((list) => itemsOf(list).length);
        if (!lists.length) {
            curves.release();
            body.replaceChildren(...[h("div", { class: "card" }, h("p", { class: "empty" },
                h("strong", {}, t("Aucun paiement régulier trouvé.")),
                t("Il faut en général trois paiements au même rythme. Importez quelques mois de relevés, ou ajoutez un paiement à la main."))), hiddenNote(data.hidden)].filter(Boolean));
            return;
        }
        for (const item of data.proposals) item.kind = state.picked.get(proposalId(item)) ?? item.kind;
        state.list = lists.includes(state.wanted) ? state.wanted : lists[0];
        if (state.list !== "followed") state.comparing = false;
        curves.setData(data);
        const card = listCard();
        page.panel = h("aside", { class: "card subscription-panel", id: "subscriptions-panel", "aria-label": t("Détail") });
        page.split = h("div", { id: "subscriptions-split" }, card, page.panel);
        body.replaceChildren(...[costLine(data), alertsStack(data), toolbar(lists), page.split, hiddenNote(data.hidden)].filter(Boolean));
        applyDensity();
        drawPanel();
    }

    /** Show another list. */
    function showList(list) {
        Object.assign(state, { wanted: list, selected: null, comparing: false });
        draw();
    }

    /** Put a payment in the panel, without drawing the list again: it keeps its place. */
    function choose(id) {
        state.selected = id;
        page.table.mark();
        drawPanel();
        bringPanel();
    }

    /** On a narrow screen the panel takes the place of the list: show its top. Beside the list, nothing moves. */
    function bringPanel() {
        if (page.split.offsetWidth && page.panel.offsetWidth === page.split.offsetWidth) page.split.scrollIntoView({ block: "start" });
    }

    /** Go to a payment, whatever the list it is in. */
    function reveal(item) {
        const list = LISTS.find((name) => itemsOf(name).includes(item));
        Object.assign(state, { wanted: list, selected: idOf(item), comparing: false, kind: "all" });
        draw();
        bringPanel();
    }

    /** Cost of the followed payments, one line per currency; null while nothing is followed. */
    function costLine(data) {
        if (!data.totals.length) return null;
        return h("div", { id: "subscriptions-totals" }, ...data.totals.map((total) => h("p", { class: "subscription-cost" },
            h("strong", {}, amount(total.monthly, total.currency)),
            h("span", {}, ...sentence(tn(total.count, "par mois en moyenne, soit {node} par an pour {count} paiement", "par mois en moyenne, soit {node} par an pour {count} paiements"), amount(total.yearly, total.currency))))));
    }

    /** The tabs of the lists, and what applies to the whole list on the screen. */
    function toolbar(lists) {
        const names = { followed: t("Suivis"), proposals: t("À trier"), ended: t("Résiliés"), dismissed: t("Écartés") };
        const tabs = lists.map((list) => h("button", {
            type: "button", class: list === state.list ? "active" : "", "data-list": list, "aria-pressed": String(list === state.list), onclick: () => showList(list),
        }, names[list], " ", h("span", { class: "subscription-tab-count" }, String(itemsOf(list).length))));
        const compare = state.list === "followed" && button(t("Comparer"), () => {
            state.comparing = !state.comparing;
            draw();
        }, { icon: "chart-line", class: state.comparing ? "active" : "" });
        if (compare) compare.setAttribute("aria-pressed", String(state.comparing));
        return h("div", { class: "subscription-toolbar" }, h("div", { class: "subscription-tabs", role: "group", "aria-label": t("Listes de paiements") }, ...tabs),
            h("div", { class: "subscription-tools" }, compare, ...(state.list === "proposals" ? allButtons() : []), CHOICES[state.list] && columnsMenu(state.list, page.table.fill)));
    }

    /** The alerts, each with "Vu" and, for a payment that did not come, "Résilié". */
    function alertsStack(data) {
        if (!data.alerts.length) return null;
        return h("div", { class: "notice-stack", id: "subscriptions-alerts" }, ...data.alerts.map((alert) => {
            const seen = button(t("Vu"), () => run(seen, () => window.api.updateSubscription(alert.subscription_id, { seen: true }, choice())), { class: "small" });
            const item = findItem(alert.subscription_id);
            const see = item && button(t("Voir"), () => reveal(item), { class: "small" });
            const ended = alert.type === "missing" && button(t("Résilié"), () => openEnd(alert.subscription_id, alert.name), { class: "small" });
            return h("div", { class: "notice warn" }, window.ui.icon("triangle-alert"), h("div", { class: "notice-text" }, alertText(alert)), see, ended, seen);
        }));
    }

    /**
     * Name of a payment, a button that shows it in the panel. In comparison, the box of its curve comes first. Two
     * payments of the same name are told apart by their account. The user's note follows, unless it has its own column;
     * the bank label is in the tooltip.
     */
    function nameCell(item, columns, twin) {
        const note = !columns.includes("note") && item.note;
        return h("td", {}, h("div", { class: "subscription-title" }, state.comparing && curves.box(item),
            h("button", { type: "button", class: "link-button subscription-name", title: t("Libellé : {label}", { label: bankLabel(item) }) }, item.name),
            twin && !columns.includes("account") && h("span", { class: "subscription-note" }, item.accounts.join(", ")),
            note && h("span", { class: "subscription-note", title: note }, note)));
    }

    /** Label of the last operation, as the bank wrote it. */
    function bankLabel(item) {
        return item.payments[0]?.payee ?? item.key;
    }

    /** A cell of text that may be cut in tight rows: the whole text is in its tooltip. */
    function textCell(text, className = "") {
        return h("td", { class: `subscription-text ${className}`.trim(), title: text }, text);
    }

    /** Percentage behind the "Évolution" column, null without one. */
    function evolutionValue(item) {
        const change = item.changes[item.changes.length - 1];
        return change ? (change.after / change.before - 1) * 100 : item.evolution;
    }

    /**
     * Every column but the name, by id: its label, its cell, the value it sorts by (null comes last) and "desc" when the
     * first click shows the largest or the latest first. Built at each use, since the labels follow the language. A cell
     * gets the columns shown: the price tells the rhythm and the increase that have no column, the next date the state.
     * @returns {Object<string, {label: string, cell: function(object, string[]): HTMLElement, value: function(object): (string|number|null), first?: string, amount?: boolean}>}
     */
    function columnSet() {
        const day = (value) => h("td", {}, value ? window.ui.date(value) : "");
        const money = (key) => (item) => h("td", { class: "amount" }, window.ui.money(item[key], item.currency));
        return {
            category: { label: t("Catégorie"), cell: (item) => textCell(item.category ?? ""), value: (item) => item.category },
            account: { label: t("Compte"), cell: (item) => textCell(item.accounts.join(", "), "subscription-account"), value: (item) => item.accounts.join(", ") || null },
            kind: { label: t("Type"), cell: kindCell, value: (item) => kindLabel(item.kind) },
            rhythm: { label: t("Rythme"), cell: (item) => h("td", {}, rhythmLabel(item.rhythm)), value: (item) => RHYTHMS.indexOf(item.rhythm) },
            count: { label: t("Nombre de paiements"), short: t("Nb"), cell: countCell, value: (item) => item.payments.length, first: "desc", amount: true },
            price: { label: t("Prix"), cell: priceCell, value: (item) => item.amount, first: "desc", amount: true },
            monthly: { label: t("Par mois"), cell: money("monthly"), value: (item) => item.monthly, first: "desc", amount: true },
            yearly: { label: t("Par an"), cell: money("yearly"), value: (item) => item.yearly, first: "desc", amount: true },
            evolution: { label: t("Évolution"), cell: evolutionCell, value: evolutionValue, first: "desc" },
            last: { label: t("Dernier"), cell: (item) => day(item.last_date), value: (item) => item.last_date, first: "desc" },
            next: { label: t("Prochain"), cell: nextCell, value: (item) => item.next_date },
            state: { label: t("État"), cell: stateCell, value: (item) => ["late", "stopped", "unknown", "ok", "ended"].indexOf(item.state) },
            label: { label: t("Libellé"), cell: (item) => textCell(bankLabel(item)), value: bankLabel },
            note: { label: t("Note"), cell: (item) => textCell(item.note ?? ""), value: (item) => item.note },
            ended: { label: t("Résilié le"), cell: (item) => day(item.ended_on), value: (item) => item.ended_on, first: "desc" },
        };
    }

    /** The payments in the order chosen for their list; equal ones keep the order of the server, by cost. */
    function sorted(items, { by, order }) {
        const value = by === "name" ? (item) => item.name : columnSet()[by].value;
        const collator = new Intl.Collator(window.i18n.locale, { numeric: true, sensitivity: "base" });
        const way = order === "asc" ? 1 : -1;
        return items.map((item) => [value(item) ?? null, item]).sort(([left], [right]) => {
            if (left === null || right === null) return (left === null) - (right === null);
            return way * (typeof left === "string" ? collator.compare(left, right) : left - right);
        }).map(([, item]) => item);
    }

    /**
     * The table of a list, with the columns and the order the user chose. A click on a header sorts, a click on a row
     * shows the payment in the panel, or ticks it in comparison.
     * @param {"followed"|"proposals"|"ended"|"dismissed"} list
     * @param {object[]} items
     * @param {function(object): HTMLElement[]} [actions] buttons at the end of a row
     * @returns {{node: HTMLElement, fill: function(): void, mark: function(): void, focus: function(string|number): void, neighbour: function(string|number): (string|number|null)}}
     *     fill draws the table again after a change of view, mark shows which row is in the panel, focus goes back to
     *     the name of a payment, neighbour gives the payment that follows another one on the screen, or the one before the last
     */
    function paymentsTable(list, items, actions) {
        const node = h("div", { class: "table-scroll" });
        const names = items.map((item) => item.name);
        const twins = new Set(names.filter((name, index) => names.indexOf(name) !== index));
        /** Row of each payment, in the order of the screen. */
        const rows = new Map();
        const mark = () => {
            for (const [id, row] of rows) {
                const on = id === state.selected && !state.comparing;
                row.className = on ? "subscription-row on" : "subscription-row";
                row.setAttribute("aria-current", String(on));
            }
        };
        const rowOf = (item, view, known) => h("tr", {
            onclick: (event) => {
                if (event.target.closest("button:not(.subscription-name), input, select, a")) return;
                if (state.comparing) curves.toggle(item);
                else choose(idOf(item));
            },
        }, nameCell(item, view.columns, twins.has(item.name)), ...view.columns.map((id) => known[id].cell(item, view.columns)),
        actions && h("td", { class: "actions" }, h("div", { class: "row-actions subscription-choice" }, ...actions(item))));
        const fill = () => {
            const view = state.view[list];
            const known = columnSet();
            const headers = [["name", { label: t("Nom") }], ...view.columns.map((id) => [id, known[id]])].map(([id, column]) => {
                const active = view.by === id;
                const sort = h("button", { type: "button", class: "sort-btn", "data-order": active ? view.order : "", "data-column": id, title: column.short ? column.label : "", onclick: () => {
                    const first = column.first ?? "asc";
                    const order = active ? (view.order === "asc" ? "desc" : "asc") : first;
                    Object.assign(view, { by: id, order });
                    saveView();
                    fill();
                    curves.sync();
                    node.querySelector(`[data-column="${id}"]`)?.focus();
                } }, column.short ?? column.label);
                return h("th", { class: column.amount ? "amount" : "", "aria-sort": active ? (view.order === "asc" ? "ascending" : "descending") : "none" }, sort);
            });
            rows.clear();
            for (const item of sorted(items, view)) rows.set(idOf(item), rowOf(item, view, known));
            node.replaceChildren(h("table", { class: "full-width subscriptions-table" },
                h("thead", {}, h("tr", {}, ...headers, actions && h("th", {}))), h("tbody", {}, ...rows.values())));
            mark();
        };
        const neighbour = (id) => {
            const ids = [...rows.keys()];
            const index = ids.indexOf(id);
            return ids[index + 1] ?? ids[index - 1] ?? null;
        };
        const focus = (id) => rows.get(id)?.querySelector(".subscription-name")?.focus();
        fill();
        return { node, fill, mark, focus, neighbour };
    }

    /**
     * The "Colonnes" menu of a list: tight rows or not, and the columns to show.
     * @param {"followed"|"proposals"} list
     * @param {function(): void} fill draws the table again
     */
    function columnsMenu(list, fill) {
        const known = columnSet();
        const check = (label, checked, onChange) => {
            const input = h("input", { type: "checkbox", checked, onchange: () => onChange(input.checked) });
            return [input, h("label", { class: "pivot-check" }, input, label)];
        };
        const boxes = new Map();
        const dense = check(t("Lignes serrées"), state.view.dense, (value) => {
            state.view.dense = value;
            applyDensity();
            saveView();
        });
        dense[0].className = "subscription-dense";
        const lines = CHOICES[list].map((id) => {
            const [input, line] = check(known[id].label, state.view[list].columns.includes(id), () => {
                state.view[list].columns = CHOICES[list].filter((column) => boxes.get(column).checked);
                saveView();
                fill();
                curves.sync();
            });
            boxes.set(id, input);
            return line;
        });
        const reset = button(t("Colonnes d'origine"), () => {
            state.view[list].columns = [...DEFAULT_COLUMNS[list]];
            for (const [id, input] of boxes) input.checked = DEFAULT_COLUMNS[list].includes(id);
            saveView();
            fill();
            curves.sync();
        }, { class: "small" });
        return h("details", { class: "pivot-multi subscription-columns" }, h("summary", {}, t("Colonnes")),
            h("div", { class: "pivot-checks" }, dense[1], h("hr", {}), ...lines, reset));
    }

    /** Put the page in tight rows or not, and tick the box of both menus alike. */
    function applyDensity() {
        const body = document.getElementById("subscriptions-body");
        body.classList.toggle("dense", state.view.dense);
        for (const input of body.querySelectorAll(".subscription-dense")) input.checked = state.view.dense;
    }

    /** Id of the latest operation of a payment, null without one. */
    function lastOperation(item) {
        return item.payments[0]?.transaction_ids?.[0] ?? null;
    }

    /** What tells a proposal from the others: it has no id. */
    function proposalId(item) {
        return `${item.key}|${item.amount}|${lastOperation(item)}`;
    }

    /**
     * Give a payment its kind: saved at once when it is followed, kept until then for a proposal.
     * @returns {Promise<void>}
     */
    async function setKind(item, kind) {
        if (item.id !== null) {
            await apply(window.api.updateSubscription(item.id, { kind }, choice()));
            return;
        }
        state.picked.set(proposalId(item), kind);
        draw();
    }

    /** List of the kinds that changes the one of a payment on the spot. */
    function kindChoice(item) {
        const node = kindSelect(item.kind);
        node.setAttribute("aria-label", t("Type de {name}", { name: item.name }));
        node.addEventListener("change", async () => {
            if (node.value === NEW_KIND) {
                node.value = item.kind;
                openNewKind(item);
                return;
            }
            try {
                await setKind(item, node.value);
            } catch (error) {
                window.showToast(error.message, true);
                draw();
            }
        });
        return node;
    }

    /** How many payments are known, over the five years read; the first one is in the tooltip. Not an amount: never blurred. */
    function countCell(item) {
        const first = item.payments.at(-1);
        return h("td", { class: "num", title: first ? t("Depuis le {date}", { date: window.ui.date(first.date) }) : "" }, String(item.payments.length));
    }

    /** Cell of the kind. */
    function kindCell(item) {
        return h("td", { class: "subscription-kind" }, kindChoice(item));
    }

    /** Price as text; "environ" before the average of a bill. */
    function priceText(item) {
        const text = window.ui.money(item.amount, item.currency);
        return item.steady ? text : t("env. {amount}", { amount: text });
    }

    /** Percentage of an increase worth showing in the list, null without one. */
    function recentIncrease(item) {
        const change = item.changes[item.changes.length - 1];
        if (change && (Date.now() - Date.parse(change.date)) / 86400000 > RECENT_DAYS) return null;
        const value = evolutionValue(item);
        return value >= 0.5 ? value : null;
    }

    /** Price of a payment, with its rhythm and a recent increase unless they have their own column. */
    function priceCell(item, columns) {
        const increase = columns.includes("evolution") ? null : recentIncrease(item);
        return h("td", { class: "amount" }, increase !== null && h("span", { class: "subscription-up subscription-increase", title: evolutionOf(item) }, percent(increase)),
            priceText(item), !columns.includes("rhythm") && h("span", { class: "subscription-soft" }, ` ${perRhythm(item.rhythm)}`));
    }

    /** Date of the next payment; for a followed one that did not come as expected, its state and the date it was due. */
    function nextCell(item, columns) {
        const day = item.next_date ? window.ui.date(item.next_date) : "";
        if (columns.includes("state") || item.status !== "active" || item.state === "ok") return h("td", {}, day);
        return h("td", { title: day ? t("Attendu le {date}", { date: day }) : "" }, h("div", { class: "subscription-state" }, statePill(item), item.state === "late" && h("span", { class: "subscription-soft" }, day)));
    }

    /** Table head. */
    function head(...columns) {
        return h("thead", {}, h("tr", {}, ...columns.map(([label, numeric]) => h("th", numeric ? { class: "amount" } : {}, label))));
    }

    /**
     * A change that takes a payment out of its list: the next one takes its place in the panel, so that a whole list
     * can be sorted without coming back to it. The list stays, even when another one gets its first payment.
     * @param {object} item
     * @param {Promise<object>} request
     */
    async function leaving(item, request) {
        const id = idOf(item);
        const next = page.table.neighbour(id);
        const data = await request;
        state.wanted = state.list;
        if (state.selected === id) state.selected = next;
        return data;
    }

    /** Buttons "Suivre" and "Écarter" of a proposal, for its row and for the panel. */
    function decisionButtons(item, size = "") {
        const follow = button(t("Suivre"), () => run(follow, () => leaving(item, decide([item], "active")), t("{name} est suivi.", { name: item.name })), { class: `${size} primary`.trim() });
        const dismiss = button(t("Écarter"), () => run(dismiss, () => leaving(item, decide([item], "dismissed")), t("{name} est écarté.", { name: item.name })), { class: size });
        return [follow, dismiss];
    }

    /** Button that follows a cancelled or dismissed payment again. */
    function backButton(item, size = "") {
        const back = button(t("Suivre de nouveau"), () => run(back, () => leaving(item, window.api.updateSubscription(item.id, { status: "active" }, choice())), t("{name} est suivi.", { name: item.name })), { class: size });
        return back;
    }

    /** Buttons that follow or dismiss every proposal. */
    function allButtons() {
        const { proposals } = state.data;
        const count = proposals.length;
        const all = button(t("Tout suivre"), () => run(all, () => decide(proposals, "active"), tn(count, "{count} paiement suivi.", "{count} paiements suivis.")));
        const none = button(t("Tout écarter"), async () => {
            const sure = await window.ui.confirm({
                title: tn(count, "Écarter {count} paiement trouvé ?", "Écarter les {count} paiements trouvés ?"),
                message: t("Ils ne seront plus proposés. Vous les retrouverez dans la liste « Écartés », où vous pourrez les suivre. Vos opérations ne changent pas."),
                confirmLabel: t("Tout écarter"),
            });
            if (sure) await run(none, () => decide(proposals, "dismissed"), tn(count, "{count} paiement écarté.", "{count} paiements écartés."));
        });
        return [all, none];
    }

    /** The card of the list on the screen. */
    function listCard() {
        const { list } = state;
        const items = itemsOf(list);
        const used = list === "followed" ? kinds().filter((kind) => items.some((item) => item.kind === kind)) : [];
        if (state.kind !== "all" && !used.includes(state.kind)) state.kind = "all";
        const filter = used.length > 1 && h("div", { class: "view-switch", id: "subscriptions-filter", role: "group", "aria-label": t("Type de paiement") },
            ...["all", ...used].map((kind) => h("button", {
                type: "button", class: kind === state.kind ? "active" : "", "aria-pressed": String(kind === state.kind),
                onclick: () => { state.kind = kind; draw(); },
            }, kind === "all" ? t("Tous") : kindGroupLabel(kind))));
        const actions = { proposals: (item) => decisionButtons(item, "small"), ended: (item) => [backButton(item, "small")], dismissed: (item) => [backButton(item, "small")] }[list];
        page.table = paymentsTable(list, items.filter((item) => state.kind === "all" || item.kind === state.kind), actions);
        return h("div", { class: "card flush subscription-list", id: `subscriptions-${list}` },
            filter && h("div", { class: "subscription-kinds" }, filter),
            list === "proposals" && h("p", { class: "hint subscription-kinds" }, t("NovaCompte les a repérés dans vos opérations. Suivez ceux qui vous intéressent, écartez les autres : ils ne seront plus proposés.")),
            page.table.node);
    }

    // ---- Panel ----

    /** Draw the panel: the payment that was clicked, the comparison, or the total. */
    function drawPanel() {
        const item = state.comparing ? undefined : itemsOf(state.list).find((known) => idOf(known) === state.selected);
        if (!item) state.selected = null;
        page.split.className = ["subscription-split", state.comparing && "comparing", item && "picked"].filter(Boolean).join(" ");
        curves.release();
        const content = item ? detail(item) : state.comparing ? comparison() : overall();
        page.panel.replaceChildren(...content.filter(Boolean));
        curves.sync(); // the chart takes its size from the page
    }

    /** The panel without a payment: the total over time, and its share by kind. */
    function overall() {
        const { data } = state;
        const hint = h("p", { class: "hint" }, t("Cliquez sur un paiement pour voir ici son prix, sa courbe et ses opérations."));
        if (!data.items.length && !data.ended.length) return [hint];
        const shares = data.totals.flatMap((total) => kinds().filter((kind) => total.by_kind[kind]).map((kind) =>
            h("div", {}, h("dt", {}, kindGroupLabel(kind)), h("dd", {}, ...sentence(t("{node} par an"), amount(total.by_kind[kind], total.currency))))));
        return [h("h2", {}, t("Total suivi")), curves.block(null), shares.length > 0 && h("dl", { class: "subscription-facts" }, ...shares), hint];
    }

    /** The panel in comparison. */
    function comparison() {
        return [h("h2", {}, t("Comparer")), curves.block("ticked"), h("p", { class: "hint" }, t("Cochez des paiements dans la liste. Sans case cochée, la courbe est le total."))];
    }

    /** The panel of a payment: price, state, facts, curve, actions and last operations. */
    function detail(item) {
        const close = () => {
            const id = state.selected;
            state.selected = null;
            page.table.mark();
            drawPanel();
            page.table.focus(id);
        };
        const cross = window.ui.iconButton("x", t("Fermer le détail"));
        cross.addEventListener("click", close);
        const change = evolutionOf(item);
        const first = item.payments.at(-1);
        const fact = (label, value) => value && h("div", {}, h("dt", {}, label), h("dd", {}, value));
        const day = (value) => value && window.ui.date(value);
        return [
            button(t("Retour à la liste"), close, { class: "small subscription-return", icon: "chevron-left" }),
            h("div", { class: "subscription-heading" }, h("h2", {}, item.name), cross),
            item.note && h("p", { class: "subscription-comment" }, item.note),
            h("p", { class: "subscription-price" }, h("span", { class: "amount" }, priceText(item)), h("span", { class: "subscription-soft" }, ` ${perRhythm(item.rhythm)}`)),
            item.rhythm !== "yearly" && h("p", { class: "subscription-soft" }, ...sentence(t("soit {node} par an"), amount(item.yearly, item.currency))),
            change && h("p", { class: evolutionValue(item) > 0 ? "subscription-up" : "subscription-soft" }, change),
            item.status === "active" && item.state !== "ok" && stateLine(item),
            h("dl", { class: "subscription-facts" }, ...[
                fact(t("Type"), kindChoice(item)),
                fact(t("Catégorie"), item.category),
                fact(t("Compte"), item.accounts.join(", ")),
                fact(t("Paiements"), first ? t("{count}, depuis le {date}", { count: item.payments.length, date: day(first.date) }) : t("Aucun paiement trouvé dans vos opérations")),
                fact(t("Prochain"), item.status === "active" || item.id === null ? day(item.next_date) : null),
                fact(t("Résilié le"), day(item.ended_on)),
            ].filter(Boolean)),
            item.payments.length > 1 && curves.block(item),
            h("div", { class: "subscription-actions" }, ...detailActions(item)),
            item.payments.length > 0 && lastPayments(item),
        ];
    }

    /** What can be done with the payment of the panel. */
    function detailActions(item) {
        const edit = button(t("Modifier..."), () => openEdit(item), { icon: "pencil" });
        const link = (item.id !== null || state.data.items.length > 0) && button(t("Rapprocher..."), () => (item.id === null ? openJoin(item) : openLinks(item.id)), { icon: "merge" });
        if (item.id === null) return [...decisionButtons(item), edit, link];
        const forget = button(t("Ne plus suivre"), () => run(forget, () => leaving(item, window.api.forgetSubscription(item.id, choice())), t("{name} n'est plus suivi.", { name: item.name })));
        if (item.status !== "active") return [backButton(item), edit, link];
        return [edit, link, button(t("Résilié..."), () => openEnd(item.id, item.name)), forget];
    }

    /** The last operations of a payment, then all of them on request. */
    function lastPayments(item) {
        const node = h("div", { class: "subscription-payments" });
        const fill = (count) => {
            const rows = item.payments.slice(0, count).map((payment) => h("tr", {}, h("td", {}, window.ui.date(payment.date)),
                h("td", { class: "subscription-text", title: payment.payee }, payment.payee), h("td", { class: "amount" }, window.ui.money(payment.amount, item.currency))));
            const more = item.payments.length > count && button(t("Voir les {count} paiements", { count: item.payments.length }), () => fill(item.payments.length), { class: "link-button" });
            node.replaceChildren(...[h("table", { class: "full-width" }, head([t("Date")], [t("Libellé")], [t("Montant"), true]), h("tbody", {}, ...rows)), more].filter(Boolean));
        };
        fill(FIRST_PAYMENTS);
        return node;
    }

    /**
     * Last change of price, or a bill compared with the year before; "" without either. The review shows it too.
     * @param {{change: object|null, evolution: number|null}} item
     */
    function evolutionText({ change, evolution }) {
        if (change) return t("{percent} le {date}", { percent: changePercent(change), date: window.ui.date(change.date) });
        return evolution === null ? "" : t("{percent} sur un an", { percent: percent(evolution) });
    }

    /** evolutionText of a payment of the overview. */
    function evolutionOf(item) {
        return evolutionText({ change: item.changes[item.changes.length - 1] ?? null, evolution: item.evolution });
    }

    /** The change shown in the list, colored when it is an increase. */
    function evolutionCell(item) {
        return h("td", { class: `subscription-change ${evolutionValue(item) > 0 ? "subscription-up" : ""}`.trim() }, evolutionOf(item));
    }

    /** Pill of the state of a followed payment. */
    function statePill(item) {
        const [text, tone] = {
            ok: [t("À jour"), "ok"], late: [t("En retard"), "warn"], stopped: [t("Arrêté ?"), "warn"],
            ended: [t("Résilié"), ""], unknown: [t("Aucun paiement"), "warn"],
        }[item.state];
        return h("span", { class: `pill ${tone}`.trim() }, text);
    }

    /** State of a followed payment, and the way to the operations that may be the missing one. */
    function stateLine(item) {
        return h("div", { class: "subscription-state" }, statePill(item),
            item.near > 0 && h("button", { type: "button", class: "link-button subscription-near", onclick: () => openLinks(item.id) },
                tn(item.near, "{count} opération proche", "{count} opérations proches")));
    }

    /** Cell of the state. */
    function stateCell(item) {
        return h("td", {}, stateLine(item));
    }

    // ---- Windows ----

    let fieldSeq = 0;

    /** A labelled field of a window. */
    function field(label, input, wide = false) {
        input.id = input.id || `subscription-field-${++fieldSeq}`;
        return h("div", { class: wide ? "field span-2" : "field" }, h("label", { for: input.id }, label), input);
    }

    /** A list of choices. */
    function select(choices, value) {
        const node = h("select", {}, ...choices.map(([key, text]) => h("option", { value: key }, text)));
        node.value = value;
        return node;
    }

    /** The kinds, then the choice that adds one. */
    function kindSelect(value) {
        const all = kinds();
        return select([...(all.includes(value) ? all : [...all, value]).map((kind) => [kind, kindLabel(kind)]), [NEW_KIND, t("Nouveau type...")]], value);
    }

    /** The kind field of a window: the list, and under it the name of a new kind when that is the choice. */
    function kindField(value) {
        const list = kindSelect(value);
        const own = h("input", { type: "text", maxLength: 40, hidden: true, "aria-label": t("Nom du nouveau type"), placeholder: t("Nom du nouveau type") });
        list.addEventListener("change", () => {
            own.hidden = list.value !== NEW_KIND;
            if (!own.hidden) own.focus();
        });
        const node = field(t("Type"), list);
        node.append(own);
        return {
            node,
            value: () => {
                if (list.value !== NEW_KIND) return list.value;
                if (!own.value.trim()) throw new Error(t("Donnez un nom au nouveau type."));
                return own.value.trim();
            },
        };
    }

    const rhythmSelect = (value) => select(RHYTHMS.map((rhythm) => [rhythm, rhythmLabel(rhythm)]), value);

    /**
     * Show a window. A refused save keeps it open with its message.
     * @param {{title: string, content: Node[], actions?: Node[], submitLabel?: string, onSubmit?: function(): Promise<void>}} options
     * @returns {HTMLDialogElement}
     */
    function openWindow({ title, content, actions = [], submitLabel, onSubmit }) {
        const dialog = document.getElementById("subscription-dialog");
        const error = h("div", { class: "notice err", role: "alert", hidden: true });
        const form = h("form", {
            onsubmit: async (event) => {
                event.preventDefault();
                if (!onSubmit) return;
                await window.ui.busy(form.querySelector("button[type=submit]"), async () => {
                    try {
                        error.hidden = true;
                        await onSubmit();
                        dialog.close();
                    } catch (failure) {
                        error.textContent = failure.message;
                        error.hidden = false;
                    }
                });
            },
        }, h("h2", { id: "subscription-dialog-title" }, title), ...content.filter(Boolean), error,
        h("div", { class: "dialog-actions" }, ...actions, button(onSubmit ? t("Annuler") : t("Fermer"), () => dialog.close()),
            onSubmit ? h("button", { type: "submit", class: "primary" }, submitLabel ?? t("Enregistrer")) : null));
        dialog.replaceChildren(form);
        if (dialog.open) dialog.close();
        dialog.showModal();
        return dialog;
    }

    /**
     * Settings of a payment: name, kind, rhythm and note, the cursor in the name. Saving a proposal follows it.
     * @param {object} item
     */
    function openEdit(item) {
        const known = item.id !== null;
        const name = h("input", { type: "text", value: item.name, maxLength: 200, required: true });
        const kind = kindField(item.kind);
        const rhythm = rhythmSelect(item.rhythm);
        const note = h("input", { type: "text", value: item.note ?? "", maxLength: 2000, placeholder: t("Exemple : engagement jusqu'en mars") });
        const settings = () => ({ name: name.value, kind: kind.value(), rhythm: rhythm.value, note: note.value });
        openWindow({
            title: item.name,
            content: [
                !known && h("p", { class: "hint" }, t("Donnez à ce paiement le nom qui vous parle, puis suivez-le. Vos opérations ne changent pas.")),
                h("div", { class: "form-grid" }, field(t("Nom"), name), kind.node, field(t("Rythme"), rhythm), field(t("Note"), note)),
            ],
            submitLabel: known ? undefined : t("Suivre"),
            onSubmit: () => {
                const values = settings();
                if (known) return apply(window.api.updateSubscription(item.id, values, choice()));
                return apply(leaving(item, window.api.decideSubscriptions([{ ...decision(item, "active"), ...values }], choice())), t("{name} est suivi.", { name: values.name }));
            },
        });
        name.focus();
        name.select();
    }

    /** The followed, cancelled or dismissed payment of an id, as last sent by the server. */
    function findItem(id) {
        return [...state.data.items, ...state.data.ended, ...state.data.dismissed].find((item) => item.id === id);
    }

    /**
     * Rows of operations, each with one action.
     * @param {object[]} operations
     * @param {string} label of the action
     * @param {function(HTMLButtonElement, object): void} onAction
     */
    function operationsTable(operations, label, onAction) {
        return h("div", { class: "table-scroll subscription-payments" }, h("table", { class: "full-width" },
            head([t("Date")], [t("Libellé")], [t("Compte")], [t("Montant"), true], [""]),
            h("tbody", {}, ...operations.map((row) => {
                const action = button(label, () => onAction(action, row), { class: "small" });
                return h("tr", {}, h("td", {}, window.ui.date(row.date)),
                    h("td", {}, row.payee, row.taken_by ? h("div", { class: "hint" }, t("Déjà dans {name}", { name: row.taken_by })) : null),
                    h("td", {}, row.account), h("td", { class: "amount" }, window.ui.money(row.amount, row.currency)), h("td", { class: "actions" }, action));
            }))));
    }

    /**
     * The window that says which operations are payments of a line: names recognized, operations to attach, those it
     * has and those taken out. Every action is saved at once and the window is filled again.
     * @param {number} id
     */
    async function openLinks(id) {
        const section = () => h("section", { class: "subscription-section" });
        const [names, found, attached, detached] = [section(), section(), section(), section()];
        const search = h("input", { type: "search", placeholder: t("Nom ou libellé"), autocomplete: "off" });
        let links = null;
        let timer = null;
        let seq = 0;

        /** Send a change, then fill the window again. */
        const change = (node, request, message) => window.ui.busy(node, async () => {
            try {
                await apply(request(), message);
                await refresh();
            } catch (error) {
                window.showToast(error.message, true);
            }
        });
        const attach = (node, row) => change(node, () => window.api.linkSubscription(id, [row.transaction_id], true, choice()), t("Opération rattachée."));
        const detach = (node, row) => change(node, () => window.api.linkSubscription(id, [row.transaction_id], false, choice()), t("Opération détachée."));

        /** Operations to attach: those that look like the payment, or those of the search. */
        const showFound = async () => {
            const current = ++seq;
            const text = search.value.trim();
            let rows = links.candidates;
            if (text.length >= 2) {
                rows = (await window.api.getSubscriptionLinks(id, text)).candidates;
                if (current !== seq) return;
            }
            const nothing = text.length >= 2 ? t("Aucune dépense trouvée.") : t("Aucune opération ne ressemble à ce paiement. Cherchez-la par son nom.");
            found.replaceChildren(rows.length ? operationsTable(rows, t("Rattacher"), attach) : h("p", { class: "hint" }, nothing));
        };

        const refresh = async () => {
            links = await window.api.getSubscriptionLinks(id);
            names.replaceChildren(h("h3", {}, t("Noms reconnus")), h("div", { class: "chip-list" }, ...links.names.map((name) => {
                const remove = name.id !== null && h("button", { type: "button", class: "chip-remove", title: t("Oublier le nom {name}", { name: name.key }), "aria-label": t("Oublier le nom {name}", { name: name.key }) }, window.ui.icon("x"));
                if (remove) remove.addEventListener("click", () => change(remove, () => window.api.forgetSubscriptionName(id, name.id, choice()), t("Nom oublié.")));
                return h("span", { class: "chip" }, h("span", {}, name.key), remove);
            })));
            attached.replaceChildren(h("h3", {}, t("Opérations de ce paiement ({count})", { count: links.operations.length })),
                links.operations.length ? operationsTable(links.operations, t("Détacher"), detach) : h("p", { class: "hint" }, t("Aucune opération.")));
            detached.replaceChildren(...(links.detached.length
                ? [h("h3", {}, t("Opérations détachées ({count})", { count: links.detached.length })), operationsTable(links.detached, t("Remettre"), attach)] : []));
            await showFound();
        };

        search.addEventListener("input", () => {
            clearTimeout(timer);
            timer = setTimeout(() => showFound().catch((error) => window.showToast(error.message, true)), SEARCH_DELAY_MS);
        });
        openWindow({
            title: t("Rapprocher : {name}", { name: findItem(id).name }),
            content: [
                h("p", { class: "hint" }, t("La banque change parfois le libellé d'un paiement. Rattachez l'opération : son nom est retenu, et les suivantes seront reconnues seules. Vos opérations ne changent pas.")),
                names,
                h("section", { class: "subscription-section" }, h("h3", {}, t("Rattacher une opération")), field(t("Chercher une dépense"), search, true), found),
                attached, detached,
            ],
        });
        try {
            await refresh();
        } catch (error) {
            window.ui.loadError(names, t("Impossible de charger les opérations"), error, () => openLinks(id));
        }
    }

    /** A proposal that is in fact a followed payment under another label: give it all its operations. */
    function openJoin(item) {
        const target = select(state.data.items.map((followed) => [String(followed.id), followed.name]), String(state.data.items[0].id));
        openWindow({
            title: t("Rapprocher : {name}", { name: item.name }),
            content: [
                h("p", { class: "hint" }, t("Si ces paiements sont ceux d'un paiement déjà suivi, sous un autre libellé, rattachez-les. Le nom est retenu pour la suite.")),
                h("div", { class: "form-grid" }, field(t("Paiement suivi"), target, true)),
            ],
            submitLabel: t("Rattacher"),
            onSubmit: () => apply(leaving(item, window.api.linkSubscription(Number(target.value), item.payments.flatMap((payment) => payment.transaction_ids), true, choice())),
                tn(item.count, "{count} opération rattachée.", "{count} opérations rattachées.")),
        });
    }

    /** Ask the name of a new kind, and give it to a payment. */
    function openNewKind(item) {
        const own = h("input", { type: "text", maxLength: 40, required: true, placeholder: t("Exemple : Dons") });
        openWindow({
            title: t("Nouveau type"),
            content: [
                h("p", { class: "hint" }, t("Ce type sera donné à {name}, puis proposé pour tous les paiements. Il disparaît quand plus aucun paiement ne le porte.", { name: item.name })),
                h("div", { class: "form-grid" }, field(t("Nom"), own)),
            ],
            onSubmit: () => {
                const name = own.value.trim();
                if (!name) throw new Error(t("Donnez un nom au nouveau type."));
                return setKind(item, name);
            },
        });
        own.focus();
    }

    /** Ask the date of a cancellation. */
    function openEnd(id, name) {
        const today = new Date();
        const iso = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
        const day = h("input", { type: "date", value: iso, required: true });
        openWindow({
            title: t("{name} : résilié", { name }),
            content: [
                h("p", {}, t("NovaCompte ne résilie rien à votre place : faites la démarche auprès du fournisseur. Ici, le paiement sort de vos totaux, et vous êtes prévenu si un paiement passe quand même après cette date.")),
                h("div", { class: "form-grid" }, field(t("Résilié le"), day)),
            ],
            onSubmit: () => apply(leaving(findItem(id), window.api.updateSubscription(id, { status: "ended", ended_on: day.value }, choice())), t("{name} passe dans « Résiliés ».", { name })),
        });
    }

    /** Follow a payment NovaCompte did not find: pick one of its operations and give its rhythm. */
    function openAdd() {
        let chosen = null;
        let timer = null;
        let seq = 0;
        const search = h("input", { type: "search", placeholder: t("Nom ou libellé"), autocomplete: "off" });
        const results = h("div", { class: "subscription-results", role: "radiogroup", "aria-label": t("Opérations trouvées") });
        const name = h("input", { type: "text", maxLength: 200 });
        const kind = kindField("subscription");
        const rhythm = rhythmSelect("yearly");
        const show = async () => {
            const current = ++seq;
            chosen = null;
            if (search.value.trim().length < 2) {
                results.replaceChildren();
                return;
            }
            const found = await window.api.searchTransactions({ text: search.value.trim(), direction: "expense" }, { limit: SEARCH_LIMIT });
            if (current !== seq) return;
            const rows = found.items.filter((row) => !row.is_transfer);
            results.replaceChildren(...rows.map((row) => h("label", { class: "check" },
                h("input", { type: "radio", name: "subscription-operation", onchange: () => { chosen = row.id; } }),
                `${window.ui.date(row.date)}  ${row.payee}  `, amount(-row.amount))));
            if (!rows.length) results.replaceChildren(h("p", { class: "hint" }, t("Aucune dépense trouvée.")));
        };
        search.addEventListener("input", () => {
            clearTimeout(timer);
            timer = setTimeout(() => show().catch((error) => window.showToast(error.message, true)), SEARCH_DELAY_MS);
        });
        openWindow({
            title: t("Ajouter un paiement"),
            content: [
                h("p", { class: "hint" }, t("Pour un paiement que NovaCompte n'a pas trouvé seul, par exemple un abonnement annuel payé une seule fois. Choisissez une de ses opérations.")),
                h("div", { class: "form-grid" }, field(t("Chercher une dépense"), search, true)), results,
                h("div", { class: "form-grid" }, field(t("Nom (facultatif)"), name), kind.node, field(t("Rythme"), rhythm)),
            ],
            submitLabel: t("Suivre"),
            onSubmit: async () => {
                if (chosen === null) throw new Error(t("Choisissez une opération dans la liste."));
                await apply(window.api.decideSubscriptions([{ transaction_id: chosen, rhythm: rhythm.value, kind: kind.value(), name: name.value || null, status: "active" }], choice()));
                const added = state.data.items.find((item) => item.payments.some((payment) => payment.transaction_ids.includes(chosen)));
                if (added) reveal(added);
            },
        });
        search.focus();
    }

    /** The curves of the panel and their boxes (subscription-curves.js), made by init. */
    let curves = null;

    /** Wire the page. */
    function init() {
        curves = window.subscriptionCurves.create({ h, button });
        document.getElementById("subscriptions-add").addEventListener("click", openAdd);
        window.api.loadPreference(VIEW_SETTING, (value) => {
            state.view = readView(value);
            if (state.data) draw();
        });
        window.api.loadPreference(FILTER_SETTING, (value) => {
            const before = JSON.stringify(state.filter);
            state.filter = readFilter(value);
            // state.seq, not state.data: a first load may be on its way without the filter (the page opens on this tab).
            if (!state.seq || JSON.stringify(state.filter) === before) return;
            syncFilters();
            load();
        });
        window.onTabShown("tab-abonnements", load);
    }

    window.subscriptionsUi = { alertText, rhythmLabel, evolutionText };
    document.addEventListener("DOMContentLoaded", init);
})();

/**
 * Abonnements tab: the regular payments found among the operations (GET /subscriptions), those the user
 * follows, what they cost over a year, what changed, and the windows to follow, change or add one.
 *
 * The server computes everything from the operations and sends the whole overview back after each write, so the
 * page is simply drawn again. Nothing here touches an operation. Written with t() from the start.
 */
(function () {
    const t = (...args) => window.t(...args);
    const tn = (...args) => window.tn(...args);

    /** Value of the "Nouveau type..." choice; no kind can have it, the server trims the names. */
    const NEW_KIND = " new";
    const PROPOSALS_OPEN_SETTING = "ui.subscriptions_proposals_open";
    const RHYTHMS = ["weekly", "monthly", "bimonthly", "quarterly", "semiannual", "yearly"];
    const SEARCH_DELAY_MS = 300;
    const SEARCH_LIMIT = 20;

    const state = { data: null, kind: "all", separate: false, seq: 0, chart: null, picked: new Map(), proposalsOpen: true };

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

    // ---- Server ----

    /** Load the overview and draw the page. */
    async function load() {
        const seq = ++state.seq;
        const body = document.getElementById("subscriptions-body");
        body.setAttribute("aria-busy", "true");
        try {
            const data = await window.api.listSubscriptions(state.separate);
            if (seq !== state.seq) return;
            state.data = data;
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

    /** Body of a decision about a proposal. */
    function decision(item, status) {
        return { key: item.key, amount: item.amount, rhythm: item.rhythm, kind: item.kind, name: item.name, status };
    }

    /** Follow or dismiss proposals. */
    function decide(items, status) {
        return window.api.decideSubscriptions(items.map((item) => decision(item, status)), state.separate);
    }

    // ---- Page ----

    /** Draw every card from state.data. */
    function draw() {
        const { data } = state;
        const body = document.getElementById("subscriptions-body");
        document.getElementById("subscriptions-separate-label").hidden = !data.has_separate;
        const nothing = !data.items.length && !data.proposals.length && !data.ended.length && !data.dismissed.length;
        if (nothing) {
            body.replaceChildren(h("div", { class: "card" }, h("p", { class: "empty" },
                h("strong", {}, t("Aucun paiement régulier trouvé.")),
                t("Il faut en général trois paiements au même rythme. Importez quelques mois de relevés, ou ajoutez un paiement à la main."))));
            return;
        }
        for (const item of data.proposals) item.kind = state.picked.get(proposalId(item)) ?? item.kind;
        body.replaceChildren(...[
            totalsCard(data), alertsStack(data), followedCard(data), proposalsCard(data),
            foldedCard("subscriptions-ended", t("Résiliés"), data.ended), foldedCard("subscriptions-dismissed", t("Écartés"), data.dismissed),
        ].filter(Boolean));
    }

    /** One figure of the totals. */
    function stat(label, value, currency) {
        return h("div", { class: "stat" }, h("span", { class: "stat-label" }, label),
            h("span", { class: "stat-value" }, currency ? amount(value, currency) : String(value)));
    }

    /** Cost of the followed payments, one line per currency; null while nothing is followed. */
    function totalsCard(data) {
        if (!data.totals.length) return null;
        return h("div", { class: "card", id: "subscriptions-totals" }, ...data.totals.map((total) => h("div", { class: "stat-row" },
            stat(t("Par an"), total.yearly, total.currency),
            stat(t("Par mois, en moyenne"), total.monthly, total.currency),
            stat(t("Paiements suivis"), total.count),
            ...(Object.keys(total.by_kind).length > 1
                ? kinds().filter((kind) => total.by_kind[kind]).map((kind) => stat(t("{kind} par an", { kind: kindGroupLabel(kind) }), total.by_kind[kind], total.currency))
                : []))));
    }

    /** The alerts, each with "Vu" and, for a payment that did not come, "Résilié". */
    function alertsStack(data) {
        if (!data.alerts.length) return null;
        return h("div", { class: "notice-stack", id: "subscriptions-alerts" }, ...data.alerts.map((alert) => {
            const seen = button(t("Vu"), () => run(seen, () => window.api.updateSubscription(alert.subscription_id, { seen: true }, state.separate)), { class: "small" });
            const ended = alert.type === "missing" && button(t("Résilié"), () => openEnd(alert.subscription_id, alert.name), { class: "small" });
            return h("div", { class: "notice warn" }, window.ui.icon("triangle-alert"), h("div", { class: "notice-text" }, alertText(alert)), ended, seen);
        }));
    }

    /**
     * Name of a payment, a button that opens its detail, and a pencil that opens it ready to be renamed. Under them:
     * the user's note, the bank label once the name no longer says it, and the category.
     */
    function nameCell(item) {
        const rename = window.ui.iconButton("pencil", t("Renommer \"{name}\"", { name: item.name }), "subscription-rename");
        rename.addEventListener("click", () => openDetail(item, true));
        const link = window.ui.iconButton("merge", t("Rapprocher les opérations de {name}", { name: item.name }), "subscription-link");
        link.addEventListener("click", () => (item.id === null ? openJoin(item) : openLinks(item.id)));
        return h("td", {},
            h("div", { class: "subscription-title" },
                h("button", { type: "button", class: "link-button subscription-name", onclick: () => openDetail(item) }, item.name), rename,
                item.id !== null || state.data.items.length ? link : null),
            item.note ? h("div", { class: "subscription-note" }, item.note) : null,
            item.renamed ? h("div", { class: "hint" }, t("Libellé : {label}", { label: item.payments[0]?.payee ?? item.key })) : null,
            item.category ? h("div", { class: "hint" }, item.category) : null);
    }

    /** Accounts that pay, the last one used first. */
    function accountCell(item) {
        return h("td", { class: "subscription-account" }, item.accounts.join(", "));
    }

    /** What tells a proposal from the others: it has no id. */
    function proposalId(item) {
        return `${item.key}|${item.amount}`;
    }

    /**
     * Give a payment its kind: saved at once when it is followed, kept until then for a proposal.
     * @returns {Promise<void>}
     */
    async function setKind(item, kind) {
        if (item.id !== null) {
            await apply(window.api.updateSubscription(item.id, { kind }, state.separate));
            return;
        }
        state.picked.set(proposalId(item), kind);
        draw();
    }

    /** Kind of a payment, changed on the spot. */
    function kindCell(item) {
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
        return h("td", { class: "subscription-kind" }, node);
    }

    /** Price of a payment; "environ" before the average of a bill. */
    function priceCell(item) {
        const text = window.ui.money(item.amount, item.currency);
        return h("td", { class: "amount" }, item.steady ? text : t("env. {amount}", { amount: text }));
    }

    /** Table head. */
    function head(...columns) {
        return h("thead", {}, h("tr", {}, ...columns.map(([label, numeric]) => h("th", numeric ? { class: "amount" } : {}, label))));
    }

    /** Regular payments found, waiting for the user; folded or not, as the user left them. */
    function proposalsCard(data) {
        if (!data.proposals.length) return null;
        const all = button(t("Tout suivre"), () => run(all, () => decide(data.proposals, "active"), tn(data.proposals.length, "{count} paiement suivi.", "{count} paiements suivis.")), { class: "small" });
        const rows = data.proposals.map((item) => {
            const follow = button(t("Suivre"), () => run(follow, () => decide([item], "active")), { class: "small primary" });
            const dismiss = button(t("Écarter"), () => run(dismiss, () => decide([item], "dismissed")), { class: "small" });
            return h("tr", {}, nameCell(item), accountCell(item), kindCell(item), h("td", {}, rhythmLabel(item.rhythm)), priceCell(item),
                h("td", { class: "amount" }, window.ui.money(item.yearly, item.currency)), h("td", {}, window.ui.date(item.last_date)),
                h("td", { class: "actions" }, h("div", { class: "row-actions subscription-choice" }, follow, dismiss)));
        });
        const card = h("details", { class: "card", id: "subscriptions-proposals", open: state.proposalsOpen },
            h("summary", {}, t("Paiements réguliers trouvés ({count})", { count: data.proposals.length })),
            h("div", { class: "subscription-intro" }, h("p", { class: "hint" }, t("NovaCompte les a repérés dans vos opérations. Suivez ceux qui vous intéressent, écartez les autres : ils ne seront plus proposés.")), all),
            h("div", { class: "table-scroll" }, h("table", { class: "full-width" },
                head([t("Nom")], [t("Compte")], [t("Type")], [t("Rythme")], [t("Prix"), true], [t("Par an"), true], [t("Dernier")], [""]),
                h("tbody", {}, ...rows))));
        card.addEventListener("toggle", () => {
            if (card.open === state.proposalsOpen) return; // also fired when the card is drawn open
            state.proposalsOpen = card.open;
            window.api.savePreference(PROPOSALS_OPEN_SETTING, String(card.open));
        });
        return card;
    }

    /**
     * Last change of price, or a bill compared with the year before; "" without either. The review shows it too.
     * @param {{change: object|null, evolution: number|null}} item
     */
    function evolutionText({ change, evolution }) {
        if (change) return t("{percent} le {date}", { percent: changePercent(change), date: window.ui.date(change.date) });
        return evolution === null ? "" : t("{percent} sur un an", { percent: percent(evolution) });
    }

    /** The change shown in the list, colored when it is an increase. */
    function evolutionCell(item) {
        const change = item.changes[item.changes.length - 1] ?? null;
        const up = change ? change.after > change.before : item.evolution > 0;
        return h("td", { class: `subscription-change ${up ? "subscription-up" : ""}` }, evolutionText({ change, evolution: item.evolution }));
    }

    /** Pill of the state of a followed payment. */
    function statePill(item) {
        const [text, tone] = {
            ok: [t("À jour"), "ok"], late: [t("En retard"), "warn"], stopped: [t("Arrêté ?"), "warn"],
            ended: [t("Résilié"), ""], unknown: [t("Aucun paiement"), "warn"],
        }[item.state];
        return h("span", { class: `pill ${tone}`.trim() }, text);
    }

    /** Followed payments, with the filter by kind. */
    function followedCard(data) {
        if (!data.items.length) return null;
        const used = kinds().filter((kind) => data.items.some((item) => item.kind === kind));
        if (state.kind !== "all" && !used.includes(state.kind)) state.kind = "all";
        const filter = used.length > 1 && h("div", { class: "view-switch", id: "subscriptions-filter", role: "group", "aria-label": t("Type de paiement") },
            ...["all", ...used].map((kind) => h("button", {
                type: "button", class: kind === state.kind ? "active" : "", "aria-pressed": String(kind === state.kind),
                onclick: () => { state.kind = kind; draw(); },
            }, kind === "all" ? t("Tous") : kindGroupLabel(kind))));
        const shown = data.items.filter((item) => state.kind === "all" || item.kind === state.kind);
        const rows = shown.map((item) => h("tr", {}, nameCell(item), accountCell(item), kindCell(item), h("td", {}, rhythmLabel(item.rhythm)),
            priceCell(item), h("td", { class: "amount" }, window.ui.money(item.yearly, item.currency)), evolutionCell(item),
            h("td", {}, item.last_date ? window.ui.date(item.last_date) : ""), h("td", {}, item.next_date ? window.ui.date(item.next_date) : ""),
            h("td", {}, statePill(item), item.near > 0 && h("button", { type: "button", class: "link-button subscription-near", onclick: () => openLinks(item.id) },
                tn(item.near, "{count} opération proche", "{count} opérations proches")))));
        return h("div", { class: "card flush", id: "subscriptions-followed" },
            h("div", { class: "card-head" }, h("h2", {}, t("Paiements suivis")), filter),
            h("div", { class: "table-scroll" }, h("table", { class: "full-width" },
                head([t("Nom")], [t("Compte")], [t("Type")], [t("Rythme")], [t("Prix"), true], [t("Par an"), true], [t("Évolution")], [t("Dernier")], [t("Prochain")], [t("État")]),
                h("tbody", {}, ...rows))));
    }

    /** Cancelled or dismissed payments, folded; "Suivre de nouveau" puts one back. */
    function foldedCard(id, title, items) {
        if (!items.length) return null;
        const wasOpen = document.getElementById(id)?.open ?? false;
        const rows = items.map((item) => {
            const back = button(t("Suivre de nouveau"), () => run(back, () => window.api.updateSubscription(item.id, { status: "active" }, state.separate)), { class: "small" });
            return h("tr", {}, nameCell(item), accountCell(item), kindCell(item), h("td", {}, rhythmLabel(item.rhythm)), priceCell(item),
                h("td", {}, item.last_date ? window.ui.date(item.last_date) : ""),
                h("td", {}, item.ended_on ? t("Résilié le {date}", { date: window.ui.date(item.ended_on) }) : ""),
                h("td", { class: "actions" }, h("div", { class: "row-actions subscription-choice" }, back)));
        });
        return h("details", { class: "card", id, open: wasOpen }, h("summary", {}, `${title} (${items.length})`),
            h("div", { class: "table-scroll" }, h("table", { class: "full-width" },
                head([t("Nom")], [t("Compte")], [t("Type")], [t("Rythme")], [t("Prix"), true], [t("Dernier")], [""], [""]), h("tbody", {}, ...rows))));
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

    /** Price of each payment over time, as steps for a fixed price and points for a bill. */
    function drawChart(canvas, item) {
        state.chart?.destroy();
        state.chart = null;
        if (typeof Chart === "undefined") return;
        const theme = window.ui.chartTheme();
        const payments = [...item.payments].reverse();
        const options = window.ui.chartOptions(theme, { legend: false });
        options.scales.y.beginAtZero = true;
        state.chart = new Chart(canvas, {
            type: item.steady ? "line" : "bar",
            data: {
                labels: payments.map((payment) => window.ui.date(payment.date)),
                datasets: [{ label: t("Montant"), data: payments.map((payment) => payment.amount), stepped: item.steady, borderColor: theme.series[0], backgroundColor: theme.series[0], pointRadius: 2, borderWidth: 2 }],
            },
            options,
        });
    }

    /**
     * Detail of a payment: its settings, its prices and its operations. Saving a proposal follows it, with the name
     * and the note given here.
     * @param {object} item
     * @param {boolean} [rename] put the cursor in the name, selected
     */
    function openDetail(item, rename = false) {
        const followed = item.id !== null;
        const name = h("input", { type: "text", value: item.name, maxLength: 200, required: true });
        const kind = kindField(item.kind);
        const rhythm = rhythmSelect(item.rhythm);
        const note = h("input", { type: "text", value: item.note ?? "", maxLength: 2000, placeholder: t("Exemple : engagement jusqu'en mars") });
        const canvas = h("canvas", { role: "img", "aria-label": t("Montant de chaque paiement") });
        const facts = h("p", { class: "hint" }, item.accounts.length ? `${t("Payé depuis : {accounts}", { accounts: item.accounts.join(", ") })}. ` : "", [
            item.count ? tn(item.count, "{count} paiement trouvé", "{count} paiements trouvés") : t("Aucun paiement trouvé dans vos opérations"),
            item.next_date ? t("prochain vers le {date}", { date: window.ui.date(item.next_date) }) : "",
        ].filter(Boolean).join(", "));
        const payments = item.payments.length > 0 && h("div", { class: "table-scroll subscription-payments" }, h("table", { class: "full-width" },
            head([t("Date")], [t("Libellé")], [t("Montant"), true]),
            h("tbody", {}, ...item.payments.map((payment) => h("tr", {}, h("td", {}, window.ui.date(payment.date)), h("td", {}, payment.payee),
                h("td", { class: "amount" }, window.ui.money(payment.amount, item.currency)))))));
        const actions = [];
        if (item.status === "active") {
            actions.push(button(t("Résilié..."), () => openEnd(item.id, item.name)));
        }
        if (followed) {
            actions.push(button(t("Rapprocher..."), () => openLinks(item.id)));
            const forget = button(t("Ne plus suivre"), () => run(forget, async () => {
                const data = await window.api.forgetSubscription(item.id, state.separate);
                document.getElementById("subscription-dialog").close();
                return data;
            }));
            actions.push(forget);
        }
        const settings = () => ({ name: name.value, kind: kind.value(), rhythm: rhythm.value, note: note.value });
        const choose = (status) => window.api.decideSubscriptions([{ ...decision(item, status), ...settings() }], state.separate);
        if (!followed) {
            const dismiss = button(t("Écarter"), () => run(dismiss, async () => {
                const data = await choose("dismissed");
                document.getElementById("subscription-dialog").close();
                return data;
            }));
            actions.push(dismiss);
        }
        openWindow({
            title: item.name,
            content: [
                !followed && h("p", { class: "hint" }, t("Donnez à ce paiement le nom qui vous parle, puis suivez-le. Vos opérations ne changent pas.")),
                h("div", { class: "form-grid" }, field(t("Nom"), name), kind.node, field(t("Rythme"), rhythm), field(t("Note"), note)),
                facts,
                item.payments.length > 1 && h("div", { class: "subscription-chart" }, canvas),
                payments,
            ],
            actions,
            submitLabel: followed ? undefined : t("Suivre"),
            onSubmit: () => apply(followed ? window.api.updateSubscription(item.id, settings(), state.separate) : choose("active")),
        });
        if (rename) {
            name.focus();
            name.select();
        }
        if (item.payments.length > 1) drawChart(canvas, item);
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
        const attach = (node, row) => change(node, () => window.api.linkSubscription(id, [row.transaction_id], true, state.separate), t("Opération rattachée."));
        const detach = (node, row) => change(node, () => window.api.linkSubscription(id, [row.transaction_id], false, state.separate), t("Opération détachée."));

        /** Operations to attach: those that look like the payment, or those of the search. */
        const showFound = async () => {
            const current = ++seq;
            const text = search.value.trim();
            let rows = links.candidates;
            if (text.length >= 2) {
                rows = (await window.api.getSubscriptionLinks(id, state.separate, text)).candidates;
                if (current !== seq) return;
            }
            const nothing = text.length >= 2 ? t("Aucune dépense trouvée.") : t("Aucune opération ne ressemble à ce paiement. Cherchez-la par son nom.");
            found.replaceChildren(rows.length ? operationsTable(rows, t("Rattacher"), attach) : h("p", { class: "hint" }, nothing));
        };

        const refresh = async () => {
            links = await window.api.getSubscriptionLinks(id, state.separate);
            names.replaceChildren(h("h3", {}, t("Noms reconnus")), h("div", { class: "chip-list" }, ...links.names.map((name) => {
                const remove = name.id !== null && h("button", { type: "button", class: "chip-remove", title: t("Oublier le nom {name}", { name: name.key }), "aria-label": t("Oublier le nom {name}", { name: name.key }) }, window.ui.icon("x"));
                if (remove) remove.addEventListener("click", () => change(remove, () => window.api.forgetSubscriptionName(id, name.id, state.separate), t("Nom oublié.")));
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
            onSubmit: () => apply(window.api.linkSubscription(Number(target.value), item.payments.flatMap((payment) => payment.transaction_ids), true, state.separate),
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
            onSubmit: () => apply(window.api.updateSubscription(id, { status: "ended", ended_on: day.value }, state.separate)),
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
                await apply(window.api.decideSubscriptions([{ transaction_id: chosen, rhythm: rhythm.value, kind: kind.value(), name: name.value || null, status: "active" }], state.separate));
            },
        });
        search.focus();
    }

    /** Wire the page. */
    function init() {
        document.getElementById("subscriptions-add").addEventListener("click", openAdd);
        document.getElementById("subscriptions-separate").addEventListener("change", (event) => {
            state.separate = event.target.checked;
            load();
        });
        document.getElementById("subscription-dialog").addEventListener("close", () => {
            state.chart?.destroy();
            state.chart = null;
        });
        window.api.loadPreference(PROPOSALS_OPEN_SETTING, (value) => {
            state.proposalsOpen = value !== "false";
            const card = document.getElementById("subscriptions-proposals");
            if (card) card.open = state.proposalsOpen;
        });
        window.onTabShown("tab-abonnements", load);
    }

    window.subscriptionsUi = { alertText, rhythmLabel, evolutionText };
    document.addEventListener("DOMContentLoaded", init);
})();

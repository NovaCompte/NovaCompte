/**
 * Bourse tab: a watchlist of securities (stocks, ETFs, indices, crypto) with their quotes
 * and price curves, read from Yahoo by the server (/market routes).
 *
 * Watch only: nothing here touches the accounts. The list lives in the database, the quotes
 * are fetched each time the tab is shown or "Actualiser" is clicked (the server caches them
 * for a few minutes). Quotes are public figures, so the discreet mode leaves them readable.
 */
(function () {
    const PERIODS = ["1J", "1S", "1M", "6M", "1A", "5A", "Max"];
    // Name shown on a button; the code itself goes to the server.
    const PERIOD_NAMES = { "1J": window.t("1J"), "1S": window.t("1S"), "1M": "1M", "6M": "6M", "1A": window.t("1A"), "5A": window.t("5A"), Max: "Max" };
    const DEFAULT_PERIOD = "1A";
    const PERIOD_KEY = "newmoney.market.period";
    // The small curves of the list have their own period, the day by default as before.
    const DEFAULT_LIST_PERIOD = "1J";
    const LIST_PERIOD_KEY = "newmoney.market.listPeriod";
    const SEARCH_DELAY_MS = 300;
    const SEARCH_MIN_CHARS = 2;
    const SEARCH_MAX_RESULTS = 8;
    const OFFLINE_MESSAGE = window.t("Cours indisponibles : pas de connexion ou service Yahoo injoignable.");

    const state = {
        items: [],
        selectedId: null,
        period: readPeriod(PERIOD_KEY, DEFAULT_PERIOD),
        listPeriod: readPeriod(LIST_PERIOD_KEY, DEFAULT_LIST_PERIOD),
        // Period the shown quotes were read for: the pills must not say "1A" over 1J figures.
        itemsPeriod: DEFAULT_LIST_PERIOD,
        chart: null,
        lastChart: null,
        searchTimer: null,
        searchSeq: 0,
        chartSeq: 0,
        loading: false,
        reloadPending: false,
    };

    const numberFormats = new Map();

    /**
     * Price formatted the French way, with more decimals for small prices (a 0,8 EUR share
     * needs them, a 7 412 points index does not).
     * @param {number|null|undefined} value
     * @returns {string} "-" when there is no value
     */
    function formatPrice(value) {
        if (typeof value !== "number" || !Number.isFinite(value)) {
            return "-";
        }
        const digits = Math.abs(value) < 10 ? 4 : 2;
        if (!numberFormats.has(digits)) {
            numberFormats.set(digits, new Intl.NumberFormat(window.i18n.locale, { minimumFractionDigits: 2, maximumFractionDigits: digits }));
        }
        return numberFormats.get(digits).format(value);
    }

    /**
     * Signed percentage: 1.234 becomes "+1,23 %".
     * @param {number|null|undefined} value
     * @returns {string}
     */
    function formatPct(value) {
        if (typeof value !== "number" || !Number.isFinite(value)) {
            return "-";
        }
        const text = new Intl.NumberFormat(window.i18n.locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(Math.abs(value));
        return `${value < 0 ? "-" : "+"}${text} %`;
    }

    /**
     * Period remembered in this browser under `key`, or `fallback` when storage is missing or blocked.
     * @param {string} key
     * @param {string} fallback
     * @returns {string}
     */
    function readPeriod(key, fallback) {
        try {
            const stored = localStorage.getItem(key);
            return PERIODS.includes(stored) ? stored : fallback;
        } catch {
            return fallback;
        }
    }

    function savePeriod(key, period) {
        try {
            localStorage.setItem(key, period);
        } catch {
            // Storage blocked: the period is simply not remembered.
        }
    }

    /**
     * French message for a failed /market call: the server's detail is technical English,
     * except for an answer of Yahoo in an unexpected format, already worded for the user.
     * @param {Error & {status?: number}} error
     * @returns {string}
     */
    function errorMessage(error) {
        if (error?.status === 503) {
            return /^(Cours indisponibles|Prices unavailable)/.test(error.message ?? "") ? error.message : OFFLINE_MESSAGE;
        }
        if (error?.status === 409) {
            return window.t("Cette valeur est déjà dans la liste.");
        }
        if (error?.status === 404 || error?.status === 422) {
            return window.t("Symbole inconnu de Yahoo.");
        }
        return error instanceof Error ? error.message : String(error);
    }

    function el(id) {
        return document.getElementById(id);
    }

    function setNotice(message) {
        const box = el("market-notice");
        if (!message) {
            box.replaceChildren();
            return;
        }
        const notice = document.createElement("div");
        notice.className = "notice err card-pad";
        notice.setAttribute("role", "alert");
        notice.appendChild(window.ui.icon("triangle-alert"));
        const text = document.createElement("div");
        text.className = "notice-text";
        text.textContent = message;
        notice.appendChild(text);
        box.replaceChildren(notice);
    }

    /**
     * Show when the quotes were read from Yahoo. The server caches them for a few minutes, so
     * the oldest fetched_at of the list is shown rather than the time of the click.
     */
    function markUpdated() {
        const stamps = state.items.map((item) => item.quote?.fetched_at).filter((value) => typeof value === "number");
        if (!stamps.length) {
            el("market-updated").textContent = "";
            return;
        }
        const time = new Date(Math.min(...stamps) * 1000).toLocaleTimeString(window.i18n.locale, { hour: "2-digit", minute: "2-digit" });
        el("market-updated").textContent = window.t("Mis à jour à {time} · cours différés", { time });
    }

    /**
     * Words after a change: "aujourd'hui" on 1J (day change), "sur 1A" on a longer period.
     * @param {string} period
     * @returns {string}
     */
    function changeSuffix(period) {
        return period === "1J" ? window.t("aujourd'hui") : window.t("sur {period}", { period: PERIOD_NAMES[period] });
    }

    /**
     * Text read by a screen reader for one row: name, price and change, not the name alone.
     * @returns {string}
     */
    function rowLabel(item) {
        if (!item.quote) {
            return `${item.name}, ${item.error || window.t("cours indisponible")}`;
        }
        return `${item.name}, ${formatPrice(item.quote.price)}, ${formatPct(item.quote.change_pct)} ${changeSuffix(state.itemsPeriod)}`;
    }

    // ---- Watchlist ----

    /**
     * Draw a small price line in a canvas, green when the change shown next to it is up, red
     * when it is down (the day on 1J, the whole period otherwise: the server sends the matching one).
     * Plain canvas rather than Chart.js: one chart object per row would be heavy for a sparkline.
     */
    function drawSpark(canvas, values, up) {
        const ctx = canvas.getContext("2d");
        const ratio = window.devicePixelRatio || 1;
        const width = 64;
        const height = 26;
        canvas.width = width * ratio;
        canvas.height = height * ratio;
        canvas.style.width = `${width}px`;
        canvas.style.height = `${height}px`;
        ctx.scale(ratio, ratio);
        if (!values || values.length < 2) {
            return;
        }
        const min = Math.min(...values);
        const max = Math.max(...values);
        const span = max - min || 1;
        const theme = window.ui.chartTheme();
        ctx.strokeStyle = up ? theme.income : theme.expense;
        ctx.lineWidth = 1.5;
        ctx.lineJoin = "round";
        ctx.beginPath();
        values.forEach((value, index) => {
            const x = (index / (values.length - 1)) * (width - 2) + 1;
            const y = height - 2 - ((value - min) / span) * (height - 4);
            if (index === 0) {
                ctx.moveTo(x, y);
            } else {
                ctx.lineTo(x, y);
            }
        });
        ctx.stroke();
    }

    function subtitle(item) {
        return [item.symbol, item.exchange].filter(Boolean).join(" · ");
    }

    function renderList() {
        const list = el("market-list");
        el("market-empty").hidden = state.items.length > 0;
        list.replaceChildren(...state.items.map((item, index) => buildRow(item, index)));
    }

    function buildRow(item, index) {
        const row = document.createElement("li");
        row.className = "market-row" + (item.id === state.selectedId ? " selected" : "");
        row.tabIndex = 0;
        row.setAttribute("aria-label", rowLabel(item));

        const names = document.createElement("div");
        const name = document.createElement("div");
        name.className = "market-row-name";
        name.textContent = item.name;
        name.title = item.name;
        const sub = document.createElement("div");
        sub.className = "market-sub";
        sub.textContent = subtitle(item);
        names.append(name, sub);

        const spark = document.createElement("canvas");
        spark.setAttribute("aria-hidden", "true");

        const quote = document.createElement("div");
        quote.className = "market-row-quote";
        const price = document.createElement("div");
        const pill = document.createElement("span");
        if (item.quote) {
            const up = (item.quote.change_pct ?? 0) >= 0;
            price.textContent = formatPrice(item.quote.price);
            pill.className = `market-pill ${up ? "up" : "down"}`;
            pill.textContent = formatPct(item.quote.change_pct);
            pill.title = state.itemsPeriod === "1J" ? window.t("Variation du jour") : window.t("Variation sur {itemsPeriod}", { itemsPeriod: PERIOD_NAMES[state.itemsPeriod] });
        } else {
            price.textContent = "-";
            pill.className = "market-pill none";
            pill.textContent = "-";
            pill.title = item.error || OFFLINE_MESSAGE;
        }
        // Always sized, even without a quote: a bare canvas defaults to 300 x 150 and stretches the row.
        drawSpark(spark, item.quote?.spark, (item.quote?.change_pct ?? 0) >= 0);
        quote.append(price, pill);

        const tools = document.createElement("div");
        tools.className = "market-row-tools";
        const before = window.ui.iconButton("chevron-left", window.t("Déplacer avant"));
        before.disabled = index === 0;
        before.addEventListener("click", (event) => {
            event.stopPropagation();
            move(item, -1);
        });
        const after = window.ui.iconButton("chevron-right", window.t("Déplacer après"));
        after.disabled = index === state.items.length - 1;
        after.addEventListener("click", (event) => {
            event.stopPropagation();
            move(item, 1);
        });
        const remove = window.ui.iconButton("trash-2", window.t("Retirer {name}", { name: item.name }), "danger");
        remove.addEventListener("click", (event) => {
            event.stopPropagation();
            removeItem(item);
        });
        tools.append(before, after, remove);

        row.append(names, spark, quote, tools);
        row.addEventListener("click", () => select(item.id));
        row.addEventListener("keydown", (event) => {
            if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                select(item.id);
            }
        });
        return row;
    }

    /**
     * Load the list and its quotes. A call while a load runs (a click on Actualiser, an add)
     * waits for it and runs once after it, rather than racing it; meanwhile the button is greyed
     * and the top says "Chargement des cours...": a slow Yahoo can take
     * several seconds. The offline banner shows only when every security failed for lack of
     * connection, not when they are all delisted symbols.
     */
    async function loadWatchlist() {
        if (state.loading) {
            state.reloadPending = true;
            return;
        }
        state.loading = true;
        const list = el("market-list");
        const refresh = el("market-refresh");
        list.setAttribute("aria-busy", "true");
        refresh.disabled = true;
        el("market-updated").textContent = window.t("Chargement des cours...");
        const period = state.listPeriod;
        try {
            state.items = await window.activity.track(window.api.listWatchlist({ period }), window.t("Lecture des cours en ligne..."));
            state.itemsPeriod = period;
            const offline = state.items.length && state.items.every((item) => !item.quote && item.error_kind !== "unknown");
            setNotice(offline ? OFFLINE_MESSAGE : null);
            markUpdated();
        } catch (error) {
            setNotice(window.t("Liste indisponible : {error}", { error: errorMessage(error) }));
            state.items = [];
            el("market-updated").textContent = "";
        } finally {
            list.removeAttribute("aria-busy");
            refresh.disabled = false;
            state.loading = false;
        }
        if (state.reloadPending) {
            state.reloadPending = false;
            await loadWatchlist();
            return;
        }
        if (!state.items.some((item) => item.id === state.selectedId)) {
            state.selectedId = state.items[0]?.id ?? null;
        }
        renderList();
        await loadChart();
    }

    function select(id) {
        if (id === state.selectedId) {
            return;
        }
        state.selectedId = id;
        renderList();
        loadChart();
    }

    async function move(item, delta) {
        const ids = state.items.map((entry) => entry.id);
        const from = ids.indexOf(item.id);
        const to = from + delta;
        if (to < 0 || to >= ids.length) {
            return;
        }
        [ids[from], ids[to]] = [ids[to], ids[from]];
        try {
            await window.api.reorderWatchlist(ids);
            const byId = new Map(state.items.map((entry) => [entry.id, entry]));
            state.items = ids.map((id) => byId.get(id));
            renderList();
        } catch (error) {
            window.showToast(errorMessage(error), true);
        }
    }

    async function removeItem(item) {
        const ok = await window.ui.confirm({
            title: window.t("Retirer la valeur"),
            message: window.t("Retirer {name} de la liste ?", { name: item.name }),
            confirmLabel: window.t("Retirer"),
            danger: true,
        });
        if (!ok) {
            return;
        }
        try {
            await window.api.removeWatchlistItem(item.id);
            window.showToast(window.t("{name} retiré de la liste", { name: item.name }));
            await loadWatchlist();
        } catch (error) {
            window.showToast(errorMessage(error), true);
        }
    }

    // ---- Search ----

    function hideSuggestions() {
        const box = el("market-suggestions");
        box.hidden = true;
        box.replaceChildren();
    }

    function showSuggestions(results) {
        const box = el("market-suggestions");
        if (!results.length) {
            const none = document.createElement("li");
            none.className = "market-sub";
            none.textContent = window.t("Aucune valeur trouvée.");
            box.replaceChildren(none);
            box.hidden = false;
            return;
        }
        box.replaceChildren(...results.slice(0, SEARCH_MAX_RESULTS).map((result) => {
            const option = document.createElement("li");
            option.setAttribute("role", "option");
            option.tabIndex = 0;
            const name = document.createElement("div");
            name.textContent = result.name;
            const sub = document.createElement("div");
            sub.className = "market-sub";
            sub.textContent = [result.symbol, result.exchange, result.quote_type].filter(Boolean).join(" · ");
            option.append(name, sub);
            option.addEventListener("mousedown", (event) => event.preventDefault());
            option.addEventListener("click", () => addItem(result));
            option.addEventListener("keydown", (event) => {
                if (event.key === "Enter") {
                    event.preventDefault();
                    addItem(result);
                } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                    event.preventDefault();
                    const next = event.key === "ArrowDown" ? option.nextElementSibling : option.previousElementSibling;
                    (next || (event.key === "ArrowUp" ? el("market-search") : null))?.focus();
                } else if (event.key === "Escape") {
                    el("market-search").focus();
                    hideSuggestions();
                }
            });
            return option;
        }));
        box.hidden = false;
    }

    async function runSearch(query) {
        const seq = ++state.searchSeq;
        try {
            const results = await window.api.searchMarket(query);
            if (seq === state.searchSeq) {
                showSuggestions(results);
            }
        } catch (error) {
            if (seq === state.searchSeq) {
                hideSuggestions();
                window.showToast(errorMessage(error), true);
            }
        }
    }

    function onSearchInput() {
        clearTimeout(state.searchTimer);
        const query = el("market-search").value.trim();
        if (query.length < SEARCH_MIN_CHARS) {
            state.searchSeq++;
            hideSuggestions();
            return;
        }
        state.searchTimer = setTimeout(() => runSearch(query), SEARCH_DELAY_MS);
    }

    async function addItem(result) {
        // A search still on its way must not reopen the suggestions once the security is added.
        clearTimeout(state.searchTimer);
        state.searchSeq++;
        hideSuggestions();
        try {
            const item = await window.api.addWatchlistItem({
                symbol: result.symbol,
                name: result.name,
                quote_type: result.quote_type ?? null,
                exchange: result.exchange ?? null,
            });
            el("market-search").value = "";
            state.selectedId = item.id;
            window.showToast(window.t("{name} ajouté à la liste", { name: item.name }));
            await loadWatchlist();
        } catch (error) {
            window.showToast(errorMessage(error), true);
        }
    }

    // ---- Detail chart ----

    /**
     * Fill a view-switch with one button per period, `current` pressed.
     * @param {HTMLElement} box
     * @param {string} current
     * @param {(period: string) => void} onPick called only for a period other than `current`
     */
    function fillPeriodSwitch(box, current, onPick) {
        box.replaceChildren(...PERIODS.map((period) => {
            const button = document.createElement("button");
            button.type = "button";
            button.textContent = PERIOD_NAMES[period];
            button.classList.toggle("active", period === current);
            button.setAttribute("aria-pressed", String(period === current));
            button.addEventListener("click", () => {
                if (period !== current) {
                    onPick(period);
                }
            });
            return button;
        }));
    }

    function renderPeriods() {
        fillPeriodSwitch(el("market-periods"), state.period, (period) => {
            state.period = period;
            savePeriod(PERIOD_KEY, period);
            renderPeriods();
            loadChart();
        });
    }

    /** Period switch of the small curves of the list; a click reloads the quotes for it. */
    function renderListPeriods() {
        fillPeriodSwitch(el("market-list-periods"), state.listPeriod, (period) => {
            state.listPeriod = period;
            savePeriod(LIST_PERIOD_KEY, period);
            renderListPeriods();
            loadWatchlist();
        });
    }

    function pointLabel(seconds) {
        const date = new Date(seconds * 1000);
        if (state.lastChart?.period === "1J" || state.lastChart?.period === "1S") {
            return date.toLocaleString(window.i18n.locale, { weekday: "short", hour: "2-digit", minute: "2-digit" });
        }
        return date.toLocaleDateString(window.i18n.locale, { day: "2-digit", month: "short", year: "numeric" });
    }

    /**
     * Change shown next to the price and used to color the curve. On 1J it is the day change
     * (from yesterday's close), the same figure as the list pill; on longer periods it runs
     * from the first point of the period.
     * @returns {number|null}
     */
    function shownChange(data) {
        const value = state.lastChart?.period === "1J" ? data?.change_pct : data?.period_change_pct;
        return typeof value === "number" && Number.isFinite(value) ? value : null;
    }

    function renderStats(data) {
        const stats = [
            [window.t("Ouverture"), formatPrice(data.open)],
            [window.t("Plus haut"), formatPrice(data.day_high)],
            [window.t("Plus bas"), formatPrice(data.day_low)],
            [window.t("Plus haut 1 an"), formatPrice(data.year_high)],
            [window.t("Plus bas 1 an"), formatPrice(data.year_low)],
            [window.t("Devise"), data.currency || "-"],
        ];
        el("market-stats").replaceChildren(...stats.map(([label, value]) => {
            const pair = document.createElement("div");
            const term = document.createElement("dt");
            term.textContent = label;
            const detail = document.createElement("dd");
            detail.textContent = value;
            pair.append(term, detail);
            return pair;
        }));
    }

    function drawChart() {
        const data = state.lastChart?.data;
        if (state.chart) {
            state.chart.destroy();
            state.chart = null;
        }
        const empty = !data || data.points.length < 2;
        el("market-chart-empty").hidden = !empty;
        el("market-chart").hidden = empty;
        if (empty) {
            return;
        }
        const theme = window.ui.chartTheme();
        const up = (shownChange(data) ?? 0) >= 0;
        const color = up ? theme.income : theme.expense;
        const options = window.ui.chartOptions(theme, { legend: false });
        options.scales.x.ticks.maxTicksLimit = 6;
        options.scales.y.position = "right";
        options.scales.y.ticks.callback = (value) => formatPrice(value);
        options.plugins.tooltip.usePointStyle = false;
        options.plugins.tooltip.displayColors = false;
        options.plugins.tooltip.callbacks = { label: (context) => formatPrice(context.parsed.y) };
        state.chart = new Chart(el("market-chart"), {
            type: "line",
            data: {
                labels: data.points.map((point) => pointLabel(point.t)),
                datasets: [{
                    data: data.points.map((point) => point.c),
                    borderColor: color,
                    backgroundColor: `color-mix(in srgb, ${color} 10%, transparent)`,
                    fill: true,
                    borderWidth: 2,
                    pointRadius: 0,
                    pointHoverRadius: 4,
                    tension: 0.2,
                }],
            },
            options,
        });
    }

    function renderDetail(item, data) {
        el("market-detail").hidden = false;
        el("market-detail-name").textContent = data?.name || item.name;
        el("market-detail-place").textContent = [item.symbol, data?.exchange || item.exchange, item.quote_type].filter(Boolean).join(" · ");
        el("market-price").textContent = data ? `${formatPrice(data.price)} ${data.currency || ""}`.trim() : "-";
        const change = el("market-change");
        const value = shownChange(data);
        if (value !== null) {
            change.className = `market-change ${value >= 0 ? "up" : "down"}`;
            change.textContent = `${formatPct(value)} ${changeSuffix(state.lastChart?.period)}`;
        } else {
            change.className = "market-change";
            change.textContent = "";
        }
        renderStats(data || {});
    }

    async function loadChart() {
        const item = state.items.find((entry) => entry.id === state.selectedId);
        if (!item) {
            el("market-detail").hidden = true;
            return;
        }
        const seq = ++state.chartSeq;
        const period = state.period;
        renderPeriods();
        // Drop the previous curve while the new period loads: it would read as the new one.
        state.lastChart = null;
        drawChart();
        el("market-chart-empty").textContent = window.t("Chargement...");
        try {
            const data = await window.api.getMarketChart(item.symbol, period);
            if (seq !== state.chartSeq) {
                return;
            }
            state.lastChart = { period, data };
            renderDetail(item, data);
            el("market-chart-empty").textContent = window.t("Pas de données sur cette période.");
        } catch (error) {
            if (seq !== state.chartSeq) {
                return;
            }
            state.lastChart = null;
            renderDetail(item, null);
            el("market-chart-empty").textContent = errorMessage(error);
        }
        drawChart();
    }

    // ---- Wiring ----

    function init() {
        if (!el("tab-bourse")) {
            return;
        }
        el("market-search").addEventListener("input", onSearchInput);
        el("market-search").addEventListener("keydown", (event) => {
            if (event.key === "Escape") {
                hideSuggestions();
            } else if (event.key === "ArrowDown") {
                event.preventDefault();
                el("market-suggestions").querySelector("li[role=option]")?.focus();
            }
        });
        // Hide the suggestions when focus leaves the whole search block, not the input alone:
        // ArrowDown moves focus onto a suggestion, and hiding then would drop it before Enter.
        el("market-search").closest(".market-search").addEventListener("focusout", (event) => {
            if (!event.currentTarget.contains(event.relatedTarget)) {
                hideSuggestions();
            }
        });
        el("market-refresh").addEventListener("click", loadWatchlist);
        renderListPeriods();
        document.addEventListener("theme:changed", () => {
            renderList();
            drawChart();
        });
        window.onTabShown("tab-bourse", () => loadWatchlist());
    }

    document.addEventListener("DOMContentLoaded", init);
})();

"""Abonnements tab (frontend/js/subscriptions.js) run in Node: what is drawn and what is sent."""

from tests.js_runner import run_scenario

SETUP = r"""
const item = (more) => ({ id: 1, key: "NETFLIX", name: "Netflix", renamed: false, kind: "subscription", status: "active", rhythm: "monthly", currency: "EUR",
    amount: 13.49, yearly: 161.88, monthly: 13.49, steady: true, count: 7, last_date: "2026-07-05", next_date: "2026-08-05", state: "ok",
    changes: [], evolution: null, accounts: ["Courant"], category: null, payments: [{ date: "2026-07-05", amount: 13.49, payee: "NETFLIX", transaction_ids: [70] }], note: null, ended_on: null, alerts: [], ...more });
const overview = (more) => ({ items: [], proposals: [], ended: [], dismissed: [], totals: [], kinds: ["subscription", "bill", "insurance", "loan", "other"], alerts: [], hidden: 0, ...more });
let answer = overview({});
const calls = [];
const record = (name) => async (...args) => { calls.push([name, ...args]); return answer; };
let shown = null;
const accounts = [{ id: 1, name: "Courant", person_id: 5, is_closed: false, tracked_separately: false }, { id: 2, name: "Commun", person_id: 6, is_closed: false, tracked_separately: true }];
const persons = [{ id: 5, name: "Alix" }, { id: 6, name: "Lou" }];
const preferences = {};
const page = makePage({
    onTabShown: (tab, handler) => { shown = handler; },
    api: { loadPreference(key, apply) { preferences[key] = apply; }, savePreference: (...args) => { calls.push(["save", ...args]); }, listSubscriptions: record("list"), listAccounts: async () => accounts, listPersons: async () => persons, decideSubscriptions: record("decide"), updateSubscription: record("update"), forgetSubscription: record("forget") },
});
page.load(`${JS}/ui.js`);
page.load(`${JS}/subscription-curves.js`);
page.load(`${JS}/subscriptions.js`);
page.start();
const open = async (data) => { answer = overview(data); shown(); await flush(); };
const body = () => page.byId("subscriptions-body");
const buttons = (node, text) => { const found = []; const walk = (n) => { if (n.tagName === "BUTTON" && n.textContent === text) found.push(n); (n.children ?? []).forEach(walk); }; walk(node); return found; };
const find = (node, test) => { const found = []; const walk = (n) => { if (test(n)) found.push(n); (n.children ?? []).forEach(walk); }; walk(node); return found; };
const card = (id) => find(body(), (node) => node.id === id)[0];
const names = (id) => find(card(id), (n) => (n.className ?? "").includes("subscription-name")).map((n) => n.textContent);
const heads = (id) => find(card(id), (n) => n.tagName === "TH").map((n) => n.textContent);
const tab = (list) => find(body(), (n) => n.attributes?.["data-list"] === list)[0];
const row = (name) => find(body(), (n) => n.tagName === "TR" && find(n, (m) => (m.className ?? "").includes("subscription-name") && m.textContent === name).length)[0];
/** Click a row, as a click anywhere but on a button of the row. */
const click = (name) => row(name).fire("click", { target: { closest: () => null } });
const panel = () => card("subscriptions-panel");
"""


def test_an_empty_tab_says_what_to_do():
    assert "Aucun paiement régulier trouvé" in run_scenario(SETUP + "await open({}); return body().textContent;")


def test_proposals_are_followed_or_dismissed():
    out = run_scenario(SETUP + r"""
    await open({ proposals: [item({ id: null }), item({ id: null, key: "EDF", name: "EDF", steady: false, kind: "bill" })] });
    const text = body().textContent;
    buttons(body(), "Écarter")[0].fire("click"); await flush();
    await open({ proposals: [item({ id: null }), item({ id: null, key: "EDF", name: "EDF" })] });
    buttons(body(), "Tout suivre")[0].fire("click"); await flush();
    return { text, sent: calls.filter((call) => call[0] === "decide"), toasts: page.toasts.map((toast) => toast.message) };
    """)
    assert "À trier 2" in out["text"] and "env. 13,49" in out["text"] and "/ mois" in out["text"]
    assert out["sent"][0][1] == [{"key": "NETFLIX", "amount": 13.49, "transaction_id": 70, "rhythm": "monthly", "kind": "subscription", "name": "Netflix", "status": "dismissed"}]
    assert [row["status"] for row in out["sent"][1][1]] == ["active", "active"]
    assert out["toasts"] == ["Netflix est écarté.", "2 paiements suivis."]


def test_alerts_have_no_amount_and_can_be_marked_as_seen():
    out = run_scenario(SETUP + r"""
    const alerts = [
        { subscription_id: 1, name: "Netflix", type: "increase", date: "2026-07-05", before: 11.99, after: 13.49 },
        { subscription_id: 2, name: "Sport", type: "missing", date: "2026-07-01" },
        { subscription_id: 3, name: "Canal", type: "after_end", date: "2026-07-02", amount: 25 }];
    await open({ items: [item()], alerts });
    buttons(body(), "Vu")[0].fire("click"); await flush();
    return { texts: alerts.map(page.window.subscriptionsUi.alertText), ended: buttons(body(), "Résilié").length, sent: calls.filter((call) => call[0] === "update") };
    """)
    assert out["texts"] == ["Netflix a augmenté : +13 % le 05/07/2026.", "Sport : paiement attendu le 01/07/2026, pas encore vu.",
                            "Canal est noté résilié, mais un paiement est passé le 02/07/2026."]
    assert out["sent"] == [["update", 1, {"seen": True}, {}]]


def test_a_failed_load_is_shown_with_a_retry():
    out = run_scenario(SETUP + r"""
    page.window.api.listSubscriptions = async () => { throw new Error("coupure"); };
    shown(); await flush();
    return body().textContent;
    """)
    assert "Impossible de charger les abonnements" in out and "coupure" in out and "essayer" in out


def test_a_click_on_a_row_shows_the_payment_in_the_panel():
    out = run_scenario(SETUP + r"""
    const more = Array.from({ length: 8 }, (_, index) => ({ date: `2026-0${8 - index}-05`, amount: 13.49, payee: `FILMS ${index}`, transaction_ids: [index + 1] }));
    await open({ items: [item({ name: "Films du soir", note: "compte de Lou", category: "Loisirs", accounts: ["Joint", "Courant"], payments: more }), item({ id: 2, name: "Eau" })],
        totals: [{ currency: "EUR", yearly: 323.76, monthly: 26.98, count: 2, by_kind: { subscription: 323.76 } }] });
    const total = panel().textContent;
    const cost = card("subscriptions-totals").textContent;
    click("Films du soir");
    const seen = panel().textContent;
    const lines = () => find(panel(), (n) => n.tagName === "TR").length - 1;
    const first = lines();
    buttons(panel(), "Voir les 8 paiements")[0].fire("click");
    const every = lines();
    const marked = [row("Films du soir").className, row("Eau").className, card("subscriptions-split").className];
    buttons(panel(), "Retour à la liste")[0].fire("click");
    return { total, cost, seen, first, every, marked, list: card("subscriptions-followed").textContent, back: panel().textContent, split: card("subscriptions-split").className };
    """)
    text = {key: value.replace("\u202f", " ").replace("\xa0", " ") for key, value in out.items() if isinstance(value, str)}
    assert text["cost"] == "26,98 €par mois en moyenne, soit 323,76 € par an pour 2 paiements"
    assert "Total suivi" in text["total"] and "323,76 € par an" in text["total"] and text["back"] == text["total"]
    for part in ("Films du soir", "compte de Lou", "13,49 € / mois", "soit 161,88 € par an", "Loisirs", "Joint, Courant", "8, depuis le 05/01/2026", "05/08/2026", "Résilié...", "Ne plus suivre"):
        assert part in text["seen"], part
    assert (out["first"], out["every"]) == (6, 8)
    assert out["marked"] == ["subscription-row on", "subscription-row", "subscription-split picked"] and out["split"] == "subscription-split"
    assert "compte de Lou" in out["list"] and "Joint" not in out["list"], "the account is in the panel, unless its column is asked for"


def test_the_list_tells_an_increase_and_a_late_payment():
    out = run_scenario(SETUP + r"""
    const recent = new Date(Date.now() - 30 * 86400000).toISOString().slice(0, 10);
    await open({ items: [item({ name: "Monte", changes: [{ date: recent, before: 10, after: 12 }] }), item({ id: 2, name: "Ancien", changes: [{ date: "2020-01-05", before: 10, after: 15 }] }),
        item({ id: 3, name: "Retard", state: "late", near: 0 }), item({ id: 4, name: "Baisse", evolution: -4 })] });
    const list = ["Monte", "Ancien", "Retard", "Baisse"].map((name) => row(name).textContent);
    click("Ancien");
    return { list, panel: panel().textContent };
    """)
    assert "+20" in out["list"][0] and not any("%" in text for text in out["list"][1:]), "only recent increases"
    assert "En retard05/08/2026" in out["list"][2] and "En retard" not in out["list"][0]
    assert "+50" in out["panel"], "the panel tells any change"


def test_one_list_at_a_time_and_the_next_payment_takes_the_place():
    out = run_scenario(SETUP + r"""
    const found = (key) => item({ id: null, key, name: key, status: "proposed", payments: [{ date: "2026-07-05", amount: 13.49, payee: key, transaction_ids: [key.length] }] });
    const data = { items: [item()], proposals: [found("A"), found("BB"), found("CCC")], dismissed: [item({ id: 9, name: "Vieux", status: "dismissed" })] };
    await open(data);
    const tabs = find(body(), (n) => n.attributes?.["data-list"]).map((n) => n.textContent);
    const first = names("subscriptions-followed");
    tab("proposals").fire("click");
    const second = [names("subscriptions-proposals"), card("subscriptions-followed") === undefined, buttons(body(), "Comparer").length];
    click("A");
    answer = overview({ ...data, proposals: data.proposals.slice(1) });
    buttons(panel(), "Suivre")[0].fire("click"); await flush();
    const next = find(panel(), (n) => n.tagName === "H2")[0].textContent;
    answer = overview({ ...data, proposals: [] });
    buttons(body(), "Tout suivre")[0].fire("click"); await flush();
    const emptied = names("subscriptions-followed");
    tab("dismissed").fire("click"); click("Vieux");
    return { tabs, first, second, next, emptied, back: buttons(panel(), "Suivre de nouveau").length, end: buttons(panel(), "Résilié...").length };
    """)
    assert out["tabs"] == ["Suivis 1", "À trier 3", "Écartés 1"], "no tab for an empty list"
    assert out["first"] == out["emptied"] == ["Netflix"] and out["second"] == [["A", "BB", "CCC"], True, 0]
    assert out["next"] == "BB" and (out["back"], out["end"]) == (1, 0)


def test_the_first_payment_followed_does_not_leave_the_list_to_sort():
    out = run_scenario(SETUP + r"""
    const found = (key) => item({ id: null, key, name: key, status: "proposed", payments: [{ date: "2026-07-05", amount: 13.49, payee: key, transaction_ids: [key.length] }] });
    await open({ proposals: [found("A"), found("BB")] });
    answer = overview({ items: [item()], proposals: [found("BB")] });
    buttons(body(), "Suivre")[0].fire("click"); await flush();
    const left = names("subscriptions-proposals");
    answer = overview({ items: [item()] });
    buttons(body(), "Suivre")[0].fire("click"); await flush();
    return { left, end: names("subscriptions-followed") };
    """)
    assert out == {"left": ["BB"], "end": ["Netflix"]}


def test_the_kind_is_chosen_in_the_panel():
    out = run_scenario(SETUP + r"""
    const kindOf = () => find(panel(), (n) => n.tagName === "SELECT" && n.attributes["aria-label"].startsWith("Type de"))[0];
    await open({ items: [item()], proposals: [item({ id: null, key: "EDF", name: "EDF", status: "proposed" })] });
    tab("proposals").fire("click"); click("EDF");
    const choices = kindOf().children.map((node) => node.textContent);
    kindOf().value = "loan"; kindOf().fire("change"); await flush();
    const kept = kindOf().value;
    buttons(panel(), "Suivre")[0].fire("click"); await flush();
    tab("followed").fire("click"); click("Netflix");
    kindOf().value = "loan"; kindOf().fire("change"); await flush();
    return { choices, kept, sent: calls.filter((call) => call[0] !== "list") };
    """)
    assert out["choices"] == ["Abonnement", "Facture", "Assurance", "Prêt", "Autre", "Nouveau type..."]
    assert out["kept"] == "loan"
    assert out["sent"][0][1][0]["kind"] == "loan", "the kind given to a proposal goes with the decision"
    assert out["sent"][1] == ["update", 1, {"kind": "loan"}, {}]


def test_a_payment_that_seems_late_opens_the_window_that_attaches():
    out = run_scenario(SETUP + r"""
    const operation = (more) => ({ transaction_id: 7, date: "2026-07-05", amount: 13.49, currency: "EUR", payee: "GROUPE FILMS", account: "Courant", taken_by: null, ...more });
    const links = { names: [{ id: null, key: "NETFLIX" }, { id: 4, key: "FILMS SA" }], operations: [operation({ transaction_id: 5, payee: "NETFLIX" })], detached: [operation({ transaction_id: 6 })], candidates: [operation({ taken_by: "Sport" })] };
    const api = page.window.api;
    api.getSubscriptionLinks = async (...args) => { calls.push(["links", ...args]); return links; };
    api.linkSubscription = record("link");
    api.forgetSubscriptionName = record("forgetName");
    await open({ items: [item({ state: "late", near: 1 })] });
    click("Netflix");
    buttons(panel(), "1 opération proche")[0].fire("click"); await flush();
    const dialog = page.byId("subscription-dialog");
    const text = dialog.textContent;
    for (const label of ["Rattacher", "Détacher", "Remettre"]) { buttons(dialog, label)[0].fire("click"); await flush(); await flush(); }
    return { text, sent: calls.filter((call) => call[0] === "link"), toasts: page.toasts.map((toast) => toast.message) };
    """)
    assert "Déjà dans Sport" in out["text"] and "FILMS SA" in out["text"] and "Opérations détachées (1)" in out["text"]
    assert out["sent"] == [["link", 1, [7], True, {}], ["link", 1, [5], False, {}], ["link", 1, [6], True, {}]]
    assert out["toasts"] == ["Opération rattachée.", "Opération détachée.", "Opération rattachée."]


VIEW = SETUP + r"""
const three = [
    item({ id: 1, name: "Bravo", kind: "bill", yearly: 300, category: "Maison > Eau" }),
    item({ id: 2, name: "alpha", kind: "loan", yearly: 200, category: null }),
    item({ id: 3, name: "Charlie", kind: "insurance", yearly: 100, category: "Assurances" })];
"""


def test_a_click_on_a_header_sorts_and_is_remembered():
    out = run_scenario(VIEW + r"""
    await open({ items: three });
    const at = [names("subscriptions-followed")];
    for (const label of ["Type", "Catégorie"]) { const box = find(body(), (n) => n.tagName === "LABEL" && n.textContent === label)[0].children[0]; box.checked = true; box.fire("change"); }
    for (const label of ["Nom", "Nom", "Type", "Catégorie", "Catégorie", "Par an"]) { buttons(card("subscriptions-followed"), label)[0].fire("click"); at.push(names("subscriptions-followed")); }
    await open({ items: three });
    return { at, after: names("subscriptions-followed"), saved: JSON.parse(calls.filter((call) => call[1] === "ui.subscriptions_list").pop()[2]).followed };
    """)
    assert out["at"] == [["Bravo", "alpha", "Charlie"], ["alpha", "Bravo", "Charlie"], ["Charlie", "Bravo", "alpha"], ["Charlie", "Bravo", "alpha"],
                         ["Charlie", "Bravo", "alpha"], ["Bravo", "Charlie", "alpha"], ["Bravo", "alpha", "Charlie"]], "an empty category stays last both ways"
    assert out["after"] == ["Bravo", "alpha", "Charlie"] and (out["saved"]["by"], out["saved"]["order"]) == ("yearly", "desc")


def test_columns_are_chosen_and_an_unknown_saved_view_is_ignored():
    out = run_scenario(VIEW + r"""
    await open({ items: three, proposals: [item({ id: null })] });
    const first = heads("subscriptions-followed");
    const box = (label) => find(body(), (n) => n.tagName === "LABEL" && n.textContent === label)[0].children[0];
    box("Nombre de paiements").checked = false; box("Nombre de paiements").fire("change");
    box("Note").checked = true; box("Note").fire("change");
    const chosen = heads("subscriptions-followed");
    preferences["ui.subscriptions_list"](JSON.stringify({ dense: false, followed: { columns: ["price", "nope"], by: "nope", order: "asc" }, proposals: { columns: "x" } }));
    const read = heads("subscriptions-followed");
    tab("proposals").fire("click");
    const other = heads("subscriptions-proposals");
    tab("followed").fire("click");
    preferences["ui.subscriptions_list"]("{broken");
    return { first, chosen, other, read, broken: heads("subscriptions-followed") };
    """)
    default = ["Nom", "Nb", "Prix", "Par an", "Prochain"]
    assert out["first"] == default and out["broken"] == default
    assert out["chosen"] == ["Nom", *default[2:], "Note"]
    assert out["other"] == ["Nom", "Nb", "Prix", "Par an", ""] and out["read"] == ["Nom", "Prix"]


def test_the_payments_are_counted_and_sorted():
    out = run_scenario(VIEW + r"""
    const times = (count) => Array.from({ length: count }, (_, index) => ({ date: `2026-0${9 - index}-05`, amount: 5, payee: "X", transaction_ids: [index + 1] }));
    await open({ items: [item({ id: 1, name: "Bravo", payments: times(2) }), item({ id: 2, name: "Alpha", payments: times(8) }), item({ id: 3, name: "Vide", payments: [], state: "unknown" })] });
    buttons(card("subscriptions-followed"), "Nb")[0].fire("click");
    const order = names("subscriptions-followed");
    const cells = find(card("subscriptions-followed"), (n) => n.className === "num").map((n) => n.textContent);
    return { order, cells };
    """)
    assert out["order"] == ["Alpha", "Bravo", "Vide"] and out["cells"] == ["8", "2", "0"]


def test_all_proposals_are_dismissed_after_a_question():
    out = run_scenario(VIEW + r"""
    let answerIs = false;
    page.window.ui.confirm = async (options) => { calls.push(["confirm", options.title]); return answerIs; };
    const proposals = [item({ id: null }), item({ id: null, key: "EDF", name: "EDF" })];
    await open({ proposals });
    buttons(body(), "Tout écarter")[0].fire("click"); await flush();
    const refused = calls.filter((call) => call[0] === "decide").length;
    answerIs = true;
    buttons(body(), "Tout écarter")[0].fire("click"); await flush(); await flush();
    return { refused, sent: calls.filter((call) => call[0] === "decide")[0][1].map((row) => [row.name, row.status]), asked: calls.find((call) => call[0] === "confirm")[1], toasts: page.toasts.map((toast) => toast.message) };
    """)
    assert out["refused"] == 0 and out["asked"] == "Écarter les 2 paiements trouvés ?"
    assert out["sent"] == [["Netflix", "dismissed"], ["EDF", "dismissed"]] and out["toasts"] == ["2 paiements écartés."]


def test_accounts_are_filtered_and_remembered():
    out = run_scenario(VIEW + r"""
    await open({ items: three, hidden: 2 });
    const bar = page.byId("subscriptions-filters");
    const line = (label) => find(bar, (n) => n.tagName === "LABEL" && n.textContent === label)[0];
    const tick = async (label, value) => { const box = line(label).children[0]; box.checked = value; box.fire("change"); await flush(); };
    const tracked = find(bar, (n) => n.tagName === "SELECT")[0];
    await tick("Courant", true);
    const locked = tracked.disabled;
    await tick("Lou", true);
    const seen = [line("Courant").hidden, line("Commun").hidden];
    buttons(body(), "Voir tous les comptes")[0].fire("click"); await flush();
    const note = find(body(), (n) => (n.className ?? "").includes("subscription-hidden"))[0].textContent;
    const all = tracked.value;
    buttons(bar, "Tout effacer")[0].fire("click"); await flush();
    preferences["ui.subscriptions_filter"]('{"accounts": [1, "x"], "persons": 3, "tracked": "nope"}'); await flush();
    preferences["ui.subscriptions_filter"]("{broken"); await flush();
    return { asked: calls.filter((call) => call[0] === "list").map((call) => call[1]), saved: calls.filter((call) => call[1] === "ui.subscriptions_filter").map((call) => JSON.parse(call[2])), locked, seen, note, all };
    """)
    assert out["asked"] == [{}, {"account_ids": [1]}, {"person_ids": [6]}, {"tracked": "with"}, {}, {"account_ids": [1]}, {}]
    assert out["saved"][1] == {"accounts": [], "persons": [6], "tracked": "without"} and out["locked"] is True
    assert out["seen"] == [True, False] and out["all"] == "with"
    assert out["note"] == "2 paiements suivis sont sur d'autres comptes. Voir tous les comptes"


def test_a_filter_read_while_the_list_is_loading_is_applied():
    """Opening the page on this tab asks for the list and for the saved filter at the same time."""
    out = run_scenario(SETUP + r"""
    const waiting = [];
    page.window.api.listSubscriptions = (choice) => new Promise((resolve) => { waiting.push({ choice, resolve }); });
    shown();
    preferences["ui.subscriptions_filter"]('{"tracked": "with"}');
    const asked = waiting.map((request) => request.choice);
    waiting.at(-1).resolve(overview({ items: [item(), item({ id: 2, name: "Tenue", accounts: ["Commun"] })] })); await flush();
    waiting[0].resolve(overview({ items: [item()], hidden: 1 })); await flush();  // the late answer without the filter
    const tracked = page.byId("subscriptions-filters").children.flatMap((node) => node.children ?? []).find((node) => node.tagName === "SELECT");
    return { asked, tracked: tracked.value, text: body().textContent };
    """)
    assert out["asked"] == [{}, {"tracked": "with"}] and out["tracked"] == "with"
    assert "Tenue" in out["text"] and "autre compte" not in out["text"]


def test_a_list_that_comes_back_with_the_filter_is_shown():
    """Without the accounts tracked separately, nothing is followed: only the proposals show, until the filter is read."""
    out = run_scenario(SETUP + r"""
    const found = item({ id: null, key: "EDF", name: "EDF", status: "proposed" });
    await open({ proposals: [found], hidden: 1 });
    const before = [names("subscriptions-proposals"), card("subscriptions-followed") === undefined];
    answer = overview({ items: [item()], proposals: [found] });
    preferences["ui.subscriptions_filter"]('{"tracked": "with"}'); await flush();
    const read = names("subscriptions-followed");
    tab("proposals").fire("click");
    await open({ items: [item()], proposals: [found], hidden: 1 });
    const kept = card("subscriptions-proposals") !== undefined;
    buttons(body(), "Voir tous les comptes")[0].fire("click"); await flush();
    return { before, read, kept, all: card("subscriptions-followed") !== undefined };
    """)
    assert out == {"before": [["EDF"], True], "read": ["Netflix"], "kept": True, "all": True}


def test_a_filter_read_before_the_tab_is_opened_asks_for_the_list_once():
    out = run_scenario(SETUP + r"""
    preferences["ui.subscriptions_filter"]('{"tracked": "with"}'); await flush();
    const before = calls.length;
    await open({ items: [item()] });
    return { before, asked: calls.filter((call) => call[0] === "list").map((call) => call[1]) };
    """)
    assert out == {"before": 0, "asked": [{"tracked": "with"}]}


CURVES = VIEW + r"""
const { curvesOf, readView, dayOf } = page.window.subscriptionCurves;
/** A payment whose operations are [date, amount], given the oldest first. */
const paid = (rows, more) => item({ payments: rows.map(([date, amount], index) => ({ date, amount, payee: "X", transaction_ids: [index + 1] })).reverse(), ...more });
const every = (step, count, first, amount) => Array.from({ length: count }, (_, index) => [`${dayOf(first + index * step).slice(0, 8)}05`, amount]);
const JANUARY = 2026 * 12;
const read = (data, { ticked = [], ...view }, today = "2026-06-15") => {
    const { months, ...rest } = curvesOf({ items: [], ended: [], totals: [], ...data }, { ...readView("{}"), period: "12", ...view }, [...(data.items ?? []), ...(data.ended ?? [])].filter((one) => ticked.includes(one.id)).map((one, color) => [one, color]), today);
    return { ...rest, months: [months[0], months.at(-1)].map((month) => month === undefined ? null : dayOf(month)), count: months.length, values: rest.curves.map((curve) => curve.values.slice(-6)) };
};
"""


def test_a_curve_is_the_price_in_force_brought_back_to_a_month():
    out = run_scenario(CURVES + r"""
    const yearly = paid([["2025-02-10", 60], ["2026-02-10", 72]], { id: 1, rhythm: "yearly" });
    const skipped = paid([["2026-01-05", 10], ["2026-02-05", 10], ["2026-05-05", 12]], { id: 2 });
    const bill = paid([["2026-01-05", 80], ["2026-02-05", 90], ["2026-05-05", 70]], { id: 3, steady: false });
    const stopped = paid([["2026-01-05", 8], ["2026-02-05", 8]], { id: 4, state: "stopped" });
    const quarter = paid([["2025-11-05", 30], ["2026-02-05", 30]], { id: 5, rhythm: "quarterly", state: "ended" });
    const items = [yearly, skipped, bill, stopped, quarter];
    const ticked = { ticked: [1, 2, 3, 4, 5] };
    return { cost: read({ items }, ticked), paid: read({ items }, { ...ticked, mode: "paid" }).values.slice(0, 1), start: curvesOf({ items, ended: [], totals: [] }, readView("{}"), [[yearly, 0]], "2026-06-15").curves[0].values.slice(0, 20) };
    """)
    assert out["cost"]["values"] == [
        [5, 6, 6, 6, 6, 6], [10, 10, 10, 10, 12, 12], [80, 90, None, None, 70, 70], [8, 8, None, None, None, None], [10, 10, 10, 10, None, None]]
    assert out["paid"] == [[60, 72, 72, 72, 72, 72]]
    assert out["start"] == [None] * 19 + [5], "nothing before the first payment"
    assert (out["cost"]["months"], out["cost"]["count"], out["cost"]["total"]) == (["2025-07-01", "2026-06-01"], 12, False)


def test_the_total_keeps_cancelled_payments_and_never_adds_two_currencies():
    out = run_scenario(CURVES + r"""
    const data = {
        items: [paid(every(1, 6, JANUARY, 10), { id: 1 }), paid([["2026-03-05", 120]], { id: 2, rhythm: "yearly" }), paid(every(1, 6, JANUARY, 99), { id: 3, currency: "USD" })],
        ended: [paid(every(1, 3, JANUARY, 20), { id: 4, state: "ended", status: "ended" })],
        totals: [{ currency: "EUR" }, { currency: "USD" }],
    };
    return { cost: read(data, {}), paid: read(data, { mode: "paid" }), none: read({}, {}) };
    """)
    assert out["cost"]["values"] == [[30, 30, 40, 20, 20, 20]] and out["paid"]["values"] == [[30, 30, 150, 10, 10, 10]]
    assert out["cost"]["left"] == ["USD"] and out["cost"]["total"] and out["none"]["curves"] == []


def test_the_period_is_free_within_five_years():
    out = run_scenario(CURVES + r"""
    const items = [paid(every(1, 6, JANUARY, 10), { id: 1 })];
    const months = (view) => { const { months, count } = read({ items }, view); return [...months, count]; };
    return [months({ period: "60" }), months({ period: "custom", from: "2026-02-17", to: "2026-04-02" }), months({ period: "custom", from: "1990-01-01", to: "2050-01-01" }),
        months({ period: "custom", from: "2026-04-01", to: "2026-02-01" }), months({ period: "custom", from: "", to: "2026-02-01" })];
    """)
    assert out == [["2021-07-01", "2026-06-01", 60], ["2026-02-01", "2026-04-01", 3], ["2021-07-01", "2026-06-01", 60], [None, None, 0], [None, None, 0]]


DRAWN = CURVES + r"""
const drawn = [];
page.window.Chart = class { constructor(canvas, config) { drawn.push(config.data.datasets.map((set) => [set.label, set.borderColor + (set.borderDash.length ? " dashed" : "")])); } destroy() {} };
page.window.ui.chartTheme = () => ({ series: ["c0", "c1", "c2", "c3", "c4", "c5", "c6", "c7"] });
page.window.ui.chartOptions = (theme, { legend }) => ({ scales: { y: {} }, plugins: { legend: { labels: {} }, tooltip: { callbacks: {} } } });
const totals = [{ currency: "EUR", yearly: 1, monthly: 1, count: 1, by_kind: {} }];
const saved = () => JSON.parse(calls.filter((call) => call[1] === "ui.subscriptions_curves").pop()[2]);
const last = () => drawn.at(-1).map((set) => set[0]);
"""


def test_the_panel_draws_the_total_or_the_payment():
    out = run_scenario(DRAWN + r"""
    const twice = paid([["2026-05-05", 5], ["2026-06-05", 5]], {}).payments;
    await open({ items: [item({ payments: twice }), item({ id: 2, name: "Une fois" })], proposals: [item({ id: null, key: "EDF", name: "EDF", status: "proposed", payments: twice })], totals });
    const total = last();
    click("Netflix");
    const alone = last();
    const count = drawn.length;
    click("Une fois");
    const single = [drawn.length - count, card("subscriptions-curves") === undefined];
    tab("proposals").fire("click"); click("EDF");
    const found = last();
    buttons(panel(), "Dates")[0].fire("click");
    const dates = saved();
    const mode = find(panel(), (n) => n.tagName === "SELECT" && n.attributes["aria-label"] === "Montants de la courbe")[0];
    mode.value = "paid"; mode.fire("change");
    return { total, alone, single, found, dates, paid: saved().mode };
    """)
    assert (out["total"], out["alone"], out["found"], out["paid"]) == (["Total"], ["Netflix"], ["EDF"], "paid")
    assert out["single"] == [0, True], "one payment is not a curve"
    assert out["dates"]["period"] == "custom" and out["dates"]["from"] and out["dates"]["to"], "free dates start from those on the screen"


def test_payments_are_compared_and_remembered():
    out = run_scenario(DRAWN + r"""
    const many = Array.from({ length: 18 }, (_, index) => item({ id: index + 1, name: `P${index}.` }));
    const data = { items: many, totals };
    await open(data);
    const boxes = () => find(body(), (n) => n.className === "curves-box");
    const box = (name) => boxes().find((n) => n.attributes["aria-label"].includes(name));
    const none = boxes().length;
    const compare = () => buttons(body(), "Comparer")[0].fire("click");
    compare();
    const start = [boxes().length, last()];
    box("P0.").fire("change");
    click("P1.");  // the whole row ticks the box
    const two = [drawn.at(-1), box("P1.").checked];
    click("P0."); click("P2.");
    const reused = drawn.at(-1);
    for (let index = 3; index <= 16; index += 1) click(`P${index}.`);
    const full = [box("P17.").disabled, box("P2.").disabled, drawn.at(-1).length, drawn.at(-1)[8]];
    click("P17.");
    const refused = drawn.at(-1).length;
    await open(data);
    const kept = last().length;
    buttons(panel(), "Tout décocher")[0].fire("click");
    const total = [last(), saved().shown];
    preferences["ui.subscriptions_curves"]('{"period": "7", "shown": [2, "x", 99], "mode": "nope"}');
    const after = [last(), box("P1.").checked, box("P2.").checked];
    compare();
    return { none, start, two, reused, full, refused, kept, total, after, off: [boxes().length, last()] };
    """)
    assert out["none"] == 0 and out["start"] == [18, ["Total"]], "the boxes only show in comparison"
    assert out["two"] == [[["P0.", "c0"], ["P1.", "c1"]], True]
    assert out["reused"] == [["P2.", "c0"], ["P1.", "c1"]], "a payment keeps its colour"
    assert out["full"] == [True, False, 16, ["P9.", "c0 dashed"]] and out["refused"] == out["kept"] == 16
    assert out["total"] == [["Total"], []] and out["after"] == [["P1."], True, False] and out["off"] == [0, ["Total"]]

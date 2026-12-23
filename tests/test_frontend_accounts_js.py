"""Comptes page forms (frontend/js/accounts.js) run in Node."""

from tests.js_runner import run_scenario

# The forms are read through FormData: a stand-in that reads the fake form's fields.
SETUP = r"""
const calls = [];
const answer = deferred();
const record = (name) => (...args) => { calls.push([name, ...args]); return answer.promise; };
const page = makePage({
    FormData: class {
        constructor(form) { this.form = form; }
        get(name) { const field = this.form.elements[name]; return field.checked ? "on" : field.value; }
    },
    api: {
        createAccount: record("createAccount"), updateAccount: record("updateAccount"),
        createPerson: record("createPerson"), updatePerson: record("updatePerson"),
        listPersons: async () => [], listAccounts: async () => [], listAccountBalances: async () => [],
        listUncategorizedCounts: async () => [], listAccountFreshness: async () => [],
        loadPreference() {}, savePreference() {},
    },
});
page.load(`${JS}/ui.js`);
page.load(`${JS}/accounts.js`);
page.start();
await flush();
const account = page.byId("account-form");
const person = page.byId("person-form");
"""


def test_a_second_click_does_not_create_the_account_or_the_person_twice():
    """Over a slow link (server mode), two clicks on "Ajouter" made two accounts with the same name."""
    out = run_scenario(SETUP + r"""
    account.elements.name.value = "Livret";
    account.fire("submit"); account.fire("submit");
    person.elements.name.value = "Camille";
    person.fire("submit"); person.fire("submit");
    await flush();
    const sent = calls.map((call) => call[0]);
    answer.resolve({ id: 1 });
    await flush();
    // Once answered, the form works again.
    account.fire("submit");
    await flush();
    return { sent, then: calls.length };
    """)
    assert out == {"sent": ["createAccount", "createPerson"], "then": 3}


def test_editing_an_account_keeps_its_currency():
    """The form has no currency field: renaming a USD account (created through MCP) turned it into EUR."""
    out = run_scenario(SETUP + r"""
    page.window.startEditAccount({ id: 4, name: "Broker", type: "courant", currency: "USD",
        opening_balance: 10, opening_date: "2026-01-01" });
    account.fire("submit");
    await flush();
    return calls.map((call) => [call[0], call[2].currency]);
    """)
    assert out == [["updateAccount", "USD"]]


def test_a_group_never_adds_amounts_of_different_currencies():
    """A USD account (created by the Money import or MCP) was added to the euro total of its owner."""
    out = run_scenario(SETUP + r"""
    page.window.api.listAccounts = async () => [
        { id: 1, name: "Courant", type: "courant", currency: "EUR" },
        { id: 2, name: "Broker", type: "courant", currency: "USD" },
    ];
    page.window.api.listAccountBalances = async () => [
        { account_id: 1, balance: 100 }, { account_id: 2, balance: 50 },
    ];
    await page.window.renderComptesTab();
    await flush();
    const total = page.byId("comptes-list").descendants().find((node) => node.className === "list-group-total");
    return total.textContent.replace(/\s/g, " ");
    """)
    assert out == "100,00 € · 50,00 USD"

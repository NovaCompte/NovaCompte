"""Bank connection screen (frontend/js/bank-sync.js) run in Node (part of C-228)."""

from tests.js_runner import run_scenario

SETUP = r"""
const lists = {};
let status = { configured: true, application_id: "app", sessions: [] };
const page = makePage({
    activity: { track: (work) => work },
    api: {
        loadPreference() {},
        getBankSyncStatus: async () => status,
        listAccounts: async () => [{ id: 1, name: "Courant" }, { id: 9, name: "Ancien", is_closed: true }],
        listBanks: (country) => (lists[country] = deferred()).promise,
        deleteBankSyncConfig: async () => { status = { configured: false, sessions: [] }; },
    },
});
page.load(`${JS}/ui.js`);
page.load(`${JS}/bank-sync.js`);
page.window.ui.confirm = async () => true;
page.start();
await flush();
const banks = (name) => ({ banks: [{ name, country: "XX" }], redirect_urls: [] });
"""


def test_the_bank_list_is_the_one_of_the_last_country_chosen():
    """France answering after Belgium must not replace the Belgian list."""
    out = run_scenario(SETUP + r"""
    const country = page.byId("bank-sync-country");
    country.value = "FR"; country.fire("change");
    country.value = "BE"; country.fire("change");
    lists.BE.resolve(banks("Banque belge"));
    await flush();
    lists.FR.resolve(banks("Banque de France"));
    await flush();
    return page.byId("bank-sync-bank").options.map((option) => option.value);
    """)
    assert out == ["Banque belge"]


def test_an_account_linked_to_a_closed_account_is_not_shown_as_not_imported():
    """The link list only offered open accounts: a link to a closed one read "Ne pas importer"."""
    out = run_scenario(SETUP + r"""
    status = { configured: true, application_id: "app", sessions: [{ id: 3, bank_name: "B", country: "FR",
        state: "authorized", accounts: [{ link_id: 5, name: "CC", account_id: 9, account_name: "Ancien" }] }] };
    await page.showTab("tab-banques");
    const select = page.byId("bank-sync-detail").descendants().find((node) => node.tagName === "SELECT");
    return { value: select.value, options: select.options.map((option) => [option.value, option.textContent]) };
    """)
    assert out == {"value": "9", "options": [["", "Ne pas importer"], ["1", "Courant"], ["9", "Ancien (clos)"]]}


def test_tout_effacer_closes_the_open_connect_panel():
    """The panel stayed open, and came back when an application was declared again."""
    out = run_scenario(SETUP + r"""
    page.byId("bank-sync-connect-panel").hidden = false;
    page.byId("bank-sync-forget").click();
    await flush();
    return page.byId("bank-sync-connect-panel").hidden;
    """)
    assert out is True


def test_an_unreadable_account_list_does_not_call_a_linked_account_closed():
    """GET /accounts failing: the link still shows the account, without claiming it is closed."""
    out = run_scenario(SETUP + r"""
    page.window.api.listAccounts = async () => { throw new Error("indisponible"); };
    status = { configured: true, application_id: "app", sessions: [{ id: 3, bank_name: "B", country: "FR",
        state: "authorized", accounts: [{ link_id: 5, name: "CC", account_id: 1, account_name: "Courant" }] }] };
    await page.showTab("tab-banques");
    const select = page.byId("bank-sync-detail").descendants().find((node) => node.tagName === "SELECT");
    return select.options.map((option) => [option.value, option.textContent]);
    """)
    assert out == [["", "Ne pas importer"], ["1", "Courant"]]


LINKED = r"""
status = { configured: true, application_id: "app", sessions: [{ id: 3, bank_name: "B", country: "FR",
    state: "authorized", accounts: [
        { link_id: 5, name: "CC", account_id: 1, account_name: "Courant" },
        { link_id: 6, name: "Livret", account_id: 2, account_name: "Livret" }] }] };
"""


def test_a_zone_stays_busy_until_both_reads_are_over():
    out = run_scenario(SETUP + LINKED + r"""
    const reads = [];
    page.window.api.fetchBankLink = () => { const read = deferred(); reads.push(read); return read.promise; };
    await page.showTab("tab-import");
    const card = page.byId("bank-sync-import-card");
    const buttons = page.buttons(page.byId("bank-sync-import-tbody"), "Récupérer");
    buttons[0].click(); buttons[1].click();
    await flush();
    reads[0].reject(new Error("refus"));
    await flush();
    const during = card.getAttribute("aria-busy");
    reads[1].reject(new Error("refus"));
    await flush();
    return [during, card.getAttribute("aria-busy")];
    """)
    assert out == ["true", None]


def test_the_import_tab_does_not_read_the_accounts():
    out = run_scenario(SETUP + LINKED + r"""
    let read = 0;
    page.window.api.listAccounts = async () => { read += 1; return []; };
    await page.showTab("tab-import");
    const onImport = read;
    await page.showTab("tab-banques");
    return [onImport, read];
    """)
    assert out == [0, 1]


def test_an_unreadable_status_is_said_in_the_import_tab_and_the_block_shows_it_is_loading():
    out = run_scenario(SETUP + r"""
    const answer = deferred();
    page.window.api.getBankSyncStatus = () => answer.promise;
    await page.showTab("tab-import");
    const card = page.byId("bank-sync-import-card");
    const during = card.getAttribute("aria-busy");
    answer.reject(new Error("indisponible"));
    await flush();
    return [during, card.getAttribute("aria-busy"), card.hidden, page.byId("bank-sync-import-load").textContent];
    """)
    assert out[:3] == ["true", None, False]
    assert "indisponible" in out[3]


def test_a_key_file_and_a_pasted_key_together_are_refused():
    """The file won over the pasted text without a word."""
    out = run_scenario(SETUP + r"""
    let saved = 0;
    page.window.api.saveBankSyncConfig = async () => { saved += 1; };
    page.byId("bank-sync-app-id").value = "app";
    page.byId("bank-sync-key-file").files = [{ text: async () => "fichier" }];
    page.byId("bank-sync-key-text").value = "collée";
    page.byId("bank-sync-save").click();
    await flush();
    return [saved, page.byId("bank-sync-setup-message").textContent];
    """)
    assert out[0] == 0 and "l'un des deux" in out[1]


HIDING = r"""
const saved = [];
page.window.api.savePreference = (key, value) => saved.push([key, value]);
const bank = (id, linked) => ({ id, bank_name: `B${id}`, country: "FR", state: "authorized", accounts: [
    { link_id: id * 10 + 1, name: "Courant", account_id: linked ? id : null, account_name: linked ? `C${id}` : null },
    { link_id: id * 10 + 2, name: "Carte", account_type: "CARD", account_id: null },
    { link_id: id * 10 + 3, name: "Livret", account_id: null }] });
const banksAre = (...sessions) => { status = { configured: true, application_id: "app", sessions }; };
const detail = page.byId("bank-sync-detail");
const names = () => detail.descendants().filter((node) => node.tagName === "TBODY")
    .flatMap((tbody) => tbody.children.map((row) => row.children[0].children[0].textContent));
const toggle = () => detail.descendants().find((node) => node.className.includes("bank-sync-toggle-unlinked")) ?? null;
const label = () => { const button = toggle(); return button && !button.hidden ? button.textContent : null; };
"""


def test_the_unlinked_accounts_of_a_bank_are_hidden_and_shown_again():
    out = run_scenario(SETUP + HIDING + r"""
    banksAre(bank(3, true));
    await page.showTab("tab-banques");
    const before = [label(), names()];
    toggle().click();
    const hidden = [label(), names()];
    await page.showTab("tab-banques");
    const reloaded = [label(), names()];
    toggle().click();
    return { before, hidden, reloaded, after: [label(), names()], saved };
    """)
    every = ["Masquer les comptes non rattachés", ["Courant", "Carte", "Livret"]]
    linked_only = ["Afficher les comptes non rattachés (2)", ["Courant"]]
    assert out == {"before": every, "hidden": linked_only, "reloaded": linked_only, "after": every,
                   "saved": [["ui.banks_hide_unlinked", "[3]"], ["ui.banks_hide_unlinked", "[]"]]}


def test_a_bank_without_any_linked_account_shows_them_all():
    """Hiding them would leave nothing to link: no button, and a choice made earlier waits."""
    out = run_scenario(SETUP + HIDING + r"""
    banksAre(bank(3, true));
    await page.showTab("tab-banques");
    toggle().click();
    banksAre(bank(3, false));
    await page.showTab("tab-banques");
    return [label(), names()];
    """)
    assert out == [None, ["Courant", "Carte", "Livret"]]


def test_the_saved_choice_is_applied_to_its_bank_only():
    """Bank 3 was hidden on an earlier visit; bank 4, added since, shows all its accounts."""
    out = run_scenario((SETUP + HIDING).replace(
        "loadPreference() {},",
        'loadPreference(key, apply) { if (key === "ui.banks_hide_unlinked") apply("[3]"); },') + r"""
    const shown = [];
    for (const id of [3, 4]) {
        banksAre(bank(id, true));
        await page.showTab("tab-banques");
        shown.push(names());
    }
    return shown;
    """)
    assert out == [["Courant"], ["Courant", "Carte", "Livret"]]


def test_a_disconnected_bank_does_not_leave_its_choice_to_the_next_one():
    """The base can give a new bank the number of the one just disconnected."""
    out = run_scenario(SETUP + HIDING + r"""
    banksAre(bank(3, true));
    await page.showTab("tab-banques");
    toggle().click();
    banksAre();
    await page.showTab("tab-banques");
    banksAre(bank(3, true));
    await page.showTab("tab-banques");
    return { names: names(), saved: saved.at(-1) };
    """)
    assert out == {"names": ["Courant", "Carte", "Livret"], "saved": ["ui.banks_hide_unlinked", "[]"]}


def test_an_unreadable_saved_choice_is_ignored():
    out = run_scenario((SETUP + HIDING).replace(
        "loadPreference() {},", 'loadPreference(key, apply) { apply("{"); },') + r"""
    banksAre(bank(3, true));
    await page.showTab("tab-banques");
    return names();
    """)
    assert out == ["Courant", "Carte", "Livret"]

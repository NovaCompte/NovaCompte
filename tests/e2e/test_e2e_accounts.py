"""The Comptes page in a real browser: accounts (create, edit, close, star, delete) and persons.

The base is shared by the run: each test works on accounts and persons of its own and deletes
them, so the totals and lists other tests read stay the demo ones.
"""

import itertools

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import open_tab, toast

_numbers = itertools.count(1)


def accounts(server) -> dict[str, dict]:
    """Accounts of the server, by name."""
    return {row["name"]: row for row in server["client"].get("/accounts").json()}


def persons(server) -> dict[str, dict]:
    """Persons of the server, by name."""
    return {row["name"]: row for row in server["client"].get("/persons").json()}


@pytest.fixture
def prefix(server):
    """A name prefix of its own; accounts (with their operations) and persons starting with it are deleted."""
    value = f"E2E compte {next(_numbers)}-{id(server)}"
    yield value
    client = server["client"]
    for name, account in accounts(server).items():
        if name.startswith(value):
            for operation in client.get(f"/accounts/{account['id']}/transactions").json():
                client.delete(f"/transactions/{operation['id']}")
            client.delete(f"/accounts/{account['id']}")
    for name, person in persons(server).items():
        if name.startswith(value):
            client.delete(f"/persons/{person['id']}")


def new_account(server, name: str, **fields) -> dict:
    """Create an account through the API; return it."""
    response = server["client"].post("/accounts", json={
        "name": name, "type": "courant", "currency": "EUR", "opening_balance": 0.0,
        "opening_date": "2026-01-01", **fields,
    })
    assert response.status_code == 201, response.text
    return response.json()


def row(page, name: str):
    """The line of an account in the list."""
    return page.locator("#comptes-list li.account-row",
                        has=page.get_by_role("button", name=f"Modifier le compte {name}", exact=True))


def edit(page, name: str) -> None:
    """Open the account form on an account."""
    page.get_by_role("button", name=f"Modifier le compte {name}", exact=True).click()
    expect(page.locator("#account-form-name")).to_have_value(name)


def save(page) -> None:
    """Save the account form and wait for the answer."""
    page.click("#account-form-submit")
    expect(page.locator("#account-form-details")).not_to_have_attribute("open", "")


def test_editing_an_account_keeps_what_the_form_does_not_show(page, server, prefix):
    account = new_account(server, prefix, type="Tontine", availability="locked", notes="gardée",
                          sort_order=7, is_favorite=True)
    open_tab(page, "comptes")

    edit(page, prefix)
    # A type outside the list is offered as it is, not replaced.
    expect(page.locator("#account-form-type")).to_have_value(account["type"])
    page.fill("#account-form-institution", "Banque Exemple")
    save(page)

    held = accounts(server)[prefix]
    assert held == {**account, "institution": "Banque Exemple"}
    expect(row(page, prefix).locator(".account-institution")).to_have_text("Banque Exemple")

    # Cancelled: nothing changes, and the next "Ajouter un compte" starts empty.
    edit(page, prefix)
    page.fill("#account-form-name", f"{prefix} renommé")
    page.click("#account-form-cancel")
    assert accounts(server)[prefix] == held
    page.click('[data-open-panel="account-form-details"]')
    expect(page.locator("#account-form-name")).to_have_value("")
    expect(page.locator("#account-form-submit")).to_have_text("Ajouter")


def test_a_closed_account_leaves_the_list_until_asked_for(page, server, prefix):
    new_account(server, prefix)
    open_tab(page, "comptes")
    edit(page, prefix)
    page.check("#account-form-closed")
    save(page)

    expect(row(page, prefix)).to_have_count(0)
    assert accounts(server)[prefix]["is_closed"] is True
    page.check("#accounts-show-closed")
    expect(row(page, prefix).locator(".account-name-link").first).to_have_text(f"{prefix} (clos)")

    edit(page, prefix)
    page.uncheck("#account-form-closed")
    save(page)
    page.uncheck("#accounts-show-closed")
    expect(row(page, prefix)).to_have_count(1)
    assert accounts(server)[prefix]["is_closed"] is False


def test_a_starred_account_leads_its_group(page, server, prefix):
    person = server["client"].post("/persons", json={"name": prefix}).json()
    new_account(server, f"{prefix} A", person_id=person["id"])
    new_account(server, f"{prefix} B", person_id=person["id"])
    open_tab(page, "comptes")
    names = page.locator("#comptes-list section", has=page.locator("h2", has_text=prefix)).locator(
        "li.account-row > button.account-name-link")
    expect(names).to_have_text([f"{prefix} A", f"{prefix} B"])

    page.get_by_role("button", name=f"Mettre {prefix} B en favori").click()

    expect(names).to_have_text([f"{prefix} B", f"{prefix} A"])
    assert accounts(server)[f"{prefix} B"]["is_favorite"] is True
    page.get_by_role("button", name=f"Retirer {prefix} B des favoris").click()
    expect(names).to_have_text([f"{prefix} A", f"{prefix} B"])
    assert accounts(server)[f"{prefix} B"]["is_favorite"] is False


def test_deleting_an_account_is_refused_while_it_has_operations(page, server, prefix, allow_console_errors):
    used = new_account(server, f"{prefix} utilisé")
    new_account(server, f"{prefix} vide")
    server["client"].post("/transactions", json={
        "account_id": used["id"], "date": "2026-11-10", "amount": -5, "payee": prefix})
    open_tab(page, "comptes")

    page.get_by_role("button", name=f"Supprimer le compte {prefix} utilisé").click()
    page.click("#app-dialog-confirm")
    assert "ne peut pas être supprimé" in toast(page)
    expect(row(page, f"{prefix} utilisé")).to_have_count(1)
    assert f"{prefix} utilisé" in accounts(server)

    delete = page.get_by_role("button", name=f"Supprimer le compte {prefix} vide")
    delete.click()
    page.click("#app-dialog-cancel")
    assert f"{prefix} vide" in accounts(server)
    delete.click()
    page.click("#app-dialog-confirm")
    expect(row(page, f"{prefix} vide")).to_have_count(0)
    assert f"{prefix} vide" not in accounts(server)


def test_a_person_takes_and_releases_accounts(page, server, prefix):
    new_account(server, f"{prefix} A", notes="à garder")
    new_account(server, f"{prefix} B")
    name = f"{prefix} personne"
    open_tab(page, "comptes")
    box = lambda account: page.locator("#person-form-accounts label", has_text=f"{prefix} {account}").locator("input")

    page.click('[data-open-panel="person-form-details"]')
    page.fill("#person-form-name", name)
    box("A").check()
    box("B").check()
    page.click("#person-form-submit")
    expect(page.locator("#app-toast")).to_contain_text("2 compte(s)")
    person = persons(server)[name]
    assert accounts(server)[f"{prefix} A"]["person_id"] == person["id"]
    assert accounts(server)[f"{prefix} A"]["notes"] == "à garder"
    group = page.locator("#comptes-list section", has=page.locator("h2", has_text=name))
    expect(group.locator("li.account-row")).to_have_count(2)

    # Cancelled: the unticked box is forgotten.
    group.get_by_role("button", name=f"Modifier {name}").click()
    box("B").uncheck()
    page.click("#person-form-cancel")
    assert accounts(server)[f"{prefix} B"]["person_id"] == person["id"]

    group.get_by_role("button", name=f"Modifier {name}").click()
    expect(box("B")).to_be_checked()
    box("B").uncheck()
    page.click("#person-form-submit")
    expect(group.locator("li.account-row")).to_have_count(1)
    assert accounts(server)[f"{prefix} B"]["person_id"] is None
    assert accounts(server)[f"{prefix} A"]["person_id"] == person["id"]
    assert [each for each in persons(server) if each.startswith(prefix)] == [name]

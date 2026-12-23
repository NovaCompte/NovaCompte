"""The Credits tab in a real browser: create, change, recalibrate, bank table, checks, delete.

A loan writes a credit account, a schedule and interest operations, so each journey reads them
back from the server. Each test makes loans of its own, paid from an account of its own, and
deletes them: the two loans of the demo base are left alone (test_e2e_prelevements uses them).
"""

import itertools
from datetime import date, timedelta

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import open_tab, settled

_numbers = itertools.count(1)


def months_from_today(months: int) -> date:
    """The 5th of the month that is this many months after the current one (before when negative)."""
    today = date.today()
    index = today.year * 12 + today.month - 1 + months
    return date(index // 12, index % 12 + 1, 5)


def french(day: date) -> str:
    """A date as the screens show it."""
    return day.strftime("%d/%m/%Y")


@pytest.fixture
def own(server):
    """Make accounts and loans of the test; delete them, and every loan named E2EPRET, afterwards."""
    client = server["client"]
    accounts: list[int] = []

    class Own:
        def name(self, label: str) -> str:
            return f"E2EPRET {label} {next(_numbers)}"

        def account(self) -> dict:
            response = client.post("/accounts", json={"name": self.name("compte"), "type": "courant", "currency": "EUR",
                                                      "opening_balance": 50000, "opening_date": "2020-01-01"})
            assert response.status_code == 201, response.text
            accounts.append(response.json()["id"])
            return response.json()

        def loan(self, **fields) -> dict:
            body = {"name": self.name("pret"), "kind": "consommation", "principal": "1200", "nominal_rate": "0",
                    "first_due_date": months_from_today(1).isoformat(), "term_months": 12, **fields}
            response = client.post("/loans", json=body)
            assert response.status_code == 201, response.text
            return response.json()

        def find(self, name: str) -> dict | None:
            """The loan of this name as the server holds it, with its detail."""
            for row in client.get("/loans").json():
                if row["name"] == name:
                    return client.get(f"/loans/{row['loan_id']}").json()
            return None

        def credit_account(self, detail: dict) -> dict | None:
            return next((row for row in client.get("/accounts").json() if row["id"] == detail["loan"]["account_id"]), None)

    yield Own()
    for row in client.get("/loans").json():
        if row["name"].startswith("E2EPRET"):
            client.delete(f"/loans/{row['loan_id']}")
    for account_id in accounts:
        for row in client.get(f"/accounts/{account_id}/transactions").json():
            client.delete(f"/transactions/{row['id']}")
        client.delete(f"/accounts/{account_id}")


def open_loan(page, name: str) -> None:
    """Show the sheet of a loan from the list."""
    open_tab(page, "credits")
    page.locator("#tab-credits").get_by_role("button", name=name, exact=True).click()
    expect(page.locator("#credits-title")).to_have_text(name)


def action(page, label: str):
    """A button of the sheet or of the heading of the tab."""
    return page.locator("#tab-credits").get_by_role("button", name=label, exact=True)


def test_a_loan_is_created_from_the_form_with_the_computed_installment(page, own):
    payer, name = own.account(), own.name("cuisine")
    open_tab(page, "credits")
    action(page, "Nouveau crédit").click()
    dialog = page.locator("#credit-dialog")
    dialog.get_by_label("Nom", exact=True).fill(name)
    dialog.get_by_label("Établissement").fill("Banque E2E")
    dialog.get_by_label("Compte de prélèvement").select_option(label=payer["name"])
    dialog.get_by_label("Type", exact=True).select_option("vehicule")
    dialog.get_by_label("Capital emprunté").fill("1 200,00")
    dialog.get_by_label("Taux nominal annuel (%)").fill("0")
    dialog.get_by_label("Première échéance").fill(months_from_today(1).isoformat())
    dialog.get_by_label("Nombre d'échéances").fill("12")
    # 1200 over 12 months at 0 %: the field follows the computation until the user types in it.
    expect(dialog.get_by_label("Mensualité hors assurance")).to_have_value("100,00")
    dialog.get_by_label("Mensualité hors assurance").fill("101")
    expect(dialog).to_contain_text("Écart avec la mensualité saisie")
    dialog.get_by_label("Assurance par mois").fill("douze")
    dialog.get_by_role("button", name="Créer le crédit").click()
    expect(dialog.get_by_role("alert")).to_contain_text("Assurance : écrivez un nombre positif")
    assert own.find(name) is None

    dialog.get_by_label("Assurance par mois").fill("2,50")
    dialog.get_by_role("button", name="Créer le crédit").click()
    expect(dialog).to_be_hidden()
    expect(page.locator("#credits-title")).to_have_text(name)

    detail = own.find(name)
    loan = detail["loan"]
    assert (float(loan["principal"]), float(loan["installment"]), float(loan["insurance_monthly"]), float(loan["share"])) == (
        1200, 101, 2.5, 1)
    assert loan["paying_account_id"] == payer["id"] and loan["kind"] == "vehicule" and loan["term_months"] == 12
    account = own.credit_account(detail)
    assert account["type"] == "credit" and account["institution"] == "Banque E2E"
    expect(page.locator("#credits-body .credits-terms")).to_contain_text(payer["name"])


def test_cancelling_the_form_creates_nothing_and_an_edit_rebuilds_the_schedule(page, own):
    detail = own.loan(share="0.5", institution="Banque A")
    name, renamed = detail["status"]["name"], own.name("renomme")
    open_loan(page, name)
    action(page, "Modifier").click()
    dialog = page.locator("#credit-dialog")
    expect(dialog.get_by_label("Quotité (%)")).to_have_value("50")
    dialog.get_by_label("Nom", exact=True).fill(renamed)
    dialog.get_by_role("button", name="Annuler").click()
    expect(dialog).to_be_hidden()
    assert own.find(renamed) is None

    action(page, "Modifier").click()
    dialog.get_by_label("Nom", exact=True).fill(renamed)
    dialog.get_by_label("Nombre d'échéances").fill("24")
    expect(dialog.get_by_label("Mensualité hors assurance")).to_have_value("50,00")
    dialog.get_by_role("button", name="Enregistrer").click()
    expect(page.locator("#credits-title")).to_have_text(renamed)

    held = own.find(renamed)
    assert held["loan"]["term_months"] == 24 and float(held["loan"]["installment"]) == 50
    assert float(held["loan"]["share"]) == 0.5 and len(held["installments"]) == 24
    assert own.credit_account(held)["institution"] == "Banque A"


def test_the_bank_table_replaces_the_schedule_and_the_terms_are_then_locked(page, own):
    detail = own.loan(principal="900", term_months=3)
    name = detail["status"]["name"]
    days = [months_from_today(i) for i in (1, 2, 3)]
    table = "\n".join(["Date;Mensualité;Capital;Intérêts;Reste dû",
                       f"{french(days[0])};303,00;300,00;3,00;600,00",
                       f"{french(days[1])};302,00;300,00;2,00;300,00",
                       f"{french(days[2])};301,00;300,00;1,00;0,00"])
    open_loan(page, name)
    action(page, "Reprendre le tableau de la banque").click()
    dialog = page.locator("#credit-schedule-dialog")
    dialog.get_by_label("Tableau").fill("ceci n'est pas un tableau")
    dialog.get_by_role("button", name="Reprendre le tableau").click()
    expect(dialog.get_by_role("alert")).not_to_be_empty()
    expect(dialog).to_be_visible()
    assert own.find(name)["loan"]["schedule_source"] == "calcul"

    dialog.get_by_label("Tableau").fill(table)
    dialog.get_by_role("button", name="Reprendre le tableau").click()
    expect(page.locator("#app-toast")).to_contain_text("Tableau repris : 3 échéances")
    held = own.find(name)
    assert held["loan"]["schedule_source"] == "banque"
    assert [float(row["interest"]) for row in held["installments"]] == [3, 2, 1]
    expect(page.locator("#credits-body .credits-terms")).to_contain_text("repris de la banque")

    # The descriptive fields of such a loan can still change, with every term sent back as it is.
    renamed = own.name("banque")
    action(page, "Modifier").click()
    form = page.locator("#credit-dialog")
    expect(form.get_by_label("Capital emprunté")).to_be_disabled()
    form.get_by_label("Nom", exact=True).fill(renamed)
    form.get_by_role("button", name="Enregistrer").click()
    expect(page.locator("#credits-title")).to_have_text(renamed)
    after = own.find(renamed)
    assert after["installments"] == held["installments"]


def test_a_recalibration_takes_the_bank_figure_and_says_the_gap(page, own):
    detail = own.loan(first_due_date=months_from_today(-3).isoformat())
    name = detail["status"]["name"]
    open_loan(page, name)
    action(page, "Recaler").click()
    dialog = page.locator("#credit-recalibrate-dialog")
    day = date.today() - timedelta(days=1)
    dialog.get_by_label("Date du chiffre de la banque").fill(day.isoformat())
    dialog.get_by_label("Capital restant dû").fill("beaucoup")
    dialog.get_by_role("button", name="Recaler").click()
    expect(dialog.get_by_role("alert")).to_contain_text("Capital restant dû : écrivez un nombre positif")
    assert own.find(name)["loan"]["recalibrated_on"] is None

    expected = float(own.find(name)["status"]["remaining"]) - 200
    dialog.get_by_label("Capital restant dû").fill(f"{expected:.2f}".replace(".", ","))
    dialog.get_by_role("button", name="Recaler").click()
    expect(page.locator("#app-toast")).to_contain_text("écart de")
    held = own.find(name)
    assert held["loan"]["recalibrated_on"] == day.isoformat()
    assert float(held["loan"]["recalibrated_capital"]) == expected
    assert float(held["status"]["remaining"]) == expected
    expect(page.locator("#credits-body .credits-terms")).to_contain_text("Dernier recalage")


def test_a_wrong_debit_is_reported_and_can_be_unlinked(page, server, own):
    client = server["client"]
    payer = own.account()
    due = months_from_today(-2)
    detail = own.loan(paying_account_id=payer["id"], first_due_date=due.isoformat())
    loan_id, name = detail["loan"]["id"], detail["status"]["name"]
    debit = client.post("/transactions", json={"account_id": payer["id"], "date": due.isoformat(), "amount": -90,
                                               "payee": "E2EPRET PRLV"}).json()
    linked = client.post(f"/loans/{loan_id}/payments",
                         json={"links": [{"transaction_id": debit["id"], "installment_number": 1}]})
    assert linked.status_code == 200, linked.text

    def held() -> dict:
        rows = client.get(f"/accounts/{payer['id']}/transactions").json()
        return next(row for row in rows if row["id"] == debit["id"])

    assert held()["is_transfer"] is True
    open_loan(page, name)
    check = page.locator(".credits-checks li", has_text="au lieu de")
    expect(check).to_contain_text("Échéance 1")
    check.get_by_role("button", name="Délier").click()
    page.click("#app-dialog-cancel")
    assert held()["is_transfer"] is True
    check.get_by_role("button", name="Délier").click()
    page.click("#app-dialog-confirm")

    expect(page.locator("#app-toast")).to_contain_text("Prélèvement délié")
    expect(check).to_have_count(0)
    expect(page.locator(".credits-checks li", has_text="aucun prélèvement rattaché").first).to_be_visible()
    assert held()["is_transfer"] is False


def test_a_repaid_loan_offers_to_close_its_account(page, own):
    detail = own.loan(first_due_date=months_from_today(-5).isoformat(), term_months=3)
    name = detail["status"]["name"]
    open_loan(page, name)
    notice = page.locator("#credits-body .notice", has_text="Ce crédit est remboursé")
    notice.get_by_role("button", name="Clôturer le compte").click()

    expect(page.locator("#app-toast")).to_contain_text("Compte clôturé")
    expect(notice).to_have_count(0)
    expect(action(page, "Rechercher les prélèvements")).to_have_count(0)
    assert own.credit_account(own.find(name))["is_closed"] is True


def test_deleting_a_loan_removes_its_account_only_after_confirmation(page, own):
    detail = own.loan(first_due_date=months_from_today(-2).isoformat(), nominal_rate="6")
    name = detail["status"]["name"]
    open_loan(page, name)
    action(page, "Supprimer").click()
    page.click("#app-dialog-cancel")
    assert own.find(name) is not None

    action(page, "Supprimer").click()
    page.click("#app-dialog-confirm")
    expect(page.locator("#app-toast")).to_contain_text("Crédit supprimé")
    expect(page.locator("#credits-title")).to_have_text("Crédits")
    expect(action(page, name)).to_have_count(0)
    assert own.find(name) is None
    assert own.credit_account(detail) is None


def test_a_quick_second_click_reads_the_payments_once(page, own):
    """A double click searched twice: the second answer said "no other operation" under the list found."""
    loan = own.loan(first_due_date=months_from_today(-3).isoformat())
    open_loan(page, loan["status"]["name"])
    calls = []
    page.on("request", lambda request: calls.append(request.url))
    action(page, "Rechercher les prélèvements").dblclick()
    first = page.locator("#credit-payments-dialog fieldset").first
    expect(first).to_be_visible()
    first.get_by_role("button", name="Désigner une opération").evaluate("node => { node.click(); node.click(); }")
    expect(first.get_by_role("button", name="Désigner une opération")).to_have_count(0)
    settled(page)
    assert len([url for url in calls if "payment-review" in url]) == 1
    assert len([url for url in calls if "payment-search" in url]) == 1

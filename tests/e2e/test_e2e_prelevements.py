"""The "Rechercher les prélèvements" window of a loan in a real browser (I-254).

On the demo base, the mortgage is tracked midway from the first day of the base: a debit
added one month earlier, on the joint account, is found in the part before the start, and
validating it moves the start back by one installment.
"""
import os
from pathlib import Path

from tests.e2e.conftest import open_tab, toast

MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
          "novembre", "décembre")


def window_date(row):
    """The due date of an installment as the page shows it (05/05/2024)."""
    year, month, day = row["due_date"].split("-")
    return f"{day}/{month}/{year}"


def test_past_payment_found_and_start_moved_back(page, server):
    client = server["client"]
    loan = next(item for item in client.get("/loans").json() if item["name"].startswith("Prêt immobilier"))
    detail = client.get(f"/loans/{loan['loan_id']}").json()
    start = detail["loan"]["start_date"]
    previous = [row for row in detail["installments"] if row["due_date"] <= start][-1]
    joint = next(account for account in client.get("/accounts").json() if account["id"] == detail["loan"]["paying_account_id"]) \
        if detail["loan"]["paying_account_id"] else next(a for a in client.get("/accounts").json() if a["type"] != "credit")
    expected = -(float(previous["payment"]) + float(previous["insurance"]))
    created = client.post("/transactions", json={"account_id": joint["id"], "date": previous["due_date"],
                                                 "amount": round(expected, 2), "payee": "PRLV SEPA PRET IMMO BANQUE AZUR"})
    assert created.status_code in (200, 201), created.text

    open_tab(page, "credits")
    page.locator("#tab-credits").get_by_text("Prêt immobilier Banque Azur").first.click()
    page.get_by_role("button", name="Rechercher les prélèvements").click()
    dialog = page.locator("#credit-payments-dialog")
    dialog.get_by_text("Avant le début du suivi").wait_for()
    assert dialog.get_by_text("Depuis le début du suivi").is_visible()
    assert "Le suivi commencera à l'échéance" in dialog.inner_text()
    shots = os.environ.get("NEWMONEY_E2E_SHOTS")
    if shots:
        page.screenshot(path=str(Path(shots) / "prelevements.png"), full_page=True)
    dialog.get_by_role("button", name="Valider").click()
    assert "prélèvement rattaché" in toast(page)
    moved = client.get(f"/loans/{loan['loan_id']}").json()["loan"]["start_date"]
    assert moved < start


def test_lookalike_purchase_is_not_chosen_and_the_window_is_wide(page, server):
    """Purchases of about the amount, and a month without payment: the counts must tell the truth."""
    client = server["client"]
    loan = next(item for item in client.get("/loans").json() if item["name"].startswith("Prêt immobilier"))
    detail = client.get(f"/loans/{loan['loan_id']}").json()
    start = detail["loan"]["start_date"]
    rows = [row for row in detail["installments"] if row["due_date"] <= start][-9:]
    account = detail["loan"]["paying_account_id"] or next(a["id"] for a in client.get("/accounts").json() if a["type"] != "credit")

    def debit(row, payee, extra=0.0):
        amount = -(float(row["payment"]) + float(row["insurance"])) - extra
        answer = client.post("/transactions", json={"account_id": account, "date": row["due_date"],
                                                    "amount": round(amount, 2), "payee": payee})
        assert answer.status_code in (200, 201), answer.text

    for index, row in enumerate(rows):
        if index not in (0, 4):
            debit(row, "PRLV SEPA PRET IMMO BANQUE AZUR")
    debit(rows[0], "LEROY MERLIN CARTE 30904145 PAIE", 3.12)  # nothing else that month
    debit(rows[7], "LEROY MERLIN CARTE 30904145 PAIE", 3.12)  # beside the real payment

    open_tab(page, "credits")
    page.locator("#tab-credits").get_by_text("Prêt immobilier Banque Azur").first.click()
    page.get_by_role("button", name="Rechercher les prélèvements").click()
    dialog = page.locator("#credit-payments-dialog")
    month = lambda row: f"{MONTHS[int(row['due_date'][5:7]) - 1]} {row['due_date'][:4]}"
    dialog.get_by_text("7 échéances trouvées : 4 à rattacher, 3 en attente d'un mois manquant").click()
    assert "LEROY MERLIN" not in dialog.inner_text()
    assert dialog.get_by_text("1 échéance attend votre choix").is_visible()
    assert dialog.bounding_box()["width"] >= 1120
    shots = os.environ.get("NEWMONEY_E2E_SHOTS")
    if shots:
        page.screenshot(path=str(Path(shots) / "prelevements-large.png"))

    # The missing month is named at the top, before the found ones, and validating asks first.
    notice = dialog.locator(".credits-start")
    assert f"Il manque un mois : {month(rows[4])}" in notice.inner_text()
    assert "Les 3 échéances plus anciennes sont bien trouvées" in notice.inner_text()
    assert notice.bounding_box()["y"] < dialog.get_by_text("7 échéances trouvées").bounding_box()["y"]
    dialog.get_by_role("button", name="Valider").click()
    confirm = page.locator("#app-dialog")
    confirm.get_by_text("3 échéances resteront en attente").wait_for()
    confirm.get_by_role("button", name="Revenir").click()
    assert dialog.is_visible()
    assert client.get(f"/loans/{loan['loan_id']}").json()["loan"]["start_date"] == start

    notice.get_by_role("button", name="Relevé manquant").click()
    assert dialog.get_by_text("7 échéances trouvées, toutes à rattacher").is_visible()
    assert f"Le suivi commencera à l'échéance {rows[1]['number']}" in notice.inner_text()
    dialog.get_by_role("button", name="Valider").click()
    dialog.wait_for(state="hidden")
    after = client.get(f"/loans/{loan['loan_id']}").json()
    assert after["loan"]["start_date"] == rows[0]["due_date"]
    assert after["status"]["unfound"] == [rows[4]["number"]]

    # The sheet never calls it paid, and the window offers its payment once the statement is there.
    credits = page.locator("#tab-credits")
    credits.get_by_text("1 échéance a un relevé manquant").wait_for()
    assert "Relevé manquant" in credits.locator("tr", has_text=window_date(rows[4])).inner_text()
    if shots:
        page.screenshot(path=str(Path(shots) / "fiche.png"), full_page=True)
    debit(rows[4], "PRLV SEPA PRET IMMO BANQUE AZUR")
    page.get_by_role("button", name="Rechercher les prélèvements").click()
    dialog.get_by_text("1 échéance trouvée, à rattacher").wait_for()
    dialog.get_by_role("button", name="Valider").click()
    dialog.wait_for(state="hidden")
    assert client.get(f"/loans/{loan['loan_id']}").json()["status"]["unfound"] == []

"""Abonnements tab in a real browser, on the invented household of the demo base."""

from datetime import date, timedelta

import pytest

from tests.e2e.conftest import open_tab, settled


@pytest.fixture
def subscriptions(page, server):
    """The tab open, with no decision left by another test, before and after."""
    client = server["client"]

    def clean():
        data = client.get("/subscriptions").json()
        for item in (*data["items"], *data["ended"], *data["dismissed"]):
            client.delete(f"/subscriptions/{item['id']}")

    clean()
    open_tab(page, "abonnements")
    page.wait_for_selector("#subscriptions-proposals")
    yield page.locator("#tab-abonnements")
    clean()


def test_follow_dismiss_change_and_cancel(page, server, subscriptions):
    proposals = subscriptions.locator("#subscriptions-proposals")
    row = proposals.locator("tr", has_text="Streamflix")
    assert "13,49" in row.inner_text() and "161,88" in row.inner_text()
    assert subscriptions.locator("#subscriptions-totals").count() == 0

    row.get_by_role("button", name="Suivre").click()
    followed = subscriptions.locator("#subscriptions-followed")
    followed.locator("tr", has_text="Streamflix").wait_for()
    assert "161,88" in subscriptions.locator("#subscriptions-totals").inner_text()

    first = proposals.locator("tbody tr").first
    name = first.locator(".subscription-name").inner_text()
    first.get_by_role("button", name="Écarter").click()
    subscriptions.locator("#subscriptions-dismissed").wait_for()
    assert proposals.locator(".subscription-name", has_text=name).count() == 0

    followed.locator(".subscription-name", has_text="Streamflix").click()
    dialog = page.locator("#subscription-dialog")
    dialog.get_by_label("Nom", exact=True).fill("Films du soir")
    assert dialog.locator("canvas").is_visible() and dialog.locator("tbody tr").count() > 6
    dialog.get_by_role("button", name="Enregistrer").click()
    followed.locator("tr", has_text="Films du soir").wait_for()

    followed.locator(".subscription-name", has_text="Films du soir").click()
    dialog.get_by_role("button", name="Résilié...").click()
    dialog.get_by_label("Résilié le").wait_for()
    dialog.get_by_role("button", name="Enregistrer").click()
    subscriptions.locator("#subscriptions-ended").wait_for()
    assert followed.count() == 0


def test_a_proposal_is_renamed_while_it_is_followed(page, server, subscriptions):
    row = subscriptions.locator("#subscriptions-proposals tr", has_text="Streamflix")
    account = row.locator(".subscription-account").inner_text()
    assert account in [item["name"] for item in server["client"].get("/accounts").json()]
    row.get_by_role("button", name="Renommer").click()
    dialog = page.locator("#subscription-dialog")
    assert dialog.get_by_label("Nom", exact=True).evaluate("(node) => node === document.activeElement")
    page.keyboard.type("Films des enfants")  # the old name is selected: typing replaces it
    dialog.get_by_label("Note").fill("partagé avec Lou")
    dialog.get_by_role("button", name="Suivre").click()
    row = subscriptions.locator("#subscriptions-followed tr", has_text="Films des enfants")
    row.wait_for()
    text = row.inner_text()
    assert "partagé avec Lou" in text and account in text
    assert row.locator(".subscription-name").get_attribute("title").startswith("Libellé : ")
    row.get_by_role("button", name="Renommer").click()
    dialog.get_by_label("Nom", exact=True).fill("Films du soir")
    dialog.get_by_role("button", name="Enregistrer").click()
    subscriptions.locator("#subscriptions-followed tr", has_text="Films du soir").wait_for()


def test_a_kind_is_added_and_the_proposals_are_folded(page, server, subscriptions):
    proposals = subscriptions.locator("#subscriptions-proposals")
    row = proposals.locator("tr", has_text="Streamflix")
    row.get_by_label("Type de").select_option(label="Nouveau type...")
    dialog = page.locator("#subscription-dialog")
    dialog.get_by_label("Nom", exact=True).fill("Loisirs")
    dialog.get_by_role("button", name="Enregistrer").click()
    assert row.get_by_label("Type de").input_value() == "Loisirs"
    row.get_by_role("button", name="Suivre").click()
    followed = subscriptions.locator("#subscriptions-followed tr", has_text="Streamflix")
    followed.wait_for()
    assert followed.get_by_label("Type de").input_value() == "Loisirs"
    with page.expect_response(lambda answer: answer.request.method == "PATCH"):
        followed.get_by_label("Type de").select_option(label="Prêt")
    assert server["client"].get("/subscriptions").json()["items"][0]["kind"] == "loan"

    try:
        with page.expect_response(lambda answer: "subscriptions_proposals_open" in answer.url and answer.request.method == "PUT"):
            proposals.locator("> summary").click()
        page.reload()
        page.wait_for_selector("#app-main")
        open_tab(page, "abonnements")
        proposals.locator("> summary").wait_for()
        settled(page)
        assert not proposals.locator("table").is_visible()
    finally:
        server["client"].put("/settings/ui.subscriptions_proposals_open", json={"value": "true"})


def test_operations_are_attached_and_taken_out(page, server, subscriptions):
    client = server["client"]
    subscriptions.locator("#subscriptions-proposals tr", has_text="Streamflix").get_by_role("button", name="Suivre").click()
    row = subscriptions.locator("#subscriptions-followed tr", has_text="Streamflix")
    row.wait_for()
    item = client.get("/subscriptions").json()["items"][0]
    account = next(known["id"] for known in client.get("/accounts").json() if known["name"] == item["accounts"][0])
    created = client.post("/transactions", json={"account_id": account, "date": (date.fromisoformat(item["last_date"]) + timedelta(days=2)).isoformat(), "amount": -item["amount"], "payee": "E2E GROUPE SOLARIS"})
    created.raise_for_status()
    dialog = page.locator("#subscription-dialog")
    try:
        row.get_by_role("button", name="Rapprocher les opérations").click()
        dialog.get_by_label("Chercher une dépense").fill("solaris")
        found = dialog.locator("tr", has_text="E2E GROUPE SOLARIS")
        found.get_by_role("button", name="Rattacher").click()
        dialog.locator(".chip", has_text="GROUPE SOLARIS").wait_for()
        dialog.get_by_text(f"Opérations de ce paiement ({item['count'] + 1})").wait_for()
        found.get_by_role("button", name="Détacher").click()
        dialog.get_by_text("Opérations détachées (1)").wait_for()
        assert client.get("/subscriptions").json()["items"][0]["count"] == item["count"]
        dialog.get_by_role("button", name="Fermer").click()
        assert not dialog.is_visible()
    finally:
        client.delete(f"/transactions/{created.json()['id']}")


def test_sort_columns_and_density(page, server, subscriptions):
    proposals = subscriptions.locator("#subscriptions-proposals")
    names = proposals.locator(".subscription-name")
    try:
        with page.expect_response(lambda answer: "subscriptions_view" in answer.url and answer.request.method == "PUT"):
            proposals.get_by_role("button", name="Nom", exact=True).click()
        found = [text.casefold() for text in names.all_inner_texts()]
        assert found == sorted(found)
        proposals.locator("summary", has_text="Colonnes").click()
        height = proposals.locator("tbody tr").first.bounding_box()["height"]
        assert height < 32
        proposals.get_by_label("Lignes serrées").uncheck()
        assert proposals.locator("tbody tr").first.bounding_box()["height"] > height
        with page.expect_response(lambda answer: "subscriptions_view" in answer.url and answer.request.method == "PUT"):
            proposals.get_by_label("Catégorie", exact=True).uncheck()
        assert proposals.get_by_role("button", name="Catégorie", exact=True).count() == 0
        assert proposals.locator(".pivot-checks").is_visible(), "the menu stays open while columns are chosen"
        page.reload()
        page.wait_for_selector("#app-main")
        open_tab(page, "abonnements")
        names.first.wait_for()
        settled(page)
        assert [text.casefold() for text in names.all_inner_texts()] == found
        assert proposals.locator("th", has_text="Catégorie").count() == 0
    finally:
        server["client"].put("/settings/ui.subscriptions_view", json={"value": "{}"})


def test_payments_are_filtered_by_account_and_separate_ones_are_announced(page, server, subscriptions):
    client = server["client"]
    data = client.get("/subscriptions").json()
    name = data["proposals"][0]["accounts"][0]
    account = next(item for item in client.get("/accounts").json() if item["name"] == name)
    moved = next(item for item in data["proposals"] if item["accounts"] == [name])
    body = {key: moved[key] for key in ("key", "amount", "rhythm", "kind", "name")}
    client.post("/subscriptions", json={"decisions": [{**body, "status": "active"}]}).raise_for_status()
    client.put(f"/accounts/{account['id']}", json={**account, "tracked_separately": True}).raise_for_status()
    try:
        page.reload()
        page.wait_for_selector("#app-main")
        open_tab(page, "abonnements")
        subscriptions.get_by_text("1 paiement suivi est sur un autre compte.").wait_for()
        assert subscriptions.locator("#subscriptions-followed").count() == 0
        subscriptions.get_by_role("button", name="Voir tous les comptes").click()
        line = subscriptions.locator("#subscriptions-followed tr", has_text=moved["name"])
        line.first.wait_for()
        assert "À jour" in line.first.inner_text()
        # The choice is remembered, even when the page opens on this tab and the list without it answers last.
        late = []
        page.route("**/subscriptions", lambda route: late.append(route))
        page.reload()
        line.first.wait_for()
        assert late, "the first list was asked before the filter was known"
        for route in late:
            route.continue_()
        page.unroute("**/subscriptions")
        settled(page)
        assert line.first.is_visible() and not subscriptions.get_by_text("est sur un autre compte").count()
        bar = subscriptions.locator("#subscriptions-filters")
        assert bar.locator("#subscriptions-tracked").input_value() == "with"
        bar.locator("summary", has_text="Comptes").click()
        bar.get_by_label(name, exact=True).check()
        settled(page)
        assert bar.locator(".pivot-checks").first.is_visible(), "the list stays open while accounts are chosen"
        assert set(subscriptions.locator("#subscriptions-proposals .subscription-account").all_inner_texts()) <= {name}
        bar.get_by_role("button", name="Tout effacer").click()
        subscriptions.get_by_text("1 paiement suivi est sur un autre compte.").wait_for()
    finally:
        client.put(f"/accounts/{account['id']}", json=account).raise_for_status()
        client.put("/settings/ui.subscriptions_filter", json={"value": "{}"})


def test_every_proposal_is_dismissed_at_once(page, server, subscriptions):
    subscriptions.get_by_role("button", name="Tout écarter").click()
    page.locator("#app-dialog").get_by_role("button", name="Tout écarter").click()
    subscriptions.locator("#subscriptions-dismissed").wait_for()
    assert subscriptions.locator("#subscriptions-proposals").count() == 0


def test_a_payment_is_added_by_hand(page, server, subscriptions):
    client = server["client"]
    account = next(row for row in client.get("/accounts").json() if row["type"] == "courant" and not row["is_closed"])
    client.post("/transactions", json={"account_id": account["id"], "date": "2026-10-02", "amount": -14.4, "payee": "E2E NOM DE DOMAINE"}).raise_for_status()
    page.click("#subscriptions-add")
    dialog = page.locator("#subscription-dialog")
    dialog.get_by_role("button", name="Suivre").click()
    assert "Choisissez une opération" in dialog.locator(".notice.err").inner_text()
    dialog.get_by_label("Chercher une dépense").fill("e2e nom de domaine")
    dialog.locator(".subscription-results label", has_text="E2E NOM DE DOMAINE").first.click()
    dialog.get_by_role("button", name="Suivre").click()
    row = page.locator("#subscriptions-followed tr", has_text="Nom Domaine")
    row.wait_for()
    assert "Chaque année" in row.inner_text() and "02/10/2027" in row.inner_text()


def test_the_dashboard_tells_what_waits(page, server, subscriptions):
    subscriptions.locator("tr", has_text="Streamflix").get_by_role("button", name="Suivre").click()
    subscriptions.locator("#subscriptions-followed").wait_for()
    page.reload()
    page.wait_for_selector("#app-main")
    open_tab(page, "summary")
    settled(page)
    notice = page.locator("#dashboard-grid .notice", has_text="à examiner")
    notice.wait_for()
    notice.get_by_role("button", name="Voir les abonnements").click()
    assert page.locator("#tab-abonnements").is_visible()


def test_curves_are_ticked_and_kept(page, server, subscriptions):
    """The card opens on the total, a box adds a curve, a button shows one alone, and the choices survive a reload."""
    saved = lambda answer: "subscriptions_curves" in answer.url and answer.request.method == "PUT"  # noqa: E731
    try:
        subscriptions.get_by_role("button", name="Tout suivre").click()
        followed = subscriptions.locator("#subscriptions-followed")
        followed.wait_for()
        curves = subscriptions.locator("#subscriptions-curves")
        labels = "() => Chart.getChart(document.querySelector('#subscriptions-curves canvas')).data.datasets.map((set) => set.label)"
        assert not curves.locator("canvas").is_visible(), "folded at first"
        with page.expect_response(saved):
            curves.locator("summary").click()
        curves.locator("canvas").wait_for()
        assert page.evaluate(labels) == ["Total"] and curves.locator("canvas").bounding_box()["height"] > 150

        names = followed.locator(".subscription-name").all_inner_texts()[:3]
        followed.locator(".curves-box").nth(0).check()
        followed.locator(".curves-box").nth(1).check()
        assert page.evaluate(labels) == names[:2]
        curves.get_by_label("Du", exact=True).fill("2026-03-10")
        curves.get_by_label("Du", exact=True).dispatch_event("change")
        assert curves.get_by_label("Période").input_value() == "custom"
        with page.expect_response(saved):
            followed.locator("tbody tr").nth(2).get_by_role("button", name="Voir la courbe").click()
        assert page.evaluate(labels) == [names[2]] and not followed.locator(".curves-box").nth(0).is_checked()

        page.reload()
        page.wait_for_selector("#app-main")
        open_tab(page, "abonnements")
        curves.locator("canvas").wait_for()
        settled(page)
        assert page.evaluate(labels) == [names[2]] and followed.locator(".curves-box").nth(2).is_checked()
        assert curves.get_by_label("Du", exact=True).input_value() == "2026-03-10"
    finally:
        server["client"].put("/settings/ui.subscriptions_curves", json={"value": "{}"})

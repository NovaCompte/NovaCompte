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


def tab(subscriptions, name):
    """Tab of a list: "Suivis", "À trier", "Résiliés" or "Écartés"."""
    return subscriptions.locator(".subscription-tabs button", has_text=name)


def follow(subscriptions, name):
    """Follow a proposal from its row and open the list of the followed ones."""
    subscriptions.locator("#subscriptions-proposals tr", has_text=name).get_by_role("button", name="Suivre").click()
    tab(subscriptions, "Suivis").click()
    row = subscriptions.locator("#subscriptions-followed tr", has_text=name)
    row.wait_for()
    return row


def test_follow_dismiss_change_and_cancel(page, server, subscriptions):
    proposals = subscriptions.locator("#subscriptions-proposals")
    panel = subscriptions.locator("#subscriptions-panel")
    row = proposals.locator("tr", has_text="Streamflix")
    assert "13,49" in row.inner_text() and "/ mois" in row.inner_text() and "161,88" in row.inner_text()
    assert subscriptions.locator("#subscriptions-totals").count() == 0

    first = proposals.locator("tbody tr").first
    name = first.locator(".subscription-name").inner_text()
    second = proposals.locator("tbody tr").nth(1).locator(".subscription-name").inner_text()
    first.click()
    panel.get_by_role("heading", name=name).wait_for()
    panel.get_by_role("button", name="Écarter").click()
    panel.get_by_role("heading", name=second).wait_for()  # the next one takes its place
    assert proposals.locator(".subscription-name", has_text=name).count() == 0 and tab(subscriptions, "Écartés").is_visible()

    followed = follow(subscriptions, "Streamflix")
    assert "161,88" in subscriptions.locator("#subscriptions-totals").inner_text()
    followed.click()
    assert panel.locator("canvas").is_visible() and panel.locator("tbody tr").count() == 6
    panel.get_by_role("button", name="Modifier...").click()
    dialog = page.locator("#subscription-dialog")
    dialog.get_by_label("Nom", exact=True).fill("Films du soir")
    dialog.get_by_role("button", name="Enregistrer").click()
    panel.get_by_role("heading", name="Films du soir").wait_for()

    panel.get_by_role("button", name="Résilié...").click()
    dialog.get_by_label("Résilié le").wait_for()
    dialog.get_by_role("button", name="Enregistrer").click()
    tab(subscriptions, "Résiliés").wait_for()
    assert tab(subscriptions, "Suivis").count() == 0


def test_a_proposal_is_renamed_while_it_is_followed(page, server, subscriptions):
    panel = subscriptions.locator("#subscriptions-panel")
    subscriptions.locator("#subscriptions-proposals tr", has_text="Streamflix").click()
    account = panel.locator("dl div", has_text="Compte").locator("dd").inner_text()
    assert account in [item["name"] for item in server["client"].get("/accounts").json()]
    panel.get_by_role("button", name="Modifier...").click()
    dialog = page.locator("#subscription-dialog")
    assert dialog.get_by_label("Nom", exact=True).evaluate("(node) => node === document.activeElement")
    page.keyboard.type("Films des enfants")  # the old name is selected: typing replaces it
    dialog.get_by_label("Note").fill("partagé avec Lou")
    dialog.get_by_role("button", name="Suivre").click()
    tab(subscriptions, "Suivis").click()
    row = subscriptions.locator("#subscriptions-followed tr", has_text="Films des enfants")
    row.wait_for()
    assert "partagé avec Lou" in row.inner_text()
    assert row.locator(".subscription-name").get_attribute("title").startswith("Libellé : ")


def test_a_kind_is_added_from_the_panel(page, server, subscriptions):
    panel = subscriptions.locator("#subscriptions-panel")
    subscriptions.locator("#subscriptions-proposals tr", has_text="Streamflix").click()
    panel.get_by_label("Type de").select_option(label="Nouveau type...")
    dialog = page.locator("#subscription-dialog")
    dialog.get_by_label("Nom", exact=True).fill("Loisirs")
    dialog.get_by_role("button", name="Enregistrer").click()
    assert panel.get_by_label("Type de").input_value() == "Loisirs"
    follow(subscriptions, "Streamflix").click()
    assert panel.get_by_label("Type de").input_value() == "Loisirs"
    with page.expect_response(lambda answer: answer.request.method == "PATCH"):
        panel.get_by_label("Type de").select_option(label="Prêt")
    assert server["client"].get("/subscriptions").json()["items"][0]["kind"] == "loan"


def test_the_panel_stays_in_view_and_takes_the_place_of_the_list_on_a_phone(page, server, subscriptions):
    panel = subscriptions.locator("#subscriptions-panel")
    listed = subscriptions.locator("#subscriptions-proposals")
    first = listed.locator("tbody tr").first
    settled(page)
    before = first.bounding_box()["y"]
    first.click()
    assert abs(first.bounding_box()["y"] - before) < 1, "a click does not move the list"
    assert panel.bounding_box()["x"] > listed.bounding_box()["x"] + listed.bounding_box()["width"]
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": 390, "height": 800})
    try:
        assert panel.is_visible() and not listed.is_visible()
        panel.get_by_role("button", name="Retour à la liste").click()
        assert listed.is_visible() and first.locator(".subscription-name").evaluate("(node) => node === document.activeElement")
        price = first.locator("td.amount").first.bounding_box()
        assert price["x"] + price["width"] <= 390, "the price shows without scrolling"
        page.keyboard.press("Enter")
        panel.get_by_role("button", name="Retour à la liste").wait_for()
    finally:
        page.set_viewport_size({"width": 1366, "height": 900})


def test_operations_are_attached_and_taken_out(page, server, subscriptions):
    client = server["client"]
    follow(subscriptions, "Streamflix").click()
    item = client.get("/subscriptions").json()["items"][0]
    account = next(known["id"] for known in client.get("/accounts").json() if known["name"] == item["accounts"][0])
    created = client.post("/transactions", json={"account_id": account, "date": (date.fromisoformat(item["last_date"]) + timedelta(days=2)).isoformat(), "amount": -item["amount"], "payee": "E2E GROUPE SOLARIS"})
    created.raise_for_status()
    dialog = page.locator("#subscription-dialog")
    try:
        subscriptions.locator("#subscriptions-panel").get_by_role("button", name="Rapprocher...").click()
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
        with page.expect_response(lambda answer: "subscriptions_list" in answer.url and answer.request.method == "PUT"):
            proposals.get_by_role("button", name="Nom", exact=True).click()
        found = [text.casefold() for text in names.all_inner_texts()]
        assert found == sorted(found)
        subscriptions.locator("summary", has_text="Colonnes").click()
        height = proposals.locator("tbody tr").first.bounding_box()["height"]
        assert height < 32
        subscriptions.get_by_label("Lignes serrées").uncheck()
        assert proposals.locator("tbody tr").first.bounding_box()["height"] > height
        with page.expect_response(lambda answer: "subscriptions_list" in answer.url and answer.request.method == "PUT"):
            subscriptions.get_by_label("Catégorie", exact=True).check()
        assert proposals.get_by_role("button", name="Catégorie", exact=True).count() == 1
        assert subscriptions.locator(".subscription-columns .pivot-checks").is_visible(), "the menu stays open while columns are chosen"
        page.reload()
        page.wait_for_selector("#app-main")
        open_tab(page, "abonnements")
        names.first.wait_for()
        settled(page)
        assert [text.casefold() for text in names.all_inner_texts()] == found
        assert proposals.locator("th", has_text="Catégorie").count() == 1
    finally:
        server["client"].put("/settings/ui.subscriptions_list", json={"value": "{}"})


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
        bar.locator("summary", has_text="Comptes").click()
        tab(subscriptions, "À trier").click()
        subscriptions.locator("summary", has_text="Colonnes").click()
        subscriptions.locator(".subscription-columns").get_by_label("Compte", exact=True).check()
        assert set(subscriptions.locator("#subscriptions-proposals .subscription-account").all_inner_texts()) <= {name}
        bar.get_by_role("button", name="Tout effacer").click()
        subscriptions.get_by_text("1 paiement suivi est sur un autre compte.").wait_for()
    finally:
        client.put(f"/accounts/{account['id']}", json=account).raise_for_status()
        client.put("/settings/ui.subscriptions_filter", json={"value": "{}"})
        client.put("/settings/ui.subscriptions_list", json={"value": "{}"})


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
    assert "/ an" in row.inner_text() and "02/10/2027" in row.inner_text()
    subscriptions.locator("#subscriptions-panel").get_by_role("heading", name="Nom Domaine").wait_for()  # shown at once


def test_the_dashboard_tells_what_waits(page, server, subscriptions):
    follow(subscriptions, "Streamflix")
    page.reload()
    page.wait_for_selector("#app-main")
    open_tab(page, "summary")
    settled(page)
    notice = page.locator("#dashboard-grid .notice", has_text="à examiner")
    notice.wait_for()
    notice.get_by_role("button", name="Voir les abonnements").click()
    assert page.locator("#tab-abonnements").is_visible()


def test_payments_are_compared_and_the_choices_are_kept(page, server, subscriptions):
    """The panel opens on the total, "Comparer" shows the boxes, and the choices survive a reload."""
    saved = lambda answer: "subscriptions_curves" in answer.url and answer.request.method == "PUT"  # noqa: E731
    try:
        subscriptions.get_by_role("button", name="Tout suivre").click()
        followed = subscriptions.locator("#subscriptions-followed")
        followed.wait_for()
        curves = subscriptions.locator("#subscriptions-curves")
        labels = "() => Chart.getChart(document.querySelector('#subscriptions-curves canvas')).data.datasets.map((set) => set.label)"
        curves.locator("canvas").wait_for()
        assert page.evaluate(labels) == ["Total"] and curves.locator("canvas").bounding_box()["height"] > 150
        names = followed.locator(".subscription-name").all_inner_texts()[:3]
        followed.locator("tbody tr").nth(2).click()
        assert page.evaluate(labels) == [names[2]]

        compare = subscriptions.get_by_role("button", name="Comparer")
        assert followed.locator(".curves-box").count() == 0
        compare.click()
        followed.locator(".curves-box").nth(0).check()
        followed.locator("tbody tr").nth(1).click()
        assert page.evaluate(labels) == names[:2] and followed.locator(".curves-box").nth(1).is_checked()
        curves.get_by_role("button", name="Dates").click()
        with page.expect_response(saved):
            curves.get_by_label("Du", exact=True).fill("2026-03-10")
            curves.get_by_label("Du", exact=True).dispatch_event("change")

        page.reload()
        page.wait_for_selector("#app-main")
        open_tab(page, "abonnements")
        curves.locator("canvas").wait_for()
        settled(page)
        assert page.evaluate(labels) == ["Total"]
        compare.click()
        assert page.evaluate(labels) == names[:2]
        assert curves.get_by_label("Du", exact=True).input_value() == "2026-03-10"
        curves.get_by_role("button", name="Tout décocher").click()
        assert page.evaluate(labels) == ["Total"]
    finally:
        server["client"].put("/settings/ui.subscriptions_curves", json={"value": "{}"})

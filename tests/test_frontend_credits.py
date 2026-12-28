"""Static checks for the Credits tab (beta); the rendering itself is checked in the browser."""

import re
from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import app

GUIDE = Path(__file__).resolve().parents[1] / "docs" / "guide-utilisateur.md"
BANNER = ("Fonctionnalité expérimentale (beta). Les calculs et cet écran peuvent encore changer. "
          "Une sauvegarde est faite avant chaque rattachement de prélèvements. Vérifiez les chiffres "
          "avec ceux de votre banque, et signalez tout écart.")


def _get(path: str) -> str:
    """Body of a static file, with LF line endings: a Windows checkout may serve CRLF, and the
    tests cut functions at a closing brace followed by a newline."""
    response = TestClient(app).get(path)
    assert response.status_code == 200, path
    return response.text.replace("\r\n", "\n")


def _section(text: str, heading: str) -> str:
    """The Markdown section that starts at ``heading``, up to the next heading of the same level."""
    level = heading.split(" ")[0]
    start = text.index(f"\n{heading}\n")
    end = text.find(f"\n{level} ", start + 1)
    return text[start:end if end != -1 else len(text)]


def test_nav_badge_panel_help_and_script():
    page = _get("/")
    assert page.index('data-tab="tab-placements"') < page.index('data-tab="tab-credits"') < page.index('data-tab="tab-bourse"')
    nav = page[page.index('data-tab="tab-credits"'):]
    assert nav.index('class="badge beta-badge"') < nav.index("</button>")
    assert '<span class="badge beta-badge" title="Fonctionnalité expérimentale">beta</span>' in nav[:nav.index("</button>")]
    assert 'id="tab-credits"' in page and "Fonctionnalité expérimentale (beta)" in page
    assert 'data-help="guide-utilisateur#onglet-credits"' in page
    assert page.index("/static/js/tabs.js") < page.index("/static/js/loans.js")


def test_banner_copy_is_the_fixed_one():
    page = _get("/")
    panel = page[page.index('id="tab-credits"'):]
    panel = panel[:panel.index("</section>")]
    assert BANNER in panel


def test_dialogs_of_the_tab_exist():
    page = _get("/")
    source = _get("/static/js/loans.js")
    for dialog in ("credit-dialog", "credit-schedule-dialog", "credit-payments-dialog", "credit-recalibrate-dialog"):
        assert f'id="{dialog}"' in page, dialog
        assert f'"{dialog}"' in source, dialog


def test_every_api_call_of_the_tab_exists():
    api = _get("/static/js/api.js")
    exported = {entry.strip().rstrip(",") for entry in api.split("window.api = {")[1].split("}")[0].splitlines()}
    used = set(re.findall(r"window\.api\.(\w+)", _get("/static/js/loans.js")))
    assert used - exported == set()


def test_every_loan_route_has_an_api_function():
    api = _get("/static/js/api.js").replace("\r\n", "\n")  # the working copy may have CRLF endings
    exported = {entry.strip().rstrip(",") for entry in api.split("window.api = {")[1].split("}")[0].splitlines()}
    expected = {
        "listLoans": 'request("/loans")',
        "createLoan": 'request("/loans", { method: "POST"',
        "getLoanInstallment": "/loans/installment?",
        "getLoan": "request(`/loans/${id}`)",
        "updateLoan": 'request(`/loans/${id}`, { method: "PUT"',
        "deleteLoan": 'request(`/loans/${id}`, { method: "DELETE" })',
        "setLoanSchedule": 'request(`/loans/${id}/schedule`, { method: "PUT"',
        "reviewLoanPayments": "request(`/loans/${id}/payment-review`)",
        "searchLoanPayment": "request(`/loans/${id}/payment-search?",
        "linkLoanPayments": 'request(`/loans/${id}/payments`, { method: "POST"',
        "unlinkLoanPayment": 'request(`/loans/${id}/payments/${transactionId}`, { method: "DELETE" })',
        "recalibrateLoan": 'request(`/loans/${id}/recalibrate`, { method: "POST"',
    }
    for name, call in expected.items():
        assert name in exported, name
        body = api[api.index(f"async function {name}("):]
        assert call in body[:body.index("\n}\n")], name


def test_every_api_function_is_used_by_the_tab():
    used = set(re.findall(r"window\.api\.(\w+)", _get("/static/js/loans.js")))
    for name in ("listLoans", "createLoan", "getLoanInstallment", "getLoan", "updateLoan", "deleteLoan",
                 "setLoanSchedule", "reviewLoanPayments", "searchLoanPayment", "linkLoanPayments", "unlinkLoanPayment",
                 "recalibrateLoan"):
        assert name in used, name


def test_names_are_never_written_as_html():
    assert "innerHTML" not in _get("/static/js/loans.js")


def test_credit_type_is_not_offered_in_the_account_form():
    """The Type options come from ACCOUNT_TYPES (I-097), credit filtered out by the script."""
    source = _get("/static/js/accounts.js")
    fill = source[source.index("function fillAccountTypeOptions"):]
    fill = fill[:fill.index("\n}\n")]
    assert '.filter(([key]) => key !== "credit")' in fill


def test_amounts_travel_as_text():
    source = _get("/static/js/loans.js")
    # Amounts typed by the user reach the server as decimal text, never through a float.
    assert "parseFloat" not in source
    assert "principal: readNumber(" in source and "nominal_rate: readNumber(" in source
    assert 'readNumber(remaining, window.t("Capital restant dû"))' in source


def test_installment_is_prefilled_and_a_gap_shown():
    source = _get("/static/js/loans.js")
    assert "window.api.getLoanInstallment(" in source
    assert "Mensualité calculée" in source
    assert "installment_gap" in source


def test_discreet_mode_blurs_the_amounts_of_the_tab():
    source = _get("/static/js/loans.js")
    assert 'class: "amount' in source or 'class: `amount' in source
    css = _get("/static/css/style.css")
    # Table cells are td.amount (blurred by the shared rule); headings th.amount stay readable.
    assert ':root[data-privacy="on"] :is([id="tab-credits"] span.amount, .credits-dialog span.amount)' in css
    assert 'h("span", { class: "amount" }' in source and 'h("td", { class: "amount" }' in source
    # A toast cannot be blurred: the recalibration toast drops its amount in discreet mode.
    assert 'document.documentElement.dataset.privacy === "on"' in source


def test_beta_badge_and_banner_styles():
    css = _get("/static/css/style.css")
    assert ".beta-badge {" in css
    assert ".credits-banner {" in css
    assert ".credits-progress" in css


def test_paid_off_loan_offers_to_close_its_account():
    source = _get("/static/js/loans.js")
    assert "Clôturer le compte" in source
    assert "is_closed: true" in source


def test_user_guide_has_the_credits_section_after_placements():
    guide = GUIDE.read_text(encoding="utf-8")
    assert guide.index("\n## Onglet Placements\n") < guide.index("\n## Onglet Crédits\n") < guide.index("\n## Onglet Bourse\n")
    section = _section(guide, "## Onglet Crédits")
    for words in ("beta", "taux variable", "différé", "quotité", "suivi à part", "Recaler", "Rechercher les prélèvements",
                  "Avant le début du suivi", "Payée ailleurs", "Relevé manquant", "Désigner une opération", "Tout accepter", "report",
                  "Reprendre le tableau de la banque", "sauvegarde"):
        assert words.lower() in section.lower(), words
    comptes = _section(guide, "## Onglet Comptes")
    assert "Crédit" in comptes and "Dettes" in comptes
    glossary = _section(guide, "## Glossaire")
    assert "### Crédit" in glossary and "Dettes" in glossary


def test_icons_of_the_tab_exist():
    icons = set(re.findall(r'id="([a-z0-9-]+)"', _get("/static/assets/icons.svg")))
    source = _get("/static/js/loans.js")
    used = set(re.findall(r'icon: "([a-z0-9-]+)"', source)) | set(re.findall(r'window\.ui\.icon\("([a-z0-9-]+)"\)', source))
    assert used and used <= icons, used - icons


def test_editing_a_credit_account_keeps_its_type_and_availability():
    """A credit account edited in the Comptes tab must send back credit and debt (no 422, no lost Dettes)."""
    source = _get("/static/js/accounts.js").replace("\r\n", "\n")  # the working copy may have CRLF endings
    assert 'const ACCOUNT_FORM_TEMP_OPTIONS = { type: { credit: window.t("Crédit") }, availability: { debt: window.t("Dettes") } };' in source
    helper = source[source.index("function setAccountFormSelect("):source.index("function startEditAccount(")]
    assert "option.dataset.temp = " in helper and "select.appendChild(option)" in helper
    edit = source[source.index("function startEditAccount("):source.index("function renderPersonAccountChoices(")]
    assert "removeTempAccountOptions(form);" in edit
    assert "setAccountFormSelect(form.elements.type, account.type);" in edit
    assert 'setAccountFormSelect(form.elements.availability, account.availability ?? "");' in edit
    # Every way out of the form (save, cancel, panel closed) goes through the reset, which drops them.
    reset = source[source.index("function resetAccountForm("):]
    reset = reset[:reset.index("\n}\n")]
    assert "removeTempAccountOptions(form);" in reset
    remover = source[source.index("function removeTempAccountOptions("):source.index("function setAccountFormSelect(")]
    assert 'querySelectorAll("option[data-temp]")' in remover
    # The new account form itself still never offers them.
    page = _get("/")
    availability = page[page.index('id="account-form-availability"'):]
    assert 'value="debt"' not in availability[:availability.index("</select>")]


def test_add_account_opener_resets_a_pending_edit():
    """ui.openPanel does not reset the form: the opener must, or a credit account being edited would be updated."""
    assert 'class="primary" data-open-panel="account-form-details"' in _get("/")
    source = _get("/static/js/accounts.js")
    assert ('document.querySelector(\'[data-open-panel="account-form-details"]\')'
            '?.addEventListener("click", resetAccountForm);') in source
    # The listener sits on the button, so it runs before the document-level opener of ui.js.
    assert 'document.addEventListener("click", (event) => {' in _get("/static/js/ui.js")


def test_terms_show_the_contract_term_and_the_last_recalibration():
    """I3: term_months stays the contract's; the sheet says when the loan was last recalibrated."""
    source = _get("/static/js/loans.js")
    assert 'line(window.t("Durée du contrat"), window.t("{count} mois", { count: loan.term_months }))' in source
    assert "loan.recalibrated_on" in source and "Dernier recalage" in source


def test_a_loan_account_has_its_type_and_availability_locked():
    """M8: the Comptes form locks the type and availability of a credit account (it carries a loan)."""
    source = _get("/static/js/accounts.js").replace("\r\n", "\n")
    edit = source[source.index("function startEditAccount("):source.index("function renderPersonAccountChoices(")]
    assert 'const locked = account.type === "credit";' in edit
    assert "form.elements.type.disabled = locked;" in edit
    assert "form.elements.availability.disabled = locked;" in edit
    reset = source[source.index("function resetAccountForm("):]
    reset = reset[:reset.index("\n}\n")]
    assert "form.elements.type.disabled = false;" in reset
    assert "form.elements.availability.disabled = false;" in reset
    # A disabled select is left out of FormData: the payload reads the selects themselves.
    assert "type: accountForm.elements.type.value," in source
    assert 'availability: accountForm.elements.availability.value || null,' in source


def test_loan_list_sorts_on_its_headers():
    source = _get("/static/js/loans.js")
    assert "window.sortableTable(node)" in source
    assert 'window.t("Crédits"), { sortable: true }' in source
    # Each column sorts on the raw value of the server, not on the French display.
    for field in ("loan.name", "String(loan.remaining)", "String(loan.share)", "String(loan.paid_ratio)",
                  "String(loan.interest_remaining)", 'loan.end_date ?? ""', "String(loan.checks.length)"):
        assert f'"data-sort-value": {field}' in source, field
    assert '[window.t("Fin"), "", "date"]' in source
    page = _get("/")
    assert page.index("/static/js/sortable.js") < page.index("/static/js/loans.js")


def test_loan_list_shows_the_repaid_share_as_a_bar():
    source = _get("/static/js/loans.js")
    assert 'progressBar(loan.paid_ratio, "credits-progress-mini")' in source
    assert "progressBar(status.paid_ratio)" in source
    assert 'role: "progressbar"' in source
    css = _get("/static/css/style.css")
    assert ".credits-paid {" in css and ".credits-progress-mini {" in css


def test_payment_window_offers_the_past_and_the_actions():
    """I-254: one window for the payments before and since the start of the tracking."""
    source = _get("/static/js/loans.js")
    for words in ("Rechercher les prélèvements", "Avant le début du suivi", "Depuis le début du suivi",
                  "Payée ailleurs", "Relevé manquant", "Désigner une opération", "Tout accepter", "Le suivi commencera",
                  "Reprendre le tableau de la banque", "Délier"):
        assert words in source, words
    assert "Rattacher des prélèvements" not in source
    body = source[source.index("async function openPayments("):]
    body = body[:body.index("\n    }\n")]
    assert "window.activity.track(" in body and "window.api.reviewLoanPayments(" in body


def test_payment_window_is_wide_and_names_the_label_doubt():
    """The review needs room: at least twice the width of the other windows (560 px)."""
    html, css = _get("/"), _get("/static/css/style.css")
    assert re.search(r'<dialog[^>]*id="credit-payments-dialog"[^>]*class="[^"]*dialog-xwide', html)
    width = re.search(r"\.dialog\.dialog-xwide \{\s*width: min\((\d+)px", css)
    assert width and int(width.group(1)) >= 1120
    assert 'payee: window.t("libellé")' in _get("/static/js/loans.js")


def test_the_old_confusing_words_are_gone():
    """The user found "Hors de mes comptes" and "bloquées" misleading."""
    source = _get("/static/js/loans.js")
    for words in ("ors de mes comptes", "ors de vos comptes", "bloquée"):
        assert words not in source, words

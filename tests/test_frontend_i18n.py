"""The language of the interface (frontend/js/i18n.js, en.js) and the counter of what is left to translate."""

import json
import re
from pathlib import Path

import pytest

from scripts import check_i18n
from tests.js_runner import run_scenario

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
ENGLISH = check_i18n.load_english()

MODULES = [path.name for path in check_i18n.modules()]


def test_scripts_are_loaded_before_the_modules_that_use_them():
    order = [INDEX.index(f'src="/static/js/{name}"') for name in ("i18n/en.js", "i18n/en-server.js", "i18n.js", "activity.js", "api.js", "ui.js")]
    assert order == sorted(order)
    assert INDEX.index("/static/js/boot.js") < INDEX.index("</head>")


def test_choice_of_the_language_stays_hidden_until_everything_is_translated():
    assert 'id="language-field" hidden' in INDEX
    source = (ROOT / "frontend" / "js" / "i18n.js").read_text(encoding="utf-8")
    page = check_i18n.untranslated_page(INDEX, ENGLISH)
    left = [check_i18n.check_module(path.read_text(encoding="utf-8"), ENGLISH) for path in check_i18n.modules()]
    if page or any(found["missing"] or found["outside"] for found in left):
        assert "const COMPLETE = false;" in source


def test_no_french_format_is_left_in_the_modules():
    for path in check_i18n.modules():
        assert '"fr-FR"' not in path.read_text(encoding="utf-8"), path.name


@pytest.mark.parametrize("name", MODULES)
def test_module_has_no_french_left(name):
    found = check_i18n.check_module((check_i18n.JS / name).read_text(encoding="utf-8"), ENGLISH)
    assert found == {"missing": [], "outside": []}


def test_page_has_no_french_left():
    assert check_i18n.untranslated_page(INDEX, ENGLISH) == {}


def test_every_message_of_the_server_has_its_english():
    """A new message in backend/ needs its line in en-server.js: python scripts/check_i18n.py --detail server."""
    assert check_i18n.untranslated_server(ENGLISH) == {}


def test_translations_keep_the_values_of_the_sentence():
    for french, english in [*ENGLISH.items(), *check_i18n.load_server_english().items()]:
        assert sorted(set(re.findall(r"\{\w+\}", french))) == sorted(set(re.findall(r"\{\w+\}", english))), french
        assert english.strip() and french.startswith(" ") == english.startswith(" "), french


def test_no_message_of_the_server_is_left_behind():
    source = (check_i18n.JS / "i18n" / "en-server.js").read_text(encoding="utf-8")
    messages = json.loads(source[source.index("I18N_SERVER = ") + 14:source.index("};") + 1])
    assert set(messages) - set(check_i18n.server_texts(check_i18n.looks_french)) == set()


def test_no_translation_is_left_behind():
    assert check_i18n.unused_translations(ENGLISH) == []


def _in(language: str, body: str):
    return run_scenario(f"const page = makePage({{}}, {{ language: {language!r} }}); const {{ t, tn, i18n }} = page.window; {body}")


def test_sentences_follow_the_language_and_fall_back_to_french():
    assert _in("en", 'return [t("Comptes"), t("Phrase sans traduction {n}", { n: 3 }), i18n.locale];') == [
        "Accounts", "Phrase sans traduction 3", "en-GB"]
    assert _in("fr", 'return [t("Comptes"), i18n.locale];') == ["Comptes", "fr-FR"]
    assert _in("xx", 'return [t("Comptes"), i18n.lang];') == ["Comptes", "fr"]


def test_plural_zero_is_singular_in_french_only():
    french = 'return [0, 1, 2].map((n) => tn(n, "{count} ligne", "{count} lignes"));'
    assert _in("fr", french) == ["0 ligne", "1 ligne", "2 lignes"]
    assert _in("en", french) == ["0 lignes", "1 ligne", "2 lignes"]


def test_a_value_with_a_dollar_or_a_brace_is_written_as_it_is():
    assert _in("fr", 'return t("Compte {name}", { name: "$& {name}" });') == "Compte $& {name}"


def test_amounts_and_typed_amounts_follow_the_language():
    body = "page.load(`${JS}/ui.js`); const { ui } = page.window; "
    assert _in("en", body + 'return [ui.amount(1234.5), ui.parseAmount("1,234.50"), ui.parseAmount("12,50"), ui.parseAmount("1234.5")];') == [
        "1,234.50", 1234.5, 12.5, 1234.5]
    assert _in("fr", body + 'return [ui.amount(1234.5).replace(/\\s/g, " "), ui.parseAmount("1 234,50"), ui.parseAmount("1,234")];') == [
        "1 234,50", 1234.5, 1.234]


def test_language_is_remembered_once_then_no_reload():
    assert _in("fr", 'return [i18n.remember("en"), i18n.remember("fr"), i18n.remember("de")];') == [True, False, False]


# ---- The answers of the server ----


def test_messages_of_the_server_are_read_in_the_language_of_the_page():
    body = """return [
        { detail: "Le nom du dossier ne peut pas être vide." },
        { detail: "Le compte \\"Livret (A)\\" ne peut pas être supprimé : il a encore 1 opération, 3 règles. Pour garder son historique, cochez plutôt \\"Compte clôturé\\"." },
        { detail: "The account is closed", detail_fr: "Le compte est clos : on ne peut plus y ajouter d'opération" },
        { detail: "Only an expense", detail_fr: "Phrase sans anglais" },
        { items: [{ reason: "Pas de cours", label: "Non catégorisé" }, { label: "(directement sur Maison)" }] },
    ].map(i18n.fromServer);"""
    english = _in("en", body)
    assert english[0]["detail"] == "The name of the folder cannot be empty."
    assert english[1]["detail"] == (
        'The account "Livret (A)" cannot be deleted: it still has 1 transaction, 3 rules. To keep its history, tick "Closed account" instead.')
    assert english[2]["detail"] == "The account is closed: no transaction can be added to it"
    assert english[3]["detail"] == "Only an expense"
    assert english[4] == {"items": [{"reason": "No price", "label": "Uncategorized"}, {"label": "(directly on Maison)"}]}
    french = _in("fr", body)
    assert french[0]["detail"] == "Le nom du dossier ne peut pas être vide."
    assert french[2]["detail"] == "Le compte est clos : on ne peut plus y ajouter d'opération"
    assert french[4]["items"][0] == {"reason": "Pas de cours", "label": "Non catégorisé"}


def test_names_typed_by_the_user_are_never_translated():
    body = """return i18n.fromServer({ name: "Dépenses", payee: "Pas de cours", note: "Compte clôturé", label: "Cours du soir",
        rows: [{ label: "Crédits", category: "Espèces" }] });"""
    assert _in("en", body) == {"name": "Dépenses", "payee": "Pas de cours", "note": "Compte clôturé", "label": "Cours du soir",
                               "rows": [{"label": "Crédits", "category": "Espèces"}]}


# ---- The counter itself: a counter that misses sentences would call a screen translated ----


def test_counter_sees_strings_templates_and_plurals():
    source = '''
    // une phrase en commentaire
    const a = "Aucune opération"; /* l'été */
    b.textContent = window.t("Phrase connue");
    c.textContent = t("Phrase inconnue");
    d.title = tn(n(1, 2), "{count} jour", "{count} jours");
    e = `Import de ${t("Phrase connue")} pour ${name}`;
    f = x.replace(/["'é]/g, "") + "class-name";
    '''
    found = check_i18n.check_module(source, {"Phrase connue": "Known", "{count} jour": "{count} day"})
    assert found["missing"] == ["Phrase inconnue", "{count} jours"]
    assert found["outside"] == ["Aucune opération", "Import de {} pour {}"]


def test_counter_sorts_the_page_by_screen_and_reads_attributes():
    page = '<p>Bonjour  à\n tous</p><section id="tab-x" class="tab-panel"><input placeholder="Filtrer"><b>OK</b><i>12</i></section><p>Fin</p>'
    assert check_i18n.untranslated_page(page, {"Fin": "End"}) == {"page": ["Bonjour à tous"], "tab-x": ["Filtrer"]}

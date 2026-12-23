"""The page of the Mac application never speaks of Windows (the server is asked to pretend it is a Mac)."""

import json
import re

import pytest

from tests.e2e.conftest import open_tab

FOREIGN_WORDS = re.compile(r"Windows|Explorateur|explorateur|PowerShell|horloge|start\.bat|Microsoft Store|\.exe\b")


def pretend(page, system: str) -> None:
    """Answer /health with system as platform, then load the page again."""
    def answer(route):
        response = route.fetch()
        route.fulfill(response=response, body=json.dumps({**response.json(), "platform": system}))

    page.route("**/health", answer)
    page.reload()
    page.wait_for_selector("#app-main")
    page.evaluate("window.platform.ready")


def visible_text(page, selector: str) -> str:
    """The text a user sees in selector, tooltips included, every folded block being opened."""
    page.evaluate("selector => document.querySelectorAll(selector + ' details').forEach(d => { d.open = true; })", selector)
    titles = page.evaluate("""selector => [...document.querySelectorAll(selector + ' [title]')]
        .filter(e => e.offsetParent !== null).map(e => e.title).join('\\n')""", selector)
    return page.inner_text(selector) + "\n" + titles


def test_options_do_not_speak_of_windows_on_a_mac(page):
    pretend(page, "mac")
    open_tab(page, "options")
    text = visible_text(page, "#tab-options")
    assert FOREIGN_WORDS.findall(text) == []
    assert "Finder" in text and "Terminal" in text
    assert "n'a pas encore été vérifié sur un Mac" in text
    assert page.inner_text("#mcp-extension-command") == 'open -a Claude "$HOME/Downloads/newmoney.mcpb"'


def test_the_command_of_a_known_file_is_safe_for_the_terminal(page):
    pretend(page, "mac")
    command = page.evaluate("""desktopInstallCommand("/Users/claire/L'argent $HOME/newmoney.mcpb")""")
    assert command == "open -a Claude '/Users/claire/L'\\''argent $HOME/newmoney.mcpb'"


def test_options_keep_their_windows_wording(page):
    pretend(page, "windows")
    open_tab(page, "options")
    text = visible_text(page, "#tab-options")
    assert "PowerShell" in text and "l'explorateur Windows s'ouvre" in text and "start.bat" in text
    assert "Finder" not in text and "sur un Mac" not in text
    assert page.inner_text("#mcp-extension-command").startswith("claude-desktop.exe ")


@pytest.mark.parametrize("system, title", [("mac", "Choisir le dossier dans une fenêtre du Mac"),
                                           ("windows", "Choisir le dossier dans une fenêtre de Windows")])
def test_the_folder_button_names_the_right_window(page, system, title):
    pretend(page, system)
    assert page.evaluate("""() => { const input = document.createElement('input'); const box = document.createElement('div');
        box.append(input); document.body.append(box); window.folderPicker.attach(input, () => {});
        return box.querySelector('.folder-browse').title; }""") == title


def test_the_unsaved_register(page):
    """The Mac application asks it before quitting; the browser asks the same before leaving."""
    leave = """() => { const event = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(event);
                       return [window.unsaved.any(), event.defaultPrevented]; }"""
    assert page.evaluate(leave) == [False, False]
    page.evaluate("window.unsaved.set('test', true)")
    assert page.evaluate(leave) == [True, True]
    page.evaluate("window.unsaved.set('test', false)")
    assert page.evaluate(leave) == [False, False]
    page.evaluate("window.unsaved.watch('test', () => true)")
    assert page.evaluate(leave) == [True, True]
    page.evaluate("window.unsaved.watch('test', () => { throw new Error('broken'); })")
    assert page.evaluate("window.unsaved.any()") is False
    page.evaluate("window.unsaved.watch('test', null)")

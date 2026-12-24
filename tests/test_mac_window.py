"""The window of the Mac application, for real: it opens, shows a small local site and answers macOS.

macOS only. The tests run on the main thread and let the application live between two checks (wait_for).
The dialogs of macOS are real too; only the browser of the user and the printer are replaced.
"""

import json
import sys
import threading
import time
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

if sys.platform != "darwin":
    pytest.skip("the window of the Mac application", allow_module_level=True)

from AppKit import NSApplication, NSEventMaskAny, NSModalPanelRunLoopMode, NSPrintJobSavingURL, NSPrintSaveJob, NSWindow  # noqa: E402
from Foundation import NSURL, NSDate, NSDefaultRunLoopMode, NSMakeRect  # noqa: E402

from launcher import mac_menus, mac_window  # noqa: E402

PAGE = """<!doctype html><meta charset="utf-8"><title>Essai</title><body>
<a id="file" href="/fichier.zip" download="comptes.zip">fichier</a>
<a id="answer" href="/fichier.zip">réponse à enregistrer</a>
<a id="away" href="https://banque.example.test/">banque</a>
<input id="import" type="file">
<p>Clé de secours ABCD-EFGH</p>
<script>window.unsaved = { any: () => Boolean(window.dirty) };</script></body>"""


class Site(BaseHTTPRequestHandler):
    """A page, and a file only given with the cookie of the page."""

    def do_GET(self):
        page = self.path == "/"
        allowed = page or "session=ok" in self.headers.get("Cookie", "")
        body = PAGE.encode() if page else b"PK le contenu"
        self.send_response(200 if allowed else 403)
        self.send_header("Content-Type", "text/html; charset=utf-8" if page else "application/zip")
        if page:
            self.send_header("Set-Cookie", "session=ok; HttpOnly; SameSite=Strict")
        else:
            self.send_header("Content-Disposition", 'attachment; filename="clôture.zip"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def start_site() -> tuple[ThreadingHTTPServer, str]:
    """Serve the page on a free port; return the server and its address.

    One thread per connection: WebKit opens some in advance, and one of those would block all the others.
    """
    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/"


def wait_for(condition, seconds: float = 15, mode=NSDefaultRunLoopMode) -> bool:
    """Let the application live until condition() is true; False when it never was. mode: see NSRunLoop."""
    app = NSApplication.sharedApplication()
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        event = app.nextEventMatchingMask_untilDate_inMode_dequeue_(
            NSEventMaskAny, NSDate.dateWithTimeIntervalSinceNow_(0.05), mode, True)
        if event is not None:
            app.sendEvent_(event)
    return bool(condition())


class Driver:
    """The window under test, with what it asked its owner to do."""

    def __init__(self, window, home):
        self.window, self.home = window, home
        self.locked, self.quits, self.browser = [], [], []

    def js(self, expression: str):
        """Evaluate expression in the page and return its value."""
        box = {}
        self.window.web.evaluateJavaScript_completionHandler_(
            f"JSON.stringify((() => {{ return ({expression}); }})() ?? null)",
            lambda value, error: box.update(value=value, error=error))
        assert wait_for(lambda: box), expression
        assert box["error"] is None, f"{expression}: {box['error']}"
        return json.loads(str(box["value"]))

    def sheet(self):
        """The dialog attached to the window, once it is there."""
        assert wait_for(lambda: self.window.window.attachedSheet() is not None), (
            f"no dialog: {self.window.web.URL()}, loading {self.window.web.isLoading()}, downloads {self.window._downloads}")
        return self.window.window.attachedSheet()

    def answer(self, ok: bool) -> None:
        """Close the dialog attached to the window, once it shows the folder it was given.

        That dialog lives in another process of macOS: right after its opening it still names the folder of
        the time before, where no user could have clicked yet.
        """
        sheet = self.sheet()
        folder = mac_window.Path.home() / "Downloads"
        if ok and folder.is_dir():
            assert wait_for(lambda: sheet.URL() is not None
                            and Path(str(sheet.URL().path())).parent.resolve() == folder.resolve()), sheet.URL()
        self.window.window.endSheet_returnCode_(sheet, 1 if ok else 0)
        assert wait_for(lambda: self.window.window.attachedSheet() is None)


@pytest.fixture(scope="module")
def shared():
    """One window for the whole file: an application has one."""
    site, home = start_site()
    driver = Driver(None, home)
    driver.window = mac_window.MacWindow(lambda: driver.locked.append(1), lambda: driver.quits.append(1))
    yield driver
    site.shutdown()


@pytest.fixture
def driver(shared, monkeypatch):
    """The window in front, on a fresh page."""
    shared.locked.clear(), shared.quits.clear(), shared.browser.clear()
    monkeypatch.setattr(mac_window, "_open_elsewhere", shared.browser.append)
    shared.window.show()
    shared.window.load(shared.home)
    assert wait_for(lambda: not shared.window.web.isLoading())
    shared.js("(window.old = true, 1)")  # tells the page about to go away from the fresh one
    shared.window.reload_now()

    def fresh() -> bool:
        """The new page is there; between two pages, macOS answers a script with an error."""
        try:
            return shared.js("!window.old && document.readyState === 'complete'")
        except AssertionError:
            return False

    assert wait_for(fresh)
    assert shared.js("document.title") == "Essai"
    return shared


@pytest.fixture
def downloads(monkeypatch, tmp_path) -> Path:
    """A user folder whose Downloads folder is empty."""
    monkeypatch.setattr(mac_window.Path, "home", lambda: tmp_path)
    (tmp_path / "Downloads").mkdir()
    return tmp_path / "Downloads"


def test_the_callbacks_of_macos_are_described():
    """Without a description pyobjc cannot call them, and the application stops at the first link."""
    for method, position in (("webView_decidePolicyForNavigationAction_decisionHandler_", 4),
                             ("webView_decidePolicyForNavigationResponse_decisionHandler_", 4),
                             ("download_decideDestinationUsingResponse_suggestedFilename_completionHandler_", 5),
                             ("webView_runOpenPanelWithParameters_initiatedByFrame_completionHandler_", 5)):
        assert "callable" in getattr(mac_window._Host, method).__metadata__()["arguments"][position], method


# --- Files -------------------------------------------------------------------------------------------


def names(folder: Path) -> list[str]:
    """The files of folder; macOS writes an accent as a separate sign."""
    return [unicodedata.normalize("NFC", path.name) for path in folder.iterdir()]


def test_a_file_made_by_the_page_is_saved(driver, downloads):
    driver.js("""(() => { const a = document.createElement('a'); a.download = 'clé.txt';
        a.href = URL.createObjectURL(new Blob(['ABCD-EFGH'])); document.body.append(a); a.click(); return 1; })()""")
    driver.answer(True)
    saved = lambda: [path.read_text() for path in downloads.iterdir()]  # noqa: E731
    assert wait_for(lambda: saved() == ["ABCD-EFGH"]), saved()


@pytest.mark.parametrize("link", ["file", "answer"])
def test_a_file_of_the_server_is_saved_with_the_session(driver, downloads, link):
    driver.js(f"(document.getElementById('{link}').click(), 1)")
    driver.answer(True)
    assert wait_for(lambda: [path.read_bytes() for path in downloads.iterdir()] == [b"PK le contenu"])
    assert driver.js("document.title") == "Essai"


def test_a_cancelled_save_writes_nothing_and_a_second_one_works(driver, downloads):
    driver.js("(document.getElementById('file').click(), 1)")
    driver.answer(False)
    wait_for(lambda: False, 1)
    assert list(downloads.iterdir()) == []
    driver.js("(document.getElementById('file').click(), 1)")
    driver.answer(True)
    assert wait_for(lambda: names(downloads) == ["clôture.zip"]), names(downloads)  # the name given by the server wins


def test_a_saved_file_replaces_the_older_one(driver, downloads):
    (downloads / "clôture.zip").write_bytes(b"un ancien fichier plus long que le nouveau")
    driver.js("(document.getElementById('file').click(), 1)")
    driver.answer(True)
    assert wait_for(lambda: (downloads / "clôture.zip").read_bytes() == b"PK le contenu")


def test_a_file_that_cannot_be_written_is_told(driver, downloads, monkeypatch):
    told = []
    monkeypatch.setattr(driver.window, "alert", told.append)

    def full(*args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(mac_window.shutil, "copyfile", full)
    driver.js("(document.getElementById('file').click(), 1)")
    driver.answer(True)
    assert wait_for(lambda: told)
    assert "enregistré" in told[0]


def test_cancelling_the_choice_of_a_file_leaves_the_page_alive(driver):
    driver.js("(document.getElementById('import').click(), 1)")
    driver.answer(False)
    assert driver.js("document.getElementById('import').files.length") == 0
    driver.js("(document.getElementById('import').click(), 1)")
    driver.answer(False)


# --- Links and printing --------------------------------------------------------------------------------


def test_a_foreign_address_goes_to_the_browser(driver):
    driver.js("(document.getElementById('away').click(), 1)")
    assert wait_for(lambda: driver.browser == ["https://banque.example.test/"])
    driver.js("(window.open('https://banque.example.test/2', '_blank', 'noopener'), 1)")
    assert wait_for(lambda: len(driver.browser) == 2)
    driver.js("(location.href = 'file:///etc/hosts', 1)")
    wait_for(lambda: False, 1)
    assert driver.js("location.href") == driver.home
    assert len(driver.browser) == 2


def test_the_page_is_printed(driver, monkeypatch, tmp_path):
    """The real print, sent to a file and without its window."""
    target = tmp_path / "impression.pdf"
    real = mac_window.NSPrintInfo.sharedPrintInfo().copy()
    real.setJobDisposition_(NSPrintSaveJob)
    real.dictionary()[NSPrintJobSavingURL] = NSURL.fileURLWithPath_(str(target))

    def quietly(web, window):
        operation = web.printOperationWithPrintInfo_(real)
        operation.setShowsPrintPanel_(False)
        operation.setShowsProgressPanel_(False)
        operation.view().setFrame_(web.bounds())
        operation.runOperationModalForWindow_delegate_didRunSelector_contextInfo_(window, None, None, None)

    monkeypatch.setattr(mac_window, "_print", quietly)
    driver.js("(window.print(), 1)")
    assert wait_for(lambda: target.is_file() and target.stat().st_size > 0, 25)
    wait_for(lambda: False, 1)
    from Quartz import PDFDocument
    text = str(PDFDocument.alloc().initWithURL_(NSURL.fileURLWithPath_(str(target))).string())
    assert "ABCD-EFGH" in text


# --- Window ------------------------------------------------------------------------------------------


def test_closing_hides_the_window_and_keeps_the_page(driver):
    driver.js("(window.kept = 'yes', 1)")
    driver.window.window.performClose_(None)
    assert wait_for(lambda: not driver.window.window.isVisible())
    assert driver.js("window.kept") == "yes"
    driver.window._host.applicationShouldHandleReopen_hasVisibleWindows_(driver.window.app, False)
    assert driver.window.window.isVisible()
    assert driver.js("window.kept") == "yes"
    assert driver.quits == []


def test_a_new_address_is_accepted_after_load(driver):
    """After a restart NovaCompte may have to take another port."""
    other, home = start_site()
    try:
        driver.window.load(home)
        assert wait_for(lambda: str(driver.window.web.URL().absoluteString()) == home and not driver.window.web.isLoading())
        assert driver.js("location.href") == home
        assert driver.browser == []
    finally:
        driver.window.load(driver.home)
        wait_for(lambda: str(driver.window.web.URL().absoluteString()) == driver.home and not driver.window.web.isLoading())
        other.shutdown()


def test_loading_the_same_address_twice_keeps_the_page(driver):
    driver.js("(window.kept = 'yes', 1)")
    driver.window.load(driver.home)
    wait_for(lambda: False, 1)
    assert driver.js("window.kept") == "yes"


def test_the_waiting_page_shows_from_its_file(driver):
    from launcher.newmoney_launcher import splash_url

    driver.window.show_waiting_page(splash_url(1), "http://127.0.0.1:1/")
    assert wait_for(lambda: str(driver.window.web.URL().absoluteString()).startswith("file:") and not driver.window.web.isLoading())
    assert driver.js("document.querySelector('h1').textContent") == "NovaCompte"
    assert driver.js("document.querySelector('img').naturalWidth") > 0
    driver.window.load(driver.home)
    assert wait_for(lambda: str(driver.window.web.URL().absoluteString()) == driver.home)


def test_the_waiting_page_opens_novacompte_in_the_window(driver):
    """It sees the server before the launcher does: its own jump must not end in the browser of the user."""
    from launcher.newmoney_launcher import splash_url

    port = int(driver.home.rstrip("/").rsplit(":", 1)[1])
    driver.window.show_waiting_page(splash_url(port), driver.home)
    assert wait_for(lambda: str(driver.window.web.URL().absoluteString()) == driver.home and not driver.window.web.isLoading())
    assert driver.js("document.title") == "Essai"
    assert driver.browser == []


def test_macos_remembers_the_place_of_the_window(driver):
    wanted = NSMakeRect(60, 80, 1010, 640)
    driver.window.window.setFrame_display_(wanted, True)
    driver.window.window.saveFrameUsingName_(mac_window.FRAME_NAME)
    again = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(0, 0, 300, 300), 15, 2, False)
    again.setReleasedWhenClosed_(False)
    assert again.setFrameUsingName_(mac_window.FRAME_NAME)
    assert (again.frame().size.width, again.frame().size.height) == (1010, 640)


# --- Menus -------------------------------------------------------------------------------------------


def test_the_menus_and_their_shortcuts(driver):
    items = {str(item.title()): item for holder in driver.window.app.mainMenu().itemArray()
             for item in holder.submenu().itemArray()}
    for title, key in {"Copier": "c", "Coller": "v", "Fermer": "w", "Quitter NovaCompte": "q", "Actualiser": "r"}.items():
        assert str(items[title].keyEquivalent()) == key
        assert items[title].keyEquivalentModifierMask() == mac_menus.CMD
    assert [str(holder.submenu().title()) for holder in driver.window.app.mainMenu().itemArray()] == [
        "NovaCompte", "Édition", "Affichage", "Fenêtre"]
    for _, entries in mac_menus.MENUS:
        for entry in filter(None, entries):
            if entry[4]:
                assert driver.window._host.respondsToSelector_(entry[1]), entry[0]


def test_the_menu_locks_and_zooms(driver):
    driver.window._host.lockNow_(None)
    assert driver.locked == [1]
    driver.window._host.zoomPageIn_(None)
    assert driver.window.web.pageZoom() == pytest.approx(1.1)
    for _ in range(50):
        driver.window._host.zoomPageOut_(None)
    assert driver.window.web.pageZoom() == pytest.approx(0.5)
    driver.window._host.zoomPageReset_(None)
    assert driver.window.web.pageZoom() == 1


# --- Quitting ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("dirty, agrees, expected, asked", [("false", False, True, 0), ("true", True, True, 1), ("true", False, False, 1)])
def test_unsaved_input_is_asked_about(driver, monkeypatch, dirty, agrees, expected, asked):
    questions, answers = [], []
    monkeypatch.setattr(driver.window, "question", lambda *texts: questions.append(texts) or agrees)
    driver.js(f"(window.dirty = {dirty}, 1)")
    driver.window.ask_unsaved(answers.append)
    assert wait_for(lambda: answers)
    wait_for(lambda: False, mac_window.UNSAVED_CHECK_SECONDS + 0.5)
    assert answers == [expected]  # once, even when the delay ends later
    assert len(questions) == asked


def test_unsaved_input_is_seen_while_macos_waits_to_quit(driver, monkeypatch):
    """After Cmd+Q macOS only serves the mode of its modal windows: the answer of the page must still arrive."""
    questions, answers = [], []
    monkeypatch.setattr(driver.window, "question", lambda *texts: questions.append(texts) or False)
    driver.js("(window.dirty = true, 1)")
    driver.window.ask_unsaved(answers.append)
    assert wait_for(lambda: answers, mode=NSModalPanelRunLoopMode)
    assert answers == [False] and len(questions) == 1


@pytest.mark.parametrize("agrees", [False, True])
def test_a_reload_from_the_page_menu_asks_too(driver, monkeypatch, agrees):
    """Right click, Reload: WebKit reloads by itself, without the question of a browser."""
    questions = []
    monkeypatch.setattr(driver.window, "question", lambda *texts: questions.append(texts) or agrees)
    driver.js("(window.dirty = true, 1)")
    driver.window.web.reload()
    assert wait_for(lambda: questions)
    wait_for(lambda: False, 1)
    assert driver.js("Boolean(window.dirty)") is not agrees
    assert len(questions) == 1


def test_a_stuck_page_does_not_prevent_quitting(driver, monkeypatch):
    monkeypatch.setattr(mac_window, "UNSAVED_CHECK_SECONDS", 0.5)
    answers = []
    driver.window.web.evaluateJavaScript_completionHandler_("const end = Date.now() + 4000; while (Date.now() < end);", None)
    driver.window.ask_unsaved(answers.append)
    started = time.monotonic()
    assert wait_for(lambda: answers, 3)
    assert answers == [True] and time.monotonic() - started < 3
    wait_for(lambda: False, 4)


def test_macos_waits_for_the_answer_of_novacompte(driver, monkeypatch):
    replies = []
    monkeypatch.setattr(driver.window, "app", type("App", (), {
        "replyToApplicationShouldTerminate_": lambda self, yes: replies.append(yes)})())
    host = driver.window._host
    assert host.applicationShouldTerminate_(None) == mac_window.NSTerminateLater
    assert driver.quits == [1]
    driver.window.refuse_quit()
    assert replies == [False]
    assert host.applicationShouldTerminate_(None) == mac_window.NSTerminateLater
    driver.window.finish()
    assert replies == [False, True]
    assert host.applicationShouldTerminate_(None) == mac_window.NSTerminateNow
    driver.window._finished = driver.window._leaving = False


def test_an_error_in_an_answer_to_macos_ends_nothing(driver, monkeypatch, caplog):
    def broken():
        raise RuntimeError("broken")

    monkeypatch.setattr(driver.window, "on_lock", broken)
    driver.window._host.lockNow_(None)
    assert "could not do what macOS asked" in caplog.text
    assert driver.js("document.title") == "Essai"


def test_a_second_launch_shows_the_window(driver, monkeypatch):
    """Through macOS, from a real second process."""
    import subprocess

    monkeypatch.setattr(driver.window, "app", type("App", (), {
        "run": lambda self: None, "activateIgnoringOtherApps_": lambda self, yes: None})())
    driver.window.run()
    driver.window.hide()
    assert not driver.window.window.isVisible()
    second = subprocess.Popen([sys.executable, "-c", "from launcher.mac_window import wake_other; wake_other()"])
    assert wait_for(driver.window.window.isVisible, 30)
    second.wait(30)


def test_the_page_gives_its_restart_notice(driver):
    notices = []
    driver.window.read_restart_notice(notices.append)
    assert wait_for(lambda: notices) and notices == [""]
    driver.js("(window.restartNotice = \"L'ancien dossier reste.\", 1)")
    driver.window.read_restart_notice(notices.append)
    assert wait_for(lambda: len(notices) == 2) and notices[1] == "L'ancien dossier reste."


def test_the_page_shows_its_lock_screen(driver):
    driver.js("(window.lock = { show: () => { window.shown = true; } }, 1)")
    driver.window.page_locked()
    assert wait_for(lambda: driver.js("Boolean(window.shown)"))


def test_another_thread_reaches_the_main_one(driver):
    box = {}

    def work():
        box["main"] = mac_window.run_on_main(lambda: threading.current_thread() is threading.main_thread())
        try:
            mac_window.run_on_main(lambda: 1 / 0)
        except ZeroDivisionError:
            box["error"] = True

    threading.Thread(target=work, daemon=True).start()
    assert wait_for(lambda: "error" in box)
    assert box["main"] is True

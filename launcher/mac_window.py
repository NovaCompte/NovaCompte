"""The window of NovaCompte on a Mac: the web engine of macOS (WKWebView) in a native window (macOS only).

What a browser gives for free is done here: saving a file, printing, choosing a file, handing a link to
the user's browser, the menus. The red button and Cmd+W hide the window, the page stays as it is; a click
on the Dock icon shows it again. Cmd+Q, "Quitter" of the Dock and the shutdown of the Mac all end in
applicationShouldTerminate, which asks the launcher (on_quit) and waits for its answer.

Everything belongs to the main thread; run_on_main goes there from another one.

Two rules, each learnt from a crash of the trial (December 2026):
- the class that answers macOS declares no formal protocol: with one, pyobjc takes the method
  signatures of the protocol, which do not describe the callbacks ("cannot call block without a signature");
- a Python error in one of its methods ends the whole application: each goes through _protected.
"""

import logging
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Callable

import objc
import WebKit
from AppKit import (
    NSAlert, NSAlertFirstButtonReturn, NSAlertStyleCritical, NSAlertStyleInformational, NSApplication,
    NSApplicationActivationPolicyRegular,
    NSBackingStoreBuffered, NSEvent, NSEventTypeApplicationDefined, NSModalResponseOK, NSOpenPanel, NSPrintInfo,
    NSSavePanel, NSTerminateLater, NSTerminateNow, NSWindow, NSWindowStyleMaskClosable, NSWindowStyleMaskFullScreen,
    NSWindowStyleMaskMiniaturizable, NSWindowStyleMaskResizable, NSWindowStyleMaskTitled, NSWorkspace,
)
from Foundation import (
    NSURL, NSDistributedNotificationCenter, NSMakePoint, NSMakeRect, NSMakeSize, NSObject, NSURLRequest,
)
from PyObjCTools import AppHelper

from launcher import mac_menus, mac_navigation
from launcher.texts import tr

logger = logging.getLogger("newmoney.window")

TITLE = "NovaCompte"
FRAME_NAME = "NovaCompte"
"""Name under which macOS remembers the size and the place of the window."""
FIRST_SIZE = (1280, 860)
SMALLEST_SIZE = (900, 600)
ZOOM_STEP = 1.1
ZOOM_RANGE = (0.5, 3.0)
PRINT_CHANNEL = "novacomptePrint"
PRINT_HOOK = f"window.print = () => window.webkit.messageHandlers.{PRINT_CHANNEL}.postMessage('');"
"""WKWebView ignores window.print: the page tells the window instead."""
UNSAVED_QUESTION = (
    "Une saisie n'est pas enregistrée dans NovaCompte. Si vous continuez, elle sera perdue."
)
UNSAVED_CHECK_SECONDS = 3.0
"""How long a page may take to say whether it holds unsaved input; a page that is stuck counts as holding none."""
SAVE_FAILED_MESSAGE = "Le fichier n'a pas pu être enregistré. {reason}"
WAKE_NOTICE = "io.github.novacompte.show-window"
"""Notice between two NovaCompte processes of the same user."""
PICK_TITLE = "Choisissez le dossier où NovaCompte range vos données"


def run_on_main(function: Callable, *args):
    """Run function(*args) on the main thread, wait for it, and return its result or raise its error."""
    if threading.current_thread() is threading.main_thread():
        return function(*args)
    done, box = threading.Event(), {}

    def run() -> None:
        try:
            box["value"] = function(*args)
        except BaseException as error:  # noqa: BLE001 - raised again on the caller's thread
            box["error"] = error
        finally:
            done.set()

    AppHelper.callAfter(run)
    done.wait()
    if "error" in box:
        raise box["error"]
    return box.get("value")


def wake_other() -> None:
    """Ask the NovaCompte already running to show its window (see MacWindow.run).

    A notice and not "open -b": this second process has the same identifier, and macOS could pick it.
    """
    NSDistributedNotificationCenter.defaultCenter().postNotificationName_object_userInfo_deliverImmediately_(
        WAKE_NOTICE, None, None, True)


def _protected(function: Callable, *args, otherwise: Callable[[], None] | None = None):
    """Call function(*args); log an error instead of letting it end the application, then do otherwise()."""
    try:
        return function(*args)
    except Exception:
        logger.exception("The window could not do what macOS asked")
        if otherwise is not None:
            otherwise()
        return None


def _open_elsewhere(url: str) -> None:
    """Hand url to the application the user has chosen for it (their browser, their mail)."""
    NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(url))


def _print(web, window) -> None:
    """Show the print window of macOS for what the page shows."""
    operation = web.printOperationWithPrintInfo_(NSPrintInfo.sharedPrintInfo().copy())
    operation.view().setFrame_(web.bounds())  # without a frame the pages come out blank
    operation.runOperationModalForWindow_delegate_didRunSelector_contextInfo_(window, None, None, None)


class _Once:
    """A callback of macOS that must be called exactly once: later calls do nothing."""

    def __init__(self, call: Callable) -> None:
        """Keep call for the first __call__."""
        self._call = call

    def __call__(self, *args) -> None:
        """Pass args on the first time."""
        call, self._call = self._call, None
        if call is not None:
            call(*args)


class _Host(NSObject):
    """What macOS asks NovaCompte: application, window, page, downloads, menus. Each method only passes on to the window."""

    # Application

    def applicationShouldHandleReopen_hasVisibleWindows_(self, app, visible):
        _protected(self.owner.show)
        return True

    def applicationShouldTerminate_(self, app):
        return _protected(self.owner.asked_to_quit, otherwise=None) or NSTerminateNow

    def applicationShouldTerminateAfterLastWindowClosed_(self, app):
        return False

    # Window

    def windowShouldClose_(self, window):
        _protected(self.owner.hide)
        return False

    def windowDidExitFullScreen_(self, notification):
        _protected(self.owner.left_full_screen)

    # Menus

    def lockNow_(self, sender):
        _protected(self.owner.on_lock)

    def reloadPage_(self, sender):
        _protected(self.owner.reload)

    def zoomPageIn_(self, sender):
        _protected(self.owner.zoom, ZOOM_STEP)

    def zoomPageOut_(self, sender):
        _protected(self.owner.zoom, 1 / ZOOM_STEP)

    def zoomPageReset_(self, sender):
        _protected(self.owner.zoom, None)

    def showWindow_(self, sender):
        _protected(self.owner.show)

    # Page

    def webView_decidePolicyForNavigationAction_decisionHandler_(self, view, action, decide):
        decide = _Once(decide)
        _protected(self.owner.decide_address, action, decide, otherwise=lambda: decide(WebKit.WKNavigationActionPolicyCancel))

    def webView_decidePolicyForNavigationResponse_decisionHandler_(self, view, response, decide):
        decide = _Once(decide)
        _protected(self.owner.decide_answer, response, decide, otherwise=lambda: decide(WebKit.WKNavigationResponsePolicyCancel))

    def webView_navigationAction_didBecomeDownload_(self, view, action, download):
        download.setDelegate_(self)

    def webView_navigationResponse_didBecomeDownload_(self, view, response, download):
        download.setDelegate_(self)

    def webView_createWebViewWithConfiguration_forNavigationAction_windowFeatures_(self, view, configuration, action, features):
        _protected(self.owner.new_window, str(action.request().URL().absoluteString()))
        return None

    def webView_runOpenPanelWithParameters_initiatedByFrame_completionHandler_(self, view, parameters, frame, done):
        done = _Once(done)
        _protected(self.owner.choose_files, bool(parameters.allowsMultipleSelection()), done, otherwise=lambda: done(None))

    def webViewWebContentProcessDidTerminate_(self, view):
        logger.error("The page stopped by itself: it is loaded again")
        _protected(self.owner.reload_now)

    def webView_didFailProvisionalNavigation_withError_(self, view, navigation, error):
        logger.warning("An address could not be shown: %s", error.localizedDescription())

    def userContentController_didReceiveScriptMessage_(self, controller, message):
        _protected(self.owner.print_page)

    # Downloads

    def download_decideDestinationUsingResponse_suggestedFilename_completionHandler_(self, download, response, name, done):
        done = _Once(done)
        _protected(self.owner.choose_destination, download, str(name), done, otherwise=lambda: done(None))

    def downloadDidFinish_(self, download):
        _protected(self.owner.download_finished, download)

    def download_didFailWithError_resumeData_(self, download, error, data):
        _protected(self.owner.download_failed, download, str(error.localizedDescription()))


class MacWindow:
    """The one window of NovaCompte, its menus and its dialogs. Built once, on the main thread."""

    def __init__(self, on_lock: Callable[[], None], on_quit: Callable[[], None]) -> None:
        """Build the window without showing it.

        on_lock answers the menu. on_quit is called on the main thread each time the user or macOS
        wants NovaCompte to end; it must return at once, and later call refuse_quit or finish.
        """
        self.on_lock, self.on_quit = on_lock, on_quit
        self.home = ""
        """Address of NovaCompte, known before its server answers; the only one the window shows."""
        self._waiting_page = ""
        self._leaving = False
        """macOS waits for our answer to applicationShouldTerminate."""
        self._finished = False
        self._reload_agreed = False
        """The next reload was asked about, or has nothing to ask (see decide_address)."""
        self._hide_after_full_screen = False
        self._downloads: dict[int, tuple[object, Path, Path]] = {}
        """Downloads in progress, by identity: the download (kept alive), the temporary file, where the user wants it."""

        self.app = NSApplication.sharedApplication()
        self.app.setActivationPolicy_(NSApplicationActivationPolicyRegular)
        self._host = _Host.alloc().init()
        self._host.owner = self
        self.app.setDelegate_(self._host)
        mac_menus.install(self.app, self._host)

        configuration = WebKit.WKWebViewConfiguration.alloc().init()
        controller = configuration.userContentController()
        controller.addScriptMessageHandler_name_(self._host, PRINT_CHANNEL)
        controller.addUserScript_(WebKit.WKUserScript.alloc().initWithSource_injectionTime_forMainFrameOnly_(
            PRINT_HOOK, WebKit.WKUserScriptInjectionTimeAtDocumentStart, True))
        frame = NSMakeRect(0, 0, *FIRST_SIZE)
        style = (NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable
                 | NSWindowStyleMaskResizable)
        self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(frame, style, NSBackingStoreBuffered, False)
        self.window.setReleasedWhenClosed_(False)
        self.window.setTitle_(TITLE)
        self.window.setMinSize_(NSMakeSize(*SMALLEST_SIZE))
        self.window.center()
        self.window.setFrameAutosaveName_(FRAME_NAME)
        self.window.setDelegate_(self._host)
        self.web = WebKit.WKWebView.alloc().initWithFrame_configuration_(frame, configuration)
        self.web.setNavigationDelegate_(self._host)
        self.web.setUIDelegate_(self._host)
        self.window.setContentView_(self.web)

    # --- Event loop ---------------------------------------------------------------------------

    def run(self) -> None:
        """Serve macOS until finish; to call on the main thread. From now on a second launch shows this window."""
        NSDistributedNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self._host, "showWindow:", WAKE_NOTICE, None)
        self.app.run()

    def finish(self) -> None:
        """End NovaCompte: answer macOS when it waits, else leave run."""
        self._finished = True
        if self._leaving:
            self.app.replyToApplicationShouldTerminate_(True)  # the process ends here
            return
        self.app.stop_(None)
        # stop only takes effect once an event has been handled
        wake = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
            NSEventTypeApplicationDefined, NSMakePoint(0, 0), 0, 0, 0, None, 0, 0, 0)
        self.app.postEvent_atStart_(wake, True)

    def asked_to_quit(self) -> int:
        """The user or macOS wants NovaCompte to end: ask the launcher and answer later."""
        if self._finished:
            return NSTerminateNow
        if not self._leaving:
            self._leaving = True
            self.on_quit()
        return NSTerminateLater

    def refuse_quit(self) -> None:
        """The user changed their mind: NovaCompte goes on (and the shutdown of the Mac is cancelled)."""
        if self._leaving:
            self._leaving = False
            self.app.replyToApplicationShouldTerminate_(False)

    # --- Window -------------------------------------------------------------------------------

    def show(self) -> None:
        """Show the window in front, as it was."""
        self._hide_after_full_screen = False
        if self.window.isMiniaturized():
            self.window.deminiaturize_(None)
        self.window.makeKeyAndOrderFront_(None)
        self.app.activateIgnoringOtherApps_(True)

    def hide(self) -> None:
        """Hide the window; the page goes on. A full screen window leaves full screen first, else a black screen stays."""
        if self.window.styleMask() & NSWindowStyleMaskFullScreen:
            self._hide_after_full_screen = True
            self.window.toggleFullScreen_(None)
            return
        self.window.orderOut_(None)

    def left_full_screen(self) -> None:
        """End what hide began."""
        if self._hide_after_full_screen:
            self._hide_after_full_screen = False
            self.window.orderOut_(None)

    def zoom(self, factor: float | None) -> None:
        """Make the page bigger or smaller by factor; None gives the normal size back."""
        smallest, largest = ZOOM_RANGE
        self.web.setPageZoom_(1.0 if factor is None else min(max(self.web.pageZoom() * factor, smallest), largest))

    # --- Page ---------------------------------------------------------------------------------

    def show_waiting_page(self, url: str, home: str) -> None:
        """Show the file page url while the server starts.

        home is where NovaCompte will answer: the waiting page goes there by itself, often before load
        is called, and without home that address would open in the browser of the user.
        """
        self._waiting_page, self.home = url, home
        address = NSURL.URLWithString_(url)
        self.web.loadFileURL_allowingReadAccessToURL_(address, address.URLByDeletingLastPathComponent())

    def load(self, url: str) -> None:
        """NovaCompte answers at url ("http://127.0.0.1:<port>/"): show it, unless the page is already there."""
        self.home = url
        current = self.web.URL()
        if current is None or not str(current.absoluteString()).startswith(url):
            self.web.loadRequest_(NSURLRequest.requestWithURL_(NSURL.URLWithString_(url)))

    def reload(self) -> None:
        """Load the page again, once the user has agreed to lose what is not saved."""
        self.ask_unsaved(lambda agreed: self.reload_now() if agreed else None)

    def reload_now(self) -> None:
        """Load the page again without a question."""
        self._reload_agreed = True
        self.web.reload()

    def page_locked(self) -> None:
        """NovaCompte has just been locked from the menu: the page shows its lock screen at once."""
        self.web.evaluateJavaScript_completionHandler_("window.lock && window.lock.show(); null", None)

    def read_restart_notice(self, then: Callable[[str], None]) -> None:
        """Call then with what the page tells the user while NovaCompte restarts, or an empty text."""
        self.web.evaluateJavaScript_completionHandler_(
            "String(window.restartNotice || '')", lambda text, error: _protected(then, str(text or "")))

    def ask_unsaved(self, then: Callable[[bool], None]) -> None:
        """Call then(True) when nothing would be lost by leaving the page, or when the user agrees to it; else then(False)."""
        answered = _Once(lambda unsaved: then(not unsaved or self._agrees_to_lose()))
        self.web.evaluateJavaScript_completionHandler_(
            "Boolean(window.unsaved && window.unsaved.any())", lambda value, error: _protected(answered, bool(value) and error is None))
        # A thread and not a timer of the run loop: those stop while macOS waits for our answer to a shutdown.
        too_long = threading.Timer(UNSAVED_CHECK_SECONDS, AppHelper.callAfter, (answered, False))
        too_long.daemon = True
        too_long.start()

    def _agrees_to_lose(self) -> bool:
        """Ask the user, in front of the page that holds the unsaved input."""
        self.show()
        return self.question(tr(UNSAVED_QUESTION), tr("Continuer"), tr("Annuler"))

    def decide_address(self, action, decide: Callable[[int], None]) -> None:
        """The page wants to go somewhere: show, save, hand over or refuse.

        A reload nobody was asked about (the menu of the right click) is stopped and asked about:
        WebKit gives this window none of the questions a browser asks before leaving a page.
        """
        if action.navigationType() == WebKit.WKNavigationTypeReload:
            agreed, self._reload_agreed = self._reload_agreed, False
            if not agreed:
                decide(WebKit.WKNavigationActionPolicyCancel)
                self.reload()
                return
        url = str(action.request().URL().absoluteString())
        what = mac_navigation.verdict(url, self.home, self._waiting_page)
        if what == mac_navigation.SHOW:
            decide(WebKit.WKNavigationActionPolicyDownload if action.shouldPerformDownload()
                   else WebKit.WKNavigationActionPolicyAllow)
            return
        decide(WebKit.WKNavigationActionPolicyCancel)
        self._leave_to_browser(what, url)

    def decide_answer(self, response, decide: Callable[[int], None]) -> None:
        """The server answered: a file to keep is saved, not shown."""
        answer = response.response()
        attached = ""
        if hasattr(answer, "valueForHTTPHeaderField_"):
            attached = str(answer.valueForHTTPHeaderField_("Content-Disposition") or "")
        if attached.lower().startswith("attachment") or not response.canShowMIMEType():
            decide(WebKit.WKNavigationResponsePolicyDownload)
        else:
            decide(WebKit.WKNavigationResponsePolicyAllow)

    def new_window(self, url: str) -> None:
        """The page asks for another window: NovaCompte has one, so the address goes to the user's browser."""
        self._leave_to_browser(mac_navigation.verdict(url, "", ""), url)

    def _leave_to_browser(self, what: str, url: str) -> None:
        """Hand url to the user's browser when it may go there."""
        if what == mac_navigation.HAND_OVER:
            _open_elsewhere(url)
        else:
            logger.warning("An address of the scheme %s was refused", url.split(":")[0][:20])

    def print_page(self) -> None:
        """Print what the page shows."""
        _print(self.web, self.window)

    # --- Files --------------------------------------------------------------------------------

    def choose_files(self, several: bool, done: Callable) -> None:
        """The page wants a file of the user."""
        panel = NSOpenPanel.openPanel()
        panel.setAllowsMultipleSelection_(several)
        panel.beginSheetModalForWindow_completionHandler_(
            self.window, lambda answer: _protected(done, panel.URLs() if answer == NSModalResponseOK else None))

    def choose_destination(self, download, name: str, done: Callable) -> None:
        """Ask where to save a file, then let it come into a temporary file.

        The temporary file only takes its place once complete (download_finished): a download that
        fails half way never damages the file it was to replace, and WebKit refuses to write over a file.
        """
        panel = NSSavePanel.savePanel()
        panel.setNameFieldStringValue_(name)
        downloads = Path.home() / "Downloads"
        if downloads.is_dir():
            panel.setDirectoryURL_(NSURL.fileURLWithPath_(str(downloads)))

        def answered(answer: int) -> None:
            if answer != NSModalResponseOK or panel.URL() is None:
                done(None)
                return
            temporary = Path(tempfile.mkdtemp(prefix="novacompte-")) / "file"
            self._downloads[objc.pyobjc_id(download)] = (download, temporary, Path(str(panel.URL().path())))
            done(NSURL.fileURLWithPath_(str(temporary)))

        panel.beginSheetModalForWindow_completionHandler_(
            self.window, lambda answer: _protected(answered, answer, otherwise=lambda: done(None)))

    def download_finished(self, download) -> None:
        """The file is complete: put it where the user wants it."""
        _, temporary, target = self._downloads.pop(objc.pyobjc_id(download))
        try:
            shutil.copyfile(temporary, target)
        except OSError as error:
            logger.exception("A file could not be saved")
            self.alert(tr(SAVE_FAILED_MESSAGE).format(reason=error.strerror or ""))
        finally:
            shutil.rmtree(temporary.parent, ignore_errors=True)

    def download_failed(self, download, reason: str) -> None:
        """The file did not come. Nothing to say when the user cancelled: no place had been chosen."""
        entry = self._downloads.pop(objc.pyobjc_id(download), None)
        if entry is None:
            return
        shutil.rmtree(entry[1].parent, ignore_errors=True)
        logger.error("A download failed: %s", reason)
        self.alert(tr(SAVE_FAILED_MESSAGE).format(reason=reason))

    def pick_folder(self, initial: str | None) -> str | None:
        """Show the folder dialog, starting at initial; return the full path, or None when cancelled."""
        self.show()
        panel = NSOpenPanel.openPanel()
        panel.setCanChooseFiles_(False)
        panel.setCanChooseDirectories_(True)
        panel.setCanCreateDirectories_(True)
        panel.setMessage_(tr(PICK_TITLE))
        panel.setPrompt_(tr("Choisir"))
        if initial:
            panel.setDirectoryURL_(NSURL.fileURLWithPath_(initial))
        if panel.runModal() != NSModalResponseOK or panel.URL() is None:
            return None
        return str(panel.URL().path())

    # --- Messages -----------------------------------------------------------------------------

    def alert(self, message: str, grave: bool = True) -> None:
        """Show message and wait for the user; grave False for a piece of information."""
        box = NSAlert.alloc().init()
        box.setAlertStyle_(NSAlertStyleCritical if grave else NSAlertStyleInformational)
        box.setMessageText_(TITLE)
        box.setInformativeText_(message)
        self.app.activateIgnoringOtherApps_(True)
        box.runModal()

    def question(self, message: str, yes: str, no: str) -> bool:
        """Show message with two buttons; True for yes. Escape means no."""
        box = NSAlert.alloc().init()
        box.setMessageText_(TITLE)
        box.setInformativeText_(message)
        box.addButtonWithTitle_(yes)
        box.addButtonWithTitle_(no).setKeyEquivalent_("\x1b")
        self.app.activateIgnoringOtherApps_(True)
        return box.runModal() == NSAlertFirstButtonReturn

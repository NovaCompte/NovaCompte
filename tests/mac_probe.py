"""TEMPORARY: how the save dialog of macOS reacts to a real key, and to each way a test can close it."""
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import Quartz  # noqa: E402

from launcher import mac_window  # noqa: E402
from tests.test_mac_window import Driver, start_site, wait_for  # noqa: E402

START = time.monotonic()


def say(*text):
    print(f"{time.monotonic() - START:6.1f}", *text, flush=True)


def key(code):
    if Quartz.CGPreflightPostEventAccess():
        for down in (True, False):
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, Quartz.CGEventCreateKeyboardEvent(None, code, down))
        return "CGEvent"
    subprocess.Popen(["osascript", "-e", f'tell application "System Events" to key code {code}'])
    return "osascript"


site, home = start_site()
driver = Driver(None, home)
driver.window = mac_window.MacWindow(lambda: None, lambda: None)
say("macOS", subprocess.run(["sw_vers", "-productVersion"], capture_output=True, text=True).stdout.strip(),
    "post events", Quartz.CGPreflightPostEventAccess())
driver.window.show()
driver.window.load(home)
wait_for(lambda: not driver.window.web.isLoading() and driver.window.web.URL() is not None)
asked = []
real = driver.window.choose_destination
driver.window.choose_destination = lambda *args: (asked.append(1), real(*args))
for method in ("keys", "keys", "endsheet-now", "keys", "endsheet-ready", "cancel", "keys"):
    say("#####", method, "active", driver.window.app.isActive(), "key window", driver.window.window.isKeyWindow())
    for ok in (False, True, True):
        folder = Path(tempfile.mkdtemp()).resolve()
        (folder / "Downloads").mkdir()
        mac_window.Path.home = lambda folder=folder: folder
        asked.clear()
        driver.js("(document.getElementById('file').click(), 1)")
        there = wait_for(lambda: driver.window.window.attachedSheet() is not None, 8)
        say(" wanted", ok, "asked", len(asked), "sheet", there)
        if not there:
            continue
        sheet = driver.window.window.attachedSheet()
        seen = []

        def look():
            url = sheet.URL()
            text = str(url.path()) if url is not None else None
            if not seen or seen[-1][1] != text:
                seen.append((round(time.monotonic() - START, 1), text))
            return False

        if method != "endsheet-now":
            wait_for(look, 3)
        look()
        how = method
        if method == "keys":
            how = key(36 if ok else 53)
        elif method == "cancel" and not ok:
            sheet.cancel_(None)
        else:
            driver.window.window.endSheet_returnCode_(sheet, 1 if ok else 0)
        closed = wait_for(lambda: driver.window.window.attachedSheet() is None, 6)
        wait_for(lambda: False, 1)
        say("  ", how, "closed", closed, "right folder", bool(seen[-1][1]) and str(folder) in str(Path(seen[-1][1]).resolve()),
            "files", [str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file()], "seen", seen)
        if not closed:
            subprocess.run(["screencapture", "-x", f"/tmp/probe-{len(seen)}-{int(time.monotonic())}.png"])
            driver.window.window.endSheet_returnCode_(sheet, 0)
            wait_for(lambda: False, 1)
site.shutdown()

"""Use a freshly built NovaCompte.app as a person would, on a Mac made for tests (GitHub).

Usage: python3 packaging/mac/check_app.py <NovaCompte.app> <image.dmg> <folder for the screenshots>
Needs httpx and the pyobjc libraries of requirements.txt. Exit code 1 when a step fails.

The application is opened, brought forward and quitted through macOS (open, NSRunningApplication); its
data go through its server, as the page does. The steps: first launch, choice of the data folder (which
restarts it), password, a category, second launch, quit, start again, unlock, find the category; then the
application opened straight from its disk image, which must refuse to work there. At the end its signature
is still valid: nothing was written inside.

It uses the real settings folder of the account, so it refuses to run where NovaCompte was already used.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
from AppKit import NSBundle, NSRunningApplication, NSURL, NSWorkspace
from Quartz import CGWindowListCopyWindowInfo, kCGNullWindowID, kCGWindowListOptionOnScreenOnly

BUNDLE_ID = "io.github.novacompte.NovaCompte"
SETTINGS = Path.home() / "Library" / "Application Support" / "NovaCompte"
PASSWORD = "un-mot-de-passe-invente-pour-l-essai"
CATEGORY = "Catégorie de l'essai"


def step(text: str) -> None:
    """Print what comes next, with the time."""
    print(f"{time.strftime('%H:%M:%S')} {text}", flush=True)


def wait(what: str, condition, seconds: float = 60):
    """Return the first true value of condition(); fail naming what after seconds."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = condition()
        if value:
            return value
        time.sleep(0.2)
    raise SystemExit(f"ÉCHEC : {what} (attendu {seconds:.0f} s)")


def running() -> list:
    """The NovaCompte applications macOS knows, as a fresh list."""
    return [app for app in NSRunningApplication.runningApplicationsWithBundleIdentifier_(BUNDLE_ID) if alive(app.processIdentifier())]


def alive(pid: int) -> bool:
    """Tell whether process pid still runs."""
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


def windows(pid: int) -> list[dict]:
    """The windows of pid on the screen, the menu bar left out."""
    everything = CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID)
    return [w for w in everything if w["kCGWindowOwnerPID"] == pid and w["kCGWindowBounds"]["Height"] > 60]


def refuse_browser() -> None:
    """Fail when the browser of the user is open: NovaCompte shows itself in its own window only."""
    browser = NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(NSURL.URLWithString_("http://127.0.0.1/"))
    name = NSBundle.bundleWithURL_(browser).bundleIdentifier() if browser else None
    if name and NSRunningApplication.runningApplicationsWithBundleIdentifier_(name):
        raise SystemExit(f"ÉCHEC : NovaCompte a ouvert le navigateur ({name})")


def server() -> httpx.Client | None:
    """A client of the running server, or None."""
    for port in range(8000, 8011):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=1).json().get("app") == "new-money":
                return httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=60)
        except (httpx.HTTPError, ValueError):
            continue
    return None


def expect(answer: httpx.Response) -> httpx.Response:
    """Fail when the server refused."""
    if answer.is_error:
        raise SystemExit(f"ÉCHEC : {answer.request.method} {answer.request.url.path} : {answer.status_code} {answer.text[:300]}")
    return answer


def picture(folder: Path, name: str) -> None:
    """Keep a picture of the whole screen, for a person to look at."""
    subprocess.run(["screencapture", "-x", str(folder / f"{name}.png")], check=False)


def quit_application() -> None:
    """Quit through macOS, as Cmd+Q and the Dock do, and wait for the end of the process."""
    app = running()[0]
    pid = app.processIdentifier()
    began = time.monotonic()
    if not app.terminate():
        raise SystemExit("ÉCHEC : macOS n'a pas transmis la demande de quitter")
    wait("NovaCompte s'arrête après Quitter", lambda: not alive(pid), 40)
    step(f"  arrêté en {time.monotonic() - began:.1f} s")


def check_dock() -> None:
    """Fail when the Dock shows several NovaCompte: a restart must not leave the icon of the old one behind."""
    asked = subprocess.run(
        ["osascript", "-e", 'tell application "System Events" to tell process "Dock" to get name of every UI element of list 1'],
        capture_output=True, text=True, timeout=60)
    if asked.returncode != 0:
        step(f"  ATTENTION : le Dock n'a pas pu être lu, voir l'image ({asked.stderr.strip()})")
        return
    icons = asked.stdout.strip().split(", ").count("NovaCompte")
    step(f"  {icons} icône dans le Dock")
    if icons != 1:
        raise SystemExit(f"ÉCHEC : {icons} icônes NovaCompte dans le Dock : {asked.stdout.strip()}")


def verify_signature(app: Path) -> None:
    """The signature covers every file: one byte written inside breaks it."""
    subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app)], check=True)


def check_installed(app: Path, pictures: Path, data: Path) -> None:
    """The whole life of NovaCompte once installed."""
    step("Premier lancement")
    began = time.monotonic()
    subprocess.run(["open", str(app)], check=True)
    first = wait("une fenêtre", lambda: running() and windows(running()[0].processIdentifier()) and running()[0])
    step(f"  fenêtre en {time.monotonic() - began:.1f} s")
    picture(pictures, "1-attente")
    client = wait("le serveur", server)
    step(f"  serveur en {time.monotonic() - began:.1f} s")
    pid = first.processIdentifier()
    name = Path(subprocess.run(["ps", "-o", "comm=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()).name
    if (name, str(first.localizedName())) != ("NovaCompte", "NovaCompte"):
        raise SystemExit(f"ÉCHEC : le programme s'appelle {name}, {first.localizedName()}")
    if client.get("/health").json().get("platform") != "mac":
        raise SystemExit("ÉCHEC : le serveur ne se croit pas sur un Mac")
    time.sleep(3)
    picture(pictures, "2-choix-du-dossier")
    refuse_browser()

    step("Choix du dossier des données, puis redémarrage")
    expect(client.post("/security/data-dir", json={"path": str(data)}))
    wait("l'ancien processus s'arrête", lambda: not alive(pid), 40)
    second = wait("un nouveau processus avec sa fenêtre",
                  lambda: running() and windows(running()[0].processIdentifier()) and running()[0])
    client = wait("le serveur après le redémarrage", server)
    if client.base_url.port != 8000:
        raise SystemExit(f"ÉCHEC : le port a changé ({client.base_url.port})")

    step("Mot de passe et catégorie")
    if not expect(client.post("/security/setup", json={"password": PASSWORD})).json().get("recovery_key"):
        raise SystemExit("ÉCHEC : pas de clé de secours")
    expect(client.post("/categories", json={"name": CATEGORY, "kind": "depense"}))
    if not list(data.rglob("*.db")):
        raise SystemExit("ÉCHEC : la base n'est pas dans le dossier choisi")
    time.sleep(3)
    picture(pictures, "3-application")
    check_dock()

    step("Second lancement : une seule application")
    subprocess.run(["open", "-n", str(app)], check=True)
    time.sleep(5)
    wait("le second processus s'arrête", lambda: [a.processIdentifier() for a in running()] == [second.processIdentifier()], 30)

    step("Quitter, relancer, déverrouiller")
    quit_application()
    if server():
        raise SystemExit("ÉCHEC : le serveur répond encore")
    subprocess.run(["open", str(app)], check=True)
    client = wait("le serveur au second jour", server)
    if client.get("/categories").status_code not in (401, 423):
        raise SystemExit("ÉCHEC : les données sont lisibles sans mot de passe")
    expect(client.post("/security/unlock", json={"password": PASSWORD}))
    if CATEGORY not in [category["name"] for category in expect(client.get("/categories")).json()]:
        raise SystemExit("ÉCHEC : la catégorie a disparu")
    time.sleep(3)
    picture(pictures, "4-second-jour")
    refuse_browser()
    quit_application()

    step("Java de la reprise Money")
    subprocess.run([str(app / "Contents/Resources/money/jre/bin/java"), "-version"], check=True)
    step("Signature")
    verify_signature(app)


def check_disk_image(image: Path, pictures: Path) -> None:
    """Opened from its disk image, NovaCompte asks to be installed and starts nothing."""
    step("Ouverture depuis l'image disque")
    # Under /Volumes, where the Finder puts it.
    attached = subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", str(image)], check=True, capture_output=True, text=True)
    volume = Path(attached.stdout.strip().splitlines()[-1].split("\t")[-1])
    try:
        if os.readlink(volume / "Applications") != "/Applications":
            raise SystemExit("ÉCHEC : pas de raccourci Applications dans l'image")
        verify_signature(volume / "NovaCompte.app")
        subprocess.run(["open", str(volume / "NovaCompte.app")], check=True)
        app = wait("le message d'installation", lambda: running() and windows(running()[0].processIdentifier()) and running()[0])
        time.sleep(3)
        picture(pictures, "5-image-disque")
        if server():
            raise SystemExit("ÉCHEC : NovaCompte travaille depuis l'image disque")
        os.kill(app.processIdentifier(), 15)  # its message waits for a click
        wait("l'arrêt", lambda: not running(), 20)
    finally:
        subprocess.run(["hdiutil", "detach", "-force", "-quiet", str(volume)], check=False)


def main() -> int:
    """Run both checks; the log of NovaCompte is printed when one fails."""
    app, image, pictures = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(sys.argv[3])
    if SETTINGS.exists():
        print(f"NovaCompte a déjà servi sur ce Mac ({SETTINGS}) : contrôle refusé.")
        return 1
    pictures.mkdir(parents=True, exist_ok=True)
    data = Path.home() / "Essai NovaCompte é"  # a space and an accent on purpose
    try:
        check_installed(app, pictures, data)
        check_disk_image(image, pictures)
    except (SystemExit, Exception) as error:
        picture(pictures, "echec")
        print(error, flush=True)
        for log in (*SETTINGS.rglob("newmoney.log"), *data.rglob("newmoney.log")):
            print(f"--- {log}\n{log.read_text(encoding='utf-8')[-6000:]}")
        return 1
    step("Tout est bon")
    return 0


if __name__ == "__main__":
    sys.exit(main())

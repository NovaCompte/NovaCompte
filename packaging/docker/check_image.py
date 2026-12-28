"""Use a freshly built Docker image of NovaCompte as a person would, then remove every trace of the try.

Usage: python packaging/docker/check_image.py <image> [<expected version>]
Needs Docker and nothing else (standard library only). Exit code 1 when a step fails.

The steps: first start, setup token read in the log, password refused without it then created with it, a
category; then the container is removed and a new one started on the same volume, which is what an update
does: the accounts must come back locked, open with the password and still hold the category. The Java
that reads Microsoft Money files must start too: it is built separately for each kind of processor.
"""

import http.cookiejar
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

PASSWORD = "un-mot-de-passe-invente-pour-l-essai"
CATEGORY = "Catégorie de l'essai"
TOKEN_RE = re.compile(r"Jeton d'installation NovaCompte : (\S+)")


class CheckError(Exception):
    """A step that did not go as expected, with a French message for the console."""


def step(text: str) -> None:
    """Print what comes next, with the time."""
    print(f"{time.strftime('%H:%M:%S')} {text}", flush=True)


def docker(*args: str) -> str:
    """Run docker and return what it printed, both streams together; raise CheckError when it fails."""
    result = subprocess.run(
        ["docker", *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace"
    )
    if result.returncode != 0:
        raise CheckError(f"docker {args[0]} : {result.stdout.strip()}")
    return result.stdout.strip()


class Server:
    """One container of the image on the volume of the try, with the cookies of one browser."""

    def __init__(self, image: str, name: str) -> None:
        """Start the container on a free port of this computer only, and wait until Docker calls it healthy."""
        self.name = name
        docker("run", "--detach", "--name", name, "--volume", f"{name}:/data", "--publish", "127.0.0.1::8000", image)
        self.url = "http://" + docker("port", name, "8000/tcp").splitlines()[0]
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )
        deadline = time.monotonic() + 120
        while (state := docker("inspect", "--format", "{{.State.Status}} {{.State.Health.Status}}", name)) != "running healthy":
            if time.monotonic() > deadline or not state.startswith("running"):
                raise CheckError(f"le conteneur n'est pas prêt ({state}) :\n{docker('logs', name)}")
            time.sleep(1)

    def call(self, path: str, body: dict | None = None, headers: dict | None = None, expected: int = 200):
        """Send a GET, or a POST when body is given, check the status and return the decoded answer."""
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            self.url + path, data=data, headers={"Content-Type": "application/json", **(headers or {})}
        )
        try:
            with self.opener.open(request, timeout=60) as answer:
                status, content = answer.status, answer.read()
        except urllib.error.HTTPError as error:
            status, content = error.code, error.read()
        if status != expected:
            raise CheckError(f"{path} : réponse {status} au lieu de {expected}. {content[:300]!r}")
        return json.loads(content) if content else None

    def remove(self) -> None:
        """Remove the container; the volume stays."""
        docker("rm", "--force", self.name)


def check(image: str, version: str | None, name: str) -> None:
    """Run every step on image; name is given to the containers and to the volume."""
    step("Premier démarrage")
    server = Server(image, name)
    health = server.call("/health")
    if not health.get("server_mode") or (version and health.get("version") != version):
        raise CheckError(f"/health ne correspond pas à la version {version} en mode serveur : {health}")

    step("Création du mot de passe, avec le jeton du journal")
    token = TOKEN_RE.search(docker("logs", name))
    if not token:
        raise CheckError("le jeton d'installation n'est pas dans le journal")
    server.call("/security/setup", {"password": PASSWORD}, expected=403)
    server.call("/security/setup", {"password": PASSWORD}, {"X-Setup-Token": token.group(1)})
    server.call("/categories", {"name": CATEGORY, "kind": "depense"}, expected=201)

    step("Java de la reprise Money")
    docker("exec", name, "/app/money/jre/bin/java", "-version")

    step("Mise à jour : nouveau conteneur, même volume")
    server.remove()
    server = Server(image, name)
    if server.call("/security/status").get("status") != "locked":
        raise CheckError("la base n'est pas verrouillée après la mise à jour")
    server.call("/security/unlock", {"password": PASSWORD})
    if CATEGORY not in [category["name"] for category in server.call("/categories")]:
        raise CheckError("les données ne sont plus là après la mise à jour")


def main(argv: list[str] | None = None) -> int:
    """Command line: try the image, clean up, return the exit code."""
    args = sys.argv[1:] if argv is None else argv
    if len(args) not in (1, 2):
        print(__doc__)
        return 2
    name = f"novacompte-essai-{uuid.uuid4().hex[:8]}"
    try:
        check(args[0], args[1] if len(args) == 2 else None, name)
    except (CheckError, OSError) as error:
        print(f"ÉCHEC : {error}", file=sys.stderr)
        return 1
    finally:
        for leftover in (("rm", "--force", name), ("volume", "rm", "--force", name)):
            subprocess.run(["docker", *leftover], capture_output=True)
    step("L'image fonctionne")
    return 0


if __name__ == "__main__":
    sys.exit(main())

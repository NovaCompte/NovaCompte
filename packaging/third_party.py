"""Inventory of the third-party components shipped with NovaCompte, and its drift check.

The inventory lives in `packaging/licences_tierces.json` (one entry per shipped component, with the
licence that was actually read and where). This module loads it, renders the page
`packaging/licenses/LICENCES-TIERCES.md` and checks that the inventory still matches what is shipped.

The libraries compiled or bundled inside a shipped component (Rust crates of four Python wheels,
JavaScript packages of Mermaid) are too many to enter by hand. They live in
`packaging/licences_embarquees.json`, written by --collect: the crates come from the CycloneDX list
each wheel carries (`<package>.dist-info/sboms/*.cyclonedx.json`), the JavaScript packages from an
npm lock file (--npm-lock, made by `npm install mermaid@<version> --package-lock-only`).

Usage:
    python packaging/third_party.py --write   write the page
    python packaging/third_party.py --check   exit code 1 when the inventory has drifted (each
                                              problem is printed with the component's name)
                                              With --site-packages DIR, the packages of this
                                              folder (the one a build is about to ship) are also
                                              compared with the inventory.
    python packaging/third_party.py --compare DIR
                                              only the comparison of --site-packages: for the build on a
                                              Mac, where the libraries of the Windows venv that --check
                                              reads are not installed
    python packaging/third_party.py --collect [--npm-lock package-lock.json]
                                              refresh licences_embarquees.json; without a lock file
                                              the Mermaid part is kept as it is
Exit codes: 0 all good, 1 drift found, 2 bad usage.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from importlib import metadata
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parent.parent
INVENTORY = ROOT / "packaging" / "licences_tierces.json"
BUNDLED = ROOT / "packaging" / "licences_embarquees.json"
NPM_HOST = "mermaid"
# npm packages that declare no licence in the registry: the licence read in their own repository.
NPM_READ_BY_HAND = {("khroma", "2.1.0"): ("MIT", "fichier license de github.com/fabiospampinato/khroma")}
PAGE = ROOT / "packaging" / "licenses" / "LICENCES-TIERCES.md"
REQUIREMENTS = ROOT / "requirements.txt"
ASSETS = ROOT / "frontend" / "assets"

# Licences compatible with distributing NovaCompte under AGPL-3.0. The Classpath-exception entry is
# the separately shipped Java runtime only (a distinct program, not linked into the application).
# The last block was added after review of the first inventory, one reason per identifier.
ALLOWED_SPDX = frozenset(
    {
        "MIT",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "Apache-2.0",
        "ISC",
        "Zlib",
        "PSF-2.0",
        "MPL-2.0",
        "LGPL-2.1-or-later",
        "LGPL-3.0-only",
        "LGPL-3.0-or-later",
        "OFL-1.1",
        "Unlicense",
        "0BSD",
        "HPND",
        "GPL-2.0-only WITH Classpath-exception-2.0",
        "MIT-0",  # MIT without the notice condition
        "MIT-CMU",  # permissive, CMU/HPND-style notice
        "bzip2-1.0.6",  # permissive, BSD-style
        "FTL",  # FreeType licence, listed by the FSF as compatible with GPLv3
        "IJG",  # Independent JPEG Group licence, permissive
        "libpng-2.0",  # PNG Reference Library licence, permissive
        "libtiff",  # LibTIFF licence, permissive
        "LGPL-2.1-only",  # its section 3 allows conversion to GPL version 2 or any later version
        "LicenseRef-Inno-Setup",  # custom permissive licence of the Inno Setup stub inside the installer
        "Unicode-3.0",  # permissive, listed by the FSF as compatible with the GPL (Rust crates)
        "Unicode-DFS-2016",  # earlier text of the same Unicode licence
        "Apache-2.0 WITH LLVM-exception",  # Apache-2.0 with an additional permission
        "CC0-1.0",  # public domain dedication, listed by the FSF as compatible with the GPL
    }
)


def chosen_licence(expression: str) -> str | None:
    """Return the licence under which a component is taken, or None when no choice is in ALLOWED_SPDX.

    Reads an SPDX expression: every operand of an AND must be allowed, the first allowed operand of
    an OR is chosen. A `WITH <exception>` clause stays part of its operand. The old Cargo notation
    "MIT/Apache-2.0" means OR. A malformed expression gives None: it has to be read by a person.
    """
    tokens = re.findall(r"\(|\)|[^\s()]+", expression.replace("/", " OR "))
    position = 0

    def peek() -> str:
        return tokens[position] if position < len(tokens) else ""

    def operand() -> str | None:
        nonlocal position
        if peek() == "(":
            position += 1
            inner = alternatives()
            if peek() != ")":
                raise ValueError("missing closing parenthesis")
            position += 1
            return inner
        name = peek()
        if name in {"", ")", "AND", "OR", "WITH"}:
            raise ValueError("licence name expected")
        position += 1
        if peek() == "WITH":
            name = " ".join([name, *tokens[position : position + 2]])
            position += 2
        return name if name in ALLOWED_SPDX else None

    def conjunction() -> str | None:
        nonlocal position
        parts = [operand()]
        while peek() == "AND":
            position += 1
            parts.append(operand())
        return None if None in parts else " AND ".join(parts)

    def alternatives() -> str | None:
        nonlocal position
        choices = [conjunction()]
        while peek() == "OR":
            position += 1
            choices.append(conjunction())
        return next((choice for choice in choices if choice is not None), None)

    try:
        chosen = alternatives()
    except ValueError:
        return None
    return chosen if position >= len(tokens) else None


def is_allowed(expression: str) -> bool:
    """Tell whether a licence expression can be satisfied with licences of ALLOWED_SPDX."""
    return chosen_licence(expression) is not None


KINDS = ("python", "embedded", "frontend", "font", "java", "runtime", "build")
KIND_TITLES = {
    "python": "Bibliothèques Python",
    "embedded": "Composants embarqués dans une bibliothèque Python",
    "frontend": "Bibliothèques et icônes de l'interface",
    "font": "Polices",
    "java": "Bibliothèques Java de l'outil Reprise Money",
    "runtime": "Environnements d'exécution livrés",
    "build": "Outils de construction de l'installateur",
}
# Test tools: the build leaves them out of the installed application (Get-AppRequirements of build.ps1).
_TEST_TOOLS = re.compile(r"^(pytest|playwright)", re.IGNORECASE)
# The platforms the application is shipped for (installer on Windows, Docker image on Linux, application on a Mac).
_PLATFORMS = (
    {"sys_platform": "win32", "platform_system": "Windows", "os_name": "nt", "platform_machine": "AMD64"},
    {"sys_platform": "linux", "platform_system": "Linux", "os_name": "posix", "platform_machine": "x86_64"},
    {"sys_platform": "darwin", "platform_system": "Darwin", "os_name": "posix", "platform_machine": "arm64"},
)


@dataclass(frozen=True)
class Component:
    """One shipped third-party component.

    `kind` is one of KINDS, `spdx` the licence identifier (read, not assumed), `source` where it was
    read, `files` the shipped files the entry covers (frontend assets) or, for kind `embedded`, the
    name of the hosting Python package (a component bundled inside a wheel, not a distribution).
    """

    name: str
    version: str
    kind: str
    spdx: str
    source: str
    files: tuple[str, ...] = ()


@dataclass(frozen=True)
class Bundled:
    """One library compiled or bundled inside a shipped component (`host`, at `host_version`).

    `declared` is the licence expression its author declares, as read in the list named by `source`.
    """

    host: str
    host_version: str
    name: str
    version: str
    declared: str
    source: str


def _declared_licence(component: dict) -> str:
    """Return the licence expression of a CycloneDX component ("" when it declares none)."""
    parts = []
    for item in component.get("licenses") or []:
        licence = item.get("license") or {}
        parts.append(item.get("expression") or licence.get("id") or licence.get("name") or "")
    return " AND ".join(f"({p})" if " OR " in p and len(parts) > 1 else p for p in parts if p)


def collect_rust() -> list[Bundled]:
    """Return the crates listed by the `*.cyclonedx.json` file of every shipped, installed Python package.

    The crates marked "excluded" (used to build the wheel, absent from it) are left out; the others
    are all kept, build helpers included: one line too many does no harm in a licence page.
    """
    found: set[Bundled] = set()
    for package, version in shipped_python_packages(REQUIREMENTS).items():
        if not version:
            continue
        for file in metadata.distribution(package).files or []:
            if file.parent.name != "sboms" or not file.name.endswith(".cyclonedx.json"):
                continue
            listing = json.loads(Path(file.locate()).read_text(encoding="utf-8"))
            for item in listing.get("components", []):
                if item.get("scope") == "excluded":
                    continue
                found.add(Bundled(package, version, item["name"], item.get("version", ""),
                                  _declared_licence(item), f"liste livrée dans {package} ({file.name})"))
    return sorted(found, key=lambda b: (b.host, b.name, b.version))


def collect_npm(lock: Path, host: str) -> list[Bundled]:
    """Return the packages that host brings in, from an npm lock file (version 2 or 3).

    The `@types/` packages hold type declarations only, no code: they are left out. The bundle was
    built by the authors of host with their own lock file, so a version may differ slightly.
    """
    packages = json.loads(lock.read_text(encoding="utf-8"))["packages"]
    host_version = packages[f"node_modules/{host}"]["version"]
    found: set[Bundled] = set()
    for path, item in packages.items():
        name = path.rpartition("node_modules/")[2]
        if not path or name == host or name.startswith("@types/"):
            continue
        declared, source = item.get("license", ""), "registre npm"
        if not declared:
            declared, source = NPM_READ_BY_HAND.get((name, item["version"]), ("", source))
        found.add(Bundled(host, host_version, name, item["version"], declared, source))
    return sorted(found, key=lambda b: (b.name, b.version))


def load_bundled(path: Path) -> list[Bundled]:
    """Load the bundled libraries, in file order."""
    return [Bundled(**item) for item in json.loads(path.read_text(encoding="utf-8"))]


def write_bundled(path: Path, items: list[Bundled]) -> None:
    """Write the bundled libraries, one per line so that a change reads well in a diff."""
    lines = ",\n".join("  " + json.dumps(asdict(item), ensure_ascii=False) for item in items)
    path.write_text(f"[\n{lines}\n]\n", encoding="utf-8", newline="\n")


def _requirement_lines(requirements: Path) -> list[str]:
    """Return the requirement lines of the file that the installed application needs."""
    lines = []
    for raw in requirements.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name = re.split(r"[=<>!~\[; ]", line, maxsplit=1)[0].strip()
        if _TEST_TOOLS.match(name):
            continue
        lines.append(line)
    return lines


def shipped_python_packages(requirements: Path) -> dict[str, str]:
    """Return {canonical name: installed version} of every Python package the application ships.

    Starts from the requirements file minus the test tools (same rule as `Get-AppRequirements` in
    build.ps1), then follows `importlib.metadata.requires` to a fixed point. Markers are evaluated
    for each shipped platform and the extras that were asked for are followed (`uvicorn[standard]`).
    A package of another platform is absent from this environment: it is returned with
    the version "" and its own dependencies are not followed.
    """
    base_env = default_environment()
    shipped: dict[str, str] = {}
    queue: list[tuple[str, frozenset[str]]] = []
    for line in _requirement_lines(requirements):
        req = Requirement(line)
        queue.append((canonicalize_name(req.name), frozenset(canonicalize_name(e) for e in req.extras)))
    seen: set[tuple[str, frozenset[str]]] = set()
    while queue:
        name, extras = queue.pop()
        if (name, extras) in seen:
            continue
        seen.add((name, extras))
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            shipped.setdefault(name, "")
            continue
        shipped[name] = dist.version
        for text in dist.requires or []:
            dep = Requirement(text)
            wanted = False
            for platform_env in _PLATFORMS:
                env = {**base_env, **platform_env}
                if dep.marker is None:
                    wanted = True
                    break
                for extra in extras or {""}:
                    if dep.marker.evaluate({**env, "extra": extra}):
                        wanted = True
                        break
                if wanted:
                    break
            if wanted:
                queue.append((canonicalize_name(dep.name), frozenset(canonicalize_name(e) for e in dep.extras)))
    return dict(sorted(shipped.items()))


def load_inventory(path: Path) -> list[Component]:
    """Load the inventory JSON file into a list of Component, in file order."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return [
        Component(
            name=item["name"],
            version=item["version"],
            kind=item["kind"],
            spdx=item["spdx"],
            source=item["source"],
            files=tuple(item.get("files", ())),
        )
        for item in data
    ]


def _cell(text: str) -> str:
    """Make a text safe inside a Markdown table cell."""
    return text.replace("|", "/").replace("\n", " ")


def refused(components: list[Component], bundled: list[Bundled]) -> list[str]:
    """Return "name (licence)" for everything whose licence cannot be satisfied with ALLOWED_SPDX."""
    out = [f"{c.name} ({c.spdx})" for c in components if not is_allowed(c.spdx)]
    return out + [f"{b.name}, dans {b.host} ({b.declared or 'aucune licence déclarée'})" for b in bundled if not is_allowed(b.declared)]


def render_markdown(components: list[Component], bundled: list[Bundled]) -> str:
    """Render the licence page: one table per kind, the bundled libraries, then the verdict.

    No date, so the page is stable. The verdict names what stands in the way, if anything does.
    """
    out = ["# Licences des composants tiers", ""]
    out.append(
        "Liste des composants de tiers livrés avec NovaCompte, avec la licence de chacun et l'endroit "
        "où elle a été lue. Page générée par `packaging/third_party.py` à partir de "
        "`packaging/licences_tierces.json`."
    )
    out.append("")
    for kind in KINDS:
        rows = sorted((c for c in components if c.kind == kind), key=lambda c: c.name.lower())
        if not rows:
            continue
        out += [f"## {KIND_TITLES[kind]}", "", "| Nom | Version | Licence | Licence lue dans |", "| --- | --- | --- | --- |"]
        for c in rows:
            out.append(f"| {_cell(c.name)} | {_cell(c.version)} | {_cell(c.spdx)} | {_cell(c.source)} |")
        out.append("")
    out += [
        "## Bibliothèques contenues dans un composant",
        "",
        "Les listes Rust viennent des paquets Python installés sous Windows ; ceux de Linux peuvent "
        "contenir quelques bibliothèques de système en plus ou en moins. Quand un auteur laisse le "
        "choix entre plusieurs licences, la colonne « Licence retenue » dit laquelle s'applique ici.",
        "",
    ]
    for host in sorted({b.host for b in bundled}):
        rows = [b for b in bundled if b.host == host]
        main_source = Counter(b.source for b in rows).most_common(1)[0][0]
        others = "".join(f" Pour {b.name} : {b.source}." for b in rows if b.source != main_source)
        out += [f"### Dans {host} {rows[0].host_version}", "", f"Source : {main_source}.{others}", ""]
        out += ["| Nom | Version | Licence déclarée | Licence retenue |", "| --- | --- | --- | --- |"]
        for b in rows:
            chosen = chosen_licence(b.declared) or "**à régler**"
            out.append(f"| {_cell(b.name)} | {_cell(b.version)} | {_cell(b.declared or 'non déclarée')} | {_cell(chosen)} |")
        out.append("")
    blocking = refused(components, bundled)
    out += ["## Verdict", ""]
    if blocking:
        out.append("**À régler avant toute diffusion sous AGPL-3.0** : " + " ; ".join(blocking) + ".")
    else:
        out.append("Toutes les licences relevées permettent une diffusion du logiciel sous AGPL-3.0.")
    out.append("")
    return "\n".join(out)


def check(components: list[Component], bundled: list[Bundled]) -> list[str]:
    """Return the drift problems of the inventory, each one naming the component; empty when all good.

    Versions are compared with the installed packages: an upgrade may change a licence, so the entry
    has to be read again. A Linux-only package is not installed on Windows and is not compared.
    """
    problems: list[str] = []
    shipped = shipped_python_packages(REQUIREMENTS)
    entries = {canonicalize_name(c.name) for c in components if c.kind == "python"}
    problems += [f"{n}: paquet Python livré sans entrée" for n in sorted(set(shipped) - entries)]
    problems += [f"{n}: entrée Python sans paquet livré" for n in sorted(entries - set(shipped))]
    for c in components:
        installed = shipped.get(canonicalize_name(c.name), "") if c.kind == "python" else ""
        if installed and c.version and c.version != installed:
            problems.append(f"{c.name}: version {c.version} dans l'inventaire, {installed} installée (relire la licence)")
    problems += [f"{item}: licence hors de ALLOWED_SPDX" for item in refused(components, bundled)]
    versions = {**shipped, **{c.name.lower(): c.version for c in components if c.kind == "frontend"}}
    for host, version in sorted({(b.host, b.host_version) for b in bundled}):
        if versions.get(host) != version:
            problems.append(f"{host}: bibliothèques relevées pour {version}, {versions.get(host)} livrée (lancer --collect)")
    if [b for b in bundled if b.host != NPM_HOST] != collect_rust():
        problems.append(f"{BUNDLED.name}: bibliothèques Rust périmées (lancer --collect)")
    problems += [
        f"{c.name}: paquet hôte {host!r} inconnu"
        for c in components
        if c.kind == "embedded"
        for host in c.files
        if canonicalize_name(host) not in entries
    ]
    problems += [f"{c.name}: source de la licence manquante" for c in components if not c.source.strip()]
    assets = {p.relative_to(ROOT).as_posix() for p in ASSETS.rglob("*") if p.suffix in {".js", ".woff2"}}
    listed = {f for c in components if c.kind != "embedded" for f in c.files}
    problems += [f"{f}: fichier de l'interface sans entrée" for f in sorted(assets - listed)]
    if not PAGE.is_file() or PAGE.read_text(encoding="utf-8") != render_markdown(components, bundled):
        problems.append(f"{PAGE.name}: page périmée (lancer third_party.py --write)")
    return problems


def compare_site_packages(components: list[Component], folder: Path) -> list[str]:
    """Return the differences between the inventory and the packages installed in folder.

    The folder is the one a Windows build ships, so an inventory entry without a package there is
    not a problem (Linux-only packages); an unlisted package or another version is one. A folder
    without any package is a problem too: the check would otherwise approve an empty build.
    """
    listed = {canonicalize_name(c.name): c.version for c in components if c.kind == "python"}
    installed = {canonicalize_name(d.name): d.version for d in metadata.distributions(path=[str(folder)])}
    if not installed:
        return [f"{folder}: aucun paquet Python trouvé"]
    problems = [f"{n}: paquet livré sans entrée" for n in sorted(set(installed) - set(listed))]
    return problems + [
        f"{n}: version {listed[n]} dans l'inventaire, {v} livrée (relire la licence)"
        for n, v in sorted(installed.items())
        if n in listed and listed[n] != v
    ]


def main(argv: list[str] | None = None) -> int:
    """Write the page, check the inventory or collect the bundled libraries; see the module docstring."""
    parser = argparse.ArgumentParser(description="Inventaire des licences tierces")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="écrit la page LICENCES-TIERCES.md")
    group.add_argument("--check", action="store_true", help="rend 1 si l'inventaire a dérivé")
    group.add_argument("--compare", type=Path, metavar="DOSSIER", help="compare seulement un dossier de bibliothèques")
    group.add_argument("--collect", action="store_true", help="relève les bibliothèques embarquées")
    parser.add_argument("--npm-lock", type=Path, help="fichier package-lock.json de Mermaid (avec --collect)")
    parser.add_argument("--site-packages", type=Path, help="dossier de bibliothèques à comparer (avec --check)")
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return 2
    components = load_inventory(INVENTORY)
    if args.collect:
        kept = load_bundled(BUNDLED) if BUNDLED.is_file() else []
        npm = collect_npm(args.npm_lock, NPM_HOST) if args.npm_lock else [b for b in kept if b.host == NPM_HOST]
        items = collect_rust() + npm
        write_bundled(BUNDLED, items)
        print(f"Bibliothèques embarquées relevées : {len(items)} (lancer ensuite --write)")
        return 0
    bundled = load_bundled(BUNDLED)
    if args.write:
        PAGE.write_text(render_markdown(components, bundled), encoding="utf-8", newline="\n")
        print(f"Page écrite : {PAGE} ({len(components)} composants)")
        return 0
    problems = [] if args.compare else check(components, bundled)
    if args.compare:
        problems = compare_site_packages(components, args.compare)
    elif args.site_packages:
        problems += compare_site_packages(components, args.site_packages)
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

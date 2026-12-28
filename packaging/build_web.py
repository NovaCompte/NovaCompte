"""Build the web package of NovaCompte: one zip to hand to someone who runs it at home under Docker.

Usage:
    python packaging/build_web.py                       package HEAD under its own VERSION
    python packaging/build_web.py --ref v3.0.0          package another commit, branch or tag
    python packaging/build_web.py --version 3.0.0-beta.16
    python packaging/build_web.py --out-dir D:\\sorties  write <out-dir>\\dist\\NovaCompte-Web-<version>.zip

The zip holds one folder, NovaCompte-Web-<version>:
    INSTALLATION.md   the procedure (docs/installation-web.md)
    compose.yaml      builds the image from app/ and runs it (packaging/web/compose.yaml)
    .env.example      optional settings (packaging/web/.env.example)
    app/              the Dockerfile and the program files it copies

The image is built on the recipient's machine ("docker compose up -d --build"): the zip stays
small and suits any processor, where a saved image would weigh hundreds of megabytes and fit one
architecture only.

Like packaging/build.ps1, everything shipped comes from the commit (git archive), never from the
working tree, and the staged folder goes through packaging/check_clean.py before it is zipped:
no database, key file, bank statement or tracking document can leave with it. The output lands
outside the repository (%LOCALAPPDATA%\\NewMoney-build\\dist), a beta version excepted, which
joins the other betas in dist\\beta of this checkout (ignored by git).
"""

import argparse
import datetime as dt
import hashlib
import importlib.util
import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# What the Dockerfile needs in its build context: itself, its ignore list and every COPY source.
# tests/test_packaging_web.py fails when the Dockerfile copies something this list leaves out.
APP_FILES = (
    "Dockerfile",
    ".dockerignore",
    "requirements.txt",
    "constraints.txt",
    "backend",
    "frontend",
    "VERSION",
    "README.md",
    "LICENSE",
    "docs/demarrage.md",
    "docs/guide-utilisateur.md",
    "docs/architecture.md",
    "docs/developpeur.md",
    "docs/en/demarrage.md",
    "docs/en/guide-utilisateur.md",
    "tools/mny/MnyExtract.java",
    "packaging/licenses",
)
# Files placed at the top of the package, next to app/: repository path, name in the package.
TOP_FILES = (
    ("docs/installation-web.md", "INSTALLATION.md"),
    ("docs/en/installation-web.md", "INSTALLATION.en.md"),
    ("packaging/web/compose.yaml", "compose.yaml"),
    ("packaging/web/.env.example", ".env.example"),
)
VERSION_PLACEHOLDER = "@VERSION@"
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(-[0-9A-Za-z.]+)?$")


class BuildError(Exception):
    """A problem that stops the build, with a French message for the console."""


def _git(repo: Path, *args: str) -> bytes:
    """Run git in repo and return its standard output; raise BuildError when it fails."""
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, stdin=subprocess.DEVNULL)
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise BuildError(f"git {' '.join(args)} : échec (code {result.returncode}). {detail}")
    return result.stdout


def _load_check_clean():
    """Import packaging/check_clean.py of this checkout (packaging is a folder of build files, not a package)."""
    spec = importlib.util.spec_from_file_location("check_clean", Path(__file__).with_name("check_clean.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def export_ref(repo: Path, ref: str, entries: list[str], destination: Path) -> None:
    """Extract the files of commit ref under entries into destination, keeping their paths.

    core.autocrlf is switched off for the export: on Windows git archive would otherwise turn
    every line ending into CRLF, and these files are read by Linux in the container.
    """
    data = _git(repo, "-c", "core.autocrlf=false", "archive", "--format=tar", ref, "--", *entries)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(destination, filter="data")


def uncommitted(repo: Path, ref: str, entries: list[str]) -> list[str]:
    """Return the shipped files that differ from ref in the working tree, or are not tracked: they are not packaged."""
    changed = _git(repo, "diff", "--name-only", "-z", ref, "--", *entries)
    untracked = _git(repo, "ls-files", "--others", "--exclude-standard", "-z", "--", *entries)
    names = (changed + untracked).decode("utf-8", "replace").split("\0")
    return sorted({name for name in names if name})


def resolve_version(requested: str | None, source: Path) -> str:
    """Return the version of the package: the requested one when given (checked), else the VERSION file of the commit."""
    if requested:
        if not VERSION_RE.match(requested):
            raise BuildError(f"Version invalide : {requested} (attendu par exemple 3.0.0 ou 3.0.0-beta.16).")
        return requested
    return (source / "VERSION").read_text(encoding="utf-8").strip()


def stage(repo: Path, ref: str, requested_version: str | None, work: Path) -> tuple[Path, str]:
    """Lay the package out under work and return its folder and its version.

    The compose file receives the version as the tag of the image, and app/VERSION is rewritten
    when a version is requested, so that the application shows the number of the package.
    """
    source = work / "source"
    source.mkdir()
    export_ref(repo, ref, [*APP_FILES, *(path for path, _ in TOP_FILES)], source)
    version = resolve_version(requested_version, source)

    package = work / f"NovaCompte-Web-{version}"
    app = package / "app"
    for entry in APP_FILES:
        origin = source / entry
        if not origin.exists():
            raise BuildError(f"Aucun fichier suivi par git pour {entry} dans {ref}.")
        target = app / entry
        target.parent.mkdir(parents=True, exist_ok=True)
        origin.rename(target)
    (app / "VERSION").write_text(version + "\n", encoding="utf-8", newline="\n")
    for path, name in TOP_FILES:
        origin = source / path
        if not origin.exists():
            raise BuildError(f"Aucun fichier suivi par git pour {path} dans {ref}.")
        text = origin.read_text(encoding="utf-8").replace(VERSION_PLACEHOLDER, version)
        (package / name).write_text(text, encoding="utf-8", newline="\n")
    return package, version


def assert_clean(package: Path) -> None:
    """Stop the build when the package holds personal data or unshipped files (packaging/check_clean.py).

    The check runs twice: on the package, and on app/ alone, because its rules about the
    application code (compiled files, data folders at the root) look at the first path segment.
    """
    check_clean = _load_check_clean()
    found = [str(package / name) for name in check_clean.find_forbidden(package)]
    found += [str(package / "app" / name) for name in check_clean.find_forbidden(package / "app")]
    if found:
        listing = "\n".join(f"  {path}" for path in sorted(set(found)))
        raise BuildError(f"Le paquet n'est pas vierge, construction arrêtée :\n{listing}")


def write_zip(package: Path, destination: Path) -> None:
    """Zip package as the top folder of the archive, entries sorted and named with forward slashes."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        destination.unlink()
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for file in sorted(path for path in package.rglob("*") if path.is_file()):
            archive.write(file, f"{package.name}/{file.relative_to(package).as_posix()}")


def write_sha256(path: Path) -> str:
    """Write <file>.sha256 ("<hash>  <name>", the sha256sum format) and return that line."""
    line = f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}"
    Path(f"{path}.sha256").write_text(line + "\n", encoding="ascii", newline="\n")
    return line


def default_dist(repo: Path, version: str, out_dir: Path | None) -> Path:
    """Return the output folder: <out-dir>\\dist when given, else outside the repository, betas in dist\\beta of the checkout."""
    if out_dir is not None:
        return out_dir / "dist"
    if "-beta" in version:
        return repo / "dist" / "beta"
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / ".cache"
    return root / "NewMoney-build" / "dist"


def build(repo: Path = REPO_ROOT, ref: str = "HEAD", version: str | None = None, out_dir: Path | None = None) -> Path:
    """Build NovaCompte-Web-<version>.zip (and its .sha256) from commit ref and return the path of the zip."""
    with tempfile.TemporaryDirectory(prefix="newmoney-web-") as work:
        package, version = stage(repo, ref, version, Path(work))
        assert_clean(package)
        destination = default_dist(repo, version, out_dir) / f"{package.name}.zip"
        write_zip(package, destination)
    write_sha256(destination)
    return destination


def _mark_delivery(repo: Path, commit: str, version: str) -> None:
    """Move the local tag deploye/web to the packaged commit; never fails the build.

    The tag is local, never pushed: git log deploye/web..main lists what the last package lacks.
    """
    note = f"{version}, construit le {dt.date.today():%d/%m/%Y}"
    try:
        subprocess.run(
            ["git", "-C", str(repo), "tag", "-f", "-a", "deploye/web", "-m", note, commit],
            check=True, capture_output=True, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"Repère deploye/web non posé : {error}")


def main(argv: list[str] | None = None) -> int:
    """Command line: build the package, warn about uncommitted files, mark the delivery. Returns the exit code."""
    parser = argparse.ArgumentParser(description="Construit le paquet web de NovaCompte (zip à installer sous Docker).")
    parser.add_argument("--ref", default="HEAD", help="commit, branche ou tag à empaqueter (défaut HEAD)")
    parser.add_argument("--version", help="numéro donné au paquet (défaut : le fichier VERSION du commit)")
    parser.add_argument("--out-dir", type=Path, help="racine des sorties : le zip va dans <out-dir>\\dist")
    args = parser.parse_args(argv)
    try:
        commit = _git(REPO_ROOT, "rev-parse", "--short", f"{args.ref}^{{commit}}").decode().strip()
        print(f"Commit empaqueté : {commit}")
        skipped = uncommitted(REPO_ROOT, args.ref, [*APP_FILES, *(path for path, _ in TOP_FILES)])
        if skipped:
            print(f"Attention : {len(skipped)} fichier(s) différent(s) de {args.ref} ne sont PAS livrés (commitez-les d'abord) :")
            for name in skipped:
                print(f"  {name}")
        destination = build(REPO_ROOT, args.ref, args.version, args.out_dir)
    except BuildError as error:
        print(error, file=sys.stderr)
        return 1
    version = destination.stem.removeprefix("NovaCompte-Web-")
    _mark_delivery(REPO_ROOT, commit, version)
    print(Path(f"{destination}.sha256").read_text(encoding="ascii").strip())
    print(f"Paquet web construit : {destination} ({destination.stat().st_size / 1_048_576:.1f} Mo)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

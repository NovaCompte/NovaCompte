"""Build the Docker image of NovaCompte from a commit, and name the tags it is published under.

Usage:
    python packaging/build_image.py --image novacompte:essai              the current commit
    python packaging/build_image.py --image novacompte:essai --ref v3.4.0 a published version
    python packaging/build_image.py --tags v3.4.0                         only print the public tags

.github/workflows/image.yml runs it on GitHub for each version tag; the same command works on any
computer with Docker. Like the web package (build_web.py, whose file list and checks are reused),
everything comes from the commit, never from the working tree, and personal data stops the build.

A tag vX.Y.Z must be put on a commit whose VERSION file says X.Y.Z. A test version (vX.Y.Z-beta.N) is
built from a commit that still says X.Y.Z-dev: the number of the tag is written in the image instead.
"""

import argparse
import importlib.util
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SOURCE_URL = "https://github.com/novacompte/novacompte"
STABLE_RE = re.compile(r"^\d+\.\d+\.\d+$")


def _load_build_web():
    """Import packaging/build_web.py (packaging is a folder of build files, not a package)."""
    spec = importlib.util.spec_from_file_location("build_web", Path(__file__).with_name("build_web.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_web = _load_build_web()
BuildError = build_web.BuildError


def tag_version(tag: str) -> str:
    """Return the version named by a git tag (v3.4.0 gives 3.4.0); raise BuildError for any other name."""
    if not tag.startswith("v") or not build_web.VERSION_RE.match(tag[1:]):
        raise BuildError(f"Repère de version invalide : {tag} (attendu par exemple v3.4.0 ou v3.4.0-beta.1).")
    return tag[1:]


def public_tags(version: str, git_tags: list[str]) -> list[str]:
    """Return the tags of the published image: the version, plus "latest" for the newest stable version.

    git_tags lists the version tags of the repository. A test version never becomes "latest", nor does
    an older version published again or corrected after a newer one came out.
    """
    if not STABLE_RE.match(version):
        return [version]
    stable = [tag[1:] for tag in git_tags if tag.startswith("v") and STABLE_RE.match(tag[1:])]
    newest = max([version, *stable], key=lambda number: tuple(int(part) for part in number.split(".")))
    return [version, "latest"] if newest == version else [version]


def stage(repo: Path, ref: str, work: Path) -> str:
    """Lay the files of commit ref out in work (an empty folder), checked, and return their version."""
    build_web.export_ref(repo, ref, list(build_web.APP_FILES), work)
    version = (work / "VERSION").read_text(encoding="utf-8").strip()
    if ref.startswith("v") and build_web.VERSION_RE.match(ref[1:]):
        wanted = tag_version(ref)
        if STABLE_RE.match(wanted) and version != wanted:
            raise BuildError(f"Le repère {ref} vise un commit dont le fichier VERSION dit {version}.")
        version = wanted
        (work / "VERSION").write_text(version + "\n", encoding="utf-8", newline="\n")
    build_web.assert_clean(work)
    return version


def docker_command(image: str, version: str, commit: str, context: Path) -> list[str]:
    """Return the docker build command. The source label is what ties the image to its GitHub repository."""
    labels = {
        "source": SOURCE_URL,
        "version": version,
        "revision": commit,
        "title": "NovaCompte",
        "description": "Comptes personnels chez soi, successeur de Microsoft Money.",
        "licenses": "AGPL-3.0",
    }
    command = ["docker", "build", "--pull", "--tag", image]
    for name, value in labels.items():
        command += ["--label", f"org.opencontainers.image.{name}={value}"]
    return [*command, str(context)]


def build(image: str, ref: str = "HEAD", repo: Path = build_web.REPO_ROOT) -> str:
    """Build the image from commit ref under the name image and return its version."""
    commit = build_web._git(repo, "rev-parse", f"{ref}^{{commit}}").decode().strip()
    with tempfile.TemporaryDirectory(prefix="novacompte-image-") as work:
        version = stage(repo, ref, Path(work))
        if subprocess.run(docker_command(image, version, commit, Path(work))).returncode != 0:
            raise BuildError("La construction de l'image a échoué (voir les messages de Docker).")
    return version


def main(argv: list[str] | None = None) -> int:
    """Command line: build the image, or print the public tags of a version. Returns the exit code."""
    parser = argparse.ArgumentParser(description="Construit l'image Docker de NovaCompte depuis un commit.")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--image", help="nom de l'image à construire, par exemple novacompte:essai")
    action.add_argument("--tags", metavar="REPÈRE", help="affiche les étiquettes publiques d'une version, sans construire")
    parser.add_argument("--ref", default="HEAD", help="commit, branche ou repère à construire (défaut HEAD)")
    args = parser.parse_args(argv)
    try:
        if args.tags:
            git_tags = build_web._git(build_web.REPO_ROOT, "tag", "--list", "v*").decode().split()
            print("\n".join(public_tags(tag_version(args.tags), git_tags)))
        else:
            print(f"Image construite : {args.image}, version {build(args.image, args.ref)}")
    except BuildError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Published Docker image (packaging/build_image.py, .github/workflows/image.yml), without Docker.

Building and trying the image needs Docker: packaging/docker/check_image.py does it, on GitHub for each
version and by hand on a computer.
"""

import importlib.util
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = (ROOT / ".github" / "workflows" / "image.yml").read_text(encoding="utf-8")

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not available")


def _load_build_image():
    """Import packaging/build_image.py (packaging is a folder of build files, not a package)."""
    spec = importlib.util.spec_from_file_location("build_image", ROOT / "packaging" / "build_image.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_image = _load_build_image()


@pytest.mark.parametrize(
    "version, git_tags, expected",
    [
        ("3.4.0", ["v3.3.0", "v3.4.0"], ["3.4.0", "latest"]),
        ("3.10.0", ["v3.9.0", "v3.10.0"], ["3.10.0", "latest"]),  # numbers, not text
        ("3.3.1", ["v3.3.1", "v3.4.0"], ["3.3.1"]),  # an older version corrected afterwards
        ("3.4.0", ["v3.4.0", "v3.5.0-beta.1"], ["3.4.0", "latest"]),
        ("3.5.0-beta.1", ["v3.4.0", "v3.5.0-beta.1"], ["3.5.0-beta.1"]),
        ("3.4.0", [], ["3.4.0", "latest"]),
    ],
)
def test_latest_is_the_newest_stable_version(version, git_tags, expected):
    assert build_image.public_tags(version, git_tags) == expected


@pytest.mark.parametrize("tag", ["3.4.0", "v3.4", "vitrine", "v3.4.0; rm -rf /", ""])
def test_a_name_that_is_not_a_version_is_refused(tag):
    with pytest.raises(build_image.BuildError):
        build_image.tag_version(tag)


@pytest.fixture
def repo(tmp_path):
    """A scratch repository that holds every file of the image and says 9.9.0."""
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    for entry in build_image.build_web.APP_FILES:
        file = root / entry if "." in entry or entry in ("Dockerfile", "VERSION", "LICENSE") else root / entry / "file.txt"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("9.9.0\n", encoding="utf-8", newline="\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    return root


def _git(repo: Path, *args: str) -> None:
    """Run git in the scratch repository with a throwaway identity."""
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        check=True, capture_output=True,
    )


def _stage(repo: Path, ref: str, work: Path) -> tuple[str, str]:
    """Stage ref in work and return the version announced and the one the application would show."""
    work.mkdir()
    return build_image.stage(repo, ref, work), (work / "VERSION").read_text(encoding="utf-8").strip()


@needs_git
def test_the_image_takes_the_number_of_a_test_tag_and_refuses_a_wrong_stable_one(repo, tmp_path):
    for tag in ("v9.9.0", "v9.9.0-beta.2", "v9.8.0"):
        _git(repo, "tag", tag)
    assert _stage(repo, "HEAD", tmp_path / "a") == ("9.9.0", "9.9.0")
    assert _stage(repo, "v9.9.0", tmp_path / "b") == ("9.9.0", "9.9.0")
    assert _stage(repo, "v9.9.0-beta.2", tmp_path / "c") == ("9.9.0-beta.2", "9.9.0-beta.2")
    with pytest.raises(build_image.BuildError):
        _stage(repo, "v9.8.0", tmp_path / "d")


@needs_git
def test_personal_data_stops_the_build(repo, tmp_path):
    (repo / "backend" / "newmoney.db").write_text("not a real base", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "oops")
    with pytest.raises(build_image.BuildError, match="newmoney.db"):
        _stage(repo, "HEAD", tmp_path / "work")


def test_the_image_names_its_repository():
    """GitHub ties the package to the repository through this label."""
    command = build_image.docker_command("x:essai", "9.9.0", "abc", Path("ctx"))
    assert "org.opencontainers.image.source=https://github.com/novacompte/novacompte" in command
    assert "org.opencontainers.image.version=9.9.0" in command
    assert command[-1] == "ctx"


def test_the_workflow_only_uses_actions_of_github():
    """The job holds a token that can publish: no action written by somebody else runs next to it."""
    assert set(re.findall(r"uses: ([^/\s]+)/", WORKFLOW)) == {"actions"}


def test_the_workflow_tries_the_image_before_sending_it():
    assert WORKFLOW.index("check_image.py") < WORKFLOW.index("docker push")
    assert "needs: image" in WORKFLOW


def test_the_workflow_never_pastes_the_typed_tag_in_a_command():
    """The tag typed by hand reaches the commands as a variable only, never as text of the script."""
    assert re.findall(r"\$\{\{[^}]*inputs\.tag[^}]*\}\}", WORKFLOW) == ["${{ github.event_name == 'push' && github.ref_name || inputs.tag }}"]


def test_the_workflow_and_the_compose_file_name_the_same_image():
    image = re.search(r"(?m)^  IMAGE: (\S+)$", WORKFLOW).group(1)
    assert image == image.lower()  # a registry refuses capitals
    assert f"image: {image}:" in (ROOT / "packaging" / "docker" / "compose.yaml").read_text(encoding="utf-8")

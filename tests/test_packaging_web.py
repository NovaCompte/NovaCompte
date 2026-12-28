"""Web package (packaging/build_web.py): the zip handed to someone who runs NovaCompte under Docker.

The package is built here from a scratch repository, so the tests do not depend on what is
committed in the real one; the checks of the real templates and of the Dockerfile read the files.
Docker itself is never needed: building the image is tried by hand.
"""

import fnmatch
import importlib.util
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PACKAGING_DIR = ROOT / "packaging"

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not available")


def _load_build_web():
    """Import packaging/build_web.py (packaging is a folder of build files, not a package)."""
    spec = importlib.util.spec_from_file_location("build_web", PACKAGING_DIR / "build_web.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_web = _load_build_web()


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")


def _git(repo: Path, *args: str) -> None:
    """Run git in the scratch repository with a throwaway identity and no line-ending conversion."""
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", "core.autocrlf=false", *args],
        check=True, capture_output=True,
    )


@pytest.fixture
def repo(tmp_path):
    """A committed scratch repository with every file the package ships, plus private files that must stay out."""
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    _write(root / "Dockerfile", "FROM scratch\nCOPY backend ./backend\n")
    _write(root / ".dockerignore", "data\n")
    _write(root / "requirements.txt", "fastapi==0.115.0\n")
    _write(root / "constraints.txt", "starlette==0.38.6\n")
    _write(root / "backend" / "main.py", "committed\n")
    _write(root / "frontend" / "index.html", "<html></html>\n")
    _write(root / "VERSION", "9.9.9-dev\n")
    _write(root / "README.md", "# NovaCompte\n")
    _write(root / "LICENSE", "licence\n")
    for name in ("demarrage.md", "guide-utilisateur.md", "architecture.md", "developpeur.md"):
        _write(root / "docs" / name, f"# {name}\n")
    for name in ("demarrage.md", "guide-utilisateur.md", "installation-web.md"):
        _write(root / "docs" / "en" / name, f"# {name}, English\n")
    _write(root / "tools" / "mny" / "MnyExtract.java", "class MnyExtract {}\n")
    _write(root / "packaging" / "licenses" / "NOTICE.txt", "licences\n")
    _write(root / "docs" / "installation-web.md", "# Installer\n")
    _write(root / "docs" / "suivi" / "backlog.md", "private tracking\n")
    _write(root / "packaging" / "web" / "compose.yaml", "services:\n  newmoney:\n    image: newmoney:@VERSION@\n")
    _write(root / "packaging" / "web" / ".env.example", "#NEWMONEY_PORT=8000\n")
    _write(root / "tests" / "test_x.py", "not shipped\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    return root


def _names(zip_path: Path) -> set[str]:
    with zipfile.ZipFile(zip_path) as archive:
        return set(archive.namelist())


def _read(zip_path: Path, name: str) -> str:
    with zipfile.ZipFile(zip_path) as archive:
        return archive.read(name).decode("utf-8")


@needs_git
def test_package_layout_and_version(repo, tmp_path):
    """The zip holds one folder named after the version: procedure, compose, settings example and app/."""
    out = tmp_path / "out"
    zip_path = build_web.build(repo, "HEAD", None, out)

    assert zip_path == out / "dist" / "NovaCompte-Web-9.9.9-dev.zip"
    top = "NovaCompte-Web-9.9.9-dev/"
    assert _names(zip_path) == {
        top + "INSTALLATION.md", top + "INSTALLATION.en.md", top + "compose.yaml", top + ".env.example",
        top + "app/Dockerfile", top + "app/.dockerignore", top + "app/requirements.txt", top + "app/constraints.txt",
        top + "app/backend/main.py", top + "app/frontend/index.html", top + "app/VERSION", top + "app/README.md", top + "app/LICENSE",
        top + "app/docs/demarrage.md", top + "app/docs/guide-utilisateur.md", top + "app/docs/architecture.md", top + "app/docs/developpeur.md",
        top + "app/docs/en/demarrage.md", top + "app/docs/en/guide-utilisateur.md",
        top + "app/tools/mny/MnyExtract.java", top + "app/packaging/licenses/NOTICE.txt",
    }
    assert "newmoney:9.9.9-dev" in _read(zip_path, top + "compose.yaml")
    assert _read(zip_path, top + "INSTALLATION.md") == "# Installer\n"


@needs_git
def test_requested_version_names_the_package_the_image_and_the_application(repo, tmp_path):
    zip_path = build_web.build(repo, "HEAD", "1.2.3-beta.4", tmp_path / "out")

    top = "NovaCompte-Web-1.2.3-beta.4/"
    assert zip_path.name == "NovaCompte-Web-1.2.3-beta.4.zip"
    assert _read(zip_path, top + "app/VERSION") == "1.2.3-beta.4\n"
    assert "newmoney:1.2.3-beta.4" in _read(zip_path, top + "compose.yaml")


@needs_git
def test_invalid_version_is_refused(repo, tmp_path):
    with pytest.raises(build_web.BuildError):
        build_web.build(repo, "HEAD", "version deux", tmp_path / "out")


@needs_git
def test_package_ships_the_commit_not_the_working_tree(repo, tmp_path):
    """A file being edited or not yet tracked stays out, and the command line can name it."""
    _write(repo / "backend" / "main.py", "half-written\n")
    _write(repo / "backend" / "new.py", "untracked\n")

    zip_path = build_web.build(repo, "HEAD", None, tmp_path / "out")

    top = "NovaCompte-Web-9.9.9-dev/"
    assert _read(zip_path, top + "app/backend/main.py") == "committed\n"
    assert top + "app/backend/new.py" not in _names(zip_path)
    assert build_web.uncommitted(repo, "HEAD", ["backend", "VERSION"]) == ["backend/main.py", "backend/new.py"]


@needs_git
def test_text_files_keep_unix_line_endings(repo, tmp_path):
    """The files are read by Linux in the container: no CRLF, whatever core.autocrlf says on this PC."""
    _git(repo, "config", "core.autocrlf", "true")

    zip_path = build_web.build(repo, "HEAD", None, tmp_path / "out")

    with zipfile.ZipFile(zip_path) as archive:
        for name in archive.namelist():
            assert b"\r\n" not in archive.read(name), name


@needs_git
def test_personal_data_stops_the_build(repo, tmp_path):
    """A database committed by mistake under a shipped folder fails the build (packaging/check_clean.py)."""
    _write(repo / "backend" / "newmoney.db", "not a real base\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "oops")

    with pytest.raises(build_web.BuildError) as error:
        build_web.build(repo, "HEAD", None, tmp_path / "out")

    assert "newmoney.db" in str(error.value)
    assert not (tmp_path / "out" / "dist").exists()


@needs_git
def test_missing_shipped_file_is_reported(repo, tmp_path):
    _git(repo, "rm", "-q", "docs/installation-web.md")
    _git(repo, "commit", "-q", "-m", "no procedure")

    with pytest.raises(build_web.BuildError):
        build_web.build(repo, "HEAD", None, tmp_path / "out")


@needs_git
def test_checksum_file_matches_the_zip(repo, tmp_path):
    import hashlib

    zip_path = build_web.build(repo, "HEAD", None, tmp_path / "out")

    line = Path(f"{zip_path}.sha256").read_text(encoding="ascii")
    assert line == f"{hashlib.sha256(zip_path.read_bytes()).hexdigest()}  {zip_path.name}\n"


def test_beta_goes_to_dist_beta_of_the_checkout_and_the_rest_outside(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    repo = tmp_path / "repo"

    assert build_web.default_dist(repo, "3.0.0-beta.16", None) == repo / "dist" / "beta"
    assert build_web.default_dist(repo, "3.0.0", None) == tmp_path / "local" / "NewMoney-build" / "dist"
    assert build_web.default_dist(repo, "3.0.0-beta.16", tmp_path / "x") == tmp_path / "x" / "dist"


def test_app_files_cover_every_copy_of_the_dockerfile():
    """Whatever the Dockerfile copies must be in the package, or the image cannot be built from the zip."""
    sources: set[str] = set()
    for line in (ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines():
        # COPY --from=<stage> reads another stage, not the build context.
        if line.startswith("COPY ") and "--from=" not in line:
            sources.update(line.split()[1:-1])
    assert sources, "no COPY line found in the Dockerfile"
    assert sources <= set(build_web.APP_FILES), sources - set(build_web.APP_FILES)
    assert {"Dockerfile", ".dockerignore"} <= set(build_web.APP_FILES)
    assert {"tools/mny/MnyExtract.java", "packaging/licenses"} <= sources


def _dockerfile() -> str:
    return (ROOT / "Dockerfile").read_text(encoding="utf-8")


def _money_stage() -> str:
    """The text of the Dockerfile stage named money (up to the next FROM)."""
    text = _dockerfile()
    start = re.search(r"(?m)^FROM eclipse-temurin:\S+ AS money$", text).start()
    end = text.find("\nFROM ", start + 1)
    return text[start:] if end < 0 else text[start:end]


def test_dockerfile_builds_the_money_runtime_in_a_stage():
    """A JDK stage compiles MnyExtract, builds the reduced JRE with the module list of build.ps1, and the image copies it."""
    stage = _money_stage()
    assert re.search(r"(?m)^FROM eclipse-temurin:21\.0\.\d+_\d+-jdk\S* AS money$", stage)
    assert "eclipse-temurin:21-jdk" not in stage
    assert '--module-path "$JAVA_HOME/jmods"' in stage
    assert re.search(r"jar --create --file MnyExtract\.jar", stage)
    ps1 = (PACKAGING_DIR / "build.ps1").read_text(encoding="utf-8")
    modules = re.search(r'\$JreModules = "([^"]+)"', ps1).group(1)
    assert f"--add-modules {modules}" in stage
    assert "javac --release 21" in stage and "MnyExtract.java" in stage
    assert "jlink" in stage
    for flag in ("--strip-java-debug-attributes", "--no-header-files", "--no-man-pages", "--include-locales=en,fr"):
        assert flag in stage, flag
    commands = "\n".join(line for line in stage.splitlines() if not line.lstrip().startswith("#"))
    assert "--strip-debug " not in commands  # needs objcopy on Linux
    text = _dockerfile()
    assert text.index("AS money") < text.index("FROM python:")
    assert "COPY tools/mny/MnyExtract.java" in stage
    for target in ("/app/money/jre", "/app/money/lib/", "/app/money/MnyExtract.jar"):
        assert re.search(rf"COPY --from=money \S+ {re.escape(target)}", text), target
    assert text.index("COPY --from=money") < text.index("USER newmoney")


def test_dockerfile_pins_the_three_libraries():
    """Each jar is fetched from Maven Central by fixed address and checked with sha256sum -c before it is used."""
    stage = _money_stage()
    jars = {
        "com/healthmarketscience/jackcess/jackcess/5.0.4/jackcess-5.0.4.jar":
            "19a7494a56f439a57fda85c059b019b665802085cec5ae8186d1e028cc1bdfbc",
        "com/healthmarketscience/jackcess/jackcess-encrypt/5.0.2/jackcess-encrypt-5.0.2.jar":
            "6dbb05c767a15edd33fad0ca1d054767e71992748f2cba11d227bac00d4e648d",
        "org/bouncycastle/bcprov-jdk18on/1.86/bcprov-jdk18on-1.86.jar":
            "2af190b300cbb0b35e248ccf5f4a06b6072030aeb3da7a98ec73abe5b4cb371f",
    }
    assert "https://repo1.maven.org/maven2/" in stage
    for path, digest in jars.items():
        assert path in stage, path
        assert digest in stage, digest
    assert "sha256sum -c" in stage
    assert stage.index("sha256sum -c") < stage.index("javac")
    assert stage.index("sha256sum -c") < stage.index("jlink")
    # Downloads, check and compilation must be one RUN chained with &&, so a failed check stops the build.
    lines = stage[stage.index("RUN mkdir lib"):].splitlines()
    run = []
    for line in lines:
        run.append(line.rstrip())
        if not line.rstrip().endswith("\\"):
            break
    assert any("sha256sum -c SHA256SUMS" in line for line in run)
    assert sum("curl" in line for line in run) == 3
    for line in run[1:]:
        # Every command after the first starts with && (arguments and printf lines continue a command).
        assert line.lstrip().startswith(("&&", "'", ">")), line
    # javac is in the second RUN, after the check RUN: a failed check fails the whole build first.
    assert stage.index("RUN mkdir lib") < stage.index("javac")


def test_dockerfile_ships_the_licences():
    """The licence texts of packaging/licenses and the JDK NOTICE (as Temurin-NOTICE.txt) end up in /app/licenses."""
    stage = _money_stage()
    assert "COPY packaging/licenses" in stage
    assert re.search(r'cp "\$JAVA_HOME/NOTICE" \S*licenses/Temurin-NOTICE\.txt', stage)
    assert re.search(r"COPY --from=money \S+ /app/licenses/", _dockerfile())


def test_docker_context_keeps_the_java_source_and_the_licences():
    """.dockerignore excludes tools and packaging/build as a whole; the Java source and the licences must stay reachable."""
    lines = [line.strip() for line in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()]
    rules = [line for line in lines if line and not line.startswith("#")]
    start = rules.index("tools/*")
    assert rules[start:start + 4] == ["tools/*", "!tools/mny", "tools/mny/*", "!tools/mny/MnyExtract.java"]

    def included(path: str) -> bool:
        """Last matching rule wins; a rule matches the path or one of its parent folders."""
        result = True
        parts = path.split("/")
        for rule in rules:
            negate = rule.startswith("!")
            pattern = rule.lstrip("!")
            prefixes = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
            if any(fnmatch.fnmatchcase(prefix, pattern) for prefix in prefixes):
                result = negate
        return result

    assert included("tools/mny/MnyExtract.java")
    assert not included("tools/mny/.runtime/x")
    assert not included("tools/other")
    assert included("packaging/licenses/NOTICE.txt")


def test_compose_template():
    """The shipped compose builds from app/, restarts by itself, keeps the data in a volume with a fixed name."""
    text = (PACKAGING_DIR / "web" / "compose.yaml").read_text(encoding="utf-8")
    assert "build: ./app" in text
    assert f"image: newmoney:{build_web.VERSION_PLACEHOLDER}" in text
    assert "unless-stopped" in text
    assert re.search(r"(?m)^name: newmoney$", text)
    assert "newmoney-data:/data" in text and "name: newmoney-data" in text
    assert "${NEWMONEY_PORT:-8000}:8000" in text
    for key in ("NEWMONEY_ALLOWED_HOSTS", "NEWMONEY_TRUSTED_PROXIES"):
        assert f"{key}: ${{{key}:-}}" in text
    assert not re.search(r"(?i)password|token|secret", text)


def test_env_example_is_generic_and_inactive():
    """Every setting is commented out, the site name is an example and nothing holds a secret."""
    text = (PACKAGING_DIR / "web" / ".env.example").read_text(encoding="utf-8")
    for key in ("NEWMONEY_PORT", "NEWMONEY_ALLOWED_HOSTS", "NEWMONEY_TRUSTED_PROXIES"):
        assert f"#{key}=" in text
    assert all(line.startswith("#") or not line.strip() for line in text.splitlines())
    assert "NEWMONEY_ALLOWED_HOSTS=money.exemple.fr" in text
    assert not re.search(r"(?i)password|token|secret", text)


def test_procedure_follows_the_documentation_rules():
    """The procedure is shipped as INSTALLATION.md: no em dash, and it names the commands and files of the package."""
    text = (ROOT / "docs" / "installation-web.md").read_text(encoding="utf-8")
    assert "—" not in text
    assert text.startswith("# ")
    for needle in ("docker compose up -d --build", "docker compose logs newmoney", ".env.example", "newmoney-data",
                   "NEWMONEY_PORT", "NEWMONEY_ALLOWED_HOSTS", "NEWMONEY_TRUSTED_PROXIES"):
        assert needle in text, needle

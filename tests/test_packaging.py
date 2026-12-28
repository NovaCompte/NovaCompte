"""Packaging: the blank-installer check (packaging/check_clean.py) and the build script's whitelist.

The full build downloads Python and is run by hand (packaging/build.ps1); these tests cover the
check that makes the build fail on personal data, and the text of the build script.
"""

import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PACKAGING_DIR = Path(__file__).resolve().parent.parent / "packaging"
BUILD_SCRIPT = PACKAGING_DIR / "build.ps1"
INNO_SCRIPT = PACKAGING_DIR / "newmoney.iss"

POWERSHELL = shutil.which("powershell")
# PowerShell also exists on a Mac or on Linux, but build.ps1 builds the Windows application only.
needs_powershell = pytest.mark.skipif(sys.platform != "win32" or POWERSHELL is None, reason="build.ps1 needs Windows")


def _load_check_clean():
    """Import packaging/check_clean.py (packaging is a folder of build files, not a package)."""
    spec = importlib.util.spec_from_file_location("check_clean", PACKAGING_DIR / "check_clean.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_clean = _load_check_clean()


def _touch(path: Path, content: str = "x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


@pytest.fixture
def staged(tmp_path):
    """An empty folder of its own: the common fixtures put their own files under tmp_path."""
    root = tmp_path / "staged"
    root.mkdir()
    return root


def _clean_tree(root: Path) -> None:
    """A staged application as the build produces it: code, the shipped docs, Python and its libraries."""
    _touch(root / "VERSION", "2.1.0-dev\n")
    _touch(root / "README.md")
    _touch(root / "backend" / "main.py")
    _touch(root / "backend" / "services" / "data" / "categories_seed.csv")
    _touch(root / "frontend" / "index.html")
    _touch(root / "launcher" / "newmoney_launcher.py")
    _touch(root / "docs" / "demarrage.md")
    _touch(root / "docs" / "guide-utilisateur.md")
    _touch(root / "docs" / "architecture.md")
    _touch(root / "docs" / "developpeur.md")
    _touch(root / "python" / "pythonw.exe")
    _touch(root / "python" / "Lib" / "site-packages" / "fastapi" / "__init__.py")
    # Compiled by pip into the libraries of the staged Python: produced by the build, not copied from the dev tree.
    _touch(root / "python" / "Lib" / "site-packages" / "fastapi" / "__pycache__" / "__init__.cpython-313.pyc")
    # A library folder named like a data folder is not the application's data folder.
    _touch(root / "python" / "Lib" / "site-packages" / "somepkg" / "data" / "table.csv")


def test_clean_tree_has_nothing_forbidden(staged):
    _clean_tree(staged)

    assert check_clean.find_forbidden(staged) == []


@pytest.mark.parametrize(
    "relative",
    [
        "newmoney.db",
        "backend/old.db",
        "python/Lib/site-packages/x/cache.DB",
        "newmoney.db-wal",
        "newmoney.db-shm",
        "newmoney.db-journal",
        "newmoney.keys.json",
        "launcher/TRN.jsonl",
        "frontend/compte.qif",
        "docs/releve.ofx",
        "compte-fictif.mny",
        "Money-export-2026-11-16.nmx",
    ],
)
def test_each_forbidden_file_is_reported(staged, relative):
    _clean_tree(staged)
    _touch(staged / relative)

    assert check_clean.find_forbidden(staged) == [relative]


@pytest.mark.parametrize("folder", ["data", "backups", "imports", "logs", "Exemple file", "Data"])
def test_each_forbidden_root_folder_is_reported_even_empty(staged, folder):
    _clean_tree(staged)
    (staged / folder).mkdir()

    assert check_clean.find_forbidden(staged) == [folder]


def test_example_folder_is_forbidden_anywhere(staged):
    _clean_tree(staged)
    (staged / "backend" / "Exemple file").mkdir()

    assert check_clean.find_forbidden(staged) == ["backend/Exemple file"]


def test_unshipped_docs_are_reported(staged):
    _clean_tree(staged)
    _touch(staged / "docs" / "superpowers" / "specs" / "x.md")
    _touch(staged / "docs" / "avancement.html")

    assert check_clean.find_forbidden(staged) == ["docs/avancement.html", "docs/superpowers"]


def test_project_tracking_files_are_reported(staged):
    _clean_tree(staged)
    for name in ("backlog.md", "archive-backlog.md", "feuille-de-route.md", "suivi.html"):
        _touch(staged / "docs" / "suivi" / name)

    assert check_clean.find_forbidden(staged) == ["docs/suivi"]


def test_compiled_files_of_the_dev_tree_are_reported_in_the_app_code(staged):
    _clean_tree(staged)
    _touch(staged / "backend" / "__pycache__" / "main.cpython-313.pyc")
    _touch(staged / "launcher" / "old.pyc")

    assert check_clean.find_forbidden(staged) == ["backend/__pycache__", "launcher/old.pyc"]


def test_forbidden_files_inside_a_forbidden_folder_are_reported_once(staged):
    _clean_tree(staged)
    _touch(staged / "data" / "newmoney.db")
    _touch(staged / "data" / "newmoney.keys.json")

    assert check_clean.find_forbidden(staged) == ["data"]


def test_main_fails_and_names_the_files(staged, capsys):
    _clean_tree(staged)
    _touch(staged / "newmoney.db")

    assert check_clean.main([str(staged)]) == 1
    assert "newmoney.db" in capsys.readouterr().out


def test_main_passes_on_a_clean_tree(staged):
    _clean_tree(staged)

    assert check_clean.main([str(staged)]) == 0


def test_main_fails_on_a_missing_folder(staged):
    assert check_clean.main([str(staged / "absent")]) == 2


def _build_text() -> str:
    return BUILD_SCRIPT.read_text(encoding="utf-8-sig")


def test_build_copies_an_explicit_whitelist():
    text = _build_text()
    for entry in ['"backend"', '"frontend"', '"launcher"', '"VERSION"', '"README.md"', '"LICENSE"',
                  '"docs/demarrage.md"', '"docs/guide-utilisateur.md"', '"docs/architecture.md"', '"docs/developpeur.md"',
                  '"docs/en/demarrage.md"', '"docs/en/guide-utilisateur.md"']:
        assert entry in text, entry
    # Never the whole repository, never the documents that are not read by the Help tab.
    assert "superpowers" not in text
    assert "avancement" not in text
    assert "Exemple file" not in text


def test_build_ships_the_claude_desktop_extension_before_the_clean_check():
    """The installer carries Claude Desktop/newmoney.mcpb, built without leaving __pycache__ in backend."""
    text = _build_text()
    command = text.index("-B -m backend.mcp.desktop_extension")
    assert '(Join-Path $stage "Claude Desktop")' in text
    assert command < text.index("Assert-Clean $stage")


def test_build_runs_check_clean_on_what_it_packs():
    text = _build_text()
    assert text.count("Assert-Clean $") == 1  # one pass, over the whole application (Money runtime included)
    assert re.search(r"\$LASTEXITCODE\s+-ne\s+0", text)


def test_build_checks_the_licences_of_what_it_installed_before_packing():
    """The inventory is compared with the staged libraries, before any archive is written."""
    text = _build_text()
    call = text.index("--check --site-packages $sitePackages")
    assert text.index('Invoke-Checked "pip install"') < call < text.index("New-ZipFromFolder $stage $zip")


def test_the_repository_holds_the_official_agpl_text():
    """Byte for byte the text of https://www.gnu.org/licenses/agpl-3.0.txt, whatever the line endings of the checkout."""
    data = (PACKAGING_DIR.parent / "LICENSE").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(data).hexdigest() == "0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0"


def test_build_pins_the_python_download():
    text = _build_text()
    assert '$PythonVersion = "3.13.17"' in text
    assert '"python-$PythonVersion-embed-amd64.zip"' in text
    assert re.search(r'\$PythonZipSha256 = "[0-9a-f]{64}"', text)
    assert "Get-FileHash" in text


def _app_requirements(tmp_path: Path, lines: list[str]) -> list[str]:
    """Run the build script's own requirements filter (build.ps1 dot-sourced: it then only defines functions)."""
    source = tmp_path / "requirements-under-test.txt"
    source.write_text("\n".join(lines) + "\n", encoding="utf-8")
    script = (
        "$ErrorActionPreference = 'Stop'; "
        ". $env:BUILD_SCRIPT_UNDER_TEST; "
        "[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false); "
        "Get-AppRequirements (Get-Content -LiteralPath $env:REQUIREMENTS_UNDER_TEST -Encoding UTF8)"
    )
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True, timeout=120, stdin=subprocess.DEVNULL,
        env={**os.environ, "BUILD_SCRIPT_UNDER_TEST": str(BUILD_SCRIPT), "REQUIREMENTS_UNDER_TEST": str(source)},
    )
    assert result.returncode == 0, result.stdout.decode("utf-8", "replace") + result.stderr.decode("utf-8", "replace")
    return [line for line in result.stdout.decode("utf-8").splitlines() if line]


@needs_powershell
def test_build_installs_the_requirements_without_the_test_tools(tmp_path):
    requirements = (PACKAGING_DIR.parent / "requirements.txt").read_text(encoding="utf-8").splitlines()
    kept = _app_requirements(tmp_path, requirements)

    assert not [line for line in kept if line.lower().startswith(("pytest", "playwright"))]
    assert "httpx==0.27.2" in kept  # the MCP server needs it at run time
    assert kept == [line for line in requirements if line.strip() and not line.lower().startswith(("pytest", "playwright"))]


@needs_powershell
def test_requirements_filter_drops_pytest_plugins_and_comments_only(tmp_path):
    kept = _app_requirements(tmp_path, ["# tests", "pytest==8.3.3", "pytest-cov==6.0.0", "pytest_mock>=3", "playwright==1.65.2", "",
                              "fastapi==0.115.0", "uvicorn[standard]==0.32.0", "typing_extensions; python_version<'3.14'"])

    assert kept == ["fastapi==0.115.0", "uvicorn[standard]==0.32.0", "typing_extensions; python_version<'3.14'"]


def test_build_installs_the_filtered_requirements_as_wheels():
    text = _build_text()
    assert "Get-AppRequirements (Get-Content" in text
    assert re.search(r"--only-binary=:all: --target \$sitePackages -r \$requirementsFile", text)


def test_installer_is_per_user_and_keeps_the_data():
    text = INNO_SCRIPT.read_text(encoding="utf-8-sig")
    assert re.search(r"^PrivilegesRequired=lowest$", text, re.MULTILINE)
    assert "DefaultDirName={localappdata}\\Programs\\NovaCompte" in text
    assert re.search(r"^CloseApplications=", text, re.MULTILINE)
    # Never another identifier: a version named New Money is updated in place, its shortcuts replaced.
    assert "AppId={{D1E97657-B255-49AD-9014-7EECF0BDD978}" in text
    assert 'Type: files; Name: "{autoprograms}\\New Money.lnk"' in text
    assert 'Type: files; Name: "{autodesktop}\\New Money.lnk"' in text
    assert re.search(r"^AppId=\{\{[0-9A-F-]{36}\}", text, re.MULTILINE)
    # The folder can be chosen at the first installation, never one that already holds other files
    # nor one this user cannot write to; an update keeps the previous folder.
    assert re.search(r"^DisableDirPage=auto$", text, re.MULTILINE)
    assert not re.search(r"^UsePreviousAppDir=no$", text, re.MULTILINE)
    assert not re.search(r"^AppendDefaultDirName=no$", text, re.MULTILINE)
    assert "function NextButtonClick(CurPageID: Integer): Boolean;" in text
    assert "if CurPageID <> wpSelectDir then" in text
    assert "not IsEmptyFolder(Folder)" in text
    assert "not CanWriteIn(Folder)" in text
    # Install and uninstall delete code folders only, never the settings file nor any data folder,
    # and only when {app} held NovaCompte (or the folder is new).
    assert "{userappdata}" not in text
    deletions = [line for line in text.splitlines() if line.startswith("Type: filesandordirs")]
    assert len(deletions) == 12
    for line in deletions:
        match = re.fullmatch(
            r'Type: filesandordirs; Name: "\{app\}\\(python|backend|frontend|launcher|docs|money|licenses)"; '
            r"Check: IsOwnCodeFolder\(ExpandConstant\('\{app\}\\(\w+)'\)\)",
            line,
        )
        assert match and match.group(1) == match.group(2), line
    assert "PreviousInstallFound := FileExists(ExpandConstant('{app}\\launcher\\newmoney_launcher.py'))" in text
    assert "Result := PreviousInstallFound or not DirExists(Folder);" in text


def test_build_ships_the_commit_not_the_working_tree():
    """C-137: the whitelist is exported from -Ref with git archive; nothing is copied from the checkout."""
    text = _build_text()
    assert '[string]$Ref = "HEAD"' in text and "[string]$Version" in text
    assert "archive --format=zip -o $archive $Ref" in text
    assert "ls-tree -r -z --name-only $Ref" in text
    assert "Join-Path $SourceRoot ($relative" in text
    assert "Join-Path $RepoRoot ($relative" not in text
    assert "Export-Source $shipped" in text and "Write-UncommittedWarning $shipped" in text


def _run_build_functions(repo: Path, out: Path, body: str) -> str:
    """Dot-source build.ps1 with RepoRoot pointed at a scratch repository, run body, return its output."""
    script = (
        "$ErrorActionPreference = 'Stop'; "
        ". $env:BUILD_SCRIPT_UNDER_TEST; "
        "$RepoRoot = $env:REPO_UNDER_TEST; $BuildDir = $env:OUT_UNDER_TEST; "
        "$SourceRoot = Join-Path $BuildDir 'source'; "
        "New-Item -ItemType Directory -Force -Path $BuildDir | Out-Null; " + body
    )
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True, timeout=120, stdin=subprocess.DEVNULL,
        env={**os.environ, "BUILD_SCRIPT_UNDER_TEST": str(BUILD_SCRIPT), "REPO_UNDER_TEST": str(repo),
             "OUT_UNDER_TEST": str(out)},
    )
    output = result.stdout.decode("utf-8", "replace") + result.stderr.decode("utf-8", "replace")
    assert result.returncode == 0, output
    return output


@needs_powershell
@pytest.mark.skipif(shutil.which("git") is None, reason="git is not available")
def test_export_takes_the_committed_files_and_warns_about_the_others(tmp_path):
    repo = tmp_path / "repo"
    (repo / "backend").mkdir(parents=True)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "backend" / "main.py").write_text("committed\n", encoding="utf-8")
    (repo / "VERSION").write_text("9.9.9-dev\n", encoding="utf-8")
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "init"], check=True)
    # Being edited elsewhere: must not reach the package.
    (repo / "backend" / "main.py").write_text("half-written\n", encoding="utf-8")
    (repo / "backend" / "new.py").write_text("untracked\n", encoding="utf-8")

    out = tmp_path / "out"
    output = _run_build_functions(
        repo, out,
        "Export-Source @('backend', 'VERSION'); Write-UncommittedWarning @('backend', 'VERSION'); "
        "Write-Host ('VERSION=' + (Resolve-BuildVersion '')); Write-Host ('OVERRIDE=' + (Resolve-BuildVersion '1.2.3-dev.x'))",
    )

    assert (out / "source" / "backend" / "main.py").read_text(encoding="utf-8") == "committed\n"
    assert not (out / "source" / "backend" / "new.py").exists()
    assert "backend/main.py" in output and "backend/new.py" in output
    assert "VERSION=9.9.9-dev" in output and "OVERRIDE=1.2.3-dev.x" in output


@needs_powershell
def test_beta_builds_go_to_a_beta_folder_of_dist(tmp_path):
    output = _run_build_functions(
        tmp_path, tmp_path / "out",
        "foreach ($v in @('3.0.0-beta.1', '2.2.0-rc1', '2.2.0-dev.x', '2.2.0')) { Write-Host ($v + '=' + (Get-DistDir 'C:\\root' $v)) }",
    )

    assert "3.0.0-beta.1=C:\\root\\dist\\beta" in output
    assert "2.2.0-rc1=C:\\root\\dist" + "\n" in output.replace("\r\n", "\n")
    assert "2.2.0-dev.x=C:\\root\\dist" + "\n" in output.replace("\r\n", "\n")
    assert "2.2.0=C:\\root\\dist" + "\n" in output.replace("\r\n", "\n")


@needs_powershell
def test_beta_outputs_are_moved_to_dist_beta_of_the_checkout_and_checked(tmp_path):
    repo, out = tmp_path / "repo", tmp_path / "out"
    built = out / "dist" / "beta"
    built.mkdir(parents=True)
    repo.mkdir()
    (built / "NovaCompte-9.0.0-beta.1.zip").write_bytes(b"zip")
    (built / "NovaCompte-8.0.0-beta.1.zip").write_bytes(b"other build")
    output = _run_build_functions(
        repo, out,
        "$Python = 'python'; Write-Sha256 (Join-Path $env:OUT_UNDER_TEST 'dist\\beta\\NovaCompte-9.0.0-beta.1.zip'); "
        "Write-Host ('TO=' + (Move-BetaToCheckout (Join-Path $env:OUT_UNDER_TEST 'dist\\beta') '9.0.0-beta.1'))",
    )

    target = repo / "dist" / "beta"
    assert f"TO={target}" in output
    assert (target / "NovaCompte-9.0.0-beta.1.zip").read_bytes() == b"zip"
    assert (target / "NovaCompte-9.0.0-beta.1.zip.sha256").exists()
    # Moved, not copied: nothing of this build is left outside the checkout; other builds untouched.
    assert not (built / "NovaCompte-9.0.0-beta.1.zip").exists()
    assert not (built / "NovaCompte-9.0.0-beta.1.zip.sha256").exists()
    assert (built / "NovaCompte-8.0.0-beta.1.zip").exists()

    # Once the last build is moved, its emptied folder is removed as well.
    (built / "NovaCompte-8.0.0-beta.1.zip").unlink()
    (built / "NovaCompte-9.0.0-beta.1.zip").write_bytes(b"zip")
    _run_build_functions(
        repo, out,
        "Write-Sha256 (Join-Path $env:OUT_UNDER_TEST 'dist\\beta\\NovaCompte-9.0.0-beta.1.zip'); "
        "Move-BetaToCheckout (Join-Path $env:OUT_UNDER_TEST 'dist\\beta') '9.0.0-beta.1' | Out-Null",
    )
    assert not built.exists()


def _powershell_text(body: str, env: dict[str, str], timeout: int = 300) -> subprocess.CompletedProcess:
    """Dot-source build.ps1, run body, and return the process without asserting on its exit code."""
    script = "$ErrorActionPreference = 'Stop'; . $env:BUILD_SCRIPT_UNDER_TEST; " + body
    return subprocess.run(
        [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL,
        env={**os.environ, "BUILD_SCRIPT_UNDER_TEST": str(BUILD_SCRIPT), **env},
    )


def test_build_always_ships_the_money_runtime_and_the_licences():
    """Every build carries the reduced Java, the three libraries, MnyExtract.jar and the licences."""
    text = _build_text()
    assert "[switch]$Money" not in text and "if ($Money)" not in text
    assert "function Add-MoneyRuntime([string]$Stage)" in text
    # Called by Build-App on the staged application, before the single blank check.
    build_app = text[text.index("function Build-App"):text.index("# Dot-sourced")]
    assert build_app.index("Add-MoneyRuntime $stage") < build_app.index("Assert-Clean $stage")
    for needle in ['"money"', 'money\\jre', "MnyExtract.jar", '"lib"', '"licenses"', "Temurin-NOTICE.txt"]:
        assert needle in text, needle
    # Exported from the commit like the rest, unconditionally.
    shipped = text[text.index("$shipped = "):text.index("Export-Source $shipped")]
    assert "$MoneyToolSource" in shipped and "$MoneyLicenses" in shipped
    assert '$MoneyToolSource = "tools/mny/MnyExtract.java"' in text and '$MoneyLicenses = "packaging/licenses"' in text
    assert "if (" not in shipped


def test_build_fails_without_a_jdk():
    """The JDK check is the first thing the main block does, before Python is downloaded."""
    text = _build_text()
    assert "JDK incomplet" in text
    main = text[text.index("# Dot-sourced"):]
    assert main.index("Assert-MoneyRuntime") < main.index("Export-Source $shipped") < main.index("Build-App $Version")


@needs_powershell
def test_an_incomplete_jdk_stops_the_build_with_a_clear_message(tmp_path):
    empty = tmp_path / "empty-runtime"
    empty.mkdir()
    result = _powershell_text(
        "$MoneyRuntime = $env:RUNTIME_UNDER_TEST; try { Assert-MoneyRuntime; Write-Host 'NO-ERROR' } "
        "catch { Write-Host ('ERROR=' + $_.Exception.Message) }",
        {"RUNTIME_UNDER_TEST": str(empty)},
    )
    output = result.stdout.decode("utf-8", "replace")
    assert "ERROR=JDK incomplet" in output and "NO-ERROR" not in output


def test_build_no_longer_makes_the_separate_tool():
    text = _build_text()
    for gone in ("RepriseMoney", "export_nmx", "Reprise Money.bat", "Build-MoneyTool", "MoneyToolFiles"):
        assert gone not in text, gone


def test_jlink_modules_are_unchanged():
    assert '"java.base,java.naming,java.scripting,java.sql,java.xml,jdk.charsets,jdk.localedata"' in _build_text()


def test_installer_replaces_and_removes_money_and_licenses():
    text = INNO_SCRIPT.read_text(encoding="utf-8-sig")
    for section in ("[InstallDelete]", "[UninstallDelete]"):
        start = re.search("^" + re.escape(section), text, re.MULTILINE).end()
        body = re.split(r"^\[", text[start:], maxsplit=1, flags=re.MULTILINE)[0]
        for folder in ("money", "licenses"):
            assert (
                f'Name: "{{app}}\\{folder}"; Check: IsOwnCodeFolder(ExpandConstant(\'{{app}}\\{folder}\'))' in body
            ), (section, folder)


def test_separate_tool_files_are_gone():
    root = PACKAGING_DIR.parent
    assert not (root / "tools" / "mny" / "Reprise Money.bat").exists()
    assert not (root / "tools" / "mny" / "export_nmx.ps1").exists()
    assert not (root / "tests" / "test_mny_tool.py").exists()


def test_the_money_runtime_and_the_licences_pass_the_blank_check(staged):
    """money\\ (jre, jars) and licenses\\ are part of the staged application and are not forbidden."""
    _clean_tree(staged)
    _touch(staged / "money" / "jre" / "bin" / "java.exe")
    _touch(staged / "money" / "jre" / "lib" / "modules")
    _touch(staged / "money" / "lib" / "jackcess-5.0.4.jar")
    _touch(staged / "money" / "MnyExtract.jar")
    _touch(staged / "licenses" / "NOTICE.txt")

    assert check_clean.find_forbidden(staged) == []


def _money_runtime() -> Path:
    """The Java runtime folder: NEWMONEY_MNY_RUNTIME when set, else tools/mny/.runtime of this checkout."""
    given = os.environ.get("NEWMONEY_MNY_RUNTIME")
    return Path(given) if given else PACKAGING_DIR.parent / "tools" / "mny" / ".runtime"


MONEY_RUNTIME = _money_runtime()


@needs_powershell
@pytest.mark.skipif(shutil.which("git") is None, reason="git is not available")
@pytest.mark.skipif(not (MONEY_RUNTIME / "jdk" / "jmods").is_dir(), reason="the Java runtime of the Money import is absent")
def test_add_money_runtime_lays_out_what_the_application_looks_for(tmp_path):
    """Run the real javac, jar and jlink steps on a scratch stage and check the layout find_runtime reads."""
    out = tmp_path / "out"
    stage = tmp_path / "stage"
    stage.mkdir()
    root = PACKAGING_DIR.parent
    result = _powershell_text(
        "$RepoRoot = $env:REPO_UNDER_TEST; $BuildDir = $env:OUT_UNDER_TEST; $SourceRoot = Join-Path $BuildDir 'source'; "
        "$MoneyRuntime = $env:RUNTIME_UNDER_TEST; New-Item -ItemType Directory -Force -Path $BuildDir | Out-Null; "
        "Export-Source @('tools/mny/MnyExtract.java', 'packaging/licenses') | Out-Null; Add-MoneyRuntime $env:STAGE_UNDER_TEST",
        {"REPO_UNDER_TEST": str(root), "OUT_UNDER_TEST": str(out), "RUNTIME_UNDER_TEST": str(MONEY_RUNTIME),
         "STAGE_UNDER_TEST": str(stage)},
    )
    assert result.returncode == 0, result.stdout.decode("utf-8", "replace") + result.stderr.decode("utf-8", "replace")

    assert (stage / "money" / "jre" / "bin" / "java.exe").is_file()
    assert (stage / "money" / "MnyExtract.jar").is_file()
    assert sorted(path.name[:6] for path in (stage / "money" / "lib").glob("*.jar")) == ["bcprov", "jackce", "jackce"]
    assert (stage / "licenses" / "NOTICE.txt").is_file()
    assert (stage / "licenses" / "Temurin-NOTICE.txt").is_file()
    assert check_clean.find_forbidden(stage) == []


@needs_powershell
def test_a_jdk_without_its_notice_stops_the_build_early(tmp_path):
    """licenses\\Temurin-NOTICE.txt is always shipped, so a JDK without NOTICE fails like an incomplete one."""
    jdk = tmp_path / "runtime" / "jdk"
    for name in ("bin\\javac.exe", "bin\\jar.exe", "bin\\jlink.exe"):
        _touch(jdk / name)
    (jdk / "jmods").mkdir()
    for name in ("jackcess-5.0.4.jar", "jackcess-encrypt-5.0.2.jar", "bcprov-jdk18on-1.86.jar"):
        _touch(tmp_path / "runtime" / "lib" / name)
    body = (
        "$MoneyRuntime = $env:RUNTIME_UNDER_TEST; try { Assert-MoneyRuntime | Out-Null; Write-Host 'NO-ERROR' } "
        "catch { Write-Host ('ERROR=' + $_.Exception.Message) }"
    )
    env = {"RUNTIME_UNDER_TEST": str(tmp_path / "runtime")}
    output = _powershell_text(body, env).stdout.decode("utf-8", "replace")
    assert "ERROR=JDK incomplet" in output and "NOTICE" in output

    _touch(jdk / "NOTICE")
    assert "NO-ERROR" in _powershell_text(body, env).stdout.decode("utf-8", "replace")


def test_installer_offers_french_first_then_english():
    """The first language is the one proposed; its code is written for the first start (app_settings.read_language)."""
    text = (BUILD_SCRIPT.parent / "newmoney.iss").read_text(encoding="utf-8-sig")
    section = text.split("[Languages]")[1].split("[CustomMessages]")[0]
    assert [line.split('"')[1] for line in section.splitlines() if line.startswith("Name:")] == ["fr", "en"]
    assert "ShowLanguageDialog=yes" in text and "LanguageDetectionMethod=none" in text
    assert text.count("language.txt'), ActiveLanguage") == 1
    messages = [line.split("=")[0] for line in text.splitlines() if line.startswith(("fr.", "en."))]
    assert {name[3:] for name in messages if name.startswith("fr.")} == {name[3:] for name in messages if name.startswith("en.")}

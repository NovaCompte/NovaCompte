"""Packaging of the Mac application: what can be checked without a Mac.

The build itself (packaging/mac/build_mac.sh) and the check of the built application
(packaging/mac/check_app.py) run on a Mac of GitHub (.github/workflows/mac.yml).
"""

import plistlib
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
MAC = ROOT / "packaging" / "mac"
BUILD = (MAC / "build_mac.sh").read_text(encoding="utf-8") if (MAC / "build_mac.sh").is_file() else ""
WINDOWS_BUILD = (ROOT / "packaging" / "build.ps1").read_text(encoding="utf-8-sig")


def test_the_application_card():
    card = plistlib.loads((MAC / "Info.plist").read_bytes())
    assert card["CFBundleIdentifier"] == "io.github.novacompte.NovaCompte"
    assert card["CFBundleName"] == card["CFBundleExecutable"] == "NovaCompte"
    assert card["LSMinimumSystemVersion"] == "14.0"
    assert card["CFBundleShortVersionString"] == card["CFBundleVersion"] == "@NUMERIC_VERSION@"
    assert card["CFBundleLocalizations"] == ["fr"]  # else the dialogs of macOS come in English
    assert card["NSAppTransportSecurity"] == {"NSAllowsLocalNetworking": True}


def test_the_mac_ships_the_same_code_as_windows():
    block = re.search(r"\$AppFiles = @\((.*?)\n\)", WINDOWS_BUILD, re.S).group(1)
    windows = set(re.findall(r'"([^"]+)"', block))
    mac = set(re.search(r"APP_FILES=\((.*?)\)", BUILD, re.S).group(1).split())
    assert mac == windows


def test_the_money_import_is_the_same_everywhere():
    modules = re.search(r'\$JreModules = "([^"]+)"', WINDOWS_BUILD).group(1)
    assert f'JRE_MODULES="{modules}"' in BUILD
    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    sums = re.findall(r"([0-9a-f]{64})  (\S+\.jar)", docker)
    assert len(sums) == 3
    for digest, name in sums:
        assert f"{digest}  {name}" in BUILD


def test_everything_downloaded_is_checked():
    assert BUILD.count("shasum -a 256 -c") == 2  # Python, the Java libraries
    assert "set -euo pipefail" in BUILD
    for control in ("check_clean.py", "third_party.py", "codesign --verify --deep --strict", ".sha256"):
        assert control in BUILD


def test_the_build_script_reads_well():
    assert BUILD
    bash = shutil.which("bash")
    if bash is None or "system32" in bash.lower():  # the one of WSL sees other paths
        pytest.skip("no bash")
    result = subprocess.run([bash, "-n"], input=BUILD.replace("\r\n", "\n").encode(), capture_output=True, timeout=60)
    assert result.returncode == 0, result.stderr.decode()


def test_the_icon_holds_every_size():
    icon = Image.open(MAC / "NovaCompte.icns")
    widths = {width * scale for width, _, scale in icon.info["sizes"]}
    assert {32, 64, 128, 256, 512, 1024} <= widths  # macOS draws the smallest ones from these
    icon.load()  # the largest one
    assert icon.size == (1024, 1024)
    assert icon.getpixel((512, 40))[3] == 0  # the margin macOS expects around an icon
    assert icon.getpixel((200, 512)) == (0x47, 0x53, 0xD9, 255)

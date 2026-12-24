"""Drift checks of the third-party licence inventory (packaging/third_party.py)."""

import json
import sys
from pathlib import Path

import pytest
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "packaging"))

import third_party  # noqa: E402

INVENTORY = ROOT / "packaging" / "licences_tierces.json"
PAGE = ROOT / "packaging" / "licenses" / "LICENCES-TIERCES.md"
# Components whose licence stands in the way of the publication. Empty on purpose: a new one has to be
# replaced, as mermaid 12.2.0 was (it embeds elkjs, EPL-2.0) by 11.17.2.
KNOWN_BLOCKERS: list[str] = []


def _python_entries():
    """Canonical names of the Python entries of the inventory."""
    return {canonicalize_name(c.name) for c in third_party.load_inventory(INVENTORY) if c.kind == "python"}


def test_every_shipped_python_package_has_an_entry():
    shipped = third_party.shipped_python_packages(ROOT / "requirements.txt")
    assert set(shipped) - _python_entries() == set()


def test_no_python_entry_without_a_shipped_package():
    shipped = third_party.shipped_python_packages(ROOT / "requirements.txt")
    assert _python_entries() - set(shipped) == set()


def test_test_tools_are_not_shipped():
    shipped = third_party.shipped_python_packages(ROOT / "requirements.txt")
    assert not {"pytest", "playwright"} & set(shipped)


def test_every_licence_is_allowed():
    refused = third_party.refused(third_party.load_inventory(INVENTORY), third_party.load_bundled(third_party.BUNDLED))
    assert refused == KNOWN_BLOCKERS


@pytest.mark.skipif(sys.platform != "win32", reason="the bundled libraries are read in the wheels of Windows")
def test_check_reports_only_the_known_blockers():
    """Versions, bundled Rust crates and page all match what is installed."""
    problems = third_party.check(third_party.load_inventory(INVENTORY), third_party.load_bundled(third_party.BUNDLED))
    assert problems == [f"{item}: licence hors de ALLOWED_SPDX" for item in KNOWN_BLOCKERS]


def test_an_upgraded_package_is_reported(monkeypatch):
    real = third_party.shipped_python_packages
    monkeypatch.setattr(third_party, "shipped_python_packages", lambda path: {**real(path), "pydantic-core": "99.0"})
    monkeypatch.setattr(third_party, "collect_rust", lambda: [])
    problems = third_party.check(third_party.load_inventory(INVENTORY), [])
    assert any(p.startswith("pydantic-core: version") and "99.0" in p for p in problems)


def test_npm_lock_gives_the_bundled_packages(tmp_path):
    lock = tmp_path / "package-lock.json"
    lock.write_text(json.dumps({"packages": {
        "": {"name": "t"},
        "node_modules/mermaid": {"version": "1.0.0", "license": "MIT"},
        "node_modules/d3": {"version": "7.0.0", "license": "ISC"},
        "node_modules/d3/node_modules/rw": {"version": "1.3.3", "license": "BSD-3-Clause"},
        "node_modules/@types/d3": {"version": "7.4.3", "license": "MIT"},
        "node_modules/khroma": {"version": "2.1.0"},
        "node_modules/khroma-next": {"version": "9.9.9"},
    }}), encoding="utf-8")
    items = {b.name: (b.version, b.declared) for b in third_party.collect_npm(lock, "mermaid")}
    assert items == {"d3": ("7.0.0", "ISC"), "rw": ("1.3.3", "BSD-3-Clause"), "khroma": ("2.1.0", "MIT"), "khroma-next": ("9.9.9", "")}


def test_every_entry_says_where_its_licence_was_read():
    assert [c.name for c in third_party.load_inventory(INVENTORY) if not c.source.strip()] == []


def test_every_frontend_asset_has_an_entry():
    assets = ROOT / "frontend" / "assets"
    shipped = {p.relative_to(ROOT).as_posix() for p in assets.rglob("*") if p.suffix in {".js", ".woff2"}}
    listed = {f for c in third_party.load_inventory(INVENTORY) for f in c.files}
    assert shipped - listed == set()


def test_page_is_up_to_date():
    assert PAGE.read_text(encoding="utf-8") == third_party.render_markdown(
        third_party.load_inventory(INVENTORY), third_party.load_bundled(third_party.BUNDLED)
    )


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("MIT", True),
        ("MIT AND PSF-2.0", True),
        ("MIT AND Some-Refused-Licence", False),
        ("Some-Unknown-Licence", False),
        ("GPL-2.0-only WITH Classpath-exception-2.0", True),
        ("GPL-2.0-only", False),
        ("", False),
        ("MIT OR", False),
        ("(MIT", False),
        ("MIT)", False),
        ("MIT Apache-2.0", False),
    ],
)
def test_is_allowed(expression, expected):
    assert third_party.is_allowed(expression) is expected


@pytest.mark.parametrize(
    ("expression", "chosen"),
    [
        ("Apache-2.0 OR GPL-2.0-only", "Apache-2.0"),
        ("GPL-2.0-only OR MIT", "MIT"),
        ("MIT/Apache-2.0", "MIT"),
        ("(MIT OR Apache-2.0) AND Unicode-3.0", "MIT AND Unicode-3.0"),
        ("Apache-2.0 WITH LLVM-exception OR MIT", "Apache-2.0 WITH LLVM-exception"),
        ("(MIT OR Apache-2.0) AND EPL-2.0", None),
    ],
)
def test_chosen_licence(expression, chosen):
    assert third_party.chosen_licence(expression) == chosen


def _installed(folder: Path, name: str, version: str) -> None:
    """Lay out the metadata of an installed package."""
    info = folder / f"{name}-{version}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", encoding="utf-8")


def test_the_shipped_folder_is_compared_with_the_inventory(tmp_path):
    inventory = [
        third_party.Component("pydantic-core", "2.0", "python", "MIT", "x"),
        third_party.Component("six", "1.0", "python", "MIT", "x"),
        third_party.Component("uvloop", "", "python", "MIT", "Linux only"),
    ]
    assert third_party.compare_site_packages(inventory, tmp_path) == [f"{tmp_path}: aucun paquet Python trouvé"]
    _installed(tmp_path, "six", "1.0")
    assert third_party.compare_site_packages(inventory, tmp_path) == []
    _installed(tmp_path, "pydantic_core", "2.1")
    _installed(tmp_path, "surprise", "0.1")
    problems = third_party.compare_site_packages(inventory, tmp_path)
    assert [p.split(":")[0] for p in problems] == ["surprise", "pydantic-core"]


def test_a_mac_build_compares_its_own_libraries_only(tmp_path, capsys):
    """On a Mac the libraries of the Windows venv are not installed: only the folder about to ship counts."""
    _installed(tmp_path, "pyobjc-core", "13.1")
    _installed(tmp_path, "uvloop", "0.24.0")
    assert third_party.main(["--compare", str(tmp_path)]) == 0
    _installed(tmp_path, "pyobjc-framework-AVKit", "13.1")
    assert third_party.main(["--compare", str(tmp_path)]) == 1
    assert "pyobjc-framework-avkit: paquet livré sans entrée" in capsys.readouterr().out

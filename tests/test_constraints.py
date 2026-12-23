"""constraints.txt pins every library that is installed, and says the same as the other lists.

Without it, a fresh environment and the Docker image picked the newest version of each indirect
library on the day they were built: versions nobody had tested.
"""

import re
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from tests.test_third_party import INVENTORY, third_party

ROOT = Path(__file__).resolve().parent.parent


def _pins(name: str) -> dict[str, str]:
    """Return {canonical name: exact version} of a requirements file; fail on a line that pins nothing."""
    pins = {}
    for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        requirement = Requirement(line)
        exact = [spec.version for spec in requirement.specifier if spec.operator == "=="]
        assert len(exact) == 1, f"{name}: {line!r} is not an exact version"
        pins[canonicalize_name(requirement.name)] = exact[0]
    return pins


def test_direct_and_indirect_pins_agree():
    constraints = _pins("constraints.txt")
    direct = _pins("requirements.txt")
    assert {name: constraints.get(name) for name in direct} == direct


def test_every_shipped_library_is_pinned_at_the_version_whose_licence_was_read():
    """The inventory gives no version for a Linux-only library (uvloop): it must be pinned all the same."""
    constraints = _pins("constraints.txt")
    shipped = {canonicalize_name(c.name): c.version for c in third_party.load_inventory(INVENTORY) if c.kind == "python"}
    assert set(shipped) - set(constraints) == set()
    assert {name: constraints[name] for name, version in shipped.items() if version} == {n: v for n, v in shipped.items() if v}


def test_every_installation_uses_the_pins():
    """start.bat, start.ps1 and the Docker image: each pip install names constraints.txt."""
    for name in ("start.bat", "start.ps1", "Dockerfile"):
        installs = [line for line in (ROOT / name).read_text(encoding="utf-8").splitlines()
                    if re.search(r"\bpip install\b", line) and " -r " in line]
        assert installs, name
        assert all(re.search(r"-c \S*constraints\.txt", line) for line in installs), installs

"""Images of the user guide: each one cited in docs/guide-utilisateur.md is a real, served, light PNG.

The Aide tab renders the guide with marked, so an image is written ![alt](/static/...): the
file lives under frontend/ (served at /static), must answer 200, carry a French alternative
text, and stay small enough for the help page (1200 px wide and 400 KB at most).
"""

import re
import struct
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import app

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "guide-utilisateur.md"
FRONTEND = ROOT / "frontend"
MAX_WIDTH = 1200
MAX_BYTES = 400 * 1024
IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")


def _images() -> list[tuple[str, str]]:
    """(alt, src) of every Markdown image of the guide, in order."""
    return IMAGE.findall(GUIDE.read_text(encoding="utf-8"))


def _png_width(data: bytes) -> int:
    """Width of a PNG read from its IHDR chunk (standard library only, no Pillow needed)."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG file"
    assert data[12:16] == b"IHDR", "PNG without IHDR first"
    return struct.unpack(">I", data[16:20])[0]


def test_guide_has_images():
    assert _images(), "the guide cites no image"


@pytest.mark.parametrize("alt,src", [pytest.param(alt, src, id=src.rsplit("/", 1)[-1]) for alt, src in _images()])
def test_image_exists_is_served_and_light(alt, src):
    assert alt.strip(), f"{src}: empty alternative text"
    assert src.startswith("/static/") and src.endswith(".png"), src
    path = FRONTEND / src.removeprefix("/static/")
    assert path.is_file(), f"{src}: missing file {path}"
    data = path.read_bytes()
    assert len(data) <= MAX_BYTES, f"{src}: {len(data)} bytes"
    assert _png_width(data) <= MAX_WIDTH, f"{src}: {_png_width(data)} px wide"
    response = TestClient(app).get(src)
    assert response.status_code == 200, src
    assert response.content == data

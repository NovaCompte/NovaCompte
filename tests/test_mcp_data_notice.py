"""Whoever turns the AI access on reads, next to the switch, that an online assistant sends the data out."""

import re
from pathlib import Path

PAGE = Path(__file__).resolve().parents[1] / "frontend" / "index.html"


def test_the_warning_sits_with_the_main_switch():
    """Next to the switch, before any client card: it was once shown for "Autre assistant" only (C-285)."""
    html = PAGE.read_text(encoding="utf-8")
    switch, notice, first_card = (html.index(f'id="{name}"')
                                  for name in ("mcp-toggle", "mcp-data-notice", "mcp-desktop-card"))
    assert switch < notice < first_card
    text = re.sub(r"<[^>]+>", "", html[notice:first_card])
    assert "vos données sortent alors de chez vous" in text and "Claude compris" in text


def test_the_switch_announces_the_warning_to_screen_readers():
    """The warning is the description of the switch, so it is read out with it."""
    html = PAGE.read_text(encoding="utf-8")
    assert re.search(r'<input[^>]*id="mcp-toggle"[^>]*aria-describedby="mcp-data-notice"', html)

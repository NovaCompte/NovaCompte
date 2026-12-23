"""Static checks for the table readability rules.

Like tests/test_frontend_nuit2.py, these read the served stylesheet; the rendering itself is
checked in the browser by tests/e2e/test_e2e_lisibilite.py.
"""

from fastapi.testclient import TestClient

from backend.main import app


def _css() -> str:
    return TestClient(app).get("/static/css/style.css").text


def test_pivot_styles_do_not_depend_on_the_table_id():
    """A dashboard block builds its own table without the id: the styles must follow the class."""
    css = _css()
    assert "#pivot-table" not in css
    assert "table.pivot-table tr.pivot-section-total td" in css


def test_zone_tokens_exist_in_both_themes():
    css = _css()
    light = css[css.index(":root {"):css.index(':root[data-theme="dark"] {')]
    dark = css[css.index(':root[data-theme="dark"] {'):]
    dark = dark[:dark.index("}")]
    for token in ("--zone-inc:", "--zone-inc-soft:", "--zone-exp:", "--zone-exp-soft:"):
        assert token in light and token in dark
    # Opaque tints only: the header and the label column stick over the rows that scroll.
    zone_lines = [line for line in dark.splitlines() if "--zone-" in line]
    assert len(zone_lines) == 4 and not any("rgba" in line for line in zone_lines)

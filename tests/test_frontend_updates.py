"""Static checks of the update check button (Options > A propos): the served page and scripts are read, as in test_frontend_market."""

from fastapi.testclient import TestClient

from backend.main import app


def _get(path: str) -> str:
    return TestClient(app).get(path).text


def test_about_card_has_the_button_and_a_live_result():
    page = _get("/")
    assert 'id="update-check-btn"' in page and 'id="update-check-row" hidden' in page
    assert 'id="update-check-result"' in page and 'aria-live="polite"' in page


def test_check_only_runs_from_the_click_handler():
    script = _get("/static/js/options.js")
    assert script.count("checkUpdates(") == 1
    assert 'getElementById("update-check-btn")?.addEventListener("click"' in script


def test_check_is_tracked_as_a_named_operation():
    assert "Recherche d'une mise à jour..." in _get("/static/js/options.js")

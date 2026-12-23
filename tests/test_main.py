from fastapi.testclient import TestClient

from backend.main import app


def test_health_check_returns_ok():
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_health_check_identifies_new_money():
    """The launcher tells NovaCompte from another program on the same port by the app field."""
    body = TestClient(app).get("/health").json()
    assert body["app"] == "new-money"
    assert body["version"]


def test_page_and_static_files_must_be_revalidated():
    """After an update the browser must not reuse stale scripts: page and static files say no-cache."""
    client = TestClient(app)
    assert client.get("/").headers["cache-control"] == "no-cache"
    assert client.get("/static/js/tabs.js").headers["cache-control"] == "no-cache"
    assert "cache-control" not in client.get("/health").headers

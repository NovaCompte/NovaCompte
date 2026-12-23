import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.services import help_docs


@pytest.fixture
def client(tmp_path, monkeypatch):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "demarrage.md").write_text("# NovaCompte\n\n## Lancer\n\nstart.bat\n", encoding="utf-8")
    for name in ("guide-utilisateur", "architecture", "developpeur"):
        (tmp_path / "docs" / f"{name}.md").write_text(f"# {name}\n", encoding="utf-8")
    monkeypatch.setattr(help_docs, "DOCS_ROOT", tmp_path)
    return TestClient(app)


def test_list_docs(client):
    response = client.get("/help/docs")
    assert response.status_code == 200
    assert [doc["id"] for doc in response.json()] == [
        "demarrage",
        "guide-utilisateur",
        "architecture",
        "developpeur",
    ]


def test_get_doc(client):
    response = client.get("/help/docs/demarrage")
    assert response.status_code == 200
    body = response.json()
    assert body["content"].startswith("# NovaCompte")
    assert body["headings"][1] == {"level": 2, "text": "Lancer", "anchor": "lancer"}


@pytest.mark.parametrize("path", ["/help/docs/..%2FCLAUDE", "/help/docs/nope", "/help/docs/README.md"])
def test_get_unknown_doc_404(client, path):
    assert client.get(path).status_code == 404


def test_search(client):
    response = client.get("/help/search", params={"q": "start"})
    assert response.status_code == 200
    assert response.json()[0]["anchor"] == "lancer"


@pytest.mark.parametrize("limit", [0, 51])
def test_search_limit_validation(client, limit):
    assert client.get("/help/search", params={"q": "x", "limit": limit}).status_code == 422

from fastapi.testclient import TestClient

from backend.main import app
from backend.services.errors import ConflictError, NotFoundError, ValidationError


def test_service_errors_map_to_http_codes():
    cases = [
        ("/__test_errors/not-found", NotFoundError("Thing not found"), 404),
        ("/__test_errors/conflict", ConflictError("Thing conflicts"), 409),
        ("/__test_errors/validation", ValidationError("Thing is invalid"), 422),
    ]
    for path, error, _status in cases:

        def raiser(error=error):
            raise error

        app.add_api_route(path, raiser, methods=["GET"])

    try:
        client = TestClient(app)
        for path, error, status in cases:
            response = client.get(path)
            assert response.status_code == status
            assert response.json() == {"detail": error.message}
    finally:
        paths = {path for path, _, _ in cases}
        app.router.routes[:] = [
            route for route in app.router.routes if getattr(route, "path", None) not in paths
        ]


def test_422_with_a_nested_non_finite_input_is_not_a_500():
    """A missing field reports the whole object as input: a NaN inside it must not break the 422."""
    client = TestClient(app)
    response = client.put(
        "/transactions/1/splits",
        content='{"splits": [{"amount": NaN, "memo": {"x": [Infinity]}}]}',
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
    body = response.json()
    assert any(error["type"] == "missing" for error in body["detail"])

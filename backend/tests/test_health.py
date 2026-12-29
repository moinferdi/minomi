"""System endpoint tests (healthz, API info)."""
from fastapi.testclient import TestClient

from app import __version__


def test_healthz_ok(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_api_info(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "minomi API"
    assert body["version"] == __version__
    assert body["documentation"] == "/docs"
    assert body["api"] == "/api/v1"


def test_openapi_lists_tags(client: TestClient) -> None:
    response = client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/api/v1/auth/login" in paths
    assert "/api/v1/users" in paths

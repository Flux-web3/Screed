from fastapi.testclient import TestClient

from screed_api.main import create_app


def test_liveness_is_stateless_and_returns_service_identity() -> None:
    client = TestClient(create_app())

    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "screed-api"}


def test_root_returns_service_metadata() -> None:
    client = TestClient(create_app())

    response = client.get("/")

    assert response.status_code == 200
    assert response.json()["name"] == "SCREED API"
    assert response.json()["status"] == "running"

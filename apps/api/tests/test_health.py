from fastapi.testclient import TestClient

from screed_api.main import create_app


def test_liveness_is_stateless_and_returns_service_identity(monkeypatch) -> None:
    monkeypatch.delenv("VERCEL_GIT_COMMIT_SHA", raising=False)
    monkeypatch.delenv("SCREED_RELEASE_COMMIT", raising=False)
    client = TestClient(create_app())

    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "screed-api", "commit": None}


def test_liveness_reports_only_a_well_formed_deployed_commit(monkeypatch) -> None:
    # Batch 10: the deploy confirms the new release is serving by its commit.
    client = TestClient(create_app())
    sha = "0123456789abcdef0123456789abcdef01234567"
    monkeypatch.delenv("SCREED_RELEASE_COMMIT", raising=False)
    monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", sha.upper())
    assert client.get("/health/live").json()["commit"] == sha
    for junk in ("main", "abc", "<script>", sha + "0", "postgresql://user:pw@host/db"):
        monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", junk)
        assert client.get("/health/live").json()["commit"] is None
    # The deploy workflow's own value wins over the host's.
    other = "f" * 40
    monkeypatch.setenv("SCREED_RELEASE_COMMIT", other)
    assert client.get("/health/live").json()["commit"] == other


def test_root_returns_service_metadata() -> None:
    client = TestClient(create_app())

    response = client.get("/")

    assert response.status_code == 200
    assert response.json()["name"] == "SCREED API"
    assert response.json()["status"] == "running"

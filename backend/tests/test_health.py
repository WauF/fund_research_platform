from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app

client = TestClient(app)


def test_health() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "dev"}


def test_health_reports_the_build_version(monkeypatch) -> None:
    # The image sets BUILD_VERSION (Dockerfile, release.yml); the deploy check reads it here.
    monkeypatch.setenv("BUILD_VERSION", "v0.1.0")
    get_settings.cache_clear()
    try:
        assert client.get("/health").json() == {"status": "ok", "version": "v0.1.0"}
    finally:
        get_settings.cache_clear()

"""Unit tests for the health endpoints. They need no database."""

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

# A port nothing listens on, so connections are refused immediately.
UNREACHABLE_DATABASE_URL = "postgresql://nobody:nothing@127.0.0.1:1/nowhere"


def make_client_without_database() -> TestClient:
    settings = Settings(database_url=UNREACHABLE_DATABASE_URL)
    return TestClient(create_app(settings))


def test_liveness_is_ok_even_without_database() -> None:
    with make_client_without_database() as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_reports_503_when_database_is_unreachable() -> None:
    with make_client_without_database() as client:
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "database": "unavailable",
        "pgvector": "unknown",
    }

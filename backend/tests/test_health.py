"""Test for the health-check endpoint.

Requires backend dependencies to be installed (see ``backend/requirements.txt``).
Run from the ``backend/`` directory with: ``pytest``
"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_ok() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert "app_env" in body

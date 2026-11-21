"""GET /health/db — connects to the real ``procureai`` database."""


def test_health_db_ok(client):
    resp = client.get("/health/db")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["database"] == "procureai"

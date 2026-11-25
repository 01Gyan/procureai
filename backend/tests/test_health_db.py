"""GET /health/db — connects to the real ``procureai`` database."""


def test_health_db_ok(client):
    resp = client.get("/health/db")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    # Production tightens this response to not leak the DB name; just assert
    # the probe succeeded ("ok") rather than the specific identifier.
    assert body["database"] == "ok"

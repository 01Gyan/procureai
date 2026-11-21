from uuid import UUID


def test_create_project_returns_persisted_row(client):
    resp = client.post(
        "/projects",
        json={"name": "Electrical BOQ 2026-Q4", "description": "LV switchgear tender"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["name"] == "Electrical BOQ 2026-Q4"
    assert body["description"] == "LV switchgear tender"
    assert body["status"] == "draft"
    UUID(body["id"])  # raises if not a UUID


def test_create_project_requires_name(client):
    assert client.post("/projects", json={}).status_code == 422
    assert client.post("/projects", json={"name": ""}).status_code == 422


def test_create_project_accepts_explicit_status(client):
    resp = client.post(
        "/projects",
        json={"name": "Switchboard panel RFQ", "status": "in_review"},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["status"] == "in_review"


def test_create_project_rejects_invalid_status(client):
    resp = client.post("/projects", json={"name": "X", "status": "nope"})
    assert resp.status_code == 422


def test_list_projects_includes_created(client):
    client.post("/projects", json={"name": "Alpha"})
    client.post("/projects", json={"name": "Bravo"})
    resp = client.get("/projects")
    assert resp.status_code == 200
    names = [p["name"] for p in resp.json()]
    assert "Alpha" in names
    assert "Bravo" in names

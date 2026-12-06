from uuid import UUID


def test_create_project_returns_persisted_row(v2_buyer_client):
    resp = v2_buyer_client.post(
        "/projects",
        json={"name": "Electrical BOQ 2026-Q4", "description": "LV switchgear tender"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["name"] == "Electrical BOQ 2026-Q4"
    assert body["description"] == "LV switchgear tender"
    assert body["status"] == "draft"
    UUID(body["id"])  # raises if not a UUID


def test_create_project_requires_name(v2_buyer_client):
    assert v2_buyer_client.post("/projects", json={}).status_code == 422
    assert v2_buyer_client.post("/projects", json={"name": ""}).status_code == 422


def test_create_project_accepts_explicit_status(v2_buyer_client):
    resp = v2_buyer_client.post(
        "/projects",
        json={"name": "Switchboard panel RFQ", "status": "in_review"},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["status"] == "in_review"


def test_create_project_rejects_invalid_status(v2_buyer_client):
    resp = v2_buyer_client.post("/projects", json={"name": "X", "status": "nope"})
    assert resp.status_code == 422


def test_list_projects_includes_created(client, v2_buyer_client):
    v2_buyer_client.post("/projects", json={"name": "Alpha"})
    v2_buyer_client.post("/projects", json={"name": "Bravo"})
    resp = v2_buyer_client.get("/projects")
    assert resp.status_code == 200
    names = [p["name"] for p in resp.json()]
    assert "Alpha" in names
    assert "Bravo" in names


# ---- PUT /projects/{id} ----------------------------------------------------


def test_update_project_happy_path(client, v2_buyer_client):
    r = v2_buyer_client.post("/projects", json={"name": "to-edit"})
    pid = r.json()["id"]
    resp = v2_buyer_client.put(
        f"/projects/{pid}",
        json={
            "name": "edited-name",
            "description": "now has notes",
            "status": "in_review",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["name"] == "edited-name"
    assert body["description"] == "now has notes"
    assert body["status"] == "in_review"


def test_update_project_404(v2_buyer_client):
    resp = v2_buyer_client.put(
        "/projects/00000000-0000-0000-0000-000000000000",
        json={"name": "x", "description": None, "status": "draft"},
    )
    assert resp.status_code == 404


def test_update_project_requires_auth(anonymous_client):
    r = anonymous_client.put(
        "/projects/00000000-0000-0000-0000-000000000000",
        json={"name": "x", "description": None, "status": "draft"},
    )
    assert r.status_code == 401


# ---- DELETE /projects/{id} -------------------------------------------------


def test_delete_empty_project_returns_204_and_removes_row(client, v2_buyer_client, db_session):
    from uuid import UUID
    from app.models.project import Project

    r = v2_buyer_client.post("/projects", json={"name": "to-delete-empty"})
    pid = r.json()["id"]
    resp = v2_buyer_client.delete(f"/projects/{pid}")
    assert resp.status_code == 204
    assert db_session.get(Project, UUID(pid)) is None


def test_delete_project_with_documents_is_blocked_409(client, v2_buyer_client, storage_root):
    r = v2_buyer_client.post("/projects", json={"name": "to-delete-with-docs"})
    pid = r.json()["id"]
    # Attach a document so the dependency guard fires.
    up = v2_buyer_client.post(
        "/documents",
        data={"project_id": pid, "type": "boq"},
        files={"file": ("boq.pdf", b"%PDF-1.4 fake", "application/pdf")},
    )
    assert up.status_code == 201, up.text
    resp = v2_buyer_client.delete(f"/projects/{pid}")
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert detail["code"] == "project_has_dependent_data"
    assert detail["dependent_counts"].get("documents") == 1


def test_delete_project_404(v2_buyer_client):
    resp = v2_buyer_client.delete("/projects/00000000-0000-0000-0000-000000000000")
    assert resp.status_code == 404


def test_delete_project_requires_auth(anonymous_client):
    r = anonymous_client.delete("/projects/00000000-0000-0000-0000-000000000000")
    assert r.status_code == 401

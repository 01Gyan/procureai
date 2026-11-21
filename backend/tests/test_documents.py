from pathlib import Path


def _create_project(client, name: str = "Doc test project") -> dict:
    resp = client.post("/projects", json={"name": name})
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_upload_document_happy_path(client, storage_root: Path):
    project = _create_project(client)
    files = {"file": ("boq.pdf", b"%PDF-1.4 fake test content", "application/pdf")}
    data = {"project_id": project["id"], "type": "boq"}

    resp = client.post("/documents", data=data, files=files)

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["project_id"] == project["id"]
    assert body["type"] == "boq"
    assert body["filename"] == "boq.pdf"
    assert body["parse_status"] == "pending"
    assert body["storage_ref"].endswith(".pdf")

    # File physically landed in the overridden storage root — not in the
    # real backend/storage/ directory.
    stored_path = storage_root / body["storage_ref"]
    assert stored_path.is_file()
    assert stored_path.read_bytes() == b"%PDF-1.4 fake test content"


def test_upload_document_missing_project_returns_404(client):
    files = {"file": ("x.pdf", b"content", "application/pdf")}
    data = {"project_id": "00000000-0000-0000-0000-000000000000", "type": "boq"}
    assert client.post("/documents", data=data, files=files).status_code == 404


def test_upload_document_rejects_unsupported_extension(client):
    project = _create_project(client, name="Ext test")
    files = {"file": ("x.exe", b"content", "application/octet-stream")}
    data = {"project_id": project["id"], "type": "boq"}
    assert client.post("/documents", data=data, files=files).status_code == 415


def test_upload_document_rejects_empty_file(client):
    project = _create_project(client, name="Empty test")
    files = {"file": ("x.pdf", b"", "application/pdf")}
    data = {"project_id": project["id"], "type": "boq"}
    assert client.post("/documents", data=data, files=files).status_code == 400


def test_upload_document_rejects_file_over_size_limit(client, monkeypatch):
    monkeypatch.setattr("app.storage.MAX_FILE_SIZE_BYTES", 32)
    project = _create_project(client, name="Too-big test")
    files = {"file": ("x.pdf", b"x" * 1024, "application/pdf")}
    data = {"project_id": project["id"], "type": "boq"}
    assert client.post("/documents", data=data, files=files).status_code == 413


def test_upload_document_rejects_invalid_type_enum(client):
    project = _create_project(client, name="Enum test")
    files = {"file": ("x.pdf", b"content", "application/pdf")}
    data = {"project_id": project["id"], "type": "nope"}
    assert client.post("/documents", data=data, files=files).status_code == 422

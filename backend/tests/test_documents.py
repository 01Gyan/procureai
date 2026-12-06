from pathlib import Path


def _create_project(v2_buyer_client, name: str = "Doc test project") -> dict:
    resp = v2_buyer_client.post("/projects", json={"name": name})
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_upload_document_happy_path(client, v2_buyer_client,storage_root: Path):
    project = _create_project(v2_buyer_client)
    files = {"file": ("boq.pdf", b"%PDF-1.4 fake test content", "application/pdf")}
    data = {"project_id": project["id"], "type": "boq"}

    resp = v2_buyer_client.post("/documents", data=data, files=files)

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


def test_upload_document_missing_project_returns_404(v2_buyer_client):
    files = {"file": ("x.pdf", b"content", "application/pdf")}
    data = {"project_id": "00000000-0000-0000-0000-000000000000", "type": "boq"}
    assert v2_buyer_client.post("/documents", data=data, files=files).status_code == 404


def test_upload_document_rejects_unsupported_extension(v2_buyer_client):
    project = _create_project(v2_buyer_client, name="Ext test")
    files = {"file": ("x.exe", b"content", "application/octet-stream")}
    data = {"project_id": project["id"], "type": "boq"}
    assert v2_buyer_client.post("/documents", data=data, files=files).status_code == 415


def test_upload_document_rejects_empty_file(v2_buyer_client):
    project = _create_project(v2_buyer_client, name="Empty test")
    files = {"file": ("x.pdf", b"", "application/pdf")}
    data = {"project_id": project["id"], "type": "boq"}
    assert v2_buyer_client.post("/documents", data=data, files=files).status_code == 400


def test_upload_document_rejects_file_over_size_limit(v2_buyer_client, monkeypatch):
    monkeypatch.setattr("app.storage.MAX_FILE_SIZE_BYTES", 32)
    project = _create_project(v2_buyer_client, name="Too-big test")
    files = {"file": ("x.pdf", b"x" * 1024, "application/pdf")}
    data = {"project_id": project["id"], "type": "boq"}
    assert v2_buyer_client.post("/documents", data=data, files=files).status_code == 413


def test_upload_document_rejects_invalid_type_enum(v2_buyer_client):
    project = _create_project(v2_buyer_client, name="Enum test")
    files = {"file": ("x.pdf", b"content", "application/pdf")}
    data = {"project_id": project["id"], "type": "nope"}
    assert v2_buyer_client.post("/documents", data=data, files=files).status_code == 422


# ---- GET /projects/{id}/documents --------------------------------------------


def test_list_project_documents_returns_project_scoped_rows(client, v2_buyer_client):
    project = _create_project(v2_buyer_client, name="Listing test")
    other = _create_project(v2_buyer_client, name="Listing test — other")
    # Upload two to our project, one to another so we can see the scope filter.
    for name, proj_id, doc_type in (
        ("boq.pdf", project["id"], "boq"),
        ("quote.pdf", project["id"], "quotation"),
        ("other.pdf", other["id"], "boq"),
    ):
        r = v2_buyer_client.post(
            "/documents",
            data={"project_id": proj_id, "type": doc_type},
            files={"file": (name, b"%PDF-1.4 x", "application/pdf")},
        )
        assert r.status_code == 201, r.text

    resp = v2_buyer_client.get(f"/projects/{project['id']}/documents")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body) == 2
    filenames = {row["filename"] for row in body}
    assert filenames == {"boq.pdf", "quote.pdf"}
    for row in body:
        assert row["project_id"] == project["id"]
        assert row["parse_status"] == "pending"
        # Storage path is not exposed through this endpoint.
        assert "storage_ref" not in row


def test_list_project_documents_empty_list_for_project_without_docs(client, v2_buyer_client):
    project = _create_project(v2_buyer_client, name="Empty docs test")
    resp = v2_buyer_client.get(f"/projects/{project['id']}/documents")
    assert resp.status_code == 200
    assert resp.json() == []


def test_list_project_documents_nonexistent_project_returns_404(client, v2_buyer_client):
    resp = v2_buyer_client.get("/projects/00000000-0000-0000-0000-000000000000/documents")
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"].lower()


# ---- DELETE /documents/{id} --------------------------------------------------


def _upload(v2_buyer_client, project_id: str, name: str = "x.pdf", doc_type: str = "boq") -> dict:
    r = v2_buyer_client.post(
        "/documents",
        data={"project_id": project_id, "type": doc_type},
        files={"file": (name, b"%PDF-1.4 fake test content", "application/pdf")},
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_delete_document_happy_path_returns_204_and_removes_file(
    client, v2_buyer_client, storage_root: Path,
):
    project = _create_project(v2_buyer_client, name="Delete HP")
    doc = _upload(v2_buyer_client, project["id"], name="to-delete.pdf")
    stored_path = storage_root / doc["storage_ref"]
    assert stored_path.is_file()

    resp = v2_buyer_client.delete(f"/documents/{doc['id']}")

    assert resp.status_code == 204, resp.text
    assert resp.content == b""
    # DB row gone — the project listing no longer carries it.
    listing = v2_buyer_client.get(f"/projects/{project['id']}/documents").json()
    assert listing == []
    # File on disk gone too.
    assert not stored_path.exists()


def test_delete_document_missing_returns_404(client, v2_buyer_client):
    resp = v2_buyer_client.delete("/documents/00000000-0000-0000-0000-000000000000")
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"].lower()


def test_delete_document_scoped_to_project_leaves_siblings_untouched(
    client, v2_buyer_client, storage_root: Path,
):
    project = _create_project(v2_buyer_client, name="Scope test")
    other = _create_project(v2_buyer_client, name="Scope test — other")
    keep_here = _upload(v2_buyer_client, project["id"], name="keep-here.pdf")
    drop_here = _upload(v2_buyer_client, project["id"], name="drop-here.pdf")
    keep_other = _upload(v2_buyer_client, other["id"], name="keep-other.pdf")

    resp = v2_buyer_client.delete(f"/documents/{drop_here['id']}")
    assert resp.status_code == 204

    this_listing = v2_buyer_client.get(f"/projects/{project['id']}/documents").json()
    assert {r["filename"] for r in this_listing} == {"keep-here.pdf"}
    other_listing = v2_buyer_client.get(f"/projects/{other['id']}/documents").json()
    assert {r["filename"] for r in other_listing} == {"keep-other.pdf"}
    # Sibling files untouched on disk.
    assert (storage_root / keep_here["storage_ref"]).is_file()
    assert (storage_root / keep_other["storage_ref"]).is_file()
    # Deleted file truly gone.
    assert not (storage_root / drop_here["storage_ref"]).exists()


def test_delete_document_with_already_missing_file_still_returns_204(
    client, v2_buyer_client, storage_root: Path,
):
    """File swept externally — DELETE must still unlink the row cleanly."""
    project = _create_project(v2_buyer_client, name="Orphan file test")
    doc = _upload(v2_buyer_client, project["id"], name="orphan.pdf")
    stored_path = storage_root / doc["storage_ref"]
    stored_path.unlink()  # simulate external cleanup
    assert not stored_path.exists()

    resp = v2_buyer_client.delete(f"/documents/{doc['id']}")
    assert resp.status_code == 204
    listing = v2_buyer_client.get(f"/projects/{project['id']}/documents").json()
    assert listing == []


# ---- GET /projects/{pid}/documents/{did}/content ---------------------------


_MIN_PDF_BYTES = b"%PDF-1.4\n%fake test content\n%%EOF"


def test_get_document_content_returns_pdf_inline_for_authorized_project(
    client, v2_buyer_client, storage_root: Path,
):
    project = _create_project(v2_buyer_client, name="View PDF")
    doc = _upload(v2_buyer_client, project["id"], name="boq.pdf")

    resp = v2_buyer_client.get(f"/projects/{project['id']}/documents/{doc['id']}/content")

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/pdf")
    disp = resp.headers["content-disposition"]
    assert "inline" in disp and "boq.pdf" in disp
    assert resp.headers.get("x-content-type-options") == "nosniff"
    assert resp.content == _MIN_PDF_BYTES.replace(_MIN_PDF_BYTES, b"%PDF-1.4 fake test content") or resp.content.startswith(b"%PDF")


def test_get_document_content_404_on_unknown_document(client, v2_buyer_client):
    project = _create_project(v2_buyer_client, name="View 404 missing")
    resp = v2_buyer_client.get(
        f"/projects/{project['id']}/documents/00000000-0000-0000-0000-000000000000/content"
    )
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"].lower()


def test_get_document_content_404_when_document_belongs_to_another_project(
    client, v2_buyer_client,
):
    project = _create_project(v2_buyer_client, name="Owning project")
    other = _create_project(v2_buyer_client, name="Other project")
    doc = _upload(v2_buyer_client, project["id"], name="boq.pdf")

    resp = v2_buyer_client.get(f"/projects/{other['id']}/documents/{doc['id']}/content")

    # Same shape as truly-missing — never confirm the doc exists elsewhere.
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"].lower()


def test_get_document_content_422_on_malformed_uuid(client, v2_buyer_client):
    project = _create_project(v2_buyer_client, name="View 422 bad uuid")
    resp = v2_buyer_client.get(f"/projects/{project['id']}/documents/not-a-uuid/content")
    assert resp.status_code == 422


def test_get_document_content_415_on_non_pdf(client, v2_buyer_client):
    project = _create_project(v2_buyer_client, name="View 415 xlsx")
    r = v2_buyer_client.post(
        "/documents",
        data={"project_id": project["id"], "type": "boq"},
        files={
            "file": (
                "boq.xlsx",
                b"PK\x03\x04 fake xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
        },
    )
    assert r.status_code == 201, r.text
    doc = r.json()
    resp = v2_buyer_client.get(f"/projects/{project['id']}/documents/{doc['id']}/content")
    assert resp.status_code == 415
    assert resp.json()["detail"] == "unsupported_media_type_for_inline_preview"


def test_get_document_content_path_traversal_storage_ref_is_404(
    client, v2_buyer_client, db_session, storage_root: Path,
):
    """Hand-poisoning storage_ref with a traversal payload must not escape."""
    from uuid import UUID
    from app.models.document import Document
    project = _create_project(v2_buyer_client, name="View path traversal")
    doc = _upload(v2_buyer_client, project["id"], name="boq.pdf")

    # Overwrite storage_ref to point outside the storage root.
    row = db_session.get(Document, UUID(doc["id"]))
    row.storage_ref = "../etc_passwd_fake"
    db_session.flush()

    resp = v2_buyer_client.get(f"/projects/{project['id']}/documents/{doc['id']}/content")
    assert resp.status_code == 404


def test_delete_document_cascades_to_parsed_boq_items(client, v2_buyer_client,db_session, storage_root: Path):
    """DB cascade (ondelete=CASCADE on boq_item.source_document_id) must fire."""
    from uuid import UUID
    from decimal import Decimal
    from sqlalchemy import select
    from app.models.boq_item import BoqItem
    from app.models.document import Document

    project = _create_project(v2_buyer_client, name="Cascade test")
    doc = _upload(v2_buyer_client, project["id"], name="cascade.pdf")
    # Insert a BoqItem directly against this document via the ORM so we can
    # observe the cascade without running the real parser.
    db_session.add(BoqItem(
        project_id=UUID(project["id"]),
        source_document_id=UUID(doc["id"]),
        line_no=1,
        description="MCCB 100A",
        quantity=Decimal("1"),
        unit="pcs",
    ))
    db_session.commit()
    pre = db_session.scalars(
        select(BoqItem).where(BoqItem.source_document_id == UUID(doc["id"]))
    ).all()
    assert len(pre) == 1

    resp = v2_buyer_client.delete(f"/documents/{doc['id']}")
    assert resp.status_code == 204

    db_session.expire_all()
    post = db_session.scalars(
        select(BoqItem).where(BoqItem.source_document_id == UUID(doc["id"]))
    ).all()
    assert post == []
    assert db_session.get(Document, UUID(doc["id"])) is None


# ---- V1 ephemeral storage: 410 on missing stored file ----------------------


def test_content_returns_410_when_stored_file_missing(client, v2_buyer_client,storage_root: Path):
    """A restart on Render Free wipes backend/storage/. Simulate by deleting
    the file after upload and expect 410 file_missing_after_restart from
    /content, so the UI can prompt a re-upload instead of hitting an opaque
    404 that conflates with doc-not-found-in-project."""
    project = _create_project(v2_buyer_client, name="Ephemeral content")
    doc = _upload(v2_buyer_client, project["id"], name="boq.pdf")
    (storage_root / doc["storage_ref"]).unlink()

    resp = v2_buyer_client.get(f"/projects/{project['id']}/documents/{doc['id']}/content")
    assert resp.status_code == 410
    assert resp.json()["detail"] == "file_missing_after_restart"


def test_extract_returns_410_when_stored_file_missing(client, v2_buyer_client,storage_root: Path):
    project = _create_project(v2_buyer_client, name="Ephemeral extract")
    doc = _upload(v2_buyer_client, project["id"], name="x.pdf")
    (storage_root / doc["storage_ref"]).unlink()

    resp = v2_buyer_client.post(f"/documents/{doc['id']}/extract")
    assert resp.status_code == 410
    assert resp.json()["detail"] == "file_missing_after_restart"


def test_parse_items_returns_410_when_stored_file_missing(
    client, v2_buyer_client, db_session, storage_root: Path,
):
    """parse-items requires parse_status='parsed'; force that state then drop
    the file to isolate the 410 branch from the normal 409 pre-condition."""
    from uuid import UUID
    from app.models.document import Document, DocumentParseStatus

    project = _create_project(v2_buyer_client, name="Ephemeral parse")
    doc = _upload(v2_buyer_client, project["id"], name="boq.pdf")
    row = db_session.get(Document, UUID(doc["id"]))
    row.parse_status = DocumentParseStatus.PARSED.value
    db_session.flush()
    (storage_root / doc["storage_ref"]).unlink()

    resp = v2_buyer_client.post(f"/documents/{doc['id']}/parse-items")
    assert resp.status_code == 410
    assert resp.json()["detail"] == "file_missing_after_restart"


def test_normal_flow_still_returns_200_after_guard_added(client, v2_buyer_client,storage_root: Path):
    """Regression: the 410 guard must not break the happy path where the file
    exists."""
    project = _create_project(v2_buyer_client, name="Guard regression")
    doc = _upload(v2_buyer_client, project["id"], name="boq.pdf")
    # /content happy path keeps working.
    resp = v2_buyer_client.get(f"/projects/{project['id']}/documents/{doc['id']}/content")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/pdf")


def test_storage_root_env_override_is_honoured(tmp_path, monkeypatch):
    """Setting STORAGE_ROOT redirects the default DocumentStore to that path.
    Verifies the env-driven default without touching the test ``storage_root``
    fixture (which injects an explicit root via FastAPI dependency override)."""
    from app import storage as storage_mod
    from app.config import Settings

    override = tmp_path / "custom-store"
    # Point the module-level settings reader at a Settings instance that
    # carries our override, so DocumentStore()._default_root() picks it up.
    monkeypatch.setattr(
        storage_mod,
        "get_settings",
        lambda: Settings(storage_root=str(override)),
    )
    store = storage_mod.DocumentStore()
    assert store.root == override
    assert override.is_dir()


def test_storage_root_blank_falls_back_to_default(monkeypatch):
    """An empty STORAGE_ROOT setting (or missing env var) must resolve to the
    baked-in backend/storage/ path, not raise or pick up CWD."""
    from app import storage as storage_mod
    from app.config import Settings

    monkeypatch.setattr(
        storage_mod,
        "get_settings",
        lambda: Settings(storage_root=""),
    )
    assert storage_mod._default_root() == storage_mod._DEFAULT_STORAGE_ROOT

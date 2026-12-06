"""Document download + supplier org self-rename — DB-free handler tests.

Handlers are called directly with stub db / store / tenant objects, so NO
database is touched (runs under the unreachable sentinel ``DATABASE_URL``).
Covers the new ``projects.get_document_download`` (any file type, attachment),
the unchanged 415-for-non-PDF behaviour of ``get_document_content`` after the
shared-helper refactor, and ``supplier_portal.rename_supplier_organization``.
HTTP role/tenant gating is the shared ``require_v2_tenant_scope`` dependency,
covered by the existing V2 suites.
"""

from __future__ import annotations

import types
import uuid
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from app.api import projects as projects_mod
from app.api import supplier_portal
from app.models.document import Document
from app.models.organization import Organization, OrganizationKind
from app.models.organization_membership import MembershipRole
from app.schemas.account import OrganizationRenameIn
from app.security.tenant_auth import TenantContext


# ---- document download ---------------------------------------------------


def _doc(project_id: uuid.UUID, filename: str, storage_ref: str) -> Document:
    d = Document(project_id=project_id, filename=filename, storage_ref=storage_ref)
    d.id = uuid.uuid4()
    return d


class _DocDB:
    def __init__(self, doc: Document | None):
        self._doc = doc

    def get(self, model, _pk):
        return self._doc if model is Document else None


def _store(tmp_path):
    return types.SimpleNamespace(root=tmp_path)


def test_download_serves_non_pdf_as_attachment(tmp_path):
    pid = uuid.uuid4()
    (tmp_path / "quote.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    doc = _doc(pid, "quote.csv", "quote.csv")
    resp = projects_mod.get_document_download(pid, doc.id, _DocDB(doc), _store(tmp_path))
    # A concrete (platform-dependent) media type is guessed — never octet-stream
    # for a known extension — and the file is served as a named attachment.
    assert resp.media_type and resp.media_type != "application/octet-stream"
    assert resp.headers["content-disposition"].startswith("attachment")
    assert "quote.csv" in resp.headers["content-disposition"]


def test_download_pdf_also_attachment(tmp_path):
    pid = uuid.uuid4()
    (tmp_path / "boq.pdf").write_bytes(b"%PDF-1.4 ...")
    doc = _doc(pid, "boq.pdf", "boq.pdf")
    resp = projects_mod.get_document_download(pid, doc.id, _DocDB(doc), _store(tmp_path))
    assert resp.media_type == "application/pdf"
    assert resp.headers["content-disposition"].startswith("attachment")


def test_download_unknown_type_falls_back_to_octet_stream(tmp_path):
    pid = uuid.uuid4()
    (tmp_path / "f.bin").write_bytes(b"\x00\x01")
    doc = _doc(pid, "f.bin", "f.bin")
    resp = projects_mod.get_document_download(pid, doc.id, _DocDB(doc), _store(tmp_path))
    assert resp.media_type == "application/octet-stream"


def test_download_404_when_doc_missing_or_wrong_project(tmp_path):
    with pytest.raises(HTTPException) as exc:
        projects_mod.get_document_download(uuid.uuid4(), uuid.uuid4(), _DocDB(None), _store(tmp_path))
    assert exc.value.status_code == 404


def test_download_404_on_path_traversal(tmp_path):
    pid = uuid.uuid4()
    doc = _doc(pid, "evil", "../../etc/passwd")
    with pytest.raises(HTTPException) as exc:
        projects_mod.get_document_download(pid, doc.id, _DocDB(doc), _store(tmp_path))
    assert exc.value.status_code == 404


def test_download_410_when_file_missing(tmp_path):
    pid = uuid.uuid4()
    doc = _doc(pid, "gone.csv", "gone.csv")  # never written to tmp_path
    with pytest.raises(HTTPException) as exc:
        projects_mod.get_document_download(pid, doc.id, _DocDB(doc), _store(tmp_path))
    assert exc.value.status_code == 410


def test_content_still_rejects_non_pdf_after_refactor(tmp_path):
    pid = uuid.uuid4()
    (tmp_path / "q.csv").write_text("x", encoding="utf-8")
    doc = _doc(pid, "q.csv", "q.csv")
    with pytest.raises(HTTPException) as exc:
        projects_mod.get_document_content(pid, doc.id, _DocDB(doc), _store(tmp_path))
    assert exc.value.status_code == 415


# ---- supplier org self-rename --------------------------------------------


def _org(kind: str = OrganizationKind.SUPPLIER.value, name: str = "Volt Supplies") -> Organization:
    o = Organization(kind=kind, name=name, status="active")
    o.id = uuid.uuid4()
    o.created_at = datetime.now(timezone.utc)
    return o


class _OrgDB:
    def __init__(self, org: Organization | None, members: int = 0):
        self._org, self._members = org, members
        self.committed = False

    def get(self, model, _pk):
        return self._org if model is Organization else None

    def scalar(self, _stmt):
        return self._members

    def commit(self):
        self.committed = True

    def refresh(self, _obj):
        pass


def _tenant(org: Organization, role: str) -> TenantContext:
    return TenantContext(organization_id=org.id, organization_kind=org.kind, user_id=uuid.uuid4(), role=role)


def _request():
    return types.SimpleNamespace(state=types.SimpleNamespace(request_id="rid"))


def test_supplier_rename_updates_and_audits(monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(supplier_portal, "emit_audit", lambda db, **kw: calls.append(kw))
    org = _org(name="Old Supplier")
    db = _OrgDB(org, members=2)
    out = supplier_portal.rename_supplier_organization(
        payload=OrganizationRenameIn(name="  New Supplier  "), request=_request(),
        tenant=_tenant(org, MembershipRole.SUPPLIER_OWNER_ADMIN.value), db=db,
    )
    assert org.name == "New Supplier" and db.committed is True
    assert out.name == "New Supplier" and out.member_count == 2
    assert calls[0]["action"] == "organization.renamed"
    assert calls[0]["metadata"] == {"before": "Old Supplier", "after": "New Supplier"}


def test_supplier_rename_404_when_not_a_supplier_org(monkeypatch):
    monkeypatch.setattr(supplier_portal, "emit_audit", lambda db, **kw: None)
    org = _org(kind=OrganizationKind.BUYER.value)
    with pytest.raises(HTTPException) as exc:
        supplier_portal.rename_supplier_organization(
            payload=OrganizationRenameIn(name="Nope"), request=_request(),
            tenant=_tenant(org, MembershipRole.SUPPLIER_OWNER_ADMIN.value), db=_OrgDB(org),
        )
    assert exc.value.status_code == 404


def test_supplier_rename_422_on_blank_name(monkeypatch):
    monkeypatch.setattr(supplier_portal, "emit_audit", lambda db, **kw: None)
    org = _org()
    with pytest.raises(HTTPException) as exc:
        supplier_portal.rename_supplier_organization(
            payload=OrganizationRenameIn(name="   "), request=_request(),
            tenant=_tenant(org, MembershipRole.SUPPLIER_OWNER_ADMIN.value), db=_OrgDB(org),
        )
    assert exc.value.status_code == 422


# ---- submit_quotation: tight per-endpoint file-type allowlist ------------
#
# The general document store accepts .pdf/.xlsx/.xls/.csv/.docx/.doc, but a
# supplier may only upload a priced-row-shaped quotation — .pdf, .xlsx, .xls.
# The endpoint rejects everything else with 415 BEFORE touching storage so
# the browser's advisory `accept` attribute is not relied on and no file is
# written to disk for a refused extension.


class _AccessDB:
    """Enough of a Session to satisfy ``_access`` for a stub ProjectSupplierAccess."""

    def __init__(self, access):
        self._access = access
        self.added: list = []
        self.committed = False

    def get(self, _model, _pk):
        return self._access

    def add(self, x):
        self.added.append(x)

    def flush(self):  # pragma: no cover — trivial
        pass

    def commit(self):  # pragma: no cover — must not run on refused uploads
        self.committed = True

    def refresh(self, _obj):  # pragma: no cover
        pass


class _ExplodingStore:
    """Any save() call means the validator let the upload through — fail loudly."""

    def __init__(self, tmp_path):
        self.root = tmp_path

    def save(self, _upload):  # pragma: no cover — must not be reached
        raise AssertionError("storage.save must never be called for a refused extension")


def _supplier_tenant() -> TenantContext:
    return TenantContext(
        organization_id=uuid.uuid4(),
        organization_kind=OrganizationKind.SUPPLIER.value,
        user_id=uuid.uuid4(),
        role=MembershipRole.SUPPLIER_OWNER_ADMIN.value,
    )


def _accepted_access(tenant: TenantContext):
    from app.models.supplier_engagement import AccessStatus

    a = types.SimpleNamespace(
        id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        buyer_organization_id=uuid.uuid4(),
        supplier_organization_id=tenant.organization_id,
        status=AccessStatus.ACCEPTED.value,
        submitted_at=None,
    )
    return a


def _upload(name: str):
    """Minimal UploadFile stand-in; only .filename is read before the reject."""
    return types.SimpleNamespace(filename=name)


@pytest.mark.parametrize("bad_name", [
    "quote.docx",
    "quote.doc",
    "data.csv",
    "scan.png",
    "archive.zip",
    "noext",
    "trailing.PDF.exe",
])
def test_submit_quotation_refuses_non_pdf_non_excel_with_415(tmp_path, bad_name):
    tenant = _supplier_tenant()
    access = _accepted_access(tenant)
    db = _AccessDB(access)
    with pytest.raises(HTTPException) as exc:
        supplier_portal.submit_quotation(
            access_id=access.id, request=_request(),
            file=_upload(bad_name),  # type: ignore[arg-type]
            tenant=tenant, db=db, store=_ExplodingStore(tmp_path),  # type: ignore[arg-type]
        )
    assert exc.value.status_code == 415
    assert "unsupported_quotation_format" in exc.value.detail
    # Nothing was persisted; no commit ran.
    assert db.added == [] and db.committed is False


@pytest.mark.parametrize("good_name", [
    "quote.pdf",
    "quote.PDF",
    "pricing.xlsx",
    "pricing.XLS",
    "legacy.xls",
])
def test_submit_quotation_accepts_pdf_and_excel_extensions(monkeypatch, tmp_path, good_name):
    """The allowlist must be case-insensitive and let the three accepted
    formats through to the storage layer (where the general upload path
    continues). We stop at the storage call so no DB is touched."""
    tenant = _supplier_tenant()
    access = _accepted_access(tenant)
    db = _AccessDB(access)

    class _StopAtStorage:
        root = tmp_path
        called_with: list = []

        def save(self, upload):
            # Reached: validator let it through. Raise a sentinel so we
            # never actually touch the DB in this unit test.
            _StopAtStorage.called_with.append(upload.filename)
            raise RuntimeError("storage reached")

    store = _StopAtStorage()
    with pytest.raises(RuntimeError, match="storage reached"):
        supplier_portal.submit_quotation(
            access_id=access.id, request=_request(),
            file=_upload(good_name),  # type: ignore[arg-type]
            tenant=tenant, db=db, store=store,  # type: ignore[arg-type]
        )
    assert store.called_with == [good_name]


def test_submit_quotation_blank_filename_is_refused_as_415(tmp_path):
    """A client that sends an empty / whitespace filename is treated as
    an unsupported extension (there is no way to tell what it is)."""
    tenant = _supplier_tenant()
    access = _accepted_access(tenant)
    db = _AccessDB(access)
    with pytest.raises(HTTPException) as exc:
        supplier_portal.submit_quotation(
            access_id=access.id, request=_request(),
            file=_upload("   "),  # type: ignore[arg-type]
            tenant=tenant, db=db, store=_ExplodingStore(tmp_path),  # type: ignore[arg-type]
        )
    assert exc.value.status_code == 415

"""T31 Phase 3.6f-06 — audit emission wired into POST /projects.

Two tests only:
  1. happy path: a successful POST /projects creates ONE project row and
     ONE matching audit_event row inside the same transaction.
  2. rollback: if emit_audit raises (simulated via monkeypatch), neither
     the project row nor an audit row persists — the shared session
     rolls back both.

Runs under SAVEPOINT on procureai_t31_migration_test.
"""

import io
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CSRF_COOKIE, SESSION_COOKIE, _issue_session_v2
from app.models.anomaly_flag import AnomalyFlag, AnomalyStatus
from app.models.audit_event import AuditEvent
from app.models.boq_item import BoqItem
from app.models.compliance_check import ComplianceCheck, ComplianceResult
from app.models.document import Document, DocumentParseStatus, DocumentType
from app.models.item_match import ItemMatch, MatchStatus
from app.storage import DocumentStore
from app.models.organization import Organization, OrganizationKind, OrganizationStatus
from app.models.organization_membership import MembershipRole, OrganizationMembership
from app.models.project import Project
from app.models.quote_item import QuoteItem
from app.models.supplier import Supplier
from app.models.user import User, UserStatus
from fastapi import HTTPException
from app.security.passwords import hash_password

_SECRET = "test-session-secret-0123456789abcdef"
_PW = hash_password("unused")


def _mk_buyer(db: Session):
    org = Organization(kind=OrganizationKind.BUYER.value,
                       name=f"audit-wire-{uuid.uuid4()}",
                       status=OrganizationStatus.ACTIVE.value)
    db.add(org); db.flush()
    user = User(email=f"u-{uuid.uuid4()}@x.test",
                password_hash=_PW, status=UserStatus.ACTIVE.value)
    db.add(user); db.flush()
    db.add(OrganizationMembership(
        user_id=user.id, organization_id=org.id,
        role=MembershipRole.PROCUREMENT_OFFICER.value))
    db.flush()
    return org, user


def _mint(client: TestClient, user: User, org: Organization) -> None:
    cookie, csrf, _ = _issue_session_v2(
        _SECRET, user_id=user.id, current_org_id=org.id,
        role=MembershipRole.PROCUREMENT_OFFICER.value, username=user.email,
    )
    client.cookies.set(SESSION_COOKIE, cookie)
    client.cookies.set(CSRF_COOKIE, csrf)


def test_create_project_emits_audit_row(anonymous_client: TestClient,
                                        db_session: Session) -> None:
    org, user = _mk_buyer(db_session)
    _mint(anonymous_client, user, org)

    r = anonymous_client.post(
        "/projects", json={"name": "Audit Tender", "status": "draft"},
        headers={"X-Request-ID": "trace-" + uuid.uuid4().hex[:12]},
    )
    assert r.status_code == 201, r.text
    project_id = uuid.UUID(r.json()["id"])

    # Project row visible.
    project = db_session.get(Project, project_id)
    assert project is not None
    assert project.organization_id == org.id

    # Exactly one audit row, with tenant/actor/action attribution.
    audit_rows = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == project_id)
    ).all()
    assert len(audit_rows) == 1
    ev = audit_rows[0]
    assert ev.organization_id == org.id
    assert ev.actor_user_id == user.id
    assert ev.actor_role == MembershipRole.PROCUREMENT_OFFICER.value
    assert ev.action == "project.created"
    assert ev.entity_type == "project"
    assert ev.event_metadata == {"name": "Audit Tender", "status": "draft"}
    assert ev.request_id and ev.request_id.startswith("trace-")


def test_emit_failure_prevents_commit(anonymous_client: TestClient,
                                      db_session: Session,
                                      monkeypatch: pytest.MonkeyPatch,
                                      ) -> None:
    """When emit_audit raises, the handler never reaches db.commit() — so
    in production the shared session closes with an uncommitted
    transaction and PostgreSQL rolls both rows back.

    The test harness overrides get_db with a SAVEPOINT-wrapped session
    that does NOT close on handler exit, so we assert the contract that
    actually fires in prod: db.commit() is never called.
    """
    org, user = _mk_buyer(db_session)
    _mint(anonymous_client, user, org)

    def _boom(*args, **kwargs):
        raise RuntimeError("audit emit failed")

    commits: list[int] = []
    real_commit = db_session.commit

    def _spy_commit() -> None:
        commits.append(1)
        real_commit()

    import app.api.write_v2 as wv
    monkeypatch.setattr(wv, "emit_audit", _boom)
    monkeypatch.setattr(db_session, "commit", _spy_commit)

    with pytest.raises(RuntimeError, match="audit emit failed"):
        anonymous_client.post(
            "/projects", json={"name": "Should Rollback", "status": "draft"},
        )
    assert commits == [], "db.commit() must NOT be reached when emit fails"
    # No audit row added for this tenant (emit was mocked to raise before db.add).
    assert db_session.scalar(
        select(AuditEvent).where(AuditEvent.organization_id == org.id)
    ) is None


# ---- PUT /projects/{project_id} ------------------------------------------


def _mk_project(db: Session, org: Organization, name: str = "P1") -> Project:
    p = Project(name=name, status="draft", organization_id=org.id)
    db.add(p); db.flush()
    return p


def test_update_project_emits_audit_row(anonymous_client: TestClient,
                                        db_session: Session) -> None:
    org, user = _mk_buyer(db_session)
    project = _mk_project(db_session, org, name="Original")
    _mint(anonymous_client, user, org)

    r = anonymous_client.put(
        f"/projects/{project.id}",
        json={"name": "Renamed", "description": None, "status": "in_review"},
        headers={"X-Request-ID": "trace-" + uuid.uuid4().hex[:12]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Renamed"
    assert r.json()["status"] == "in_review"

    audit_rows = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == project.id)
    ).all()
    assert len(audit_rows) == 1
    ev = audit_rows[0]
    assert ev.organization_id == org.id
    assert ev.actor_user_id == user.id
    assert ev.action == "project.updated"
    assert ev.entity_type == "project"
    assert ev.event_metadata == {"name": "Renamed", "status": "in_review"}
    assert ev.request_id and ev.request_id.startswith("trace-")


def test_update_project_emit_failure_prevents_commit(
    anonymous_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org, user = _mk_buyer(db_session)
    project = _mk_project(db_session, org, name="Keep Me")
    _mint(anonymous_client, user, org)

    def _boom(*args, **kwargs):
        raise RuntimeError("audit emit failed")

    commits: list[int] = []
    real_commit = db_session.commit

    def _spy_commit() -> None:
        commits.append(1)
        real_commit()

    import app.api.write_v2 as wv
    monkeypatch.setattr(wv, "emit_audit", _boom)
    monkeypatch.setattr(db_session, "commit", _spy_commit)

    with pytest.raises(RuntimeError, match="audit emit failed"):
        anonymous_client.put(
            f"/projects/{project.id}",
            json={"name": "Attempted Rename", "description": None, "status": "in_review"},
        )
    assert commits == []
    assert db_session.scalar(
        select(AuditEvent).where(AuditEvent.organization_id == org.id)
    ) is None


# ---- POST /documents -----------------------------------------------------


def test_upload_document_emits_audit_row(anonymous_client: TestClient,
                                         db_session: Session) -> None:
    org, user = _mk_buyer(db_session)
    project = _mk_project(db_session, org, name="Doc Host")
    _mint(anonymous_client, user, org)

    r = anonymous_client.post(
        "/documents",
        data={"project_id": str(project.id), "type": DocumentType.BOQ.value},
        files={"file": ("boq.pdf", io.BytesIO(b"%PDF-1.4\n%fake"), "application/pdf")},
        headers={"X-Request-ID": "trace-" + uuid.uuid4().hex[:12]},
    )
    assert r.status_code == 201, r.text
    doc_id = uuid.UUID(r.json()["id"])

    doc = db_session.get(Document, doc_id)
    assert doc is not None
    assert doc.organization_id == org.id
    assert doc.uploader_organization_id == org.id

    audit_rows = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == doc_id)
    ).all()
    assert len(audit_rows) == 1
    ev = audit_rows[0]
    assert ev.organization_id == org.id
    assert ev.actor_user_id == user.id
    assert ev.action == "document.uploaded"
    assert ev.entity_type == "document"
    assert ev.event_metadata == {"filename": "boq.pdf", "kind": "boq"}
    # storage_ref must NOT leak into metadata.
    assert "storage_ref" not in ev.event_metadata
    assert ev.request_id and ev.request_id.startswith("trace-")


def test_upload_document_emit_failure_prevents_commit(
    anonymous_client: TestClient,
    db_session: Session,
    storage_root,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When emit raises after store.save() succeeded, the DB rollback
    prevents the Document row from persisting. The already-written file
    on disk is orphaned — pre-existing behaviour, same gap as if
    db.commit() itself were to fail; documented here, not introduced
    by audit wiring.
    """
    org, user = _mk_buyer(db_session)
    project = _mk_project(db_session, org, name="Doc Host")
    _mint(anonymous_client, user, org)

    def _boom(*args, **kwargs):
        raise RuntimeError("audit emit failed")

    commits: list[int] = []
    real_commit = db_session.commit

    def _spy_commit() -> None:
        commits.append(1)
        real_commit()

    import app.api.write_v2 as wv
    monkeypatch.setattr(wv, "emit_audit", _boom)
    monkeypatch.setattr(db_session, "commit", _spy_commit)

    with pytest.raises(RuntimeError, match="audit emit failed"):
        anonymous_client.post(
            "/documents",
            data={"project_id": str(project.id), "type": DocumentType.BOQ.value},
            files={"file": ("x.pdf", io.BytesIO(b"%PDF-1.4"), "application/pdf")},
        )

    assert commits == [], "db.commit() must NOT be reached when emit fails"
    # No audit row (emit was mocked to raise before db.add).
    assert db_session.scalar(
        select(AuditEvent).where(AuditEvent.organization_id == org.id)
    ) is None
    # Business-row absence is a production guarantee from session.close()
    # rolling back uncommitted work; not asserted here because the test
    # harness overrides get_db with a persistent SAVEPOINT session whose
    # flushed rows stay visible until teardown. The commits==[] spy
    # above is the equivalent production-contract check.
    # Document the (pre-existing) file-orphan gap: the saved file is
    # present on disk because store.save() ran before emit raised.
    assert any(storage_root.rglob("*")), (
        "storage_root should hold the orphan file — pre-existing gap "
        "flagged in the handler docstring"
    )


# ---- 12 remaining V2 mutation wrappers (parametrized spy tests) ----------
#
# Each endpoint follows the same emit-before-delegate pattern. We prove
# wiring by replacing emit_audit with a spy and asserting one call with
# the expected (action, entity_type, entity_id); the delegate may or may
# not succeed afterwards — that's exercised by the dedicated business
# suites. Failure tests use a raising spy + commit spy to prove the
# business transaction never commits.


def _seed_doc_simple(db_session: Session, org: Organization, project: Project,
                     doc_type: str = DocumentType.BOQ.value) -> Document:
    doc = Document(
        project_id=project.id, type=doc_type,
        filename="s.pdf", storage_ref="fake/ref",
        parse_status=DocumentParseStatus.PENDING.value,
        organization_id=org.id, uploader_organization_id=org.id,
    )
    db_session.add(doc); db_session.flush()
    return doc


def _seed_supplier(db_session: Session, org: Organization) -> Supplier:
    s = Supplier(name=f"sup-{uuid.uuid4()}", organization_id=org.id)
    db_session.add(s); db_session.flush()
    return s


def _seed_match_chain(db_session: Session, org: Organization,
                      project: Project) -> tuple[BoqItem, QuoteItem, ItemMatch]:
    """Seed the minimum BoqItem + QuoteItem + ItemMatch triple."""
    doc = _seed_doc_simple(db_session, org, project)
    boq = BoqItem(project_id=project.id, source_document_id=doc.id,
                  line_no=1, description="BOQ L1")
    db_session.add(boq); db_session.flush()
    qdoc = _seed_doc_simple(db_session, org, project,
                            DocumentType.QUOTATION.value)
    q = QuoteItem(project_id=project.id, source_document_id=qdoc.id,
                  line_no=1, description="Q L1", unit_price=Decimal("10"),
                  quantity=Decimal("1"))
    db_session.add(q); db_session.flush()
    m = ItemMatch(project_id=project.id, boq_item_id=boq.id,
                  quote_item_id=q.id, similarity_score=Decimal("0.5"),
                  status=MatchStatus.SUGGESTED.value)
    db_session.add(m); db_session.flush()
    return boq, q, m


# Delegate stubs. Each raises HTTPException with a non-success status so
# FastAPI returns a response cleanly (no bubbling 500) and the spy test
# can assert on the emit call that already happened. The failure test
# never reaches the delegate because emit_audit raises first.
def _stub_delegate(*args, **kwargs):
    raise HTTPException(status_code=599, detail="stub_delegate")


# Setup function returns (method, url, kwargs, action, entity_type, entity_id).
# Specs beyond the first 7 stub the downstream V1 delegate so the test
# exercises only the wrapper's emit wiring, not any business logic.
_WIRING_SPECS = [
    pytest.param("seed_attributes", id="project.attributes_seeded"),
    pytest.param("suggest_matches", id="project.matches_suggested"),
    pytest.param("run_speccheck", id="project.speccheck_ran"),
    pytest.param("run_anomaly", id="project.anomaly_scan_ran"),
    pytest.param("extract_doc", id="document.extracted"),
    pytest.param("parse_items", id="document.items_parsed"),
    pytest.param("confirm_match", id="match.confirmed"),
    pytest.param("reject_match", id="match.rejected"),
    pytest.param("override_check", id="compliance_check.overridden"),
    pytest.param("review_flag", id="anomaly_flag.reviewed"),
    pytest.param("submit_review", id="review.submitted"),
    pytest.param("link_supplier", id="document.supplier_linked"),
]


def _build_call(spec: str, db_session: Session, org: Organization,
                project: Project, monkeypatch: pytest.MonkeyPatch | None = None):
    """Return (method, url, kwargs, action, entity_type, entity_id).

    Stubs downstream V1 delegates via monkeypatch when provided so the
    wrapper test exercises only emit wiring (never touching business
    logic that might call db.rollback() or require full fixtures).
    """
    import app.api.write_v2 as wv
    if spec == "seed_attributes":
        return (
            "post", f"/projects/{project.id}/attributes/seed",
            {"data": {}, "files": {
                "boq_attributes": ("a.json", io.BytesIO(b"{}"), "application/json"),
                "datasheets": ("d.zip", io.BytesIO(b"PK\x05\x06" + b"\x00" * 18), "application/zip"),
            }},
            "project.attributes_seeded", "project", project.id,
        )
    if spec == "suggest_matches":
        return ("post", f"/projects/{project.id}/matches/suggest", {"json": {}},
                "project.matches_suggested", "project", project.id)
    if spec == "run_speccheck":
        return ("post", f"/projects/{project.id}/speccheck/run", {"json": {}},
                "project.speccheck_ran", "project", project.id)
    if spec == "run_anomaly":
        return ("post", f"/projects/{project.id}/anomalies/scan", {"json": {}},
                "project.anomaly_scan_ran", "project", project.id)
    if spec == "extract_doc":
        d = _seed_doc_simple(db_session, org, project)
        return ("post", f"/documents/{d.id}/extract", {},
                "document.extracted", "document", d.id)
    if spec == "parse_items":
        d = _seed_doc_simple(db_session, org, project)
        return ("post", f"/documents/{d.id}/parse-items", {},
                "document.items_parsed", "document", d.id)
    if spec == "confirm_match":
        _, _, m = _seed_match_chain(db_session, org, project)
        if monkeypatch is not None:
            monkeypatch.setattr(wv._matches_mod, "confirm_match", _stub_delegate)
        return ("post", f"/matches/{m.id}/confirm",
                {"json": {"reviewer": "tester"}},
                "match.confirmed", "match", m.id)
    if spec == "reject_match":
        _, _, m = _seed_match_chain(db_session, org, project)
        if monkeypatch is not None:
            monkeypatch.setattr(wv._matches_mod, "reject_match", _stub_delegate)
        return ("post", f"/matches/{m.id}/reject",
                {"json": {"reviewer": "tester"}},
                "match.rejected", "match", m.id)
    if spec == "override_check":
        boq, q, m = _seed_match_chain(db_session, org, project)
        c = ComplianceCheck(
            project_id=project.id, boq_item_id=boq.id, quote_item_id=q.id,
            item_match_id=m.id, attribute="voltage", required_value="230V",
            result=ComplianceResult.COMPLIANT.value, reason="seeded",
        )
        db_session.add(c); db_session.flush()
        if monkeypatch is not None:
            monkeypatch.setattr(wv._speccheck_mod, "override_compliance_check",
                                _stub_delegate)
        return ("post", f"/compliance-checks/{c.id}/override",
                {"json": {"override_result": "non_compliant",
                          "reviewer": "tester",
                          "override_reason": "manual override"}},
                "compliance_check.overridden", "compliance_check", c.id)
    if spec == "review_flag":
        boq, q, _ = _seed_match_chain(db_session, org, project)
        f = AnomalyFlag(
            project_id=project.id, boq_item_id=boq.id, quote_item_id=q.id,
            method="mad", score=Decimal("3.5"), reason="test",
            status=AnomalyStatus.OPEN.value, peer_group_size=5,
        )
        db_session.add(f); db_session.flush()
        if monkeypatch is not None:
            monkeypatch.setattr(wv._anomaly_mod, "review_flag", _stub_delegate)
        return ("post", f"/anomalies/{f.id}/review",
                {"json": {"status": "reviewed_ok", "reviewer": "tester"}},
                "anomaly_flag.reviewed", "anomaly_flag", f.id)
    if spec == "submit_review":
        s = _seed_supplier(db_session, org)
        if monkeypatch is not None:
            monkeypatch.setattr(wv._reviews_mod, "submit_review", _stub_delegate)
        return ("post", f"/projects/{project.id}/suppliers/{s.id}/review",
                {"json": {"decision": "approved", "reviewer": "tester",
                          "rationale": "ok for test"}},
                "review.submitted", "supplier", s.id)
    if spec == "link_supplier":
        d = _seed_doc_simple(db_session, org, project,
                             DocumentType.QUOTATION.value)
        sup = _seed_supplier(db_session, org)
        if monkeypatch is not None:
            monkeypatch.setattr(wv._documents_mod, "link_document_supplier",
                                _stub_delegate)
        return ("post", f"/documents/{d.id}/supplier",
                {"json": {"supplier_id": str(sup.id)}},
                "document.supplier_linked", "document", d.id)
    raise AssertionError(f"unknown spec {spec!r}")


@pytest.mark.parametrize("spec", _WIRING_SPECS)
def test_wrapper_calls_emit_with_expected_args(
    spec: str,
    anonymous_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Prove emit_audit is called once with correct (action, entity_type,
    entity_id) before the delegate, regardless of whether the delegate
    itself succeeds.
    """
    org, user = _mk_buyer(db_session)
    project = _mk_project(db_session, org, name=f"wire-{spec}")
    _mint(anonymous_client, user, org)

    calls: list[dict] = []

    def _spy(db, *, tenant, action, entity_type, entity_id, metadata=None,
             request_id=None, **extra):
        calls.append({
            "tenant_org": tenant.organization_id,
            "action": action, "entity_type": entity_type,
            "entity_id": entity_id, "metadata": metadata or {},
            "request_id": request_id,
        })

    import app.api.write_v2 as wv
    monkeypatch.setattr(wv, "emit_audit", _spy)

    method, url, kwargs, action, entity_type, entity_id = _build_call(
        spec, db_session, org, project, monkeypatch=monkeypatch,
    )
    db_session.flush()
    rid = "trace-" + uuid.uuid4().hex[:12]
    headers = dict(kwargs.get("headers") or {})
    headers["X-Request-ID"] = rid
    kwargs["headers"] = headers

    getattr(anonymous_client, method)(url, **kwargs)  # ignore status: delegate may fail

    assert len(calls) == 1, f"expected 1 emit call, got {len(calls)}: {calls}"
    c = calls[0]
    assert c["action"] == action
    assert c["entity_type"] == entity_type
    assert c["entity_id"] == entity_id
    assert c["tenant_org"] == org.id
    assert c["request_id"] == rid


@pytest.mark.parametrize("spec", _WIRING_SPECS)
def test_wrapper_emit_failure_prevents_commit(
    spec: str,
    anonymous_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org, user = _mk_buyer(db_session)
    project = _mk_project(db_session, org, name=f"fail-{spec}")
    _mint(anonymous_client, user, org)

    def _boom(*args, **kwargs):
        raise RuntimeError("audit emit failed")

    commits: list[int] = []
    real_commit = db_session.commit

    def _spy_commit() -> None:
        commits.append(1)
        real_commit()

    import app.api.write_v2 as wv
    monkeypatch.setattr(wv, "emit_audit", _boom)
    monkeypatch.setattr(db_session, "commit", _spy_commit)

    method, url, kwargs, *_ = _build_call(
        spec, db_session, org, project, monkeypatch=monkeypatch,
    )
    db_session.flush()

    with pytest.raises(RuntimeError, match="audit emit failed"):
        getattr(anonymous_client, method)(url, **kwargs)
    assert commits == [], f"commit called despite emit failure for {spec}"


# ---- DELETE /documents/{document_id} -------------------------------------


def _seed_doc_with_file(db_session: Session, storage_root, org: Organization,
                        project: Project) -> tuple[Document, "object"]:
    """Seed a Document row + a real file in storage_root. Returns (doc, path)."""
    store = DocumentStore(root=storage_root)
    from starlette.datastructures import UploadFile as _UF
    buf = io.BytesIO(b"%PDF-1.4\n%fake-for-delete-test")
    stored = store.save(_UF(file=buf, filename="target.pdf"))
    doc = Document(
        project_id=project.id, type=DocumentType.BOQ.value,
        filename=stored.original_filename, storage_ref=stored.storage_ref,
        parse_status=DocumentParseStatus.PENDING.value,
        organization_id=org.id, uploader_organization_id=org.id,
    )
    db_session.add(doc); db_session.flush()
    return doc, store.root / stored.storage_ref


def test_delete_document_emits_audit_row(anonymous_client: TestClient,
                                         db_session: Session,
                                         storage_root) -> None:
    org, user = _mk_buyer(db_session)
    project = _mk_project(db_session, org, name="Doc Host")
    doc, file_path = _seed_doc_with_file(db_session, storage_root, org, project)
    doc_id = doc.id
    assert file_path.exists()
    _mint(anonymous_client, user, org)

    r = anonymous_client.delete(
        f"/documents/{doc_id}",
        headers={"X-Request-ID": "trace-" + uuid.uuid4().hex[:12]},
    )
    assert r.status_code == 204, r.text
    assert db_session.get(Document, doc_id) is None
    assert not file_path.exists(), "delegate should unlink the file after commit"

    audit_rows = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == doc_id)
    ).all()
    assert len(audit_rows) == 1
    ev = audit_rows[0]
    assert ev.organization_id == org.id
    assert ev.actor_user_id == user.id
    assert ev.action == "document.deleted"
    assert ev.entity_type == "document"
    assert ev.event_metadata == {"filename": "target.pdf", "kind": "boq"}
    assert "storage_ref" not in ev.event_metadata
    assert ev.request_id and ev.request_id.startswith("trace-")


def test_delete_document_emit_failure_prevents_commit_and_file_unlink(
    anonymous_client: TestClient,
    db_session: Session,
    storage_root,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Emit raises before the delegate runs — so DB is not committed
    AND the physical file is NOT deleted (unlink happens after commit).
    """
    org, user = _mk_buyer(db_session)
    project = _mk_project(db_session, org, name="Doc Host")
    doc, file_path = _seed_doc_with_file(db_session, storage_root, org, project)
    doc_id = doc.id
    _mint(anonymous_client, user, org)

    def _boom(*args, **kwargs):
        raise RuntimeError("audit emit failed")

    commits: list[int] = []
    real_commit = db_session.commit

    def _spy_commit() -> None:
        commits.append(1)
        real_commit()

    import app.api.write_v2 as wv
    monkeypatch.setattr(wv, "emit_audit", _boom)
    monkeypatch.setattr(db_session, "commit", _spy_commit)

    with pytest.raises(RuntimeError, match="audit emit failed"):
        anonymous_client.delete(f"/documents/{doc_id}")

    assert commits == [], "db.commit() must NOT be reached when emit fails"
    # File still present — unlink only runs after a successful commit.
    assert file_path.exists(), (
        "physical file must NOT be unlinked when emit fails (file-unlink "
        "runs after commit by design)"
    )
    # Row still present in the shared SAVEPOINT session.
    assert db_session.get(Document, doc_id) is not None
    # No delete-audit row.
    assert db_session.scalar(
        select(AuditEvent).where(
            AuditEvent.entity_id == doc_id,
            AuditEvent.action == "document.deleted",
        )
    ) is None


# ---- DELETE /projects/{project_id} ---------------------------------------


def test_delete_project_emits_audit_row(anonymous_client: TestClient,
                                        db_session: Session) -> None:
    org, user = _mk_buyer(db_session)
    project = _mk_project(db_session, org, name="To Delete")
    project_id = project.id  # retain across delete
    _mint(anonymous_client, user, org)

    r = anonymous_client.delete(
        f"/projects/{project_id}",
        headers={"X-Request-ID": "trace-" + uuid.uuid4().hex[:12]},
    )
    assert r.status_code == 204, r.text
    # Business row gone.
    assert db_session.get(Project, project_id) is None
    # Exactly one audit row with pre-delete snapshot.
    audit_rows = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == project_id)
    ).all()
    assert len(audit_rows) == 1
    ev = audit_rows[0]
    assert ev.organization_id == org.id
    assert ev.actor_user_id == user.id
    assert ev.action == "project.deleted"
    assert ev.entity_type == "project"
    assert ev.event_metadata == {"name": "To Delete", "status": "draft"}
    assert ev.request_id and ev.request_id.startswith("trace-")


def test_delete_project_emit_failure_prevents_commit(
    anonymous_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org, user = _mk_buyer(db_session)
    project = _mk_project(db_session, org, name="Should Survive")
    project_id = project.id
    _mint(anonymous_client, user, org)

    def _boom(*args, **kwargs):
        raise RuntimeError("audit emit failed")

    commits: list[int] = []
    real_commit = db_session.commit

    def _spy_commit() -> None:
        commits.append(1)
        real_commit()

    import app.api.write_v2 as wv
    monkeypatch.setattr(wv, "emit_audit", _boom)
    monkeypatch.setattr(db_session, "commit", _spy_commit)

    with pytest.raises(RuntimeError, match="audit emit failed"):
        anonymous_client.delete(f"/projects/{project_id}")

    assert commits == [], "db.commit() must NOT be reached when emit fails"
    # Project row still present (delete never ran).
    assert db_session.get(Project, project_id) is not None
    assert db_session.scalar(
        select(AuditEvent).where(AuditEvent.organization_id == org.id)
    ) is None


# ---- POST /suppliers -----------------------------------------------------


def test_create_supplier_emits_audit_row(anonymous_client: TestClient,
                                         db_session: Session) -> None:
    org, user = _mk_buyer(db_session)
    _mint(anonymous_client, user, org)
    name = f"ACME-{uuid.uuid4()}"

    r = anonymous_client.post(
        "/suppliers", json={"name": name, "contact": "sales@acme.test"},
        headers={"X-Request-ID": "trace-" + uuid.uuid4().hex[:12]},
    )
    assert r.status_code == 201, r.text
    supplier_id = uuid.UUID(r.json()["id"])

    supplier = db_session.get(Supplier, supplier_id)
    assert supplier is not None
    assert supplier.organization_id == org.id

    audit_rows = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == supplier_id)
    ).all()
    assert len(audit_rows) == 1
    ev = audit_rows[0]
    assert ev.organization_id == org.id
    assert ev.actor_user_id == user.id
    assert ev.actor_role == MembershipRole.PROCUREMENT_OFFICER.value
    assert ev.action == "supplier.created"
    assert ev.entity_type == "supplier"
    assert ev.event_metadata == {"name": name}
    assert ev.request_id and ev.request_id.startswith("trace-")


def test_supplier_emit_failure_prevents_commit(
    anonymous_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org, user = _mk_buyer(db_session)
    _mint(anonymous_client, user, org)

    def _boom(*args, **kwargs):
        raise RuntimeError("audit emit failed")

    commits: list[int] = []
    real_commit = db_session.commit

    def _spy_commit() -> None:
        commits.append(1)
        real_commit()

    import app.api.write_v2 as wv
    monkeypatch.setattr(wv, "emit_audit", _boom)
    monkeypatch.setattr(db_session, "commit", _spy_commit)

    with pytest.raises(RuntimeError, match="audit emit failed"):
        anonymous_client.post(
            "/suppliers", json={"name": f"S-{uuid.uuid4()}", "contact": None},
        )
    assert commits == []
    assert db_session.scalar(
        select(AuditEvent).where(AuditEvent.organization_id == org.id)
    ) is None

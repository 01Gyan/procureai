"""AgentRun persistence + GET /evaluation-status.

Guards the Evaluation Summary's completion contract: a SpecCheck or
Price-Anomaly invocation must write an AgentRun row whose ``status`` is
``completed`` on success and ``failed`` on exception, regardless of how
many ComplianceCheck / AnomalyFlag rows the run itself produced. The
status endpoint reads the latest AgentRun per agent so the UI never
decides completion from downstream row counts.

The HTTP-level tests in this file run under the savepoint-mode
``db_session`` fixture. ``_record_evaluation_run`` uses a dedicated
:func:`SessionLocal` session in production so service commits/rollbacks
cannot destroy the AgentRun row; here we monkey-patch that factory to
bind the dedicated session to the same connection the test fixture
uses, in ``join_transaction_mode="create_savepoint"`` mode. That keeps
every write inside the test's outer transaction (rolled back at
fixture teardown) while still exercising the production code path.

See :mod:`tests.test_evaluation_status_durability` for a true cross-
session durability check that uses real ``SessionLocal()`` instances
and explicitly cleans up.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from sqlalchemy import select

from app.models.agent_run import AgentRun, AgentRunStatus
from app.services.attribute_seed import (
    seed_boq_attributes_from_file,
    seed_quote_attributes_from_file,
)

DATASET_DIR = (
    Path(__file__).resolve().parents[2]
    / "datasets" / "synthetic" / "electrical-v1" / "source"
)
PDF_DIR = DATASET_DIR / "pdf"


def _upload_extract_parse(client, v2_buyer_client, project_id: str, filename: str, doc_type: str) -> None:
    pdf_bytes = (PDF_DIR / filename).read_bytes()
    up = v2_buyer_client.post(
        "/documents",
        data={"project_id": project_id, "type": doc_type},
        files={"file": (filename, pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["id"]
    ex = v2_buyer_client.post(f"/documents/{doc_id}/extract")
    assert ex.status_code == 200
    pi = v2_buyer_client.post(f"/documents/{doc_id}/parse-items")
    assert pi.status_code == 200, pi.text


def _prepare(client, v2_buyer_client, db_session, name: str) -> dict:
    r = v2_buyer_client.post("/projects", json={"name": name})
    assert r.status_code == 201, r.text
    proj = r.json()
    _upload_extract_parse(client, v2_buyer_client, proj["id"], "boq.pdf", "boq")
    _upload_extract_parse(client, v2_buyer_client, proj["id"], "quotation_volteq.pdf", "quotation")
    sug = v2_buyer_client.post(
        f"/projects/{proj['id']}/matches/suggest", json={"top_k": 3},
    )
    assert sug.status_code == 200, sug.text
    seed_boq_attributes_from_file(
        db_session, uuid.UUID(proj["id"]), DATASET_DIR / "boq_attributes.json",
    )
    seed_quote_attributes_from_file(
        db_session, uuid.UUID(proj["id"]), DATASET_DIR / "datasheets.json",
    )
    db_session.flush()
    return proj


def test_evaluation_status_is_null_before_any_run(
    client, v2_buyer_client, db_session,
):
    proj = _prepare(client, v2_buyer_client, db_session, "eval status pre-run")

    r = v2_buyer_client.get(f"/projects/{proj['id']}/evaluation-status")
    assert r.status_code == 200, r.text
    assert r.json() == {"speccheck": None, "price_anomaly": None}


def test_speccheck_run_persists_completed_agentrun(
    client, v2_buyer_client, db_session,
):
    proj = _prepare(client, v2_buyer_client, db_session, "eval status speccheck")

    r = v2_buyer_client.post(f"/projects/{proj['id']}/speccheck/run")
    assert r.status_code == 200, r.text

    db_session.expire_all()
    row = db_session.scalar(
        select(AgentRun)
        .where(AgentRun.project_id == uuid.UUID(proj["id"]))
        .where(AgentRun.agent == "speccheck")
    )
    assert row is not None, "run_project_speccheck_v2 must insert one AgentRun row"
    assert row.status == AgentRunStatus.COMPLETED.value
    assert row.finished_at is not None
    assert row.error_code is None

    status = v2_buyer_client.get(f"/projects/{proj['id']}/evaluation-status").json()
    assert status["speccheck"] is not None
    assert status["speccheck"]["status"] == "completed"
    assert status["speccheck"]["finished_at"] is not None
    assert status["speccheck"]["error_code"] is None
    # Price-anomaly has not been invoked yet — must stay null.
    assert status["price_anomaly"] is None


def test_price_anomaly_run_persists_completed_agentrun(
    client, v2_buyer_client, db_session,
):
    proj = _prepare(client, v2_buyer_client, db_session, "eval status anomaly")

    r = v2_buyer_client.post(f"/projects/{proj['id']}/anomalies/scan")
    assert r.status_code == 200, r.text

    db_session.expire_all()
    row = db_session.scalar(
        select(AgentRun)
        .where(AgentRun.project_id == uuid.UUID(proj["id"]))
        .where(AgentRun.agent == "price_anomaly")
    )
    assert row is not None
    assert row.status == AgentRunStatus.COMPLETED.value
    assert row.finished_at is not None

    status = v2_buyer_client.get(f"/projects/{proj['id']}/evaluation-status").json()
    assert status["price_anomaly"]["status"] == "completed"


# Failure-path coverage lives in test_evaluation_status_durability.py. The
# shared-connection savepoint fixture cannot simulate the production
# isolation (two separate DB connections — the service's db.rollback() on
# the shared request session vs. the dedicated SessionLocal that owns
# AgentRun writes). The durability tests use real SessionLocal and prove
# that failed AgentRun rows survive service rollback.

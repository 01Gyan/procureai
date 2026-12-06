"""DB-free checks for the dashboard + T20/T24 work (no live database touched)."""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import ProgrammingError

from app.api import intelligence, platform_admin
from app.main import app
from app.services.leadtime import BASIS_SUPPLIER_CATEGORY, estimate_lead_time, prediction_interval
from app.services.semantic_speccheck import COMPLIANT, UNCLEAR, classify


# ---------------------------------------------------------------- T20
def test_prediction_interval_is_wider_than_observed_range_for_small_samples():
    lo, mid, hi = prediction_interval([20, 25, 30])
    assert lo < 20 and hi > 30 and mid == 25


def test_prediction_interval_constant_history_collapses():
    assert prediction_interval([14, 14, 14, 14]) == pytest.approx((14.0, 14.0, 14.0))


def test_prediction_interval_handles_zero_day_delivery():
    lo, mid, hi = prediction_interval([0, 7, 9, 10])
    assert lo >= 0 and lo <= mid <= hi


def test_estimate_reports_interval_and_quote_verdict():
    est = estimate_lead_time(supplier_category=[28, 30, 35, 32, 29], supplier_any=[], category_any=[], quoted_weeks=2)
    assert est.basis == BASIS_SUPPLIER_CATEGORY
    assert est.min_days <= est.expected_days <= est.max_days
    assert est.quote_vs_history == "optimistic"
    assert "prediction interval" in est.factors[0]


# ---------------------------------------------------------------- T24
@pytest.mark.parametrize("required", ["Any reputed make", "Any reputed", "Approved make", "As per approved vendor list",
                                      "Reputed brands", "any"])
def test_open_requirement_is_unclear_never_compliant(required):
    f = classify("make", required, "Siemens")
    assert f.status == UNCLEAR and f.rule == "open_requirement"


def test_or_equivalent_named_option_is_compliant():
    assert classify("make", "Schneider or equivalent", "Schneider").status == COMPLIANT


def test_or_equivalent_other_brand_needs_review():
    f = classify("make", "Schneider or equivalent", "Havells")
    assert f.status == UNCLEAR and f.rule == "or_equivalent"


def test_brand_starting_with_any_is_not_open_requirement():
    assert classify("make", "Anyang Electric", "Anyang Electric").status == COMPLIANT


def test_missing_quote_still_missing_for_open_requirement():
    assert classify("make", "Any reputed make", None).status != COMPLIANT


# ---------------------------------------------------------------- invitation status
def _inv(**kw):
    base = dict(id=uuid.uuid4(), used_at=None, expires_at=datetime.now(timezone.utc) + timedelta(days=1))
    base.update(kw)
    return SimpleNamespace(**base)


def test_invitation_status_order():
    now = datetime.now(timezone.utc)
    s = platform_admin._invitation_status
    assert s(_inv(), set(), now) == "pending"
    i = _inv()
    assert s(i, {i.id}, now) == "revoked"
    assert s(_inv(expires_at=now - timedelta(seconds=1)), set(), now) == "expired"
    used = _inv(used_at=now)
    assert s(used, {used.id}, now) == "accepted"  # accepted wins over a later revoke attempt


def test_invitation_status_accepts_naive_expiry():
    now = datetime.now(timezone.utc)
    naive = (now - timedelta(hours=1)).replace(tzinfo=None)
    assert platform_admin._invitation_status(_inv(expires_at=naive), set(), now) == "expired"


class _OneInvitationDB:
    def __init__(self, inv):
        self.inv, self.committed = inv, False

    def get(self, _model, _id):
        return self.inv

    def scalars(self, _stmt):
        return []

    def commit(self):
        self.committed = True


def test_revoke_refuses_non_pending_without_writing():
    now = datetime.now(timezone.utc)
    db = _OneInvitationDB(_inv(used_at=now))
    with pytest.raises(HTTPException) as e:
        platform_admin.revoke_invitation(uuid.uuid4(), SimpleNamespace(state=SimpleNamespace()),
                                         SimpleNamespace(user_id=uuid.uuid4(), role="platform_super_admin"), db)
    assert e.value.status_code == 409 and e.value.detail == "invitation_accepted"
    assert db.committed is False


def test_revoke_unknown_invitation_404():
    with pytest.raises(HTTPException) as e:
        platform_admin.revoke_invitation(uuid.uuid4(), SimpleNamespace(state=SimpleNamespace()),
                                         SimpleNamespace(user_id=uuid.uuid4(), role="platform_super_admin"),
                                         _OneInvitationDB(None))
    assert e.value.status_code == 404


# ---------------------------------------------------------------- preview + pending migration
def test_preview_refuses_writing_specialist_before_db_access():
    class NoDB:
        def get(self, *_a):
            raise AssertionError("must not touch the DB")

        def rollback(self):
            pass

    tenant = SimpleNamespace(organization_id=uuid.uuid4(), user_id=uuid.uuid4(), role="procurement_officer")
    with pytest.raises(HTTPException) as e:
        intelligence.preview_specialist(uuid.uuid4(), "document_ocr",
                                        intelligence.RunInput(params={}), tenant, NoDB())
    assert e.value.status_code == 409 and e.value.detail == "specialist_writes_use_run"


def test_preview_other_tenant_project_is_404():
    class OtherOrgDB:
        rolled_back = False

        def get(self, *_a):
            return SimpleNamespace(organization_id=uuid.uuid4())

        def rollback(self):
            OtherOrgDB.rolled_back = True

    tenant = SimpleNamespace(organization_id=uuid.uuid4(), user_id=uuid.uuid4(), role="procurement_officer")
    with pytest.raises(HTTPException) as e:
        intelligence.preview_specialist(uuid.uuid4(), "semantic_speccheck",
                                        intelligence.RunInput(params={}), tenant, OtherOrgDB())
    assert e.value.status_code == 404


def _programming_error(sqlstate):
    return ProgrammingError("SELECT 1", {}, SimpleNamespace(sqlstate=sqlstate))


def test_missing_table_maps_to_503_pending_migration():
    handler = app.exception_handlers[ProgrammingError]
    resp = asyncio.run(handler(None, _programming_error("42P01")))
    assert resp.status_code == 503
    assert b"feature_pending_migration" in resp.body and b"20261207_0013" in resp.body


def test_other_programming_errors_are_not_masked():
    handler = app.exception_handlers[ProgrammingError]
    with pytest.raises(ProgrammingError):
        asyncio.run(handler(None, _programming_error("42601")))


# ---------------------------------------------------------------- T28 worker status without migration 0013
def test_system_health_reports_worker_unavailable_when_agent_run_missing():
    from app.api import platform_ops

    class NoAgentRunDB:
        rolled_back = False

        def execute(self, _stmt):
            return None

        def scalar(self, _stmt):
            raise _programming_error("42P01")

        def rollback(self):
            NoAgentRunDB.rolled_back = True

    out = platform_ops.system_health(tenant=None, db=NoAgentRunDB())
    assert out["database"]["ok"] is True and NoAgentRunDB.rolled_back
    assert out["worker"]["active_runs"] is None and "20261207_0013" in out["worker"]["note"]
    assert out["ocr"]["available"] in (True, False)


# ---------------------------------------------------------------- buyer dashboard summary (tenant-scoped SQL)
def test_dashboard_summary_counts_only_own_organization():
    from app.api import read_v2

    org = uuid.uuid4()

    class CaptureDB:
        stmts: list = []

        def scalar(self, stmt):
            CaptureDB.stmts.append(stmt)
            return 3

    out = read_v2.dashboard_summary(tenant=SimpleNamespace(organization_id=org), db=CaptureDB())
    assert out == {"documents": 3, "open_flags": 3}
    for stmt in CaptureDB.stmts:
        params = stmt.compile().params
        assert org in params.values(), str(stmt)  # every count is filtered by the session org
    assert "open" in CaptureDB.stmts[1].compile().params.values()


# ---------------------------------------------------------------- Super Admin global projects
def test_admin_projects_invalid_status_422_before_db():
    from app.api import platform_projects as pp

    class NoDB:
        def __getattr__(self, _name):
            raise AssertionError("must not touch the DB")

    with pytest.raises(HTTPException) as e:
        pp.list_all_projects(q=None, organization_id=None, status_="bogus", page=1, page_size=25, _actor=None, db=NoDB())
    assert e.value.status_code == 422


def test_admin_projects_filters_by_organization_and_search():
    from app.api import platform_projects as pp

    org = uuid.uuid4()

    class CaptureDB:
        stmts: list = []

        def execute(self, stmt):
            CaptureDB.stmts.append(stmt)
            return SimpleNamespace(all=lambda: [])

        def scalar(self, stmt):
            CaptureDB.stmts.append(stmt)
            return 0

    out = pp.list_all_projects(q="sub", organization_id=org, status_="draft", page=2, page_size=10, _actor=None,
                               db=CaptureDB())
    assert out.total == 0 and out.items == [] and out.by_status == {}
    for stmt in CaptureDB.stmts:  # status summary, count and page all honour the org + search filters
        params = stmt.compile().params.values()
        assert org in params and "%sub%" in params, str(stmt)


def test_admin_project_detail_404():
    from app.api import platform_projects as pp

    class EmptyDB:
        def execute(self, _stmt):
            return SimpleNamespace(first=lambda: None)

    with pytest.raises(HTTPException) as e:
        pp.project_detail(uuid.uuid4(), _actor=None, db=EmptyDB())
    assert e.value.status_code == 404


def test_admin_projects_never_return_supplier_pricing():
    import inspect

    from app.api import platform_projects as pp

    src = inspect.getsource(pp)
    for field in ("unit_price", "line_total", "discount_pct", "freight", "storage_ref", "extracted"):
        assert f".{field}" not in src, field
    assert not ({"unit_price", "line_total"} & set(pp.QuotationSummary.model_fields))


def test_buyer_project_list_still_scoped_to_session_org():
    from app.api import read_v2

    org = uuid.uuid4()

    class CaptureDB:
        stmt = None

        def scalars(self, stmt):
            CaptureDB.stmt = stmt
            return SimpleNamespace(all=lambda: [])

    assert read_v2.list_projects_v2(tenant=SimpleNamespace(organization_id=org), db=CaptureDB()) == []
    assert org in CaptureDB.stmt.compile().params.values()


# ---------------------------------------------------------------- supplier profile (no 0013 dependency)
def test_supplier_profile_reads_only_the_session_organization():
    from app.api import supplier_portal as sp

    org_id = uuid.uuid4()
    seen = []

    class DB:
        def get(self, _model, key):
            seen.append(key)
            return SimpleNamespace(id=org_id, kind="supplier", name="Volt Co", status="active",
                                   created_at=datetime.now(timezone.utc))

        def scalar(self, stmt):
            assert org_id in stmt.compile().params.values()
            return 2

    out = sp.supplier_profile(tenant=SimpleNamespace(organization_id=org_id, role="supplier_owner_admin"), db=DB())
    assert seen == [org_id] and out.name == "Volt Co" and out.member_count == 2


def test_supplier_profile_refuses_non_supplier_org():
    from app.api import supplier_portal as sp

    class DB:
        def get(self, _model, _key):
            return SimpleNamespace(kind="buyer")

    with pytest.raises(HTTPException) as e:
        sp.supplier_profile(tenant=SimpleNamespace(organization_id=uuid.uuid4(), role="supplier_owner_admin"), db=DB())
    assert e.value.status_code == 404

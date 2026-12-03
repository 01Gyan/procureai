"""Minimal reproducible evaluation runner for ProcureAI's five specialists.

Covers two scenarios per specialist (one normal, one edge case) and checks
observable envelope behaviour against expected outcomes. **Synthetic data
only** — these numbers do NOT demonstrate real-world accuracy; they only
pin the specialist's deterministic contract.

Usage (from the project root, with the backend venv active):

    backend/.venv/Scripts/python.exe benchmarks/run_benchmarks.py

Each scenario is seeded inside a SAVEPOINT-nested transaction and rolled
back on completion, so nothing persists. Reuses the pytest
`_build_scenario` / `_non_compliant_scenario` helpers from
`backend/tests/test_mcp_contract.py` verbatim — no duplicate fixture code.
Exit code is 0 only when every check passes.

Known limitations:
 - No real-world precision/recall. Only contract-level pass/fail.
 - Requires the same `DATABASE_URL` the backend uses (SAVEPOINT isolation
   keeps the real DB clean).
 - Reuses tests/ imports — if the test module is reorganised, update the
   `_TESTS_DIR` path below.
"""

from __future__ import annotations

import os
import sys
import traceback
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Callable, Iterator

_ROOT = Path(__file__).resolve().parent.parent
_BACKEND = _ROOT / "backend"
_TESTS_DIR = _BACKEND / "tests"
# Make `app.*` and `test_mcp_contract` importable without installing.
sys.path.insert(0, str(_BACKEND))
sys.path.insert(0, str(_TESTS_DIR))

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.mcp.server import (  # noqa: E402
    anomaly_flags_list_impl,
    bidlevel_impl,
    compliance_checks_impl,
    riskgraph_impl,
    scores_impl,
)
from app.models.anomaly_flag import AnomalyFlag  # noqa: E402
from app.services.anomaly import run_anomaly_scan  # noqa: E402

from test_mcp_contract import _build_scenario, _non_compliant_scenario  # noqa: E402


# ---- Dedicated-DB guard -----------------------------------------------------

BENCHMARK_URL_ENV = "PROCUREAI_BENCHMARK_DATABASE_URL"


class BenchmarkConfigError(RuntimeError):
    """Raised when the harness must refuse to run (missing or unsafe DB)."""


def _resolve_benchmark_url() -> str:
    """Return a dedicated benchmark DB URL, or raise BenchmarkConfigError.

    Even though every seeded row is wrapped in a SAVEPOINT that rolls back
    on exit, we refuse to share a database with the real application: a
    harness bug, an interrupted run, or a future benchmark that commits
    on purpose must not touch real project data.
    """
    bench_url = os.environ.get(BENCHMARK_URL_ENV, "").strip()
    if not bench_url:
        raise BenchmarkConfigError(
            f"Refusing to run: set {BENCHMARK_URL_ENV} to a dedicated "
            "benchmark/test database URL (distinct from DATABASE_URL). "
            "See benchmarks/README.md."
        )
    app_url = get_settings().database_url.strip()
    if app_url and bench_url == app_url:
        raise BenchmarkConfigError(
            f"Refusing to run: {BENCHMARK_URL_ENV} must NOT equal the app's "
            "DATABASE_URL. Point it at a separate database."
        )
    return bench_url


_BENCH_ENGINE: Engine | None = None


def _benchmark_engine() -> Engine:
    global _BENCH_ENGINE
    if _BENCH_ENGINE is None:
        _BENCH_ENGINE = create_engine(_resolve_benchmark_url())
    return _BENCH_ENGINE


@contextmanager
def _isolated_session() -> Iterator[Session]:
    engine = _benchmark_engine()
    connection = engine.connect()
    transaction = connection.begin()
    SessionMaker = sessionmaker(
        bind=connection,
        autoflush=False,
        autocommit=False,
        join_transaction_mode="create_savepoint",
    )
    session = SessionMaker()
    try:
        yield session
    finally:
        session.close()
        if transaction.is_active:
            transaction.rollback()
        connection.close()


# ---- Check accumulator ------------------------------------------------------

_results: list[tuple[str, bool, str]] = []


def check(name: str, passed: bool, detail: str = "") -> None:
    _results.append((name, bool(passed), detail))


# ---- BidLevel ---------------------------------------------------------------

def bench_bidlevel_happy() -> None:
    """Compliant project with two matched suppliers → status ok + rows."""
    with _isolated_session() as db:
        s = _build_scenario(db, num_suppliers=2)
        env = bidlevel_impl(db, str(s["project"].id))
        check("bidlevel.happy.status_ok", env["status"] == "ok")
        check("bidlevel.happy.has_rows", len(env["payload"]["lines"]) == 1)
        check(
            "bidlevel.happy.supplier_count",
            len(env["payload"]["suppliers"]) == 2,
        )


def bench_bidlevel_missing_landed_fields() -> None:
    """Supplier with no freight/discount → cell lists missing_landed_fields
    and unknowns[] carries the gaps (never silently landed)."""
    with _isolated_session() as db:
        s = _build_scenario(db, num_suppliers=1)
        # Clear commercial fields so landed cost is uncomputable.
        s["quotes"][0].freight = None
        s["quotes"][0].discount_pct = None
        db.flush()
        env = bidlevel_impl(db, str(s["project"].id))
        check(
            "bidlevel.missing_landed.status_ok",
            env["status"] == "ok",
        )
        gap_unknowns = [
            u for u in env["unknowns"]
            if u["reason"] == "missing_landed_input"
        ]
        check(
            "bidlevel.missing_landed.unknowns_surface_gap",
            len(gap_unknowns) >= 1,
            f"got {len(gap_unknowns)} missing_landed_input unknowns",
        )


# ---- SpecCheck (compliance.checks.list) -------------------------------------

def bench_compliance_happy() -> None:
    """All-compliant project → no escalation + no non-compliant evidence."""
    with _isolated_session() as db:
        s = _build_scenario(db, num_suppliers=2)
        env = compliance_checks_impl(db, str(s["project"].id))
        check("compliance.happy.status_ok", env["status"] == "ok")
        check(
            "compliance.happy.no_escalation",
            env["human_escalation_required"] is False,
        )
        check("compliance.happy.evidence_empty", env["evidence"] == [])


def bench_compliance_non_compliant() -> None:
    """Non-compliant mandatory check → escalation True + evidence surfaces."""
    with _isolated_session() as db:
        s = _non_compliant_scenario(db, num_suppliers=2)
        env = compliance_checks_impl(db, str(s["project"].id))
        check(
            "compliance.non_compliant.escalation_true",
            env["human_escalation_required"] is True,
        )
        check(
            "compliance.non_compliant.evidence_present",
            len(env["evidence"]) >= 1,
        )


# ---- RiskGraph --------------------------------------------------------------

def bench_riskgraph_eligible() -> None:
    """Compliant project → every supplier eligible, no escalation."""
    with _isolated_session() as db:
        s = _build_scenario(db, num_suppliers=2)
        env = riskgraph_impl(db, str(s["project"].id))
        suppliers = env["payload"]["suppliers"]
        check("riskgraph.eligible.status_ok", env["status"] == "ok")
        check(
            "riskgraph.eligible.all_eligible",
            all(
                sup["eligibility"]["status"] == "eligible"
                for sup in suppliers
            ),
        )
        check(
            "riskgraph.eligible.no_escalation",
            env["human_escalation_required"] is False,
        )


def bench_riskgraph_ineligible() -> None:
    """Mandatory non-compliance → supplier ineligible + escalation + evidence."""
    with _isolated_session() as db:
        s = _non_compliant_scenario(db, num_suppliers=2)
        env = riskgraph_impl(db, str(s["project"].id))
        suppliers = env["payload"]["suppliers"]
        check(
            "riskgraph.ineligible.at_least_one_ineligible",
            any(
                sup["eligibility"]["status"] == "ineligible"
                for sup in suppliers
            ),
        )
        check(
            "riskgraph.ineligible.escalation_true",
            env["human_escalation_required"] is True,
        )
        check(
            "riskgraph.ineligible.evidence_present",
            len(env["evidence"]) >= 1,
        )


# ---- Price Anomaly ----------------------------------------------------------

def bench_anomaly_no_outlier() -> None:
    """Three suppliers at similar prices → no flags written."""
    with _isolated_session() as db:
        s = _build_scenario(
            db, num_suppliers=3,
            unit_prices=[Decimal("100"), Decimal("105"), Decimal("95")],
        )
        run_anomaly_scan(db, s["project"].id, mode="confirmed")
        db.flush()  # SAVEPOINT session is autoflush=False; make writes visible.
        env = anomaly_flags_list_impl(db, str(s["project"].id))
        check("anomaly.no_outlier.status_ok", env["status"] == "ok")
        check("anomaly.no_outlier.flags_empty", env["payload"]["flags"] == [])
        check(
            "anomaly.no_outlier.no_escalation",
            env["human_escalation_required"] is False,
        )


def bench_anomaly_outlier_flagged() -> None:
    """One extreme outlier → at least one open flag + evidence + escalation."""
    with _isolated_session() as db:
        s = _build_scenario(
            db, num_suppliers=3,
            unit_prices=[Decimal("10"), Decimal("10"), Decimal("1000")],
        )
        run_anomaly_scan(db, s["project"].id, mode="confirmed")
        db.flush()  # SAVEPOINT session is autoflush=False; make writes visible.
        flags = db.scalars(
            select(AnomalyFlag).where(AnomalyFlag.project_id == s["project"].id)
        ).all()
        check(
            "anomaly.outlier.flag_written",
            len(flags) >= 1,
            f"got {len(flags)} flags",
        )
        env = anomaly_flags_list_impl(db, str(s["project"].id))
        check(
            "anomaly.outlier.escalation_true",
            env["human_escalation_required"] is True,
        )
        check(
            "anomaly.outlier.evidence_present",
            len(env["evidence"]) >= 1,
        )


# ---- DecisionTrace (decisions.scores) ---------------------------------------

def bench_scores_eligible() -> None:
    """Eligible compliant supplier → scoreable with non-null weighted score."""
    with _isolated_session() as db:
        s = _build_scenario(db, num_suppliers=2)
        env = scores_impl(db, str(s["project"].id))
        check("scores.eligible.status_ok", env["status"] == "ok")
        suppliers = env["payload"]["suppliers"]
        scoreable = [sup for sup in suppliers if sup["scoreable"]]
        check(
            "scores.eligible.some_scoreable",
            len(scoreable) >= 1,
        )
        check(
            "scores.eligible.weighted_score_present",
            all(sup["weighted_score"] is not None for sup in scoreable),
        )


def bench_scores_all_ineligible() -> None:
    """Only ineligible suppliers → cost_basis=uncomputable + escalation."""
    with _isolated_session() as db:
        s = _non_compliant_scenario(db, num_suppliers=2)
        env = scores_impl(db, str(s["project"].id))
        check(
            "scores.all_ineligible.cost_basis_uncomputable",
            env["payload"]["cost_basis"] == "uncomputable",
        )
        check(
            "scores.all_ineligible.escalation_true",
            env["human_escalation_required"] is True,
        )
        check(
            "scores.all_ineligible.none_scoreable",
            all(not sup["scoreable"] for sup in env["payload"]["suppliers"]),
        )


# ---- Main -------------------------------------------------------------------

BENCHMARKS: list[Callable[[], None]] = [
    bench_bidlevel_happy,
    bench_bidlevel_missing_landed_fields,
    bench_compliance_happy,
    bench_compliance_non_compliant,
    bench_riskgraph_eligible,
    bench_riskgraph_ineligible,
    bench_anomaly_no_outlier,
    bench_anomaly_outlier_flagged,
    bench_scores_eligible,
    bench_scores_all_ineligible,
]


def main() -> int:
    try:
        _resolve_benchmark_url()
    except BenchmarkConfigError as exc:
        print(f"REFUSED  {exc}", file=sys.stderr)
        return 2

    for bench in BENCHMARKS:
        try:
            bench()
        except Exception as exc:  # noqa: BLE001 — surface as a failed check
            check(
                f"{bench.__name__}.setup_or_run_failed",
                False,
                f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}",
            )

    passed = sum(1 for _, ok, _ in _results if ok)
    total = len(_results)
    width = max(len(name) for name, _, _ in _results) if _results else 0
    for name, ok, detail in _results:
        verdict = "PASS" if ok else "FAIL"
        suffix = f"  {detail}" if detail else ""
        print(f"{verdict}  {name:<{width}}{suffix}")
    print("-" * (width + 8))
    print(f"{passed}/{total} checks passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())

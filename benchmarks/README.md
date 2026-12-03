# ProcureAI 2.0 — Specialist evaluation harness

Minimal, reproducible pass/fail check for the five read-only specialists against **synthetic** labelled scenarios. This is **not** a real-world accuracy benchmark; it pins each specialist's deterministic contract (escalation, evidence, unknowns, cost-basis, flag-write, eligibility) against expected outcomes on small fixtures.

## What it covers

Two scenarios per specialist — one normal, one edge case — ten scenarios total, driven by [`run_benchmarks.py`](run_benchmarks.py):

| Specialist | Normal case | Edge case |
|---|---|---|
| **BidLevel** | compliant project, two suppliers → rows + supplier count | quote with no freight / discount → `unknowns[]` surfaces `missing_landed_input` |
| **SpecCheck** (`compliance.checks.list`) | all-compliant checks → no escalation, no evidence | mandatory non-compliance → escalation true + evidence |
| **RiskGraph** | all suppliers eligible, no escalation | mandatory non-compliance → at least one ineligible + evidence |
| **Price Anomaly** (`anomaly.flags.list`) | 3 suppliers at similar prices (100/105/95) → no flags written | one extreme outlier (10/10/1000) → flag written, escalation, evidence |
| **DecisionTrace** (`decisions.scores`) | compliant project → ≥1 scoreable supplier with non-null `weighted_score` | all ineligible → `cost_basis=uncomputable`, escalation, none scoreable |

The fixtures are the exact `_build_scenario` / `_non_compliant_scenario` helpers from [`backend/tests/test_mcp_contract.py`](../backend/tests/test_mcp_contract.py) — no duplicate fixture code.

## How to run

The harness **refuses to share a database with the real application.** You must set `PROCUREAI_BENCHMARK_DATABASE_URL` to a dedicated benchmark/test database that is:

- a different database than `DATABASE_URL`;
- already migrated to the current schema (`alembic upgrade head` while pointed at that URL, e.g. with `DATABASE_URL=<benchmark-url> alembic upgrade head`);
- empty of real procurement data.

If `PROCUREAI_BENCHMARK_DATABASE_URL` is unset, empty, or equal to the app's `DATABASE_URL`, the harness prints `REFUSED  …` on stderr and exits with code `2`.

```powershell
# From the project root, with the backend venv active.
$env:PROCUREAI_BENCHMARK_DATABASE_URL = "postgresql+psycopg://bench:bench@localhost:5432/procureai_bench"
backend/.venv/Scripts/python.exe benchmarks/run_benchmarks.py
```

Each scenario runs inside a SAVEPOINT-nested transaction on the benchmark database and rolls back on completion. Exit code is `0` only when every check passes; `2` on refusal; non-zero otherwise.

Even though every row is wrapped in a SAVEPOINT that rolls back, the dedicated-DB guard is intentional: a harness bug, an interrupted run, or a future benchmark that commits on purpose must not touch real project data.

## What it does NOT prove

- **No real-world accuracy.** The fixtures are synthetic. Labelled real procurement data would be required for precision/recall numbers, false-compliance rates, forecast calibration, and local-vs-cloud accuracy deltas. See `docs/KAYA_CHALLENGE.md §5`.
- **No latency / resource measurement.** The harness runs each specialist once; it does not measure wall-clock, memory, or local-LLM vs cloud performance.
- **No live-stdio runtime assertions.** Specialists are called in-process through the shared `*_impl` functions — the same path the MCP server uses — but the harness does not spawn a `python -m app.mcp` subprocess.
- **No multi-project / drift tests.** Each scenario is independent.
- **Reuses `tests/test_mcp_contract.py`** — if the test module is reorganised or those helpers move, update `_TESTS_DIR` / the `from test_mcp_contract import …` line in `run_benchmarks.py`.

## Extending

- To add a new scenario: write a `bench_<name>` function that seeds inside `with _isolated_session() as db:`, calls one of the `*_impl` functions, and records expectations with `check(name, passed, detail)`. Register it in the `BENCHMARKS` list.
- Keep scenarios small and deterministic. No wall-clock assertions, no external I/O.

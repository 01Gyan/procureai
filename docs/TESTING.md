# Testing Strategy

> This document separates **planned** commands (not yet runnable) from **working** commands
> (runnable today). Right now there is **no application code and no test suite**, so **no test
> command works yet**.

---

## Current reality

- ✅ **Backend `pytest` works.** One test exists (`backend/tests/test_health.py`, for
  `GET /health`) and it currently passes once dependencies are installed into
  `backend/.venv/` (see [backend/README.md](../backend/README.md)).
- ❌ No frontend or ML test suites yet — those components do not exist.
- The sections below describe the *intended* testing approach as each layer is built.

## Working commands

```powershell
# Backend tests — from backend/, after creating the venv and installing requirements.
.\.venv\Scripts\python.exe -m pytest

# Frontend tests — from frontend/, AFTER `npm install` (not run yet).
# Vitest config lives in vite.config.ts; test files are *.test.tsx next to components.
npm run test          # single run
npm run test:watch    # watch mode
```

Frontend tests currently present: `src/components/common/EmptyState.test.tsx`,
`src/components/common/MetricCard.test.tsx`.

---

## Planned testing layers

| Layer                 | Tool       | Scope                                                        |
| --------------------- | ---------- | ----------------------------------------------------------- |
| Backend unit/API      | Pytest     | FastAPI endpoints, parsers, services, ML orchestration      |
| ML                    | Pytest     | matching (TF-IDF/cosine), anomaly (Isolation Forest), eval  |
| Frontend unit/component | Vitest   | React components and utilities                              |
| End-to-end            | Playwright | upload → compare → review user flows                        |

---

## Planned commands (NOT yet working)

> These are the commands we *expect* to use. They will not run until the relevant component and
> its dependencies exist.

```bash
# Backend + ML — from backend/, inside a Python venv, AFTER installing requirements.
# A /health test already exists; it will pass only once dependencies are installed.
pytest

# Frontend unit/component (planned) — from frontend/
npm run test        # Vitest

# End-to-end (planned) — from frontend/ (or a dedicated e2e setup)
npx playwright test
```

---

## Testing principles

- **Evidence and "unknown".** Tests must assert that missing evidence yields `unknown`, never a
  default of compliant/passing.
- **No auto-approval.** Tests must assert that no code path approves a supplier without a human
  review record.
- **Cautious flags.** Anomaly/compliance tests check that signals are surfaced for review rather
  than treated as verdicts.
- **No invented data.** Fixtures use clearly-labeled synthetic sample data; tests must not rely
  on fabricated supplier results presented as real.

---

## How this file should be maintained

When a component gains a *working* test command, move it from "Planned commands" to a new
**"Working commands"** section and state exactly how to run it. Keep the distinction honest:
never list a command as working until it actually runs.

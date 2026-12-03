# Kaya Compliance and Capability Gap Assessment

_Created 2026-11-22. Candid classification of every ProcureAI 2.0 module and
every Kaya mandatory requirement against the Kaya AI Grand Challenge brief
in [docs/KAYA_CHALLENGE.md](KAYA_CHALLENGE.md). Read-only — nothing is being
implemented here._

## Legend

- **Classification**: **Keep** (already satisfies), **Improve** (works but
  needs deeper accuracy / reliability / evidence / evaluation), **Extend**
  (existing module needs extra capabilities), **Build** (missing).
- **Severity**: High (hackathon-blocking) / Medium (hackathon-degrading) /
  Low (post-hackathon).
- **Status tiers**: _implemented_ = code exists; _automated-tested_ = real
  passing tests exercise it; _manually-tested_ = user ran it in a browser /
  CLI and confirmed; _independently-verified_ = a separate check (audit,
  benchmark, external reviewer) confirmed.
- **No capability is counted as satisfying a Kaya specialist merely because
  its name matches.** RiskGraph ≠ schedule-risk intelligence; lead-time
  columns ≠ lead-time prediction; a passing API test ≠ specialist
  correctness.

---

## Executive summary

ProcureAI's 2026-11-22 state is a reliable **procurement decision-support
backbone** — extraction, matching, three-state spec compliance, anomaly
scanning, risk roll-up, weighted scoring, approval workflow — all
**automated-tested** against PostgreSQL. None of it is **manually-tested**
in a browser and **nothing** in it has been **independently benchmarked**.

Against the Kaya AI Grand Challenge brief, the backbone covers **4 of the
8 specialist areas** at a "working but unevaluated" depth. The other 4
specialist areas (Lead-time Prediction, Alternative Finder, Vendor
Discovery, Vendor Trust) are **not started**. Three cross-cutting Kaya
requirements are **not started**: **MCP interoperability**, **private /
offline deployment**, and **benchmarking / evaluation**.

**Hackathon-critical gaps** (will block a credible demo):

1. MCP server exposing at least 1 specialist as a callable tool.
2. One specialist that honestly implements "forecasting with ranges" —
   Lead-time Prediction is the closest fit.
3. Offline deployment story: at least one specialist whose reasoning runs
   on a locally served open-weight model, with a documented one-command
   deployment and network-isolation test.
4. Per-specialist evaluation harness — even a tiny labelled set with
   precision/recall numbers is more credible than "API tests pass".
5. Shared output envelope so specialists compose; current responses are
   bespoke per endpoint.

**Post-hackathon** (noted, deferred): Vendor Discovery + Vendor Trust
(both need real public-source scraping with provenance), Alternative
Finder (needs product-equivalence catalog), identity verification
(authentication), document viewer / deep-linked evidence, persistent
long-running plans, multimodal understanding (scanned PDFs, images).

---

## Specialist module assessment

### 1 · BidLevel — commercial comparison matrix

- **Classification:** Build
- **Hackathon-critical:** yes
- **Current implementation:** data side ready — `BoqItem`, `QuoteItem`
  (quantity, unit, unit_price, currency, line_total, discount_pct, tax_pct,
  freight, lead_time_weeks, warranty_months), `ItemMatch`, cost-basis
  negotiation inside `app/services/decisiontrace.py`. The scoring surface
  consumes this. No side-by-side comparison **UI** and no dedicated
  comparison endpoint.
- **Status tiers:** implemented (data) / automated-tested (cost math via
  Task 8 scoring tests) / **not** manually-tested / **not** independently
  verified.
- **Vs Kaya requirement:** Kaya specialist — needs a cell-level view with
  evidence per cell, honest "unknown" where a supplier didn't quote, and
  landed-cost normalisation. Backend math is there; presentation isn't.
- **Severity:** Medium (demo-degrading, not blocker — reviewers can read
  the DecisionTrace scores today, but a bid-leveling matrix is the
  canonical procurement artefact).
- **Required:** one comparison endpoint OR client-side join of existing
  `/boq-items` + `/quote-items` + `/matches`; a `BidLevelSection` in
  `ProjectDetail.tsx` using the Watermelon `table-12` pattern (sticky
  left columns + horizontal scroll) with EvidenceLink per cell.
- **Dependencies:** none new.
- **Effort:** ~1 day (frontend-heavy; backend optional).

### 2 · Matching and product equivalence

- **Classification:** Improve
- **Hackathon-critical:** yes for evaluation; the match surface itself is
  adequate
- **Current implementation:** TF-IDF + cosine similarity at
  `backend/app/services/matching.py`; `ItemMatch` persisted; suggest /
  confirm / reject endpoints; `unit_mismatch` + `quantity_mismatch` flags;
  confidence_band derived from score; frontend Confirm/Reject surface
  (Slice 2).
- **Status tiers:** implemented / automated-tested (17 Task 6 tests +
  frontend tests) / **not** manually-tested / **not** independently
  benchmarked.
- **Vs Kaya requirement:** "works on new, unseen inputs" is unproven —
  no held-out labelled set, no precision@k reported. **Product
  equivalence** (same MCCB with different part number from a different
  vendor) is not solved by text overlap alone.
- **Severity:** Medium.
- **Required:** labelled matching fixture (BOQ ↔ quote pairs with ground
  truth) + precision@k + false-positive rate reported in a benchmark
  file. Upgrade path: add an attribute-based re-ranker (same voltage,
  same poles, …) as a second-stage filter. Embeddings are optional.
- **Dependencies:** benchmark harness (see §16 Benchmarking).
- **Effort:** ~0.5 day for labelled set + eval script; ~1 day for
  attribute re-ranker.

### 3 · SpecCheck — spec and submittal compliance

- **Classification:** Improve
- **Hackathon-critical:** yes for evaluation; the state machine is
  adequate
- **Current implementation:** three-state compliance (compliant /
  non_compliant / unknown), mandatory flag, provisional separation,
  reviewer overrides that **preserve the original** result, SpecCheck
  re-run preserves active overrides (Task 8 test). Semantic rule registry
  at `backend/app/services/speccheck_rules.py` currently carries **one**
  rule (`ip_rating`); numeric tolerances deliberately empty. Frontend
  wired in Slice 3.
- **Status tiers:** implemented / automated-tested (28 Task 7/8 tests +
  frontend tests) / **not** manually-tested / **not** benchmarked.
- **Vs Kaya requirement:** "spec and submittal compliance" implies
  understanding submittals (datasheets, test reports) with their own
  layout and tables. Current comparator works on structured attribute
  values only — it does not read a PDF submittal and extract the quoted
  value. Ingest is one hop upstream in `parse_items`.
- **Severity:** Medium.
- **Required:** more semantic rules with justifications (voltage
  tolerance band, phase matching, frequency, enclosure rating,
  temperature class). Labelled compliance fixture + false-compliance
  rate benchmark. Datasheet parsing already produces `datasheets.json`
  fixtures; the comparator takes it from there — so improvement is
  rule-set + eval, not architecture.
- **Dependencies:** benchmark harness; any new rule is a 5-line addition
  plus a justification string.
- **Effort:** ~1 day for 3–4 extra rules + eval.

### 4 · RiskGraph (and schedule dependencies)

- **Classification:** Keep RiskGraph core; **Build** schedule-risk
  intelligence (do NOT conflate the two)
- **Hackathon-critical:** Keep yes; schedule-risk yes (it's its own Kaya
  specialist area)
- **Current implementation:** per-supplier risk roll-up over six
  categories (mandatory / non-mandatory non-compliance, unknown attrs,
  open anomalies, data gaps, single-source items) with evidence refs;
  three-state eligibility (eligible / ineligible / pending); provisional
  entries never fire the gate. Frontend wired in Slice 4.
- **Status tiers:** implemented / automated-tested (6 frontend + 3 Task 8
  risk tests) / **not** manually-tested / **not** independently verified.
- **Vs Kaya requirement:** Kaya's **schedule and delivery risk** is a
  distinct specialist — critical-path dependencies, delivery windows
  vs on-site need-by-date, escalation when a line jeopardises the
  project schedule. RiskGraph as it stands does **not** cover that;
  `lead_time_weeks` is a scalar on each quote line, there are no
  project milestones, no critical path, no schedule input.
- **Severity:** schedule-risk = High (hackathon-blocking as a distinct
  specialist); RiskGraph roll-up = Low.
- **Required:** schedule-risk specialist = project-level need-by-dates,
  per-line lead-time ranges (ties into Lead-time Prediction), critical
  path flagged by weeks-of-slack. New endpoints + backend service.
- **Dependencies:** Lead-time Prediction (§8); project-level date model
  (new tiny migration or JSON field on `Project`).
- **Effort:** schedule-risk = ~2–3 days including UI.

### 5 · DecisionTrace

- **Classification:** Keep
- **Hackathon-critical:** yes for the demo; **Improve** for evaluation
- **Current implementation:** five weighted components (cost 35 / compl
  30 / delivery 15 / warranty 10 / risk 10), `Decimal(6,2)` cap at 100.00,
  honest None propagation via `incomputable_reasons`, cost-basis
  negotiation (landed_cost / partial_quoted_cost / uncomputable), no
  silent substitution, ineligible → not scoreable. Frontend wired.
- **Status tiers:** implemented / automated-tested (strong: 7 Task 8
  tests covering weights, cost-basis, missing components, etc.) / **not**
  manually-tested / **not** independently calibrated against real tender
  outcomes.
- **Vs Kaya requirement:** meets "deterministic calculations and rules
  for commercial comparisons, mandatory compliance, eligibility and
  weighted scoring" cleanly. Needs **decision-consistency metric** for
  evaluation ("do two runs on the same inputs produce identical scores?"
  — trivially yes for deterministic math; still should be asserted).
- **Severity:** Low.
- **Required:** one consistency / idempotency benchmark; one accuracy
  comparison when real tender outcomes become available. Document the
  weights in `docs/KAYA_CHALLENGE.md` as a tunable, not a law.
- **Effort:** ~0.5 day (eval).

### 6 · Anomaly detection

- **Classification:** Keep core; **Improve** evaluation + explanation
- **Hackathon-critical:** yes for evaluation
- **Current implementation:** MAD z-score (n<10), Isolation Forest
  (n≥10), MAD-zero when all peers identical, honest `insufficient_peers`
  when n<3, same-BOQ + same-currency + same-unit comparability,
  provisional flag kept separate, human disposition (reviewed_ok /
  reviewed_issue), peer-price context (unit_price, currency, median,
  count) added in Slice 4. Reviewer-OK vs Reviewer-issue preserved on
  re-scan. Frontend wired.
- **Status tiers:** implemented / automated-tested (17 Task 7 + 4 Slice 4
  tests + frontend tests) / **not** manually-tested / **not** externally
  benchmarked against known-good-or-bad quote data.
- **Vs Kaya requirement:** meets "ML for anomaly" + "flags are prompts
  for human review, not verdicts" + "source evidence per finding" + "no
  automatic closure". Needs a **false-flag-rate** benchmark against a
  labelled set.
- **Severity:** Low.
- **Required:** labelled anomaly fixture; precision/recall on known
  outliers; latency per scan.
- **Effort:** ~0.5 day.

### 7 · Human review and identity verification

- **Classification:** Keep review workflow; **Build** identity
  verification
- **Hackathon-critical:** auth = Low (hackathon-deferred but demo must
  acknowledge); review workflow = Keep
- **Current implementation:** per-supplier decision (approved / rejected
  / needs_more_info), 409 on approving ineligible or pending, advisory-
  lock serialises writes, supersession keeps history in-row, reviewer
  stored as the signed-in session username (the client-supplied `reviewer`
  body field is ignored), `identity_verified=True` on every authenticated
  write (attests to a valid signed session only — see
  `REVIEW_IDENTITY_WARNING` at `backend/app/schemas/review.py:28` for the
  authoritative semantics; surfaced on every review response). Frontend wired
  in Slice 4.
- **Status tiers:** implemented / automated-tested (14 Task 8 + 8 Slice 4
  tests) / **not** manually-tested / advisory-lock concurrency remains
  **code-inspection-only**.
- **Vs Kaya requirement:** human review is correctly preserved as the
  authoritative decision point. Kaya requires authN / authZ for the MCP
  surface — currently absent.
- **Severity:** review = Low; auth = Medium (needed for any MCP tool
  that performs consequential actions).
- **Required:** when MCP lands, bolt a minimal authN mechanism (API key
  / local-only socket + OS user) and flip `IDENTITY_VERIFIED` when the
  caller is authenticated. Keep the warning + label-only behaviour
  intact until then.
- **Dependencies:** MCP server (§12).
- **Effort:** ~0.5 day once MCP exists.

### 8 · Lead-time prediction

- **Classification:** Build
- **Hackathon-critical:** yes (Kaya explicitly asks for "forecasting
  with ranges and explanations")
- **Current implementation:** `QuoteItem.lead_time_weeks` is a scalar
  **read from the quote**. DecisionTrace uses the per-supplier max for
  delivery scoring. **This is not prediction.**
- **Status tiers:** data field only; no model, no ranges.
- **Vs Kaya requirement:** Kaya wants a predicted range (`[min, likely,
  max]` weeks) with explanations and calibration; not a single quoted
  number.
- **Severity:** High.
- **Required:** a small forecasting service that inputs product class +
  historical quotes + anomaly flags and outputs a range with a
  confidence interval and rationale. Even a naïve
  "quoted ± variance across peers" with a calibration note is a credible
  first version if it is honest about the small sample.
- **Dependencies:** historical dataset (even synthetic);
  benchmark harness (§16).
- **Effort:** ~2 days for a defensible first version + eval.

### 9 · Alternative Finder (technically valid alternatives)

- **Classification:** Build
- **Hackathon-critical:** medium (one of the 8 named specialists; can
  ship a lightweight version)
- **Current implementation:** none. No product catalog beyond the BOQ
  itself, no "similar part" concept.
- **Vs Kaya requirement:** given a BOQ line, propose alternatives that
  meet the mandatory spec attributes, with evidence from a datasheet /
  catalog source.
- **Severity:** Medium.
- **Required:** a small catalog (even synthetic) of alternative parts
  with their attributes; a specialist that reads BOQ requirements +
  mandatory attribute envelope, filters the catalog for matches, and
  returns scored alternatives each carrying the datasheet reference.
- **Dependencies:** attribute envelope (already exists on `BoqItem`);
  datasheet fixture; evidence refs.
- **Effort:** ~2 days with synthetic catalog.

### 10 · Vendor Discovery

- **Classification:** Build
- **Hackathon-critical:** No for a reliable demo, Yes for naming all 8
  specialists
- **Current implementation:** `Supplier` rows created via `POST
  /suppliers` or linked from parsed quotation headers. No discovery from
  public sources.
- **Vs Kaya requirement:** "using real public sources" — crawl /
  API-query reputable sources, record provenance, never invent vendors.
- **Severity:** Medium (defer if the hackathon demo covers Vendor Trust
  or Alternative Finder instead).
- **Required:** a specialist that takes a product category + locality
  and queries a real public source (open directory / manufacturer site
  listing / permit database), returning candidate vendors with URL +
  excerpt evidence. Must honour no-fabrication rule — if a source
  returns nothing, specialist returns an empty list with a reason.
- **Dependencies:** chosen public source + rate-limit respect;
  provenance storage (could reuse `source_ref`).
- **Effort:** ~2–3 days, dominated by source selection + robustness.

### 11 · Vendor Trust / pre-qualification

- **Classification:** Build
- **Hackathon-critical:** Medium (depth > breadth: pick this OR Vendor
  Discovery as the second new specialist to ship)
- **Current implementation:** none. No licensing / safety / financial /
  legal fields on `Supplier`.
- **Vs Kaya requirement:** structured pre-qualification covering
  licensing, safety, financial and legal evidence with source refs.
- **Severity:** Medium.
- **Required:** a specialist that takes a supplier + category and
  returns a structured dossier (licence status, insurance, safety
  record, lien / dispute history) with per-field evidence URLs. Honest
  "unknown" for any field with no public source.
- **Dependencies:** chosen public sources (e.g. OSHA, SAM.gov,
  provincial / state corporate registries, court records); provenance
  storage.
- **Effort:** ~3 days.

### 12 · MCP interoperability

- **Classification:** Build
- **Hackathon-critical:** High (the challenge explicitly requires MCP
  server capability for every specialist entry)
- **Current implementation:** none. No MCP server. REST API is the only
  interface.
- **Vs Kaya requirement:** every specialist must be independently
  callable via MCP; shared underlying services; structured, typed,
  versioned tool contracts; read-only to start; authZ for consequential
  actions; local operation for offline deployment.
- **Severity:** High.
- **Required:** decide **one-process-many-tools** vs
  **one-process-per-agent** first (recorded as open decision in
  `docs/KAYA_CHALLENGE.md §4A`). First cut: one FastMCP (Python) process
  hosting read-only tools that call existing FastAPI service functions
  directly (not via HTTP) — same business services, versioned tool
  contracts, stdio for local, Streamable HTTP for remote.
- **Dependencies:** `mcp` Python SDK (new dependency — requires user
  approval before install); versioned output envelope from
  `docs/KAYA_CHALLENGE.md §4B`.
- **Effort:** ~1 day for a read-only first server exposing 3–4 tools;
  more for authZ + write actions.

### 13 · Offline / private deployment

- **Classification:** Build
- **Hackathon-critical:** High (mandatory; no offline claim until
  network-isolation test passes)
- **Current implementation:** backend runs against local PostgreSQL;
  frontend is static Vite; design uses synthetic data; no external API
  calls currently exist in business logic. No local LLM, no
  one-command deployment, no network-isolation test.
- **Vs Kaya requirement:** one-command deployment, open-weight models
  served locally, documented hardware, strict-offline test, local vs
  cloud accuracy delta, latency + resource measurements.
- **Severity:** High.
- **Required:** pick between **Ollama** and **llama.cpp** (both
  candidates — not chosen); wire whichever specialist most needs LLM
  reasoning (likely SpecCheck for free-text quoted values or
  Alternative Finder for catalog reasoning) to a local model via a
  small adapter; write `docker-compose.yml` that brings up
  backend + frontend + PostgreSQL + local LLM runtime; run one
  specialist end-to-end with the network disabled; measure latency +
  memory + accuracy-vs-cloud.
- **Dependencies:** chosen local-LLM runtime (install needs user
  approval); chosen model weights; Docker on the demo machine.
- **Effort:** ~3–4 days for a defensible first cut with one specialist.
  Do **not** claim offline until the network-isolation test passes.

### 14 · Persistent execution + recovery

- **Classification:** Improve
- **Hackathon-critical:** Medium (depends on how long-running the
  specialist tasks become)
- **Current implementation:** PostgreSQL + Alembic for schema; reviews +
  overrides + flags + matches all persist; FastAPI is stateless;
  transactions roll back on failure; no job queue, no background workers,
  no agent memory across restarts.
- **Vs Kaya requirement:** "long-running plans and memory, restart
  recovery and failure recovery" + "real tool interfaces and logged tool
  execution".
- **Severity:** Medium.
- **Required:** a small `agent_run` table (run_id, specialist, inputs,
  state, status, started_at, finished_at, errors) + a tool-execution log
  per run. If any specialist introduces a background worker (e.g.
  Vendor Discovery scraping), wire it through this table with
  resumable state.
- **Dependencies:** none immediate; migration when the first long-running
  specialist lands.
- **Effort:** ~1 day for the schema + minimal worker harness.

### 15 · Multimodal + advanced document processing

- **Classification:** Improve (text) / **Build** (image + scanned)
- **Hackathon-critical:** Medium
- **Current implementation:** PyMuPDF text extraction with page-indexed
  storage; positional column parser for BOQ + quotations tuned to
  synthetic dataset; no OCR; no scanned-PDF support; no image / diagram
  understanding; no complex table reconstruction.
- **Vs Kaya requirement:** "multimodal and advanced document
  understanding where applicable". For procurement, this means tables
  that span pages, scanned submittals, stamped drawings, and image-only
  catalog pages.
- **Severity:** Medium (deferrable if the synthetic dataset carries all
  demo input; critical if "unseen" demo inputs include scans).
- **Required:** OCR fallback (Tesseract or similar) on
  `parse_status='failed'` with `no_text_layer`; table-detection library
  (pandas + image-based detector) for tables PyMuPDF misses; honest
  "parse failed" when inputs are not supported.
- **Dependencies:** chosen OCR library (user approval before install).
- **Effort:** ~1–2 days for OCR fallback + evaluation.

### 16 · Benchmarking + evaluation

- **Classification:** Build
- **Hackathon-critical:** High (every specialist needs a benchmark;
  "API tests do not equate to specialist correctness")
- **Current implementation:** 136 backend pytest + 43 frontend vitest,
  all green. Zero labelled fixtures with precision/recall numbers. Zero
  latency or resource measurements. Zero local-vs-cloud comparisons.
- **Vs Kaya requirement:** every specialist needs an evaluation plan +
  measurable benchmark, including unseen cases. Metrics listed in
  `docs/KAYA_CHALLENGE.md §5`.
- **Severity:** High.
- **Required:** a `benchmarks/` directory with one labelled fixture per
  specialist and one script per metric; a small `benchmark_report.md`
  that records the metric + date + model/version used. Must separate
  public-source from synthetic data and record licences.
- **Dependencies:** none technical; discipline-only.
- **Effort:** ~1 day to stand up the harness + first two specialists;
  additional time per specialist as it lands.

---

## Cross-cutting mandatory requirement check (`KAYA_CHALLENGE §2`)

| Requirement | State | Note |
|---|---|---|
| Structured input + output | Keep | Pydantic everywhere. |
| Callable via MCP | Build | No MCP server — §12. |
| Shared data formats so specialists compose | Improve | Pydantic models exist per endpoint; no **shared envelope** yet (`KAYA_CHALLENGE §4B` names the design). |
| Source evidence for every finding | Keep | `source_ref` on items / checks / flags; EvidenceLink in UI; label-only (no doc viewer) is a documented known limit. |
| Confidence + human escalation when uncertain | Improve | Match similarity carries confidence_band; SpecCheck has three-state (unknown = escalate implicitly); DecisionTrace scores propagate `None`. There is no explicit "escalate to human" field on every specialist output. |
| No fabricated data | Keep | Rule enforced in `CLAUDE.md`; verified by multiple Task 6/7/8 tests (unknown stays unknown, insufficient_peers is honest, provisional rows never fire the gate). |
| Works on unseen inputs | Improve | Likely true for ML modules; **unproven** — no held-out benchmark. |
| Standalone + README | Keep | README + CLAUDE.md + per-slice PROJECT_STATUS; `.env.example` present. |
| Declares AI models, cost, response time per run | Build | Not declared. SpecCheck/Match/Anomaly report what they did but not model identity, token cost, or wall time. §16. |
| Reproducible dataset + public-source citations | Improve | Synthetic electrical-v1 dataset is reproducible; no public-source corpus with citations yet. |
| Long-running plans + memory + restart recovery | Build | §14. |
| Real tool interfaces + logged tool execution | Improve | REST endpoints are real; no execution log per run. §14. |
| Multimodal + advanced document understanding | Build | §15. |
| Forecasting with ranges + explanations | Build | §8 (Lead-time Prediction). |
| Record linking across disconnected systems | Improve | Supplier normalisation links quote → supplier record; no cross-system linking yet (vendor discovery would need it). |

## Private / offline requirement check (`KAYA_CHALLENGE §3`)

| Requirement | State |
|---|---|
| Agents execute in private environment | Partial — backend + DB are local; no LLM reasoning yet. |
| Open-weight models served locally | Build — none installed. |
| No data leaves offline | Not demonstrated. |
| Core workflow offline | Partial — current workflow has no external calls, but there is no strict-offline test. |
| Local vs cloud accuracy gap | Build — nothing to compare. |
| Latency + resource usage measured | Build — §16. |
| One-command deployment | Build — Ctrl+Shift+B is a dev launcher, not a demo deployment. No Docker Compose. |
| Hardware documented honestly | Build — nothing documented. |
| No offline claims until network-isolated test passes | Keep — no such claims have been made. |

---

## Hackathon-critical vs post-hackathon

**Hackathon-critical (ship by 30 Nov):**

- MCP server (§12) exposing at least 3 read-only tools: `riskgraph`,
  `decisions/scores`, `compliance-checks`. Decide one-process-many-tools
  vs per-process first.
- Shared output envelope (`KAYA_CHALLENGE §4B`) — contract only, wired
  into MCP responses.
- Lead-time Prediction specialist (§8) as the "forecasting with ranges"
  demonstrator, even in a defensible-naïve form.
- Offline deployment (§13): one specialist on a local open-weight model,
  Docker Compose, strict-offline test passed and documented.
- Benchmark harness (§16): labelled fixture + numbers for Matching,
  SpecCheck, Anomaly, Lead-time Prediction.
- BidLevel UI (§1) so the comparison matrix is visible in the demo.

**Post-hackathon (document; defer):**

- Alternative Finder (§9), Vendor Discovery (§10), Vendor Trust (§11) —
  depth > breadth; one may still land if the above are solid.
- Identity verification (§7).
- Persistent execution + recovery (§14) beyond the minimum needed by
  long-running specialists.
- Multimodal / OCR (§15) unless demo inputs force it.
- Document viewer + deep-linked evidence.

---

## Recommended sequencing

1. **Shared output envelope** (`KAYA_CHALLENGE §4B`) — 0.5 day, unblocks
   §12 and §16.
2. **MCP server** (§12) — 1 day, read-only, 3 tools.
3. **Benchmark harness** (§16) with first fixtures for Matching + SpecCheck
   + Anomaly — 1 day.
4. **Lead-time Prediction** (§8) — 2 days, with benchmark.
5. **Offline deployment** (§13) — 3–4 days, parallelisable with §4.
6. **BidLevel UI** (§1) — 1 day, independent.
7. If time permits: Alternative Finder (§9) or Vendor Trust (§11) — 2–3
   days each.

Total hackathon-critical effort: **~10 working days**. The remaining
budget to 30 Nov is **~8 days** — expect to defer one of the "if time
permits" items and maybe compress the benchmark harness.

---

## Open decisions (require user input before implementation)

1. **MCP process model** — one FastMCP process with specialist tools vs
   one process per agent. (`KAYA_CHALLENGE §4A` holds the question.)
2. **Local LLM runtime** — Ollama vs llama.cpp.
3. **Open-weight model** — Qwen variant vs alternatives.
4. **Second specialist to ship** — Alternative Finder vs Vendor Trust
   (depth > breadth; unlikely to fit both).
5. **Benchmark data sources** — public (names needed) vs synthetic-only.
6. **DecisionTrace weights** — keep 35/30/15/10/10 or re-tune after
   evaluation? Flag in release notes either way.

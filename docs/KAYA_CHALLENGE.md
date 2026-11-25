# Kaya AI Grand Challenge — alignment reference

_Added 2026-11-22. Single source of truth for Kaya requirements and the
architectural decisions that flow from them. Other docs (`CLAUDE.md`,
`docs/PROJECT_STATUS.md`, `docs/ROADMAP.md`) point here instead of restating._

This file is authoritative for **requirements** and for **decisions**. It is
NOT a status tracker and does NOT imply any capability is implemented.
Implementation state lives in `docs/PROJECT_STATUS.md`.

---

## 1 · Challenge scope (project owner's brief, recorded verbatim-adjacent)

ProcureAI 2.0 builds a **suite of independent, deep procurement specialist
agents** that Amber (or another orchestrator) can call as needed. It is
**not** building the general-purpose long-horizon orchestrator itself.

Starting specialist areas (depth > breadth; the suite may combine or extend):

1. **Bid levelling.**
2. **Schedule and delivery risk.**
3. **Spec and submittal compliance.**
4. **Product discovery and technically valid alternatives.**
5. **Lead-time prediction with honest delivery ranges.**
6. **Vendor and subcontractor discovery using real public sources.**
7. **Vendor pre-qualification** covering licensing, safety, financial and
   legal evidence.
8. **Private, fully offline deployment** using locally served open-weight
   models.

## 2 · Mandatory specialist requirements (every specialist)

- Structured input and structured output.
- Callable by Amber / another agent through **MCP**. MCP server capability
  is required for every entry.
- Shared data formats so one specialist's output feeds another's input.
- Source evidence for every finding (document / page / row / image /
  recording / website as applicable).
- Confidence score and explicit human-escalation when uncertain.
- No fabricated vendors, products, model numbers, evidence or sources.
- Works on new, unseen inputs — not reliant on built-in answers.
- Standalone operation and straightforward README/setup.
- Declares AI models used, approximate cost and response time per run.
- Reproducible dataset construction, with public-source citations.
- Long-running plans + memory, restart recovery and failure recovery.
- Real tool interfaces with logged tool execution.
- Multimodal and advanced document understanding where applicable.
- Forecasting with ranges and explanations (no unsupported point estimates).
- Record linking across disconnected systems.

**Human review stays mandatory** for uncertain or consequential decisions.
The challenge's reliability requirement is not permission to bypass human
authorisation.

## 3 · Private / offline deployment — hackathon requirement, not future

Must demonstrate:

- Agents execute entirely inside a private environment.
- Open-weight models served locally.
- No data, prompts or outputs leave the private environment in strict
  offline mode.
- The core workflow operates fully offline.
- Local model accuracy is compared against the cloud version using the
  same evaluation cases.
- Response speed and resource usage are measured.
- One-command deployment is demonstrated.
- Actual hardware and infrastructure used are documented honestly.
- No claims of offline readiness until network-isolated testing succeeds.

**Candidates previously discussed** (not selections, not implemented):
Ollama or llama.cpp · Qwen or other suitable open-weight models · local
PostgreSQL + storage · Docker Compose.

## 4 · Architectural decisions

### A — First-class MCP architecture (confirmed)

- Each specialist must be independently callable through an MCP interface.
- Decide: **one MCP server with specialist-specific tools** vs **separate
  MCP server processes**. Analyse before implementing — do not assume
  one-process-per-agent.
- Structured, typed and versioned tool contracts.
- Expose MCP tools; where useful, also resources and reusable prompts.
- REST, frontend and MCP all route through the same underlying business
  services. No duplicated procurement calculations, eligibility rules or
  scoring in the MCP layer.
- AuthN / AuthZ, project/workspace isolation and audit logging are
  mandatory.
- Start read-only; consequential actions require authorisation and the
  existing review safeguards.
- Local MCP operation must be possible in private/offline deployment.
- Future MCP-client capability (ProcureAI consuming external MCP servers)
  is planned but not the first priority.

**Proposed technical direction** (implementation proposal, not challenge
requirement): Python integration layer · Streamable HTTP for remote MCP ·
stdio for local integrations · appropriate local authorisation.

### B — Shared agent output contract (confirmed)

Every specialist must emit:

- A common, versioned **output envelope**.
- Specialist-specific structured **payloads** inside the envelope.
- Stable project / supplier / finding identifiers.
- Standardised status and severity vocabulary.
- Source evidence references.
- Confidence and missing-information fields.
- Human-escalation requirements.
- Timestamps, provenance and relevant version information.

Pydantic / JSON Schema are proposed implementation choices. Shared
envelope + specialist-specific payloads — do not force every specialist
into identical detailed payloads.

### C — Shared intelligence architecture (confirmed)

- Central orchestration + shared procurement context.
- Specialist services independently callable.
- **No free-form agent-to-agent conversations** as the main integration
  mechanism.
- **No separate conflicting supplier scores or duplicate evidence stores.**
- **Deterministic calculations + rules** for commercial comparisons,
  mandatory compliance, eligibility and weighted scoring.
- **ML** for suitable matching, anomaly and forecasting tasks.
- **LLMs** for document interpretation and tasks where language reasoning
  adds genuine value.
- **Human authority** for consequential decisions.
- Not every specialist needs to be an autonomous LLM agent.

## 5 · Evaluation and proof requirements

Every specialist needs an evaluation plan and measurable benchmark,
including unseen cases. API tests do not equate to specialist correctness
or production readiness.

Candidate metrics (select per specialist):

- Extraction precision/recall.
- Matching precision@k.
- False technical-compliance rate.
- Cost calculation accuracy.
- Evidence citation accuracy.
- Risk detection precision/recall.
- Forecast range calibration + accuracy when data supports it.
- Decision consistency.
- Local/cloud accuracy gap.
- Latency + resource consumption.
- MCP contract and interoperability tests.
- Offline network-isolation tests.

Data: public sources + synthetic data. Document provenance, licensing,
dataset construction. **No confidential client data.**

## 6 · Kaya Compliance and Capability Gap Assessment — planning template

Next planning activity. Not started. Not a status tracker — the output
feeds `docs/PROJECT_STATUS.md` and informs `docs/ROADMAP.md`.

For every module and capability, classify as:

- **Keep** — already satisfies the requirement.
- **Improve** — working implementation needs deeper accuracy, reliability,
  evidence or evaluation.
- **Extend** — existing module needs additional capabilities.
- **Build** — missing specialist or infrastructure capability.

Assess at minimum:

- BidLevel.
- Matching and product equivalence.
- SpecCheck.
- RiskGraph and schedule dependencies.
- DecisionTrace.
- Anomaly detection.
- Human review and identity verification.
- Lead-time prediction.
- Alternative Finder.
- Vendor Discovery.
- Vendor Trust / pre-qualification.
- MCP interoperability.
- Offline / private deployment.
- Persistent execution + recovery.
- Multimodal + advanced document processing.
- Benchmarking + evaluation.

For every gap record: **severity**, **evidence needed**, **dependencies**,
**estimated effort**, and whether it is **essential for the hackathon
demonstration**. Do not mark a module as satisfying a Kaya specialist
merely because its name is similar (e.g. existing RiskGraph does not
automatically prove schedule-risk intelligence; existing lead-time fields
do not constitute lead-time prediction).

Preserve functioning implementation and use targeted changes. Separate
hackathon-critical gaps from post-hackathon improvements.

## 7 · Existing development constraints (unchanged)

- **Deadlines**: 30 Nov 2026 (implementation + pre-deployment + security +
  initial deployment); 1–5 Dec 2026 (stabilisation). Do not jeopardise
  these with uncontrolled scope expansion.
- Preserve the charcoal-and-copper design identity and established design
  system.
- User runs servers manually (VS Code). Never start servers unless
  explicitly asked.
- User manages Git through VS Code. Never commit or push.
- No package installation without explicit permission.
- No migrations or `.env` changes without explicit approval.
- Never expose or echo secrets.
- Concise, beginner-friendly guidance; one task at a time; exact commands.
- Candid feedback — push back on unnecessary complexity.
- Every Claude task ends with the nine-section handoff summary
  (task/status · files changed · backend/API changes · frontend changes ·
  exact test commands + actual results · verification gaps ·
  limitations/risks · scope confirmation · next recommended step).

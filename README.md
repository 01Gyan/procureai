# ProcureAI 2.0

**Evidence-driven procurement decision-intelligence platform** built for the Kaya AI Grand Challenge — Track 03: Vertical Agents.

ProcureAI transforms BOQs, RFQs, supplier quotations and technical datasheets into structured, comparable and evidence-backed procurement insights. It supports human reviewers in making informed procurement decisions rather than automatically awarding contracts.

## Platform Modules

- **Buyer Portal:** Manage organizations, projects, BOQs, suppliers, quotations, evaluations and procurement decisions.
- **Supplier Portal:** Manage supplier profiles, invitations, project opportunities and quotations.
- **Platform Admin:** Manage organizations, users, registrations, invitations, permissions and platform activity.

## Core Capabilities

| Capability | Description |
|---|---|
| Document Processing | Extract procurement information from uploaded documents |
| BOQ Validation | Validate item codes, attributes and procurement data |
| Supplier Matching | Match quotations against procurement requirements |
| SpecCheck | Evaluate technical compliance |
| Price Anomaly Detection | Identify unusual supplier pricing |
| BidLevel | Compare supplier bids |
| RiskGraph | Analyze procurement risks |
| DecisionTrace | Support explainable procurement decisions |
| Human Review | Record decisions, rationale and supporting evidence |
| Specialist Agents | Extend procurement analysis with specialized capabilities |

## MCP Integration

ProcureAI provides Model Context Protocol (MCP) integration for external AI agents and compatible clients.

Available specialist tools include:

- `bidlevel.get`
- `compliance.checks.list`
- `riskgraph.get`
- `decisions.scores`
- `anomaly.flags.list`

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend | React 19, TypeScript, Vite |
| Backend | Python, FastAPI |
| Database | PostgreSQL 18 |
| ORM / Migrations | SQLAlchemy, Alembic |
| Infrastructure | Docker, Docker Compose, Nginx |
| AI Integration | Model Context Protocol (MCP) |
| Testing | Pytest, Vitest |

## Security and Architecture

- Role-based access for buyers, suppliers and administrators.
- Organization and project-level access boundaries.
- Authentication and authorization controls.
- Audit logging and traceable evaluation records.
- Database schema migrations managed through Alembic.
- Human approval required for supplier decisions.

## Deployment

**Existing V1 production infrastructure**
- Frontend: Vercel
- Backend: Render
- Database: Neon PostgreSQL

**V2 development environment**
- Containerized frontend, backend and PostgreSQL services.
- Docker Compose orchestration.
- Nginx application ingress.

V2 production deployment and database migration are separate release activities. Existing production accounts and data must be preserved.

## Guiding Principle

**Decision support, not autonomous decision-making.**

Every important finding should be supported by traceable evidence. Missing evidence is treated as unknown, never automatically considered compliant. Humans remain responsible for procurement decisions.

---

**ProcureAI 2.0 — Evidence. Intelligence. Accountability.**

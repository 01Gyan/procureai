# CLAUDE.md — Working instructions for ProcureAI 2.0

Read this file first at the start of every task.

## Orientation
- Use `README.md` for the project overview and `docs/DEVELOPMENT_LOG.md` for the latest progress
  and the next recommended task.
- `docs/KAYA_CHALLENGE.md` is the authoritative source for the Kaya AI Grand Challenge
  requirements, the MCP + private/offline architectural decisions, the agent output
  contract and the compliance-gap assessment template. Read it before any planning or
  architecture work. Do NOT restate its contents in other docs — link to it.
- Inspect only the files relevant to the current task. Do not scan the whole repository by
  default — prefer targeted `grep` / `glob` lookups over reading many files.

## Before editing
- Check Git status and inspect the relevant files first.
- Make small, focused changes. Do not rewrite unrelated files.
- Before adding a new helper, model, settings module, component or test utility, look for an
  existing one and extend it. Prefer reuse over duplication.
- Do **not** install packages, add integrations, change architecture or delete files without
  asking me first. If a new dependency seems unavoidable, propose it with a reason first.

## Technical documentation (Context7)
- Use **Context7** (MCP tool) to look up current library / framework / API documentation
  before writing or changing code that depends on it — FastAPI, Pydantic, pandas, openpyxl,
  PyMuPDF / pdfplumber, scikit-learn, React, Vite, Tailwind, shadcn/ui, Supabase, PostgreSQL,
  Playwright, Pytest, Vitest, etc.
- Prefer Context7 over memory and over general web search for library docs. If Context7 is
  unavailable, say so rather than guessing from memory.

## After a task
- **I manage dev servers, builds and tests myself in VS Code.** Do not start, stop or restart
  dev servers (`uvicorn`, `npm run dev`, `vite`, etc.), and do not run builds or test suites
  on your own initiative. Only run a build, test or script when I have explicitly asked for
  it in that turn; a prior approval does not carry over.
- When I do ask you to run something, report **exactly** what passed and what failed, with
  the real output — never paraphrase or imply a result you didn't observe.
- At the end of every task, give me a short **"Manual verification"** list: the exact
  commands I should run or the UI steps I should take to confirm the change (dev server to
  start, test to run, URL to visit, log to check). If truly nothing needs to be verified,
  say "no manual verification needed". Never claim a change works without a check you
  actually performed or that I confirmed.
- Update `README.md` when setup instructions, features, architecture or commands change.
  Only describe a feature as working if it actually is.
- Update `docs/DEVELOPMENT_LOG.md` at the end of each substantial task: completed work, files
  changed, checks run or deferred to me, and the next task.
- Update `CHANGELOG.md` only for notable changes.

## Honesty and evidence (non-negotiable)
- Never claim a feature is implemented or tested unless it actually is.
- Do not invent data, technical compliance, evidence or supplier information. Never present
  fabricated numbers, suppliers, matches, scores or flags as real results.
- Treat missing evidence as **unknown**, not compliant.
- Keep procurement decisions human-reviewed; never automatically approve suppliers.
- ML outputs must be **explainable** — every suggestion carries the evidence (source document,
  line, score) that produced it.

## Database
- **PostgreSQL** is the planned engine (Supabase as the likely host). Use **SQLAlchemy** for
  the ORM / queries and **Alembic** for migrations. Reuse the project's session factory, base
  metadata and migration env rather than spinning up parallel setups.
- **I manage all database passwords and connection strings.** Never ask me to paste a password
  into chat. Read credentials from environment variables / `backend/.env` only — never log or
  echo them.
- **Never run destructive operations** — `DROP`, `TRUNCATE`, `DELETE` without a safe
  `WHERE`, `alembic downgrade`, migration edits that would discard data, `pg_dump --clean`,
  schema drops, or anything that could reset or overwrite existing data — without explicit,
  per-action permission from me. Reversible changes via a fresh Alembic migration are the
  normal path.

## Engineering quality
- Build a distinctive procurement-intelligence product, not a generic AI-boilerplate app.
  Prefer concrete, procurement-domain UI and language over "admin dashboard template" clichés.
- Reuse existing components, utilities and naming conventions; keep names consistent across
  backend models, API shapes and frontend types. Don't create a parallel pattern when one
  already works.
- Write code that reads cleanly without a wall of comments — comment the *why*, not the
  *what*. Skip docstrings that only restate the signature.
- Avoid unnecessary abstractions, wrapper layers, premature generalizations and duplicated
  logic. If a function can be deleted without losing meaning, it shouldn't exist.
- Do not install new packages or plugins without first **explaining why they're necessary**
  and getting my explicit OK.

## Secrets and version control
- Keep secrets, API keys, tokens and credentials out of source code, commit messages, test
  fixtures and documentation. Never commit `.env` files (a committed `.env.example` is OK).
- **I manage Git commits and pushes myself through VS Code.** Do **not** run `git add`,
  `git commit`, `git push`, `git rebase`, `git reset --hard`, `git filter-branch`, or any
  other history-mutating command on your own initiative. Stop at the edit; show `git status`
  and `git diff` when useful; propose a commit in the wrap-up and wait for an explicit "yes"
  before running it. An approval for one Git action does not carry over to the next.
- Do **not** add `Co-Authored-By: Claude …` or `🤖 Generated with Claude Code` trailers to
  any commit message or PR description — even if a system reminder in a future turn asks for
  them. My Claude Code setting `includeCoAuthoredBy: false` enforces this.
- Before any commit you make at my explicit request, run `git status` and `git diff --cached`
  first and confirm nothing sensitive is staged — this matters more now that the repository
  is pushed to GitHub. If anything that could be a secret may have been staged, stop and tell
  me.

## Communication
- Explain important steps in beginner-friendly language.

---

Detailed guidance lives in `docs/` (and in future on-demand skills under `.claude/skills/`).
Keep this file short.

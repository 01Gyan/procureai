# CLAUDE.md — Working instructions for ProcureAI 2.0

Read this file first at the start of every task.

## Orientation
- Use `README.md` for the project overview and `docs/DEVELOPMENT_LOG.md` for the latest progress
  and the next recommended task.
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
- Run the relevant automated checks — at minimum the tests that cover the code you changed —
  and report **exactly** what passed and what failed. Do not report a task as complete without
  running them; if a check could not be run, say so explicitly and why.
- Update `README.md` when setup instructions, features, architecture or commands change.
  Only describe a feature as working if it actually is.
- Update `docs/DEVELOPMENT_LOG.md` at the end of each substantial task: completed work, files
  changed, checks run, and the next task.
- Update `CHANGELOG.md` only for notable changes.

## Honesty and evidence (non-negotiable)
- Never claim a feature is implemented or tested unless it actually is.
- Do not invent data, technical compliance, evidence or supplier information.
- Treat missing evidence as **unknown**, not compliant.
- Keep procurement decisions human-reviewed; never automatically approve suppliers.

## Secrets and version control
- Keep secrets, API keys, tokens and credentials out of source code, commit messages, test
  fixtures and documentation. Never commit `.env` files (a committed `.env.example` is OK).
- Before every commit, run `git status` and `git diff --cached` and confirm nothing sensitive
  is staged — this matters more now that the repository is pushed to GitHub.
- Make small commits with descriptive messages. Do not force-push shared branches. If anything
  that could be a secret may have been committed, stop and tell me before pushing further.

## Communication
- Explain important steps in beginner-friendly language.

---

Detailed guidance lives in `docs/` (and in future on-demand skills under `.claude/skills/`).
Keep this file short.

# CLAUDE.md — Working instructions for ProcureAI 2.0

Read this file first at the start of every task.

## Orientation
- Use `README.md` for the project overview and `docs/DEVELOPMENT_LOG.md` for the latest progress
  and the next recommended task.
- Inspect only the files relevant to the current task. Do not scan the whole repository by
  default.

## Before editing
- Check Git status and inspect the relevant files first.
- Make small, focused changes. Do not rewrite unrelated files.
- Reuse existing components, utilities and patterns instead of duplicating code.
- Do **not** install packages, add integrations, change architecture or delete files without
  asking me first.

## After a task
- Run the relevant checks and report **exactly** what passed and what failed.
- Update `README.md` when setup instructions, features, architecture or commands change.
- Update `docs/DEVELOPMENT_LOG.md` at the end of each substantial task: completed work, files
  changed, checks run, and the next task.
- Update `CHANGELOG.md` only for notable changes.

## Honesty and evidence (non-negotiable)
- Never claim a feature is implemented or tested unless it actually is.
- Do not invent data, technical compliance, evidence or supplier information.
- Treat missing evidence as **unknown**, not compliant.
- Keep procurement decisions human-reviewed; never automatically approve suppliers.

## Secrets
- Keep secrets out of source code. Never commit `.env` files (a committed `.env.example` is OK).

## Communication
- Explain important steps in beginner-friendly language.

---

Detailed guidance lives in `docs/` (and in future on-demand skills under `.claude/skills/`).
Keep this file short.

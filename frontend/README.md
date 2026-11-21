# ProcureAI 2.0 — Frontend

React + TypeScript + Vite single-page app, styled with **Tailwind CSS v4** under an
**editorial-industrial design system** (ivory paper, charcoal setting, hairline rules,
restrained burnt-copper accent). Fonts: **Fraunces** (display serif) + **IBM Plex Sans**
(UI) + **IBM Plex Mono** (numerics), loaded from Google Fonts. Current scope: a
**dashboard shell** with real empty states and a live backend-health indicator. **No
procurement data is fabricated.**

## Status

🟡 **Foundation only.** Pages for projects, documents, suppliers and review are stubbed
("Not implemented yet"). The dashboard talks to the real backend `GET /health` — everything
else is empty states until the backend grows.

## Structure

```
frontend/
├── index.html
├── package.json
├── vite.config.ts            # Vite + React + Tailwind v4 + Vitest
├── tsconfig.json / .app.json / .node.json
├── eslint.config.js
├── .prettierrc.json
├── components.json           # shadcn config (for future `npx shadcn@latest add …`)
├── .env.example              # VITE_API_BASE_URL template
└── src/
    ├── main.tsx              # React entry (Router + React Query providers)
    ├── App.tsx               # Top-level app
    ├── routes.tsx            # React Router v7 route table
    ├── index.css             # Tailwind v4 + design tokens + dark-mode overrides
    ├── vite-env.d.ts
    ├── lib/
    │   ├── api.ts            # Fetch wrapper; VITE_API_BASE_URL; typed getHealth()
    │   └── utils.ts          # cn() helper
    ├── components/
    │   ├── ui/               # Editorial primitives — Button, Card (Panel-styled),
    │   │                     #   Panel, PageHeader, Figure/FigureRow, StatusPill,
    │   │                     #   EvidenceLink, Rule, Breadcrumb, StatusMark,
    │   │                     #   KeyNumber, DefinitionList
    │   ├── layout/           # AppShell, Sidebar, Topbar (with dark-mode toggle)
    │   └── common/           # EmptyState, MetricCard, HealthIndicator (+ tests)
    ├── pages/
    │   ├── Dashboard.tsx     # Metrics + activity + review queue — all empty states
    │   ├── Projects.tsx      # Shared placeholder for /projects, /documents, /suppliers, /review
    │   └── NotFound.tsx
    └── test/
        └── setup.ts          # Vitest + jest-dom setup
```

## Setup (not yet run — dependencies are not installed)

From the `frontend/` directory:

```powershell
# 1. Install dependencies (you run this, not me)
npm install

# 2. (Optional) Copy the env template
# PowerShell:
Copy-Item .env.example .env
```

## Run the dev server

```powershell
# from frontend/
npm run dev
```

The dev server listens on http://127.0.0.1:5173 by default.
The backend must be running on `VITE_API_BASE_URL` (default http://127.0.0.1:8000) for the
health chip in the top bar to go green.

## Test

```powershell
# from frontend/
npm run test        # single run (Vitest)
npm run test:watch  # watch mode
```

## Lint and format

```powershell
npm run lint
npm run format
```

## Design system

**Editorial-industrial.** A consultancy monograph meets an engineering spec sheet: ivory
surfaces, charcoal type, hairline rules, dense data typography, restrained burnt-copper
accent. No gradients, no glass, no shadows, no oversized metric tiles. See
[docs/ROADMAP.md](../docs/ROADMAP.md) for the per-module layouts planned for 26 – 28 Nov.

**Design tokens** live in `src/index.css` under a Tailwind v4 `@theme` block:

- **Paper**: `--surface-paper` / `--surface-panel` / `--surface-sunk`
- **Type**: `--ink-900` (primary) / `--ink-600` (secondary) / `--ink-400` (metadata)
- **Rule**: `--rule` (1px hairline, the only divider)
- **Accent**: `--accent` (burnt copper `#B35A1E` light / `#D97A3A` dark) — used **only**
  for evidence anchors, human-review marks, selected states and focus rings
- **Flags**: `--flag-ok` (moss), `--flag-review` (ochre), `--flag-risk` (oxblood),
  `--flag-unknown` (equal to `--ink-400` — unknown is neutral, never implied-ok)
- Shadcn-compatible aliases (`--color-*`) map to the editorial tokens so existing screens
  inherit the look without a structural rewrite

**Typography**

- **Display** (page titles) — Fraunces variable serif, 28 – 40 px, tight tracking
- **Section labels** — IBM Plex Sans, 10 – 11 px uppercase, +14 – 18 % tracking
- **Body / UI** — IBM Plex Sans, 13 – 15 px, 1.55 line-height
- **Numerics / code** — IBM Plex Mono with `tabular-nums lining-nums` everywhere data
  tables appear — essential for BidLevel, SpecCheck and RiskGraph

**Theming.** Light/dark via a `.dark` class on `<html>`. Light is the default; dark is a
real inverted paper stock (bitumen on vellum type), not an afterthought. The Topbar toggles
it and persists the choice in `localStorage`.

**Print.** Dashboards, BidLevel, SpecCheck, RiskGraph and DecisionTrace print cleanly to
A4: chrome is hidden, rules are preserved, type is forced to black on white. See the
`@media print` block in `src/index.css`.

**Primitives**

- `Panel` / `PanelHeader` / `PanelBody` / `PanelFooter` — hairline-bordered editorial
  containers (replaces shadcn's elevated `Card`; the `Card` export now renders as a Panel
  for backward compatibility)
- `PageHeader` — kicker · Fraunces display title · standfirst · meta/actions
- `Figure` / `FigureRow` — editorial "figure" entry (replaces oversized metric tiles)
- `StatusPill` — four-state outlined pill (`ok` / `review` / `risk` / `unknown` / `neutral`)
- `EvidenceLink` — copper-underlined anchor linking derived values to source documents
- `Rule` — hairline divider, with optional micro-caps section label
- `Breadcrumb` — micro-caps path above a `PageHeader`
- `StatusMark` — small 10 px industrial status square + optional mono label
- `KeyNumber` — one-per-screen large Plex Mono headline numeric
- `DefinitionList` — hairline-separated label / value rows for spec sheets

**Evidence-first UI.** Every component that eventually renders a derived value (match,
flag, compliance) is expected to carry an `EvidenceLink` to its source document. The data
primitives (`MetricCard`, `Figure`, `DefinitionList`) honestly render "—" + "No data yet"
until real values arrive. `StatusPill` treats `unknown` as neutral, never as `ok`.

## Future additions (not included in the foundation)

- shadcn/ui components added via `npx shadcn@latest add <name>` as they are needed.
- Playwright end-to-end config (planned per `docs/TESTING.md`).
- Real pages for projects, documents, suppliers, review — each paired with the matching
  backend endpoint.

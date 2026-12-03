---
name: ProcureAI 2.0
description: Editorial-industrial procurement intelligence — paper, hairlines, copper.
colors:
  paper: "#f4efe5"
  panel: "#faf6ec"
  sunk: "#ece5d4"
  ink-900: "#1b1a17"
  ink-600: "#4f4a42"
  ink-400: "#70685a"
  rule: "#d8d2c4"
  accent: "#b35a1e"
  accent-contrast: "#fdf9ef"
  flag-ok: "#3f5329"
  flag-review: "#8f6a1f"
  flag-risk: "#8c2e20"
  flag-unknown: "#70685a"
typography:
  display:
    fontFamily: "Fraunces, ui-serif, Georgia, 'Times New Roman', serif"
    fontSize: "clamp(28px, 4vw, 40px)"
    fontWeight: 500
    lineHeight: 1.05
    letterSpacing: "-0.01em"
  headline:
    fontFamily: "IBM Plex Sans, ui-sans-serif, system-ui, sans-serif"
    fontSize: "18px"
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: "-0.005em"
  title:
    fontFamily: "IBM Plex Sans, ui-sans-serif, system-ui, sans-serif"
    fontSize: "16px"
    fontWeight: 600
    lineHeight: 1.3
  body:
    fontFamily: "IBM Plex Sans, ui-sans-serif, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.55
  label:
    fontFamily: "IBM Plex Sans, ui-sans-serif, system-ui, sans-serif"
    fontSize: "11px"
    fontWeight: 500
    lineHeight: 1.2
    letterSpacing: "0.14em"
  numeric:
    fontFamily: "IBM Plex Mono, ui-monospace, 'SFMono-Regular', Menlo, Consolas, monospace"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.3
    fontFeature: "tnum, lnum"
rounded:
  none: "0"
  sm: "2px"
  md: "2px"
  lg: "2px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "16px"
  lg: "24px"
  xl: "32px"
  xxl: "48px"
components:
  button-primary:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.accent-contrast}"
    rounded: "{rounded.sm}"
    padding: "0 16px"
    height: "36px"
    typography: "{typography.body}"
  button-secondary:
    backgroundColor: "{colors.sunk}"
    textColor: "{colors.ink-900}"
    rounded: "{rounded.sm}"
    padding: "0 16px"
    height: "36px"
  button-outline:
    backgroundColor: "transparent"
    textColor: "{colors.ink-900}"
    rounded: "{rounded.sm}"
    padding: "0 16px"
    height: "36px"
  button-ghost:
    backgroundColor: "transparent"
    textColor: "{colors.ink-900}"
    padding: "0 16px"
    height: "36px"
  panel:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.ink-900}"
    rounded: "{rounded.sm}"
    padding: "20px"
  panel-header:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.ink-600}"
    padding: "12px 20px"
    typography: "{typography.label}"
  status-pill-ok:
    backgroundColor: "transparent"
    textColor: "{colors.flag-ok}"
    rounded: "{rounded.sm}"
    padding: "2px 6px"
    typography: "{typography.label}"
  status-pill-review:
    backgroundColor: "transparent"
    textColor: "{colors.flag-review}"
    rounded: "{rounded.sm}"
    padding: "2px 6px"
    typography: "{typography.label}"
  status-pill-risk:
    backgroundColor: "transparent"
    textColor: "{colors.flag-risk}"
    rounded: "{rounded.sm}"
    padding: "2px 6px"
    typography: "{typography.label}"
  status-pill-unknown:
    backgroundColor: "transparent"
    textColor: "{colors.ink-600}"
    rounded: "{rounded.sm}"
    padding: "2px 6px"
    typography: "{typography.label}"
  evidence-link:
    backgroundColor: "transparent"
    textColor: "{colors.ink-900}"
    padding: "0"
  figure-value:
    backgroundColor: "transparent"
    textColor: "{colors.ink-900}"
    typography: "{typography.numeric}"
---

# Design System: ProcureAI 2.0

## Overview

**Creative North Star: "The Consultancy Monograph"**

ProcureAI's interface is set like a procurement consultancy's published report. Pages
open with a serif masthead and a standfirst, then move into dense, tabular technical
sections rendered in monospaced numerics against a warm ivory paper stock. Hairline
rules — not shadows — mark structure. The only chromatic accent is a restrained
burnt copper (#B35A1E), reserved for the three moments that matter: a link to source
evidence, the primary human-review action, and the active focus ring.

The system reads as a printed report rendered on screen rather than a dashboard
imitating print. That difference governs every decision: typography carries the voice,
density carries the information, and colour is a signature — not a surface treatment.
The look rejects the generic AI-SaaS vocabulary of purple/blue gradients, oversized
tiles, glassmorphism, big rounded cards, decorative imagery and emoji iconography.
Procurement users scan dense evidence under time pressure; the interface has to
respect that work by staying quiet and precise.

**Key Characteristics:**
- Warm off-white paper surfaces (ivory, vellum, parchment), never pure white.
- Charcoal typography set in **Fraunces** (display serif), **IBM Plex Sans** (UI body),
  **IBM Plex Mono** (all numerics).
- 1 px hairline rules do the work that shadows usually do; nothing is "lifted".
- A single burnt-copper accent `#B35A1E`, used sparingly on evidence, human-review and focus.
- Four-state truth: `ok` / `review` / `risk` / **`unknown`** — unknown is neutral ink,
  never implied-green.
- Tabular lining figures (`tnum`, `lnum`) on every numeric cell so columns align.

## Colors

The palette is a printed-report stock: warm ivory paper, charcoal setting ink,
hairline rule, and a single oxidised-metal accent. Every surface has a named
paper-weight; every ink has a named tonal weight.

### Primary
- **Burnt Copper** (`#B35A1E`): the only chromatic accent. Used *only* for evidence-link
  underlines, the primary button fill, selected / active state marks, and the focus ring.
  If copper appears on more than ~10% of any screen, something is being miscast as primary.

### Neutral — Paper (surfaces)
- **Ivory** (`#F4EFE5` — `--surface-paper`): the main page stock.
- **Vellum** (`#FAF6EC` — `--surface-panel`): the lighter stock for Panels and data tables.
- **Parchment** (`#ECE5D4` — `--surface-sunk`): the slightly darker stock for empty rows,
  filter bars, tabs, and hovered table rows.

### Neutral — Ink (type)
- **Charcoal** (`#1B1A17` — `--ink-900`): primary type and headline numerics. **13:1** on
  Ivory (AAA).
- **Slate** (`#4F4A42` — `--ink-600`): secondary type, section labels, captions. 7:1 on Ivory (AAA).
- **Dust** (`#70685A` — `--ink-400`): metadata and the `unknown` state. ~5:1 on Ivory (AA).

### Neutral — Rule (dividers)
- **Hairline** (`#D8D2C4` — `--rule`): the single divider weight. All borders, table rules,
  Panel outlines, section separators. Never more than 1 px.

### Procurement Flag Palette
Semantic marks, used only inside `StatusPill` / `StatusMark`. Muted enough to coexist in
dense tables without shouting; each tested to ≥ 4.5 : 1 on Ivory at 11 px.
- **Moss** (`#3F5329` — `--flag-ok`): compliant / confirmed. Never bright green.
- **Ochre** (`#8F6A1F` — `--flag-review`): needs human review / pending.
- **Oxblood** (`#8C2E20` — `--flag-risk`): non-compliant / high risk / parse failed.
- **Dust** (`#70685A` — `--flag-unknown`): **unknown**. Shares value with `--ink-400` on
  purpose — unknown is a neutral absence, not a hopeful green.

### Dark mode — inverted paper stock
The system inverts in dark: Bitumen (`#161412`) is the paper, Vellum-inverse
(`#1E1B18`) the panel; charcoal becomes `#EDE7DA`; copper lightens to `#D97A3A` so it
stays AA against bitumen. Flag palette lightens in step.

### Named Rules
**The Copper Rarity Rule.** Burnt copper appears on three moments only: an `EvidenceLink`
anchor, the primary human-review action, and the focus ring. If copper is on anything
else — a border, a heading, a divider — it isn't copper's job.

**The Unknown-Is-Not-OK Rule.** Missing data renders as em-dash + "No data yet" and
uses `--flag-unknown` (identical to `--ink-400`). Unknown never borrows `--flag-ok` or
the copper accent.

## Typography

**Display font:** Fraunces (variable serif, 9–144 optical sizes, weights 400 / 500 / 600),
loaded from Google Fonts.
**Body / UI font:** IBM Plex Sans (400 / 500 / 600).
**Numeric / code font:** IBM Plex Mono (400 / 500) with `font-feature-settings:
"tnum", "lnum"` enabled globally on tables.

**Character:** editorial authority at the top, technical precision in the body. The
pairing is deliberately mixed — Fraunces for the voice, Plex Sans for the muscle,
Plex Mono for the truth of a number.

### Hierarchy
- **Display** (Fraunces 500, `clamp(28px, 4vw, 40px)`, 1.05, `-0.01em`): page titles only.
  One per screen, on the `PageHeader` masthead. Never used inside a Panel.
- **Headline** (Plex Sans 600, 18 px, 1.3): sub-page headings, rarely used.
- **Title** (Plex Sans 600, 16 px, 1.3): dialog titles, important inline headings.
- **Body** (Plex Sans 400, 14 px, 1.55): all running text. Max measure ~65–75 ch.
- **Label** (Plex Sans 500, 10–11 px, uppercase, `+0.14em` tracking): the micro-caps
  section label — the rhythm instrument of the system. Appears on every PanelHeader,
  every Figure, every DefinitionList, every Breadcrumb. Scannable at a glance.
- **Numeric** (Plex Mono 400 / 500, 13 px running or 28 px for KPI, 1.3, tabular-nums):
  every price, quantity, UUID, ID, lead-time, warranty, score. Mono is non-negotiable
  wherever numbers appear in a table column or next to another number.

### Named Rules
**The Monospaced-Numerics Rule.** Every numeric value visible to a user is set in Plex
Mono with `tnum, lnum`. Never a proportional font for a price, a count, a score or a
UUID. Column alignment is the whole point.

**The Micro-Caps Section Label Rule.** Section headings inside the body use Plex Sans
10–11 px, uppercase, `+0.14em` tracking — not sentence-case `<h2>`s. This is how
PanelHeader, Figure, DefinitionList and Breadcrumb all rhyme without a library.

## Layout

**Grid.** 12-column grid at ≥ 1024 px with 24 px gutters; 6-column at tablet; stacked at
mobile. Content max-width 1440 px, left-aligned to a 48–64 px outer gutter — the shell
reads as anchored, not centred.

**Density is purposeful; breathing room is also purposeful.** Section vertical rhythm is
32–48 px between blocks; inside a Panel, 12–20 px. Data-table rows land on 32–40 px.
Dense enough that a procurement manager can scan a 15-line BOQ without scrolling.

**Spacing scale** (Tailwind v4 defaults, in 4 px steps). Reach for these only: 4, 8, 12,
16, 24, 32, 48, 64. Prefer 24 and 32 for section rhythm (vs. the usual 16).

**Breakpoints.** 420 / 768 / 1024 / 1280 / 1440. Design primarily at 1440; BidLevel-type
tables degrade to a supplier-tab layout below 1024; RiskGraph transposes to a list below
768.

**Print is a first-class breakpoint.** `@media print` strips chrome, forces black-on-white
ink, keeps hairlines. Procurement users print for signing meetings.

## Elevation & Depth

**Flat-by-default. Hairline is elevation.** The system uses no `box-shadow` anywhere.
Depth is communicated by two devices working together:

1. **1 px hairline rules** (`--rule` = `#D8D2C4`): the single divider weight. Borders of
   Panels, column rules in tables, horizontal section separators, dotted-off empty states
   — all one weight, no second rule weight exists.
2. **Three-tone paper stock**: `--surface-paper` → `--surface-panel` → `--surface-sunk`
   (ivory → vellum → parchment). Panels sit slightly above page stock; sunk rows and
   hovered table rows go a step deeper. These shifts are small (3–5% L) by design —
   just enough to separate without stripes.

The only moment where anything "lifts" is the **focus ring**: a 2 px copper outline with
a 2 px offset, on every interactive element. That is the elevation moment.

### Named Rules
**The Flat-and-Hairline Rule.** No `box-shadow`. Not on cards, not on modals, not on
tooltips, not on hover. Depth is paper-stock steps + 1 px rule + focus ring only.

## Shapes

Deliberately **non-rounded**. Max corner radius anywhere is **2 px**. Buttons, Panels,
inputs, pills — all `rounded-[2px]`. Even the StatusMark square is a 10 px square with a
1 px radius. The language is engineered: edges meet cleanly, corners are measured, and
nothing blobs into a "friendly" pill.

Borders are always 1 px solid `--rule`. Dashed borders exist only on the `EmptyNote`
(an editorial footnote device). No gradient borders, no coloured borders (except the
copper focus ring and the thin status-pill outline).

## Components

### Buttons
- **Shape:** 2 px radius, 36 px height (default), 32 px (sm), 40 px (lg), 36 × 36 (icon).
- **Primary** (copper): `background #B35A1E`, `color #FDF9EF`. *Used sparingly* — only for
  the primary human-review action on the screen (Confirm, Approve, Save decision).
- **Secondary**: `background #ECE5D4`, `color #1B1A17`.
- **Outline**: `border 1px #D8D2C4`, `background transparent`, `color #1B1A17`.
- **Ghost**: `background transparent`, `color #1B1A17`, underline-on-hover with copper
  decoration.
- **Destructive**: `background #8C2E20`, `color #FDF9EF` — for permanent-deletes only.
- **Hover:** copper button brightens 10%; others swap background to `--rule`. No lift.
- **Focus:** 2 px copper ring, 2 px offset, on all variants.

### Panel (signature container)
- **Shape:** 2 px radius, 1 px solid `--rule` on all sides, `background #FAF6EC` (vellum).
- **Header:** 12 × 20 px padding, bottom hairline, label on the left in Plex Sans 11 px
  uppercase `+0.14em`, optional mono meta on the right (`--ink-400`), optional actions.
- **Body:** 20 px padding (or `p-0` when a DataTable sits inside).
- **Footer:** optional; 12 × 20 px padding, top hairline, Plex Sans 12 px `--ink-600`.
- Replaces every shadcn-era "Card" — no shadow, no soft glow.

### Status Pills
- **Shape:** 2 px radius, outlined (never filled), 2 × 6 px padding.
- Four state variants, label is Plex Sans 10 px uppercase `+0.14em`:
  - `ok` → border + text `#3F5329` (moss)
  - `review` → border + text `#8F6A1F` (ochre)
  - `risk` → border + text `#8C2E20` (oxblood)
  - `unknown` → border `--ink-400`, text `--ink-600`
  - `neutral` → border `--rule`, text `--ink-600`
- The pill is a **label, not a badge decoration**. Keep it small (1 line, flush with
  surrounding text).

### Evidence Link (signature primitive)
- The copper-underlined mono anchor that links a derived value to its source document.
- **Shape:** inline, Plex Mono 11 px uppercase `+0.10em`, `text #1B1A17`, `text-decoration
  underline`, `text-decoration-color #B35A1E` 1 px, `text-underline-offset 3px`. On hover
  the underline thickens to 2 px.
- Prefixed with a small copper glyph `↳`, then the reference label ("BOQ p.4 L23",
  "Datasheet §2.3").
- **Every ML output, flag or comparison value in the product must be able to carry one.**
  This is the primitive that embodies the evidence-first principle.

### Figure / FigureRow
- Editorial "figure" entry — the replacement for oversized metric tiles.
- **Shape:** top hairline rule, 12 px top padding, 24 px right gutter.
- **Structure:** micro-caps label (`--ink-600`) with optional mono trend on the right;
  below, a Plex Mono 28 px value (or em-dash in `--ink-400` when unknown) with an
  optional 11 px uppercase unit chip; below, a Plex Sans 12 px `--ink-400` caption
  ("No data yet" when unknown).
- FigureRow lays them 2–5 across on a hairline-separated grid.

### Data Table (planned, pattern described here)
Not yet shipped as a primitive but the pattern is set by Panel + Figure + StatusPill:
- No alternating row backgrounds. Hairline column dividers only.
- Row hover tints to `--surface-sunk`.
- Sticky header with a bottom hairline.
- Numerics right-aligned, Plex Mono, tabular-nums.
- Column header = Plex Sans 10 px uppercase `+0.14em` in `--ink-600`.
- Selected row: 2 px copper left edge, no background change.

### Inputs / Fields
- **Shape:** 1 px `--rule` border, 2 px radius, `background --surface-paper` (so inputs
  don't disappear into vellum Panels).
- **Focus:** 2 px copper ring, 2 px offset, border stays `--rule`.
- **Label:** Plex Sans 10 px uppercase `+0.16em` `--ink-600`, with a copper `*` when required.

### Navigation (sidebar)
- Numbered sections, each a hairline divider between groups.
- Active state: subtle background shift to `--surface-sunk`, no copper fill. Copper is
  too loud for navigation.
- Micro-caps label (`--ink-600`) + 14 px icon from lucide-react.

### Named Rules
**The No-Shadow Rule.** `box-shadow` is banned except for the focus ring. Elevation is
hairline + paper stock. If a component "needs" a shadow, it needs a hairline instead.

**The Small-Copper Rule.** Copper appears at most on three elements on any single screen:
one primary button, the focus ring, and evidence links. If there is a fourth, demote one.

## Do's and Don'ts

### Do:
- **Do** use `EvidenceLink` on every derived value — a match score, a flag, a compliance
  result, a computed total. If there is no source to link to, the value is `unknown`.
- **Do** set every numeric in Plex Mono with `tnum, lnum`. A price in Plex Sans is wrong.
- **Do** keep `rounded-[2px]` everywhere. No `rounded-lg`, no `rounded-full` except on
  the status-mark's 1 px square.
- **Do** use hairlines (`border-[var(--rule)]`) wherever you'd reach for a shadow.
- **Do** render missing data as em-dash + "No data yet" in `--ink-400`. Never zero,
  never a placeholder number.
- **Do** write micro-caps section labels in Plex Sans 10–11 px uppercase `+0.14em`.
- **Do** honour print: nothing on-screen may be chrome that stops a procurement manager
  printing a BOQ comparison legibly to A4.

### Don't:
- **Don't** add `box-shadow` to any surface. Not hover, not modal, not tooltip.
- **Don't** use copper for decoration — only for evidence anchors, primary human
  actions, and focus rings.
- **Don't** render `unknown` as green or as a copper-coloured pill. Unknown is neutral
  ink `--ink-400`.
- **Don't** fabricate numbers to fill empty states. The honest em-dash is the design.
- **Don't** reach for purple/blue AI gradients, glassmorphism, oversized rounded tiles,
  emoji icons, decorative AI imagery, or generic SaaS "overview" pages.
- **Don't** auto-approve a supplier anywhere in the UI. Every confirmation is a human
  action with a reviewer name and a timestamp.
- **Don't** invent a second border weight. One hairline (`--rule`, 1 px).

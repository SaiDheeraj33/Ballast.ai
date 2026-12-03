# Ballast design system

## Direction
**Personality:** Sophistication & trust, tuned for a dense operations console (B2B: lending, clinics, collections).
**Concept:** *Ballast* is the weight that keeps a ship upright. The UI is the calm, engineered hull under live AI
calls: a ship's logbook, not a neon AI toy.
**Foundation:** cool-neutral "hull" greys with a navy cast · **Depth:** layered shadows (light), hairline rings (dark).
**Default theme:** light ("chart paper"); dark and system modes are user-selectable and persisted.

## Colour
| Role | Token | Notes |
| --- | --- | --- |
| Action / brand | `brand-600` (light) · `brand-500` (dark), harbour blue `#2b55cf` | The only accent. Solid fills always carry `text-paper`. |
| Live / attention | `signal-500/600`, international orange | Reserved for things that need a human now: live calls, pending approvals, "awaiting approval". |
| Success · warning · danger | emerald · amber · rose | Status only; never decoration. |
| Text | `slate-50` heading → `slate-200` body → `slate-500` secondary → `slate-600` muted | Light ramp tuned for WCAG AA on white. |
| Surfaces | `ink-950` canvas → `ink-900` card → `ink-850` popover | Light: chart paper `#f4f6f9` + white cards. Dark: `#0a0d14` → `#10141d` → `#151a25`. |
| Hairlines / washes | `white/[0.06–0.12]` | `white` is the *contrast* channel (white in dark, ink in light). |

Every Tailwind colour is a CSS variable defined for both themes (`tailwind.config.js`). Light mode mirrors each
chromatic scale around 500, so `text-emerald-300` is light-on-dark in dark mode and dark-on-light in light mode.
`brand`, `signal` and `paper` are **not** mirrored — use them for solid fills. Charts resolve tokens with
`useChartTheme()` / `useTokens()` (`src/lib/theme.tsx`) because SVG attributes can't read CSS variables.

## Typography
* **IBM Plex Sans:** engineered, industrial, shipbuilding-adjacent; readable at 13–14 px in dense UI.
* **IBM Plex Mono** with `tabular-nums`: IDs, latencies, counts, metric values, eyebrows.
* Scale: page title 22/600/-0.02em · card title 13.5/600 · body 14 · label 11 uppercase +0.06em · eyebrow 10.5 mono uppercase +0.14em · metric 26 mono.

## Spacing & shape
4 px base. Card padding 16–20 px, section gaps 20–28 px. Radius: controls 6 px, cards 10 px, overlays 12 px, pills 4 px.
Controls: 28 (sm) / 36 (md) / 44 (lg) px.

## Signature
1. The brand mark: hull line over a keel weight.
2. Signal orange appears **only** for live / needs-a-human states (live call waveform, approval badge, pending step ring).
3. Durable-workflow "logbook" rail: a vertical timeline of mono step names with check/pending nodes (sign-in preview).
4. Mono tabular numbers for every metric.
5. Chart-paper grid behind the sign-in story.

## Patterns
* **Shell:** 248 px sidebar on the canvas colour + hairline; frosted sticky top bar (breadcrumbs, ⌘K, live status, approvals, theme, account). Mobile: drawer.
* **Command palette (⌘K / Ctrl+K):** pages + actions, ↑↓/↵/esc, fuzzy scoring.
* **States:** every interactive element has hover, `:focus-visible` ring (brand), active scale .98, disabled .5.
  Loading = content-shaped skeletons (`PageLoader`, `.skeleton`). Empty states = icon tile + title + next step.
* **Dialogs:** `role="dialog"`, focus trap, Esc, focus return, scale-in 220 ms.
* **Motion:** 150 ms hovers, 200–220 ms enters, decelerate easing; `prefers-reduced-motion` respected.

## Decisions
* 2026-12-03: Light default per both design skills ("dark by default" is an anti-pattern for trust-first B2B). Glass is used only on the sticky header and overlays.
* 2026-12-03: Rejected generated defaults (Calistoga display serif, IBM Plex Mono for body text, landing-page layout) as wrong for a dense console.

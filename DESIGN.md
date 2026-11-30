# AgentForge — design system ("Forge Studio")

A workspace for building and running teams of AI agents. The page behaves like an
AI module: one command surface in the middle, a live picture of the team beside it,
and everything else one keystroke away (Ctrl/Cmd+K).

The idea: a **forge**. Cool blue-grey workshop surfaces, a single cobalt for action,
and **ember** reserved for one meaning only: *an agent is working right now*.
Anything glowing amber is live. That is the memorable thing; everything else is quiet.

Stack: vanilla JS + plain CSS (the project's own). No build step. All colours go
through the CSS variables below; **no raw hex outside `tokens.css`**.
Existing variable names are kept (`--paper`, `--surface`, `--sunk`, `--ink`, ...)
so every older stylesheet re-skins without edits.

## 1. Colour

### Light ("Workshop")
| Token | Hex | Role | Contrast |
|---|---|---|---|
| `--paper` | `#EEF1F6` | canvas behind panels | — |
| `--surface` | `#FFFFFF` | panels, cards, composer | — |
| `--sunk` | `#E4E8F0` | inset areas, hover fill, user bubbles | — |
| `--ink` | `#121826` | headings, primary text | 15.7 on paper |
| `--ink-soft` | `#3A4457` | body text | 8.7 |
| `--muted` | `#4B566A` | secondary text, labels | 6.6 |
| `--faint` | `#5B677B` | hints, timestamps (still readable) | 5.0 |
| `--rule` | `#DCE1EA` | hairlines | decorative |
| `--rule-strong` | `#C3CBD8` | dividers, card outlines | decorative |
| `--edge` | `#7F8AA0` | **control borders** (inputs, chips, ghost buttons, composer) | 3.5 on white, 3.1 on paper (WCAG 1.4.11 needs 3:1) |
| `--accent` | `#2B52E0` | actions, focus, active mode | 5.5 / white on it 6.2 |
| `--accent-soft` | `#E3E9FD` | accent washes (selected rows, chips) | — |
| `--ember` | `#9A5200` | working-now text | 5.2 |
| `--ember-fill` | `#F2A64B` | working-now glow, pulse ring | non-text |
| `--running` | `#1B7556` | success / healthy | 5.0 |
| `--pending` | `#9A5200` | waiting (same family as ember) | 5.2 |
| `--fault` | `#B93232` | errors, destructive | 5.2 |
| `--quiet` | `#5B677B` | idle dot | non-text |

### Dark ("Night shift")
`--paper #0B1018` · `--surface #121927` · `--sunk #0A0E15` · `--ink #E8ECF4` ·
`--ink-soft #C5CCDA` · `--muted #9AA6BA` · `--faint #8693A8` · `--rule #1F2838` ·
`--rule-strong #33405A` · `--edge #5B6A88` (3.2 on surface) · `--accent #8BA6FF` (button text on it `#0B1018`, 8.2) ·
`--accent-soft #1A2547` · `--ember #F2A64B` · `--ember-fill #F2A64B` ·
`--running #5FD0A1` · `--pending #F2A64B` · `--fault #FF8A85` · `--quiet #8693A8`.
All text tokens are ≥ 5.6:1 on all three dark surfaces.

Agent figures keep their per-agent hue (derived from the name) so people stay
recognisable; they sit on `--surface`.

## 2. Type

System stacks only (the app is offline-first and its CSP allows no web fonts).
- `--sans`: "Inter", "Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif
- `--display`: "Segoe UI Variable Display", "SF Pro Display", "Inter", system-ui, sans-serif
- `--serif`: "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif — **only** for what the
  team *says* (assistant messages, the architect's spoken line). Serif = a voice, sans = the tool.
- `--mono`: "Cascadia Mono", "SF Mono", Consolas, ui-monospace — ids, tools, numbers in tables.

Six sizes, each at least 1.14× the one below so they read as different levels:

| Token | px / line | Weight | Used for |
|---|---|---|---|
| `--t-xs` | 12 / 16 | 500 | tags, timestamps, key hints |
| `--t-sm` | 14 / 20 | 450 | UI text, buttons, tables, labels |
| `--t-md` | 16 / 26 | 400 | reading text (team replies, serif) |
| `--t-lg` | 20 / 28 | 600 | panel titles, drawer title |
| `--t-xl` | 28 / 36 | 650, tracking −0.02em | page / hero titles |
| `--t-2xl` | 40 / 44 | 700, tracking −0.03em | KPI numbers, hero number |

Line length for reading text: `--measure: 64ch` (serif may run to 68ch).
No all-caps labels; no tracked-out eyebrows. Section labels are sentence case, `--t-xs`, `--muted`.

## 3. Space, radius, depth

Space (4px base, 8px rhythm): `--s1 4` · `--s2 8` · `--s3 12` · `--s4 16` · `--s5 24` · `--s6 32` · `--s7 48`.
(Old 18/26/36 broke the base and are replaced.)

Radius: `--r-sm 8` controls, chips · `--r-md 12` cards, inputs · `--r-lg 16` panels, palette, composer · `--r-pill 999`.

Depth (three levels, no more):
- `--shadow-1`: `0 1px 2px` ink 6% — resting cards
- `--shadow-2`: `0 4px 16px` ink 8% + `0 1px 2px` ink 6% — hover, popovers
- `--shadow-3`: `0 16px 48px` ink 18% — command palette, drawer
- `--glow-ember`: `0 0 0 3px` ember 25% — only on a working agent / live bar
- focus ring: `2px solid var(--accent)`, offset 2px (never removed)

## 4. Layout

Desktop (≥ 1024):
```
┌────┬──────────────────────────────┬───────────────────────┐
│rail│ top bar: page title · status │ ⌘K  theme  account    │
│ 64 ├──────────────────────────────┼───────────────────────┤
│ /  │  CONVERSATION (command       │  INSPECTOR            │
│208 │  surface, composer docked)   │  crew graph + trace   │
│    │                              │  (resizable divider)  │
└────┴──────────────────────────────┴───────────────────────┘
```
- **Rail** 64px, expands to 208px on hover/focus or when pinned. Holds mode nav
  (Build, Run, Dashboard, Admin) with icons, a sliding active indicator, and the
  account button at the bottom. Mode switching moved here from the header.
- **Top bar** 56px: current page title (left), runtime/manager status pills, ⌘K button.
- **Dashboard** keeps the two panes: a KPI strip and the run table on the left, the opened run's trace in the inspector. **Admin** uses the same left pane.
- Content is left-aligned. Cards in a 12-col feel via CSS grid, gap `--s4`.

Tablet (640–1023): rail stays 64px collapsed; inspector becomes a pane toggled by a
Chat | Trace switch above the content.

Phone (< 640): rail becomes a **bottom tab bar** (56px + safe-area), one pane at a time
with the Chat | Trace switch; composer docks above the bar; no horizontal scroll at 320px.

## 5. Components

- **Button primary**: `--accent` fill, white text, `--r-md`, 40px tall, `--t-sm` 550.
  Hover: lift 1px + `--shadow-2`. Pressed: scale .98. Disabled: 45% opacity.
- **Button ghost**: transparent, 1px `--edge`, hover border `--ink`.
- **Button danger**: ghost with `--fault` text/border.
- **Input / textarea / select**: `--surface` fill, 1px `--edge`, `--r-md`, focus = accent border + 3px `--accent-soft` halo.
- **Composer**: floating card (`--r-lg`, `--shadow-2`) docked at the bottom of the conversation; tool buttons are 32px icon buttons inside it; Send is primary.
- **Chip** (starter prompts, filters): `--r-md` (text may wrap to two lines), 1px `--rule-strong`, `--t-sm`, min 36px (44px on phone); border `--edge`; hover fills `--accent-soft`.
- **Message**: team = serif `--t-md` on no background, with a small agent figure; user = `--sunk` bubble, sans `--t-sm`.
- **Agent node** (crew strip): figure + name on a `--surface` card `--r-md`; states: idle (no ring), active/working (ember ring + slow pulse), done (moss dot), failed (fault dot). Connecting line from supervisor draws in `--rule-strong`; animates a travelling dot when a delegation happens.
- **Team map** (inspector, List | Map switch): the team as a graph. Cards use the agent-node look plus
  role, model chip (`--mono`), tool count and the agent's last words (`--serif`, one line); the
  department is a 3px left border in the agent-figure hue family. Arrows are `--rule-strong`; an arrow
  into a working agent turns ember and flows, into a finished one `--running`, into a failed one
  `--fault` dashed. A delegation sends one ember dot along its arrow (700ms, `--ease-out`). A tree is drawn
  when it fits the pane, otherwise an indented list; Expand opens it over the page.
- **Trace event**: left 2px rule coloured by kind, kind in `--t-xs` `--muted`, text `--t-sm`.
- **KPI card**: `--surface`, `--r-md`, `--shadow-1`; label `--t-xs`, number `--t-2xl`, delta/hint `--t-xs`.
- **Table**: 48px rows, hairline separators, row hover `--accent-soft`, status as pill.
- **Status pill**: dot + word; colours from semantic tokens.
- **Drawer** (team settings): right sheet, `--shadow-3`, slides in; tabs are pills.
- **Command palette**: centred 560px, `--r-lg`, `--shadow-3`, backdrop `ink 40%`; list rows 40px; the active row has `--accent-soft` fill; key hints in `--t-xs` mono.
- **Toast / note**: `--sunk` fill, `--t-sm`, auto-fades.

## 6. Motion (Emil Kowalski rules: fast, purposeful, ease-out, respond to the user)

- Easing: `--ease-out: cubic-bezier(0.22, 1, 0.36, 1)`; `--ease-io: cubic-bezier(0.65, 0, 0.35, 1)`.
- Durations: `--d-fast 120ms` (hover, press) · `--d-base 200ms` (open/close, indicator slide) · `--d-slow 320ms` (palette, drawer) · `--d-char 480ms` (a character's gesture).
- Character easing: `--ease-spring: cubic-bezier(.34,1.56,.64,1)` (small overshoot; gestures only, never layout).
- All transitions name their properties (`transform`, `opacity`, `background-color`, `border-color`, `box-shadow`) — never `all`.
- **One orchestrated moment**: on first paint of a mode, the panels fade/settle in together (opacity + 6px rise, 240ms). Nothing else animates on load.
- Interaction-driven motion only: rail indicator slides to the chosen mode; palette scales .98→1; buttons press; drawer slides; new messages rise 6px once.
- **Live motion** (the one non-user-triggered thing): a working agent pulses its ember ring (2s, ease-in-out, infinite) — informational, stops when work stops.
- `prefers-reduced-motion: reduce` → no transforms, no pulse (ring stays solid), transitions ≤ 1ms.
- Never animate layout properties on scroll containers; transform and opacity only.

## 7. Interaction model (what makes it feel like an AI module)

1. **Command palette** — Ctrl/Cmd+K: switch mode, open any settings pane, switch team, toggle theme, run a starter.
2. **Starter prompts** — empty conversation shows 4 clickable chips that fill the composer.
3. **Shortcuts** — `/` focuses the composer; `g` then `b/r/d` jumps to Build/Run/Dashboard; `Esc` closes palette/drawer.
4. **Live crew** — agent nodes light up while working; the top bar shows a live indicator with elapsed time during a run.
5. **KPI strip** on the Dashboard: runs, success rate, average time, tokens (computed from the same run list).
6. **Accessible by default** — visible focus, 4.5:1 text, 44px touch targets on phone, labelled icons, reduced-motion.

## 8. Characters (2D and 3D are the same robots)

One cast, two renderings. A character is identified by its **name hash**: hue (from `FIG_HUES`),
visor width, antenna yes/no, shoulder width. The lead has a muted body, square head and a chest plate; helpers are
saturated, round-headed. The 3D office and the 2D SVG figure must show the same hue, visor, antenna and lead/helper look.

States (one vocabulary, both renderings):
| State | Meaning | Body | Visor |
|---|---|---|---|
| idle | nothing to do | slow breathe (4.5s) | steady |
| working | running now (ember) | lean in, arms type | ember glow, scan |
| thinking | planning | head tilts | slow pulse |
| talking | speaking | small nod | blinks 2 steps |
| done | finished | one hop (`--d-char`) | steady |
| failed | errored | one shake, slump | `--fault` |
| off | switched off | no motion, 55% | dim |

Interaction (the user's actions, never autonomous wandering):
- **Look**: the head turns toward the pointer, max 12° 2D / 25° 3D, eased; stops when the pointer leaves.
- **Hover**: wave one arm once (`--d-char`, `--ease-spring`).
- **Click / Enter**: hop once, then open that agent (same action as the list/map card).
- **Focus (3D)**: the camera glides to the agent, an info chip shows name, role, state, and "See steps".
- Idle fidget (a blink / antenna tick) at most once per 8 s per character — the only autonomous motion besides ember.
- `prefers-reduced-motion`: no look, wave, hop, bob or camera glide; states are shown by colour and label only.
- Ember on a character means working-now and nothing else.

## 9. Do / don't
- Do keep ember exclusive to "working now".
- Do use serif only for what the team says.
- Don't add numbered markers, all-caps eyebrows, gradient washes, or identical card grids for their own sake.
- Don't introduce a value that is not in this file; add it here first.

## 10. Connection status, press and swipe
- A connector shows a link (`.cn-link`) and a chip (`.cn-status`) with the words Connected, Connecting or Not connected, using `--running`, `--pending`, `--fault`. Color is never the only signal.
- The Connectors button carries a dot with the worst state of its connectors.
- Press: scale .97 over `--d-fast`, plus a ripple from the pointer (520ms).
- Narrow screens: swiping left or right changes between Chat and Team; the new pane slides in 24px over `--d-slow`.
- The ask bar (`form.composer`) is always visible at the bottom of Build and Run.
- All of this is off under `prefers-reduced-motion: reduce`.

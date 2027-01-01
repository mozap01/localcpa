# LocalCPA Design System (`DESIGN.md`)

> **Aesthetic Direction:** Editorial Ledger — calm, tactile financial craft modeled on printed CPA workpapers, rag-paper ledgers, and precision banking instruments. Zero AI slop, zero marketing flash, zero competing callouts.

---

## 1. Editorial Ledger Identity & Color Tokens

LocalCPA supports two first-class themes synchronized across both `html[data-theme="light" | "dark"]` and `body.theme-dark` (matching `packaging/desktop_launcher.py`'s native `#141615` window backdrop with zero white flash on startup).

### Light Mode — Warm Paper & Ink (`data-theme="light"`)

| Role | Token | Value | Contrast / Usage |
|---|---|---|---|
| Canvas (Rag Paper) | `--bg` | `#faf9f5` | Page backdrop |
| Elevated Ledger Sheet | `--card` | `#ffffff` | Primary cards, modals, tables |
| Recessed Surface | `--surface` | `#f2f0e8` | Table headers, secondary panels, batch bars |
| Surface Hover | `--surface-hover` | `#eae7dc` | Interactive row / control hover |
| Primary Ink | `--ink` | `#1c1b18` | `17.2:1` on card, `16.4:1` on canvas |
| Secondary Ink | `--ink-secondary` | `#4a4842` | Body notes, descriptions, form labels |
| Muted Ink | `--muted` | `#5e5b52` | `6.4:1` on canvas — metadata, timestamps |
| Hairline Border | `--border` | `#e4e0d5` | `1px` crisp structural separators |
| Strong Border | `--border-strong` | `#ccc6b7` | Inputs, buttons, accounting double-rules |
| Primary Positive / CTA | `--accent` | `#1d6f4b` | `6.1:1` with `#ffffff` text — **sole solid primary fill** |
| Primary Hover | `--accent-hover` | `#16573b` | Pressed/hover primary CTA |
| Positive Ink on Soft | `--accent-ink` | `#185d3f` | `7.1:1` on `#edf6f1` |
| Positive Tint / Border | `--accent-soft` / `--accent-border` | `#edf6f1` / `#bddbc9` | Active tabs, outlined-emerald Approve buttons |
| CPA Judgment Amber | `--warn-dot` / `--warn` | `#b46b1a` / `#945611` | `5.4:1` on `#fcf6eb` — needs review, missing W-9, variances |
| Amber Tint / Border | `--warn-bg` / `--warn-border` | `#fcf6eb` / `#e8cfa0` | Calm advisory prompts & context notices |
| Error / Destructive | `--err` / `--err-bg` | `#9b2226` / `#fdf2f2` | Validation errors, destructive confirmation only |

### Dark Mode — Calm Charcoal-Slate (`data-theme="dark"`)

| Role | Token | Value | Contrast / Usage |
|---|---|---|---|
| Canvas (Charcoal) | `--bg` | `#141615` | Native window & page backdrop |
| Elevated Card | `--card` | `#1c1f1d` | Ledger panels, modals, right-pane canvas |
| Recessed Surface | `--surface` | `#232725` | Table headers, batch bar, secondary sections |
| Surface Hover | `--surface-hover` | `#2b302d` | Interactive hover states |
| Primary Ink | `--ink` | `#eceae2` | `13.8:1` on card, `15.1:1` on canvas |
| Secondary Ink | `--ink-secondary` | `#c4c1b7` | Descriptions, labels, secondary prose |
| Muted Ink | `--muted` | `#9c9b92` | `5.9:1` on card — metadata, helper text |
| Hairline Border | `--border` | `#2e3330` | `1px` crisp structural separators |
| Strong Border | `--border-strong` | `#414844` | Inputs, buttons, accounting double-rules |
| Primary Positive Fill | `--accent` | `#1e7a50` | `5.3:1` with `#ffffff` text — WCAG AA+ solid CTA |
| Emerald Bright Accent | `--accent-bright` | `#2f9a69` | Focus rings, checkmarks, active borders |
| Positive Ink on Dark | `--accent-ink` | `#6ed4a2` | `9.2:1` on `#1c1f1d` |
| Positive Tint / Border | `--accent-soft` / `--accent-border` | `rgba(47, 154, 105, 0.14)` / `rgba(110, 212, 162, 0.30)` | Active tabs, outlined-emerald Approve buttons |
| CPA Judgment Amber | `--warn-dot` / `--warn` | `#d9973b` / `#e8b054` | `8.5:1` on `#1c1f1d` — items needing CPA judgment |
| Amber Tint / Border | `--warn-bg` / `--warn-border` | `rgba(217, 151, 59, 0.12)` / `rgba(217, 151, 59, 0.30)` | Calm advisory prompts & context notices |

---

## 2. Strict Anti-AI-Slop Rules

1. **Zero thick colored left/side stripes (`border-left >= 2px`) on rounded containers.** Curved border radii + thick left stripes create ugly crescent slivers. Use uniform `1px` borders, subtle surface tints, typography, or compact status pills instead.
2. **Zero pulsing or glowing cards, banners, or action buttons.** Never animate cards (`step0CardGlow`), never wash the header in neon radial gradients (`topbarAmbientPulse`), and never pulse CTA buttons.
   - **Sole Permitted Breathing Motion:** The top-bar `#pill-ai-status` (`● Local AI: Online` / `Checking…`) status pill uses a subtle, calm breathing status dot and quiet aura (`prefers-reduced-motion` respected). Workflow guidance comes from layout hierarchy, numbered progression, and subtraction.
3. **Zero neon gradients, glassmorphism, nested card-in-card border clutter, or duplicate badges.** Never repeat the same count or warning in two adjacent banners (e.g., `#ag-context-nudge` stays hidden whenever `#agent-client-setup-card` is visible).
4. **Zero external assets or inline CSP violations.** Strict CSP: zero `http://`/`https://` in CSS, zero inline `style=`, zero `on*=`, zero inline `<script>` tags, zero Unicode regional-indicator flag emojis.

---

## 3. One Clear Primary CTA Per Workflow Stage

Never render 3–6 competing solid green buttons on screen simultaneously.

- **Solid Emerald (`.btn-pop` / `.btn-primary`):** Reserved strictly for the **single primary next step** in the active stage:
  - Cold start (0 clients): `Load Sample Client (Apex Plumbing Demo)`
  - Empty workspace (0 statements): `Choose Files` inside the expanded drop chute
  - Decisions stage:
    - When batch checkboxes are selected (`selCount > 0`): `Approve Selected (N)` is solid emerald; `Post Ready` steps down to secondary.
    - When ready transactions await posting (`ready > 0`, `selCount === 0`): `Post Ready (N txns)` is solid emerald.
    - When `ready === 0 && selCount === 0`: the first decision card's recommended action may stand out gently via outlined-emerald, with zero rows of competing green blocks.
  - Modal footers: only the primary confirmation button (`Create Workspace`, `Save Preferences`, `Enable Private Offline AI`) gets solid emerald fill.
- **Outlined Emerald (`.btn-pop-emerald`):** Used for card-level `Approve` / `Recommended` actions and secondary positive triggers (e.g. `Ask`, `Build Year-End Binder` while reviews remain open). Soft emerald tint + emerald text at rest; fills solid emerald on hover/focus.
- **Neutral Secondary (`.btn-pop-sec` / `.btn-sec`):** Used for `Owner Draw`, `Transfer`, `Ask Client`, `Compact`, `Full Screen`, `Refresh`, `Hide`, and utility controls.

---

## 4. Boomer-Proof Readability & macOS `WKWebView` Laws

1. **Crisp `16px` (`1rem`) Base & Root-Only Scaling:** Base `html` font-size is `16px`; body copy is `1rem` (`16px`) or `0.9375rem` (`15px`) for dense data controls with comfortable `1.5` line-height. Readability scaling (`Normal`, `Large +10%`, `Extra Large +20%`) scales `html` root `font-size` (`16px` → `17.5px` → `19px`) via `rem` units — **never** CSS `zoom` (which breaks macOS `WKWebView` scrollbars and hit targets).
2. **Tabular Numerals Everywhere:** `font-variant-numeric: tabular-nums` is enforced globally on `body`, all `<table>` cells, `.decision-amt`, `.decision-compact-amt`, `.kpi-val`, `.paper-pill`, and `.agent-step-sub` so dollar columns align vertically like a printed ledger.
3. **Generous Click & Touch Targets:** Primary interactive buttons, inputs, and selects target `>= 38px` comfortable height (`min-height: 36px–38px` in compact toolbars, `>= 38px` on form controls and primary CTAs).
4. **Plain-English Labels:** Never hide core actions behind mysterious icon-only chrome; keep `Settings`, `How to Use`, `Setup & Connections`, `Full Screen`, `Compact`, `Approve`, `Owner Draw`, `Transfer`, and `Ask Client` unmistakably legible.
5. **Mobile & Zero-Clip Invariants (`web-mobile-qa`):**
   - All `<input>`, `<select>`, `<textarea>` resolve to `>= 16px` (`max(16px, 1rem)`) at `<= 768px` to prevent iOS Safari / X in-app browser focus auto-zoom.
   - `0px` horizontal overflow (`scrollWidth <= clientWidth`) verified across `390×720`, `390×844`, `1280×800`, and `1440×900` in both Light and Dark themes.

---

## 5. Above-the-Fold Discipline & Progressive Disclosure

When a client workspace has statements loaded at `1440×900` or `1280×800`, **Decisions Needing Your Call** (left) and **Live Financial & Tax Reports** (right) must sit immediately visible above the fold:

1. **Tight Top Header (`46px`):** Single-row editorial header with brand, client switcher, `+ New Client`, `100% Offline`, breathing `Local AI` status pill, `How to Use`, `Setup & Connections`, `Settings`, theme toggle, and `⋯` overflow menu.
2. **Single-Row 4-Step Progress Bar:** Crisp horizontal 4-column strip (`1. Statements & Docs` → `2. CPA Decisions` → `3. Reconcile & Lock` → `4. Year-End Binder`) with uniform `1px` border state tints and zero multi-line bloat.
3. **Auto-Compact Upload Chute:** At `0` statements, render a bold, unmistakable full-width drop zone with the IRC § 7216 trust badge and clear file-by-file checkmark feedback. Once `>= 1` statement is loaded, auto-collapse to a sleek **single-row bar** (`"Drop more bank PDFs/CSVs or click to add"` + tie-out badge + `Choose Files` + `Expand`) occupying `< 48px` vertically.
4. **Compact Write-Up Brief & Step 0 Context:**
   - `#agent-brief-card` stays hidden at `0` statements and renders as a slim single-row bar until generated (collapsible anytime).
   - `#agent-client-setup-card` (Step 0) uses calm warm-amber editorial styling (zero green glow/pulse) and collapses cleanly once saved without duplicating `#ag-context-nudge`.
5. **Breathable `+ New Client` Modal:** Surfaces the 3 essential fields (`Business or Client Name`, `Tax Year` + `Entity Type`, and the offline context prompt box) cleanly above the fold on `1280×800`, tucking secondary defaults (`Account Reality`, `Industry`, `Owner Filing Status`, `EIN Last 4`, `Folder ID`) into a clean `<details class="more-fields">` disclosure while preserving every DOM ID.

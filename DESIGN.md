---
name: OmniAI Hub Design System
description: Light-first Liquid Glass design system with 3 curated optical variants (Alabaster Optics, Smoked Quartz & Amber, Aurora Glaze), each calibrated for Light and Dark modes under WCAG 2.2 AA and Zero Telemetry invariants.
colors:
  alabaster-light-canvas: "#F7F4EE"
  alabaster-light-surface: "#FFFFFF"
  alabaster-light-accent: "#1F1E1D"
  alabaster-dark-canvas: "#11100F"
  alabaster-dark-surface: "#1A1917"
  alabaster-dark-accent: "#E0D6C9"
  smoked-light-canvas: "#EAE3DB"
  smoked-light-sidebar: "#221F1D"
  smoked-light-accent: "#C27838"
  smoked-dark-canvas: "#12100E"
  smoked-dark-surface: "#1C1916"
  smoked-dark-accent: "#D98A42"
  aurora-light-canvas: "#EDF3F6"
  aurora-light-surface: "#FFFFFF"
  aurora-light-accent: "#1E4D45"
  aurora-dark-canvas: "#0C1217"
  aurora-dark-surface: "#141C24"
  aurora-dark-accent: "#4EA8A0"
typography:
  headline:
    fontFamily: '"Segoe UI Variable Text", "Inter", "Segoe UI", system-ui, sans-serif'
    fontSize: "1.125rem"
    fontWeight: 600
    lineHeight: 1.35
    letterSpacing: "-0.02em"
  title:
    fontFamily: '"Segoe UI Variable Text", "Inter", "Segoe UI", system-ui, sans-serif'
    fontSize: "0.9375rem"
    fontWeight: 600
    lineHeight: 1.4
  body:
    fontFamily: '"Segoe UI Variable Text", "Inter", "Segoe UI", system-ui, sans-serif'
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.55
  label:
    fontFamily: '"Segoe UI Variable Text", "Inter", "Segoe UI", system-ui, sans-serif'
    fontSize: "0.75rem"
    fontWeight: 500
    lineHeight: 1.35
  mono:
    fontFamily: '"JetBrains Mono", "Cascadia Mono", "Consolas", monospace'
    fontSize: "0.8125rem"
    fontWeight: 400
    lineHeight: 1.5
rounded:
  sm: "6px"
  md: "10px"
  lg: "12px"
  island: "16px"
  pill: "9999px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "24px"
components:
  glass-island:
    backgroundColor: "var(--glass-bg)"
    textColor: "var(--text-primary)"
    rounded: "{rounded.island}"
    padding: "12px 16px"
  button-primary:
    backgroundColor: "rgb(var(--accent))"
    textColor: "rgb(var(--accent-fg))"
    rounded: "{rounded.md}"
    padding: "7px 14px"
  button-primary-hover:
    backgroundColor: "rgb(var(--accent-hover))"
    textColor: "rgb(var(--accent-fg))"
  button-ghost:
    backgroundColor: "transparent"
    textColor: "rgb(var(--text-secondary))"
    rounded: "{rounded.md}"
    padding: "6px 10px"
  nav-item-active:
    backgroundColor: "var(--nav-active-bg)"
    textColor: "var(--nav-active-text)"
    rounded: "{rounded.lg}"
    padding: "8px 12px"
---

# Design System: OmniAI Hub

## Overview

**Creative North Star: "Smoked Quartz & Amber — Precision Optical Glass"**

OmniAI Hub is a local-first Windows 11 AI workstation (`Chat`, `Memory & Skills`, `Orchestrator`, `Pipelines`, `Analytics & Audit`). Its visual standard focuses first on perfecting one flagship reference: **Smoked Quartz & Amber (Light)** — an architectural contrast between a sunlit matte stone canvas (`#EDE6DD` with subtle `0.025` inline-SVG noise grain and warm copper-amber caustics), milky translucent reading cards, and thick smoked dark-quartz floating control islands (`Sidebar`, `Composer Dock`).

*(Other theme presets — `Alabaster Optics`, `Aurora Glaze`, and Dark modes — are documented as target variants and temporarily frozen in UI until the flagship passes visual sign-off across all 5 views.)*

**Key Characteristics:**
- **Material contrast:** thick smoked dark-quartz glass (`blur(32px) saturate(180%)`) with warm copper-amber specular rim (`rgba(255, 214, 170, 0.38)`) for navigation & input dock, paired with milky optical cards (`rgba(255, 255, 255, 0.78)` → `0.52`) over a warm stone studio canvas.
- **Two-capsule TopBar:** split left (model + `Eco | Balanced | Flagship | Local`) and right (active project + status dot + Settings) glass capsules separated by open canvas space.
- **Zero Telemetry:** zero external font CDN calls or remote assets; all gradients, inline SVG grain, scrollbars, selection highlights, and syntax tokens are local CSS.
- **High-contrast reading planes:** all text and action pills meet **WCAG 2.2 AA (≥ 4.5:1)**, including `#9A4D16` warm copper action pills on light glass cards and `#1A1410` dark espresso ink on amber send buttons.

---

## Colors

Each visual variant pairs a calm ambient canvas (subtle multi-stop CSS `radial-gradient`) with optical glass chrome, solid or near-opaque reading surfaces, and semantic status tokens meeting **WCAG 2.2 AA (≥ 4.5:1)**.

### 1. Alabaster Optics (`alabaster` — Default)
Warm pearl-alabaster editorial minimalism with deep obsidian accents.

* **Light Mode:**
  * **Canvas:** `#F7F4EE` with soft champagne sunlight mesh (`rgba(235, 206, 174, 0.46)` + milky glow `rgba(255, 255, 255, 0.86)`)
  * **Glass Islands (Sidebar / TopBar / Composer Dock):** translucent gradient `rgba(255, 255, 255, 0.72)` → `0.44` with `blur(28px) saturate(180%)` + specular edge `rgba(255, 255, 255, 0.92)`
  * **Reading Surface / Subtle:** `#FFFFFF` / `#F0EBE3`
  * **Text Primary / Secondary / Muted:** `#1C1917` / `#524D48` / `#66605A`
  * **Primary Accent (Obsidian):** `#1F1E1D` (hover `#0F0E0E`, foreground `#FAF8F5`, tint `#EEE9E1`)
* **Dark Mode:**
  * **Canvas:** `#11100F` with warm bronze smoke glow (`rgba(168, 138, 108, 0.16)`)
  * **Glass Islands:** `rgba(36, 33, 30, 0.72)` → `0.56` + specular edge `rgba(255, 246, 234, 0.14)`
  * **Reading Surface / Subtle:** `#1A1917` / `#23211E`
  * **Text Primary / Secondary / Muted:** `#F2EFEA` / `#BFB8AF` / `#9B948B`
  * **Primary Accent (Platinum Champagne):** `#E0D6C9` (hover `#D2C5B4`, foreground `#171513`, tint `#2E2A26`)

### 2. Smoked Quartz & Amber (`smoked`)
Architectural contrast of materials: airy stone-cream reading plane paired with smoked dark-quartz floating `Sidebar` and composer dock accented in warm copper-amber.

* **Light Mode:**
  * **Canvas:** `#EAE3DB` with warm copper-amber caustic refraction (`rgba(217, 152, 92, 0.32)` + sunlit stone `rgba(255, 250, 242, 0.78)`)
  * **Floating Sidebar & Composer Dock (Material Contrast):** `linear-gradient(160deg, rgba(44,39,36,0.78) 0%, rgba(26,23,21,0.86) 100%)` with `blur(32px) saturate(175%)`, warm copper specular rim `rgba(240, 184, 126, 0.38)`, text `#F5EFE8`, muted `#C2B9AF`
  * **TopBar / Light Glass Popovers:** `rgba(255, 252, 248, 0.74)` → `0.52`
  * **Reading Surface / Subtle:** `#FFFFFF` / `#E8DFD5`
  * **Text Primary / Secondary / Muted:** `#1F1B18` / `#584F47` / `#685F57`
  * **Primary Accent (Copper Amber):** `#C27838` (hover `#AD662A`, foreground `#1A1410` for 5.24:1 AA contrast, text-on-white `#9A541C` for 5.74:1 AA contrast, text-on-dark-sidebar `#E7A05C`)
* **Dark Mode:**
  * **Canvas:** `#12100E` with subtle amber refraction (`rgba(194, 120, 56, 0.17)`)
  * **Smoked Glass Islands & Sidebar:** `rgba(38, 33, 30, 0.78)` → `0.72` with amber rim `rgba(240, 184, 126, 0.28)`
  * **Reading Surface / Subtle:** `#1C1916` / `#26221E`
  * **Text Primary / Secondary / Muted:** `#F3EDE6` / `#C2B9B0` / `#A49B92`
  * **Primary Accent:** `#D98A42` (hover `#E59B56`, foreground `#1A1410`)

### 3. Aurora Glaze (`aurora`)
Cool mineral-opal canvas with icy translucent glass and restrained northern eucalyptus/slate accents.

* **Light Mode:**
  * **Canvas:** `#EDF3F6` with silver-eucalyptus & azure prism refraction (`rgba(154, 212, 202, 0.40)` + `rgba(173, 210, 238, 0.36)`)
  * **Glass Islands:** `rgba(255, 255, 255, 0.66)` → `0.38` + crisp white top/left specular rim `rgba(255, 255, 255, 0.95)`
  * **Reading Surface / Subtle:** `#FFFFFF` / `#E6EEF3`
  * **Text Primary / Secondary / Muted:** `#16202A` / `#475664` / `#586877`
  * **Primary Accent (Northern Eucalyptus):** `#1E4D45` (hover `#163B35`, foreground `#FFFFFF`, tint `#E2F0EE`, secondary slate `#2B5B6C`)
* **Dark Mode:**
  * **Canvas:** `#0C1217` with muted polar sheen (`rgba(72, 148, 152, 0.17)` + `rgba(90, 128, 178, 0.13)`) — strictly non-neon
  * **Glass Islands:** `rgba(26, 36, 46, 0.74)` → `0.62` + opal rim `rgba(210, 232, 240, 0.15)`
  * **Reading Surface / Subtle:** `#141C24` / `#1C2630`
  * **Text Primary / Secondary / Muted:** `#E8EFF5` / `#A8B7C5` / `#8B9AA8`
  * **Primary Accent (Muted Seafoam-Slate):** `#4EA8A0` (hover `#5BB8B0`, foreground `#091314`, text-on-glass `#8CCAC4`)

### Semantic Status Tokens (All Variants)
- **Success (`--status-ok`):** Light `#15803D` (`tint rgba(21,128,61,0.10)`) · Dark `#4ADE80` (`tint rgba(74,222,128,0.14)`)
- **Warning (`--status-warn`):** Light `#B45309` (`tint rgba(180,83,9,0.10)`) · Dark `#FBBF24` (`tint rgba(251,191,36,0.14)`)
- **Error (`--status-err`):** Light `#B91C1C` (`tint rgba(185,28,28,0.10)`) · Dark `#F87171` (`tint rgba(248,113,113,0.14)`)
- **Info (`--status-info`):** Light `#1D4ED8` / `#0369A1` · Dark `#7DD3FC`

### Named Rules
**The Reading-Plane Purity Rule.** Optical glass blur applies only to floating navigation, controls, docks, and overlays (`Sidebar`, `TopBar`, `SettingsModal`, composer dock, popovers). Primary reading surfaces (chat bubbles, tables, code blocks, DAG nodes, `SKILL.md`) stay clean and opaque (`≥ 92%` opacity) with zero background text bleed.

**The Material Contrast Rule.** `Smoked Quartz & Amber` maintains separate `--sidebar-*` and `--dock-*` token families so the dark smoked sidebar in Light mode preserves ≥ 9:1 text contrast without conditional TSX hacks.

---

## Typography

**Primary UI & Prose Stack:** `"Segoe UI Variable Text", "Inter", "Segoe UI", system-ui, -apple-system, sans-serif`  
**Monospace / Code / Data Stack:** `"JetBrains Mono", "Cascadia Mono", "Cascadia Code", "Consolas", monospace`

**Character:** Single crisp geometric-humanist sans family for Russian and English UI copy paired with a native Windows 11 / developer monospace stack for code, logs, hashes, and numeric columns. Zero external CDN font requests.

### Hierarchy
- **Screen Heading** (`600`, `18px` / `1.125rem`, `line-height: 1.35`, `letter-spacing: -0.02em`): View headers in Memory, Orchestrator, Analytics, and modal titles.
- **Section Title** (`600`, `14px`–`15px`, `line-height: 1.4`): Panel headers, card titles, active workspace headings.
- **Body / Prose** (`400`, `14px` / `0.875rem`, `line-height: 1.55`, max measure `68ch`): Chat responses, Obsidian note reader, descriptions.
- **Control / Label** (`500`, `12px`–`13px`, `line-height: 1.35`): Navigation items, form labels, buttons, table headers.
- **Micro Metadata** (`500`, `11px`, `line-height: 1.3`, tabular): Compact timestamps, token counts, secondary metrics (never below `11px` for readable info).

### Named Rules
**The Tabular Figures Rule.** All prices (`$0.0042`, `0.39 ₽`), latencies (`ms`), token counters, countdown timers, and percentages use `font-variant-numeric: tabular-nums`.

---

## Layout

The root viewport (`h-full overflow-hidden`) renders as a spatial **Floating Islands Shell** over the multi-stop `.app-ambient-canvas`:
- Outer frame padding: `16px` (`p-4`) with `16px` (`gap-4`) spacing between islands.
- **Left Island (`Sidebar`):** fixed `256px` (`w-64`), full height minus outer padding, `rounded-[24px]`, divided into:
  1. Brand header (`OmniAI Hub` + subtle glass `+ Чат` pill)
  2. Single vertical navigation list (5 screens: `Чат`, `Память и скиллы`, `Оркестратор`, `Пайплайны`, `Аналитика и аудит`) using `.glass-nav-pill` for active state
  3. Scrollable conversations list (`flex-1`)
  4. Compact 2-line **Gateway & Spend** footer strip with click-to-open `.glass-island-strong` popover
- **Right Column (`flex-1 min-w-0 flex flex-col gap-3.5`):**
  1. **Top Row (`TopBar`):** transparent container (`h-12`) holding **two separate floating `rounded-full` glass capsules** with open space between them — Left capsule (model selector + `Eco | Balanced | Flagship | Local` segmented control) and Right capsule (active project, compact status dot, conditional HITL alert, Settings trigger). Zero duplicate route tabs.
  2. **Open Workspace (`ChatView`):** transparent container (`bg-transparent`) directly over `.app-ambient-canvas` so starter `.glass-card`s (`rounded-[22px]`), message cards, and the floating smoked-quartz `.glass-dock` composer (`max-w-3xl rounded-[26px]`) float naturally in space. Secondary multi-pane views (`Memory`, `Orchestrator`, `Pipelines`, `Analytics`) render inside a clean `rounded-[24px]` surface.

---

## Elevation & Depth

1. **Ambient Canvas (`z-0`):** Multi-stop CSS `radial-gradient` light mesh (4–5 layered light spots) creating genuine light refraction beneath translucent glass.
2. **Reading & Work Surfaces (`z-10`):** High-contrast message cards (`var(--message-card-bg)` ≥ 91% opacity) and `.glass-card` starter cards (`blur(22px) saturate(165%)`, `rounded-[20px]`).
3. **Floating Optical Glass Islands (`z-20`):** `backdrop-filter: blur(28px)–blur(32px) saturate(175%–180%)`, translucent gradient surface, `1px solid var(--glass-border)`, multi-layer specular edge + ambient drop shadow:
   - `box-shadow: var(--glass-specular), var(--glass-shadow)` (top & left inset specular rim + soft bottom inner bounce + two-layer floating shadow).
4. **Modals & Popovers (`z-30`–`z-50`):** Stronger frosted glass (`--glass-bg-strong`, `blur(32px)`) over a soft dimmed backdrop.

### Named Rules
**The Flat-Reading Rule.** Never nest bordered cards inside bordered cards inside reading planes. Use tonal background differences (`--bg-elevated` inside `--bg-panel`) or `1px` dividers between list rows.

---

## Shapes

- **Floating Sidebar & Composer Dock:** `24px` (`rounded-[24px]`)
- **Starter Cards & Chat Bubbles:** `20px` (`rounded-[20px]`)
- **Glass Cards & Modals:** `16px` (`rounded-2xl`)
- **TopBar, Buttons, Nav Capsules, Chips:** `12px` (`rounded-xl`) or full capsule (`rounded-full`)

---

## Components

### Glass Islands (`Sidebar`, `TopBar`, `Composer Dock`, `SettingsModal`)
- **Surface:** `var(--glass-bg)` / `var(--sidebar-bg)` / `var(--dock-bg)` with `backdrop-filter: blur(28px)–blur(32px) saturate(175%–180%)`.
- **Fallback:** `@supports not (backdrop-filter: blur(1px))` uses opaque `--bg-panel` / solid smoked quartz fallback.

### Navigation (`Sidebar`)
- Single vertical stack of 5 routes with `16px` Lucide icons (`strokeWidth={1.75}`), crisp label, and raised glass capsule (`.glass-nav-pill`) with subtle accent dot — never solid dark/orange/neon rectangles.
- Never duplicate primary view switching in `TopBar`.

### Floating Composer Dock (`ChatView`)
- Centered floating glass capsule (`max-w-3xl rounded-[24px]`) detached from screen edges, themed via `--dock-*` tokens (luminous frosted glass in Alabaster/Aurora; smoked dark-quartz glass with copper-amber rim and amber send pill in Smoked Quartz).

### Code & Markdown (`MarkdownRenderer`)
- Uses CSS custom properties (`--code-bg`, `--code-header-bg`, `--code-border`, `--hljs-*`) instead of hardcoded `github-dark.css` or `prose-invert`, adapting smoothly between Light and Dark themes.

### Modals (`SettingsModal`)
- Four mutually exclusive tabs rendered strictly by active tab (`providers`, `proxies`, `extension`, `appearance`).
- Uses `role="dialog"`, `aria-modal="true"`, and `Escape` key handler.

---

## Do's and Don'ts

### Do:
- **Do** use semantic tokens (`bg-hub-panel`, `text-hub-text`, `border-hub-border`, `var(--sidebar-*)`) for every new or refactored component.
- **Do** keep engineering metadata (`sha256`, `receipt_id`, raw enum codes, SQL table names) inside expandable details or tooltips while surfacing human-readable Russian labels first.
- **Do** maintain ≥ `4.5:1` contrast on both Light and Dark variants across all 3 optical styles.
- **Do** respect `@media (prefers-reduced-motion: reduce)` on all transitions and indicators.

### Don't:
- **Don't** apply `backdrop-filter` blur behind dense multi-line text, logs, diffs, or tables.
- **Don't** use external font CDNs (Google Fonts `<link>`) or add heavy UI libraries.
- **Don't** re-introduce dark-navy neon pill borders (`border-sky-500/40 bg-sky-500/15`) or double-bordered nested cards.
- **Don't** use `text-white` or hardcoded `#0b1019` on theme-adaptive surfaces; use `text-hub-text` and `text-hub-accentFg` so Light mode never breaks.

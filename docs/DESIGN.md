# Support Copilot: design system and screen spec

**Status:** v1, written 2026-12-12 for milestone 8 (`feat/dashboard`), before any screen exists.
**Owner:** `ui-ux-architect` (skill: UI/UX Pro Max). Changes go through the owner; conflicts are recorded in section 27 and every change in section 28.

This file is the single source of truth for the dashboard in `web/`. Read it before building or changing any UI. If code and this file disagree, this file wins until it is changed here first. If this file is silent, ask the owner instead of inventing a one-off; the answer gets added here.

How to read it: sections 1 to 4 explain who the product is for and why it looks the way it does. Sections 5 to 11 are the route map, tokens and foundations. Sections 12 to 20 are layout, component and pattern rules. Section 21 specifies every screen with its states. Sections 22 to 25 are accessibility, motion, copy and anti-patterns. Section 26 lists what the screens need from the API that it does not provide yet. Section 27 records decisions and conflicts.

---

## Contents

1. Skill provenance (what UI/UX Pro Max returned and what was used)
2. Identity
3. Users and workflows
4. References
5. Information architecture and route map
6. Color
7. Typography
8. Spacing and density
9. Borders, radius, elevation, z-index
10. Icons
11. Tailwind 4 token block (reference)
12. Navigation and layout
13. Breakpoints and responsive behaviour
14. Shared components
15. Tables, filters, forms, buttons, dialogs
16. Ticket, approval and reply states
17. Confidence indicators
18. Policy citations
19. Charts
20. Loading, empty, error and success states
21. Screens (route by route)
22. Accessibility and keyboard
23. Motion and reduced motion
24. Copy and voice
25. Anti-patterns
26. Data the screens need (API gaps)
27. Decisions and conflicts
28. Change log

---

## 1. Skill provenance

UI/UX Pro Max was run from `~/.claude/skills/ui-ux-pro-max/scripts/search.py` on 2026-12-12 (Windows, `python`). Every search below was actually run; results that were used or rejected are named. Nothing was persisted with `--persist` (see decision D-14).

### 1.1 Design-system searches

| Command | Top results | Used | Not used, and why |
|---|---|---|---|
| `"B2B SaaS support operations dashboard inbox approval" --design-system -p "Support Copilot" --density 8 --variance 3 --motion 2 -f markdown` | Style **Minimalism & Swiss Style** (best for enterprise apps, dashboards; a11y requires contrast 4.5, keyboard, visible focus, reduced motion). Palette "trust blue + orange CTA" (#2563EB, #EA580C). Type Calistoga + Inter. Pattern "Hero + Features + CTA". Motion: GSAP scroll reveal. Anti-patterns: excessive animation, dark mode by default. | Swiss minimalism as the base style; the anti-patterns; the checklist (no emoji icons, pointer cursor, 150 to 300 ms hover transitions, focus states, reduced motion, 375/768/1024/1440 checks). Dials: variance 3 (minimal), motion 2 (subtle), density 8 (dense). | Landing-page pattern (this is an app, not a marketing page). Blue + orange: orange is reserved here for money risk, so it cannot also be the call to action. Calistoga is a display serif for marketing; Inter alone reads as the generic AI dashboard. GSAP scroll reveal: a new dependency and marketing-page motion. |
| `"customer support helpdesk ticketing tool" --design-system -p "Support Copilot" --density 8 --variance 3 --motion 2` | Same style. Palette "navy professional + paid green" (#1E3A5F, #2563EB, #059669). Type Outfit + Work Sans. | Confirms Swiss minimalism; navy/ink as a text and structure color. | Outfit + Work Sans: geometric display feel, weaker tabular figures than the chosen family. Green as accent would collide with the success state. |
| Density dial source (`scripts/design_system.py`, `DIAL_TIERS`) | Dense tier spacing: 2, 4, 8, 12, 16, 24, 32 px. | The dense tier for component spacing (section 8). | Reading areas (customer email, draft, policy text) use standard spacing, not the dense tier: they are read closely, not scanned. |

### 1.2 Domain searches

| Domain and query | What came back | What was taken |
|---|---|---|
| `product` "customer support helpdesk SaaS" | SaaS (General): primary style "Glassmorphism + Flat", secondary "Minimalism & Swiss Style"; dashboard style "Data-Dense + Real-Time Monitoring"; palette focus "trust blue + accent contrast". | Data-dense dashboard and Swiss minimalism. Glassmorphism rejected (banned by the brief: no glass, no glow). |
| `style` "minimal data-dense dashboard professional" | **Data-Dense Dashboard**: 8 to 12 px padding, 12 to 14 px type, 36 px table rows, 240 px sidebar, 56 px header, sticky headers, sortable tables, loading states. | Table row 36 px, header 56 px, sidebar close to 240 (224 here), 12 to 14 px dense type, sticky table headers. "KPI cards" became a single KPI strip (section 14.9), not a card grid. |
| `color` "B2B SaaS productivity tool" | Productivity Tool: teal #0D9488 + orange; B2B Service: navy #0F172A + blue #0369A1; Micro SaaS: indigo; SaaS: blue + orange. All with #DC2626 destructive and #475569 muted text. | The direction of Productivity Tool (a blue-green accent) and B2B Service (near-black ink text, neutral surfaces). The accent was darkened to petrol #136B78 so white text on it passes AA (the dataset's #0D9488 needs black text). Indigo rejected (Linear/Stripe territory). |
| `color` "customer support service" | B2B Service and Government/Public Service: high-contrast navy + blue. | High-contrast ink on light neutral surfaces. |
| `typography` "professional dashboard readable data" | Dashboard Data (Fira Code + Fira Sans), Corporate Trust (Lexend + Source Sans 3), Science/Tech (Exo + Roboto Mono). | The "Dashboard Data" principle: one family, mono for data and ids, sans for labels. |
| `typography` "neutral modern sans technical" | Inter-only systems (Minimal Swiss, Modern Dark Cinema). | Single-family weight hierarchy (400/500/600), no 700. Inter itself rejected (see D-3). |
| `typography` "IBM Plex" | **Financial Trust** (IBM Plex Sans, "trust and professionalism, excellent for data"); **Developer Mono** (JetBrains Mono + IBM Plex Sans). | IBM Plex Sans from Financial Trust (the money-approval moment is the core of this product). IBM Plex Mono instead of JetBrains Mono, for family cohesion as in "Dashboard Data". |
| `google-fonts` "variable sans serif tabular figures", "monospace code", "IBM Plex Sans" | Monospace families (Sono, Spline Sans Mono, Red Hat Mono, ...); Plex variants. | Nothing directly; confirmed Plex is a free Google family (self-hostable through `next/font/google`). |
| `ux` (one query per outcome): "confirmation destructive action", "keyboard shortcuts", "focus visible ring", "live status region screen reader", "loading skeleton states", "empty state", "error summary validation", "toast notification", "table sorting data", "z-index layers", "reduced motion", "accessible authentication password", "focus not obscured sticky", "badge chip label wraps", "web target size 24", "long token wrapping ids", "focus on route change", "timeout retry feedback", "preserve system accessibility shortcuts", "AI generated content disclaimer", "AI confidence uncertainty", "AI streaming response loading" | Confirmation dialogs; success confirmation; keyboard navigation and skip links; focus states; contextual live badge updates (one atomic status region); skeletons and wait-appropriate loading; empty states with an action; focusable error summary plus inline errors; toast auto-dismiss 3 to 5 s; table overflow and bulk actions; z-index scale; reduced motion and excessive motion; accessible authentication (paste and password managers allowed) and password visibility toggle; focus not obscured by sticky UI (AA); compact label overflow; 24 px web target size; long token wrapping; AI disclaimer (label AI content); AI streaming; AI feedback loop. | All of them shape sections 14 to 23. Not used: "bulk actions" (bulk approval is unsafe for money tickets, see section 25); "AI streaming" (the agent runs in the background; there is no token stream to show); "AI feedback loop: thumbs up/down" (approve, edit and reject are the feedback). **No verified match** for app-level keyboard shortcuts (the "keyboard shortcuts" query returned keyboard navigation and skip links; the retry "preserve system accessibility shortcuts" returned gesture conflicts). Section 22.4 therefore uses the skill's Quick Reference rule `keyboard-shortcuts` plus WCAG 2.1.4, labelled as general guidance. "Timeout retry feedback" also returned nothing relevant; section 20 uses the Quick Reference rules `timeout-feedback` and `error-recovery`. |
| `chart` "trend over time daily volume" | Line chart; not for fewer than 4 points; a11y fallback: visible data table plus a trend summary; distinct line styles, never hue alone. | Line for approval rate per day; table alternative and text summary on every chart. |
| `chart` "comparison categories ranking" | Bar chart, sorted descending, direct labels, sortable table fallback. | Horizontal bars for categories and approval reasons, sorted, directly labelled. |
| `chart` "part of whole proportion rate" | Pie/donut (risk: high), waffle, stacked bar. | Rejected pie/donut; rates are shown as numbers in the KPI strip and as horizontal bars. |
| `chart` "KPI single metric" | Gauge or bullet chart against a target. | Not used: the API exposes no targets. KPIs are plain numbers with context text. |
| `icons` "decorative icon aria hidden", "inbox mail", "warning alert" | Library guideline: **Phosphor (`@phosphor-icons/react`) primary**, Heroicons fallback; context rules for decorative, meaningful and interactive icons. Icons: `Envelope`, `Warning`, `WarningCircle`. | Phosphor as the only icon library (section 10); the context rules verbatim in spirit. |
| `--stack nextjs` "next/font self-host fonts", "loading.tsx suspense streaming", "server components data fetching", "error boundary error.tsx", "server actions forms", "middleware auth redirect" | Use `next/font`; prefer variable fonts; `loading.tsx` and Suspense streaming; fetch in Server Components, keep components server by default; `error.tsx` with reset; Server Actions for mutations and `updateTag` for read-your-own-writes; Next 16 `proxy.ts` (not `middleware.ts`) for auth redirects. | All of it, in sections 7, 20 and 21. |
| `--stack html-tailwind` "theme css variables @theme"; `--stack shadcn` "color tokens dark mode" | Declare semantic color namespaces in `@theme`, use generated utilities (`bg-primary`), never `bg-[var(--x)]`; define complete light and dark semantic schemes when dark mode exists; `@theme inline` for variables that point at other variables. | Section 11. Dark mode is deferred (D-6), but the token structure is ready for it. |

---

## 2. Identity

**One line:** a calm reviewer's desk where the AI does the legwork and a person signs off.

**Personality:** precise, calm, accountable. It should feel like a well-kept ledger rather than a chat app: every AI claim points to evidence (an order, a policy chunk id, a reason code), and money never moves without a named person.

**Visual idea, in four rules**

1. **Paper and ink.** Warm, slightly yellow-grey neutrals (not the cool slate every Tailwind dashboard uses) and near-black ink text. Structure comes from 1 px lines and typography, not from shadows or tinted cards.
2. **One accent, used for action and focus only.** Petrol (#136B78): primary buttons, links, focus rings, the selected row. It never decorates.
3. **Warm colors are signals.** Amber means "a person is needed", orange means "money", red means "security risk or failure". Because the accent is cool, these signals are never confused with branding.
4. **Evidence is set in mono.** Chunk ids, order numbers, tracking numbers, model names and message ids use IBM Plex Mono. Numbers everywhere use tabular figures.

**Where the boldness goes:** the approval slip (section 14.6), the one place with a heavy colored rule, a plain-language list of why a person is needed, and the decision. Everything else is quiet so that this moment stands out.

**Wordmark:** the text "Support Copilot" in IBM Plex Sans 600 at 15 to 16 px, color `fg`. No logo symbol, no sparkles, no robot. Favicon: a 32 px petrol square (radius 6) with "SC" in white Plex Mono 500.

**Not this:** gradients, glows, glass, neon, purple-to-blue AI branding, sparkle icons for AI, pill-shaped everything, avatars of a "bot persona", hero illustrations, KPI card mosaics.

---

## 3. Users and workflows

### 3.1 Users

- **Support agents (1 to 5 people)** at a small online homeware store. They work the queue for hours a day, mostly on a laptop (1280 to 1440 px), sometimes on a phone to clear an urgent approval. They know the store's policies better than the AI does and are accountable for what is sent.
- **The store owner or lead**, weekly: reads stats and the weekly report (volume, approval rates, cost).
- **Public demo visitors** (later): recruiters and engineers who have never seen the product. Seeded data, reset daily by the API; replies are never emailed (ADR 0009). They must understand in under a minute what the AI does, what the human does and why money needs a person.

### 3.2 Jobs, in order of frequency

1. **Triage the queue.** See what needs a decision, oldest waiting first, with money and security risk visible in the list.
2. **Decide on a ticket.** Read the customer email, see what the AI understood (category, confidence, intent), the order facts it looked up, the policy chunks it cited, its short decision summary and the draft. Then approve, edit or reject. Money-related tickets always need this explicit decision, and the reasons are spelled out.
3. **Handle delivery problems.** See whether an approved reply was sent; retry a failed one, knowing a retry of a stuck reply can send it twice.
4. **Check the numbers.** Volume, approval and edit rates, decision time, LLM latency and cost, for a window of days.
5. **Read the weekly report.**
6. **Try it** (mostly demo visitors and developers): send a test email through a form; it becomes a ticket and never sends real email.

### 3.3 Core flow (the one the design is optimised for)

Open inbox (default view "Needs approval") → the oldest ticket is at the top → `j`/`k` or click to open it in the detail pane → read the approval slip (why a person is needed) → read the email and draft, check the order facts and cited policies beside it → `a` approve (money tickets: confirm dialog), `e` edit, or `r` reject → the ticket status updates in place and a "Next ticket" control takes focus → continue.

---

## 4. References

Used for craft level, not copied. Nothing here reproduces another product's colors, type, layout signature or iconography.

| Reference | What we take | What we do not take |
|---|---|---|
| Linear | Keyboard-first queue work (`j`/`k`, `?` for shortcuts), dense but calm lists, instant state feedback. | Its purple/indigo, its command-palette-first navigation, its dark default. |
| Stripe Dashboard | How money is presented: tabular figures, currency always shown, exact amounts, quiet tables, careful empty and error states. | The blurple accent, gradient marketing surfaces. |
| Help Scout / Front / Intercom inbox | Split pane (queue left, conversation right); the customer's email as the anchor of the detail view. | Chat bubbles, bot avatars, bright blue. |
| Attio | Table craft: hairline borders, aligned columns, restrained header styling. | Its record-centric CRM structure. |
| Vercel dashboard | Restraint: monochrome plus one accent, typography-led hierarchy. | Black-and-white identity, Geist font. |
| GOV.UK Design System | Error summary pattern, plain language, "(optional)" labelling, confirmation pages that say what happens next. | Its visual style. |

---

## 5. Information architecture and route map

```
/sign-in                    public
/                           redirects to /inbox
/inbox                      queue (default view: Needs approval)
/tickets/[id]               ticket detail (with the queue beside it at >= 1280 px)
/stats                      operational stats, ?days=7|14|30|90
/reports                    list of weekly reports
/reports/[week]             one week, [week] = Monday as YYYY-MM-DD (UTC)
/test-email                 "Send a test email" form
not-found, error            global and per-route
```

**Primary navigation (sidebar or drawer), in this order:** Inbox, Stats, Reports, Test email. Then, separated at the bottom: the signed-in display name and Sign out.

**URL state.** Everything a person might want to share or come back to lives in the URL:

- Inbox and the queue beside a ticket: `?view=needs-approval|all|processing|auto-approved|approved|rejected|failed`, `&category=<Category>`, `&q=<text>`. `view` defaults to `needs-approval`. Links from the queue to a ticket carry the same query string, so `/tickets/[id]?view=all&q=mug` shows the same queue beside the ticket and "Back to inbox" restores it.
- Stats: `?days=`.
- Reports: the week is in the path.

**Route groups (for the engineer).** `/inbox` and `/tickets/[id]` share one layout segment (for example `app/(app)/(queue)/layout.tsx`) that renders the queue list. At >= 1280 px the list is visible on both routes; below 1280 px it is visible only on `/inbox`. The list is a client component that reads the search params; the ticket detail is a Server Component. All signed-in routes sit under an `(app)` group with the shell; `/sign-in` sits outside it. Auth redirects belong in `proxy.ts` (Next 16), per the stack search.

**Mapping views to the API (`GET /tickets`).**

| View | Label | API filter |
|---|---|---|
| `needs-approval` | Needs approval | `status=awaiting_approval` |
| `all` | All | none |
| `processing` | Processing | `status=received&status=processing` (G-5 resolved) |
| `auto-approved` | Auto-approved | `status=auto_approved` |
| `approved` | Approved | `status=approved` |
| `rejected` | Rejected | `status=rejected` |
| `failed` | Failed | `status=failed` |

---

## 6. Color

Light mode only in v1 (D-6). All semantic tokens are CSS variables, so a dark scheme can later override them under `[data-theme="dark"]` without touching components.

### 6.1 Primitives

Primitives are plain CSS variables named `--p-*`. **Components never use primitives directly**; they use the semantic tokens in 6.2. Primitives are deliberately not registered in `@theme`, so Tailwind generates no utilities for them.

| Variable | Hex | Notes |
|---|---|---|
| `--p-neutral-0` | `#FFFFFF` | |
| `--p-neutral-25` | `#FAFAF8` | |
| `--p-neutral-50` | `#F6F6F3` | |
| `--p-neutral-100` | `#EEEEEA` | |
| `--p-neutral-200` | `#DEDDD7` | |
| `--p-neutral-300` | `#C9C7C0` | |
| `--p-neutral-400` | `#A3A098` | disabled text only |
| `--p-neutral-450` | `#8C8981` | control borders (3.49:1 on white) |
| `--p-neutral-500` | `#7A776F` | icons |
| `--p-neutral-600` | `#605D56` | |
| `--p-neutral-700` | `#4A4843` | |
| `--p-neutral-800` | `#2E2D2A` | |
| `--p-neutral-900` | `#1C1B19` | |
| `--p-petrol-50` | `#EEF6F7` | |
| `--p-petrol-100` | `#D5EAEC` | |
| `--p-petrol-200` | `#A9D3D8` | |
| `--p-petrol-600` | `#136B78` | accent |
| `--p-petrol-700` | `#0E5762` | |
| `--p-petrol-800` | `#0B4650` | |
| `--p-green-50` | `#EDF7EF` | |
| `--p-green-200` | `#B7DFC0` | |
| `--p-green-600` | `#23813F` | |
| `--p-green-700` | `#1D6B34` | |
| `--p-amber-50` | `#FDF5E3` | |
| `--p-amber-200` | `#F0D592` | |
| `--p-amber-700` | `#9A6407` | |
| `--p-amber-800` | `#7A4E05` | |
| `--p-orange-50` | `#FDF0E8` | |
| `--p-orange-200` | `#F3C4A6` | |
| `--p-orange-600` | `#C2521A` | |
| `--p-orange-800` | `#8A3510` | |
| `--p-red-50` | `#FCEDEC` | |
| `--p-red-200` | `#F1BDB8` | |
| `--p-red-600` | `#C0362C` | |
| `--p-red-700` | `#A3231B` | |
| `--p-red-800` | `#86190F` | |
| `--p-blue-50` | `#EDF3FB` | |
| `--p-blue-200` | `#BCD3F0` | |
| `--p-blue-600` | `#2F62A8` | |
| `--p-blue-700` | `#1F4F8F` | |
| `--p-ochre-600` | `#A86A12` | data viz |
| `--p-plum-600` | `#7B4B94` | data viz |
| `--p-steel-600` | `#3F6BA6` | data viz |
| `--p-olive-600` | `#5F7425` | data viz |
| `--p-terracotta-600` | `#B04A35` | data viz |

### 6.2 Semantic tokens

Registered in `@theme` as `--color-*`, so `bg-surface`, `text-fg-secondary`, `border-line` and so on exist. Default Tailwind colors are removed (`--color-*: initial`), so `bg-blue-500` does not compile into anything; this is how "no one-off colors" is enforced.

**Surfaces**

| Token | Value | Use |
|---|---|---|
| `--color-canvas` | neutral-50 `#F6F6F3` | App background, sidebar, page backgrounds for stats and reports |
| `--color-surface` | neutral-0 `#FFFFFF` | Queue list, detail pane, panels, inputs, dialogs |
| `--color-surface-sunken` | neutral-50 `#F6F6F3` | Customer email body, policy excerpts, code-like blocks inside a white surface |
| `--color-surface-hover` | neutral-50 `#F6F6F3` | Row and ghost-button hover on white |
| `--color-surface-hover-canvas` | neutral-100 `#EEEEEA` | Hover on canvas (sidebar items) |
| `--color-surface-selected` | petrol-50 `#EEF6F7` | Selected queue row, current nav item |
| `--color-surface-inverse` | neutral-900 `#1C1B19` | Tooltips |
| `--color-skeleton` | neutral-100 `#EEEEEA` | Skeleton blocks |

**Text**

| Token | Value | Use |
|---|---|---|
| `--color-fg` | neutral-900 `#1C1B19` | Primary text, headings, values |
| `--color-fg-secondary` | neutral-700 `#4A4843` | Labels, secondary text, table headers |
| `--color-fg-tertiary` | neutral-600 `#605D56` | Metadata, timestamps, helper text. The lightest color allowed for text. |
| `--color-fg-disabled` | neutral-400 `#A3A098` | Disabled control text only (exempt from contrast; always paired with the disabled attribute) |
| `--color-fg-inverse` | neutral-0 `#FFFFFF` | Text on inverse and on accent/danger fills |
| `--color-fg-accent` | petrol-700 `#0E5762` | Links, text buttons |
| `--color-icon` | neutral-500 `#7A776F` | Default icon color (non-text, 3:1 minimum) |

**Lines**

| Token | Value | Use |
|---|---|---|
| `--color-line` | neutral-200 `#DEDDD7` | Dividers, panel and table borders (decorative, structure only) |
| `--color-line-strong` | neutral-300 `#C9C7C0` | Table header underline, hovered panel border |
| `--color-line-control` | neutral-450 `#8C8981` | Borders of inputs, selects, checkboxes, secondary buttons (non-text contrast 3:1 on white and canvas) |
| `--color-focus` | petrol-600 `#136B78` | Focus outline |

**Accent**

| Token | Value | Use |
|---|---|---|
| `--color-accent` | petrol-600 `#136B78` | Primary button fill, selected-row bar, active nav bar, chart series 1 |
| `--color-accent-hover` | petrol-700 `#0E5762` | Primary hover |
| `--color-accent-pressed` | petrol-800 `#0B4650` | Primary pressed |
| `--color-accent-subtle` | petrol-50 `#EEF6F7` | Same as surface-selected |
| `--color-accent-muted` | petrol-100 `#D5EAEC` | Selected segment in a segmented control |
| `--color-fg-on-accent-subtle` | petrol-800 `#0B4650` | Text on accent-subtle and accent-muted |

**Tones.** Every tone has four roles: `-fg` (text), `-icon`, `-bg` (tint), `-line` (border of a tinted element).

| Tone | `-fg` | `-icon` | `-bg` | `-line` | Meaning |
|---|---|---|---|---|---|
| `success` | green-700 `#1D6B34` | green-600 `#23813F` | green-50 `#EDF7EF` | green-200 `#B7DFC0` | Reply approved or sent |
| `attention` | amber-800 `#7A4E05` | amber-700 `#9A6407` | amber-50 `#FDF5E3` | amber-200 `#F0D592` | A person is needed; stale or changed data |
| `money` | orange-800 `#8A3510` | orange-600 `#C2521A` | orange-50 `#FDF0E8` | orange-200 `#F3C4A6` | Money is involved |
| `danger` | red-700 `#A3231B` | red-600 `#C0362C` | red-50 `#FCEDEC` | red-200 `#F1BDB8` | Security risk, failure, destructive action |
| `info` | blue-700 `#1F4F8F` | blue-600 `#2F62A8` | blue-50 `#EDF3FB` | blue-200 `#BCD3F0` | In progress, neutral information |
| `neutral` | neutral-700 `#4A4843` | neutral-500 `#7A776F` | neutral-100 `#EEEEEA` | neutral-200 `#DEDDD7` | Closed, inactive, labels |

Token names: `--color-success-fg`, `--color-success-icon`, `--color-success-bg`, `--color-success-line`, and the same for `attention`, `money`, `danger`, `info`, `neutral`. Extra solids for filled buttons and rules:

| Token | Value | Use |
|---|---|---|
| `--color-danger-solid` | red-700 `#A3231B` | Danger button fill (white text) |
| `--color-danger-solid-hover` | red-800 `#86190F` | Danger button hover |
| `--color-money-rule` | orange-600 `#C2521A` | 4 px left rule of the approval slip for money |
| `--color-danger-rule` | red-600 `#C0362C` | 4 px left rule for security |
| `--color-attention-rule` | amber-700 `#9A6407` | 4 px left rule otherwise |

**Confidence** (section 17)

| Token | Value |
|---|---|
| `--color-confidence-high` | petrol-600 `#136B78` |
| `--color-confidence-medium` | neutral-600 `#605D56` |
| `--color-confidence-low` | amber-700 `#9A6407` |
| `--color-confidence-track` | neutral-200 `#DEDDD7` |
| `--color-confidence-threshold` | neutral-900 `#1C1B19` |

**Data visualisation** (section 19)

| Token | Value | Default meaning |
|---|---|---|
| `--color-viz-1` | petrol-600 `#136B78` | single-series default |
| `--color-viz-2` | ochre-600 `#A86A12` | |
| `--color-viz-3` | plum-600 `#7B4B94` | |
| `--color-viz-4` | steel-600 `#3F6BA6` | |
| `--color-viz-5` | olive-600 `#5F7425` | |
| `--color-viz-6` | terracotta-600 `#B04A35` | |
| `--color-viz-grid` | neutral-200 `#DEDDD7` | gridlines |
| `--color-viz-axis` | neutral-500 `#7A776F` | baseline (zero line) |

**Categories.** Categories are **text only** in lists and detail (no colored chips; a category is not a state). Colors exist only for charts that must tell categories apart:

| Token | Maps to | Category |
|---|---|---|
| `--color-cat-order-status` | viz-4 steel | `order_status` |
| `--color-cat-refund` | viz-6 terracotta | `refund` |
| `--color-cat-return` | viz-2 ochre | `return` |
| `--color-cat-product-question` | viz-1 petrol | `product_question` |
| `--color-cat-complaint` | viz-3 plum | `complaint` |
| `--color-cat-other` | neutral-500 | `other` |
| `--color-cat-unclassified` | neutral-500, hatched | `unclassified` |

Ticket statuses, reply statuses and approval reasons map to tones; the mappings are in section 16 (one source of truth, no separate status variables).

### 6.3 Contrast (checked)

Ratios computed with the WCAG 2.x relative-luminance formula on 2026-12-12. AA needs 4.5:1 for normal text, 3:1 for large text, icons, focus indicators and control boundaries.

| Pair | Ratio | Requirement |
|---|---|---|
| fg on surface / on canvas | 17.21 / 15.90 | text 4.5 ✔ |
| fg-secondary on surface / canvas / neutral-100 | 9.13 / 8.44 / 7.85 | text 4.5 ✔ |
| fg-tertiary on surface / canvas / neutral-100 / surface-selected | 6.57 / 6.07 / 5.65 / 5.99 | text 4.5 ✔ |
| icon on surface / canvas | 4.47 / 4.13 | non-text 3 ✔ |
| line-control on surface / canvas | 3.49 / 3.23 | non-text 3 ✔ |
| white on accent / accent-hover | 6.17 / 8.21 | text 4.5 ✔ |
| fg-accent (links) on surface | 8.21 | text 4.5 ✔ |
| accent on canvas (links on canvas, if ever) | 5.70 | text 4.5 ✔ |
| focus outline on surface / canvas / neutral-100 | 6.17 / 5.70 / 5.31 | non-text 3 ✔ |
| fg-on-accent-subtle on accent-subtle / accent-muted | 9.55 / 8.38 | text 4.5 ✔ |
| success fg on success bg; icon | 5.98; 4.47 | ✔ |
| attention fg on attention bg; icon | 6.63; 4.61 | ✔ |
| money fg on money bg; icon on bg; rule on surface | 7.24; 4.16; 4.65 | ✔ |
| danger fg on danger bg; icon on bg; fg on surface | 6.56; 4.85; 7.46 | ✔ |
| white on danger-solid | 7.46 | ✔ |
| info fg on info bg | 7.31 | ✔ |
| neutral fg on neutral bg | 7.85 | ✔ |
| confidence high / medium / low fill on track | 4.54 / 4.83 / 3.67 | non-text 3 ✔ |
| threshold tick on track | 12.65 | ✔ |
| viz-1 to viz-6 on surface | 6.17, 4.43, 6.41, 5.43, 5.24, 5.42 | non-text 3 ✔ |
| white on surface-inverse (tooltip) | 17.21 | ✔ |
| line (`#DEDDD7`) on surface | 1.36 | decorative only: never the only boundary of a control |
| fg-disabled on surface | 2.61 | exempt (disabled); never used for meaningful text |

Any new pair must be checked and added here before it ships.

---

## 7. Typography

### 7.1 Families

- **IBM Plex Sans** (UI and reading text). Weights 400, 500, 600. No 700, no italic in v1 (emphasis is weight 500 or 600).
- **IBM Plex Mono** (evidence: chunk ids, order numbers, tracking numbers, message ids, model names, keyboard keys, raw markdown). Weights 400, 500.

Both are free (SIL Open Font License) and self-hosted through `next/font/google` (`IBM_Plex_Sans`, `IBM_Plex_Mono`) with `subsets: ['latin', 'latin-ext']`, `display: 'swap'`, exposed as CSS variables `--font-plex-sans` and `--font-plex-mono`. Per the Next.js stack search: no `<link>` to Google Fonts; if `next/font` serves the family as a variable font, load the single variable file instead of separate weights. Preload only Plex Sans (Plex Mono is not above the fold on most screens).

Fallback stacks: `ui-sans-serif, system-ui, sans-serif` and `ui-monospace, SFMono-Regular, Menlo, Consolas, monospace`.

### 7.2 Type scale

Role-based names. Tailwind defaults are removed (`--text-*: initial`), so only these exist.

| Token | Size / line height | Weight | Tracking | Use |
|---|---|---|---|---|
| `--text-caption` | 12 / 16 px | 400 or 500 | 0 | Table headers, badges, chart ticks, timestamps in dense rows. Never for sentences. |
| `--text-small` | 13 / 18 px | 400 | 0 | Secondary row text, helper text, citation meta |
| `--text-body` | 14 / 20 px | 400 | 0 | Default UI text, buttons, inputs (pointer: fine), table cells |
| `--text-prose` | 16 / 26 px | 400 | 0 | Customer email, draft and final reply, policy text, report prose; all inputs below 768 px (prevents iOS zoom) |
| `--text-heading` | 16 / 24 px | 600 | 0 | Section headings (h2), panel titles, h3 outside panels |
| `--text-title` | 18 / 26 px | 600 | -0.005em | Ticket subject (h1 on the ticket), dialog titles |
| `--text-page` | 20 / 28 px | 600 | -0.01em | Page titles (h1) |
| `--text-metric` | 24 / 32 px | 500 | -0.01em | KPI values |

### 7.3 Rules

- **Sub-headings (h3) inside a section or panel** (for example "Line items", "Shipments", "Refunds" in the Order section) use `text-body` at weight 600 (14 / 20 px), never anything smaller than body text (D-36). No new size is added. This applies to sub-headings within a panel's content only; a panel's own title (for example a chart panel's title, even when it is an h3 under a page h2) stays `text-heading` (D-42).
- **Tabular figures** (`font-variant-numeric: tabular-nums`) on every number in tables, KPIs, money, confidence, times and counts.
- Numbers in tables are right-aligned; text is left-aligned.
- Line length: reading blocks (email, draft, policy text) max `--container-reading` (42rem, about 70 to 75 characters at 16 px).
- Headings use `text-wrap: balance`; prose uses `text-wrap: pretty` where supported.
- Sentence case everywhere, including buttons, table headers and navigation. No all-caps labels.
- Long tokens (emails, ids, URLs) use `overflow-wrap: anywhere` inside a shrinkable flex/grid child (`min-width: 0`). Never `word-break: break-all` on prose.
- Truncation: only for single-line row fields (subject, customer). The full text must be reachable: the row opens the ticket, and the truncated element has the full value in its accessible name.
- Customer and AI text are rendered with `white-space: pre-wrap`, never as HTML.

---

## 8. Spacing and density

Base unit 4 px (`--spacing: 0.25rem`, Tailwind's default multiplier). The dense tier from the skill's density dial (2, 4, 8, 12, 16, 24, 32) is the core; a few larger steps exist for page layout.

**Allowed steps** (Tailwind multipliers → px): `0.5` 2, `1` 4, `1.5` 6, `2` 8, `3` 12, `4` 16, `5` 20, `6` 24, `8` 32, `10` 40, `12` 48, `16` 64. Anything else (for example `p-7`, `gap-9`, arbitrary `[13px]`) is not allowed. The design reviewer checks this.

**Rhythm**

| Context | Value |
|---|---|
| Inside badges and tags | 2 px vertical, 6 px horizontal |
| Inside controls (button, input) | 8 to 12 px horizontal |
| Between related controls | 8 px |
| Queue row padding | 12 px vertical, 16 px horizontal |
| Table cell padding | 8 px vertical, 12 px horizontal |
| Panel padding | 16 px (24 px at >= 1280 for reading panels) |
| Between sections in a pane | 24 px; 32 px between major page sections |
| Page gutter | 16 px (< 768), 24 px (768 to 1279), 32 px (>= 1280) |

**Named layout sizes** (registered in `@theme` so they become `w-sidebar`, `h-topbar` and so on):

| Token | Value |
|---|---|
| `--spacing-sidebar` | 14rem (224 px) |
| `--spacing-queue` | 24rem (384 px) |
| `--spacing-queue-wide` | 26.25rem (420 px) |
| `--spacing-rail` | 20rem (320 px) |
| `--spacing-topbar` | 3.5rem (56 px) |
| `--spacing-row` | 2.25rem (36 px, table row) |
| `--spacing-control-sm` | 1.75rem (28 px) |
| `--spacing-control` | 2rem (32 px) |
| `--spacing-control-lg` | 2.5rem (40 px) |
| `--spacing-touch` | 2.75rem (44 px) |

**Component sizes** (`:root` variables, used as `w-(--size-dialog-sm)` and the like; accepted from the frontend build, D-24). Values that sections 12 to 21 name in prose live here, so no component hard-codes them:

| Variable | Value | Use |
|---|---|---|
| `--size-dialog-sm` | 27.5rem (440 px) | Small dialog (15.5) |
| `--size-dialog-md` | 35rem (560 px) | Medium dialog (15.5) |
| `--size-drawer` | 17.5rem (280 px) | Mobile nav drawer (12.1), capped at 85 vw |
| `--size-toast` | 25rem (400 px) | Toast max width (14.11) |
| `--size-aside` | 17.5rem (280 px) | Test email "What happens next" aside (13, 21.7) |
| `--size-tooltip` | 16rem (256 px) | Tooltip max width (14.13) |
| `--size-chart` | 12.5rem (200 px) | Plot height of vertical bar and line charts (19.2) |

**Layout utilities and variants** (defined with `@utility` / `@custom-variant` in `globals.css`; D-24):

| Name | Definition | Use |
|---|---|---|
| `h-app` | `calc(100dvh - var(--banner-height, 0px))` | Height of the app below the demo banner (split pane at >= 1280 px) |
| `top-app` | `top: var(--banner-height, 0px)` | Sticky elements that sit below the demo banner |
| `grid-cols-hbar` | `minmax(0, 2fr) minmax(0, 3fr) auto` | Horizontal bar rows: label, bar, value (19) |
| `grid-cols-aside` | `minmax(0, 1fr) var(--size-aside)` | Main column + aside (test email at >= 1280 px) |
| `short:` | `@media (max-height: 30rem)` (480 px) | Decision bar stops being sticky (13) |
| `tall:` | `@media (min-height: 37.5rem)` (600 px) | Sign-in panel is vertically centered (21.1) |
| `keys:` | `@media (min-width: 80rem) and (pointer: fine)` | `Kbd` hints and key mentions in tooltips (22.4, D-35, D-41) |

New sizes, utilities or variants follow the same path: add them here first, then in `globals.css`.

**Containers** (`--container-*`, giving `max-w-*` and `@*` container variants):

| Token | Value | Use |
|---|---|---|
| `--container-auth` | 22.5rem (360 px) | Sign-in panel |
| `--container-form` | 36rem (576 px) | Test email form |
| `--container-reading` | 42rem (672 px) | Email, draft, policy text, report prose |
| `--container-split` | 60rem (960 px) | Container width at which the ticket detail gets its evidence rail |
| `--container-page` | 80rem (1280 px) | Max width of stats and reports content |

**Density.** Desktop (pointer: fine) is dense: 32 px controls, 36 px table rows, 14 px UI text. On coarse pointers (`@media (pointer: coarse)`) every interactive control grows to at least 44 px high (`--spacing-touch`) and rows to 44 px, without changing font sizes. The WCAG 2.2 AA minimum of 24 x 24 px applies everywhere; nothing interactive is smaller than 24 px in either dimension.

---

## 9. Borders, radius, elevation, z-index

### 9.1 Borders

- 1 px `line` for panels, tables, dividers and the sidebar edge.
- 1 px `line-control` for inputs, selects, checkboxes and secondary buttons.
- 4 px left rule (risk tone) only on the approval slip and on page-level error/notice banners.
- 2 px left bar (accent) on the selected queue row and the current nav item, in addition to the selected background, so selection is not color-only. Implement it as a real `border-left` (unselected items carry a 2 px transparent left border so nothing shifts), not a box-shadow or pseudo-element background: borders survive Windows forced-colors mode, shadows and backgrounds do not.

### 9.2 Radius

Tailwind defaults removed (`--radius-*: initial`).

| Token | Value | Use |
|---|---|---|
| `--radius-xs` | 2px | Chart bars (top corners), keyboard keys |
| `--radius-sm` | 4px | Badges, tags, checkboxes, tooltips |
| `--radius-md` | 6px | Buttons, inputs, selects, segmented controls |
| `--radius-lg` | 8px | Panels, dialogs, popovers, toasts, the approval slip |
| `--radius-full` | 9999px | Status dots and the confidence meter ends only |

No pills: badges and buttons are never fully rounded.

### 9.3 Elevation

The interface is flat. Structure comes from borders. Shadows exist only for things that float above content. Tailwind default shadows removed (`--shadow-*: initial`).

| Level | Token | Value | Use |
|---|---|---|---|
| 0 | none | border only | Everything in the page flow |
| 1 | none | 1 px border on the edge that touches scrolling content | Sticky table headers, sticky decision bar, sticky top bar |
| 2 | `--shadow-popover` | `0 1px 2px rgb(28 27 25 / 0.06), 0 4px 12px rgb(28 27 25 / 0.10)` | Menus, popovers, tooltips, toasts |
| 3 | `--shadow-dialog` | `0 2px 4px rgb(28 27 25 / 0.06), 0 16px 40px rgb(28 27 25 / 0.18)` | Dialogs, the mobile nav drawer |

Scrim behind dialogs and the drawer: `--color-scrim: rgb(28 27 25 / 0.40)`. No backdrop blur.

### 9.4 Z-index

Tailwind 4 has no theme namespace for z-index, so these are `:root` variables used as `z-(--z-dialog)`. No other z-index values are allowed.

| Variable | Value | Layer |
|---|---|---|
| `--z-base` | 0 | Page content |
| `--z-sticky` | 10 | Sticky headers, sticky decision bar |
| `--z-topbar` | 20 | Top bar (< 1024 px), sidebar |
| `--z-popover` | 30 | Menus, popovers, select listboxes |
| `--z-scrim` | 40 | Scrim |
| `--z-dialog` | 50 | Dialogs, drawer |
| `--z-toast` | 60 | Toasts |
| `--z-tooltip` | 70 | Tooltips |
| `--z-skiplink` | 80 | Skip link when focused |

---

## 10. Icons

**One library: Phosphor** (`@phosphor-icons/react`), weight `regular` everywhere; no `fill`, `bold` or `duotone` weights. In Server Components import from the package's SSR entry, `@phosphor-icons/react/ssr` (the export path of the installed version; D-25). Adding the package needs an ADR (CLAUDE.md dependency rule; see D-9).

**Sizes** (as `size` prop, in px): 14 inside badges and tags, 16 default (buttons, rows, inline), 20 navigation and empty states. Nothing else.

**Rules**

- Icons support text; they never replace it, except icon-only buttons in tight places (copy, close, collapse), which need an `aria-label` and a tooltip with the same text.
- An icon next to visible text is decorative: `aria-hidden="true"`.
- A meaningful icon without visible text gets a text alternative.
- Default color `icon`; inside a tone, use the tone's `-icon` color. Icons inherit `currentColor` otherwise.
- No decorative icons in headings, no icons in every table cell, no sparkles or robots for AI, no emoji anywhere.

**Icon map** (use these, not synonyms)

| Meaning | Phosphor icon |
|---|---|
| Inbox | `Tray` |
| Stats | `ChartBar` |
| Reports | `FileText` |
| Test email | `PaperPlaneTilt` |
| Sign out | `SignOut` |
| Open menu / close | `List` / `X` |
| Search / filter | `MagnifyingGlass` / `Funnel` |
| Back | `ArrowLeft` |
| Next / previous ticket | `CaretDown` / `CaretUp` |
| Table sort direction (ascending / descending) | `ArrowUp` / `ArrowDown` |
| Previous / next week (report) | none: text links "Previous week" / "Next week" |
| Collapse queue | `SidebarSimple` |
| Expand / collapse section | `CaretRight` (rotates 90° when open) |
| Received | `CircleDashed` |
| Processing | `CircleNotch` |
| Needs approval | `HandPalm` |
| Auto-approved | `SealCheck` |
| Approved / sent | `CheckCircle` |
| Rejected | `XCircle` |
| Failed | `WarningOctagon` |
| Money | `CurrencyCircleDollar` |
| Security | `ShieldWarning` |
| Draft checks | `ListChecks` |
| Context / info | `Info` |
| Warning (notice) | `Warning` |
| Field error | `WarningCircle` |
| Order | `Package` |
| Policy citation | `BookOpenText` |
| Queued / time | `Clock` |
| Retry | `ArrowClockwise` |
| Edit | `PencilSimple` |
| Copy | `Copy` |
| Keyboard shortcuts | `Keyboard` |
| Show / hide password | `Eye` / `EyeSlash` |
| Download | `DownloadSimple` |
| External link | `ArrowSquareOut` |

If an icon name above does not exist in the installed Phosphor version, pick the closest Phosphor icon and record it here.

---

## 11. Tailwind 4 token block (reference)

This is the specification of `web/app/globals.css` tokens, written as CSS for exactness. The frontend engineer transcribes it; values must match this file. Verify after transcription that `transparent`, `current` and `inherit` still work after `--color-*: initial` (they should; they are not theme colors).

```css
@import "tailwindcss";

:root {
  color-scheme: light;

  /* primitives: never referenced from components */
  --p-neutral-0: #FFFFFF;   --p-neutral-25: #FAFAF8;  --p-neutral-50: #F6F6F3;
  --p-neutral-100: #EEEEEA; --p-neutral-200: #DEDDD7; --p-neutral-300: #C9C7C0;
  --p-neutral-400: #A3A098; --p-neutral-450: #8C8981; --p-neutral-500: #7A776F;
  --p-neutral-600: #605D56; --p-neutral-700: #4A4843; --p-neutral-800: #2E2D2A;
  --p-neutral-900: #1C1B19;
  --p-petrol-50: #EEF6F7; --p-petrol-100: #D5EAEC; --p-petrol-200: #A9D3D8;
  --p-petrol-600: #136B78; --p-petrol-700: #0E5762; --p-petrol-800: #0B4650;
  --p-green-50: #EDF7EF;  --p-green-200: #B7DFC0;  --p-green-600: #23813F;  --p-green-700: #1D6B34;
  --p-amber-50: #FDF5E3;  --p-amber-200: #F0D592;  --p-amber-700: #9A6407;  --p-amber-800: #7A4E05;
  --p-orange-50: #FDF0E8; --p-orange-200: #F3C4A6; --p-orange-600: #C2521A; --p-orange-800: #8A3510;
  --p-red-50: #FCEDEC;    --p-red-200: #F1BDB8;    --p-red-600: #C0362C;    --p-red-700: #A3231B; --p-red-800: #86190F;
  --p-blue-50: #EDF3FB;   --p-blue-200: #BCD3F0;   --p-blue-600: #2F62A8;   --p-blue-700: #1F4F8F;
  --p-ochre-600: #A86A12; --p-plum-600: #7B4B94; --p-steel-600: #3F6BA6;
  --p-olive-600: #5F7425; --p-terracotta-600: #B04A35;

  /* layers */
  --z-base: 0; --z-sticky: 10; --z-topbar: 20; --z-popover: 30; --z-scrim: 40;
  --z-dialog: 50; --z-toast: 60; --z-tooltip: 70; --z-skiplink: 80;

  /* component sizes (section 8, D-24) */
  --size-dialog-sm: 27.5rem; --size-dialog-md: 35rem; --size-drawer: 17.5rem;
  --size-toast: 25rem; --size-aside: 17.5rem; --size-tooltip: 16rem; --size-chart: 12.5rem;

  /* motion durations (section 23) */
  --duration-fast: 120ms; --duration-base: 160ms; --duration-slow: 220ms; --duration-exit: 140ms;
}

@theme {
  --color-*: initial;
  --text-*: initial;
  --radius-*: initial;
  --shadow-*: initial;

  /* surfaces */
  --color-canvas: var(--p-neutral-50);
  --color-surface: var(--p-neutral-0);
  --color-surface-sunken: var(--p-neutral-50);
  --color-surface-hover: var(--p-neutral-50);
  --color-surface-hover-canvas: var(--p-neutral-100);
  --color-surface-selected: var(--p-petrol-50);
  --color-surface-inverse: var(--p-neutral-900);
  --color-skeleton: var(--p-neutral-100);
  --color-scrim: rgb(28 27 25 / 0.40);

  /* text and icons */
  --color-fg: var(--p-neutral-900);
  --color-fg-secondary: var(--p-neutral-700);
  --color-fg-tertiary: var(--p-neutral-600);
  --color-fg-disabled: var(--p-neutral-400);
  --color-fg-inverse: var(--p-neutral-0);
  --color-fg-accent: var(--p-petrol-700);
  --color-fg-on-accent-subtle: var(--p-petrol-800);
  --color-icon: var(--p-neutral-500);

  /* lines */
  --color-line: var(--p-neutral-200);
  --color-line-strong: var(--p-neutral-300);
  --color-line-control: var(--p-neutral-450);
  --color-focus: var(--p-petrol-600);

  /* accent */
  --color-accent: var(--p-petrol-600);
  --color-accent-hover: var(--p-petrol-700);
  --color-accent-pressed: var(--p-petrol-800);
  --color-accent-subtle: var(--p-petrol-50);
  --color-accent-muted: var(--p-petrol-100);

  /* tones */
  --color-success-fg: var(--p-green-700);   --color-success-icon: var(--p-green-600);
  --color-success-bg: var(--p-green-50);    --color-success-line: var(--p-green-200);
  --color-attention-fg: var(--p-amber-800); --color-attention-icon: var(--p-amber-700);
  --color-attention-bg: var(--p-amber-50);  --color-attention-line: var(--p-amber-200);
  --color-money-fg: var(--p-orange-800);    --color-money-icon: var(--p-orange-600);
  --color-money-bg: var(--p-orange-50);     --color-money-line: var(--p-orange-200);
  --color-danger-fg: var(--p-red-700);      --color-danger-icon: var(--p-red-600);
  --color-danger-bg: var(--p-red-50);       --color-danger-line: var(--p-red-200);
  --color-info-fg: var(--p-blue-700);       --color-info-icon: var(--p-blue-600);
  --color-info-bg: var(--p-blue-50);        --color-info-line: var(--p-blue-200);
  --color-neutral-fg: var(--p-neutral-700); --color-neutral-icon: var(--p-neutral-500);
  --color-neutral-bg: var(--p-neutral-100); --color-neutral-line: var(--p-neutral-200);
  --color-danger-solid: var(--p-red-700);   --color-danger-solid-hover: var(--p-red-800);
  --color-money-rule: var(--p-orange-600);  --color-danger-rule: var(--p-red-600);
  --color-attention-rule: var(--p-amber-700);

  /* confidence */
  --color-confidence-high: var(--p-petrol-600);
  --color-confidence-medium: var(--p-neutral-600);
  --color-confidence-low: var(--p-amber-700);
  --color-confidence-track: var(--p-neutral-200);
  --color-confidence-threshold: var(--p-neutral-900);

  /* data viz and categories */
  --color-viz-1: var(--p-petrol-600);  --color-viz-2: var(--p-ochre-600);
  --color-viz-3: var(--p-plum-600);    --color-viz-4: var(--p-steel-600);
  --color-viz-5: var(--p-olive-600);   --color-viz-6: var(--p-terracotta-600);
  --color-viz-grid: var(--p-neutral-200); --color-viz-axis: var(--p-neutral-500);
  --color-cat-order-status: var(--p-steel-600);
  --color-cat-refund: var(--p-terracotta-600);
  --color-cat-return: var(--p-ochre-600);
  --color-cat-product-question: var(--p-petrol-600);
  --color-cat-complaint: var(--p-plum-600);
  --color-cat-other: var(--p-neutral-500);
  --color-cat-unclassified: var(--p-neutral-500);

  /* type */
  --text-caption: 0.75rem;   --text-caption--line-height: 1rem;
  --text-small: 0.8125rem;   --text-small--line-height: 1.125rem;
  --text-body: 0.875rem;     --text-body--line-height: 1.25rem;
  --text-prose: 1rem;        --text-prose--line-height: 1.625rem;
  --text-heading: 1rem;      --text-heading--line-height: 1.5rem;    --text-heading--font-weight: 600;
  --text-title: 1.125rem;    --text-title--line-height: 1.625rem;    --text-title--font-weight: 600;  --text-title--letter-spacing: -0.005em;
  --text-page: 1.25rem;      --text-page--line-height: 1.75rem;      --text-page--font-weight: 600;   --text-page--letter-spacing: -0.01em;
  --text-metric: 1.5rem;     --text-metric--line-height: 2rem;       --text-metric--font-weight: 500; --text-metric--letter-spacing: -0.01em;

  /* radius */
  --radius-xs: 2px; --radius-sm: 4px; --radius-md: 6px; --radius-lg: 8px; --radius-full: 9999px;

  /* shadows */
  --shadow-popover: 0 1px 2px rgb(28 27 25 / 0.06), 0 4px 12px rgb(28 27 25 / 0.10);
  --shadow-dialog: 0 2px 4px rgb(28 27 25 / 0.06), 0 16px 40px rgb(28 27 25 / 0.18);

  /* spacing: default --spacing (0.25rem) is kept; named sizes */
  --spacing-sidebar: 14rem;  --spacing-queue: 24rem;  --spacing-queue-wide: 26.25rem;
  --spacing-rail: 20rem;     --spacing-topbar: 3.5rem; --spacing-row: 2.25rem;
  --spacing-control-sm: 1.75rem; --spacing-control: 2rem; --spacing-control-lg: 2.5rem;
  --spacing-touch: 2.75rem;

  /* containers (defaults kept; these are added) */
  --container-auth: 22.5rem; --container-form: 36rem; --container-reading: 42rem;
  --container-split: 60rem;  --container-page: 80rem;

  /* breakpoints: Tailwind defaults except 2xl, moved to 1440 px */
  --breakpoint-2xl: 90rem;

  /* easing */
  --ease-out: cubic-bezier(0.2, 0, 0, 1);
  --ease-in: cubic-bezier(0.4, 0, 1, 1);
  --ease-standard: cubic-bezier(0.2, 0, 0.2, 1);
}

@theme inline {
  --font-sans: var(--font-plex-sans), ui-sans-serif, system-ui, sans-serif;
  --font-mono: var(--font-plex-mono), ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
```

Base layer rules to add with it: `body` uses `bg-canvas text-fg font-sans text-body`; `button, [role="button"], a, summary, label[for], select` get `cursor: pointer` (Tailwind 4 sets `cursor: default` on buttons); disabled controls get `cursor: not-allowed`; `:focus-visible` gets the outline in section 22.2; `html` gets `scroll-padding-top` and `scroll-padding-bottom` equal to sticky bar heights.

---

## 12. Navigation and layout

### 12.1 App shell

- **>= 1024 px:** fixed left sidebar (`w-sidebar`, 224 px) on `canvas`, 1 px `line` on its right edge. Top: wordmark (links to /inbox). Then nav items (icon 20 + label, 36 px high, 8 px radius-md hover on `surface-hover-canvas`). Current item: `surface-selected` background, `fg-on-accent-subtle` text at weight 500, 2 px accent bar on the left, `aria-current="page"`. The Inbox item shows the count of tickets needing approval as plain tabular text on the right ("4"), with an accessible name like "Inbox, 4 need approval" (from `GET /tickets/summary`, `by_status.awaiting_approval`; see G-1). When `replies_failed + replies_stuck > 0`, a one-line compact danger notice (14.14) sits at the top of the queue (D-38, D-45). Visible text: "{n} replies not sent." followed by the underlined link "Show all tickets" (`view=all`); singular "1 reply not sent." The rest of the sentence is visually hidden but read by screen readers: " Their tickets are marked “Send failed” in the queue." In the All view the link is omitted and the visible text is "{n} replies not sent. Look for “Send failed”." It must fit one line in the 384 px queue; if it ever does not, the text wraps (never truncates). Rows show the "Send failed" badge from `reply_status` (now on list rows). When a reply-status filter exists (G-4), the link goes to that filter instead. Bottom: a divider, the display name (small, `fg-secondary`) and a "Sign out" ghost button with `SignOut` icon, spatially separated from the nav items.
- **< 1024 px:** sticky top bar (`h-topbar`, 56 px, `surface`, bottom border) with a menu button (`List`, label "Menu"), the wordmark, and on ticket pages a back link. The menu opens a left drawer (280 px, max 85 vw) containing the same nav and sign-out; it is a modal dialog (focus trapped, Esc closes, focus returns to the menu button).
- **Demo banner** (only when the web server runs with `DEMO_MODE=true`, D-28): a 32 px strip above everything, `neutral-bg` background, `fg-secondary` small text. Exact copy (D-49, replacing D-48's), chosen by what the **API** reports in `GET /dashboard/config`, because the API is what enforces it:
  - API `demo_mode = true` and `demo_reset_at` set: at >= 768 px "Public demo with sample data. Replies are never emailed, and all tickets reset every day at {HH:MM} UTC. Anyone with the password shown on the sign-in page can make changes."; below 768 px "Public demo: no emails, resets daily at {HH:MM} UTC." `{HH:MM}` is the UTC time of day of `demo_reset_at` (24-hour, e.g. "03:00"), never a hard-coded hour.
  - API `demo_mode = true` but `demo_reset_at` null: same copy without the reset clause: at >= 768 px "Public demo with sample data. Replies are never emailed. Anyone with the password shown on the sign-in page can make changes."; below 768 px "Public demo: replies are never emailed."
  - Web `DEMO_MODE` on but API `demo_mode` false or the config unreadable (a misconfigured deployment; D-51 replaces D-48's copy here, because the sign-in page withholds the password in exactly this state, D-50): the strip switches to the **attention** tone (`attention-bg`, `attention-fg` text, 16 px `Warning` icon in `attention-icon`, `aria-hidden`; same height, grow and no-dismiss rules). At >= 768 px "Demo mode is not confirmed by the API, so approved replies to email tickets may be sent to customers."; below 768 px "Demo not confirmed: replies may be emailed." It claims no sample data, reset or password: none of them is known in this state. Only signed-in operators see it; they are the people who can fix the deployment.
  
  The strip is at least 32 px high and grows if the text wraps (`--banner-height` must follow the real height). It is not dismissible and it is a plain region, not a live region.
- **Main** is `<main id="main">`; a "Skip to main content" link is the first focusable element. On queue routes a second skip link, "Skip to ticket", targets the detail pane.

### 12.2 Queue + detail (split pane)

| Width | `/inbox` | `/tickets/[id]` |
|---|---|---|
| < 1280 px | Queue list fills main | Detail fills main; "Inbox" back link restores the queue with its filters |
| 1280 to 1439 px | Queue (`w-queue`, 384 px) + empty detail placeholder | Queue (384 px) + detail |
| >= 1440 px | Queue (`w-queue-wide`, 420 px) + placeholder | Queue (420 px) + detail |

- The queue and the detail scroll independently (each is its own scroll container, `h-dvh` minus banner). The page itself does not scroll at >= 1280 px. Below 1280 px only the page scrolls (no nested scroll regions).
- At >= 1280 px the queue can be collapsed with a `SidebarSimple` icon button in the queue header ("Hide queue" / "Show queue", `aria-expanded`, shortcut `[`). The choice persists in `localStorage`.
- The empty placeholder (inbox at >= 1280 with nothing selected): centered `fg-tertiary` text "Select a ticket to see the email, the AI draft and its evidence." plus the shortcut hint "`j` / `k` to move through the queue".

### 12.3 Ticket detail internal layout

The detail is a container (`@container`). Content order is fixed; only placement changes.

- **Below `--container-split` (960 px container width): one column**, max width `--container-reading` for reading blocks, 24 px between sections:
  1. Header
  2. Approval slip (awaiting approval) or decision record (decided)
  3. Customer email
  4. AI analysis (category, confidence, intent, decision summary)
  5. Order
  6. Draft or final reply, with policies cited directly below it
  7. Reply delivery
  8. Cost and usage (collapsed)
  9. Agent steps (collapsed)
  10. Sticky decision bar (awaiting approval only)
- **At or above 960 px container width: two columns.** Main column (flexible, max `--container-reading`): 1, 2, 3, 6 (reply only), 7, 10. Evidence rail (`w-rail`, 320 px, left border `line`, 24 px padding): 4, 5, policies cited, 8, 9. The rail scrolls with the pane (not independently).

In practice: two columns at >= 1280 px whenever the queue is collapsed (container 1056 px or more), and on very wide screens; one column with the queue open at 1280 and 1440 px (672 and 796 px containers) and at 1024 to 1279 px (800 px container).

### 12.4 Stats, reports, test email

Single scrolling page on `canvas`, content max width `--container-page`, page gutter per section 8. Page header: h1 (`text-page`), one line of context (`text-small`, `fg-tertiary`), page-level controls on the right (wrap below on < 768 px).

---

## 13. Breakpoints and responsive behaviour

Breakpoints (Tailwind 4, mobile-first): `sm` 640, `md` 768, `lg` 1024, `xl` 1280, `2xl` **1440** (changed from 1536). Container query `@split` at 960 px for the ticket detail.

The four review widths:

| | 375 px | 768 px | 1280 px | 1440 px |
|---|---|---|---|---|
| Shell | Top bar + drawer | Top bar + drawer | Sidebar 224 | Sidebar 224 |
| Inbox | Full-width list; view selector is a native `<select>` labelled "View"; search full width; category filter inside a "Filters" disclosure | Full-width list; view tabs as a segmented link row (wraps to two lines if needed, never scrolls sideways); search + category inline | Queue 384 + placeholder; tabs wrap inside the queue header (two rows) | Queue 420 + placeholder |
| Ticket | One column; sticky decision bar at the bottom of the viewport (safe-area padding); "Inbox" back link in the top bar | One column, reading width 672 centered in main | Queue + one-column detail (672 px container) | Queue + one-column detail (796 px container); two columns when the queue is collapsed |
| Stats | KPI strip 2 per row; charts stacked; tables scroll horizontally inside their own container with the first column sticky | KPI strip 3 per row; charts stacked | KPI strip 4 per row; charts 2 per row | Same as 1280 with more room |
| Reports list | List rows (week, state, generated) | Table | Table | Table |
| Report detail | Sections stacked | Sections stacked | KPI strip 4 per row; charts 2 per row | Same |
| Test email | Full-width form, inputs 16 px | Form max 576 | Form max 576 beside a 280 px "What happens next" aside | Same |
| Sign-in | Panel full width with 16 px gutters | Centered 360 px panel | Same | Same |

Rules for every width: no horizontal page scroll at 320 px and up (WCAG 1.4.10 reflow; data tables may scroll inside their own container); text resizes to 200% without loss; landscape phones work (the sticky decision bar must not cover more than 25% of the viewport height; below 480 px viewport height it stops being sticky).

---

## 14. Shared components

Each spec lists anatomy, states and accessibility. Visual values come only from tokens.

### 14.1 Badge (status)

- **Anatomy:** 14 px icon + caption text (weight 500), 20 px high, padding 2/6, `radius-sm`, background `{tone}-bg`, text `{tone}-fg`, icon `{tone}-icon`, 1 px border `{tone}-line` (keeps the shape visible in forced-colors mode).
- Always icon **and** text. Never wraps (`white-space: nowrap`); labels are short by design.
- Not interactive. Status changes on the ticket page are announced by the shell's status region (14.12), not by the badge.

### 14.2 Tag (neutral label)

For category, source and small facts ("Test", "Mock model"). Caption text, `fg-secondary`, 1 px `line` border, no fill, `radius-sm`, 20 px high. No icon unless listed in section 16.

### 14.3 Risk tag

The compact form of an approval-reason group shown in queue rows: "Money" (`money` tone, `CurrencyCircleDollar`) and "Security" (`danger` tone, `ShieldWarning`). Same anatomy as a badge. A row shows at most these two; the full reasons are on the ticket.

### 14.4 Button

| Variant | Fill | Text | Border | Use |
|---|---|---|---|---|
| Primary | `accent` (hover `accent-hover`, pressed `accent-pressed`) | `fg-inverse` | none | The one main action per screen or panel |
| Secondary | `surface` (hover `surface-hover`) | `fg` | `line-control` | Other actions |
| Ghost | transparent (hover `surface-hover` or `surface-hover-canvas`) | `fg-secondary` | none | Toolbar and low-emphasis actions |
| Danger | `danger-solid` (hover `danger-solid-hover`) | `fg-inverse` | none | Confirming a destructive action inside a dialog only |
| Danger secondary | `surface` | `danger-fg` | `line-control` | "Reject" in the decision bar |
| Link | none | `fg-accent`, **always underlined** (1 px, `underline-offset: 2px`; hover thickens to 2 px) | none | Any text link: inside sentences, notices, helper text, empty states, error summaries, table cells, standalone text links (D-44) |

- **Sizes:** sm 28 px (`h-control-sm`, text-small), md 32 px (default), lg 40 px (sign-in, mobile decision bar). On coarse pointers all sizes are at least 44 px high.
- Text: body weight 500, sentence case, a verb ("Approve and send", not "OK"). Icon (16) before the label only when it helps recognition.
- **Loading:** the label stays, a 16 px `CircleNotch` replaces the leading icon (or is added), the button gets `aria-busy="true"` and `aria-disabled="true"`, clicks are ignored, width does not change.
- **Disabled:** native `disabled`, `fg-disabled` text, `line` border, no hover, `cursor: not-allowed`. Prefer explaining why something is unavailable over disabling silently (for example "Retry is possible 15 minutes after sending started").
- Press feedback is a color change within 100 ms; no scale transforms.
- Keyboard hint: where a shortcut exists, the button's tooltip and (at >= 1280 px) a trailing `Kbd` show it.

### 14.5 Kbd

Inline key cap: Plex Mono caption, `neutral-bg` fill, 1 px `line-strong` border, `radius-xs`, padding 0/4. Hidden from assistive tech when it repeats a visible label (`aria-hidden`), because the shortcut is also given in `aria-keyshortcuts`.

### 14.6 Approval slip (signature component)

Shown at the top of an awaiting-approval ticket, and in a collapsed "Why this needed approval" form on decided tickets that had reasons.

- **Container:** `surface`, 1 px `line` border, `radius-lg`, 4 px left rule colored by the highest-risk group present: security → `danger-rule`; else money → `money-rule`; else `attention-rule`. Padding 16 (24 at >= 1280).
- **Heading (h2, `text-heading`):** "Needs your approval".
- **Lead sentence (`text-body`, `fg`)**, chosen by the highest group:
  - Security: "Security check: read the customer's email carefully. It may try to manipulate the AI or ask for sensitive data."
  - Money: "Money is involved. This reply cannot be sent without your decision."
  - Otherwise: "The AI could not send this reply on its own. Check it before it goes out."
- **Reason groups**, in order Security, Money, Draft checks, Context. Each group: a group label with its icon in the tone color (`text-small` weight 600, e.g. "Money"), then a list of reasons: label (`text-body` weight 500) and explanation (`text-small`, `fg-secondary`). Labels and explanations come from the table in section 16.3. Within a group, reasons follow the row order of that table (most serious first), not the API's order. Groups with no reasons are omitted.
- **Money facts band** (money group present and an order exists): order total, financial status, and any previous refunds, e.g. "Order #1042 · Paid · Total €84.00 · Refunded so far €0.00", tabular figures, from `order_snapshot`. Shown as a money-tinted band: `money-bg` fill, `money-fg` text (7.24:1), `radius-md`, 8/12 padding; the same band appears in the money dialog (D-28).
- The slip is not interactive except an optional "Jump to draft" link on mobile.
- It must read sensibly to a screen reader in order: heading, lead, groups as lists.

### 14.7 Decision bar

Sticky at the bottom of the detail pane (at >= 1024 px) or of the viewport (< 1024 px), `surface` with a 1 px top border, 12/16 padding, `z-(--z-sticky)`. Only on awaiting-approval tickets.

- **Left group:** primary button, then "Edit reply" (secondary, `PencilSimple`).
- **Right group** (pushed right with auto margin, at least 16 px from the others): "Reject…" (danger secondary, `XCircle`).
- **Primary label:**
  - "Approve and send" for email tickets (`source = n8n`).
  - "Approve" plus helper text "Test ticket: the reply will not be emailed" for `test_form`, `demo` and `eval` tickets.
  - In demo mode (API `demo_mode = true`), `n8n` tickets also get "Approve" (never "…and send"), with helper text "Demo: the reply will not be emailed" (D-49). The same applies to the quick-approve dialog (title "Approve this reply?", line "Demo: nothing is emailed.") and the money dialog's confirm button ("Approve", or "Save edited reply" in edit mode).
  - "Review and approve…" for money-related tickets (opens the money dialog, 15.6).
- In edit mode the bar becomes: "Send edited reply" (primary; money tickets: "Review and send…"), "Cancel edit" (secondary). Reject stays available. In demo mode (n8n tickets): "Save edited reply" (money tickets: "Review and save…", the ellipsis because the money dialog follows) (D-50).
- The page reserves bottom padding equal to the bar height, and `scroll-padding-bottom` is set, so the bar never hides focused content (WCAG 2.4.11).

### 14.8 Queue row

A link (`<a>`) inside a list item; the whole row is the target.

- **Line 1:** customer name (or email if no name), weight 500, truncates; on the right, relative time (`text-caption`, `fg-tertiary`, `<time datetime>` with the absolute time in `title`). In the Needs approval view the time reads "Waiting 2 h" (since `received_at`).
- **Line 2:** subject, `text-small`, `fg-secondary`, one line, truncates.
- **Line 3** (one line, D-46), in this order: status badge (omitted in single-status views where it is redundant, except Failed), risk tags, "Send failed" badge when the reply failed, then the text metadata: order number in mono ("#1042"), confidence (caption, tabular, "72%"; low band adds the word "Low" in `attention-fg`), category text last (caption, `fg-tertiary`, e.g. "Refund").
  - Overflow: badges and the order number never shrink; confidence never shrinks; the **category text truncates first** with an ellipsis (`min-width: 0`, `truncate`), and its full value stays in the row's accessible name and on the ticket. If it would shrink below about 4 characters, it is hidden instead of showing "R…".
  - Only if the badges alone are wider than the row (four badges in a narrow queue) does line 3 wrap, and then the badges wrap as whole badges (chip-collection-reflow), never clipped.
  - When the badges fit alone but not together with the order number and confidence (D-47), the badges wrap as whole badges inside their own group, and the order number and confidence stay together on the right of the first line, beside the badges. The order number never drops to a line of its own. The category is hidden when its space falls below 2.5rem (container query); its full value stays in the row's accessible name.
- Padding 12/16, 1 px bottom `line`. Hover `surface-hover`. Selected: `surface-selected` + 2 px accent left bar + `aria-current="page"`. Focus: outline (inset by 2 px so it is not clipped by the scroll container).
- Accessible name is the visible text in order; risk tags are part of it ("Money").

### 14.9 KPI strip

One bordered `surface` panel divided into equal cells by 1 px `line` dividers (not separate cards). Each cell: label (`text-small`, `fg-secondary`), value (`text-metric`, tabular), context line (`text-small`, `fg-tertiary`, e.g. "of 42 decided" or "p95 6 h 10 min"). Null values show "No data" in `fg-tertiary` (never 0 or 0%). Lower-bound costs show "at least $0.12" with the context "2 calls had no known price".

### 14.10 Section and disclosure

- A section is a `<section>` with an h2/h3 (`text-heading`) and optional right-aligned actions. Sections are separated by space (24 px) and, inside panels, by 1 px `line` dividers. No card-in-card.
- Collapsible sections ("Cost and usage", "Agent steps", long policy text, long customer emails) use a button with `aria-expanded` and `aria-controls` and a `CaretRight` icon that rotates. Native `<details>` is acceptable where styling allows.

### 14.11 Toast

Bottom right at >= 768 px (24 px from the edges), bottom center above the decision bar on < 768 px. `surface`, 1 px `line`, `radius-lg`, `shadow-popover`, 12/16 padding, max width 400 px. Icon in tone color + one sentence + optional action link + close button ("Dismiss"). Auto-dismiss after 5 s, paused while hovered or focused; at most 3 stacked. Toasts never take focus and never hold the only way to do something (every toast action also exists on the page). They are announced through the shell status region.

### 14.12 Status region (one per app)

A single visually hidden `role="status"` (`aria-live="polite"`, `aria-atomic="true"`) in the shell. All async announcements go through it as full sentences: "Ticket approved. The reply is queued for sending.", "3 new tickets in the queue.", "Ticket processed: needs approval." Errors that block a task use `role="alert"` next to the failed control instead.

### 14.13 Tooltip

Only for icon-only buttons, truncated text and shortcut hints. Appears on hover after 400 ms and immediately on keyboard focus; dismissible with Esc; never contains interactive content or information that exists nowhere else. `surface-inverse` fill, `fg-inverse` caption text, `radius-sm`, `shadow-popover`, max width `--size-tooltip` (256 px).

### 14.14 Notice (inline banner)

Page- or section-level message: `{tone}-bg`, 1 px `{tone}-line` border, 4 px left rule in `{tone}-icon`, icon + title (weight 600) + one or two sentences + optional action. Used for: test-ticket explanation, "policy changed since draft", outdated report, processing failed, demo access on sign-in.

**Compact variant** (D-45), for one-line status messages in narrow columns (the failed-replies notice in the queue): no title, 16 px icon, `text-small`, padding 6/12 (`py-1.5 px-3`), 1 px `{tone}-line` border, `radius-md`, no 4 px rule. One sentence plus at most one underlined link on the same line. Target height 32 px.

### 14.15 Segmented control

For small exclusive choices that change the page (stats window, chart/table toggle). A row of buttons (or links when they change the URL) inside a 1 px `line-control` border, `radius-md`, 28 to 32 px high. Selected segment: `accent-muted` fill, `fg-on-accent-subtle` text, weight 500, `aria-pressed="true"` (buttons) or `aria-current="page"` (links).

### 14.16 Skeleton

Static blocks in `skeleton` color with `radius-sm`, shaped like the content they replace (same heights as real rows, so nothing jumps). Optional opacity pulse (1.6 s, 1 → 0.6), off under reduced motion. Containers being loaded get `aria-busy="true"`; one visually hidden "Loading tickets" text per region.

---

## 15. Tables, filters, forms, buttons, dialogs

### 15.1 Tables

Used for: stats per model, reports list (>= 768 px), report sections (delivery, models, approval counts), chart table alternatives.

- `<table>` with `<caption>` (visible as the section heading or visually hidden if a heading already names it), `<th scope="col">`.
- Header: `text-caption` weight 500, `fg-secondary`, sentence case, 1 px `line-strong` bottom border, `surface` background, sticky inside its scroll container.
- Rows: 36 px (`h-row`; 44 px on coarse pointers), 1 px `line` dividers, no zebra striping. Numbers right-aligned and tabular; units in the header ("Cost (USD)", "p50 latency (ms)") rather than in every cell.
- Clickable rows (reports list): the first cell holds the link; the row gets hover `surface-hover`; the link's focus outline is visible.
- Sorting (only where it helps: the models table): the header is a button; `aria-sort` on the `th`; an `ArrowUp` / `ArrowDown` icon (14 px, `aria-hidden`) shows direction on the sorted column only.
- Overflow: wrap the table in a scroll container (`overflow-x: auto`, `tabindex="0"`, `role="region"`, `aria-label` naming the table) with the first column sticky. Never let a table widen the page.
- Missing values: "No data" (`fg-tertiary`), never blank or 0.

### 15.2 Filters (inbox)

- **View:** segmented link row ("Needs approval", "All", "Processing", "Auto-approved", "Approved", "Rejected", "Failed") with `aria-current="page"` on the active one. Below 768 px: a native `<select>` labelled "View". Changing the view updates the URL and resets the list scroll.
- **Category:** native `<select>` labelled "Category" with "All categories" plus the six categories (labels from 16.4).
- **Search:** `type="search"`, label "Search subject or email" (visible label at >= 768 px, visually hidden with a `MagnifyingGlass` icon below that), max 200 characters, updates after 300 ms of no typing or on Enter, shortcut `/`.
- **Layout in the queue column at >= 1280 px (D-45):** search and category sit on **one row**, each taking half the width (`basis-1/2`, 8 px gap), with visible labels above them: "Search" (the input's accessible name stays "Search subject or email": the visible word starts the name, so label-in-name holds; placeholder "Subject or email") and "Category". The selected category value must stay fully readable at 172 px ("Product question" is the longest). At 768 to 1279 px the existing full-width layout stays.
- **Active filter summary** under the controls when anything besides the default view is set: "Showing 12 tickets · Refund · “mug”" plus a "Clear filters" link button. The count reflects loaded items ("Showing 25 so far") until the last page is reached.
- **Pagination:** cursor based. A "Load more" secondary button at the end of the list; after loading, focus stays on the button (or moves to the first new row when activated by keyboard) and the status region says "25 more tickets loaded".
- **New tickets** (from polling) never reorder the list under the cursor: a "3 new tickets · Show" button appears at the top of the list.

### 15.3 Forms

- Label above each field (`text-body` weight 500, `fg`). Helper text below the label or the field (`text-small`, `fg-secondary`), linked with `aria-describedby`.
- **Required and optional:** forms state "All fields are required unless marked (optional)." and optional fields carry "(optional)" in the label (see D-12).
- **Inputs:** 32 px high on fine pointers (40 px on sign-in, 44 px on coarse pointers), `surface`, 1 px `line-control`, `radius-md`, 8/12 padding, `text-body` (`text-prose` below 768 px). Hover border `fg-tertiary`. Focus: outline per 22.2 (the border does not change, so there is no layout shift). Placeholder text is never the only label and uses `fg-tertiary`.
- **Textareas:** same styling, `text-prose` for reply editing and test messages, resize vertical, a live character count for fields with limits ("1,204 / 10,000"), announced only when within 10% of the limit.
- **Validation (D-37):** before the first submit, fields are not validated on blur, so no error line can appear and push the submit button away from the pointer. Every submit validates all fields and shows the error summary (more than one error) or focuses the single invalid field. After the first submit, invalid fields re-validate on blur and clear their error as soon as the input becomes valid. Error: `aria-invalid="true"`, border `danger-icon`, message below the field in `danger-fg` with a 16 px `WarningCircle`, linked via `aria-describedby`, stating cause and fix ("Enter an email address like name@example.com").
- **Error summary** after a failed submit with more than one error: a danger notice at the top of the form, heading "There is a problem", a list of links to each invalid field, `tabindex="-1"`, and focus moves to it. With one error, focus moves to that field. Inline errors stay.
- **Submit:** the submit button shows the loading state; the whole form is not disabled (users can still read it). Double submit is prevented.
- **Autofill and paste:** never blocked. Use the right `type`, `autocomplete` and `inputmode`.
- **Unsaved changes:** the reply editor and the test form warn before leaving with unsaved text (in-app navigation: a confirm dialog; tab close: `beforeunload`). The reply editor also keeps a draft in `sessionStorage` per ticket.

### 15.3a Links (D-44)

WCAG 1.4.1: a link must not be told apart from the text around it by color alone. Rule: **every link styled as text is underlined at rest**, not only on hover (1 px underline, `underline-offset: 2px`, `fg-accent`; hover and focus keep the underline and thicken it to 2 px; the focus outline still applies). This covers links in sentences and notices ("Show all tickets"), helper text, empty states, error summary items, toasts, table cells (report weeks, failed ticket ids), and standalone text links such as "Previous week" / "Next week".

Links that may stay un-underlined, because their container already says "this is navigation" and they never sit inside running text:
- sidebar and drawer navigation items, and the wordmark;
- queue rows (the whole row is the link);
- view tabs and other segmented links (14.15);
- button-styled links (`ButtonLink`, any 14.4 variant other than Link);
- back links that start with an `ArrowLeft` icon at the top of a page ("Inbox", "All reports").

Anything else that looks like a link gets the underline. A shared `linkClasses` (or equivalent) therefore includes the underline by default; an un-underlined variant may be used only in the contexts above.

### 15.4 Buttons

See 14.4. One primary button per view or dialog. Destructive confirmations use Danger inside dialogs only. Button groups have 8 px gaps; destructive actions are separated from the rest.

### 15.5 Dialogs (general)

- Native `<dialog>` opened with `showModal()` (gives focus trapping, Esc and the top layer without a dependency), or an equivalent with `role="dialog"`, `aria-modal="true"`, `aria-labelledby` (title) and `aria-describedby` (body).
- Size: small 440 px, medium 560 px; max height 85 dvh with the body scrolling; 16 px margin on small screens. `surface`, `radius-lg`, `shadow-dialog`, scrim `color-scrim`.
- Anatomy: title (`text-title`), body, footer with buttons right-aligned (Cancel left of the confirm button). A close button (`X`, "Close") in the corner.
- Esc and Cancel close it; clicking the scrim closes it only when no input has been changed. Focus returns to the element that opened it.
- Initial focus is set per dialog (below). Confirm buttons name the action.

### 15.6 The decision dialogs

| Dialog | Opens from | Title | Body | Buttons | Initial focus |
|---|---|---|---|---|---|
| Quick approve | `a` on a ticket without money reasons | "Approve and send this reply?" (or "Approve this reply?" for test tickets) | Recipient ("To: jane@example.com") and one line: "The reply is queued and sent by the outbox." / "Test ticket: nothing is emailed." | Cancel · **Approve and send** | Approve button, so `a` then Enter is a fast path |
| Money approve | Primary button or `a` on a money ticket | "Approve a reply that involves money?" | The money reasons (labels and explanations), the money facts row (14.6), the instruction "Check that every amount and promise in the reply matches the order and the policy." If `draft_promises_money` is present: a required checkbox "I have checked the promise of money in this reply and it is intended." The confirm button is disabled (with the reason shown) until it is ticked. Optional note field "Note for the record (optional)" **only when approving the draft as is**. When sending an edited reply, the dialog has no note field: it shows the note already typed in the editor as read-only text ("Your note: …"), or nothing if it is empty; the note is changed in the editor (D-29). In demo mode (API `demo_mode = true`, `n8n` ticket) the body ends, directly above the buttons, with the same line as the quick dialog: "Demo: nothing is emailed." (D-52); test tickets end with "Test ticket: nothing is emailed." | Cancel · **Approve and send** (or "Send edited reply"; demo: "Approve" / "Save edited reply", test tickets: "Approve" / "Send edited reply", D-49) | Dialog title (so Enter does not confirm by accident) |
| Reject | "Reject…" or `r` | "Reject this draft?" | "No reply will be sent. If the customer still needs an answer, write to them from your mailbox." Textarea "Reason (optional)", helper "Saved with the ticket." | Cancel · **Reject draft** (danger) | Reason field |
| Retry a stuck reply | "Retry sending" when `reply_status = sending` | "Retry a reply that may have been sent?" | "Sending started more than 15 minutes ago and never finished. The customer may already have this reply; retrying can send it twice." | Cancel · **Retry sending** | Cancel |
| Discard edits | Leaving edit mode or the page with unsaved reply text | "Discard your edits?" | "Your changes to the reply will be lost." | Keep editing · **Discard** (danger) | Keep editing |

Retrying a **failed** reply needs no dialog (nothing reached the customer).

---

## 16. Ticket, approval and reply states

### 16.1 Ticket status (`TicketStatus`)

| API value | Label | Tone | Icon | Meaning shown to the user (tooltip and detail) |
|---|---|---|---|---|
| `received` | Received | neutral | `CircleDashed` | Stored; the agent has not started yet. |
| `processing` | Processing | info | `CircleNotch` (static in lists; rotates only in the ticket header when motion is allowed) | The agent is classifying, looking up the order and drafting. |
| `awaiting_approval` | Needs approval | attention | `HandPalm` | A person must approve, edit or reject the draft. |
| `auto_approved` | Auto-approved | success | `SealCheck` | Every safety check passed and the reply was composed from verified order or FAQ facts. |
| `approved` | Approved (or "Approved with edits" when `decision_action = edit`) | success | `CheckCircle` | A person approved the reply. |
| `rejected` | Rejected | neutral | `XCircle` | A person rejected the draft; no reply is sent. |
| `failed` | Failed | danger | `WarningOctagon` | Processing failed; see the error on the ticket. |

### 16.2 Reply delivery (`ReplyStatus`)

| API value | Label | Tone | Icon | Shown as |
|---|---|---|---|---|
| `none` | Not emailed | neutral | none | Non-email sources: "Test ticket: replies are never emailed." Rejected: "No reply was sent." Processing failed: "Nothing was sent: processing failed." Email ticket still undecided (awaiting approval): "Nothing is sent until a person approves the draft." (D-28); in demo mode instead: "Demo: replies are never emailed, even after approval." **Approved or auto-approved email ticket with `reply_error` set** (the API stored why it did not send; today only demo mode, D-49): label "Not emailed", tone neutral, `Info` icon; text "Not emailed: this public demo never sends replies." when API `demo_mode = true`, otherwise "Not emailed: {reply_error}", where a leading "not emailed:" in `reply_error` (case-insensitive, with the whitespace after it) is removed first so the label is not doubled; if nothing is left, the text is "Not emailed." (D-50). No retry button in either case (the API refuses retries in demo mode with 409). |
| `pending` | Queued | neutral | `Clock` | "Queued for sending" |
| `sending` | Sending | info | `PaperPlaneTilt` | "Sending since 14:05"; after 15 minutes from `reply_claimed_at`: attention tone, "Sending has not finished for 18 minutes" + "Retry sending…" |
| `sent` | Sent | success | `CheckCircle` | "Sent 12 Dec, 14:06" |
| `failed` | Send failed | danger | `WarningCircle` | `reply_error` text + "Retry sending" (primary within the delivery section) |

### 16.3 Approval reasons (`ApprovalReason`)

Labels and explanations are fixed copy (the API sends codes only; see gap G-9). Group decides tone and icon.

| Code | Group | Label | Explanation |
|---|---|---|---|
| `prompt_injection_suspected` | Security | Possible prompt injection | The email contains text that tries to give the AI instructions. Treat its requests with suspicion. |
| `credential_language` | Security | Credentials mentioned | Passwords, card numbers, log-ins or account verification appear in the email or the draft. |
| `mixed_script` | Security | Mixed alphabets | A word mixes Latin letters with Cyrillic or Greek ones, a common disguise trick. |
| `order_email_mismatch` | Security | Order belongs to another email | The order number in the email belongs to a different customer address. |
| `refund_request` | Money | Refund request | The email was classified as a refund request. |
| `money_in_ticket` | Money | Money in the email | The customer mentions refunds, discounts, credits or amounts. |
| `money_in_draft` | Money | Money in the draft | The draft reply mentions refunds, discounts, credits or amounts. |
| `draft_promises_money` | Money | Draft promises money | The draft reads like a promise of a refund, discount or credit. Approve only if that promise is intended. |
| `model_written_reply` | Draft checks | Written by the AI model | No reply could be composed from verified facts alone, so only a person may send this draft. |
| `no_citations` | Draft checks | No policy cited | The draft is not grounded in any store policy. |
| `invalid_citations` | Draft checks | Invalid citations | The draft cites policy passages that the search did not return. |
| `draft_unverified_content` | Draft checks | Unverified details in the draft | A link, contact detail or number in the draft does not come from the order or the cited policies. |
| `unrecognized_request` | Draft checks | Part of the email is unanswered | Something the customer asks is not covered by the reply. |
| `low_confidence` | Draft checks | Low confidence | The AI is not sure about the category (below the 85% auto-approve threshold). |
| `non_english` | Draft checks | Not in English | The email does not look like English; the automatic checks are tuned for English. |
| `complaint` | Context | Complaint | Classified as a complaint, or the email uses complaint language. |
| `order_not_found` | Context | Order not found | The email names an order number that does not exist. |
| `delivery_overdue` | Context | Delivery overdue | The parcel is well past its estimated delivery date. |
| `category_not_auto_approvable` | Context | Always reviewed | Returns and "other" requests always get a person's review. |

Group tone and icon: Security → `danger`, `ShieldWarning`; Money → `money`, `CurrencyCircleDollar`; Draft checks → `neutral`, `ListChecks`; Context → `neutral`, `Info`.

**Money-related ticket (UI rule):** `category = refund` **or** any reason in the Money group. **Security-flagged ticket:** any reason in the Security group. These drive the risk tags, the slip's rule color and the money dialog. The API enforces approval regardless; the UI only explains it.

### 16.4 Categories and sources

| Category | Label | | Source | Tag |
|---|---|---|---|---|
| `order_status` | Order status | | `n8n` | Email |
| `refund` | Refund | | `test_form` | Test |
| `return` | Return | | `demo` | Demo |
| `product_question` | Product question | | `eval` | Eval |
| `complaint` | Complaint | | | |
| `other` | Other | | | |
| (null) | Not classified | | | |

### 16.5 Decision record (decided tickets)

Replaces the slip at the top of a decided ticket: a `surface` block with a 1 px `line` border: status badge, who decided, absolute time, and the note if any ("Note: …", `text-body`, `fg-secondary`).

**Reply section heading by outcome (D-32).** The label follows `status` and `decision_action`, never a comparison of `final_reply` with `draft_reply`:

| Ticket | h2 of the reply section | Helper line under it (`text-small`, `fg-secondary`) | Disclosure |
|---|---|---|---|
| Awaiting approval, processing finished | "AI draft" + "AI-generated" tag | none | none |
| `approved`, `decision_action = approve` | "Final reply" | "Approved as drafted." | none |
| `approved`, `decision_action = edit` | "Final reply (edited)" | "Edited by {decided_by} before sending." | "Show original AI draft" |
| `auto_approved` (`decision_action = auto`) | "Final reply" | "Composed automatically from verified order or FAQ facts; the AI draft was not used." | "Show AI draft" (only if `draft_reply` exists) |
| `rejected` | "Rejected draft" | "Not sent." | none |
| `failed` with a draft | "AI draft (not sent)" | none | none |

"(edited)" appears only when `decision_action = edit`. A rejected ticket never shows "Final reply".

**"AI-generated" tag (D-43):** shown beside the reply heading whenever the text displayed is the unchanged AI draft: awaiting approval, approved as drafted, rejected, failed with a draft. Not shown on an edited reply (a person changed it) or an auto-approved reply (composed by code from verified facts). Text revealed by the "Show original AI draft" / "Show AI draft" disclosures needs no extra tag, since the disclosure label already says it is the AI draft. The AI analysis section keeps its own tag in every state.

**Automatic vs human decisions come from `decision_action`, never from `decided_by`** (D-23). `decision_action = auto` → "Auto-approved by the policy gate" and no person's name. `approve`, `edit`, `reject` → "by {decided_by}", the operator's display name as text. The UI never compares `decided_by` with strings such as "policy gate", "auto" or "system" to decide how a decision is labelled or styled; a human decision is always shown as human.

---

## 17. Confidence indicators

The API's `confidence` is the **category** confidence (0 to 1) from the classify step. It says nothing about the quality of the draft, so the UI never calls it "AI confidence" on its own.

- **Label:** "Category confidence". Help popover (button "What is this?", `Info` 16): "How sure the AI is about the category, not about the draft. A reply is sent without a person only at 85% or more, and only when every other check passes."
- **Bands** (UI-only, for reading speed): High >= threshold (0.85; see gap G-3), Medium 0.60 to below threshold, Low below 0.60.
- **Format:** integer percent with tabular figures, "72%". Null → "Not classified".
- **Detail view:** text "72% · Medium" (band word in `attention-fg` when Low) plus a meter: 80 x 6 px, `radius-full`, `confidence-track` with a fill in the band color, and a 2 x 12 px tick in `confidence-threshold` at 85%. The meter has `role="meter"`, `aria-valuemin="0"`, `aria-valuemax="100"`, `aria-valuenow="72"`, `aria-valuetext="72 percent, medium. Auto-approve needs 85 percent."`.
- **Queue rows:** text only ("72%"), plus "Low" for the low band. No meters in lists.
- Never use green/red for confidence, never animate the meter, never show more than integer precision.

---

## 18. Policy citations

Citations are the evidence for the draft. They are shown directly below the draft (one column) or in the evidence rail (two columns), under the heading "Policies cited (n)".

- **Item anatomy** (a list item, numbered [1], [2] … in the order the API returns):
  - Line 1: the source path (`text-body` weight 500). Format (D-52): the API's `heading` is the full heading path joined with " > " and starts with the document's H1, which equals `doc_title`. Split `heading` on " > ", drop the first segment when it equals `doc_title`, then show `doc_title` and the remaining segments joined with " › " (U+203A with a space on each side). If no segment remains (an intro chunk), show `doc_title` alone. One separator character only; never ">" in the UI. E.g. `doc_title` "Refund policy", `heading` "Refund policy > How you get your money back" → "Refund policy › How you get your money back".
  - Line 2: chunk id in Plex Mono caption (`fg-secondary`, `overflow-wrap: anywhere`) with an icon-only copy button ("Copy chunk id"); match score "Match 0.82" (caption, tabular, `fg-tertiary`).
  - Currency notice when needed: `is_current = false` → attention tag "Policy changed since this draft"; `is_current = null` → neutral tag "No longer indexed". `true` shows nothing.
  - Disclosure "Show policy text" (collapsed by default when there are more than 2 citations; the first one is expanded) revealing `content` as `text-body` prose on `surface-sunken`, `pre-wrap`, max `--container-reading`.
- **No citations:** "No policy was cited for this draft." in `fg-tertiary` (the `no_citations` reason explains why it matters).
- **Invalid citations:** the API returns only valid retrieved chunks in `citations`; the `invalid_citations` reason in the slip covers the rest.
- The draft text has no inline citation markers (the API returns a list of chunk ids, not sentence anchors); do not invent markers. See gap G-8.

---

## 19. Charts

No chart library in v1 (D-10). The chart kinds are hand-built from tokens: vertical bars and the line chart as SVG (plot height `--size-chart`, 200 px); horizontal bars as HTML rows on the `grid-cols-hbar` grid (label, bar, value), so long labels such as approval reasons wrap naturally (D-26). Either way the chart is one `role="img"` element labelled by its title and summary, its inner elements are hidden from assistive tech, and the table view carries the data. If a library becomes necessary, it needs an ADR, and the rules below still apply.

### 19.1 Chart kinds

| Data | Chart | Where |
|---|---|---|
| Tickets per day | Vertical bars | Stats (`daily[].tickets`), report (`volume.by_day`) |
| Approval rate per day | Line with points; null days are gaps, never zero | Stats (`daily[].approval_rate`) |
| LLM cost per day | Vertical bars | Stats (`daily[].cost_usd`) |
| Tickets by category | Horizontal bars, sorted descending, direct labels | Stats (`tickets.by_category`), report (`top_issues.categories`) |
| Approval reasons | Horizontal bars, sorted, labels from 16.3 | Report (`top_issues.approval_reasons`) |
| Reply delivery, by status, by model | Table, not a chart | Stats, report |

No pie or donut charts, no gauges, no 3D, no gradients, no area fills, no dual axes.

### 19.2 Anatomy and rules

- Panel: `surface`, 1 px `line`, `radius-lg`, 16 px padding. Title (`text-heading`), a one-line text summary under it (`text-small`, `fg-secondary`) stating the key fact, e.g. "128 tickets in the last 7 days; busiest day Tue 8 Dec (31)." This summary is also the chart's accessible description.
- Chart/Table segmented control in the panel header; the table view is the same data in a 15.1 table. The SVG has `role="img"` and `aria-labelledby` pointing at the title and summary.
- Single series uses `viz-1`. Category charts use the `cat-*` colors only when categories appear in one chart together with a legend; the default horizontal bars are single-color with direct labels (the label carries the meaning, not the color).
- Bars: `radius-xs` top corners (right corners for horizontal), 60 to 70% of the band width, baseline 1 px `viz-axis`. Gridlines 1 px `viz-grid`, 3 to 5 horizontal lines at "nice" values, starting at 0. Lines: 2 px, points 6 px with a 2 px `surface` ring.
- Horizontal bars share one baseline: all rows of a chart sit on one grid (the list is the `grid-cols-hbar` grid and each row uses `subgrid`, or the value column has one width for every row), so every bar starts at the same x whatever the width of its number.
- Axis text: `text-caption`, `fg-tertiary`, tabular. Units in the title or axis ("Cost (USD)"). Dates: "Tue 8" on the axis; full date in tooltips and tables. Time granularity always stated ("per day, UTC").
- Tooltips on hover show the exact value and date; on touch, tap shows the same; for keyboard and screen readers the table view is the equivalent (not hover-only information).
- Rates on axes: 0 to 100%; costs: currency with sensible decimals ($0.0021 for tiny values, $1.20 otherwise).
- Small screens: fewer ticks (every other day label at < 768 px), horizontal bars stay horizontal, charts are full width.
- Loading: a skeleton of the panel with the title and grey bars, not an empty axis frame. Empty: the panel shows "No tickets in this window" with a link to "Send a test email". Error: the panel shows the error notice with Retry.
- No entrance animation.

---

## 20. Loading, empty, error and success states

### 20.1 Loading

- Route-level `loading.tsx` per segment renders a skeleton of that page's real layout (queue rows, detail sections, KPI strip, chart panels). Skeletons fade in after 200 ms (`animation-delay`) so near-instant loads do not flash.
- Server Components fetch data; slow independent parts (stats charts vs the models table) stream behind their own `<Suspense>` boundaries.
- Mutations (approve, edit, reject, retry, test email, sign-in) show the button loading state (14.4); the rest of the page stays readable.
- **Processing tickets:** the ticket page polls `GET /tickets/{id}` while the status is `received` or `processing`: every 2 s for the first 60 s after the page opened, then every 10 s, and every 30 s once the ticket is "taking longer" (below). It shows the email immediately and, in place of analysis and draft, an info notice: "The agent is working on this ticket: classifying it, looking up the order and drafting a reply with cited policies. This usually takes a few seconds." When the status changes, the status region announces it ("Ticket processed: needs approval.") and the content appears without moving focus.
- **Taking longer than usual (D-34):** when the ticket is still `received` or `processing` 2 minutes after its `created_at` (the time it reached the API; not `received_at`, which the sender chooses), the info notice becomes an attention notice, title "Taking longer than usual", body "The agent has not finished after {elapsed, e.g. 36 min}. It may not be running. An operator can process waiting tickets with `process_pending`." It is announced once through the status region. For `n8n` and `test_form` tickets there is no Reprocess button here (the API reprocesses only failed tickets).
- **Queue freshness:** refetch on window focus and every 30 s; new items go behind the "n new tickets · Show" button (15.2).

### 20.2 Empty

Every empty state says what is empty, why, and what to do next, in `fg-secondary` text with at most one action. No illustrations.

| Where | Message | Action |
|---|---|---|
| Needs approval, nothing waiting | "Nothing needs your approval. New emails that involve money, complaints or anything the AI cannot answer on its own will appear here." | "View all tickets" |
| Any other view | "No {view label} tickets." | "View all tickets" |
| Search or filter with no match | "No tickets match “{q}” in {view}." | "Clear filters" |
| No tickets at all | "No tickets yet. Tickets arrive from the email workflow, or you can create one with a test email." | "Send a test email" |
| Stats window with no tickets | "No tickets in the last {n} days." | "Send a test email" |
| Reports list | "No weekly reports yet. A report for the last complete week is generated every night." | none |
| Order section, no order | "No order referenced in this email." (or "No order found for #1050." when `order_not_found`) | none |
| Citations | "No policy was cited for this draft." | none |

### 20.3 Errors

Errors state cause and recovery, and never blame the user.

| Situation | Treatment |
|---|---|
| API returns 503 (database unavailable) | Route `error.tsx` or section notice (danger): "Support Copilot can't reach its database right now. Your work is not lost." + "Try again" (calls `reset()` / refetches). |
| API unreachable (network) | Same layout: "Can't reach the Support Copilot API. Check that the API is running, then try again." |
| API rejects the dashboard's token (401), or the token is not configured | Same layout: "The dashboard is not allowed to call the API. Check DASHBOARD_API_TOKEN on both services." Shown to operators as a configuration problem, never as "sign in again". |
| Ticket 404 | `not-found.tsx`: h1 "Ticket not found", text "There is no ticket with this id. Check the link, or go back to the inbox." + "Back to inbox". Only when the API reports `demo_mode = true` and `demo_reset_at` is set, a second sentence follows: "The public demo resets every day at {HH:MM} UTC, so older ticket links stop working." (D-49; otherwise no reset wording, D-48). Known limitation (D-30): because `notFound()` inside the route's loading boundary does not stream a 404 in Next 16, the not-found content renders in place with HTTP 200. Acceptable for a signed-in dashboard, provided the page title is "Ticket not found · Support Copilot" and focus lands on its h1. Revisit when Next.js fixes it. |
| Report 404 / not a Monday | "There is no report for the week of {date}." / "Weekly reports start on a Monday. Try {nearest Monday}." + "All reports". |
| Decision 409 (already decided) | Inline danger notice above the decision bar: "This ticket was already decided by someone else. Reload to see their decision." + "Reload". The page then refetches. |
| Decision 404 (ticket gone) | Inline notice above the decision bar: "This ticket could not be found, so your decision was not saved. Nothing was sent." (D-48) |
| Decision 503 | Inline notice: "The decision could not be saved. Nothing was sent to the customer. Try again." The dialog stays open with the user's input intact. |
| Retry 409 | Inline notice in the delivery section with the API's reason and a "Reload" action. |
| Test email 422 | Field errors mapped to fields where possible; otherwise the error summary with the API's message. |
| Test email 429 (spend cap reached) | Attention notice above the form, typed text kept: "The test form has reached its limit for now, so no ticket was created. Try again in about {Retry-After, rounded up to minutes} minutes." The submit button stays enabled. |
| Session expired | Redirect to `/sign-in?next=…` with the notice "Your session ended. Sign in again to continue." The notice appears only when the request carried a session cookie that was expired or invalid; a first visit without a cookie shows the plain sign-in form (D-27). Edited reply text survives in `sessionStorage`. |
| Processing failed (`status = failed`) | Danger notice at the top of the ticket, title "Processing failed", body "{error}". For `n8n` and `test_form` tickets the notice has a "Reprocess ticket" button (`ArrowClockwise`, size sm, loading state) calling `POST /tickets/{id}/reprocess`; on success, toast "Ticket sent back to the agent. It is processed again in a few seconds." and the page returns to the processing state. After a reprocess: "Sent back to the agent by {reprocessed_by}, {reprocessed_at}". Errors appear inside the notice: 409 "This ticket cannot be reprocessed: {reason}.", 429 test-form cap (same copy as 20.3), 503 test form off / API restarting / database. For `demo` and `eval` tickets (not accepted by the API) the notice instead says an operator can reprocess them with `process_pending --include-failed` (D-25). |
| Processing failed because the daily LLM budget was reached (D-49) | Recognised by `failure_reason === "llm_budget"` on the ticket (D-51, G-16 resolved). Fallback only when the field is absent (an older API without it): the substring "daily LLM budget reached" in `error`. A `failure_reason` of null never falls back to the substring. Attention notice (not danger: nothing is broken, a limit worked), title "Daily AI budget reached", body "The agent stopped before drafting because today's LLM budget is used up. The budget resets at {HH:MM} UTC; reprocess the ticket after that." (`{HH:MM}` from `llm_budget.resets_at`, else "00:00"). The raw error is not repeated. The "Reprocess ticket" button stays (same rules as above); while `llm_budget.reached = true` it is disabled with the visible reason "Available after {HH:MM} UTC", because a reprocess would fail the same way. |
| Daily LLM budget reached, globally (`llm_budget.applies = true` and `reached = true`) (D-49) | **Inbox/queue:** a compact attention notice (14.14) at the very top of the queue, above the failed-replies notice and the orientation notice (D-50: notices stack by urgency, the one that affects every new ticket first). Visible (D-52, shortened to fit one line at 375 and 1280 px): "Daily AI budget used up until {HH:MM} UTC." Visually hidden continuation: " New tickets fail until then; failed tickets can be reprocessed after that." The space between `{HH:MM}` and "UTC" is a no-break space (U+00A0), so if the line still wraps (narrower widths, zoom, larger text) the time is never split from "UTC". Wrapping stays allowed (WCAG 1.4.10 reflow): never truncate or clamp. No link. **Test email page:** an attention notice above the form, title "Daily AI budget reached", body "A test ticket created now fails without a draft. The budget resets at {HH:MM} UTC; you can reprocess it then." The submit button stays enabled. Nothing is shown when `applies` is false (mock mode) or `reached` is false or null (unknown: the config could not read today's spend; other error states cover the database). |

### 20.4 Success

- After approve/edit: the status badge and decision record update in place; a toast "Approved. The reply is queued for sending." (or "Approved. Test ticket, nothing was emailed."; for an email ticket whose returned `reply_status` is `none`, as in demo mode: "Approved. Not emailed: this public demo never sends replies.", D-49; outside demo mode: "Approved. The reply was not queued for sending; see the Delivery section.", D-50). The toast follows the returned ticket's `reply_status`, never an assumption; focus moves to a "Next ticket needing approval" button in the decision record (`j` also works). No auto-advance.
- After reject: "Draft rejected. No reply will be sent." Same focus behaviour.
- After retry: delivery section shows "Queued for sending"; toast "Reply queued again."
- After test email: navigate to the new ticket (processing state); toast "Test ticket created."
- Success color is used for the status, not for decoration; no confetti, no checkmark animations.

---

## 21. Screens (route by route)

### 21.1 `/sign-in`

**Purpose:** a single operator password plus the person's display name (used as `decided_by`). Details of the auth backend are being built now; this is the minimal design.

**Layout:** `canvas` page, content vertically centered (top-aligned with 64 px offset below 600 px height), panel `max-w-auth` (360 px) on `surface` with 1 px `line`, `radius-lg`, 24 px padding. Above the panel: the wordmark and one sentence, "Review the AI's replies to your store's customer emails." (`text-small`, `fg-secondary`).

**Form:**
- h1 "Sign in" (`text-title`).
- "Your name" (`autocomplete="name"`, `maxlength="80"`, helper "Shown on the decisions you make. Up to 80 characters."). 1 to 80 characters after trimming: the API limit for the `X-Copilot-Actor` header (D-21). Names that are, or look like, reserved system names (policy gate, staff, auto, system, including look-alikes such as different capitalisation, spacing, punctuation or look-alike letters) are refused. Errors, shown on the name field with focus moved there (the password is not cleared):
  - Empty: "Enter your name. It is shown on the decisions you make."
  - Too long: "Use 80 characters or fewer."
  - Reserved: "This name is reserved for the system, so decisions under it could be mistaken for automatic ones. Use your own name."
  - The client checks length; the reserved-name check is the server's, and the form shows the server's refusal with the copy above.
- "Team password" (`type="password"`, `autocomplete="current-password"`, paste allowed, a "Show password" toggle button with `Eye`/`EyeSlash` and `aria-pressed`).
- "Sign in" primary, full width, 40 px.

**States:**
- Default; submitting (button loading); wrong password ("That password is not right. Check it with your team lead." on the password field, focus moves there, the name is kept); rate limited ("Too many attempts. Wait a minute and try again."); API unreachable (notice above the form); session expired (notice from 20.3).
- **Demo mode:** an info notice inside the panel: "Demo access: use any name and the password {demo password}." with a copy button. Shown only when the web server runs with `DEMO_MODE=true`; the password shown is the real dashboard password, so `DEMO_MODE` is set only on the public demo deployment, never on a real store's (D-28). Since D-50 it also needs the API to confirm `demo_mode = true` in `GET /dashboard/config`. If the API says otherwise or cannot be read, the notice is simply absent and the normal sign-in shows with no explanation: an anonymous visitor is not told why, because the reason (a misconfigured deployment) is for the operator. The web server logs one warning per process instead (cause "API demo_mode is false" or "dashboard config unreadable"; never the password). Signed-in operators also see the "Demo mode is not confirmed" banner in that case (12.1, D-51).

### 21.2 `/inbox`

**Purpose:** triage. Default view Needs approval.

**Queue header** (sticky inside the queue): h1 "Inbox" (visually the queue title; `text-page` at < 1280, `text-heading` inside the split pane), view tabs, category select, search, the active-filter summary, and at >= 1280 the collapse button. A "Keyboard shortcuts" ghost button (`Keyboard`, "?" hint) in the header at >= 1280.

**First-visit orientation** (shown until dismissed; stored in `localStorage`; always shown on a demo deployment until dismissed in that browser; below 768 px it starts collapsed to its heading as a disclosure button, "How Support Copilot works", with "Dismiss" beside it, so the first ticket stays above the fold, D-38): a neutral notice at the top of the queue, heading "How Support Copilot works", three short numbered lines:
1. "A customer email arrives and becomes a ticket."
2. "The AI classifies it, looks up the order and drafts a reply that cites store policies."
3. "Anything involving money, complaints or doubt waits here for your approval."
Actions: "Send a test email" (link) and "Dismiss".

**List:** queue rows (14.8). Sort: newest first (API default); in Needs approval the desired order is oldest first (gap G-2); until then show the waiting time on each row so the oldest is easy to spot.

**States:** loading (8 skeleton rows); empty (20.2, per view); error (section notice with retry); filtered with no results; new tickets available; end of list ("That's all {n} tickets." in `fg-tertiary` instead of "Load more").

**Detail placeholder** at >= 1280 px (12.2).

### 21.3 `/tickets/[id]`

**Purpose:** understand and decide. Layout per 12.3.

**Header:**
- At < 1280 px: "Inbox" back link (`ArrowLeft`), keeping the queue's query string.
- Subject as h1 (`text-title`; "(no subject)" in `fg-tertiary` when empty), wrapping, never truncated.
- Meta line (`text-small`, `fg-secondary`, wraps): customer name and email (email in full; `overflow-wrap: anywhere`), received time (absolute, local time zone with abbreviation, `<time>`), source tag, order number (mono) when present.
- Status badge, risk tags.
- At >= 768 px: previous/next ticket buttons (`CaretUp`/`CaretDown`, "Previous ticket"/"Next ticket", `k`/`j`) within the current queue.
- Test/demo/eval tickets: an info notice under the header: "Test ticket. Replies to test tickets are never emailed." (`test_form`), "Demo ticket. Replies are never emailed." (`demo`), same for `eval`.

**Sections** (order and placement in 12.3):

1. **Approval slip** (14.6) or **decision record** (16.5).
2. **Customer email** (h2 "Customer email"): from line ("From Jane Doe <jane@example.com>"), the body on `surface-sunken` with a 2 px `line-strong` left border, `text-prose`, `pre-wrap`, plain text only, no auto-linking (URLs show as text so nobody clicks a phishing link by accident), collapsed after 20 lines with "Show full email". A small caption above the body: "Untrusted customer text" only when a Security reason is present.
3. **AI analysis** (h2 "AI analysis", with the tag "AI-generated"): a definition list: Category; Category confidence (section 17); "What the customer wants" (`intent`); "Decision summary" (`decision_summary`, `text-body`). Only `decision_summary` is shown; there is no reasoning trace anywhere in the UI.
4. **Order** (h2 "Order {name}", `Package` icon not needed in the heading): from `order_snapshot`:
   - Summary row: placed date, financial status (Paid, Partially refunded, Refunded, …), fulfillment status ("Not shipped" for null), total with currency.
   - Line items (D-33): left, "{quantity} × {title}, {variant}"; right, the **line total** (quantity × price), tabular. When the quantity is more than 1, a caption line under the total gives the unit price: "€24.00 each". Example: "4 × Stoneware Mug, Moss Glaze" · "€96.00" / "€24.00 each". The table header (visually hidden) reads "Item" and "Line total". A bare price is never shown next to a quantity.
   - Shipments: carrier, tracking number (mono, copy button), shipment status, estimated delivery (attention text "Overdue since 2 Dec" when `delivery_overdue` is a reason), delivered date. Tracking URL as an external link with `ArrowSquareOut` and "(opens in a new tab)".
   - Refunds already made (amount, date, note) and discount codes, when present.
   - Cancelled orders: attention notice "Cancelled on {date} ({reason})."
   - Money amounts always with currency, from the order's `currency`, formatted with `Intl.NumberFormat`.
5. **Draft reply** (h2 and helper line per the outcome table in 16.5): a `surface` block with a 1 px `line` border and a header line "To {email} · Re: {subject}", body `text-prose` `pre-wrap`, a "Copy reply" icon button. In edit mode: a textarea pre-filled with the draft (`text-prose`, min 12 rows, auto-grows to 60% of the viewport, then scrolls), character count of 10,000, the optional "Note for the record" field, and the bar in 14.7. Below it, **Policies cited** (section 18) in one-column layout.
6. **Reply delivery** (h2 "Reply delivery"): state per 16.2 with time; failed and stuck states offer retry (15.6). After a retry: "Retried by {reply_retried_by}, {reply_retried_at}" (`text-small`, `fg-tertiary`).
7. **Cost and usage** (collapsed; summary line visible: "3 LLM calls · $0.0042 · 2.1 s"): calls, prompt/completion/total tokens ("estimated" tag when `tokens_estimated`), cost (lower bound wording when `calls_without_cost > 0`), total latency, errors and timeouts, "Fallback model used" when true, models in mono, "Mock model" tag when `is_mock`.
8. **Agent steps** (collapsed; "4 tool calls"): each tool call as tool name (mono), input (key: value, mono caption) and result (`text-small`). This shows what the agent looked up, not its reasoning.
9. **Decision bar** (14.7) while awaiting approval.

**States:**
- Received/processing: header, email, processing notice (20.1); analysis, order and draft as skeletons; no decision bar.
- Awaiting approval: everything + slip + decision bar.
- Edit mode: as above, draft replaced by the editor.
- Decided (approved, auto-approved, rejected): decision record instead of the slip, final reply, delivery state; for auto-approved (`decision_action = auto`, see 16.5), the record says "Auto-approved by the policy gate: every check passed and the reply was composed from verified facts."
- Failed: failed notice with "Reprocess ticket" for n8n and test-form tickets (20.3), whatever data exists.
- Loading, not found, error: 20.1 and 20.3.
- Decision conflict (409) and decision error (503): 20.3.

### 21.4 `/stats`

**Header:** h1 "Stats", context "Last {n} days, UTC. Computed {time}." Window: segmented links 7 days, 14 days, 30 days, 90 days (`?days=`).

**Live vs windowed figures (D-31).** A figure labelled "now" is always the live count from `GET /tickets/summary`, the same source as the Inbox badge, so the two never disagree. Every other figure on this page belongs to the selected window, and the strip says so in its heading ("Tickets and decisions · last 7 days"). No windowed figure uses the word "now". The strip headings may be visually hidden h2s (D-40): sighted users get the window from the page header ("Last 7 days, UTC.") and the selected window control directly above the strips, and the only live figure says "now" in its own label. If a strip is ever placed away from the page header (for example on another page), its heading becomes visible.

**KPI strip 1, "Tickets and decisions · last {n} days":** Needs approval now (live: `summary.by_status.awaiting_approval`; context "{approvals.pending} of them received in the last {n} days"; if the summary call fails, the label becomes "Needs approval, received in the last {n} days" with `approvals.pending`, never a windowed value labelled "now"); Tickets (total); Auto-approved (`auto_approval_rate`, context "{auto_approved} of {decided + pending}"); Approval rate (`approval_rate`, context "approved or auto-approved, of decided tickets"; D-52: the API counts decisions `auto`, `approve` and `edit` over all decided tickets, not deliveries, so "sent" was untrue in demo mode and for test tickets); Edit rate; Rejection rate; Time to decision (`turnaround_p50_s` formatted as "1 h 12 min", context "p95 {…}").

**KPI strip 2, "AI cost and reliability · last {n} days":** LLM cost (`llm.cost_usd`, lower-bound wording); Cost per ticket; Latency p50 (context p95); Error rate (context "timeouts {timeout_rate}"); Fallback rate. Under the strip, a caption: "{mock_calls} mock-mode calls are excluded from cost, latency and rates." when `mock_calls > 0`.

**Today's LLM budget (D-49)**, only when `llm_budget.applies` is true and `spent_today_usd` is not null: one `text-small` line under strip 2 (it is a live, today figure, so it sits outside the windowed strip): "Today's LLM spend: {spent_today_usd} of the {daily_budget_usd} daily budget. Resets at {HH:MM} UTC." Append " Includes {n} calls without a known price, counted at $0.01 each." when `unpriced_calls_today > 0`. When `reached` is true the line starts with "Budget reached." in `attention-fg`. Money format per 24 (e.g. "$0.42 of the $1.00"). No meter, no chart, no percentage. Nothing anywhere else shows spend. Not shown in the empty-window state, where strip 2 is not rendered either (D-50): with no tickets in the window there is no ticket spend to report, and a reached budget is still announced on the queue and test-email page.

**Charts** (2 per row at >= 1280): Tickets per day; Approval rate per day; LLM cost per day; Tickets by category. The approval-rate chart's text summary (D-52): "Share of each day's decided tickets that were approved or auto-approved, per day (UTC). {n} day(s) with decisions." The same caption rule applies wherever approval rate appears (weekly report page included): never "sent".

**Tables:** Reply delivery (status, count); Models (model mono, provider, calls, errors, timeouts, fallbacks, tokens, cost, p50 and p95 latency, a "Mock" tag column), sortable by calls and cost.

**States:** loading (skeleton KPI strips and chart panels), empty window (20.2), error (page notice with retry), partial nulls ("No data" per value).

### 21.5 `/reports`

**Header:** h1 "Weekly reports", context "One report per week (Monday to Sunday, UTC), generated nightly."

**Table** (>= 768 px): Week ("7–13 Dec 2026", link), State (badge: Partial = info "In progress", Open = attention "Open for late data", Complete = success "Complete"; derived in the list until the API sends it, G-14), Generated (absolute time), and a "Needs regenerating" neutral tag when `outdated`. Below 768 px the same as list rows.

**States:** loading, empty (20.2), error.

### 21.6 `/reports/[week]`

**Header:** back link "All reports"; h1 "Week of 7 Dec 2026"; context "7–13 Dec 2026, UTC · Generated {time}"; state badge with a one-sentence explanation from `week.state` (partial: "The week is not over yet; numbers will change." open: "The week is over, but late emails and decisions still count until {closes_at}." complete: "Final. Decisions made after {generated_at} are not included."). Actions: "Download markdown" (secondary, `DownloadSimple`, downloads `markdown` as `support-copilot-week-2026-12-07.md`), previous and next week links (disabled with a reason when that week has no report).

**Sections:**
1. KPI strip: Tickets (context: "{change} vs previous week ({change_rate})", with text "up"/"down", never color alone); Auto-approval rate; Approval rate; Time to decision (median, context p90); LLM cost (context cost per ticket, lower-bound wording when `cost_per_ticket_is_lower_bound`); Failure rate.
2. Tickets per day (bars) and by source (table).
3. Top issues: categories (horizontal bars) and approval reasons (horizontal bars with labels from 16.3; context "{tickets_with_reasons} tickets raised at least one reason").
4. Approvals (table of counts and rates).
5. Delivery (table by reply status, sent and failed rates). When `to_send = 0` the section shows only the sentence "No replies were emailed this week." instead of a table and null rates.
6. AI cost and reliability (KPI row and the models table).
7. Mock mode (one line: "{calls} mock-mode calls for {tickets_with_calls} tickets, about {estimated_tokens} tokens, excluded above.").
8. Failures: count, rate, and the ticket ids as mono links to `/tickets/[id]`.

**Outdated report** (`outdated = true`, `metrics = null`): attention notice "This report was stored by an older version of the report generator, so its metrics can't be shown. Regenerate it with `python -m app.analytics.weekly_report --week {week}`." followed by the raw markdown in a `surface-sunken` block (Plex Mono caption, `pre-wrap`).

**States:** loading, 404/not Monday (20.3), error.

### 21.7 `/test-email`

**Purpose:** create a ticket that goes through the same agent and approval flow as real email, through the test form's own signed route (`POST /webhooks/test-form`). Mostly for demo visitors and developers.

**Header:** h1 "Send a test email", context "Creates a ticket that the agent handles like an incoming email. It processes it in a few seconds."

**Notice (info, always visible):** title "Nothing is emailed", body "Test tickets go through the full agent and approval flow, but their replies are never sent to the address you enter." (D-28)

**Examples:** "Start from an example" with secondary buttons that fill the form (they never submit): "Where is my order?", "Refund for a damaged item", "Return an item", "Prompt injection attempt". Example texts reuse seeded orders so the order lookup finds them; the frontend engineer takes them from `api/app/tickets/seed_demo.py`. Filling over typed text asks for confirmation.

**Form** (`max-w-form`), "All fields are required unless marked (optional).":
- "Customer email" (`type="email"`, `autocomplete="off"`, max 254, the API's address rules; helper "Use any address; nothing is sent to it.").
- "Customer name (optional)" (max 200).
- "Subject (optional)" (max 500).
- "Message" (textarea, `text-prose`, 10 rows, max 20,000 with count; control characters other than tab and newlines are rejected by the API, so show its message if it happens).
- Primary "Create test ticket".

The Next.js server (a Server Action) signs the request with the test form's own secret and posts it to `POST /webhooks/test-form`, with a unique `message_id` per submission. The web server never holds n8n's `WEBHOOK_SECRET`, and the test form's secret never reaches the browser (D-22).

**Aside** at >= 1280 px ("What happens next", `text-small`): 1. The ticket appears in the inbox. 2. The agent classifies it, looks up the order and drafts a reply. 3. Money-related or uncertain tickets wait for approval. 4. Nothing is emailed.

**States:** default; validation errors (15.3); submitting; API 422, 429 and 503 (20.3); success (navigate to the ticket, 20.4). The test form's hourly and daily caps exist to stop a public demo from burning LLM money; the page does not show the caps in advance.

### 21.8 Global

- **`not-found`:** "This page doesn't exist." + "Go to inbox".
- **`error`:** 20.3 wording with "Try again" and "Go to inbox".
- **Keyboard shortcuts dialog** (`?`): a medium dialog listing 22.4 in a table, plus the single-key shortcuts switch.

---

## 22. Accessibility and keyboard

Target: WCAG 2.2 AA. Accessibility outranks visual preferences everywhere in this file.

### 22.1 Structure

- Landmarks: one `<header>` (top bar or demo banner region), `<nav aria-label="Main">`, `<main id="main">`; the queue is `<section aria-label="Ticket queue">`; the detail is `<article aria-labelledby="ticket-subject">`.
- One h1 per page; headings in order (h1 page or ticket subject, h2 sections, h3 within sections). At >= 1280 px on `/tickets/[id]`, the ticket subject is the h1 and the queue title is an h2.
- Skip links: "Skip to main content"; on queue routes also "Skip to ticket".
- `lang="en"` on `<html>`. Page `<title>` per route: "{Subject} · Ticket · Support Copilot", "Inbox (4 need approval) · Support Copilot", "Stats · Support Copilot" and so on.

### 22.2 Focus

- Every interactive element has a visible focus indicator: `outline: 2px solid var(--color-focus); outline-offset: 2px` on `:focus-visible`. An outline, not a box-shadow, so it survives Windows forced-colors mode. Inside scroll containers and rows the offset is `-2px` so it is not clipped.
- Never remove the outline from an interactive element without this replacement.
- **Programmatic focus targets (D-39):** non-interactive elements that receive focus only from script (`tabindex="-1"`: the page h1 after navigation, dialog titles, the ticket h1, the "Ticket not found" h1) show no focus ring, because they are not controls and a ring makes them look like text fields; screen readers still announce them and the next Tab continues from there. The form error summary is the exception: it keeps its danger notice border, which marks where focus went. Every element in the tab order keeps the ring.
- Focus is never hidden by sticky UI: `scroll-padding-top` and `scroll-padding-bottom` match the top bar and the decision bar.
- **Route changes:** after client navigation, focus moves to the new page's h1 (`tabindex="-1"`). Opening a ticket from the queue with the mouse keeps focus in the queue at >= 1280 px (so `j`/`k` keep working); opening it with Enter moves focus to the ticket h1. Next.js's route announcer stays enabled.
- Dialogs: focus trapped, initial focus per 15.6, returned to the trigger on close.
- After a decision: focus moves to "Next ticket needing approval" (20.4).

### 22.3 Semantics and announcements

- Buttons are `<button>`, navigation is `<a href>`. No clickable `<div>`.
- Icon-only controls have an `aria-label` and a matching tooltip. Toggles expose `aria-pressed` or `aria-expanded`.
- Status and risk are never conveyed by color alone: every badge has text and an icon; selected rows have a bar and `aria-current`; chart series are labelled directly.
- One shell status region (14.12) for async updates; `role="alert"` only for errors that block the current task.
- Times: `<time datetime="…">` with the absolute time available as text or `title`; relative times update at most once a minute and are not live regions.
- Customer and AI text is rendered as text (React escapes it); never `dangerouslySetInnerHTML`, never markdown rendering of ticket content.

### 22.4 Keyboard shortcuts

Single-key shortcuts follow WCAG 2.1.4: they are **off while focus is in a text field, select or textarea**, off while a dialog is open (except Esc), and the user can **turn all single-key shortcuts off** in the shortcuts dialog (stored in `localStorage`). Browser and assistive-technology shortcuts are never overridden (no Ctrl/Cmd + letter except Ctrl/Cmd + Enter in forms). Each shortcut is also exposed with `aria-keyshortcuts` on its control. Source: the skill's Quick Reference rule `keyboard-shortcuts` plus WCAG; no dataset row matched (section 1.2).

| Keys | Where | Action |
|---|---|---|
| `?` | anywhere | Open the shortcuts dialog |
| `g` then `i` / `s` / `r` / `t` | anywhere | Go to Inbox / Stats / Reports / Test email |
| `/` | inbox, queue | Focus search |
| `j` / `k` | queue, ticket | Next / previous ticket in the current queue (opens it at >= 1280 px; moves row focus below) |
| `Enter` | focused queue row | Open the ticket |
| `[` | >= 1280 px | Hide or show the queue |
| `Esc` | ticket | Close a dialog; leave edit mode (asks if there are changes); below 1280 px, back to the inbox |
| `a` | awaiting ticket | Approve: opens the quick or money dialog (15.6). Never sends without a dialog from the keyboard. |
| `e` | awaiting ticket | Edit the reply |
| `r` | awaiting ticket | Reject (opens the dialog) |
| `Ctrl/Cmd + Enter` | reply editor, dialogs, test form | Submit |

Shortcuts appear in tooltips and as `Kbd` hints in the decision bar only when `(min-width: 1280px) and (pointer: fine)` both match (D-35), implemented once as the `keys:` custom variant (section 8, D-41); components use `keys:` rather than repeating the media query. Below 1280 px, and on any coarse pointer whatever the width, no key caps are shown in the bar and tooltips do not mention keys; `aria-keyshortcuts` stays on the controls.

### 22.5 Pointer, zoom and preferences

- Targets at least 24 x 24 px (WCAG 2.5.8), 32 px by default, 44 px on coarse pointers.
- No hover-only information or actions.
- Works at 200% and 400% zoom (400% equals the 320 px layout).
- Respects `prefers-reduced-motion` (section 23) and `forced-colors: active` (badges and focus keep borders and outlines; risk rules use `border`, not `background`).
- Authentication allows paste and password managers (21.1).

---

## 23. Motion and reduced motion

Motion is functional only: it confirms a cause and effect, or keeps spatial context. Most of the interface has none.

| Token | Value | Use |
|---|---|---|
| `--duration-fast` | 120 ms | Color and border changes on hover, press, focus |
| `--duration-base` | 160 ms | Popovers, tooltips, disclosure caret rotation, toast enter |
| `--duration-slow` | 220 ms | Dialog and drawer enter |
| `--duration-exit` | 140 ms | Dialog, drawer and toast exit (about 65% of enter) |
| `--ease-out` | `cubic-bezier(0.2, 0, 0, 1)` | Things arriving |
| `--ease-in` | `cubic-bezier(0.4, 0, 1, 1)` | Things leaving |
| `--ease-standard` | `cubic-bezier(0.2, 0, 0.2, 1)` | Color changes |

- Dialogs: opacity 0 → 1 and translateY 8 px → 0. Drawer: translateX(-100%) → 0. Toasts: opacity and translateY 8 px. Popovers: opacity and translateY 4 px.
- Only `opacity` and `transform` are animated. Never width, height, top or left. Disclosures open without animating height.
- Processing spinner: `CircleNotch` rotating 800 ms linear, only in the ticket header and in loading buttons.
- Skeleton pulse: 1.6 s ease-in-out, opacity 1 → 0.6.
- No page transitions, no list stagger, no scroll reveals, no number count-ups, no chart entrance animations.
- Animations never block input and can be interrupted; correctness never depends on `animationend`.
- **`prefers-reduced-motion: reduce`:** all transforms are removed (dialogs, drawer, toasts and popovers only fade, 120 ms); the spinner stops and shows a static icon beside the "Processing" or loading text; skeleton pulse off.

---

## 24. Copy and voice

- Plain, short, specific. Sentence case. Address the user as "you".
- Buttons are verbs that say what happens: "Approve and send", "Reject draft", "Retry sending", "Create test ticket".
- Say what the AI did, not what it "thinks" or "feels": "AI draft", "The AI classified this as a refund", never "I think" or a persona name. Label AI-generated content as such ("AI-generated" tag on the analysis and the draft).
- Errors: what happened + what to do. No "Oops", no exclamation marks, no blame.
- Money: always amount and currency ("€84.00"), never a bare number.
- Dates: "12 Dec 2026, 14:05 CET" in detail; "4 min ago" in lists with the absolute time available; reports and stats are labelled UTC.
- Numbers: thousands separators, percentages as integers in lists and one decimal in reports when below 10% ("4.2%").
- Use the same words everywhere: "ticket", "draft", "reply", "approve", "reject", "needs approval", "policy", "order". Never mix "ticket" with "conversation" or "case".

---

## 25. Anti-patterns

Do not:

1. Use gradients, glows, glassmorphism, backdrop blur, neon, or purple-to-blue "AI" branding.
2. Use sparkle, magic-wand or robot icons for AI, or a chatbot persona.
3. Make everything a pill: fully rounded badges, buttons or inputs.
4. Build card grids where a table, list or split pane fits (KPIs are a strip; the queue is a list; tickets are not cards).
5. Use decorative icons (in headings, in every table cell, as bullets).
6. Use color as the only signal (status, risk, confidence, chart series, selection, errors).
7. Use raw hex values, Tailwind palette colors, arbitrary values (`p-[13px]`, `text-[15px]`, `z-[999]`) or one-off shadows in components.
8. Put the approve action where a single stray key or click can send a money-related reply: money replies always pass through the money dialog.
9. Offer bulk approve, approve-all or swipe-to-approve.
10. Auto-advance to the next ticket after a decision, or reorder the queue while the user is reading it.
11. Show the model's reasoning or chain of thought; only `decision_summary` is shown.
12. Render customer email or AI text as HTML or markdown, or auto-link URLs in customer email.
13. Show 0 or 0% for missing data; show "No data".
14. Hide actions or information behind hover only.
15. Use toasts for errors that need action, or as the only confirmation of a decision.
16. Use placeholder text as a label, or disable paste on any field.
17. Use spinners for page loads (use skeletons) or skeletons for button actions (use button loading).
18. Use pie or donut charts, gauges, dual axes, 3D or animated charts.
19. Animate layout properties, stagger lists, or ignore reduced motion.
20. Ship a dark mode that was not designed and contrast-checked (v1 is light only).
21. Copy the visual identity of Linear, Stripe, Intercom, Attio or Vercel (their accents, fonts or signature layouts).

---

## 26. Data the screens need (API gaps)

What the dashboard needs that the committed API (as read on 2026-12-12) does not provide. Each item says what the UI does until it exists. Uncommitted backend work on this branch, seen on the same day, already covers some of it (noted per row): `GET /tickets/summary`, `reply_retried_by` / `reply_retried_at`, the dashboard service token with the `X-Copilot-Actor` header (ADR 0007), and test-form spend caps answering 429.

**Architecture note from that work:** browsers never call the API. The Next.js server is a backend for frontend: it signs operators in, keeps sessions, and calls the API with `Authorization: Bearer <DASHBOARD_API_TOKEN>` and, for decisions and retries, `X-Copilot-Actor: <display name>`. The screens in section 21 assume exactly this (Server Components for reads, Server Actions for mutations).

| ID | Need | Current API | Proposal | UI fallback |
|---|---|---|---|---|
| G-1 | Count of tickets per status (sidebar badge, page title, view tabs) and replies needing a person | Being added: `GET /tickets/summary` → `total`, `by_status` (zeros included), `replies_failed`, `replies_stuck` | Use it | Hide counts until it lands |
| G-2 | Oldest-first order for the approval queue | **Resolved:** `order=newest|oldest` on `GET /tickets` | Use `order=oldest` for Needs approval | "Waiting {time}" stays on rows |
| G-3 | The auto-approve threshold (confidence meter tick, "below 85%" copy) | `AUTO_APPROVE_THRESHOLD` is server config only (default 0.85) | Expose in a small `GET /config` (also demo flag, report hour) or on the ticket | Hard-code 0.85 in one constant with a comment |
| G-4 | `reply_status` (and `decision_action`) in list rows, and a way to list tickets whose reply failed | **Partly resolved:** both fields are on `TicketSummary`; there is still no `reply_status` filter | Add a `reply_status` filter (repeatable) to `GET /tickets` | Rows show "Send failed"; the failed-replies notice links to the All view (12.1, D-38) |
| G-5 | "Processing" view covering `received` and `processing` | **Resolved:** `status` is repeatable | Processing view sends `status=received&status=processing` | none |
| G-6 | Auth: operator sessions, display name, sign-out, sign-in rate limiting, demo-mode flag and demo password display | Being added on the API side: service token + `X-Copilot-Actor` (stored as `decided_by` and `reply_retried_by`). Sessions, password check and the demo flag live in the Next.js server. **Demo flag resolved:** `DEMO_MODE=true` in the web server's environment (banner and sign-in demo access). | **Resolved in milestone 9 (ADR 0009):** the API enforces no email and the daily reset in demo mode, and `GET /dashboard/config` reports `demo_mode` and `demo_reset_at`; the banner copy follows the API's values (D-49) | Sign-in screen designed in 21.1 |
| G-7 | Test form signing and caps | Its own signed route `POST /webhooks/test-form` with its own secret (separate from n8n's `WEBHOOK_SECRET`, which the web server never holds); 429 with `Retry-After` at the test form's caps | The web server signs in a Server Action; the test form's secret stays server-side | 429 state in 20.3 |
| G-8 | Which sentence of the draft relies on which policy chunk | Only a list of cited chunk ids | Optional later: sentence-level citation spans | Citations listed under the draft (section 18) |
| G-9 | What exactly triggered a reason (the money phrase, the injection sentence, the unrecognised sentence) | Reason codes only | Optional later: `approval_reason_details` with short excerpts | Fixed explanations (16.3) |
| G-10 | Reprocessing a failed ticket from the dashboard | **Resolved:** `POST /tickets/{id}/reprocess` (202; n8n and test-form tickets; stores `reprocessed_by` / `reprocessed_at`; test-form runs count against its caps) | Done | "Reprocess ticket" in the failed notice (20.3); CLI wording only for demo and eval tickets |
| G-11 | Order lookup outcome (`found`, `found_by_email`, `not_found`, `none_for_email`, `not_needed`) | Not on `Ticket`; inferable from `order_snapshot`, reasons and `tool_calls` | Add `order_lookup` to `Ticket` | Infer: snapshot → found; `order_not_found` reason → not found; otherwise "No order referenced" |
| G-12 | Live updates | None | Optional later: SSE for ticket status | Polling (20.1) |
| G-13 | Report summaries with headline numbers for the reports list | Summary has week, completeness, version only | Optional: add `tickets` to `WeeklyReportSummary` | List shows week, state and generated time |
| G-14 | Week state (partial / open / complete) in the reports list | `GET /reports/weekly` summaries have `is_complete` but no `state` (only the full report's `week.state` has it) | Add `state` (and `closes_at`) to `WeeklyReportSummary` | Derived in the web app: `is_complete` → Complete; otherwise Partial while the week has not ended (UTC), else Open. The detail page uses the real `week.state`. If the two disagree, the detail page wins. |
| G-16 | A structured reason when a ticket failed because of the daily LLM budget | **Resolved (a3845ca, migration 0009):** `Ticket.failure_reason` is `"llm_budget"` or null, set from the exception type | None | 20.3 uses `failure_reason`; the "daily LLM budget reached" substring is a fallback only when the field is absent (D-51) |
| G-15 | Filtering the queue by source (for example hiding test or demo tickets) | No `source` filter on `GET /tickets` | Add `source` (repeatable) to `GET /tickets` | No source filter in v1; the source tag on each row identifies test tickets |

**Dependencies the design implies (each needs an ADR under CLAUDE.md):** `@phosphor-icons/react` (icons). Nothing else: fonts come from `next/font` (part of Next.js), dialogs use native `<dialog>`, charts are hand-built SVG, markdown is offered as a download and shown raw (no markdown renderer).

---

## 27. Decisions and conflicts

Every resolved conflict between skill output, other skills, agents and repository rules is recorded here. Format: ID, decision, conflict, resolution, decided by.

| ID | Decision | Conflict | Resolution | Decided by |
|---|---|---|---|---|
| D-1 | Base style: Swiss minimalism + data-dense dashboard | UI/UX Pro Max `product` search recommends "Glassmorphism + Flat Design" for SaaS | Rejected glassmorphism (brief bans glass and glow; it also hurts contrast). Used the design-system and `style` results instead. | ui-ux-architect |
| D-2 | Accent petrol `#136B78`; orange reserved for money | Design-system palettes: blue + orange CTA, navy + green CTA | Orange cannot be both the call to action and the money warning; green cannot be both accent and success. Took the Productivity Tool direction (blue-green) and the B2B Service ink neutrals, darkened for white-text AA. | ui-ux-architect |
| D-3 | IBM Plex Sans + IBM Plex Mono | Design-system type: Calistoga + Inter; Outfit + Work Sans | Display serif is for marketing; Inter alone is the generic AI-dashboard look; the brief asks for an own identity. Plex comes from the skill's "Financial Trust" and "Developer Mono" pairings; Plex Mono replaces JetBrains Mono for family cohesion. | ui-ux-architect |
| D-4 | No GSAP, no scroll reveals; CSS transitions only | Design-system "Motion" attached a GSAP scroll-reveal snippet | New dependency (CLAUDE.md) and marketing-page motion; the motion dial was set to 2 (subtle). | ui-ux-architect |
| D-5 | App structure, not "Hero + Features + CTA" | Design-system pattern is a landing page | Not applicable to a signed-in dashboard. The demo's first-visit explanation is a dismissible notice in the inbox. | ui-ux-architect |
| D-6 | Light mode only in v1; tokens ready for dark | The style supports dark mode; the stack searches recommend complete dark schemes; the design-system lists "dark mode by default" as an anti-pattern | A dark mode doubles the review matrix (4 widths × 2 themes) and every contrast check. Deferred; semantic tokens make it a later, separate change that must be designed and checked, not inverted. | ui-ux-architect |
| D-7 | UI text 14 px on desktop; 16 px for reading text and for inputs below 768 px | Skill rule `readable-font-size`: 16 px minimum body | 16 px minimum applies to mobile; the dense desktop tool uses 14 px UI text (the skill's data-dense style specifies 12 to 14 px), while everything read closely is 16 px and mobile inputs are 16 px to avoid iOS zoom. 12 px is used only for captions, never sentences. | ui-ux-architect |
| D-8 | 32 px default controls; 44 px on coarse pointers; 24 px absolute minimum | Skill's 44 pt touch-target rule vs the dense dashboard style | The skill's own `web-target-size` rule says web conformance is 24 px and native 44 pt guidance should not be assumed for web; coarse pointers still get 44 px. | ui-ux-architect |
| D-9 | Phosphor icons, weight regular | The brief suggests lucide as an example; UI/UX Pro Max's default icon library is Phosphor | Followed the skill's documented default; one library only. Needs an ADR before installing (CLAUDE.md dependency rule). | ui-ux-architect (orchestrator to confirm with the ADR) |
| D-10 | Hand-built SVG charts; no chart library | Skill `chart` results recommend Recharts / Chart.js | Four simple chart kinds with small datasets; avoids a dependency and its ADR, and keeps full control of tokens and accessibility. Revisit with an ADR if charts grow. | ui-ux-architect |
| D-11 | Toasts auto-dismiss after 5 s but pause on hover and focus, and never carry the only path to an action | Skill: auto-dismiss in 3 to 5 s | Kept 5 s; added pause and redundancy for WCAG 2.2.1 (timing adjustable). | ui-ux-architect |
| D-12 | Mark optional fields "(optional)" instead of asterisks on required ones | Skill rule `required-indicators` suggests an asterisk | Our forms are mostly required fields; marking the few optional ones (GOV.UK pattern) is clearer and still satisfies the rule's goal, with a sentence at the top of each form. | ui-ux-architect |
| D-13 | No press-scale feedback; color change only | Skill rule `scale-feedback` (0.95 to 1.05 on press) | The skill's own "stable interaction states" rule prefers no layout-affecting transforms; scale on dense rows and buttons looks jittery. | ui-ux-architect |
| D-14 | `docs/DESIGN.md` is the only design source; `--persist` not used | UI/UX Pro Max's Step 2b writes `design-system/<project>/MASTER.md` and page overrides | CLAUDE.md makes `docs/DESIGN.md` the single source of truth; a second master file would compete with it. | ui-ux-architect |
| D-15 | No bulk actions | Skill `ux` result "Bulk actions: allow multi-select and bulk edit" | Bulk approval would bypass the per-ticket money decision that CLAUDE.md requires. | ui-ux-architect |
| D-16 | No streaming text; processing notice + polling | Skill `ux` result "AI streaming: stream token by token" | The agent runs in the background after the webhook returns; there is no stream to show. | ui-ux-architect |
| D-17 | Approve / edit / reject is the AI feedback loop; no thumbs | Skill `ux` result "AI feedback loop: thumbs up/down or regenerate" | The decisions are the feedback and are counted in stats and reports; the API has no regenerate action. | ui-ux-architect |
| D-18 | Frontend Design's boldness is spent on the approval slip; marketing-page guidance applies loosely | Recorded in `docs/DESIGN-SKILLS.md`: parts of Frontend Design target marketing pages (heroes) | This file wins for the dashboard. The frontend engineer may refine the slip's craft within the tokens; anything beyond the tokens comes back here first. | ui-ux-architect (conflict noted by frontend-engineer) |
| D-19 | Keyboard approval always goes through a dialog | Queue speed vs safety | `a` opens a dialog (Enter confirms for non-money tickets; money tickets need a deliberate confirmation). Mouse users get one-click approve only on non-money tickets. | ui-ux-architect |
| D-20 | Categories are text, not colored chips | The brief asks for category colors | Category colors exist as tokens for charts only; in lists and detail a category is not a state and coloring it would compete with status and risk colors. | ui-ux-architect |
| D-21 | Sign-in display name: 1 to 80 characters; reserved and look-alike system names refused, with specific error copy (21.1) | v1 of this file allowed 200 characters (taken from `ResumePayload.decided_by`, max 200); the API review set 80, the limit of the `X-Copilot-Actor` header, and reserves system names | The API's limits win: the field enforces 80 client-side and shows the server's reserved-name refusal on the field. | API review via orchestrator; applied by ui-ux-architect |
| D-22 | The test form posts to its own signed route `POST /webhooks/test-form` with its own secret | v1 said the test form signs with the n8n webhook secret through the same webhook (21.7, G-7) | Separate credential per caller: the web server never holds n8n's `WEBHOOK_SECRET`. Wording in 21.7 and G-7 corrected; the screen itself is unchanged. | API review via orchestrator; applied by ui-ux-architect |
| D-23 | "Automatic" decisions are identified only by `decision_action = auto`, never by `decided_by` | v1's decision record mapped the label from `decided_by` ("for `auto`") | `decided_by` is operator-chosen text and must never make a human decision look automatic (or the reverse). 16.5 and 21.3 now key off `decision_action`. | API review via orchestrator; applied by ui-ux-architect |

| D-24 | **Accepted.** Component size variables (`--size-dialog-sm/-md`, `-drawer`, `-toast`, `-aside`, `-tooltip`, `-chart`), utilities `h-app`, `top-app`, `grid-cols-hbar`, `grid-cols-aside`, variants `short:` and `tall:` | Not in v1's token block; added in `web/app/globals.css` during the build | Every value matches a size the spec already named (or, for the tooltip and chart height, fills a gap), and centralising them follows "no one-off values". Recorded in sections 8 and 11. Future additions come here first. | frontend engineer via orchestrator; accepted by ui-ux-architect |
| D-25 | **Accepted.** "Reprocess ticket" on failed n8n and test-form tickets; icons `ArrowUp`/`ArrowDown` for sort; text-only previous/next week links; Phosphor SSR import `@phosphor-icons/react/ssr` | v1 said there is no dashboard action for failed tickets (G-10), did not map sort icons, and named `dist/ssr` | The API now provides `POST /tickets/{id}/reprocess`, so G-10 is resolved and 20.3 specifies the action, its copy and its errors. No confirmation dialog: it re-runs one ticket's processing and sends nothing to the customer (a real model run costs a few cents; test-form runs stay under the form's caps). Icon map and import path updated in section 10. | frontend engineer via orchestrator; accepted by ui-ux-architect |
| D-26 | **Accepted.** Horizontal bar charts are HTML rows inside one `role="img"` with a table view, not SVG | v1 said all charts are SVG | Same accessibility contract (one labelled image, table equivalent, text summary) with better text wrapping for long labels. Section 19 updated. | frontend engineer via orchestrator; accepted by ui-ux-architect |
| D-27 | **Accepted.** The sign-in "Your session ended" notice shows only when an expired or invalid session cookie was present | v1 did not say what a first visit shows | A first-time visitor did not have a session, so the notice would be false. 20.3 updated. | frontend engineer via orchestrator; accepted by ui-ux-architect |
| D-28 | **Accepted.** Money facts as a money-tinted band; "Waiting 2 h" on rows (already in 14.8, no change); delivery copy for undecided email tickets and failed processing; `DEMO_MODE` web flag for the banner and demo access on sign-in; test-form notice titled "Nothing is emailed" | Small presentational and copy additions beyond v1 | All use existing tokens and pass contrast (money-fg on money-bg 7.24:1). Sections 12.1, 14.6, 16.2, 21.1 and 21.7 updated. Condition: `DEMO_MODE` exposes the real dashboard password on the sign-in page, so it is set only on the public demo deployment. | frontend engineer via orchestrator; accepted by ui-ux-architect |
| D-29 | **Rejected.** In edit + money mode, appending the money dialog's note to the editor's note | Two separate "note" fields for one decision, silently joined | One decision, one note: two fields invite duplicate or contradictory text, and the joined text can exceed the API's 2,000-character note limit after each field passed its own check. **Frontend change:** when the money dialog confirms an edited reply, hide its note field and show the editor's note read-only ("Your note: …", nothing when empty); send only the editor's note. Approving the draft as is keeps the dialog's note field. Spec in 15.6. | ui-ux-architect (frontend engineer's departure via orchestrator) |
| D-30 | **Accepted with a fix.** Ticket not found renders in place with HTTP 200 | v1 assumed a real 404 from `not-found.tsx` | A Next 16 streaming limitation; the status code does not matter to a signed-in operator, the content and copy are the same. **Frontend change:** `generateMetadata` must return the title "Ticket not found" when the API answers 404 (it currently returns "Ticket" for every failed load, which is right only for other errors), and focus must land on the not-found h1 after navigation (22.2). Revisit when Next.js fixes it. | frontend engineer via orchestrator; accepted by ui-ux-architect |

| D-31 | Anything labelled "now" on Stats is the live count from `GET /tickets/summary`; every windowed figure carries its window in the strip heading | Review m6: Stats showed "Needs approval now" = 282 (windowed `approvals.pending`, as v1's 21.4 specified) while the Inbox badge showed 354 (live) | v1's spec was wrong: "now" promised a live number. 21.4 now uses the summary count, puts the windowed figure in the context line, and falls back to an explicitly windowed label if the summary fails. **Frontend change:** fetch the summary on Stats; update KPI labels and strip headings. | design reviewer via orchestrator; decided by ui-ux-architect |
| D-32 | Reply section heading follows `status` and `decision_action`: "Rejected draft" for rejected tickets; "(edited)" only for `decision_action = edit`; auto-approved replies say they were composed from verified facts | Review m4: rejected drafts were headed "Final reply" and auto-approved replies showed "(edited)", because v1's 16.5 keyed "(edited)" off final ≠ draft | Spec tightened with an outcome table in 16.5 (headings, helper lines, disclosures). **Frontend change:** implement the table. | design reviewer via orchestrator; decided by ui-ux-architect |
| D-33 | Line items show the line total, with "€24.00 each" under it when quantity > 1 | Review m5: "4 × Stoneware Mug €24.00" was ambiguous in a money decision; v1 said only "and the price" | Money must be unambiguous (24). Spec in 21.3 item 4. **Frontend change.** | design reviewer via orchestrator; decided by ui-ux-architect |
| D-34 | "Taking longer than usual" attention notice after 2 minutes from `created_at`; polling slows to 30 s | Review m10: a ticket stuck in `received` for 36 minutes still said "usually takes a few seconds"; v1 had no stuck state | Spec in 20.1 with exact copy. **Frontend change.** | design reviewer via orchestrator; decided by ui-ux-architect |
| D-35 | `Kbd` hints and key mentions in tooltips only at `(min-width: 1280px) and (pointer: fine)` | Review m14: key caps showed on a 375 px touch phone; v1 said ">= 1280 px" but did not mention coarse pointers | Spec in 22.4. **Frontend change.** | design reviewer via orchestrator; decided by ui-ux-architect |
| D-36 | h3 inside sections and panels uses `text-body` weight 600 (14 px); h2 and h3 outside panels use `text-heading` | Review m13: "Shipments" was 13 px, smaller than body; v1 gave h2 and h3 the same 16 px role, which is too heavy for sub-headings in the dense evidence rail | No new size; sub-headings are never below body size. Spec in 7.2/7.3. **Frontend change.** | design reviewer via orchestrator; decided by ui-ux-architect |
| D-37 | No blur validation before the first submit; every submit validates everything | Review m3: the blur error pushed the submit button so the click was lost, and only one error showed; v1 (following the skill's `inline-validation` rule) validated format on blur from the start | Departure from the skill's blur-first rule: an error appearing under a moving pointer is worse than a slightly later message. Spec in 15.3. **Frontend change.** | design reviewer via orchestrator; decided by ui-ux-architect |
| D-38 | Failed-replies notice is one line linking to the All view; the orientation notice starts collapsed below 768 px | Review m11 and m15: no path to the failed tickets; notices pushed the queue below the fold at 375 px | Rows now carry `reply_status` (G-4 partly resolved), so the link plus the "Send failed" badge finds them. Spec in 12.1 and 21.2. **Frontend change.** | design reviewer via orchestrator; decided by ui-ux-architect |
| D-39 | No focus ring on script-only focus targets (`tabindex="-1"` headings and dialog titles); every tab-order element keeps it | Review o6: a petrol ring around a dialog title reads like a text field; v1 required the ring on everything focused | WCAG 2.4.7 concerns keyboard-operable components; these headings are not operable and are still announced. The error summary keeps its border as the marker. Spec in 22.2. **Frontend change.** | design reviewer via orchestrator; decided by ui-ux-architect |

| D-40 | **Accepted.** KPI strip headings on Stats are visually hidden h2s | D-31 said the strip "says so in its heading" without saying the heading is visible | The window is visible right above the strips (page header + window control), and the one live figure is labelled "now"; a second visible window label would repeat it. Visible again if a strip ever moves away from that header. | frontend engineer via orchestrator; accepted by ui-ux-architect |
| D-41 | **Accepted.** `keys:` custom variant (`(min-width: 80rem) and (pointer: fine)`) gates key caps and key mentions | Not named in v1 | Recorded in section 8 and 22.4; the single place for that media query. | frontend engineer via orchestrator; accepted by ui-ux-architect |
| D-42 | **Confirmed.** Chart panel titles stay `text-heading` even as h3 | D-36 could be read as "every h3 is 14 px" | D-36 covers sub-headings inside a panel's content; a panel's own title is a panel title (7.2). Clarified in 7.3. | frontend engineer via orchestrator; confirmed by ui-ux-architect |
| D-43 | **Accepted.** "AI-generated" tag on the reply only when the shown text is the unchanged AI draft | v1 tagged the "AI draft" heading only; D-32 added outcome headings without saying where the tag goes | Labels AI text truthfully (skill `ux` "AI disclaimer"): untagged edited replies are a person's, auto-composed replies are code's. Spec in 16.5. | frontend engineer via orchestrator; accepted by ui-ux-architect |

| D-44 | Every text-styled link is underlined at rest; un-underlined only for nav items, wordmark, queue rows, segmented links, button-styled links and icon back links | Review round 2 N1: "Show all tickets" inside a notice sentence was distinguished by color only (axe `link-in-text-block`, WCAG 1.4.1); v1's 14.4 said "underline on hover and always inside prose", which left notices and table cells ambiguous | Underline by default is simpler to enforce than "inside prose" (section 15.3a). **Frontend change:** add `underline underline-offset-2` to the default link style (hover `decoration-2`); keep an un-underlined variant only for the listed contexts; check every `linkClasses` use. | design reviewer via orchestrator; decided by ui-ux-architect |
| D-45 | Failed-replies notice shortened to one visible line ("{n} replies not sent." + "Show all tickets", rest of the sentence visually hidden) in a new compact notice variant; search and category share one row at >= 1280 px | Review round 2 N2: the D-38 sentence wrapped to three lines in the 384/420 px queue and the first row started at y≈611 at 1440 | Keeps the first ticket high in the agent's main view without losing the screen-reader explanation. Spec in 12.1, 14.14, 15.2. **Frontend change.** | design reviewer via orchestrator; decided by ui-ux-architect |
| D-46 | Queue row line 3 stays one line: badges, order number, confidence, then category, which truncates first | Review round 2 N3: with three badges the order number wrapped to its own line | Order number is evidence and must stay visible; category is also shown on the ticket. Badges wrap whole only as a last resort. Spec in 14.8. **Frontend change.** | design reviewer via orchestrator; decided by ui-ux-architect |

| D-47 | **Confirmed as built (0171613).** When badges fit alone but not with the order number and confidence, the badges wrap whole inside their group, and the order number and confidence stay together beside them on the right; the category hides below 2.5rem | D-46 covered "badges alone too wide" but not this in-between case (seeded row "Approved with edits · Security · Send failed · #1044 · 45% Low" in the 384 px queue) | It keeps D-46's priorities: nothing that may not shrink is clipped, the order number stays visible and next to its confidence, and only whole badges move. 2.5rem matches the "about 4 characters" threshold. Spec in 14.8. No code change. | frontend engineer via orchestrator; confirmed by ui-ux-architect |

| D-48 | UI copy states only what is true today: the demo banner mentions sample data and the shown password, not a reset schedule or "no emails"; ticket not-found and decision 404 copy has no reset wording | Code review after 464f9a0: the banner (from v1's 12.1) claimed "resets every day at 03:00 UTC. No emails are sent.", and not-found / decision-404 copy blamed "the daily demo reset" on every deployment; no reset exists yet, and `DEMO_MODE` is web-only, so it does not stop the API outbox | CLAUDE.md: never claim behaviour the product does not have. Exact copy in 12.1 and 20.3. Milestone 9 (reset job and public-demo safeguards) may restore reset/no-email wording through a new decision once enforced. **Frontend change:** `web/app/(app)/layout.tsx` banner, `web/app/(app)/(queue)/tickets/[id]/not-found.tsx`, `web/lib/action-result.ts` (`not_found`). | code reviewer via orchestrator; decided by ui-ux-architect |
| D-49 | Demo and budget copy follows what the API enforces and reports, never the web flag alone: the banner states no email and the daily reset only when `GET /dashboard/config` says `demo_mode` and gives `demo_reset_at` (time formatted in UTC, never hard-coded); demo approvals never say "send"; an approved reply the demo did not email shows a neutral "Not emailed" delivery state with no retry; a budget failure is an attention notice with a reprocess hint; the global budget-reached state shows on the queue and the test-email page only; today's spend appears once, as a line on Stats | Milestone 9 enforces no email and the daily reset in the API (`DEMO_MODE`, `DEMO_RESET_HOUR_UTC`) and adds a daily LLM budget (`LLM_DAILY_BUDGET_USD`), so D-48's restrictions can be lifted where, and only where, the API confirms the behaviour | Truthful copy (D-48 still applies when the API does not confirm demo mode). Budget-reached is attention, not danger: nothing is broken, it is a limit that clears on a schedule. No meter or chart for spend: it is a cost guard, not an operator KPI. Mock mode (`applies = false`) never shows any budget UI. Exact copy and states in 12.1, 14.7, 16.2, 20.3, 20.4 and 21.4; G-6 resolved; G-16 opened. **Frontend change:** `web/app/(app)/layout.tsx` (banner from the API config), the decision bar and both approve dialogs, `web/components/ticket/delivery.tsx` (Not emailed), approve toasts, the queue and test-email budget notices, the failed-ticket notice and Reprocess state, the Stats spend line, ticket `not-found.tsx` (demo reset sentence). | orchestrator (milestone 9, ADR 0009); decided by ui-ux-architect |
| D-50 | **Accepted, one copy change, one log addition.** Choices made in the D-49 build (22de1d9) where this document was silent: (1) the sign-in demo password needs web `DEMO_MODE` and API `demo_mode = true`; on a mismatch the notice is absent with no visible explanation, and the server logs a warning instead; (2) demo edit mode says "Save edited reply" / "Review and save…"; (3) the non-demo "not queued" toast gets a pointer to the reason: "Approved. The reply was not queued for sending; see the Delivery section."; (4) a leading "not emailed:" in `reply_error` is stripped before display; (5) the queue budget notice sits above the failed-replies and orientation notices; (6) the Stats spend line is hidden in the empty-window state | Frontend questions after 22de1d9 (item 1 came from code review) | (1) Security outranks the UI/UX Pro Max rule `empty-nav-state` ("explain why instead of silently hiding"; a Quick Reference rule, the dataset search returned no verified match): the explanation is for the operator, not the anonymous visitor, and a visitor message would reveal the deployment's state; the operator gets it in the server log and, once signed in, in D-48's banner. (3) UI/UX Pro Max `error-recovery` (dataset: "Provide clear next steps"): a toast that reports a non-send must say where the reason is. (5) Notices stack by urgency. (6) No ticket in the window means no ticket spend; the budget-reached notices live elsewhere. **Frontend change:** `web/lib/demo-copy.ts` `approvedToast` (new non-demo string, update `web/tests/unit/demo-copy.test.tsx`); a one-time server-side warning where `demoPasswordToShow` returns null while `DEMO_MODE` is on (cause only, never the password). Everything else is already as built. | frontend engineer and code reviewer via orchestrator; decided by ui-ux-architect |
| D-51 | (1) A budget failure is recognised by `failure_reason === "llm_budget"`; the "daily LLM budget reached" substring is a fallback only when the field is absent. (2) The misconfigured-demo banner (web `DEMO_MODE` on, API `demo_mode` false or config unreadable) no longer mentions sample data or a shown password; it becomes an attention-tone warning: at >= 768 px "Demo mode is not confirmed by the API, so approved replies to email tickets may be sent to customers."; below 768 px "Demo not confirmed: replies may be emailed." | Full-branch code review after 54d0f75: (1) the API added `Ticket.failure_reason` (a3845ca, migration 0009), closing G-16; (2) D-48's fallback sentence "Anyone with the demo password, shown on the sign-in page, can make changes." appears only in the state where D-50 hides the password, so it was false wherever it showed | Truthful copy (D-48): in this state nothing is known about sample data, reset or the password, but one thing matters to the signed-in operator: the API is not in demo mode as far as the dashboard can tell, so approvals may email real customers. That is a safety warning, so attention tone with icon and text (not color alone), still not dismissible. Contrast: `attention-fg` on `attention-bg` and `attention-icon` on `attention-bg` are already in 6.3. A `failure_reason` of null does not fall back to string matching, so a new API never relies on text. **Frontend change:** `web/app/(app)/layout.tsx` (fallback banner copy, tone and icon), the failed-ticket budget recognition (use `failure_reason`, keep the substring only when the field is missing), the `Ticket` type, and their tests. | code reviewer via orchestrator; decided by ui-ux-architect |
| D-52 | **All four findings accepted.** M9-1: the queue budget notice's visible text becomes "Daily AI budget used up until {HH:MM} UTC." (hidden continuation " New tickets fail until then; failed tickets can be reprocessed after that."), with a no-break space before "UTC"; wrapping stays allowed. M9-2: approval-rate captions say "approved or auto-approved, of decided tickets", and the chart summary says "Share of each day's decided tickets that were approved or auto-approved, per day (UTC). {n} day(s) with decisions." M9-3: the money dialog ends with "Demo: nothing is emailed." in demo mode ("Test ticket: nothing is emailed." for test tickets), like the quick dialog. M9-4: citation source path = `doc_title` plus the `heading` segments after the title, joined with " › " | Milestone 9 design review of 54d0f75 (approved, with findings M9-1 to M9-4) | M9-1: the compact notice (D-45) is one line by design; shortening keeps the term "Daily AI budget" used by the other notices, and the no-break space prevents the reported "until / 00:00 UTC." split if it still wraps. M9-2: `approval_rate` counts decisions (`auto`, `approve`, `edit`) over decided tickets, not deliveries (`api/app/stats/queries.py`), so the new wording is true in every mode. M9-3: both approve dialogs say the same thing about email. M9-4: `heading` is the full path from the H1 (`api/app/rag/chunking.py`, separator " > "), so prefixing `doc_title` repeated it. **Frontend change:** the queue budget notice copy; `web/app/(app)/stats/page.tsx` and `web/app/(app)/reports/[week]/page.tsx` (caption); `web/components/stats/stats-charts.tsx` (summary); the money dialog's demo and test line; `web/components/ticket/citations.tsx` (source path); and their tests. **API note (not a design gate):** the weekly report markdown says "Approval rate (reply sent, of decided)" (`api/app/analytics/render.py`), and the stats and analytics model field descriptions say "Replies sent"; the same wording would keep them true. | design reviewer via orchestrator; decided by ui-ux-architect |

Agent conflicts raised so far: D-18 (Frontend Design), D-21 to D-23 (API review corrections), D-24 to D-30 (frontend build departures), D-31 to D-39 (design review, 6f3c397), D-40 to D-43 (frontend questions after b504dcc), D-44 to D-46 (design review round 2, adbb861), D-47 (frontend question after 0171613), D-48 (code review after 464f9a0), D-49 (milestone 9 public-demo safeguards, ADR 0009), D-50 (frontend and code-review questions after 22de1d9), D-51 (full-branch code review after 54d0f75), D-52 (milestone 9 design review of 54d0f75).

---

## 28. Change log

| Date | Change | By |
|---|---|---|
| 2026-12-12 | v1 created with UI/UX Pro Max before any screen was built. | ui-ux-architect |
| 2026-12-12 | API review corrections on top of a994705: sign-in name 1 to 80 characters with reserved-name errors (D-21); test form's own route and secret (D-22); automatic decisions from `decision_action` only (D-23). | ui-ux-architect |
| 2026-12-12 | Frontend build departures decided (built at 384671f): accepted D-24 to D-28 and D-30 (with a title fix), rejected D-29 (one note per decision). G-6 demo flag and G-10 resolved; G-14 (report state) and G-15 (source filter) added. | ui-ux-architect |
| 2026-12-12 | Spec changes from the design review (6f3c397): D-31 to D-39 (live "now" counts, reply headings by outcome, line totals, stuck-processing notice, key hints on fine pointers only, h3 size, validation timing, notices, focus on script targets); clarified reason order within groups, horizontal bar baseline, empty delivery copy. G-2 and G-5 resolved, G-4 partly. | ui-ux-architect |
| 2026-12-12 | Frontend questions after b504dcc: D-40 hidden strip headings accepted, D-41 `keys:` variant recorded, D-42 panel titles stay `text-heading`, D-43 AI-generated tag rule. No code changes required. | ui-ux-architect |
| 2026-12-12 | Review round 2 (adbb861): D-44 links always underlined (new 15.3a), D-45 one-line failed-replies notice + compact notice variant + one-row search/category at >= 1280 px, D-46 queue row line 3 overflow order. | ui-ux-architect |
| 2026-12-12 | D-47: confirmed the built wrapping of queue row line 3 when badges fit alone but not with the order number and confidence (0171613). | ui-ux-architect |
| 2026-12-12 | D-48: demo banner, ticket not-found and decision-404 copy limited to what is true today (no reset schedule, no "no emails" claim); G-6 note and user description updated. | ui-ux-architect |
| 2026-12-12 | D-49: milestone 9 public-demo safeguards. Banner copy from API `demo_mode` / `demo_reset_at`; demo approve labels, dialogs and toast; "Not emailed" delivery state; daily LLM budget notices (failed ticket, queue, test email) and the Stats spend line; demo reset sentence on ticket not-found; G-6 resolved, G-16 added; user description updated. | ui-ux-architect |
| 2026-12-12 | D-50: D-49 build choices confirmed (sign-in demo password needs API confirmation, silent to visitors and logged for operators; demo edit labels; "not emailed:" prefix stripped; budget notice first in the queue; spend line hidden in the Stats empty state); non-demo "not queued" toast now points to the Delivery section. | ui-ux-architect |
| 2026-12-12 | D-51: budget failures recognised by `failure_reason` (G-16 resolved; substring only as a fallback for an older API); misconfigured-demo banner replaced by an attention-tone "Demo mode is not confirmed" warning with no sample-data or password claim. | ui-ux-architect |
| 2026-12-12 | D-52: milestone 9 review findings. Shorter one-line queue budget notice with a no-break space in the time; approval-rate captions no longer say "sent"; money dialog gets the demo/test email line; citation source path format without the repeated title. | ui-ux-architect |

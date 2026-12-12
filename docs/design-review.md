# Design review: Support Copilot dashboard (milestone 8)

- **Reviewer:** `design-reviewer` agent (independent of the frontend engineer), skill Impeccable.
- **Date:** 2026-12-12
- **Branch:** `feat/dashboard`
- **Standard:** `docs/DESIGN.md` v1 including decisions D-1 to D-30.
- **Stage:** 4 (initial visual review) and 5 (Impeccable audit). Screenshots in `docs/screenshots/before/`.
- **Result:** 0 critical, 2 major, 16 minor, 9 optional. Changes requested (verdict at the end).

DEGRADED: single-context (delegated run). Impeccable's critique normally runs its design review and its detector pass as two isolated sub-agents. I ran both in this one context because I am already a delegated sub-agent and a second agent would have changed the same shared database. To keep the design judgement independent of the detector, I wrote every finding from the browser before I read any detector output.

---

## 1. Method

### Impeccable playbooks used

| Playbook | What I took from it |
|---|---|
| Setup (`impeccable context`) | Ran from the project root. No PRODUCT.md; `docs/DESIGN.md` loaded as the design authority. |
| Mode | **Operate**: users finish tasks here, so I judged scanability, consistency and how the product is really used. |
| `critique` + `critique-rubric.md` | Nielsen heuristics scored 0 to 4, the cognitive-load checklist, personas (Alex power user, Sam accessibility user, plus two project personas from DESIGN.md section 3.1), and P0 to P3 severity. |
| `audit` | The five audit dimensions with a health score, axe, and the detector (Assessment B). |
| `adapt` | Behaviour at 320, 375, 768, 1280 and 1440 px, an 812x375 landscape phone, coarse pointers and 400% zoom reflow. |
| `harden` | Long text, long tokens, large lists, missing data, an API outage, 409/503/429 responses, an expired session, a stuck reply. |
| `craft-floor.md` | Used as the quality bar. Where DESIGN.md pins a choice (the 4 px left rules, the 2 px selected bar), DESIGN.md wins over Impeccable's general defaults. |
| `polish` | Not run: this review only reports problems and fixes nothing. Polish runs after the fixes. |

### Running the app

- **Commit reviewed:** `5912f0b74ef5bbe450d44f08fb87663dbba77f75`. The working tree was clean apart from the new screenshot folder.
- **API:** `uv run uvicorn app.main:app` on 127.0.0.1:8100 with `LLM_MOCK=true` and throwaway secrets that existed only in the shell and in a scratch file outside the repository. Before starting it I ran `app.migrate`, `app.rag.ingest` and `seed_demo --extra 60`. The demo tickets already existed, so it created none.
- **Dashboard:** production build (`pnpm build`, then `pnpm start -H 127.0.0.1 -p 3100`). `next start` warns that the config sets `output: standalone`. It served correctly, but production runs `node .next/standalone/server.js` (the Dockerfile).
- **Database:** the existing `support-copilot-db-1` container (left running).
- **Data:** 997+ tickets (e2e and eval history plus seeds). I created 16 more through the signed n8n webhook and the test-form route: a money refund, an unknown order, an 80-line email from a 98-character address with a long URL, a prompt-injection email, a product question with no order, a non-English email, a long-reply ticket, three delivery tickets, a ticket whose processing failed and a test-form ticket. Following the e2e suite's own method, I set some states directly in the database: `draft_promises_money` added to the refund ticket; the long-reply draft made longer; one n8n ticket set to `failed` with an error message; and one reply's `reply_claimed_at` moved 20 minutes back so it counts as stuck. I drove delivery outcomes through the real outbox (claim, then report the result). Draining the outbox also marked other approved replies as failed, which is why the inbox notice rises from 5 to 10 failed replies in later screenshots.
- **Browser:** Playwright (Chromium, from `web/node_modules`) driven by scripts kept in the session scratchpad. Viewports: 375x812 (touch, coarse pointer), 768x1024, 1280x800 and 1440x900, plus 320x640 and 812x375.
- **Accessibility:** axe-core 4.14.1, installed in a scratch folder outside the repository and injected into the page. Rule sets: WCAG 2.0/2.1/2.2 A and AA plus best practice. 35 scans covering every screen at 1440 and 375, the money dialog, the mobile drawer and sign-in with errors.
- **Deterministic scan (Assessment B):** `impeccable detect --json` on `web/app` and `web/components`, on the live `/sign-in` page at 1440x900 and 390x844, and on saved snapshots of five signed-in pages with their CSS inlined. The detector cannot sign in, so these snapshots were its only way to see the signed-in pages.
- **Interactions tested for real:**
  - Keyboard flow from the skip link through the shell.
  - `j`/`k`, `/`, `[` and `?`; switching single-key shortcuts off (the `j`, `a` and `?` keys then did nothing) and on again; a `j` typed in the search field.
  - Quick approve: `a` then Enter.
  - The money dialog: initial focus on the title, the confirm button disabled with its reason, Esc returning focus, Cancel sending nothing, then the checkbox, a note and the approval.
  - Mouse approve on n8n tickets; edit with Esc, the discard dialog and send edited; reject with a reason.
  - Retrying a failed reply (no dialog) and opening the stuck-reply dialog (focus on Cancel).
  - Reprocessing a failed ticket.
  - Filters, views, search with no match and Load more by keyboard (focus moves to the first new row).
  - The test form: examples, the replace-text confirmation, validation, a successful submission, 429, the form turned off (503) and the API down.
  - Sign-in: empty name, a reserved look-alike name ("P0licy Gate"), a wrong password, the rate limit, show password and an expired cookie.
  - A decision made while the API was down (503 copy, dialog kept open).
  - Reduced motion (dialog transforms removed, 120 ms fade) and forced colours.

---

## 2. Verdict summary

The approval moment, the core of the product, is well built: the slip, the money facts band, the money dialog with its required checkbox, keyboard approval that always opens a dialog, and a decision record with a next-ticket button. Copy, error handling and keyboard support are better than most dashboards. Two defects break the layout or a control at the primary desktop widths, so this commit cannot be approved:

1. **M1:** on every ticket with an order (most tickets), the document becomes scrollable at 1280 px and wider, so the whole app shell can scroll out of view.
2. **M2:** at 768 px and wider the inbox category filter collapses to an empty 58 px box with no visible label or value.

Both fixes are small and local.

---

## 3. Findings

Severity: **critical** = blocks a task (P0); **major** = significant difficulty or a WCAG AA failure, fix before merge (P1); **minor** = has a workaround, fix in the next pass (P2); **optional** = polish (P3). All screenshot paths are under `docs/screenshots/before/`.

### Critical

None.

### Major

**M1. At 1280 px and wider, tickets with an order make the whole page scrollable, and the app shell scrolls away**
- **Screen:** `/tickets/[id]` for any ticket with an `order_snapshot`. Seen on the money, security, test-form and approved tickets.
- **Viewport:** 1280, 1440 (anything 1280 px or wider).
- **Evidence:**
  - `ticket-awaiting-money-1440.png` and `ticket-awaiting-money-1280.png`: full-page captures, 1477 and 1521 px tall instead of 900 and 800, with a blank canvas below the app.
  - `bug-document-scroll-after-wheel-1440.png`: one mouse-wheel turn over the sidebar scrolls the window 577 px. The wordmark and navigation leave the screen and the lower 64% of the window is empty.
  - `dialog-money-approve-unchecked-1440.png`: the same shifted state behind the money dialog, after the browser scrolled the page to bring the decision bar's button into view.
- **Cause (verified in the DOM):** three `sr-only` elements in the order section have no positioned ancestor, so they are placed against the whole page, below the 900 px viewport. They are the table caption "Items in order #1047", the `<thead>`, and "(opens in a new tab)" in the tracking link. That makes the document taller than the viewport. Tickets without an order (`ticket-awaiting-nonmoney-1440.png`) are not affected.
- **Why major:** DESIGN.md 12.2 says "The page itself does not scroll at >= 1280 px". Breaking it costs agents their navigation and context in the middle of a decision at the widths they work at (3.1). Windows also shows a second, page-level scrollbar.
- **Fix:**
  - Give the `sr-only` elements a containing block: `relative` on the order section, or better on the detail pane's scroll container.
  - Also clip the shell at 1280 px and wider (`overflow: hidden` on the `h-app` root), so no hidden element can make the page scroll again.
  - Add an e2e assertion that `document.documentElement.scrollHeight <= innerHeight` on a ticket with an order at 1440 px.

**M2. The inbox category filter has no visible label or value at 768 px and wider**
- **Screen:** `/inbox` and the queue beside `/tickets/[id]`.
- **Viewport:** 768, 1280, 1440.
- **Evidence:**
  - `inbox-768.png`, `inbox-1280.png` and `inbox-1440.png`.
  - `bug-category-select-collapsed-1440.png`: after choosing "Refund", the select is 58x32 px and shows only its chevron.
  - `inbox-filter-refund-1440.png`: the "Refund" filter is only visible in the summary line below the controls.
- **Cause:** in `components/queue/queue-pane.tsx`, `categorySelect` puts `md:w-1/3` on an element whose parent is the content-sized wrapper `hidden md:block`. One third of a content-sized box shrinks to almost nothing. The "Category" label is `md:sr-only`, so sighted users see an empty, unlabelled control.
- **Why major:** this is the only control for filtering by category (DESIGN.md 15.2), and sighted users cannot read its label or its current value at any desktop width. A label that exists only in code fails WCAG 3.3.2 (Labels or Instructions).
- **Fix:**
  - Size the wrapper rather than the inner div, for example a `md:basis-1/3 md:shrink-0` wrapper and `w-full` on the select. A named size token is fine too, recorded in DESIGN.md section 8 first.
  - Make sure the selected value ("All categories" or "Refund") is fully readable at 768 px and wider.
  - Show the "Category" label at 768 px and wider, or give the select an always-visible value that names it (for example "All categories").

### Minor

**m1. KPI strips paint empty cells as solid grey blocks**
- **Screen and viewport:** `/stats` and `/reports/[week]`, all widths; also the stats skeleton.
- **Evidence:** `stats-1440.png` (1 and 3 empty cells), `stats-375.png`, `report-week-1440.png` (2 and 2 empty cells), `loading-stats-1440.png`.
- **Cause:** the strip is `grid gap-px bg-line` (`components/ui/kpi-strip.tsx`), so empty grid tracks show the `line` (neutral-200) background. The result reads like a broken or loading cell. The detector's "cramped padding" warnings on these `dl` grids come from the same thing.
- **Fix:** draw the dividers with borders on the cells instead of the gap background, or fill the trailing empty cells with `bg-surface` (DESIGN.md 14.9: "one bordered `surface` panel divided into equal cells").

**m2. The queue search has no visible label at 768 px and wider, and its placeholder is cut off**
- **Screen and viewport:** `/inbox` at 768, 1280 and 1440.
- **Evidence:** `inbox-1440.png` shows "Search subject or ema"; the label is `sr-only` at every width.
- **Fix:** DESIGN.md 15.2 asks for a visible label at 768 px and wider ("Search subject or email"). Anti-pattern 16 forbids placeholder-only labels. M2's layout fix gives the room.

**m3. The test form's first submit click is lost when the email is invalid**
- **Screen and viewport:** `/test-email`, 1440.
- **Evidence:** `test-email-validation-errors-1440.png`.
- **What happens:** typing "not-an-email" and clicking "Create test ticket" moves focus off the email field, which shows that field's error. The error line pushes the button down, so the click does not land: nothing is submitted and focus stays on the button. Only the email error appears; the empty required Message gets no error and no error summary. An empty submit at 375 px does show the summary (`test-email-validation-errors-375.png`), so the two paths behave differently.
- **Fix:** keep the space for field errors reserved, or validate on blur only after a first submit, so the button does not move under the pointer. Make sure every submit runs full validation and shows the error summary (DESIGN.md 15.3).

**m4. Decision records mislabel the reply**
- **Screen and viewport:** `/tickets/[id]`, rejected and auto-approved tickets, 1440.
- **Evidence:** `ticket-rejected-1440.png`, `ticket-after-reject-1440.png`, `ticket-auto-approved-1440.png`.
- **What happens:** a rejected ticket heads its draft "Final reply", which suggests something was sent. An auto-approved ticket shows "Final reply (edited)" because the composed reply differs from the draft, which suggests a person edited it.
- **Fix:** label a rejected draft "Rejected draft". Show "(edited)" only when `decision_action = edit`. This tightens DESIGN.md 16.5, so the UI/UX architect should change the spec first.

**m5. Line-item prices are ambiguous in a money decision**
- **Screen and viewport:** `/tickets/[id]` Order section, all widths.
- **Evidence:** `ticket-awaiting-money-queue-collapsed-1440.png`: "4 × Stoneware Mug, Moss Glaze €24.00", where €24.00 is the unit price (order total €164.00 = 4 × 24 + 68).
- **Why it matters:** in a refund for one mug, the agent has to work out whether €24.00 is the line total or the price of one mug.
- **Fix:** "€24.00 each" or a separate line-total column (DESIGN.md 21.3 item 4 and 24: money always unambiguous).

**m6. "Needs approval" shows different numbers on Stats and in the Inbox**
- **Screen and viewport:** `/stats` versus the navigation, 1440.
- **Evidence:** `stats-1440.png` shows "Needs approval now 282"; the Inbox badge in the same session shows 354 (`inbox-1440.png`).
- **Cause:** the KPI counts only tickets received within the stats window.
- **Fix:** either use `GET /tickets/summary` for this KPI, or label it "Needs approval (received in the last 7 days)". This is a spec issue (21.4 maps it to `approvals.pending`), so it goes to the UI/UX architect.

**m7. Horizontal bars do not start from a common baseline**
- **Screen and viewport:** `/stats` "Tickets by category" and `/reports/[week]` "Categories" and "Approval reasons", all widths.
- **Evidence:** `report-week-1440.png`: bars start between x=480 and 487 depending on how wide each row's number is.
- **Cause:** each row is its own `grid-cols-hbar` grid with an `auto` value column, so the bar column moves with each row's number.
- **Fix:** give the value column a fixed width shared by all rows (a token, or `subgrid` on the list). DESIGN.md 19.2.

**m8. The collapsed long email cuts a line in half**
- **Screen and viewport:** `/tickets/[id]`, 1440 and 375.
- **Evidence:** `ticket-long-email-body-1440.png`: the 21st line shows clipped through the middle of its letters above "Show full email".
- **Fix:** set the clamp height to exactly 20 × the prose line-height (or use `line-clamp`), and let "Show full email" sit right after the last full line (DESIGN.md 21.3 item 2).

**m9. Skeleton blocks touch each other**
- **Screen and viewport:** `/tickets/[id]` while processing, the stats loading state and the ticket loading state, 1440 and 375.
- **Evidence:** `ticket-processing-1440.png`, `loading-stats-1440.png`, `loading-ticket-1440.png` and `loading-ticket-375.png`.
- **What happens:** the label and body bars in the processing skeleton have no gap between them. The stats skeleton's second KPI strip touches the chart panels, unlike the 32 px section spacing of the real page.
- **Fix:** give skeletons the same spacing as the real layout (DESIGN.md 14.16: "shaped like the content they replace").

**m10. The processing notice never notices a stuck ticket**
- **Screen and viewport:** `/tickets/[id]` with status `received`, 1440.
- **Evidence:** `ticket-processing-1440.png`: a ticket received 36+ minutes earlier still says "This usually takes a few seconds".
- **Fix (harden):** after about 2 minutes, switch to an attention notice: "This is taking longer than usual. The agent may not be running; an operator can run `process_pending`." Slow the polling down too.

**m11. The failed-replies notice gives no way to find the tickets**
- **Screen and viewport:** `/inbox`, all widths.
- **Evidence:** `inbox-1440.png` says "5 replies could not be sent. Open a ticket to retry."; there is no filter or link to those tickets.
- **Fix:** this is known gap G-4, but the notice should at least link to the Approved view and say the failed rows are marked there. The API work in G-4 (`reply_status` on list rows plus a filter) should be scheduled.

**m12. Category chart summary contradicts the chart**
- **Screen and viewport:** `/stats`, all widths.
- **Evidence:** `stats-375.png`: the summary says "Unclassified tickets are not counted", yet the chart shows "Not classified 99".
- **Fix:** make the summary match the data (DESIGN.md 19.2: the summary states the key fact and is also the accessible description).

**m13. The "Shipments" heading is smaller than body text**
- **Screen and viewport:** `/tickets/[id]` Order section, all widths.
- **Evidence:** `ticket-awaiting-money-queue-collapsed-1440.png`. The detector also flagged it: h3 13 px, body 14 px.
- **Fix:** use `text-heading` for h3 (DESIGN.md 7.2 gives h2 and h3 the same role). If a smaller sub-heading is wanted, the architect adds it to the scale.

**m14. Keyboard hints show on touch phones**
- **Screen and viewport:** `/tickets/[id]` decision bar at 375 (coarse pointer).
- **Evidence:** `ticket-awaiting-money-375.png` and `ticket-long-reply-375.png` show the `a`, `e` and `r` key caps.
- **Fix:** DESIGN.md 14.4 and 22.4 show `Kbd` hints only at 1280 px and wider. Hide them below that, and on `pointer: coarse`.

**m15. The orientation and failure notices push the queue below the fold on phones**
- **Screen and viewport:** `/inbox`, 375.
- **Evidence:** `inbox-375.png`: the first ticket starts at y≈690 of 812.
- **Fix:** acceptable on first visit because the notice can be dismissed. Make the failure notice a single line with its link, and let the orientation notice collapse to its heading on narrow screens. This is the "urgent approval on a phone" job in DESIGN.md 3.1.

**m16. Two axe "moderate" findings**
- **Screen and viewport:** all screens, 1440 and 375.
- **Evidence:** axe results, section 4.
- **What happens:** the toast stack sits outside every landmark (`region`, 28 scans). On `/stats` and `/reports/[week]` two `section` landmarks share an accessible name (`landmark-unique`).
- **Fix:** put the toast stack inside the shell's landmark structure, or give it `role="region"` with `aria-label="Notifications"`. Give the duplicated sections distinct names.

### Optional

- **o1.** The failed-processing notice adds a full stop to an error that already ends with one ("No draft was written..") (`ticket-processing-failed-1440.png`). Only add one when it is missing.
- **o2.** The reserved-name copy differs from DESIGN.md 21.1 ("That name is used by the system. Enter your own name." instead of the spec text that explains why) (`sign-in-error-reserved-name-375.png`).
- **o3.** The "Try again" button in the queue's error notice has no icon, while the one in the detail pane has `ArrowClockwise` (`error-api-down-ticket-1440.png`).
- **o4.** The search input uses `pl-9` (36 px), a spacing step DESIGN.md section 8 does not allow. Use `pl-8` or `pl-10`, or record the exception.
- **o5.** Within a reason group, reasons appear in API order. "Possible prompt injection" is listed last under Security (`ticket-security-1440.png`). Use the DESIGN.md 16.3 order so the most serious reason comes first.
- **o6.** Dialog titles that take initial focus show a petrol focus ring around plain text (`dialog-keyboard-shortcuts-1440.png`). This is correct but looks like a text field. A subtler indicator for `tabindex="-1"` headings would read better; the architect should decide.
- **o7.** The shortcuts dialog does not list Ctrl/Cmd + Enter (DESIGN.md 22.4).
- **o8.** Report delivery summary copy: "Sent no data, failed no data." reads badly. Prefer "No replies were emailed this week." (`report-week-1440.png`).
- **o9.** The sign-in name helper omits "Up to 80 characters." (DESIGN.md 21.1) (`sign-in-1440.png`).

---

## 4. Accessibility results

**axe-core 4.14.1** (WCAG 2.0/2.1/2.2 A and AA plus best practice), 35 scans:
- **Critical:** 0. **Serious:** 0. Colour contrast passed on every scan.
- **Moderate:** `region` (the toast stack is outside landmarks, 28 scans) and `landmark-unique` (stats and report week). See m16.

**Keyboard and screen reader (manual):**
- **Skip links:** "Skip to main content" is the first tab stop; "Skip to ticket" exists on queue routes.
- **Focus outline:** 2 px petrol with a 2 px offset (−2 px on queue rows) everywhere tested, including the primary button inside the white dialog (`focus-primary-button-in-dialog-1440.png`, `focus-queue-row-1440.png`).
- **Dialogs** use the native `showModal`. Initial focus follows DESIGN.md 15.6:
  - quick approve: the confirm button;
  - money: the title;
  - reject: the reason field;
  - discard: "Keep editing";
  - stuck retry: "Cancel".
- **Esc** closes and returns focus to the trigger or the ticket h1. The mobile drawer returns focus to "Menu".
- **Shortcuts:** they ignore key presses in text fields. The off switch stops `j`, `a` and `?`; the "Keyboard shortcuts" button stays available.
- **Approval slip reading order:** heading, lead sentence, money facts, then each group's label followed by its list. This matches DESIGN.md 14.6.
- **Headings:** one h1 per page. At 1440 px on a ticket the queue title is an h2.
- **Reflow:** no horizontal page scroll at 320 px on any screen.
- **Touch targets:** on coarse pointers everything is at least 44 px, except inline links, the wordmark (24 px) and skip links, which fall under the 24 px rule's exceptions. On fine pointers the sortable headers in the models table are 16 px tall but pass the 24 px spacing exception.
- **Reduced motion:** dialog transforms are removed, leaving a 120 ms fade.
- **Forced colours:** badges and rules stay visible (`forced-colors-ticket-security-1440.png`).
- **Not tested** with a real screen reader. The ARIA snapshot was inspected instead.

---

## 5. Critique (Impeccable `critique`, Operate mode)

**Design specificity:** authored for this product, not interchangeable.
- The approval slip's risk-coloured rule, the money facts band and the plain-language reasons belong to this product.
- So do the ledger-like paper neutrals with one petrol accent, and evidence (chunk ids, order and tracking numbers, models) set in mono.
- None of the generic AI-dashboard tells are present: no gradients, no glass, no sparkle or robot icons, no KPI card mosaic, no pill buttons.
- The two places that look unfinished are mechanical: the grey KPI fillers (m1) and the collapsed select (M2).

**Heuristics (0 to 4):**

| # | Heuristic | Score | Key issue / next point |
|---|---|---|---|
| 1 | Visibility of system status | 3 | Toasts, the status region and delivery states are clear; the processing notice never escalates (m10). Next point: m10, m11. |
| 2 | Match with the real world | 3 | Plain, specific copy. "Final reply" on rejected drafts and the unit-price ambiguity mislead (m4, m5). |
| 3 | User control and freedom | 3 | Cancel and Esc everywhere, the discard dialog, a recoverable editor. M1 can throw the shell off screen. |
| 4 | Consistency and standards | 2 | Collapsed select (M2), grey filler cells (m1), 282 versus 354 (m6), key caps on touch (m14). Next point: M2, m1, m6. |
| 5 | Error prevention | 3 | The money checkbox, stuck-retry warning, discard and replace confirmations are excellent. The lost first submit (m3) costs a point. |
| 6 | Recognition rather than recall | 3 | Key caps, labelled actions, help popover. Unlabelled search and category controls (M2, m2). |
| 7 | Flexibility and efficiency | 3 | Full keyboard model with an off switch, Load more by keyboard. No saved views; bulk actions are deliberately absent (D-15). |
| 8 | Aesthetic and minimalist design | 3 | Quiet and focused; the grey filler blocks and half-clipped lines (m1, m8) are the noise. |
| 9 | Error recovery | 3 | API down, 409, 503, 429 and turned-off states all name the cause and keep the user's input. Uneven test-form validation (m3). |
| 10 | Help and documentation | 3 | First-visit orientation, "What is this?" on confidence, the shortcuts dialog, example fills. |
| **Total** | | **29/40** | **Good** |

**Cognitive load:** 1 failure out of 8, which counts as low. The ticket page asks for one decision at a time and the decision bar offers 3 actions. The failure is "minimal choices" on the inbox header: 7 view tabs plus search, category, collapse and shortcuts. That is acceptable for an expert queue but dense at 1280 px, where the tabs wrap to two rows.

**Emotional journey:** the high-stakes moment (money) is reassuring: the reasons are spelled out, the money facts repeat inside the dialog, the confirm button stays disabled with a reason until the box is ticked, and the decision record names the person. The weakest point is M1: the shell sliding away during a money decision undermines the "calm reviewer's desk".

**Personas:**
- **Alex (power user):**
  - `j`/`k`, `a`, Enter and `e`/`r` work, and focus lands on "Next ticket needing approval" after each decision.
  - Red flag: Alex filters by category constantly, and the filter's value is unreadable (M2).
- **Sam (keyboard and screen reader):**
  - Skip links, dialog focus, the slip's reading order, labelled controls and the off switch are all present.
  - Red flags: two moderate axe findings (m16), and a placeholder-only search label for sighted keyboard users (m2).
- **Support agent on a laptop (DESIGN.md 3.1):**
  - Red flags: the shell scrolling away (M1); line-item price ambiguity during a refund (m5); "Needs approval" counts that disagree (m6).
- **Demo visitor:**
  - The orientation notice, the example fills, the "Nothing is emailed" notice and the replace-text confirmation work well.
  - Red flag: the first submit with a typo in the email does nothing (m3).

---

## 6. Audit (Impeccable `audit`)

| # | Dimension | Score | Key finding |
|---|---|---|---|
| 1 | Accessibility | 3 | 0 serious or critical axe findings, strong keyboard model. The category select fails 3.3.2 visibly (M2), placeholder-only search (m2). |
| 2 | Performance | 3 | Production build, transform/opacity-only motion, no chart library, self-hosted fonts. Not profiled (no Lighthouse run), so this is based on limited evidence. |
| 3 | Theming | 4 | Tokens only: no arbitrary values, no raw hex in components (only `themeColor` in metadata), one off-scale spacing step (o4). |
| 4 | Responsive design | 3 | Clean at 320 to 1440 px, 44 px coarse targets, a non-sticky decision bar on short landscape screens. Page scroll at 1280 px and wider (M1). |
| 5 | Implementation integrity | 2 | Two verified layout defects at the primary widths (M1, M2) and the KPI grid background trick (m1). The system is otherwise coherent. |
| **Total** | | **15/20** | **Good** |

**Detector (Assessment B):**
- **Source** `web/app` and `web/components`: 0 findings.
- **Live `/sign-in`** at 1440x900 and 390x844: 0 findings.
- **Signed-in snapshots** (inbox, ticket, stats, report, test email; CSS inlined): 79 findings.
  - **Confirmed:**
    - `cramped-padding` on the KPI `dl` grids. Same cause as m1: the gap background reads as a filled boundary.
    - `flat-type-hierarchy` (m13).
  - **False positives for this project:**
    - `side-tab`: DESIGN.md 9.1 mandates the 4 px risk rules and 2 px selected bars, and the brief wins over the general rule. The 1 px "side-tab" hits are segmented-control borders.
    - `nested-cards`: chart panels with their tables are a single level, which DESIGN.md 19.2 specifies.
    - `low-contrast`: the hover state of the disabled "Previous week" button; disabled text is exempt.
    - The remaining `cramped-padding` hits: flush table cells inside bordered panels, which is the intended table style.

---

## 7. What is good

- **The approval slip (14.6)** is the right place for the product's boldness. It has:
  - a risk-coloured 4 px rule chosen by the highest group;
  - the money facts band, which reads at 7.24:1;
  - groups in the specified order, plain-language explanations and a sensible screen-reader order.
- **The money safeguard works as specified:**
  - The keyboard `a` always opens a dialog.
  - The confirm button stays disabled with its reason shown ("Tick the check above to continue.") until the checkbox is ticked.
  - Cancel sends nothing; I checked this against the API.
  - The note field is hidden when sending an edited reply (D-29).
- **Error states are excellent:**
  - The API outage is reported in place with Try again.
  - A decision made while the API is down shows "The decision could not be saved. Nothing was sent to the customer. Try again." and keeps the dialog open.
  - The 429 shows a rounded wait time and keeps the user's text.
  - The test form being off is a separate, accurate message.
  - An expired cookie redirects with `next`.
  - Not-found pages have the right titles (D-30).
- **The keyboard model** follows WCAG 2.1.4: off in fields, off in dialogs, a real off switch, and `aria-current` and focus handling on the queue.
- **Delivery states** are honest and specific: queued, sending since a given time, stuck after 15 minutes with a warning dialog focused on Cancel, sent with a time, and failed with the SMTP reason and Retry. Retries are attributed to the person ("Retried by Mira Reviewer, …").
- **Untrusted text is handled carefully:** shown as plain `pre-wrap` text with no auto-linking, a caption "Untrusted customer text" on security tickets, and no chain of thought anywhere.
- **Restraint:** one accent, tokens only, no decorative motion, reduced motion respected, reflow at 320 px.

---

## 8. Not tested, and limits

- No real screen reader (NVDA or VoiceOver) run; the ARIA snapshot and axe were used instead.
- No physical touch device; touch was emulated (`hasTouch`, `isMobile`, coarse pointer) in Chromium only. Firefox and Safari were not tested.
- No performance profiling (Lighthouse, Web Vitals).
- Not reproduced: the empty "Needs approval" queue (the database holds over 340 waiting tickets), an empty stats window and an empty reports list. Their copy was read in the source (`queue-pane.tsx`), not rendered. The filtered empty states (search with no match, the empty Processing view) were rendered.
- Not reproduced: the decision 409 conflict, the demo banner (`DEMO_MODE`) and the "policy changed since this draft" citation notice.
- Some states were set in the database for test purposes (listed in section 1); the dashboard rendered and acted on them through the real API.
- The detector cannot sign in, so it scanned saved signed-in page snapshots rather than the live signed-in pages.

---

## 9. Required before approval

1. Fix M1 and M2.
2. Re-capture `docs/screenshots/after/` at 375, 768, 1280 and 1440 px, at least for the inbox, a ticket with an order (including after a wheel over the sidebar at 1440 px), stats and the report week.
3. Re-review on the new commit.

The minor findings should be fixed or recorded as accepted in DESIGN.md section 27. m1, m3, m4 and m5 are the ones most worth fixing before a public demo.

Reviewed commit: 5912f0b74ef5bbe450d44f08fb87663dbba77f75

Verdict: CHANGES REQUESTED

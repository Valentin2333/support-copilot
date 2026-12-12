# Design review: Support Copilot dashboard (milestone 8)

- **Reviewer:** `design-reviewer` agent (independent of the frontend engineer), skill Impeccable.
- **Date:** 2026-12-12
- **Branch:** `feat/dashboard`
- **Standard:** `docs/DESIGN.md` v1 including decisions D-1 to D-30.
- **Stage:** 4 (initial visual review) and 5 (Impeccable audit), screenshots in `docs/screenshots/before/`; then 7 (final review: round 2 in section 10, round 3 in section 11, round 4 in section 12), screenshots in `docs/screenshots/after/`.
- **Round 1 result (commit `5912f0b`):** 0 critical, 2 major, 16 minor, 9 optional.
- **Round 2 result (commit `0904b79`):** 0 critical, 1 major, 1 minor, 1 optional (section 10).
- **Round 3 result (commit `464f9a0`):** 0 critical, 0 major, 1 minor, 1 optional (section 11).
- **Round 4 result (commit `9023d8d`):** 0 critical, 0 major, 0 minor, 2 optional (section 12).
- **Milestone 9 result (commit `54d0f75`, branch `docs/release`):** 0 critical, 0 major, 2 minor, 2 optional (section 13).
- **Milestone 9 round 2 result (commit `6d90519`):** 0 critical, 0 major, 0 minor, 1 optional; M9-1 to M9-4 fixed (section 14). The only verdict line is at the end of the file.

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

Round 1 reviewed commit `5912f0b74ef5bbe450d44f08fb87663dbba77f75`; round 1 verdict: changes requested (superseded by round 2 below).

---

## 10. Round 2: final review (Stage 7)

- **Commit reviewed:** `0904b7936ddda13d77120d1bdda6d70538d908cf` (fixes in `b504dcc`, spec decisions D-31 to D-43 in `docs/DESIGN.md`). The working tree was clean apart from the new `docs/screenshots/after/` folder; the production build was made from this commit and `web/` has no changes after it.
- **Standard:** `docs/DESIGN.md` including D-31 to D-43. D-37 (no blur validation before the first submit), D-40 (visually hidden KPI strip headings) and D-43 (the "AI-generated" tag rule) are judged as written, not against round 1's suggestions.
- **Impeccable playbooks used:** setup (`impeccable context`; no PRODUCT.md, DESIGN.md as the authority), Operate mode, `critique` with `critique-rubric.md` (heuristics re-scored), `audit` (five dimensions, axe, detector), `adapt` (320, 375, 768, 1280, 1440, 812x375, coarse and fine pointers), `harden` (API down, 429, form turned off, decision while the API is down, stuck and failed replies, long text) and `craft-floor.md` as the bar. `polish` was not run: the reviewer fixes nothing.
- **DEGRADED: single-context (delegated run)**, as in round 1. I judged the running app first and read the detector output afterwards.
- **Setup:** API (`LLM_MOCK=true`, throwaway secrets in the shell only) on 127.0.0.1:8100 after `app.migrate`, `app.rag.ingest` and `seed_demo --extra 60` (nothing new to create); production dashboard (`pnpm build`, `pnpm start`) on 127.0.0.1:3300; the existing database container. The run was interrupted once by a session restart; I restarted the same build and the API and continued. Screenshots taken before the restart come from the same build of the same commit.
- **Test data:** 12 new tickets through the signed n8n webhook and the test form (money refund, unknown order, 80-line email with a 98-character address and a long URL, prompt injection, product question without an order, non-English, long reply, three delivery tickets, a failed one, a test-form one), plus fresh money and non-money tickets for the dialog and API-down checks. As in round 1, some states were set in the database: `draft_promises_money` on the money tickets, a lengthened draft, one ticket set to `failed` with an error ending in a full stop (to test o1), and one reply's claim moved back 20 minutes (stuck). Draining the outbox also marked older approved replies as failed, so the failed-replies count rises from 12 to 17 across the screenshots.
- **Screenshots:** `docs/screenshots/after/`, 124 PNGs, 14.7 MB. All 122 file names from `before/` exist in `after/` (every screen at 375, 768, 1280 and 1440, plus the same states), so the folders pair up by name. Two new files: `new-failed-notice-link-not-underlined-1440.png` (N1) and `inbox-all-send-failed-row-1440.png` (D-38 badge). The files keep their round-1 names even where the bug is gone (for example `bug-document-scroll-after-wheel-1440.png` and `bug-category-select-collapsed-1440.png` now show the fixed state).

### 10.1 Status of round 1 findings

| # | Finding | Status | Evidence (all in `docs/screenshots/after/`) |
|---|---|---|---|
| M1 | Document scrolls at 1280 px and wider | **Fixed** | `document.documentElement.scrollHeight` equals the viewport (800/800 at 1280, 900/900 at 1440) on 9 ticket types (with order, long email, edited, sent, stuck, test form, auto-approved, received, failed) and on `/inbox` and `/inbox?view=all`. A mouse-wheel turn over the sidebar leaves `scrollY` at 0 everywhere (`bug-document-scroll-after-wheel-1440.png`). Viewport shots are exactly 1280x800 and 1440x900 (`ticket-awaiting-money-1280.png`, `-1440.png`), and the money dialog opens over an unshifted shell (`dialog-money-approve-unchecked-1440.png`). |
| M2 | Category select collapsed, no visible label | **Fixed** | Visible "Category" label and a full-width select (387x32 px) showing "All categories" or "Refund" (`inbox-1440.png`, `inbox-768.png`, `bug-category-select-collapsed-1440.png`). |
| m1 | Grey KPI filler cells | **Fixed** | Empty cells are `surface` white on Stats, the report and the stats skeleton (`stats-1440.png`, `report-week-1440.png`, `loading-stats-1440.png`). |
| m2 | Search has no visible label | **Fixed** | Visible label "Search subject or email" and the full placeholder at 768 px and wider (`inbox-768.png`, `inbox-1440.png`). |
| m3 | Lost first submit on the test form | **Fixed (D-37)** | Typing "not-an-email" and clicking "Create test ticket" submits: the error summary lists both errors (email and empty message) and takes focus; the button did not move under the pointer (`test-email-validation-errors-1440.png`, `-375.png`). |
| m4 | "Final reply" on rejected drafts, "(edited)" on auto-approved | **Fixed (D-32, D-43)** | Headings read from the DOM: awaiting "AI draft" + tag; approved as drafted "Final reply" + "Approved as drafted." + tag; edited "Final reply (edited)" + "Edited by Mira Reviewer before sending." + "Show original AI draft", no tag; auto-approved "Final reply" + "Composed automatically from verified order or FAQ facts; the AI draft was not used." + "Show AI draft", no tag; rejected "Rejected draft" + "Not sent." + tag; failed "AI draft (not sent)". (`ticket-rejected-1440.png`, `ticket-auto-approved-1440.png`, `ticket-approved-edited-1440.png`.) |
| m5 | Ambiguous unit price | **Fixed (D-33)** | "4 × Stoneware Mug, Moss Glaze · €96.00 / €24.00 each"; quantity 1 shows only the line total (`ticket-awaiting-money-768.png`). |
| m6 | 282 vs 354 needs-approval counts | **Fixed (D-31)** | Stats "Needs approval now 382 · 310 of them received in the last 7 days" while the Inbox badge shows 382 in the same session (`stats-1440.png`). Strip headings "Tickets and decisions · last 7 days" and "AI cost and reliability · last 7 days" exist as hidden h2s (D-40). |
| m7 | Bars not on a common baseline | **Fixed** | All bars start at the same x in every list (`stats-1440.png`, `report-week-1440.png`). |
| m8 | Collapsed email cuts a line in half | **Fixed** | The clamp ends on a whole line with an ellipsis, "Show full email" right below (`ticket-long-email-body-1440.png`). |
| m9 | Skeleton spacing | **Fixed** | Gaps between label and body bars and between sections (`ticket-processing-1440.png`, `loading-stats-1440.png`, `loading-ticket-1440.png`, `loading-ticket-375.png`). |
| m10 | Processing notice never escalates | **Fixed (D-34)** | Attention notice "Taking longer than usual · The agent has not finished after 1 h 19 min. It may not be running. An operator can process waiting tickets with `process_pending`." (`ticket-processing-1440.png`). The slower 30 s polling was not measured. |
| m11 | No way to find failed replies | **Fixed as specified (D-38), with N1 and N2 below** | Notice "{n} replies could not be sent. Their tickets are marked “Send failed” in the queue. Show all tickets" linking to `/inbox?view=all`; the link is hidden when the All view is already shown; rows carry a "Send failed" badge (`inbox-all-send-failed-row-1440.png`). Finding 15+ failed rows among 1,000+ tickets still means scrolling and Load more until the API filter in G-4 exists. |
| m12 | Category summary contradicts the chart | **Fixed** | "Most common: Refund (371 tickets). 99 tickets not classified." (`stats-1440.png`). |
| m13 | h3 smaller than body | **Fixed (D-36, D-42)** | "Shipments" is 14 px / 600; chart panel titles stay 16 px. |
| m14 | Key caps on touch phones | **Fixed (D-35, D-41)** | Visible `kbd` in the decision bar: 0 at 375 (coarse), 0 at 768 (fine), 5 at 1280 and 1440 (fine), 0 at 1440 with a coarse pointer. |
| m15 | Notices push the queue below the fold at 375 | **Fixed** | The orientation notice starts collapsed to its heading; the first ticket starts at y=467 of 812 (was about 690) (`inbox-375.png`). |
| m16 | axe `region` and `landmark-unique` | **Fixed** | Neither rule fires in any of the 45 round-2 scans. |
| o1 | Double full stop | **Fixed** | "…No draft was written." then the next sentence (`ticket-processing-failed-1440.png`). |
| o2 | Reserved-name copy | **Fixed** | Matches DESIGN.md 21.1 word for word (`sign-in-error-reserved-name-375.png`). |
| o3 | "Try again" icon inconsistent | **Fixed** | Both notices show `ArrowClockwise` (`error-api-down-ticket-1440.png`). |
| o4 | `pl-9` | **Fixed** | No `pl-9` left in `web/`. |
| o5 | Reason order within a group | **Fixed** | Security: Possible prompt injection, Credentials mentioned, Order belongs to another email; Money and Draft checks also follow the 16.3 row order (ARIA snapshot of the slip; `ticket-security-1440.png`). |
| o6 | Focus ring on dialog titles | **Fixed (D-39)** | Ticket h1, money-dialog and shortcuts-dialog titles take focus with no outline; every tab-order control keeps the 2 px petrol ring; the error summary keeps its border (`dialog-keyboard-shortcuts-1440.png`, `focus-primary-button-in-dialog-1440.png`). |
| o7 | Ctrl/Cmd+Enter missing from the list | **Fixed** | Last row of the shortcuts table: "Ctrl + Enter · Reply editor, dialogs, test form · Submit (Cmd + Enter on a Mac)". At 900 px it sits just below the fold of the dialog's own scroll area. |
| o8 | "Sent no data" delivery copy | **Fixed** | "No replies were emailed this week." (`report-week-1440.png`). |
| o9 | Name helper missing the limit | **Fixed** | "Shown on the decisions you make. Up to 80 characters." (`sign-in-1440.png`). |

**Summary:** 2 of 2 major, 16 of 16 minor and 9 of 9 optional findings are fixed (m11 as specified, with the G-4 limit noted).

### 10.2 New findings

**N1 (major). The "Show all tickets" link in the failed-replies notice is told apart from the sentence by colour alone**
- **Screen and viewport:** every queue screen (`/inbox`, every `/tickets/[id]` at 1280 px and wider, the mobile inbox and the drawer route), all widths. 18 of 45 axe scans.
- **Evidence:** axe `link-in-text-block`, impact **serious**: "The link has insufficient color contrast of 1.11:1 with the surrounding text (minimum 3:1; link `#0e5762`, text `#4a4843`) … no styling (such as underline) to distinguish it". Computed style: `text-decoration-line: none`; the underline appears only on hover. `new-failed-notice-link-not-underlined-1440.png`, `inbox-1440.png`.
- **Cause:** `web/components/queue/queue-pane.tsx`, `DeliveryNotice`: the link sits inside the notice's sentence but uses `linkClasses` (`hover:underline`).
- **Why major:** it fails WCAG 1.4.1 Use of Color (level A; failure technique F73), which my severity scale counts as major, and it breaks DESIGN.md 14.4 ("underline on hover and always inside prose"). It is new in this commit (the round-1 notice had no link).
- **Fix:** give links inside notice or body text a permanent underline (for example an inline-prose variant of `linkClasses` with `underline underline-offset-2`), and add an axe or unit check for it. Check other inline links that use `linkClasses` inside sentences at the same time.

**N2 (minor). The top of the queue is taller at desktop widths, so fewer tickets show**
- **Screen and viewport:** `/inbox` and the queue beside `/tickets/[id]`, 1280 and 1440.
- **Evidence:** at 1440x900 the first ticket row starts at y=611 with the orientation notice and the failed-replies notice (round 1: about 480), and at y=388 once the orientation notice is dismissed. About three rows are visible instead of four and a half (`ticket-awaiting-money-1440.png` against `before/ticket-awaiting-money-1440.png`). The failed-replies notice takes three lines in the 420 px queue, while D-38 specifies a one-line notice (`new-failed-notice-link-not-underlined-1440.png`).
- **Why minor:** nothing is hidden or broken and the orientation notice can be dismissed, but the queue is the agent's main view (DESIGN.md 3.1, 12.2).
- **Fix (architect's call):** shorten the notice at 768 px and wider so it fits one line (for example "{n} replies not sent · Show all tickets", keeping the full sentence for screen readers), and consider putting search and category on one row at 1280 px and wider with labels above each, which keeps M2 and m2 fixed while saving about 60 px.

**N3 (optional). Row metadata wraps on rows with three badges**
- **Evidence:** "Approved · Money · Send failed · Refund · 75%" pushes "#1047" to its own line in the 420 px queue (`inbox-all-send-failed-row-1440.png`).
- **Fix:** let the order number drop first, or allow the badge line to truncate the secondary metadata, so rows keep one height.

### 10.3 Accessibility results (round 2)

**axe-core 4.14.1** (WCAG 2.0, 2.1 and 2.2 A and AA, plus best practice), 45 scans: 20 screens and states at 1440 and at 375 (inbox, All view, empty search, awaiting money, long email, approved, rejected, stuck sending, send failed, auto-approved, edited, non-English, ticket not found, processing, failed, stats, reports, report week, test email, page not found), the money dialog at both widths, the mobile drawer, and sign-in with and without errors.
- **Critical:** 0.
- **Serious:** 1 rule, `link-in-text-block`, on 18 scans: N1. Colour contrast passes everywhere else.
- **Moderate and minor:** 0 (m16 is fixed).

**Keyboard and interaction checks (re-run on this commit):**
- **Tab order** from "Skip to main content" through the wordmark, navigation, "Sign out", "Skip to ticket" and the queue controls; 2 px ring with a 2 px offset (−2 px on queue rows).
- **Shortcuts:** `j`/`j`/`k` move through tickets and focus the selected row; `/` focuses search; `?` opens the list (focus on its title, no ring, D-39). With single-key shortcuts off, `j`, `a` and `?` do nothing; on again, `j` navigates. A `j` typed in the search field is typed, not used as a shortcut.
- **Money dialog:** initial focus on the title; "Approve and send" disabled with "Tick the check above to continue."; Esc returns focus to the ticket h1 and Cancel leaves the ticket `awaiting_approval` (checked through the API); checkbox, note and approve give `approved` and a toast, focus on "Next ticket needing approval".
- **Quick approve** (`a`): focus on the confirm button; Enter approves.
- **Edit:** `e` focuses the editor; Esc with changes opens "Discard your edits?" focused on "Keep editing"; sending the edited reply records `decision_action = edit`.
- **Reject:** `r` focuses the reason field; rejecting gives `rejected`.
- **Delivery:** stuck reply ("Sending has not finished for 7 h.") opens the warning dialog focused on Cancel (`dialog-retry-stuck-1440.png`); a failed reply retries without a dialog and shows "Queued · Retried by Mira Reviewer, 12 Dec 2026, 12:46 EET"; a sent reply shows "Sent 12 Dec 2026, 05:16 EET."
- **Reprocess** of a failed ticket goes back to processing and then `awaiting_approval`.
- **Filters:** search with no match, the Refund filter, the Failed and empty Processing views; Load more by keyboard moves focus to the first new row.
- **Test form:** the replace-text confirmation, a successful submission (toast, then the processed ticket), validation (m3 above), 429 ("The test form has reached its limit for now · No ticket was created. Try again in about 58 minutes. Your text is kept."; text kept, button enabled) and the form turned off (`test-email-form-turned-off-*.png`).
- **API down:** inbox, ticket, stats, reports and the test form report "Can't reach the Support Copilot API" with Try again; a decision made after the API stopped shows "The decision could not be saved. Nothing was sent to the customer. Try again." and keeps the dialog open (`error-decision-api-down-1440.png`).
- **Sign-in:** empty name, reserved name, wrong password (focus on the password), rate limit, show password, and an expired session redirecting to `/sign-in?next=%2Fstats`.
- **Not found:** ticket not found, bad id and unknown page have the right titles.
- **Mobile:** the drawer opens and Esc returns focus to "Menu"; the money dialog fits at 375 (343x514 px).
- **Reflow:** no horizontal scroll at 320 px on any screen. **Coarse targets at 375:** all at least 44 px except skip links, the wordmark (24 px) and an inline link (20 px), which fall under the exceptions.
- **Reduced motion:** dialog transforms removed (`transform: none`, 120 ms fade). **Forced colours:** badges and rules stay visible (`forced-colors-ticket-security-1440.png`).

**Detector (Assessment B, read after the browser review):**
- **Source** `web/app` and `web/components`: 1 finding, `side-tab` on `customer-email.tsx` (`border-l-2`). False positive: DESIGN.md 21.3 item 2 specifies the 2 px `line-strong` left border on the email body.
- **Signed-in snapshots** (inbox, ticket, stats, report, test email; CSS inlined): 84 findings (round 1: 79). The same families as round 1: `side-tab` (the mandated 4 px risk rules and 2 px selection bars), `nested-cards` (chart panels with their tables), `low-contrast` (the disabled "Previous week" button), `cramped-padding` (flush table cells and bordered list rows), and `flat-type-hierarchy` on the ticket (h3 14 px = body 14 px, which D-36 now specifies on purpose; weight separates them). None is a new problem; the small increase comes from the new visible filter labels and notice rows.

### 10.4 Critique and audit (round 2)

**Heuristics (0 to 4):**

| # | Heuristic | Round 1 | Round 2 | Key issue / next point |
|---|---|---|---|---|
| 1 | Visibility of system status | 3 | 4 | Stuck processing escalates (m10), every delivery state is explicit, failed replies are marked on rows. |
| 2 | Match with the real world | 3 | 4 | Reply headings follow the real outcome; line totals with "each"; live "now" counts. |
| 3 | User control and freedom | 3 | 3 | The shell no longer scrolls away; decisions are final by design (no undo after sending). |
| 4 | Consistency and standards | 2 | 3 | Filters, KPI cells and counts are consistent; one link breaks the prose-link rule (N1). |
| 5 | Error prevention | 3 | 4 | No more lost submit; money checkbox, stuck-retry warning, discard and replace confirmations. |
| 6 | Recognition rather than recall | 3 | 4 | Visible labels on search and category; key caps only where keys exist. |
| 7 | Flexibility and efficiency | 3 | 3 | Full keyboard model with an off switch; no saved views or reply-status filter (G-4). |
| 8 | Aesthetic and minimalist design | 3 | 3 | Quiet and coherent; the queue header and stacked notices are heavy at desktop widths (N2). |
| 9 | Error recovery | 3 | 4 | Every failure names its cause, keeps input and offers the next step; the test form now reports every error at once. |
| 10 | Help and documentation | 3 | 3 | Orientation, "What is this?", complete shortcuts list; nothing beyond that. |
| **Total** | | **29/40** | **35/40** | **Good** (upper end of the band) |

**Cognitive load:** still 1 failure of 8 (low): the inbox header at 1280 to 1440 px now has 7 view tabs, two labelled controls, two icon buttons and up to two notices before the first ticket.

**Personas:** Alex (power user) can now read the category filter and gets key caps only where the keys work; the queue shows fewer rows (N2). Sam (keyboard and screen reader) gets a clean axe run except N1, which is exactly a colour-only cue for low-vision and colour-blind users. The support agent on a laptop no longer loses the shell, sees unambiguous line totals and matching counts. The demo visitor no longer loses the first submit.

**Audit:**

| # | Dimension | Round 1 | Round 2 | Key finding |
|---|---|---|---|---|
| 1 | Accessibility | 3 | 3 | One serious axe rule (N1, WCAG 1.4.1); otherwise clean, strong keyboard model. |
| 2 | Performance | 3 | 3 | Production build, transform/opacity motion, no chart library. Not profiled. |
| 3 | Theming | 4 | 4 | Tokens only; the off-scale `pl-9` is gone. |
| 4 | Responsive design | 3 | 4 | No page scroll at desktop widths, reflow at 320 px, 44 px coarse targets, collapsed orientation on phones. |
| 5 | Implementation integrity | 2 | 3 | Both layout defects fixed with e2e coverage (`web/tests/e2e/layout.spec.ts`); one regression (N1). |
| **Total** | | **15/20** | **17/20** | **Good** |

### 10.5 Not tested, and limits (round 2)

- No real screen reader, no physical touch device, Chromium only, no performance profiling (as in round 1).
- Not measured: the 30 s polling interval of D-34.
- Not reproduced: an empty "Needs approval" queue, an empty stats window, an empty reports list, the decision 409 conflict, the demo banner and the "policy changed since this draft" notice (as in round 1).
- Some states were set in the database (section 10, test data). The detector scanned saved signed-in snapshots, not live pages.
- Headless Chromium hides scrollbars, so the screenshots do not show the scrollbar of the shortcuts dialog's list.

### 10.6 Required before approval

1. Fix N1 (underline the "Show all tickets" link, and any other link inside running text) on a new commit.
2. Re-run axe on the queue screens and re-capture at least `inbox-1440.png`, `inbox-375.png` and the failed-notice close-up in `docs/screenshots/after/`.
3. Re-review that commit; this review does not carry over to it.

N2 and N3 can be fixed in the same pass or recorded as accepted in DESIGN.md section 27.

Round 2 reviewed commit `0904b7936ddda13d77120d1bdda6d70538d908cf`; round 2 verdict: changes requested (superseded by round 3 below).

---

## 11. Round 3 (Stage 7, final)

- **Commit reviewed:** `464f9a09db36034205966f721686ec104b0a1f65` (HEAD of `feat/dashboard`). The web fixes are in `0171613c8a7d5470885c12e5a9bc5805a81ab0b5`; `464f9a0` adds D-47 to `docs/DESIGN.md` only, and `web/` has no change after `0171613`. The working tree was clean apart from the screenshot updates below.
- **Standard:** `docs/DESIGN.md` with D-44 (links underlined at rest, 15.3a), D-45 (compact failed-replies notice, search and category on one row at 1280 px and wider), D-46 (queue row line 3 on one line) and D-47 (badges wrap whole beside the order number and confidence; category hidden below 2.5rem).
- **Impeccable playbooks used:** setup (`impeccable context`, run earlier in this session), Operate mode, `audit` (axe, links, the detector), `critique` with `critique-rubric.md` (heuristics re-scored), `adapt` (320, 375, 768, 1024, 1280, 1440, 812x375), `harden` (long badge rows, the longest category value, the All view) and `craft-floor.md` as the bar. `polish` was not run. **DEGRADED: single-context (delegated run)**, as in rounds 1 and 2.
- **Setup:** a new production build (`pnpm build`, then `pnpm start`) of this commit on 127.0.0.1:3300; the API (`LLM_MOCK=true`, throwaway secrets in the shell only) on 127.0.0.1:8100; the same database. I created a fresh awaiting money ticket and a fresh non-money ticket, because round 2's flows had decided the earlier ones. The round-2 failed ticket had been reprocessed, so I set it back to `failed` with the same error before retaking its screenshots.

### 11.1 Status of round 2 findings

| # | Finding | Status | Evidence (all in `docs/screenshots/after/`) |
|---|---|---|---|
| N1 | "Show all tickets" told apart by colour only | **Fixed (D-44)** | axe `link-in-text-block` no longer fires (0 violations in 45 scans). The link has a 1 px underline at rest with a 2 px offset, thickening to 2 px on keyboard focus with the 2 px petrol ring (`new-failed-notice-link-not-underlined-1440.png`, kept under its round-2 name so the pair lines up, now showing the fixed state; `focus-failed-notice-link-1440.png`; `failed-notice-375.png`). |
| N2 | Queue top too tall at desktop widths | **Fixed (D-45)** | The notice is one line, 32 px tall, at every width ("21 replies not sent. Show all tickets"; the rest of the sentence is read by screen readers; in the All view it reads "21 replies not sent. Look for “Send failed”.", `failed-notice-all-view-1440.png`). Search and category share one row at 1280 px and wider. First queue row: y=475 at 1440x900 (round 2: 611), y=495 at 1280x800, y=399 at 1024, y=455 at 768, y=413 at 375 (`inbox-1440.png`, `inbox-1280.png`, `inbox-768.png`, `inbox-375.png`). |
| N3 | Order number wrapped onto its own line | **Fixed (D-46, D-47)** | All view after 8 Load more (225 rows): line 3 is one line on every row at 768 px and wider except rows with three badges (10 rows at 1440, 18 at 1280), where the badges wrap whole and the order number and confidence stay beside them. The order number is never on a line of its own; the category truncates or hides as specified (`inbox-all-send-failed-row-1440.png`, `-1280.png`, `-375.png`, `queue-row-badges-wrap-1440.png`, `-1280.png`, `-375.png`). |

### 11.2 Link audit (D-44, 15.3a)

I collected every visible link on 17 routes at 1440 and at 375 (inbox, All view, empty search, five ticket states, a reply that failed, a ticket still processing, stats, reports, a report week, a non-Monday week, a missing week, test email, ticket not found, page not found) and read its computed `text-decoration-line`:
- **Underlined at rest (13 distinct links):** "Show all tickets", "Send a test email" (orientation), "Clear filters", "Track the parcel (opens in a new tab)", the week links in the reports table, and the failed ticket ids on the report. All use `fg-accent`, a 1 px underline and a 2 px offset. Buttons styled as text links ("Clear filters", "Show full email") use the same style, so they look the same.
- **Not underlined, all in the exempt contexts:**
  - skip links (they look like buttons once focused);
  - the wordmark and sidebar or drawer navigation;
  - the view tabs and the stats period selector (segmented);
  - queue rows (69 of them);
  - button-styled links ("Next ticket needing approval", "Next week", "Week of 30 Nov 2026", "Back to inbox", "Go to inbox");
  - the ArrowLeft back links ("All reports", and "Inbox" on the mobile ticket header).
- **From the source:** the error-summary links on the test form use their own `underline underline-offset-2` in `danger-fg`, and toast action links use `linkClasses`. No toast in the current code passes an action, so none was rendered. `plainLinkClasses` (no underline) is used once, for the "All reports" back link.
- **Result:** no text link in running text or standalone text is left without an underline.

### 11.3 New findings

**R3-1 (minor). At 1280 px the category select clips "Product question"**
- **Screen and viewport:** `/inbox` and the queue beside `/tickets/[id]`, 1280 (the 172 px select). The value fits at 1440 (190 px select) and below 1280, where the full-width layout applies.
- **Evidence:** `inbox-filter-product-question-1280.png` and `category-select-product-question-1280-zoom3x.png`, where the final "n" is cut off before the chevron. The 1440 comparison is `inbox-filter-product-question-1440.png`. The text is 107 px wide; the select has `px-3 pr-8` and `appearance: auto`, so Chromium reserves its own arrow area as well as the 32 px right padding.
- **Why minor:** D-45 says the selected value "must stay fully readable at 172 px". Only one letter of one value is lost, at one width range, and the summary line under the filters repeats the full value ("Showing 6 tickets · Product question"), so nobody is misled.
- **Fix:** reduce the right padding when the native arrow is drawn (for example `pr-2`), or switch to `appearance: none` with the chevron icon inside the 32 px padding. Then add an e2e check that `scrollWidth <= clientWidth` for the selected option text at 1280.

**R3-2 (optional). In wrapped rows the order number and confidence sit between the two badge lines**
- **Evidence:** in rows with three badges, the order number and confidence are vertically centred on the two-line badge group (14 px below the first badge line) (`queue-row-badges-wrap-1440.png`). D-47 describes them as "on the right of the first line".
- **Fix:** align them with the first badge line (`self-start` with the badge line height), or reword D-47 to "beside the badges, vertically centred". Either is fine; the architect confirmed the built version.

### 11.4 Accessibility and regression checks (round 3)

- **axe-core 4.14.1:** 45 scans, the same set as round 2. That covers every queue screen (inbox, All view, empty search and 12 ticket states at 1440 and 375), plus stats, reports, report week, test email, not found, both money dialogs, the drawer and sign-in. Result: **0 critical, 0 serious, 0 moderate, 0 minor.**
- **Page scroll (M1 regression check):** with the new screen-reader-only text in the notice and rows, the page still never scrolls at 1280 or 1440. `scrollHeight` equals the viewport on 9 ticket types and both inbox views, and `scrollY` stays 0 after a wheel turn over the sidebar.
- **Search and category (D-45):** at 1280 px and wider the visible label reads "Search" and the input's accessible name is "Search subject or email", so the visible word starts the name and label-in-name holds; the placeholder is "Subject or email". Below 1280 px the full label is visible; at 375 the label is visually hidden as before. Both controls are 172 px at 1280 and 190 px at 1440.
- **Keyboard:** the "Show all tickets" link is in the tab order and shows the 2 px petrol ring. Tab order from the skip link and `j`/`j`/`k` behave as in round 2. `/` focuses search, and Load more by keyboard moves focus to the first new row. The shortcuts dialog opens focused on its title with no ring (D-39). The stuck-retry dialog opens focused on Cancel.
- **Reflow:** no horizontal scroll at 320 px on any screen. Line 3 never overflows; at 320 px the badges wrap whole on 57 of 225 rows, which is the specified last resort.
- **Touch targets at 375 (coarse):** unchanged from round 2. Everything is at least 44 px except the skip links, the wordmark and inline links, which fall under the exceptions; "Show all tickets" is an inline link in a sentence.
- **Detector:**
  - Source: 1 finding, the same `side-tab` false positive on `customer-email.tsx` (the 2 px left border is specified in 21.3).
  - Snapshots: 82 findings (round 2: 84), in the same rule groups as before. Nothing new.

### 11.5 Screenshots (round 3)

- **Retaken from this commit's build (67 files, same names as before):**
  - every screen at 375, 768, 1280 and 1440;
  - all ticket states at 1440 and the 375 ticket states;
  - the queue interactions: skip link, row focus, split view, search with no match, Refund filter, Failed and Processing views, Load more, orientation dismissed, the category filter;
  - forced colours, the shortcuts and stuck-retry dialogs, the landscape phone, and the failed-notice close-up.
- **New (11 files):**
  - `failed-notice-375.png`, `failed-notice-all-view-1440.png`, `focus-failed-notice-link-1440.png`;
  - `inbox-filter-product-question-1280.png`, `-1440.png`, `category-select-product-question-1280-zoom3x.png`;
  - `queue-row-badges-wrap-1280.png`, `-1440.png`, `-375.png`;
  - `inbox-all-send-failed-row-1280.png`, `-375.png`.
- **Kept from round 2:** files for states that do not show the queue, or that need a fresh decision. These are mainly the dialogs that make a decision, the decision results, the error states with the API stopped or capped, sign-in, loading and not-found. The queue in the background of some of those still shows the round-2 layout.
- **Changed state:** `ticket-long-reply-1440.png` and `-375.png` now show the long reply after round 2's edit flow ("Final reply (edited)"), because that ticket was decided.
- **Folder:** `docs/screenshots/after/`, 135 PNGs, about 15.0 MB.

### 11.6 Critique and audit (round 3)

| # | Heuristic | Round 2 | Round 3 | Note |
|---|---|---|---|---|
| 1 | Visibility of system status | 4 | 4 | Compact, specific failed-replies notice; delivery and processing states unchanged. |
| 2 | Match with the real world | 4 | 4 | |
| 3 | User control and freedom | 3 | 3 | Decisions are final by design. |
| 4 | Consistency and standards | 3 | 3 | Links are now consistent everywhere. The 1280 select clip (R3-1) keeps this at 3. |
| 5 | Error prevention | 4 | 4 | |
| 6 | Recognition rather than recall | 4 | 4 | |
| 7 | Flexibility and efficiency | 3 | 3 | No reply-status filter yet (G-4). |
| 8 | Aesthetic and minimalist design | 3 | 4 | Queue header is compact again; rows are one line in nearly all cases. |
| 9 | Error recovery | 4 | 4 | |
| 10 | Help and documentation | 3 | 3 | |
| **Total** | | **35/40** | **36/40** | **Excellent** (lower edge of the band) |

| # | Audit dimension | Round 2 | Round 3 | Note |
|---|---|---|---|---|
| 1 | Accessibility | 3 | 3 | axe is clean. Kept at 3 because no real screen reader was used and the target-size results rely on the exceptions. |
| 2 | Performance | 3 | 3 | Not profiled. |
| 3 | Theming | 4 | 4 | Tokens only. The new compact notice and the container query use existing tokens. |
| 4 | Responsive design | 4 | 4 | 320 to 1440 px clean; layout switch at 1280 as specified. |
| 5 | Implementation integrity | 3 | 3 | N1 to N3 fixed with e2e coverage. R3-1 is a small spec miss at one width. |
| **Total** | | **17/20** | **17/20** | **Good** |

### 11.7 Not tested, and limits (round 3)

- Same as round 2: no real screen reader, no physical touch device, Chromium only, no performance profiling, and the D-34 polling interval was not measured.
- R3-1 was seen in Chromium on Windows. Other browsers draw the native select arrow differently, so the clip may differ there.
- Not re-run in round 3, because their code did not change in `0171613`: the decision dialogs that make a decision, the API-down, 429 and turned-off states, and sign-in. Their round-2 results stand.
- Test states set in the database are listed in sections 1, 10 and 11. The detector scanned saved signed-in page snapshots.

### 11.8 Verdict

No critical or major issues remain. The round-2 major (N1) is fixed and axe is clean on every screen. N2 and N3 are fixed as D-45 to D-47 specify. One new minor issue (R3-1, the select clip at 1280 px) and one optional note (R3-2) are left. They do not block the merge; fix them in the next pass or record them in DESIGN.md section 27.

Round 3 reviewed commit `464f9a09db36034205966f721686ec104b0a1f65`; round 3 verdict: approved for that commit (superseded by round 4 below, because `web/` changed afterwards).

---

## 12. Round 4 (focused re-review after `web/` changed again)

- **Commit reviewed:** `9023d8d451c8eee03d53d87ab762f793c07568d6`. The last `web/` change is in `f9aa153`, after `82626ce`, `9960157` and `4541f65`. D-48 (`9c76f07`) is the standard for the new copy.
  - While I was working, commit `11ec81b` landed on the branch. It touches only `CLAUDE.md` and 10 screenshots that this round had already replaced. It does not change `web/`, so it does not change what was reviewed.
- **Scope:**
  - R3-1 and R3-2.
  - The demo banner (D-48) at 375, 768, 1280 and 1440, with and without larger text.
  - The ticket not-found and page-not-found screens.
  - Tracking links that are not web URLs.
  - The select's focus and forced-colours states.
  - Demo sign-in and the safe redirect.
  - axe on the changed screens.
  - A page-scroll regression check.

  Screens and flows whose code did not change keep their round-3 results.
- **Impeccable playbooks used:** `audit` (axe, forced colours, focus), `adapt` (four widths plus 200% text), `harden` (a `javascript:` tracking URL, an unsafe `next` parameter, banner wrapping) and `craft-floor.md`. **DEGRADED: single-context (delegated run)**, as before.
- **Setup:**
  - A new production build of this commit, served twice:
    - normal mode on 127.0.0.1:3300;
    - `DEMO_MODE=true` on 127.0.0.1:3400. That instance ran with a placeholder demo password (`sample-demo-password`) so that no real or throwaway secret appears in the screenshots.
  - The API on 127.0.0.1:8100 in mock mode, with throwaway secrets in the shell only.
  - The same database.
- **Test data:** for the tracking test I set one decided ticket's `tracking_url` to `javascript:alert(document.cookie)` in the database, then restored the original URL afterwards.

### 12.1 Status of round 3 findings

| # | Finding | Status | Evidence (all in `docs/screenshots/after/`) |
|---|---|---|---|
| R3-1 | "Product question" clipped at 1280 px | **Fixed** | The select is `appearance: none` with a 16 px `CaretDown` inside the 32 px right padding. At 1280: 107 px of text in 126 px of room; the text ends at x=540 and the caret starts at x=563. At 1440: 144 px of room. See `category-select-product-question-1280-zoom3x.png`, `-1440-zoom3x.png`, `inbox-filter-product-question-1280.png` and `-1440.png`. The view and category selects at 375 (343x44) and the 768 select use the same caret (`inbox-375.png`, `inbox-768.png`). |
| R3-2 | Order number and confidence centred between badge lines | **Fixed** | In the All view (225 rows), the order number and confidence on every row are centred on the first badge line (offset 0 px; tolerance 1.5 px). That includes the wrapped rows: 8 at 1440, 16 at 1280, 19 at 375. The order number is never on a line of its own. See `queue-row-badges-wrap-1440.png`, `-1280.png` and `-375.png`. |

### 12.2 Checks on the changes

- **Select, focus and forced colours:**
  - Keyboard focus draws the 2 px petrol ring with a 2 px offset (`category-select-focus-1280-zoom3x.png`, `-1440-zoom3x.png`).
  - In emulated forced colours, the border and focus ring take the system colours and the caret stays visible (`category-select-forced-colors-1280-zoom3x.png`, `-1440-zoom3x.png`). See R4-1.
- **Demo banner (D-48):**
  - **Copy:** at 768 px and wider it reads "Public demo with sample data. Anyone with the demo password, shown on the sign-in page, can make changes."; below 768 it reads "Public demo with sample data." It says nothing about resets or emails.
  - **Size and semantics:** 32 px high at every width, with `--banner-height` = 32px. It is a labelled region ("Demo"), not a live region, and it cannot be dismissed.
  - **Screenshots:** `demo-banner-inbox-375.png`, `-768.png`, `-1280.png` and `-1440.png`; `demo-banner-ticket-375.png`, `-1280.png` and `-1440.png`.
  - **No page scroll at 1280 and 1440 with the banner on:**
    - `scrollHeight` equals the viewport (800/800, 900/900) on the inbox and on a ticket with an order.
    - A wheel turn leaves `scrollY` at 0.
    - The shell starts at y=32 and the decision bar ends exactly at the bottom of the viewport.
  - **Below 1280 the page scrolls, as designed:** the banner stays at the top and the mobile header sticks right below it at y=32 to 88. The decision bar stays at the bottom of the viewport (`demo-banner-ticket-scrolled-375.png`).
  - **Harden (200% root text size):**
    - At 1280 the banner wraps to two lines and grows to 97 px; `--banner-height` follows it (97px), the shell starts at 97 and the page still does not scroll (`demo-banner-wrapped-200pct-1280.png`).
    - At 768 it also grows to 97 px and the content starts below it.
- **Demo sign-in:**
  - The page shows "Demo access: use any name and the password sample-demo-password." (`sign-in-demo-1440.png`, `sign-in-demo-375.png`).
  - Signing in with `?next=//evil.example/x` lands on `/inbox`, so the external redirect is refused.
- **Not found (D-48):**
  - "Ticket not found · There is no ticket with this id. Check the link, or go back to the inbox." with "Back to inbox", titled "Ticket not found · Support Copilot". There is no reset wording (`ticket-not-found-1440.png`, `ticket-not-found-375.png`, `ticket-bad-id-1440.png`).
  - On client-side navigation, focus lands on the h1.
  - The unknown page reads "This page doesn't exist. Check the address, or start again from the inbox." with "Go to inbox".
- **Tracking URL that is not http(s):** shown as plain mono text under "Tracking page", with no link (no `a[href^="javascript"]` on the page) (`ticket-tracking-url-not-web-1440.png`).
- **Page scroll regression check (normal mode):** `scrollHeight` equals the viewport on 9 ticket types and both inbox views at 1280 and 1440.

### 12.3 axe (round 4)

axe-core 4.14.1, the same rule sets as before, 24 scans (the demo sign-in pages were scanned again after the restart with the placeholder password):
- **Normal mode:** inbox, All view, the Product question filter, a money ticket and a security ticket, each at 1440, 1280 and 375.
- **Not-found and tracking:** ticket not found at 1440 and 375, and the ticket with a non-web tracking URL.
- **Demo mode:** inbox and ticket with the banner at 1440 and 375, and demo sign-in at 1440 and 375.

**Result: 0 violations of any impact.**

### 12.4 New findings

- **R4-1 (optional).** In forced-colours mode, the select's caret keeps its token grey (`rgb(122, 119, 111)`) instead of taking a system colour, while the border and text do. It stays visible and it is decorative (`aria-hidden`), and the control is still clearly a select. For full system-colour fidelity, give the icon `forced-color-adjust: auto` with `currentColor` from the select, or the `CanvasText` system colour in forced-colours mode.
- **R4-2 (optional, existing behaviour).** When the ticket not-found page is opened directly (a full page load), focus stays on the document. Focus moves to the h1 only on client-side navigation. A full load starting at the top of the document is normal browser behaviour, and the title announces the state, but D-30's wording ("focus lands on its h1") could say "after in-app navigation". This is not a regression: `not-found.tsx` changed only its copy.

### 12.5 Screenshots (round 4)

- **Replaced (same names):**
  - `inbox-375.png`, `inbox-768.png`;
  - `inbox-filter-product-question-1280.png`, `-1440.png`, `category-select-product-question-1280-zoom3x.png`;
  - `queue-row-badges-wrap-1280.png`, `-1440.png`, `-375.png`;
  - `ticket-not-found-1440.png`, `ticket-bad-id-1440.png`.

  These 10 were swept into commit `11ec81b` while the round was running.
- **New (18):**
  - `category-select-product-question-1440-zoom3x.png`, `category-select-focus-1280-zoom3x.png`, `category-select-focus-1440-zoom3x.png`, `category-select-forced-colors-1280-zoom3x.png`, `category-select-forced-colors-1440-zoom3x.png`;
  - `demo-banner-inbox-375.png`, `demo-banner-inbox-768.png`, `demo-banner-inbox-1280.png`, `demo-banner-inbox-1440.png`;
  - `demo-banner-ticket-375.png`, `demo-banner-ticket-1280.png`, `demo-banner-ticket-1440.png`, `demo-banner-ticket-scrolled-375.png`, `demo-banner-wrapped-200pct-1280.png`;
  - `sign-in-demo-375.png`, `sign-in-demo-1440.png`;
  - `ticket-not-found-375.png`, `ticket-tracking-url-not-web-1440.png`.
- **Folder:** 153 PNGs, about 16.1 MB. That is slightly above the 15 MB guide: the new demo-mode set adds about 1 MB.

### 12.6 Not tested, and limits (round 4)

- Same limits as before: no real screen reader, no physical touch device, Chromium only, no profiling.
- Forced colours was emulated in Chromium, not a real Windows high-contrast theme.
- Not re-run in round 4, because their code did not change:
  - the decision dialogs that make a decision;
  - the API-down, 429 and turned-off states;
  - the stats and reports screens and the test form.
- The decision-404 copy (`action-result.ts`) was not rendered. It needs a ticket deleted between loading and deciding; the copy was read in the source and matches D-48.
- The rate-limit change (trusted client address) and clearing reply drafts at sign-in or sign-out are behaviour changes without a visual state; they were not exercised here.

### 12.7 Verdict

No critical or major issues remain. R3-1 and R3-2 are fixed, the D-48 banner and copy are right at every width (including wrapped text), the page never scrolls at 1280 or 1440 with or without the banner, and axe is clean on every changed screen. Two optional notes (R4-1, R4-2) are left for a later pass.

Round 4 reviewed commit `9023d8d451c8eee03d53d87ab762f793c07568d6`; round 4 verdict: approved for that commit (merged to `main` with the dashboard PR; superseded by section 13 for milestone 9).

---

## 13. Milestone 9: public demo and daily LLM budget (D-49, D-50)

- **Branch:** `docs/release`. **Commit reviewed:** `54d0f75` (the last `web/` change; `web/` changed in `22de1d9` and `54d0f75` since `main`).
- **Standard:** `docs/DESIGN.md` 12.1, 14.7, 14.14, 16.2, 20.3, 20.4, 21.1, 21.4 and decisions D-49 and D-50.
- **Impeccable:** Operate mode; playbooks `critique`, `audit`, `adapt` and `harden`, with `craft-floor.md` as the bar. DEGRADED single-context run, as in earlier rounds; the detector (`impeccable detect`) ran last over the changed components and returned no findings.
- **Out of scope by instruction:** the banner copy when web `DEMO_MODE` is on but the API does not confirm demo mode. D-51 (`a678e4d`) replaces it with an attention-tone warning in a later `web/` commit, which gets its own short confirmation round.

### 13.1 Setup

- Production build of `web/` at `54d0f75` (`pnpm build`, then `pnpm start`), Chromium through Playwright, axe-core 4.14.1 injected. Throwaway secrets lived in the shell only.
- **Demo and budget runs used a scratch database** (`copilot_review` on the same Postgres: migrations, ingest, `seed_demo --extra 20`, mock mode), dropped afterwards. The shared dev database was used only for the normal-mode regression run.
- Four stacks, one at a time, API on 8100:
  1. **Demo:** API `DEMO_MODE=true`, `LLM_MOCK=true`; web `DEMO_MODE=true` with the placeholder password `sample-demo-password` (every demo screenshot shows only that placeholder).
  2. **Demo with the budget reached:** as 1, plus `LLM_MOCK=false`, `LLM_DAILY_BUDGET_USD=0` and a fake key. The budget refuses every call before any network request, so no model was called. A second web server without `DEMO_MODE` showed the same state without the banner.
  3. **Normal:** API mock mode on the dev database, web without `DEMO_MODE`.
  4. **Mismatch:** web `DEMO_MODE=true` against the normal API (stack 3).

### 13.2 What was checked

**Demo banner (12.1, D-49).**
- The copy comes from the API config. At 768 px and wider: "Public demo with sample data. Replies are never emailed, and all tickets reset every day at 03:00 UTC. Anyone with the password shown on the sign-in page can make changes." Below 768 px: "Public demo: no emails, resets daily at 03:00 UTC." The 03:00 comes from `demo_reset_at` (`2026-12-13T03:00:00Z`).
- Height: 32 px at 375, 1280 and 1440. At 768 the long sentence wraps to two lines and the strip grows to 49 px; `--banner-height` follows (49px), as the spec allows.

**No page scroll at 1280 and 1440 with the banner and the budget notice both shown.**
- Page height equals the viewport (800/800, 900/900) on the inbox and on a budget-failed ticket. The wheel test left `scrollY` at 0 and there is no horizontal overflow.
- On an awaiting ticket (banner only), the decision bar ends exactly at the viewport bottom.
- Below 1280 the page scrolls as designed, with the banner sticky at the top.

**Demo approval copy (14.7, 15.6, 20.4).** All on an n8n ticket in demo mode:
- **Decision bar:** "Approve", with the helper "Demo: the reply will not be emailed." at all four widths.
- **Quick-approve dialog** (opened with `a`): title "Approve this reply?", line "Demo: nothing is emailed.", button "Approve". Focus starts on the confirm button.
- **Edit mode:** "Save edited reply".
- **Money ticket:** the bar says "Review and approve…" and the dialog's confirm button "Approve". In edit mode the bar says "Review and save…" and the confirm button "Save edited reply".
- **Toast after approving:** "Approved. Not emailed: this public demo never sends replies." Focus then moves to "Next ticket needing approval".

**Delivery (16.2).**
- Awaiting a decision in demo mode: "Not emailed", with "Demo: replies are never emailed, even after approval."
- After approval: a neutral "Not emailed" badge with the `Info` icon and "Not emailed: this public demo never sends replies.", with no retry button, at 1440 and 375.
- In normal mode the text is unchanged ("Nothing is sent until a person approves the draft."). The quick dialog there still reads "Approve and send this reply?", and the toast "Approved. The reply is queued for sending."

**Ticket not found (20.3).**
- Demo: the second sentence "The public demo resets every day at 03:00 UTC, so older ticket links stop working." appears at 375 and 1440, and the title is "Ticket not found · Support Copilot".
- Normal mode: no reset wording.

**Budget reached (20.3, D-49, D-50).**
- **API state:** `failure_reason` is `llm_budget` on both new tickets (n8n and test form).
- **Failed-ticket notice:**
  - Attention tone (amber background), h2 "Daily AI budget reached", and the body copy exactly as specified.
  - "Reprocess ticket" is disabled, and the visible reason "Available after 00:00 UTC" is wired up with `aria-describedby`.
  - The same holds for the test-form ticket.
- **Queue:**
  - The compact attention notice sits at the very top, above the orientation notice and the failed-replies notice (DOM order budget, orientation, delivery). The stacking test used one reply marked failed in the scratch database.
  - Visible text "Daily AI budget reached. New tickets fail until 00:00 UTC.", followed by the screen-reader-only continuation. It has no link.
- **Test email:** the attention notice "Daily AI budget reached" sits under the "Nothing is emailed" notice, and the submit button stays enabled.
- **Stats:** "Budget reached." in `attention-fg` (rgb(122, 78, 5)), then "Today's LLM spend: $0.00 of the $0.00 daily budget. Resets at 00:00 UTC.", under strip 2.
- **Mock mode** (normal run): no budget notice, no spend line and no budget UI anywhere.

**Sign-in (21.1, D-50).**
- Demo: "Demo access: use any name and the password sample-demo-password." at all four widths, and the page does not scroll.
- Mismatch: no demo notice and no password on the page at 375 or 1440, with no explanation, as D-50 decides.
- The web server logged exactly one warning, "DEMO_MODE is true but the sign-in page shows no demo password: API demo_mode is false." The log contains neither the placeholder nor the throwaway password.

**Regressions in normal mode** (inbox, an awaiting email ticket, test email, stats and ticket not-found at 375, 768, 1280 and 1440):
- no banner and no budget UI;
- no horizontal overflow;
- the page height equals the viewport at 1280 and 1440 on the inbox, the ticket and not-found;
- labels as before ("Approve and send").

### 13.3 axe (milestone 9)

41 scans, **0 violations of any impact**:

| Run | Scans | What was scanned |
|---|---|---|
| Demo | 12 | Sign-in, inbox, awaiting ticket and not-found at 375 and 1440; quick-approve dialog, money dialog and approved ticket at 1440; approved ticket at 375 |
| Budget | 12 | Inbox at 375, 1280 and 1440; failed n8n ticket at 375, 1280 and 1440; failed test-form ticket at 1440; test email at 375, 1280 and 1440; stats at 375 and 1440 |
| Normal and mismatch | 17 | Mismatch sign-in at 375 and 1440; five normal screens at 375, 1280 and 1440 |

Results: `axe-m9-demo.json`, `axe-m9-budget.json` and `axe-m9-normal.json` in the session scratchpad.

### 13.4 Findings

No critical or major findings.

| ID | Severity | Screen, viewport | Finding | Fix |
|---|---|---|---|---|
| M9-1 | Minor | Queue budget notice, 1280 and 375 (fits on one line at 768 and 1440) | 14.14 defines the compact variant as a one-line message with a 32 px target height. In the 384 px queue at 1280, and at 375, the visible sentence wraps to two lines, and the break falls inside the time ("…fail until / 00:00 UTC."). It wraps rather than truncates, so nothing is lost, but it is the D-45 problem again for the new notice. | Architect's call on the copy: shorten the visible part so it fits about 300 px of `text-small` (for example "AI budget used up until 00:00 UTC.") and move "New tickets fail until then" into the screen-reader continuation. Or accept two lines in D-49, and keep "00:00 UTC" together with a no-break space. |
| M9-2 | Minor | Stats, all widths, demo mode | The Approval rate caption "replies sent of decided tickets" and the chart caption "whose reply was sent" say "sent", but in demo mode no reply is ever sent. This copy is older than milestone 9; demo mode makes it untrue (the D-48 / D-49 principle: copy states only what is true). I did not check the metric's API definition. | Architect: use wording that holds on every deployment (for example "approved of decided tickets"), or a demo-aware caption. |
| M9-3 | Optional | Money dialog, demo mode, 1440 | The quick dialog says "Demo: nothing is emailed."; the money dialog only changes its button label. That meets the spec, but the two dialogs are inconsistent. | Add the same line to the money dialog in demo mode. |
| M9-4 | Optional, existing | Ticket "Policies cited", all widths | The source path repeats the document title and mixes separators: "Shipping and delivery › Shipping and delivery > Tracking your order". | Drop the repeated document title, or render the heading path with the same separator. |

R4-1 and R4-2 (optional, from round 4) are unchanged.

### 13.5 Screenshots (milestone 9)

All new, in `docs/screenshots/after/`, prefixed `m9-`; 54 files.

- **Demo:**
  - `m9-sign-in-demo-{375,768,1280,1440}`;
  - `m9-demo-inbox-{375,768,1280,1440}`;
  - `m9-demo-ticket-awaiting-{375,1280,1440}`, `m9-demo-delivery-awaiting-1440`;
  - `m9-demo-quick-approve-1440`, `m9-demo-edit-mode-1440`, `m9-demo-money-dialog-1440`, `m9-demo-money-dialog-edit-1440`;
  - `m9-demo-approved-toast-1440`, `m9-demo-ticket-approved-{375,1440}`, `m9-demo-delivery-not-emailed-1440`;
  - `m9-demo-ticket-not-found-{375,1440}`.
- **Budget reached:**
  - `m9-budget-inbox-demo-{375,768,1280,1440}`, `m9-budget-inbox-1440` (no banner), `m9-budget-queue-notices-1440-zoom2x`;
  - `m9-budget-ticket-failed-{375,768,1280,1440}`, `m9-budget-ticket-failed-testform-1440`;
  - `m9-budget-test-email-{375,768,1280,1440}`;
  - `m9-budget-stats-{375,1440}`.
- **Mismatch:** `m9-mismatch-sign-in-{375,1440}`.
- **Normal regressions:**
  - `m9-normal-inbox-{375,1280,1440}`;
  - `m9-normal-ticket-awaiting-email-{375,1280,1440}`;
  - `m9-normal-test-email-{375,1440}`;
  - `m9-normal-stats-{375,1440}`;
  - `m9-normal-ticket-not-found-{375,1440}`;
  - `m9-normal-approved-toast-1440`.
- **Folder:** about 21.1 MB in total, above the 15 MB guide. The milestone 9 set adds about 5 MB; I removed the redundant 768 px regression shots to keep it down.
- **README screenshots** (separate request, clean data, see 13.6): `docs/screenshots/readme/inbox-1440.png`, `ticket-awaiting-money-1440.png`, `ticket-citations-1440.png` and `stats-1440.png`.

### 13.6 README screenshots

- Captured from a separate scratch database (`copilot_readme`: migrations, ingest and `seed_demo --extra 20`, mock mode), with a normal-mode API and dashboard, then dropped. No random-letter test tickets appear.
- `ticket-awaiting-money-1440.png` is "Chipped mug in my order #1047".
- `ticket-citations-1440.png` shows "Where is my order #1042?", scrolled to the final reply and "Policies cited".
- `stats-1440.png` comes from mock mode, so the cost and latency tiles read "No data". Use it only if that is acceptable.

### 13.7 Not tested, and limits (milestone 9)

- Same limits as before: no real screen reader, no physical touch device, Chromium only.
- The banner copy for the mismatch case was not judged, by instruction (D-51 replaces it).
- The non-demo "not queued" toast ("…see the Delivery section.") cannot be triggered from the UI without an API in that state. It was read in the source (`approvedToast`) and matches D-50.
- I did not run 1024 px, or 200% text with the budget notice.
- **Data changes:**
  - **Dev database:** two fresh n8n tickets. One was approved in normal mode, so its reply (to `tom.vries@example.com`) is `pending` in the outbox; no sender ran.
  - **Scratch databases:** all other changes, and both scratch databases were dropped.

### 13.8 Verdict

No critical or major issues remain:
- **Demo:** the copy follows what the API reports and never says "send".
- **Delivery:** the "Not emailed" state, the toasts and the not-found reset sentence match D-49 and D-50.
- **Budget:** the budget-reached states are attention-toned and stack in the specified order, and Reprocess is disabled with a visible reason.
- **Sign-in:** the password is withheld on a mismatch.
- **Layout:** the page never scrolls at 1280 or 1440 with the banner and the budget notice both shown.
- **axe:** clean on all 41 scans.

M9-1 and M9-2 are minor copy and fit issues for the architect; M9-3 and M9-4 are optional. The coming D-51 `web/` commit needs its own confirmation round before this approval can cover it.

Milestone 9 reviewed commit `54d0f75a106edad890cb37ae9416e43c859c6d8a`; milestone 9 verdict: approved for that commit (superseded by section 14, because `web/` changed afterwards).

---

## 14. Milestone 9, round 2: confirmation of D-51 and D-52

- **Commit reviewed:** `6d90519`, the last `web/` change on `docs/release`.
- **Changes since `54d0f75`:**
  - `4c4f523` (D-51): an attention-tone warning banner when web `DEMO_MODE` is on but the API does not confirm demo mode, and budget failures recognised by `failure_reason`.
  - `c702961` (D-52, which answers M9-1 to M9-4).
  - `6d90519`: end-to-end tests only.
  - API changes `327f5a7` and `846a4d0`.
- **Setup:** as in section 13, with a production build at `6d90519`. A new scratch database (`copilot_review2`: migrations, ingest, `seed_demo --extra 20`, and a weekly report for 2026-12-07) was dropped afterwards; the dev database was not used. There were two stacks:
  1. **Mismatch:** the API in normal mock mode, one web server with `DEMO_MODE=true` and the placeholder password `sample-demo-password`, and a second web server without it.
  2. **Demo with the budget reached:** API `DEMO_MODE=true`, `LLM_MOCK=false`, `LLM_DAILY_BUDGET_USD=0` and a fake key, so the budget refused every call and no model was called.
- **Impeccable:** Operate mode; `audit`, `adapt` and `harden`, with `craft-floor.md` as the bar. DEGRADED single-context run, as before.

### 14.1 Results

**Unconfirmed-demo warning banner (D-51), at 375, 768, 1280 and 1440:**
- **Copy:** "Demo mode is not confirmed by the API, so approved replies to email tickets may be sent to customers." from 768 px up, and "Demo not confirmed: replies may be emailed." below 768 px. `data-tone="attention"`.
- **Colours:** background `attention-bg` rgb(253, 245, 227), text `attention-fg` rgb(122, 78, 5), border `attention-line`.
- **Contrast:** text 6.63:1 (AA); the 16 px Warning icon 4.61:1 (needs 3:1).
- **Icon:** `aria-hidden`, 8 px from the text. The banner is still a plain region, not a live region.
- **Height:** 32 px at every width; the long sentence now fits one line at 768.
- **No page scroll at 1280 and 1440:** on the inbox and on a money ticket, the page height equals the viewport (800/800, 900/900), the wheel test left `scrollY` at 0, and the decision bar ends exactly at the viewport bottom.
- **200% text at 1280:** the banner grows to 97 px, `--banner-height` follows, and the page still does not scroll.
- **Forced colours (emulated):** the background turns white and the text black; the icon keeps its amber token colour (the same as R4-1, still visible).
- **Sign-in on this deployment:** still no password. The server logged exactly one warning naming the cause, with no password in the log.

**Queue budget notice (D-52, answers M9-1):**
- Visible text "Daily AI budget used up until 00:00 UTC.", with a no-break space between the time and "UTC". The screen-reader continuation is " New tickets fail until then; failed tickets can be reprocessed after that."
- The notice box is 32 px high, one line, at 320, 375, 768, 1280 and 1440, so it meets the target height of the compact variant (14.14). The time no longer splits.
- With the demo banner and the budget notice both shown, the page height equals the viewport at 1280 and 1440, and `scrollY` stays 0.

**Approval-rate wording (D-52, answers M9-2):**
- **Stats KPI caption:** "approved or auto-approved, of decided tickets".
- **Stats chart summary:** "Share of each day's decided tickets that were approved or auto-approved, per day (UTC)."
- **Weekly report** (week of 7 Dec 2026): the same KPI caption.
- "replies sent" and "reply was sent" appear nowhere on either page.
- Checked at 1440 and 375.

**Money dialog (D-52, answers M9-3):**
- Demo mode, n8n ticket, at 1440 and 375: the line "Demo: nothing is emailed." and the button "Approve".
- Test-form ticket: "Test ticket: nothing is emailed."
- Email ticket in normal mode: no extra line, button "Approve and send", as before.

**Citation source path (D-52, answers M9-4):**
- "Shipping and delivery › Tracking your order" at 1440 and 375, with one separator and no repeated document title.

### 14.2 axe (round 2)

17 scans, **0 violations of any impact**:

| Screen | Widths |
|---|---|
| Mismatch inbox | 375, 1280, 1440 |
| Mismatch ticket | 1280, 1440 |
| Stats | 375, 1440 |
| Weekly report | 375, 1440 |
| Money dialog, test ticket | 1440 |
| Citations | 375, 1440 |
| Budget inbox with the demo banner | 375, 1280, 1440 |
| Money dialog, demo | 375, 1440 |

Results: `axe-m9r2-a.json` (12 scans) and `axe-m9r2-b.json` (5 scans) in the session scratchpad.

### 14.3 Findings

No critical, major or minor findings. M9-1 to M9-4 are fixed.

| ID | Severity | Screen, viewport | Finding | Fix |
|---|---|---|---|---|
| M9R2-1 | Optional | Unconfirmed-demo banner, 200% text at 1280 | When the long sentence wraps to three lines, the icon centres on the text block instead of the first line. | `items-start` on the banner, and nudge the icon down to align with the first line's cap height. |

R4-1 (icon colour in forced colours) now also applies to the warning banner icon; it is still optional.

### 14.4 Screenshots (round 2)

25 new files in `docs/screenshots/after/`, prefixed `m9-r2-`:

- **Unconfirmed-demo banner:**
  - `m9-r2-mismatch-inbox-{375,768,1280,1440}`, `m9-r2-mismatch-ticket-{1280,1440}`;
  - `m9-r2-mismatch-banner-{375,1440}-zoom2x`, `m9-r2-mismatch-banner-forced-colors-1440-zoom2x`.
- **Budget notice:** `m9-r2-budget-inbox-demo-{320,375,768,1280,1440}`, `m9-r2-budget-notice-{375,1280}-zoom2x`.
- **Approval-rate wording:** `m9-r2-stats-{375,1440}`, `m9-r2-report-week-{375,1440}`.
- **Money dialog:** `m9-r2-money-dialog-demo-{375,1440}`, `m9-r2-money-dialog-test-1440`.
- **Citations:** `m9-r2-citations-{375,1440}`.

The folder is now about 23.2 MB.

### 14.5 Not tested, and limits

- Same limits as before: no real screen reader, no physical touch device, Chromium only, forced colours emulated.
- Not re-run, because only test files changed or no visual change was expected:
  - the screens outside the list above;
  - the `failure_reason` change (the budget-failed ticket notice was checked in section 13 and the rule now only narrows);
  - `server-only` and the per-cause warning log.
- **API changes:**
  - `327f5a7` (spend fields null in mock mode): no budget UI appeared in the mock-mode run, as required.
  - `846a4d0`: the reworded API caption was read only through the weekly report page.

### 14.6 Verdict

D-51 and D-52 are built as specified, and they fix M9-1 to M9-4:
- the unconfirmed-demo warning reads clearly at every width, passes AA contrast and never causes page scroll;
- the queue budget notice is one line;
- axe is clean on all 17 scans.

No critical or major issues remain.

Reviewed commit: 6d9051990b16ffce5b9c0c360545a48d61825d16

Verdict: APPROVED

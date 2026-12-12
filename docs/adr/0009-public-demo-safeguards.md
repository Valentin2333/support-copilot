# ADR 0009: Public demo safeguards: no email, a daily reset and a daily LLM budget

- Status: accepted
- Date: 2026-12-12

## Context

A public demo lets anyone with the shown password approve tickets and submit test-form emails. Until now `DEMO_MODE` existed only in the dashboard (`web/`): it shows the password on the sign-in page and a banner. The API knew nothing about it, so three things a public demo needs were not enforced anywhere ([ADR 0007](0007-dashboard-access.md), "What the public demo still needs"; [DESIGN.md](../DESIGN.md) 12.1, G-6 and D-48):

1. Nothing may ever be emailed. An approved reply to an n8n ticket was queued for sending like on any deployment.
2. Visitor data must not pile up. There was no reset.
3. LLM spend must be bounded. The test-form caps bound how many runs visitors start, not what they cost (retries and fallbacks vary per run, ADR 0004), and nothing bounded the other callers.

All three have to hold in the API, by deterministic code: the dashboard is one client among several (n8n, the CLIs), and a browser-side flag protects nothing.

## Decision

### `DEMO_MODE` in the API

A new setting, `DEMO_MODE` (default `false`), read by the API like every other setting. docker-compose passes the same variable to the API and the dashboard, so the two agree. It turns on the two safeguards below; the budget applies in every mode.

### No email in demo mode

The outbox is the only way out (ADR 0005): n8n sends what `POST /outbox/claim` hands it. Demo mode closes that exit and everything that feeds it, each in its own place, so no single forgotten check can send:

| Path | Demo mode behaviour |
|---|---|
| `POST /outbox/claim` | Always `200 []`, without touching the database. A repeated `claim_id` too, so a reply claimed before demo mode was turned on is not handed out again. n8n's poll simply finds nothing. |
| Auto-approval (`process_ticket`) and a person's approval (`decide_ticket`) | An approved reply to an n8n ticket gets `reply_status = 'none'` and `reply_error = "not emailed: the API runs in demo mode (DEMO_MODE), which sends no replies"`. Never `pending`, so never `sending`. `delivery_columns` in `app/tickets/service.py` is the one place that decides this. |
| `POST /tickets/{id}/reply/retry` | Always `409` with "the API runs in demo mode (DEMO_MODE): replies are never emailed". Nothing is put back in the queue. |
| `POST /tickets/{id}/reprocess`, startup recovery, `process_pending` | They all end in `process_ticket`, which the API's runner and the CLI call with the API's `demo_mode`, so the rule above applies. |
| Test-form, demo and eval tickets | Never emailed in any mode (ADR 0005); unchanged. |

`demo_mode` is a required keyword argument of `process_ticket`, `decide_ticket`, `claim_replies`, `retry_reply` and `IntakeRunner`: no caller can forget it and fall back to sending.

The reason is stored in `reply_error`, which already holds why a reply was not sent; its status stays `none` because no new delivery state is needed (and the dashboard's schema of `reply_status` stays valid). A reply already `pending` when demo mode is turned on stays `pending` but is never handed out, and the next reset deletes it.

### The daily reset

When `DEMO_MODE` is true, a scheduler inside the API (`app/demo/scheduler.py`) runs the reset every day at `DEMO_RESET_HOUR_UTC` (default 3, an hour after the nightly reports at 2). It never runs at start-up, so a restart or deploy does not wipe what a visitor is looking at, and it is never started when `DEMO_MODE` is false. The same reset runs by hand with `python -m app.demo.reset`, which refuses unless `DEMO_MODE` is true or `--force` is given.

What it deletes, in one transaction with a 60 s statement timeout and a 10 s lock timeout (I checked every table and migration):

| Table | What happens | Why |
|---|---|---|
| `tickets` | All rows | The visitor data itself. Decisions, replies and the outbox state are columns of this table (migrations 0003, 0005, 0007). |
| `checkpoints`, `checkpoint_blobs`, `checkpoint_writes` | All rows | LangGraph's state; every thread is a ticket (`thread_id` = ticket id), and they hold the ticket text. `checkpoint_migrations` stays. |
| `llm_calls` | Rows tied to a ticket, except today's real calls | Today's real calls stay, without their ticket (the foreign key sets it to null), because the daily budget counts them: deleting them would hand out a fresh budget at every reset. Rows without a ticket (policy searches) stay; they hold no customer data. |
| `test_form_runs` | Rows older than 24 hours | Newer rows stay, without their ticket, so the test form's rolling caps keep counting across the reset. Migration 0008 changes the foreign key from `ON DELETE CASCADE` to `ON DELETE SET NULL` for this; before, deleting a ticket emptied the caps' windows. |
| `weekly_reports` | All rows | They list ticket ids. The due reports are regenerated from the new data after the seed (when `REPORTS_ENABLED`), so the reports page is not empty until the next night. |
| `policy_documents`, `policy_chunks`, `schema_migrations` | Kept | Not derived from tickets. |

Then the demo seed (`app/tickets/seed_demo.py`, now also callable with the API's own pool and agent) creates and processes the ten demo tickets again. It cannot share the delete's transaction, because the agent writes through its own connections; it is idempotent, so a seed that fails half-way is completed by the next reset or by running the command. In mock mode the seed is free. With a real model it costs money, so the scheduled reset seeds only if `DEMO_RESET_ALLOW_REAL_LLM` is true (otherwise it deletes and logs a warning that the demo is empty), and the command only with `--allow-real-llm`. Either way the seed's calls count against the daily budget.

Two instances never reset at once: the reset takes a session-level Postgres advisory lock (`pg_try_advisory_lock(7_301_009)`) on a connection of its own, holds it from before the delete until after the seed, and releases it by closing that connection; an instance that cannot take it skips the run. The weekly-report job uses a transaction-level lock instead, because it does all its work in one transaction; the reset's seed does not. The whole scheduled run has a 15-minute deadline. Failures are logged (database errors with class and SQLSTATE only) and never stop the loop or the API.

Requests that touch a ticket while it is being deleted behave as for any deleted ticket: a decision gets 404, and a background run that finishes afterwards finds no row to save and logs it. Such a run may also write LangGraph checkpoints for its (now deleted) ticket after the delete committed: they are orphaned rows with the ticket's text, unreachable from the API, and the next reset deletes them (it deletes every checkpoint, not only those of existing tickets). On a public demo, reset at a quiet hour to keep this rare.

### The daily LLM budget

`LLM_DAILY_BUDGET_USD` (default `1.00`) is a spend limit per UTC day. Before every real (non-mock) chat attempt and embedding batch, `app/llm/daily_budget.py` sums today's cost from `llm_calls`. At or over the budget, the call is not made: `DailyBudgetReached` is raised, and the agent run fails like any node failure. The ticket becomes `failed` with `classify failed: daily LLM budget reached (resets at 00:00 UTC)` and no reply, so it is visible in the dashboard's failed view and can be reprocessed (dashboard or `process_pending --include-failed`) once the budget allows. The ticket also gets `failure_reason = 'llm_budget'` (migration 0009), in the list rows and the detail, so the dashboard never has to match on the text in `error`. It is stored, not derived: the agent's node guard knows the cause from the exception's type (`DailyBudgetReached`) at the moment of failure, while `error` is free text meant for people, and the column keeps that type information after the run. A check constraint allows only known values and only on `failed` tickets; it is cleared, like `error`, in the same statement that starts a new run (reprocessing, `process_pending`). Every other failure, including "daily LLM budget could not be checked", has `null`. Policy search answers 503 with the same reason. `GET /dashboard/config` reports the budget, today's spend and whether it is reached.

**The default.** `1.00` rather than "no cap". In mock mode (the default) nothing is spent and the budget never refuses anything. Someone who switches to a real model without reading this gets at most about a dollar a day spent (a few hundred tickets with the default Haiku-class model) instead of an unbounded bill; raising it is one setting. `0` allows no real call at all, matching `TEST_FORM_MAX_*=0` turning the test form off. There is deliberately no "unlimited" value: an operator who wants more sets a larger number (up to 1000).

**Unknown costs.** A call whose cost is null (LiteLLM had no price for the model) is counted at a conservative `$0.01`, about five times a typical call of the default model, whenever it may have been billed: it succeeded (even when the provider reported no usage, so a provider that omits usage cannot slip past the budget), it returned tokens, its answer was unusable (`error_type = 'InvalidStructuredOutput'`: the call itself was paid), or it timed out (the provider may have finished and billed it). A plain error (bad request, rate limit, outage) has no tokens and counts nothing; otherwise a provider outage would use up the day's budget while spending nothing. If today's spend cannot be read (database down), the call is refused: fail closed.

**Where it applies.** Everywhere the call log is on: the API for its whole lifetime, the demo seed and reset, and `process_pending`. Anywhere else a real call fails closed (`DailyBudgetUnknown`, "daily LLM budget could not be checked"), so a new entry point that forgets to install the ledger cannot spend unbudgeted. The only exception is an explicit `unmetered()` block, used by the eval suite (`evals.run`, `evals.compare_classifiers`) and policy ingest (`app.rag.ingest`): they log no calls (by design, ADR 0004), so there is nothing to count against; both are operator commands, the evals refuse a real model without `--allow-real-llm`, and ingest embeds only new or changed chunks before the API starts. Their calls are outside the budget. On shutdown the API stops the runner and both schedulers before it removes the ledger and the call log, so nothing runs unbudgeted in between.

**Races and overshoot.** The check is a read before each attempt, not a reservation, so the day can end above the budget. What can be spent after it is reached:

- calls already running at that moment: up to `INTAKE_MAX_CONCURRENCY` (default 2) agent runs per API instance, a demo reset's seed (it runs outside that limit, one ticket at a time), and any number of policy searches (one embedding call each; `/policies/search` has no rate limit of its own);
- other processes that check at the same moment: several API instances, or a CLI (`process_pending`, `seed_demo`, the reset) running next to the API;
- LiteLLM writes success rows from a background queue a moment after the call returns, so a check just after can miss the last few calls;
- rows that are never written: the call log is best-effort (`record_call` swallows errors, ADR 0004), so a call made while the database refuses inserts is not counted at all.

The first three add at most one attempt per call involved: a few cents with the default model. The last is unbounded in principle but needs the database to reject inserts while still answering the spend query. An advisory lock around every call would make the limit exact, but it would also serialise every LLM call in the system; the overshoot is the better trade here.

### The public surface, checked

No new rate limits are added: nothing unauthenticated can start an agent run.

| Route | Who | Starts an agent run? | Bound |
|---|---|---|---|
| `GET /health`, `GET /health/ready` | anyone | no | none needed |
| `POST /webhooks/email` | n8n, HMAC (`WEBHOOK_SECRET`) | yes | uncapped by design (real customers), now bounded in money by the daily budget |
| `POST /webhooks/test-form` | dashboard server, HMAC (`TEST_FORM_SECRET`) | yes | `TEST_FORM_MAX_PER_HOUR`/`_PER_DAY` (rolling, under an advisory lock), and the budget |
| `POST /tickets/{id}/reprocess` | dashboard token | yes | test-form tickets count against the caps; n8n tickets only against the budget |
| `GET /policies/search` | dashboard token | one embedding call (real mode) | the budget |
| `POST /tickets/{id}/decision` | dashboard token | resumes a paused run (no LLM call) | none needed |
| `/outbox/*` | n8n, HMAC (`OUTBOX_SECRET`) | no | nothing in demo mode |

The route guard test from ADR 0007 keeps this true for new routes. One gap remains outside the API: a leaked `WEBHOOK_SECRET` can create unlimited n8n tickets. On the public demo, n8n need not run at all (the demo's tickets come from the seed and the test form); if it does, its secret is as sensitive as the database password, and the budget bounds the cost of a leak.

## Consequences

- The dashboard reads `demo_mode`, `demo_reset_at` and `llm_budget` from `GET /dashboard/config`. The UI changes that follow from them are design decisions (DESIGN.md D-49, D-50) and went through the design review; see the update below.
- `DEMO_MODE` must be set on both the API and the dashboard. docker-compose passes one variable to both; a deployment that sets them separately must keep them equal. The dashboard's own flag only turns the banner on; what the copy promises comes from the API's `demo_mode` (update below). With the API in demo mode and the dashboard not, nothing is emailed and the ticket copy says so, but there is no banner and no demo sign-in notice. The other way round, the API would still send, so the banner turns into a warning that approved replies may be emailed (D-51) and the sign-in page withholds the demo password.
- Turning `DEMO_MODE` on in a database with real customer tickets deletes them at the next reset hour. It is meant for a dedicated demo database only; the runbook says so.
- Test-form runs now outlive their ticket (migration 0008). Tests that need empty caps delete `test_form_runs` as well as `tickets`.
- The budget adds one indexed aggregate query on `llm_calls` per real LLM attempt. Mock mode does not query, neither before calls nor in `GET /dashboard/config` (which the dashboard polls): there `spent_today_usd` and `unpriced_calls_today` are null and `reached` is false.
- Known limits: the budget is a soft limit (above); it counts only logged calls, and the eval suite and ingest are outside it by an explicit opt-out; a reset that times out half-way through the seed leaves the demo with fewer tickets until the next reset or a manual run.

## Update (later in milestone 9): the dashboard follows the API

The first Consequences bullet originally said this milestone changes no UI. It did, through the design process (DESIGN.md D-49 and D-50, with a design review), and every change reads the API's `GET /dashboard/config` rather than the web server's own flag:

- The demo banner's copy: with the API in demo mode it says replies are never emailed and when the data resets (`demo_reset_at`); otherwise it warns that demo mode is not confirmed and replies may be emailed (D-51).
- Demo approval and delivery copy: approving does not claim to send, and an approved email ticket shows that it was not emailed, with the API's reason (`reply_error`).
- Daily budget notices: a ticket that failed on the budget, the queue and the test-email page say the budget is reached and when it resets; the Stats page shows today's spend against the budget (only when `applies` is true, so never in mock mode).
- The demo password on the sign-in page is withheld unless the API confirms `demo_mode = true` (D-50). If the API says otherwise or cannot be read, the sign-in page shows no demo notice, and the web server logs a warning so the operator learns why.

The exact copy and layout are in DESIGN.md (D-49, D-50), not here.

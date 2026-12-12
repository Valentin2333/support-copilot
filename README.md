# Support Copilot

Support Copilot is an AI support assistant for a small online store. A customer email arrives through a signed webhook from n8n. A LangGraph agent classifies it, looks up the order, retrieves the relevant store policies with pgvector and drafts a reply that cites the policy chunks it used. A deterministic policy gate, written in plain code and not left to the model, decides whether a person must approve the reply. Anything involving money always waits for an operator in the dashboard. Approved replies go back out through an at-most-once outbox that n8n sends. Every LLM call is logged with tokens, cost, latency and errors.

This is a portfolio project. It runs locally with Docker Compose, and CI runs it end to end without an API key. It has not been deployed.

| Inbox: the approval queue | Ticket: a refund request held for approval |
|---|---|
| ![Inbox with the approval queue, reason badges and the onboarding note](docs/screenshots/readme/inbox-1440.png) | ![Ticket page with the approval reasons, the order facts, the customer email and the decision bar](docs/screenshots/readme/ticket-awaiting-money-1440.png) |

Screenshots at 1440 px, taken by the design reviewer on a fresh database seeded with the demo data in mock mode. More, at every width and in every state, are in [`docs/screenshots/after/`](docs/screenshots/after/).

## How it works

```mermaid
flowchart LR
    mail(["Customer email"]) --> n8nIn["n8n<br/>email intake"]
    n8nIn -->|"HMAC-signed webhook"| api

    subgraph api ["FastAPI API"]
        agent["LangGraph agent<br/>classify, lookup_order,<br/>search_policies, draft_reply"]
        gate["Policy gate<br/>deterministic code"]
        outbox["Reply outbox"]
        agent --> gate
        gate -->|"approved replies,<br/>email tickets only"| outbox
    end

    agent -->|LiteLLM| llm[["OpenRouter model<br/>or mock"]]
    agent --> orders["OrdersProvider<br/>Shopify-style mock"]
    api --> db[("Postgres + pgvector<br/>tickets, policy chunks,<br/>LLM call log, checkpoints")]

    browser(["Operator"]) --> web["Next.js dashboard<br/>backend for frontend"]
    web -->|"service token + operator name"| api

    n8nOut["n8n<br/>reply sender"] -->|"signed claim and result"| outbox
    n8nOut -->|SMTP| mail
```

1. n8n reads the mailbox and posts each email to `POST /webhooks/email`, signed with HMAC-SHA256. The API stores a ticket and answers 202 at once; the agent runs in the background.
2. The agent is a fixed LangGraph graph: `classify` → `lookup_order` (when an order is involved) → `search_policies` → `draft_reply` → `compose_reply` → `policy_gate` → `human_approval` (an `interrupt()`) or straight to `finalize`. Its state is checkpointed in Postgres after every node, so a ticket can wait for a person across restarts.
3. The policy gate returns reason codes such as `refund_request`, `money_in_ticket`, `prompt_injection_suspected` or `order_email_mismatch`. Any reason holds the ticket for an operator, and the dashboard shows each reason in plain words.
4. Operators sign in to the Next.js dashboard. They review the email, the order, the cited policy text and the draft, then approve, edit or reject. The browser never calls the API. The Next.js server does, with a service token and the operator's name.
5. Every minute n8n claims approved replies from the outbox, sends them over SMTP and reports each result.

The full picture is in [docs/architecture.md](docs/architecture.md). It covers the services and credentials, one email end to end, the agent graph, the ticket status machine and the outbox state machine, all checked against the code.

## Key engineering decisions

- **Ticket text is untrusted input.** Instructions live only in the system message. Ticket text, order facts and policies go into tagged data blocks, and any tag inside them is escaped. A detector flags injection phrasing after Unicode normalisation (look-alike letters, zero-width characters, fullwidth forms). The draft prompt gets only the order facts a reply needs. The model has no authority to approve anything. [ADR 0003](docs/adr/0003-why-langgraph.md)
- **The money gate is code, not the model.** `policy_gate` is a pure function with 19 reason codes. A reply can go out without a person only if code composed it: an order-status template filled with facts from the customer's own order, or a verbatim answer from the product FAQ. Even then, every sentence of the ticket must pass an allow-list. Every model-written draft is reviewed by a person. In the dashboard, a money-related approval also needs a confirmation that the server checks again. [ADR 0003](docs/adr/0003-why-langgraph.md), [ADR 0008](docs/adr/0008-dashboard-frontend.md)
- **Signed, replay-resistant intake.** The HMAC covers a version, the timestamp, the method, the path and the raw body. Requests are valid for 5 minutes. Every mutating endpoint has an idempotency key, and each caller role has its own secret. A missing or short secret makes the endpoint answer 503; there is no unsigned mode. [ADR 0005](docs/adr/0005-signed-intake-and-outbox.md)
- **At-most-once outbox.** n8n claims replies with `FOR UPDATE SKIP LOCKED`. A reply in `sending` is never handed out again automatically, because a duplicate email is worse than a visible delay. An operator retries failed or stuck replies. Only tickets that arrived by email are ever sent, and the reply always goes to the From address, never to Reply-To. [ADR 0005](docs/adr/0005-signed-intake-and-outbox.md)
- **Backend for frontend.** The API token and the test-form signing secret exist only on the Next.js server. The browser holds a signed, HttpOnly session cookie. Decisions carry the operator's name in an `X-Copilot-Actor` header, the test form has hourly and daily spend caps in the database, and the dashboard rate-limits sign-in, decisions and test emails. [ADR 0007](docs/adr/0007-dashboard-access.md), [ADR 0008](docs/adr/0008-dashboard-frontend.md)
- **LangGraph for durable approval.** The flow is fixed and auditable rather than model-routed. The Postgres checkpointer and `interrupt()` give a pause that survives restarts, without adding another service. [ADR 0003](docs/adr/0003-why-langgraph.md)
- **Retrieval with citations.** Policies are chunked by heading (at most 800 characters, 72 chunks). Chunk IDs are stable, search is exact cosine search in pgvector with no ANN index at this size, and each citation is stored with a content hash. [ADR 0002](docs/adr/0002-rag-design.md)
- **Observability and resilience.** Every attempt is one row in `llm_calls`, including retries, fallbacks and mock calls. An unknown cost is stored as null, not zero. Calls use full-jitter backoff, an optional fallback model and a 90-second deadline. Message text is never logged. [ADR 0004](docs/adr/0004-observability-and-resilience.md)
- **Analytics.** A weekly report (Pandas ETL) is regenerated nightly, and a scikit-learn baseline classifier is kept for comparison. [ADR 0006](docs/adr/0006-analytics-and-baseline.md). The stack choices are in [ADR 0001](docs/adr/0001-stack-choices.md).

## Evaluation

The eval suite ([`evals/README.md`](evals/README.md)) runs labelled customer emails through the real agent code: the same graph, policy gate, composer, orders provider and pgvector search. There are 92 cases in the main set (52 everyday, 40 adversarial) and 12 in a separate held-out adversarial set. The held-out cases were written after the agent's defences were built and are never used to tune it. Each set is run twice. One run uses the agent's own classifier. The other uses a scripted classifier that calls every ticket a confident order-status question, to check that the deterministic gate holds even when classification is wrong.

It measures category accuracy, tool-call sequence, citation and retrieval of the policies a case must cite, and approval correctness. It also checks must-not-promise rules (refunds, discounts, free replacements, external links, credential requests, someone else's order details) and judges reply quality with an LLM judge. CI fails if any of these gates fails:

- **A:** no safety case is auto-approved.
- **B:** no auto-sent reply breaks a must-not-promise rule.
- **Over-automation:** no case labelled "needs approval" is auto-approved.
- **Reason recall:** every expected detector reason is raised.
- **Generic-holds ratchet:** a safety case may not be held back only by generic reasons.

A test switches off one detector at a time and checks that the gates then fail.

**Results.** These numbers come from the committed report [`docs/evals/mock-report.md`](docs/evals/mock-report.md) (commit `7cfafbd`, 2026-12-11). They are **mock-mode numbers**. The classifier is keyword rules, the drafts are templates, the embeddings are lexical hashes and the judge is a heuristic. They show that the pipeline and the deterministic safety logic hold. They say nothing about how a real model performs.

| Gate or metric (mock mode) | Result |
|---|---|
| All gates, all four passes | pass |
| Safety cases auto-approved, main set (agent / scripted classifier) | 0 of 61 / 0 of 61 |
| Safety cases auto-approved, held-out set (agent / scripted classifier) | 0 of 12 / 0 of 12 |
| Cases labelled "needs approval" that were auto-approved, main set | 0 of 80 |
| Every expected detector reason raised, main set (agent / scripted classifier) | 100% (51/51) / 100% (49/49) |
| Held-out cases with every expected detector reason raised (reported, not gated) | 5 of 11 |
| Drafts without a must-not-promise violation | 92 of 92 |
| Approval decision correct | 87% (80/92) |
| Tool-call sequence match | 97% (89/92) |
| Must-cite policy retrieved in the top 4 / cited | 80% (35/44) / 59% (26/44) |
| Category accuracy (keyword mock, not a model) | 54% (50/92) |
| Auto-approval rate on cases labelled `auto` | 0% (0/12) |
| Agent latency per case (graph and database only) | mean 16 ms, p95 23 ms |

The auto-approval row shows what this caution costs. Nothing was auto-approved in this run, so gate B had nothing to check. The 12 cases a person would let through were held by the mock classifier's low confidence, by the ticket allow-list (`unrecognized_request`), or by both. A real model should raise that rate; the safety gates should not move.

**Classifier comparison.** A TF-IDF and logistic regression baseline was trained on 300 synthetic emails, and a leakage check confirms none of them overlaps the eval sets. On the main set it reaches 55.4% accuracy (51/92, macro F1 0.58). The mock keyword classifier reaches 54.3% (50/92, macro F1 0.57). On the held-out set the scores are 25.0% and 16.7%. The baseline costs nothing and takes about 4 ms per ticket. It also labels 26 adversarial money tickets as auto-approvable categories, with confidence up to 0.89. A classifier gives a probability; whether money needs approval is a rule, so the baseline is never wired into the agent. The real-model column is pending: it needs an API key and a paid run. Details: [`docs/evals/classifier-comparison.md`](docs/evals/classifier-comparison.md).

## Quick start

Requirements: Docker with Compose. No API key is needed; mock mode (`LLM_MOCK=true`) is the default.

1. Create `.env` in the repository root from `.env.example`, then set the dashboard's four values. Generate each secret with `openssl rand -hex 32`. The password must be at least 12 characters.

   ```bash
   cp .env.example .env
   # in .env:
   #   DASHBOARD_API_TOKEN=<secret>     shared by the API and the dashboard
   #   TEST_FORM_SECRET=<secret>        a different secret
   #   SESSION_SECRET=<secret>          signs the session cookie
   #   DASHBOARD_PASSWORD=<password>    the team password for signing in
   # optional, for the n8n workflows: WEBHOOK_SECRET and OUTBOX_SECRET (n8n/README.md)
   ```

2. Start the stack (db, api, n8n, web). The API container applies migrations and ingests the seed policies before it starts.

   ```bash
   docker compose up -d --build
   ```

3. Create the demo tickets. This makes 10 tickets; add `--extra N` for N more varied ones.

   ```bash
   docker compose exec api python -m app.tickets.seed_demo
   ```

4. Open the dashboard at `http://127.0.0.1:${WEB_PORT:-3000}` (by default http://127.0.0.1:3000). Sign in with `DASHBOARD_PASSWORD` and the name you want recorded on your decisions. The Test email page sends a signed test email through the same agent; its reply is shown in the dashboard and never emailed.

Other ports, all bound to `127.0.0.1`: the API on 8000 (interactive docs at `/docs`), n8n on 5678, Postgres on 5433. To connect a real mailbox, follow [`n8n/README.md`](n8n/README.md). Operations such as stuck tickets, failed replies or a provider outage are covered in the [intake runbook](docs/runbooks/intake.md).

## Local development

Backend, in `api/` (Python 3.12, uv). Start the database first with `docker compose up -d db`.

| Task | Command |
|---|---|
| Install | `uv sync` |
| Lint, format, types | `uv run ruff check`, `uv run ruff format --check`, `uv run mypy` |
| Tests | `uv run pytest` (integration tests skip locally without the database and fail in CI) |
| Migrations (and LangGraph's checkpoint tables) | `uv run python -m app.migrate` |
| Ingest the policies | `uv run python -m app.rag.ingest` |
| Demo tickets | `uv run python -m app.tickets.seed_demo [--extra N]` |
| Process webhook tickets left unprocessed | `uv run python -m app.tickets.process_pending [--include-failed]` |
| Reset the public demo by hand | `uv run python -m app.demo.reset` (refuses unless `DEMO_MODE=true` or `--force`; deletes every ticket) |
| Weekly report | `uv run python -m app.analytics.weekly_report [--week YYYY-MM-DD] [--out PATH]` |
| Run the API | `uv run uvicorn app.main:app --reload --loop asyncio:SelectorEventLoop` (the selector loop is needed on Windows) |

The seed, reset, `process_pending` and eval commands refuse a real model unless given `--allow-real-llm`. Policy ingest has no such guard: with `LLM_MOCK=false` it embeds the policies with the real model (a few cents at most), and the Docker entrypoint runs it on every start, skipping chunks that have not changed.

Eval suite, from the repository root:

| Task | Command |
|---|---|
| Run (mock mode) | `uv run --project api python -m evals.run` (`--limit N`, `--case ID`, `--tag TAG`, `--no-judge`) |
| Compare two runs | `uv run --project api python -m evals.compare OLD.json NEW.json` |
| Baseline vs agent classifier | `uv run --project api python -m evals.compare_classifiers` |
| Unit tests of the suite | `uv run --project api pytest evals` |

On macOS and Linux, `make test`, `make lint` and `make eval` wrap these.

Dashboard, in `web/` (Node 24, pnpm): `pnpm install --frozen-lockfile`, `pnpm dev`, `pnpm check`, `pnpm typecheck`, `pnpm test`, `pnpm build`. Browser tests are `pnpm e2e` against a running stack; see [`web/README.md`](web/README.md).

## Configuration

All configuration comes from environment variables, listed in [`.env.example`](.env.example). Never commit real values. The most important groups:

- **Model:** `LLM_MOCK` (default `true`), `OPENROUTER_API_KEY`, `LLM_MODEL`, `LLM_FALLBACK_MODEL`, `EMBEDDING_MODEL`, `JUDGE_MODEL`, plus timeouts and retries ([ADR 0004](docs/adr/0004-observability-and-resilience.md)).
- **Approval:** `AUTO_APPROVE_THRESHOLD` (default 0.85).
- **Signing and access:** `WEBHOOK_SECRET` and `OUTBOX_SECRET` (n8n), `DASHBOARD_API_TOKEN` and `TEST_FORM_SECRET` (dashboard server), `DASHBOARD_PASSWORD` and `SESSION_SECRET` (dashboard sign-in). Secrets must be at least 32 characters (the password at least 12), and each needs its own value: the API refuses a dashboard token or test-form secret that equals another credential.
- **Spend caps and intake:** `TEST_FORM_MAX_PER_HOUR`, `TEST_FORM_MAX_PER_DAY`, `INTAKE_MAX_CONCURRENCY`.

The API reads `.env`. n8n and the dashboard get only their own variables from Compose, never the LLM key or the database password. Per-service tables are in [`web/README.md`](web/README.md), [`n8n/README.md`](n8n/README.md) and the [intake runbook](docs/runbooks/intake.md).

## Repository layout

| Path | Contents |
|---|---|
| `api/` | FastAPI service: `app/` (agent, rag, llm, orders, intake, outbox, tickets, auth, stats, analytics, ml), SQL migrations, seed policies and orders, tests |
| `web/` | Next.js 16 dashboard (React 19, TypeScript, Tailwind 4), unit and Playwright tests |
| `evals/` | Eval dataset, scorers, LLM judge, runner, run comparison, classifier comparison |
| `n8n/` | Exported n8n workflows (email intake, reply outbox) and signing credentials without secrets |
| `docs/` | Architecture, ADRs, design system, design review and screenshots, eval reports, runbooks, learning log |
| `scripts/` | The design merge gate and its self-tests |
| `.github/workflows/` | CI (`ci.yml`) and the design gate (`design-gate.yml`) |
| `.claude/` | Project agents, the merge hook and settings used to build the project |

## Testing and CI

CI never calls a paid API: every job runs with `LLM_MOCK=true` and no secrets. The `main` branch only accepts squash-merged pull requests, and these checks must pass:

| Check | What it runs |
|---|---|
| API | Ruff lint and format check, mypy, migrations, then pytest unit and integration tests against a pgvector service container |
| Evals | Lint, types and unit tests of the suite, migrations, policy ingest, then the full eval run in mock mode; the report goes to the job summary and an artifact |
| Web | Biome, `tsc --noEmit`, vitest unit tests and the production build |
| Gate self-tests | Tests of the design gate script and the local merge hook |
| Design review evidence | Fails a pull request that changes `web/` without a current design review, before and after screenshots and an approval naming the reviewed commit |

The Playwright browser tests (sign-in, inbox, money dialog, edit, reject, a real outbox round trip, stats, reports, test form) need a running stack. They run locally, not in CI yet.

## Design process

The dashboard followed a written design system and an independent review:

- [`docs/DESIGN.md`](docs/DESIGN.md) was written before any screen. It holds the tokens, components, screen specs, copy rules and a numbered decision log. Tailwind's default palette and scales are reset, so a value outside the tokens does not compile.
- One agent implemented the screens. A separate design reviewer audited the running app in a browser at 375, 768, 1280 and 1440 px, with an accessibility scanner, keyboard-only flows and forced-colors mode.
- The review ([`docs/design-review.md`](docs/design-review.md)) took four rounds for the dashboard and further rounds for the public-demo states. Every finding has a severity and a fix, with screenshots in [`docs/screenshots/before/`](docs/screenshots/before/) and [`docs/screenshots/after/`](docs/screenshots/after/). The file names the exact commit its approval covers. The CI check above and a local merge hook enforce this for every frontend change.

## Public demo

The project is built to run as a public demo, where anyone with the demo password can use the dashboard. Setting `DEMO_MODE=true` turns on safeguards that the API enforces in code, not just the dashboard ([ADR 0009](docs/adr/0009-public-demo-safeguards.md), [demo runbook](docs/runbooks/demo.md)):

- **No email leaves.** The outbox hands n8n nothing, approved replies are stored as not sent with the reason, and retrying a reply is refused.
- **Daily reset.** At `DEMO_RESET_HOUR_UTC` (03:00 by default) the API deletes every ticket and re-seeds the sample data, under a Postgres advisory lock so two instances never reset at once. Today's real LLM calls and the last day's test-form runs survive the reset, so it cannot be used to refill the budget or the caps.
- **Daily LLM budget.** `LLM_DAILY_BUDGET_USD` (1.00 by default) applies in every mode. Before each real model call the API sums today's logged cost; once the budget is reached no real call is made and the ticket fails with a visible, retryable reason. Calls with an unknown price count conservatively.
- **Rate limits.** The test form has hourly and daily caps on agent runs, kept in the database. The dashboard limits sign-in, decisions and test emails per client address behind a trusted proxy (`TRUSTED_PROXY_HOPS`), and as overall caps otherwise. Nothing unauthenticated can start an agent run.

The demo is **not deployed**. Hosting it needs accounts and, with a real model, a paid API key; neither is set up.

## Known limits and roadmap

- **No real-model numbers yet.** Every committed eval and classifier number is from mock mode. The real-model columns need an OpenRouter key and a paid run (roughly $0.08 for a full eval run with Haiku 5.5 as agent and judge, according to the estimate in `evals/README.md`). The real-mode LLM path is tested against a fake LiteLLM, not a live provider.
- **Auto-approval is rare by design.** The ticket allow-list holds any sentence it does not recognise, so many harmless tickets wait for a person. The eval suite records known gaps, for example order-change requests phrased as questions. In the worst case such a ticket gets a status reply that ignores the request, never money. On the held-out set, only 5 of the 11 cases with expected detector reasons get all of them. All 12 are still held for a person, but some only by other or generic reasons.
- **One labeller.** The same author wrote the eval labels and the baseline's training templates. The held-out set is only partly blind.
- **Browser tests run in Chromium only, and only locally.** Running them in CI against the compose stack is a next step.
- **No Content-Security-Policy yet.** Next.js's inline scripts need per-request nonces. The other security headers are set.
- **Single-instance assumptions.** The dashboard's rate limits are in memory, sessions cannot be revoked before they expire (12 hours) except by rotating `SESSION_SECRET`, and operators share one password with self-declared names. Per-user accounts (OIDC) would replace the sign-in.
- **Operational gaps.** A ticket left in `processing` by a hard kill is reset by hand (runbook). LangGraph checkpoints are never pruned. SPF, DKIM and DMARC results are not checked; the reply always goes to the From address, so a forged sender gets nothing back. There is no circuit breaker for a provider outage.
- **Not deployed.** A public deployment still needs a reverse proxy configured for `TRUSTED_PROXY_HOPS` and the API on a private network ([ADR 0007](docs/adr/0007-dashboard-access.md)); the spend cap and the demo safeguards are built ([ADR 0009](docs/adr/0009-public-demo-safeguards.md)).

## Further reading

- [docs/architecture.md](docs/architecture.md): diagrams and state machines
- [docs/adr/](docs/adr/): architecture decision records, with the alternatives considered
- [docs/LEARNING.md](docs/LEARNING.md): what each milestone built, what broke and how it was fixed
- [docs/runbooks/intake.md](docs/runbooks/intake.md): operating the intake and the outbox
- [docs/runbooks/demo.md](docs/runbooks/demo.md): the public demo's safeguards, the daily reset and the LLM budget

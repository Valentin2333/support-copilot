# ADR 0007: Dashboard access: a backend for frontend with a service token

- Status: accepted
- Date: 2026-12-12

## Context

Until now the dashboard endpoints (`/tickets`, `/stats`, `/reports/weekly`, `/policies`, `/mock-shopify`) had no authentication at all, and the runbook told operators to keep the API on localhost. Approving a ticket queues a real email, so milestone 8, which builds the dashboard, has to close that gap. It also adds a public-facing test form that creates tickets, and each ticket costs LLM calls.

The constraints: no new dependencies, no paid infrastructure, no user database to run, CI without network access or keys, and a decision record that names a real person rather than the placeholder `staff`.

## Decision

### The Next.js server is the only client (backend for frontend)

Browsers never call the API. The dashboard's Next.js server signs operators in, keeps their sessions and calls the API from the server side. The API therefore has two callers, and each role has its own credential:

| Caller | Credential | Endpoints |
|---|---|---|
| The dashboard's server | `Authorization: Bearer <DASHBOARD_API_TOKEN>` | `/tickets/**`, `/stats`, `/reports/weekly/**`, `/policies/**`, `/mock-shopify/**`, `/dashboard/**` |
| The dashboard's server, for the test form | HMAC with `TEST_FORM_SECRET` (ADR 0005's scheme) | `POST /webhooks/test-form` |
| n8n | HMAC with `WEBHOOK_SECRET` (ADR 0005) | `POST /webhooks/email` |
| n8n | HMAC with `OUTBOX_SECRET` (ADR 0005) | `POST /outbox/claim`, `POST /outbox/{ticket_id}/result` |
| anyone | none | `GET /health`, `GET /health/ready`; the API docs unless `APP_ENV=production` (below) |

The credentials do not stand in for each other: the token never opens a signed endpoint (the signature decides there, and a token alongside a valid signature is simply ignored), a valid signature never opens a dashboard endpoint, and each signing secret opens only its own routes (the test-form secret gets 401 on `/webhooks/email`, and the webhook secret 401 on `/webhooks/test-form`).

The two intake routes differ only in who calls them and what they may create. `/webhooks/email` is n8n's: its payload's `source` must be exactly `"n8n"` (anything else, `"test_form"` included, is a 422). `/webhooks/test-form` is the dashboard's: its payload has no `source` field at all (an unknown field is a 422), the route itself stores `source = 'test_form'`, and the spend caps below apply. A leaked test-form secret therefore can only create capped test-form tickets, whose replies are never emailed (ADR 0005); it cannot create a ticket whose reply n8n would send.

### The service token

`DASHBOARD_API_TOKEN`, a `SecretStr` of at least 32 characters. `app/auth/dashboard.py` provides `require_dashboard_token`, which every dashboard router declares as a router dependency, so a route added to one of those routers is protected without anyone remembering it.

- **Fail closed.** If the token is unset, shorter than 32 characters, or equal to `WEBHOOK_SECRET`, `OUTBOX_SECRET` or `TEST_FORM_SECRET`, every dashboard endpoint answers `503 {"detail": "dashboard access is not configured"}`, and the API logs a warning at startup. Refusing a token that reuses a signing secret keeps the roles apart: n8n holds two signing secrets and must not be able to read the dashboard. In the same way, `TEST_FORM_SECRET` must be at least 32 characters and differ from `WEBHOOK_SECRET`, `OUTBOX_SECRET` and `DASHBOARD_API_TOKEN`; otherwise `/webhooks/test-form` answers `503 {"detail": "test_form signing is not configured"}`.
- **401 for everything else.** A missing header, another scheme (`Basic`), or a wrong token all get `401 {"detail": "invalid or missing dashboard token"}` with `WWW-Authenticate: Bearer`. The body never says which check failed.
- **Constant time.** Both the expected and the presented token are hashed with SHA-256 and the digests compared with `hmac.compare_digest`, so neither the matching prefix nor the token's length shows in the response time.
- **Rejection logging** reuses ADR 0005's `RejectionLog`: at most one warning a minute, with the route template (`/tickets/{ticket_id}`) and a count of the rejections it did not log. Never the path, the header or anything else the caller sent.
- **Order of checks:** token configured (503), token right (401), then the actor header, path, query and body validation (422) and the database (503). The token is checked before the actor header and before path and query validation, so an unauthenticated caller learns nothing about the parameters. One exception comes from FastAPI: a request whose `Content-Type` is `application/json` has its body parsed before any dependency runs, so malformed JSON gets 422 (`json_invalid`) before the 401. That 422 says only that the bytes were not JSON; well-formed JSON without a token still gets the 401, and so does malformed JSON sent with any other content type.
- **OpenAPI.** The scheme is declared with FastAPI's `HTTPBearer` (as `DashboardToken`), so `/docs` shows it and has an "Authorize" button. The docs (`/docs`, `/redoc`, `/openapi.json`) are served unless `APP_ENV=production`; docker-compose does not set it, so the local stack serves them. They show the API's shape, never its data. In production they are not served at all: only the dashboard's server and n8n reach the API, and both are built against the documented contract, not the live schema.

A test builds its route list from the app's own route table (including routers FastAPI includes lazily) and checks every route:

- anything that is not a FastAPI `APIRoute` (a `Mount`, a plain Starlette route) fails the test, except the docs routes, which are allowed by path;
- a route under `/webhooks` or `/outbox` must have the HMAC dependency (`SignedJson`) in its dependency tree; being under the prefix is not enough;
- every other route must be public by name or have `require_dashboard_token` in its dependency tree.

The guard is itself tested: an app with a planted unsigned `/outbox` route, a token-guarded route under `/webhooks`, an unguarded route and a planted `Mount` fails it with exactly those four problems. The same lists drive parametrized tests of the 401 and 503 paths, of HMAC headers against dashboard routes and of the token against signed routes, so a new route cannot be forgotten.

### Who decided: the actor header

The three endpoints that change a ticket on a person's behalf require `X-Copilot-Actor`, the signed-in operator's display name from the dashboard's session:

- `POST /tickets/{id}/decision`, stored as `decided_by`;
- `POST /tickets/{id}/reprocess`, stored as `reprocessed_by` (with `reprocessed_at`);
- `POST /tickets/{id}/reply/retry`, stored as `reply_retried_by` (with `reply_retried_at`).

The header is checked in this order, and any failure is a 422 in FastAPI's usual format (location `["header", "X-Copilot-Actor"]`) that never echoes the value:

1. The raw header must be ASCII and at most 960 characters (80 × 12, the longest a percent-encoded 80-character name can be). The length is checked on the raw value by the API's own code, not by a FastAPI `max_length`, whose error would echo the input.
2. It is percent-decoded as strict UTF-8 (the dashboard sends `encodeURIComponent(name)`, because HTTP header values cannot carry UTF-8 reliably).
3. It is NFKC-normalised, so fullwidth and other compatibility forms become their plain letters, and stripped of surrounding spaces.
4. It must then be 1 to 80 printable characters: no control characters, line breaks, tabs or invisible formatting characters such as bidirectional overrides and zero-width spaces, so a name can neither forge log lines nor display as something else.
5. Its skeleton must not be a reserved name. The skeleton is the name folded the way the prompt-injection checks fold text (`app/agent/safety.py`: case, accents and common Cyrillic and Greek look-alikes), keeping only letters and digits. The reserved skeletons are `policygate` (`policy_gate`, which the API itself writes for automatic approvals, and "Policy Gate"), `staff` (the placeholder of older decisions), `auto` and `system`. So `Pоlicy Gate` with a Cyrillic `о`, `ＳＴＡＦＦ` and `a.u.t.o` are refused, while names that merely contain them, such as `Staffan` or `Automne Dupont`, are fine.

`decided_by` keeps its meaning: `policy_gate` with `decision_action = 'auto'` for the policy gate, a person's name otherwise. Tickets decided before this milestone keep the placeholder `staff`. The dashboard shows "automatic" from `decision_action`, never from the name. In code, neither `decide_ticket` nor the graph's `resume` has a default decider any more; every caller names one.

**What the name is, and why it is trusted.** The name is self-declared: operators sign in to the dashboard with a shared password and type the name they want recorded. It is an audit label, not proof of identity, and the reserved-name check only stops it from looking like the system's own entries. The API trusts the header because only the holder of the service token can send it, and that is the dashboard's server, which takes the name from its own session, never from the browser. The token proves the caller; the dashboard vouches for the session. Whoever steals the token can therefore act under any name, which is the same power as stealing the dashboard's server itself. That is the accepted cost of this design; per-operator accounts would be the fix (next section).

**Only the last action is recorded.** `decided_by` is set once, because a ticket is decided once. `reprocessed_by`/`reprocessed_at` and `reply_retried_by`/`reply_retried_at` are overwritten by each new request, so they name the most recent operator, not a history. A full audit trail would need an append-only events table; it is out of scope here.

### Why the API has no user accounts

Operator sign-in, password handling, sessions and CSRF are web-application concerns, and Next.js on the dashboard side already has to deal with them. Adding users, passwords and roles to the API as well would mean two places that manage identity, a second session mechanism, and a user table to migrate and secure, for a portfolio-scale tool with a handful of operators. Keeping the API a service with one caller per role is smaller, and moving to per-user tokens later (for example short-lived JWTs minted by the dashboard and checked by the API) would change only `require_dashboard_token` and the actor header's source.

### Spend caps for the test form

The test form posts to its own signed route, `POST /webhooks/test-form`, which stores the ticket with `source = 'test_form'`. A public demo must not let visitors burn LLM money, so test-form agent runs are capped in the database:

- `TEST_FORM_MAX_PER_HOUR` (default 20) and `TEST_FORM_MAX_PER_DAY` (default 200), counted over rolling windows: the last hour and the last 24 hours. Rolling windows have no midnight reset at which a burst could spend two days' allowance in a few minutes.
- What counts is agent runs, not tickets: every run started for a test-form ticket gets a row in `test_form_runs` (migration 0007), one when the ticket is created and one for each reprocess. Otherwise "reprocess" on a failed test-form ticket would be an uncapped way to spend. Rows are counted by `started_at`, set by the database, never by `received_at`, which the caller chooses and could backdate. An index on `started_at` serves the count.
- At a cap the route answers `429 {"detail": "the test form's limit is reached; try again later"}` with `Retry-After` in seconds: when the oldest counted run leaves the window (the longer wait if both caps are reached). Nothing is created and no agent run starts.
- A cap of `0` turns the test form off: `503 {"detail": "the test form is turned off"}`, without `Retry-After`, because waiting does not help. The same applies to reprocessing a test-form ticket.
- The count, the check and the insert run in one transaction under a Postgres advisory lock, so concurrent submissions cannot overshoot a cap (a test fires eight at a cap of three and gets exactly three). A waiter holds one of the pool's 10 connections while it waits for the lock; the lock is held for one short count and insert, and the caps keep test-form traffic small, so that is acceptable, but a burst of test-form posts can briefly take connections from other requests.
- A repeated `message_id` still returns its existing ticket (200), even at a cap: it creates nothing and starts no new run.
- n8n emails neither count nor are capped, and neither does reprocessing an n8n ticket: they are real customers.

### Small additions for the dashboard

- `GET /tickets/summary`: tickets per status (every status, zeros included) and the replies that need a person (`replies_failed`, `replies_stuck`), for navigation badges. `/stats` has per-window numbers and LLM aggregates; badges need live counts and one cheap query.
- `GET /dashboard/config`: `auto_approve_threshold`, `llm_mock` and the two test-form caps. Never secrets, URLs or model names.
- `GET /tickets` accepts several `status` values (`status=received&status=processing`) and `order=newest|oldest`. A cursor for the oldest-first order is marked as such and refused for the other order (422), because it would skip or repeat tickets. List rows now include `reply_status` and `decision_action`.
- `POST /tickets/{id}/reprocess`: runs the agent again on a `failed` ticket from n8n or the test form, in the background like startup recovery, with the API's own model; 202 with the ticket, 409 for any other status or source, 404 for an unknown ticket. The ticket row is locked (`FOR UPDATE`) while its status is checked and `reprocessed_by` is set, and `process_ticket` claims the ticket atomically, so two clicks never run it twice (a test sends both and gets one run). A test-form ticket counts against the caps above (429, or 503 when the form is off). While the API is shutting down the endpoint answers `503 {"detail": "the API is shutting down; try again"}` before touching the ticket, so no `reprocessed_by` is recorded for a run that would never start. If the runner closes in the small gap after the ticket was marked, the ticket stays `received` and the next start's recovery runs it. A ticket that is already scheduled is not scheduled twice; the 202 stands because a run is on its way.
- The ticket detail has a computed `order_lookup`: `found`, `email_mismatch`, `not_found`, `found_by_email`, `none_for_email`, `not_looked_up`, or null before the agent ran. It is read from the lookup's tool call and the policy gate's reasons, so it needs no column.

## What the public demo (milestone 9) still needs

_Update, milestone 9: the spend cap, the API-side demo flag, the no-email rule and the daily reset are now built; see [ADR 0009](0009-public-demo-safeguards.md). The list below is kept as it was written. Per-visitor limits behind a proxy and private hosting for the API remain deployment requirements._

The test-form caps bound how many tickets visitors can create, not what they cost. Before the demo is public:

- **A global LLM spend cap**: a daily budget in dollars across every caller, checked against `llm_calls.cost_usd` before each real call, refusing (or falling back to mock mode) once spent, with a daily reset at a fixed UTC hour. Per-ticket costs vary with retries and fallbacks (ADR 0004), so a ticket count alone does not bound spend.
- A visible demo flag in the dashboard, so visitors know replies are never emailed (test-form replies never are; see ADR 0005).
- Per-visitor limits that hold on the public host. The dashboard now rate-limits its own sign-in, decisions and test form in Next.js (ADR 0008), per client address when `TRUSTED_PROXY_HOPS` names the proxies in front of it and as overall caps otherwise. The demo host must run a reverse proxy that appends the client address to `X-Forwarded-For` and set `TRUSTED_PROXY_HOPS` to match; the counters are in memory, so one dashboard instance only. The API's own caps stay global by design.
- Hosting with the API on a private network, reachable only from the dashboard's server and n8n.

## Consequences

- Each caller holds only its own credentials. The dashboard's server holds `DASHBOARD_API_TOKEN` and `TEST_FORM_SECRET`, never `WEBHOOK_SECRET` or `OUTBOX_SECRET`; n8n holds `WEBHOOK_SECRET` and `OUTBOX_SECRET`, never the dashboard's two. The API refuses (503) a dashboard token or test-form secret that equals any other credential.
- `/webhooks/email` is now n8n-only: a payload with `source: "test_form"` gets 422. Anything that used to post test-form emails there (the dashboard, the runbook's script) posts to `/webhooks/test-form` without a `source` field.
- Every dashboard request needs the token, including the test suite's: `tests/dashboard.py` provides a client that sends it, and the tests that call dashboard endpoints use it. The eval suite, the demo seed and the CLIs call the services in-process, not over HTTP, and need no token.
- Known limit: FastAPI reads a request's JSON body before it runs dependencies, so an unauthenticated caller can make the API read a large body on `POST /tickets/{id}/decision` before the 401. Only the signed endpoints have a body-size limit. Acceptable while the API is not exposed to the internet (above); a body-size limit in front of the API would close it.
- Rotating the token means setting the new value on the API and the dashboard's server and restarting both; there is no overlap period with two valid tokens.

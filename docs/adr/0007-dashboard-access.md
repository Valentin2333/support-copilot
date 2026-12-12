# ADR 0007: Dashboard access: a backend for frontend with a service token

- Status: accepted
- Date: 2026-12-12

## Context

Until now the dashboard endpoints (`/tickets`, `/stats`, `/reports/weekly`, `/policies`, `/mock-shopify`) had no authentication at all, and the runbook told operators to keep the API on localhost. Approving a ticket queues a real email, so milestone 8, which builds the dashboard, has to close that gap. It also adds a public-facing test form that creates tickets, and each ticket costs LLM calls.

The constraints: no new dependencies, no paid infrastructure, no user database to run, CI without network access or keys, and a decision record that names a real person rather than the placeholder `staff`.

## Decision

### The Next.js server is the only client (backend for frontend)

Browsers never call the API. The dashboard's Next.js server signs operators in, keeps their sessions and calls the API from the server side. The API therefore has three kinds of caller, each with its own credential:

| Caller | Credential | Endpoints |
|---|---|---|
| The dashboard's server | `Authorization: Bearer <DASHBOARD_API_TOKEN>` | `/tickets/**`, `/stats`, `/reports/weekly/**`, `/policies/**`, `/mock-shopify/**`, `/dashboard/**` |
| n8n, and the dashboard's server for the test form | HMAC with `WEBHOOK_SECRET` (ADR 0005) | `POST /webhooks/email` |
| n8n | HMAC with `OUTBOX_SECRET` (ADR 0005) | `POST /outbox/claim`, `POST /outbox/{ticket_id}/result` |
| anyone | none | `GET /health`, `GET /health/ready` |

The credentials do not stand in for each other: the token never opens a signed endpoint (the signature decides there, and a token alongside a valid signature is simply ignored), and a valid signature never opens a dashboard endpoint.

### The service token

`DASHBOARD_API_TOKEN`, a `SecretStr` of at least 32 characters. `app/auth/dashboard.py` provides `require_dashboard_token`, which every dashboard router declares as a router dependency, so a route added to one of those routers is protected without anyone remembering it.

- **Fail closed.** If the token is unset, shorter than 32 characters, or equal to `WEBHOOK_SECRET` or `OUTBOX_SECRET`, every dashboard endpoint answers `503 {"detail": "dashboard access is not configured"}`, and the API logs a warning at startup. Refusing a token that reuses a signing secret keeps the roles apart: n8n holds both signing secrets and must not be able to read the dashboard.
- **401 for everything else.** A missing header, another scheme (`Basic`), or a wrong token all get `401 {"detail": "invalid or missing dashboard token"}` with `WWW-Authenticate: Bearer`. The body never says which check failed.
- **Constant time.** Both the expected and the presented token are hashed with SHA-256 and the digests compared with `hmac.compare_digest`, so neither the matching prefix nor the token's length shows in the response time.
- **Rejection logging** reuses ADR 0005's `RejectionLog`: at most one warning a minute, with the route template (`/tickets/{ticket_id}`) and a count of the rejections it did not log. Never the path, the header or anything else the caller sent.
- **Order of checks:** token configured (503), token right (401), then the request's own validation (422) and the database (503). The token is checked before the actor header and before path, query and body validation, so an unauthenticated caller learns nothing about the parameters.
- **OpenAPI.** The scheme is declared with FastAPI's `HTTPBearer` (as `DashboardToken`), so `/docs` shows it and has an "Authorize" button. With `APP_ENV=production`, `/docs`, `/redoc` and `/openapi.json` are not served at all: in production only the dashboard's server and n8n reach the API, and both are built against the documented contract, not the live schema.

A test builds its route list from the app's own route table and checks every route: it must be public by name, signed (under `/webhooks` or `/outbox`), or depend on `require_dashboard_token`. The same lists drive parametrized tests of the 401 and 503 paths, of HMAC headers against dashboard routes and of the token against signed routes, so a new route cannot be forgotten.

### Who decided: the actor header

The three endpoints that change a ticket on a person's behalf require `X-Copilot-Actor`, the signed-in operator's display name from the dashboard's session:

- `POST /tickets/{id}/decision`, stored as `decided_by`;
- `POST /tickets/{id}/reprocess`, stored as `reprocessed_by` (with `reprocessed_at`);
- `POST /tickets/{id}/reply/retry`, stored as `reply_retried_by` (with `reply_retried_at`).

The value is percent-decoded as UTF-8 (the dashboard sends `encodeURIComponent(name)`, because HTTP header values cannot carry UTF-8 reliably), stripped of surrounding spaces, and must then be 1 to 80 printable characters: no control characters, line breaks, tabs or invisible formatting characters such as bidirectional overrides and zero-width spaces, so a name can neither forge log lines nor display as something else. `policy_gate`, which the API itself writes for automatic approvals, is reserved in any letter case. A missing or unusable header is a 422 in FastAPI's usual format, without echoing the value.

`decided_by` keeps its meaning: `policy_gate` with `decision_action = 'auto'` for the policy gate, a person's name otherwise. Tickets decided before this milestone keep the placeholder `staff`. In code, `decide_ticket` no longer has a default decider; every caller names one.

**Why the header is trusted.** The API cannot verify a name; it trusts the header because only the holder of the service token can send it, and that is the dashboard's server, which takes the name from its own session, never from the browser. The token proves the caller; the dashboard vouches for the person. Whoever steals the token can therefore act under any name, which is the same power as stealing the dashboard's server itself. That is the accepted cost of this design.

### Why the API has no user accounts

Operator sign-in, password handling, sessions and CSRF are web-application concerns, and Next.js on the dashboard side already has to deal with them. Adding users, passwords and roles to the API as well would mean two places that manage identity, a second session mechanism, and a user table to migrate and secure, for a portfolio-scale tool with a handful of operators. Keeping the API a service with one caller per role is smaller, and moving to per-user tokens later (for example short-lived JWTs minted by the dashboard and checked by the API) would change only `require_dashboard_token` and the actor header's source.

### Spend caps for the test form

The test form posts to the same signed webhook as n8n, with `source: "test_form"`. A public demo must not let visitors burn LLM money, so test-form emails are capped in the database:

- `TEST_FORM_MAX_PER_HOUR` (default 20) and `TEST_FORM_MAX_PER_DAY` (default 200), counted over rolling windows: the last hour and the last 24 hours. Rolling windows have no midnight reset at which a burst could spend two days' allowance in a few minutes. `0` turns the test form off.
- Counted by `created_at`, the time the database stored the ticket, never by `received_at`, which the caller chooses and could backdate. A partial index (`tickets_test_form_created_idx`, migration 0007) serves the count.
- At a cap the webhook answers `429 {"detail": "the test form's limit is reached; try again later"}` with `Retry-After` in seconds: when the oldest counted ticket leaves the window (the longer wait if both caps are reached). Nothing is created and no agent run starts.
- The count, the check and the insert run in one transaction under a Postgres advisory lock, so concurrent submissions cannot overshoot a cap (a test fires eight at a cap of three and gets exactly three).
- A repeated `message_id` still returns its existing ticket (200), even at a cap: it creates nothing and starts no new run.
- n8n emails neither count nor are capped: they are real customers.

### Small additions for the dashboard

- `GET /tickets/summary`: tickets per status (every status, zeros included) and the replies that need a person (`replies_failed`, `replies_stuck`), for navigation badges. `/stats` has per-window numbers and LLM aggregates; badges need live counts and one cheap query.
- `GET /dashboard/config`: `auto_approve_threshold`, `llm_mock` and the two test-form caps. Never secrets, URLs or model names.
- `GET /tickets` accepts several `status` values (`status=received&status=processing`) and `order=newest|oldest`. A cursor for the oldest-first order is marked as such and refused for the other order (422), because it would skip or repeat tickets. List rows now include `reply_status` and `decision_action`.
- `POST /tickets/{id}/reprocess`: runs the agent again on a `failed` ticket from n8n or the test form, in the background like startup recovery, with the API's own model; 409 for any other status or source, 404 for an unknown ticket. The check and the `reprocessed_by` update are one statement, and `process_ticket` claims the ticket atomically, so two clicks never run it twice.
- The ticket detail has a computed `order_lookup`: `found`, `email_mismatch`, `not_found`, `found_by_email`, `none_for_email`, `not_looked_up`, or null before the agent ran. It is read from the lookup's tool call and the policy gate's reasons, so it needs no column.

## What the public demo (milestone 9) still needs

The test-form caps bound how many tickets visitors can create, not what they cost. Before the demo is public:

- **A global LLM spend cap**: a daily budget in dollars across every caller, checked against `llm_calls.cost_usd` before each real call, refusing (or falling back to mock mode) once spent, with a daily reset at a fixed UTC hour. Per-ticket costs vary with retries and fallbacks (ADR 0004), so a ticket count alone does not bound spend.
- A visible demo flag in the dashboard, so visitors know replies are never emailed (test-form replies never are; see ADR 0005).
- Rate limiting of the dashboard's own sign-in and form endpoints in Next.js, per visitor; the API's caps are global by design and one visitor can still use them all.
- Hosting with the API on a private network, reachable only from the dashboard's server and n8n.

## Consequences

- The dashboard's server holds two secrets: `DASHBOARD_API_TOKEN` and `WEBHOOK_SECRET`. It never holds `OUTBOX_SECRET`.
- Every dashboard request needs the token, including the test suite's: `tests/dashboard.py` provides a client that sends it, and the tests that call dashboard endpoints use it. The eval suite, the demo seed and the CLIs call the services in-process, not over HTTP, and need no token.
- Known limit: FastAPI reads a request's JSON body before it runs dependencies, so an unauthenticated caller can make the API read a large body on `POST /tickets/{id}/decision` before the 401. Only the signed endpoints have a body-size limit. Acceptable while the API is not exposed to the internet (above); a body-size limit in front of the API would close it.
- Rotating the token means setting the new value on the API and the dashboard's server and restarting both; there is no overlap period with two valid tokens.

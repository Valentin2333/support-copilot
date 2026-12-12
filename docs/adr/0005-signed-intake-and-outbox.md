# ADR 0005: Signed intake and the reply outbox

- Status: accepted
- Date: 2026-12-11

## Context

Until now tickets could only be created by the demo seed, and approved replies went nowhere. Milestone 6 connects the agent to real email. n8n reads the mailbox and sends mail; the API stores tickets, runs the agent and decides what may be sent. The two talk over HTTP on a network we do not fully control, so every request has to prove it comes from our n8n. The inbound email itself is untrusted: anyone can write to the store, and any header in the message can be forged by the sender.

The constraints: no new dependencies, no paid infrastructure, CI without network access or keys, and money-related decisions still behind a person (ADR 0003).

## Decision

### Request signing

Every request to `POST /webhooks/email`, `POST /outbox/claim` and `POST /outbox/{ticket_id}/result` is signed with HMAC-SHA256:

```
X-Copilot-Timestamp: 1765450800            (unix seconds, integer)
X-Copilot-Signature: v1=<64 lowercase hex characters>

signed bytes = "v1:" + timestamp + ":" + METHOD + ":" + path + ":" + raw body
```

`METHOD` is upper case. `path` is the URL path without the query string, exactly as the API sees it (`/webhooks/email`, `/outbox/8c0f.../result`). The body is the raw bytes sent, so the sender must sign exactly what it sends (no re-serialising in between).

**Two secrets, one per caller role.** `WEBHOOK_SECRET` signs `POST /webhooks/email` only. `OUTBOX_SECRET` signs `POST /outbox/claim` and `POST /outbox/{ticket_id}/result`. n8n holds both. The dashboard's server (milestone 8) will hold only `WEBHOOK_SECRET`: it can create tickets through the test form, but it cannot read the outbox (customer addresses and replies) or mark replies as sent. A leaked webhook secret therefore lets someone create tickets, not read or suppress outgoing mail. A request signed with the wrong one of the two secrets gets the same 401 as any other bad signature. (Changed by [ADR 0007](0007-dashboard-access.md): the test form got its own route, `POST /webhooks/test-form`, and its own `TEST_FORM_SECRET`, so the dashboard's server holds no n8n secret and `WEBHOOK_SECRET` is n8n's alone.)

Why this shape:

- **The timestamp is signed** so a captured request cannot be replayed with a fresh timestamp, and it bounds how long a capture is useful (`WEBHOOK_TOLERANCE_S`, default 300 s, either direction; the clocks of n8n and the API must agree within that).
- **The method and path are signed** so a request captured for one endpoint cannot be replayed against another. Without them, a signed claim body could, for instance, be sent to a result endpoint.
- **A version prefix (`v1`)** in both the signed string and the header lets the scheme change later without ambiguity.
- **Constant-time comparison** (`hmac.compare_digest`): how many leading characters of a guess were right never shows in the response time.
- **One generic 401** (`invalid signature`) for every failure: missing or malformed headers, wrong signature, stale or future timestamp. The response does not say which check failed. The log gets one warning per minute at most, with the route template (`/outbox/{ticket_id}/result`) and a count of the rejections it did not log, never the path or anything else the caller sent, so bad requests can neither flood the log nor forge lines in it.
- **Fail closed.** If a secret is unset or shorter than 32 characters, its endpoints answer 503 (`webhook signing is not configured` or `outbox signing is not configured`), and the API logs a warning at startup for each missing secret. There is no "unsigned mode", not even for development: the test suite signs its requests like n8n does.

Order of checks, implemented as a FastAPI dependency each signed route declares (`app/intake/signing.py`): secret configured (else 503), body no larger than `WEBHOOK_MAX_BODY_BYTES` (default 256 KiB, for all signed endpoints; else 413, checked against `Content-Length` and again while streaming), signature and timestamp (else 401), and only then JSON parsing with Pydantic models that forbid unknown fields (else 422, without echoing the submitted values). The body is never parsed before the signature is verified; that is why the routes do not declare a body parameter (FastAPI would parse it first) and the OpenAPI document describes the body through `openapi_extra` instead.

A shared secret was chosen over mTLS or per-request tokens because n8n can compute an HMAC in a Code node or Crypto node with no extra infrastructure, and because the dashboard's test form (milestone 8) can sign server-side with the webhook secret.

### Replay protection

Two layers:

1. **The timestamp window.** A captured request is rejected after 5 minutes.
2. **Idempotency keys on every mutating endpoint**, so a replay inside the window changes nothing:
   - intake: `message_id` (the email's Message-ID, unique in `tickets`). A repeat returns the existing ticket with 200 and `created: false`.
   - claim: `claim_id`. A repeat returns the replies of that claim still waiting for a result, and never claims more.
   - result: the `(ticket, claim_id)` pair. Repeating the same result is a no-op 200; a different result for the same claim, or any result for another claim, is a 409.

We do not keep a nonce store. Within the window, a replay is either a no-op (idempotency) or a 409.

### Intake payload

`POST /webhooks/email` takes `message_id`, `from_email`, `from_name`, `subject`, `text`, `received_at` and `source` (`n8n` or `test_form`; since [ADR 0007](0007-dashboard-access.md) only `n8n` is accepted here, and `POST /webhooks/test-form` takes the same fields without `source`). Everything in it ends up in the database, and some of it in the headers of the outgoing reply, so the checks reject (422) rather than repair:

- `message_id`: angle brackets and surrounding whitespace are stripped, then only RFC 5322 msg-id characters are allowed (printable ASCII, no spaces, no `<` or `>`), 1 to 255 of them. It goes back out as `in_reply_to`, so a CR/LF in it would otherwise become header injection in n8n's outgoing mail.
- `from_email`: a single plain address. No commas, semicolons, angle brackets, parentheses, square brackets, quotes, backslashes, control characters or bidirectional overrides (U+202A to U+202E, U+2066 to U+2069), so it cannot name extra recipients in a mail header or display as a different address.
- `from_name`, `subject`, `text`: no control characters except tab, newline and carriage return. PostgreSQL cannot store a NUL byte; such an email used to fail as a database error (503), which n8n would retry forever. If the database still refuses some data, the API answers 422 (`the email cannot be stored`), never a retryable 503.

The outbox also cleans what it hands out: the reply subject has every control character (C0, DEL, C1) replaced and is collapsed onto one line, and a sender's error message is cleaned the same way before it is stored.

### Background processing and recovery

The webhook stores the ticket with `service.create_ticket` and answers 202 at once; the agent runs in the background, so n8n never waits on the LLM (which can take a minute and a half with retries, ADR 0004).

Background runs are owned by `IntakeRunner` (`app/intake/runner.py`), kept on `app.state.intake`:

- A semaphore bounds the number of concurrent runs (`INTAKE_MAX_CONCURRENCY`, default 2), so a burst of emails cannot exhaust the connection pool or the model's rate limit.
- A ticket already queued or running is not scheduled twice. `process_ticket` claims the ticket atomically anyway (`received`/`failed` to `processing` in one statement), so even two processes can never both run it.
- Failures are logged with the ticket id and the exception class only, never ticket text.
- **Shutdown.** The runner stops taking work, and runs still waiting for a slot do not start. Running tasks get 5 seconds, then they are cancelled. `process_ticket` is cancellation-safe after its claim: a result or failure that is being saved is saved anyway (the write is shielded from the cancellation), and otherwise the ticket goes back from `processing` to `received`.
- **Recovery is limited to webhook tickets** (source `n8n` or `test_form`). Demo and eval tickets are processed by whoever created them, and the test suite leaves eval tickets in `received` on purpose; recovery must never pick those up.
  - On startup the runner schedules every webhook ticket left in `received`. If the database is not reachable within 30 s at startup, it logs a warning.
  - `python -m app.tickets.process_pending` does the same work once, by hand. With `--include-failed` it also retries webhook tickets whose run failed, for example after a model provider outage. It refuses a real model without `--allow-real-llm`.
  - A duplicate webhook for a ticket still in `received` schedules it again, because that means its run was lost.

Limit: a ticket can still stay in `processing` if the process dies without running its shutdown (SIGKILL, an out-of-memory kill, power loss), or if the database is unreachable at the moment a cancelled run tries to put its ticket back. Neither recovery path touches `processing` tickets, because another process might really be running them; the runbook describes the manual reset. A lease column with a heartbeat would solve it, but is not worth the complexity at this volume.

### The outbox: n8n sends, the API decides

Migration `0005_reply_outbox.sql` adds delivery columns to `tickets`: `reply_status` (`none`, `pending`, `sending`, `sent`, `failed`), `reply_claim_id`, `reply_claimed_at`, `reply_sent_at`, `reply_error`.

- **Becoming pending.** A reply becomes `pending` in the same `UPDATE` that records the approval: `outcome_columns` (auto-approval by the policy gate) and `decision_columns` (a person approves or edits) both set `reply_status` through one function, `reply_status_for`. No trigger: whoever reads the service code sees where a reply gets queued. Rejected tickets never get a reply to send.
- **Only email tickets are ever sent.** `reply_status_for` queues a reply only for tickets whose `source` is `n8n`. Test-form tickets (`test_form`) are processed like email, but their reply is shown in the dashboard only and stays `none`: whoever fills in the test form can type any address, and the form must not become a way to make the store email it. Demo and eval tickets use made-up addresses and stay `none` too. A check constraint enforces the same rule in the database, together with "only an approved ticket with a `final_reply` can be anything but `none`".
- **Backfill to `none`.** Existing rows, including already approved and auto-approved demo tickets, get `none`, so nothing from before the outbox existed is ever emailed.
- **Claim** (`POST /outbox/claim`, `{claim_id, limit 1..20}`, default 10): in one transaction, `FOR UPDATE SKIP LOCKED` picks up to `limit` pending replies, oldest decision first, and moves them to `sending` with the claim id. Concurrent claims never wait for each other and never get the same reply. Each item is `{ticket_id, to, subject, text, in_reply_to}`: `to` is the ticket's `customer_email` (the From address), `subject` is `Re: ` plus the original subject on one line (an existing `Re:` is not doubled), `text` is `final_reply`, `in_reply_to` is the stored Message-ID for threading (without angle brackets; n8n adds them). A transaction-scoped advisory lock on the claim id makes two simultaneous copies of the same claim behave like one.
- **Result** (`POST /outbox/{ticket_id}/result`, `{claim_id, sent, error}`): only for a reply in `sending` under that claim id; it becomes `sent` (with `reply_sent_at`) or `failed` (with `reply_error`, collapsed to one line and truncated to 300 characters).

### At most once

A reply in `sending` is never handed out again automatically. If n8n sent the email and then crashed before reporting, a timeout-based reclaim would email the customer a second time; for a support reply (and especially one about money) a duplicate is worse than a delay that a person can see. Instead:

- The ticket detail shows `reply_status`, `reply_claimed_at`, `reply_sent_at` and `reply_error`, and `/stats` counts tickets by `reply_status`.
- `POST /tickets/{id}/reply/retry` (a dashboard action; unsigned like the other dashboard endpoints until auth arrives in milestone 8) moves a `failed` reply, or one in `sending` whose claim is at least 15 minutes old, back to `pending` and drops the old claim id, so a late result from the old claim gets a 409. Retrying a stuck reply can deliver it twice; the person pressing the button decides.

### Replies go to the From address, never Reply-To

The webhook payload has no `reply_to` field, and the models forbid unknown fields, so a `reply_to` (or `Reply-To`) field is a 422, not silently ignored. Reply-To is set by whoever wrote the email: honouring it would let a message claim to be from a customer while directing the answer, with that customer's order details, to someone else. Text in the body asking for the reply to go elsewhere changes nothing either: the outbox takes the address from the ticket row, never from the email's content.

The address used is the **header From** (what n8n parses out of the message), not the envelope sender the mail server saw during delivery. The two only have to agree when the sending domain publishes a DMARC policy that the receiving provider enforces. So From is not proof of identity, and it does not need to be for this design to hold:

- A sender who forges someone else's From address gets nothing back: the reply goes to the forged address, the real owner of that mailbox (backscatter to a third party), not to the attacker.
- The reply contains only what the agent may tell the owner of that address: order details are withheld when the order's email does not match the sender, and such mismatches are held for a person (ADR 0003).
- Every refund or discount still needs a person in the dashboard, whoever the email claims to be from.

### Exposure until milestone 8

Until milestone 8 adds authentication, **the API must not be reachable from outside localhost or the docker network.** The dashboard endpoints are unauthenticated, and they now have real effects: approving or editing a decision queues a real email to a customer, and the retry endpoint can make a reply be sent again. docker-compose publishes the API on `127.0.0.1` only; keep it that way, and do not put the API behind a public tunnel or reverse proxy before then.

### Out of scope

- **Verifying the From address** (SPF, DKIM, DMARC) is the mail provider's job, not this API's. A future improvement: have n8n pass the receiving server's `Authentication-Results` header along with the email, store the verdict on the ticket, and hold tickets whose From failed DMARC for a person.
- Authentication of the dashboard endpoints, including the retry endpoint (milestone 8).
- Attachments, HTML bodies and inline images: n8n sends plain text only.
- Secret rotation with two valid secrets at once. Rotating means updating n8n and the API together.

## Consequences

- n8n needs both secrets and must sign the exact bytes it sends; the runbook (`docs/runbooks/intake.md`) shows how to sign a request by hand, and the automation engineer builds the workflow against the contract above.
- The webhook returns before the agent runs, so n8n learns about processing failures only through the dashboard (the ticket is `failed` with a short error), not from the HTTP status. Failed webhook tickets are retried by a person with `process_pending --include-failed`, not automatically.
- The test form shows replies in the dashboard but never sends them.
- Delivery problems surface as `failed` or long-running `sending` replies that a person retries. Nothing is emailed twice without a person deciding so.
- Integration tests that need an empty outbox (a claim takes any pending reply) run in a scratch database created and dropped by the test (`tests/conftest.py`), so they never claim, or leave behind, replies in a developer's database.

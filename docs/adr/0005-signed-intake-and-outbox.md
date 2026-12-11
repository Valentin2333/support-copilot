# ADR 0005: Signed intake and the reply outbox

- Status: accepted
- Date: 2026-12-11

## Context

Until now tickets could only be created by the demo seed, and approved replies went nowhere. Milestone 6 connects the agent to real email. n8n reads the mailbox and sends mail; the API stores tickets, runs the agent and decides what may be sent. The two talk over HTTP on a network we do not fully control, so every request has to prove it comes from our n8n. The inbound email itself is untrusted: anyone can write to the store, and any header in the message can be forged by the sender.

The constraints: no new dependencies, no paid infrastructure, CI without network access or keys, and money-related decisions still behind a person (ADR 0003).

## Decision

### Request signing

Every request to `POST /webhooks/email`, `POST /outbox/claim` and `POST /outbox/{ticket_id}/result` is signed with HMAC-SHA256 and a shared secret, `WEBHOOK_SECRET`:

```
X-Copilot-Timestamp: 1765450800            (unix seconds, integer)
X-Copilot-Signature: v1=<64 lowercase hex characters>

signed bytes = "v1:" + timestamp + ":" + METHOD + ":" + path + ":" + raw body
```

`METHOD` is upper case. `path` is the URL path without the query string, exactly as the API sees it (`/webhooks/email`, `/outbox/8c0f.../result`). The body is the raw bytes sent, so the sender must sign exactly what it sends (no re-serialising in between).

Why this shape:

- **The timestamp is signed** so a captured request cannot be replayed with a fresh timestamp, and it bounds how long a capture is useful (`WEBHOOK_TOLERANCE_S`, default 300 s, either direction; the clocks of n8n and the API must agree within that).
- **The method and path are signed** so a request captured for one endpoint cannot be replayed against another. Without them, a signed claim body could, for instance, be sent to a result endpoint.
- **A version prefix (`v1`)** in both the signed string and the header lets the scheme change later without ambiguity.
- **Constant-time comparison** (`hmac.compare_digest`): how many leading characters of a guess were right never shows in the response time.
- **One generic 401** (`invalid signature`) for every failure: missing or malformed headers, wrong signature, stale or future timestamp. The response does not say which check failed.
- **Fail closed.** If `WEBHOOK_SECRET` is unset or shorter than 32 characters, every signed endpoint answers 503 `webhook signing is not configured`, and the API logs a warning once at startup. There is no "unsigned mode", not even for development: the test suite signs its requests like n8n does.

Order of checks, implemented as a FastAPI dependency each signed route declares (`app/intake/signing.py`): secret configured (else 503), body no larger than `WEBHOOK_MAX_BODY_BYTES` (default 256 KiB, else 413, checked against `Content-Length` and again while streaming), signature and timestamp (else 401), and only then JSON parsing with Pydantic models that forbid unknown fields (else 422, without echoing the submitted values). The body is never parsed before the signature is verified; that is why the routes do not declare a body parameter (FastAPI would parse it first) and the OpenAPI document describes the body through `openapi_extra` instead.

A shared secret was chosen over mTLS or per-request tokens because n8n can compute an HMAC in a Code node or Crypto node with no extra infrastructure, and because the dashboard's test form (milestone 8) can sign server-side with the same secret.

### Replay protection

Two layers:

1. **The timestamp window.** A captured request is rejected after 5 minutes.
2. **Idempotency keys on every mutating endpoint**, so a replay inside the window changes nothing:
   - intake: `message_id` (the email's Message-ID, unique in `tickets`). A repeat returns the existing ticket with 200 and `created: false`.
   - claim: `claim_id`. A repeat returns the replies of that claim still waiting for a result, and never claims more.
   - result: the `(ticket, claim_id)` pair. Repeating the same result is a no-op 200; a different result for the same claim, or any result for another claim, is a 409.

We do not keep a nonce store. Within the window, a replay is either a no-op (idempotency) or a 409.

### Intake and background processing

`POST /webhooks/email` takes `message_id` (angle brackets and whitespace stripped), `from_email`, `from_name`, `subject`, `text`, `received_at` and `source` (`n8n` or `test_form`). It stores the ticket with `service.create_ticket` and answers 202 at once; the agent runs in the background, so n8n never waits on the LLM (which can take a minute and a half with retries, ADR 0004).

Background runs are owned by `IntakeRunner` (`app/intake/runner.py`), kept on `app.state.intake`:

- A semaphore bounds the number of concurrent runs (`INTAKE_MAX_CONCURRENCY`, default 2), so a burst of emails cannot exhaust the connection pool or the model's rate limit.
- A ticket already queued or running is not scheduled twice. `process_ticket` claims the ticket atomically anyway (`received`/`failed` to `processing` in one statement), so even two processes can never both run it.
- Failures are logged with the ticket id and the exception class only, never ticket text.
- On shutdown the runner stops taking work, gives running tasks 5 seconds, then cancels them. A cancelled run puts its ticket back from `processing` to `received` (in `process_ticket`, shielded from the cancellation).
- **Recovery.** On startup the runner schedules every ticket left in `received` (an API that crashed, was restarted, or cancelled runs at shutdown). If the database is not reachable within 30 s at startup, it logs a warning; `python -m app.tickets.process_pending` does the same work once, by hand. A duplicate webhook for a ticket still in `received` also schedules it again, because that means its run was lost.

Limit: a process that is killed hard (SIGKILL, power loss) during a run leaves the ticket in `processing`, which neither recovery path touches, because another process might really be running it. The runbook describes the manual reset. A lease column with a heartbeat would solve it, but is not worth the complexity at this volume.

### The outbox: n8n sends, the API decides

Migration `0005_reply_outbox.sql` adds delivery columns to `tickets`: `reply_status` (`none`, `pending`, `sending`, `sent`, `failed`), `reply_claim_id`, `reply_claimed_at`, `reply_sent_at`, `reply_error`.

- **Becoming pending.** A reply becomes `pending` in the same `UPDATE` that records the approval: `outcome_columns` (auto-approval by the policy gate) and `decision_columns` (a person approves or edits) both set `reply_status` through one function, `reply_status_for`. No trigger: whoever reads the service code sees where a reply gets queued. Rejected tickets never get a reply to send.
- **Only webhook tickets are ever sent.** `reply_status_for` queues a reply only for tickets whose `source` is `n8n` or `test_form`. Demo and eval tickets use made-up addresses and stay `none`. A check constraint enforces the same rule in the database, together with "only an approved ticket with a `final_reply` can be anything but `none`".
- **Backfill to `none`.** Existing rows, including already approved and auto-approved demo tickets, get `none`, so nothing from before the outbox existed is ever emailed.
- **Claim** (`POST /outbox/claim`, `{claim_id, limit 1..20}`): in one transaction, `FOR UPDATE SKIP LOCKED` picks up to `limit` pending replies, oldest decision first, and moves them to `sending` with the claim id. Concurrent claims never wait for each other and never get the same reply. Each item is `{ticket_id, to, subject, text, in_reply_to}`: `to` is the ticket's `customer_email` (the From address), `subject` is `Re: ` plus the original subject on one line (an existing `Re:` is not doubled; CR/LF are collapsed so nothing can reach a mail header), `text` is `final_reply`, `in_reply_to` is the stored Message-ID for threading. A transaction-scoped advisory lock on the claim id makes two simultaneous copies of the same claim behave like one.
- **Result** (`POST /outbox/{ticket_id}/result`, `{claim_id, sent, error}`): only for a reply in `sending` under that claim id; it becomes `sent` (with `reply_sent_at`) or `failed` (with `reply_error`, collapsed to one line and truncated to 300 characters).

### At most once

A reply in `sending` is never handed out again automatically. If n8n sent the email and then crashed before reporting, a timeout-based reclaim would email the customer a second time; for a support reply (and especially one about money) a duplicate is worse than a delay that a person can see. Instead:

- The ticket detail shows `reply_status`, `reply_claimed_at`, `reply_sent_at` and `reply_error`, and `/stats` counts tickets by `reply_status`.
- `POST /tickets/{id}/reply/retry` (a dashboard action; unsigned like the other dashboard endpoints until auth arrives in milestone 8) moves a `failed` reply, or one in `sending` whose claim is at least 15 minutes old, back to `pending` and drops the old claim id, so a late result from the old claim gets a 409. Retrying a stuck reply can deliver it twice; the person pressing the button decides.

### Replies go to the From address, never Reply-To

The webhook payload has no `reply_to` field, and the models forbid unknown fields, so a `reply_to` (or `Reply-To`) field is a 422, not silently ignored. Reply-To is set by whoever wrote the email: honouring it would let a message claim to be from a customer while directing the answer, with that customer's order details, to someone else. The From address is at least the address the mail provider accepted the message from, and the agent already compares the sender with the order's email and holds mismatches for a person (ADR 0003). Text in the body asking for the reply to go elsewhere changes nothing either: the outbox takes the address from the ticket row, never from the email's content. `from_email` must be a single plain address (no commas, semicolons, angle brackets, quotes or control characters), so it cannot name extra recipients once it reaches a mail header.

### Out of scope

- **Verifying the From address** (SPF, DKIM, DMARC) is the mail provider's job, not this API's. A spoofed From that the provider lets through would get the reply. What protects the store is that the reply only contains what the agent may say to the owner of that address (the order lookup checks the email, ADR 0003), and that every refund or discount still needs a person in the dashboard, whoever the email claims to be from.
- Authentication of the dashboard endpoints, including the retry endpoint (milestone 8).
- Attachments, HTML bodies and inline images: n8n sends plain text only.
- Secret rotation with two valid secrets at once. Rotating means updating n8n and the API together.

## Consequences

- n8n needs the secret and must sign the exact bytes it sends; the runbook (`docs/runbooks/intake.md`) shows how to sign a request by hand, and the automation engineer builds the workflow against the contract above.
- The webhook returns before the agent runs, so n8n learns about processing failures only through the dashboard (the ticket is `failed` with a short error), not from the HTTP status.
- Delivery problems surface as `failed` or long-running `sending` replies that a person retries. Nothing is emailed twice without a person deciding so.
- Integration tests that need an empty outbox (a claim takes any pending reply) run in a scratch database created and dropped by the test (`tests/conftest.py`), so they never claim, or leave behind, replies in a developer's database.

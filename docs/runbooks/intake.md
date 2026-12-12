# Runbook: email intake and reply sending

How customer emails get in, how approved replies get out, and what to do when something is stuck. Background and reasoning: [ADR 0005](../adr/0005-signed-intake-and-outbox.md).

```
n8n --signed (WEBHOOK_SECRET)--> POST /webhooks/email --> ticket 'received' --> agent (background)
dashboard server --signed (TEST_FORM_SECRET)--> POST /webhooks/test-form --^       (capped)
                                                              --> auto_approved / awaiting_approval
person approves in the dashboard ------------------------------> approved
approved or auto_approved, source 'n8n' only --> reply_status 'pending'
n8n --signed (OUTBOX_SECRET)--> POST /outbox/claim --> 'sending' --> n8n sends the email
n8n --signed (OUTBOX_SECRET)--> POST /outbox/{ticket_id}/result --> 'sent' or 'failed'
```

The dashboard endpoints (`/tickets`, `/stats`, `/reports/weekly`, `/policies`, `/mock-shopify`, `/dashboard`) need the dashboard's service token, and the endpoints that change a ticket also name the operator ([ADR 0007](../adr/0007-dashboard-access.md)). Keep the API itself off the public internet all the same: only the dashboard's server and n8n need to reach it. The interactive API docs (`/docs`, `/redoc`, `/openapi.json`) are served unless `APP_ENV=production`; they show the API's shape, never its data.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `WEBHOOK_SECRET` | unset | Signs `POST /webhooks/email`. Held by n8n only. At least 32 characters; unset or shorter means the webhook answers 503. |
| `OUTBOX_SECRET` | unset | Signs `POST /outbox/claim` and `POST /outbox/{ticket_id}/result`. Held by n8n only. Same rules; must differ from `WEBHOOK_SECRET`. |
| `TEST_FORM_SECRET` | unset | Signs `POST /webhooks/test-form`. Held by the dashboard's server only. At least 32 characters and different from `WEBHOOK_SECRET`, `OUTBOX_SECRET` and `DASHBOARD_API_TOKEN`; otherwise the test-form route answers 503. |
| `WEBHOOK_TOLERANCE_S` | 300 | How far (seconds, either direction) a signed request's timestamp may be from the API's clock. |
| `WEBHOOK_MAX_BODY_BYTES` | 262144 | Larger bodies on any signed endpoint get 413 before anything else is checked. |
| `INTAKE_MAX_CONCURRENCY` | 2 | Tickets the API processes with the agent at the same time. |
| `DASHBOARD_API_TOKEN` | unset | Bearer token of the dashboard's server, for the dashboard endpoints. At least 32 characters and different from every signing secret; otherwise those endpoints answer 503. |
| `TEST_FORM_MAX_PER_HOUR` | 20 | Agent runs for test-form tickets in any rolling hour: each new test-form ticket and each reprocess of one counts. More get 429 with `Retry-After`. 0 turns the test form off (503, also for reprocessing a test-form ticket). n8n is never capped. |
| `TEST_FORM_MAX_PER_DAY` | 200 | The same over any rolling 24 hours. |

Generate each secret with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

## Sign a request by hand

The signature is HMAC-SHA256, with the endpoint's secret, over `v1:{timestamp}:{METHOD}:{path}:` followed by the exact body bytes. Sign the bytes you send: if a tool re-serialises the JSON after signing (spacing, key order), the signature no longer matches.

```python
# sign_request.py - run from api/ with: uv run python sign_request.py
import hashlib, hmac, json, os, time

import httpx2 as httpx  # the HTTP client already installed with the API's dev dependencies

API = "http://127.0.0.1:8000"


SECRET_FOR = {"/webhooks/email": "WEBHOOK_SECRET", "/webhooks/test-form": "TEST_FORM_SECRET"}


def signed_post(path: str, payload: dict) -> httpx.Response:
    variable = "OUTBOX_SECRET" if path.startswith("/outbox") else SECRET_FOR[path]
    secret = os.environ[variable].encode()
    body = json.dumps(payload).encode()
    timestamp = str(int(time.time()))
    message = f"v1:{timestamp}:POST:{path}:".encode() + body
    signature = hmac.new(secret, message, hashlib.sha256).hexdigest()
    headers = {
        "Content-Type": "application/json",
        "X-Copilot-Timestamp": timestamp,
        "X-Copilot-Signature": f"v1={signature}",
    }
    return httpx.post(API + path, content=body, headers=headers)


# The test form: no "source" field, the route sets source 'test_form' itself.
response = signed_post("/webhooks/test-form", {
    "message_id": "<manual-test-1@mail.example.com>",
    "from_email": "emma.janssens@example.com",
    "from_name": "Emma Janssens",
    "subject": "Where is my order #1042?",
    "text": "Hi, when will order #1042 arrive?",
})
print(response.status_code, response.json())
```

Expected: `202 {"ticket_id": "...", "created": true, "status": "received"}`, and a second run of the same script gives `200` with `"created": false`. A test-form reply is only shown in the dashboard, and the run counts against the test-form caps.

To re-send an email as n8n would (see [An email n8n could not deliver](#an-email-n8n-could-not-deliver)), post the same payload plus `"source": "n8n"` to `/webhooks/email` instead; that route accepts no other source, and the test-form secret does not open it. An approved reply to an `n8n` ticket is queued and n8n will email the `from_email` address, so only use addresses you are happy to reply to.

Responses to expect from every signed endpoint:

| Status | Meaning |
|---|---|
| 401 `invalid signature` | Missing or malformed headers, the wrong secret (each route has its own: the webhook, test-form and outbox secrets never open each other's routes), a body or path that differs from what was signed, or a timestamp more than `WEBHOOK_TOLERANCE_S` away. Check the clocks first, then that the exact bytes were signed with the right secret. |
| 413 | Body larger than `WEBHOOK_MAX_BODY_BYTES`. |
| 429 (test form only) | `TEST_FORM_MAX_PER_HOUR` or `TEST_FORM_MAX_PER_DAY` is reached. Nothing was created; `Retry-After` says in how many seconds the oldest counted run leaves the window. A repeated `message_id` still gets its existing ticket (200). |
| 422 | Signed correctly, but the JSON does not fit the payload: unknown fields (such as `reply_to`, or any `source` on `/webhooks/test-form`), a `source` other than `n8n` on `/webhooks/email`, a `message_id` with spaces, `<`, `>` or non-ASCII characters, control characters other than tab and newlines in the text fields, or data the database cannot store. Do not retry a 422: the same email will fail the same way. |
| 503 `webhook signing is not configured` / `test_form signing is not configured` / `outbox signing is not configured` | The corresponding secret is unset, too short, or (for the test form) equal to another credential on the API. |
| 503 `the test form is turned off` (test form only) | A test-form cap is 0. No `Retry-After`: it stays off until the configuration changes. |
| 503 `... database error` | The database is unreachable; retrying later is right. |

## An email n8n could not deliver

If an n8n run ends in `Intake failed` (a 4xx, or the API unreachable for about 15 minutes of retries), the email is not in the API, and n8n will not pick it up again: marking it unread or using n8n's "Retry execution" does not work. Re-send the body from the failed execution with the script above, as described in [n8n/README.md, Re-ingest a failed email](../../n8n/README.md#re-ingest-a-failed-email).

## Tickets stuck in 'received'

A webhook ticket stays `received` when its background run never started or was interrupted (the API restarted, or shut down while runs were queued). The API schedules all of them on startup. If the database was down at that moment, the log says `Could not look for unprocessed tickets at startup`; process them once by hand:

```
# on the host, from api/
uv run python -m app.tickets.process_pending
# on the running stack
docker compose exec api python -m app.tickets.process_pending
```

It refuses to use a real model unless given `--allow-real-llm` (processing costs money then). It only touches webhook tickets (source `n8n` or `test_form`), never demo or eval tickets, and it is safe while the API is running: each ticket is claimed atomically.

## A model provider outage: tickets in 'failed'

(Tickets that failed with "daily LLM budget reached" are not an outage: see [the demo runbook](demo.md#when-the-daily-llm-budget-is-reached).)

When the model provider is down (or the key is wrong, or the account is out of credit), every run fails after its retries and fallback (ADR 0004), and the ticket becomes `failed` with a short error such as `draft_reply failed: ...`. Nothing retries failed tickets automatically.

1. Confirm the cause: the ticket's `error` in `GET /tickets/{id}`, and the error rate and error types in `GET /stats` or the `llm_calls` table.
2. Fix it, or wait until the provider is back.
3. Retry every failed webhook ticket once:

   ```
   uv run python -m app.tickets.process_pending --include-failed --allow-real-llm
   docker compose exec api python -m app.tickets.process_pending --include-failed --allow-real-llm
   ```

   (Leave out `--allow-real-llm` in mock mode.) This also processes tickets still in `received`. Tickets that fail again stay `failed` with the new error.

   For a single ticket, the dashboard's "reprocess" action does the same through the API: only for a `failed` ticket from n8n or the test form (409 otherwise), in the background with the API's own model (a real one costs money), recording who asked in `reprocessed_by` (only the last request is kept). Reprocessing a test-form ticket counts against the test-form caps (429 or 503 as on the test-form route); n8n tickets are never capped. While the API is shutting down it answers 503 `the API is shutting down; try again` and records nothing. By hand:

   ```
   curl -X POST http://127.0.0.1:8000/tickets/<ticket id>/reprocess \
     -H "Authorization: Bearer $DASHBOARD_API_TOKEN" -H "X-Copilot-Actor: ops"
   ```

## Tickets stuck in 'processing'

A normal shutdown never leaves a ticket in `processing`: a run that is cancelled puts its ticket back to `received`, or finishes saving its result. A ticket can still stay in `processing` if the process died without shutting down (SIGKILL, an out-of-memory kill, power loss), or if the database was unreachable at the moment a cancelled run tried to put its ticket back. Nothing resets these automatically, because another process might really be working on them. When you are sure no run is in progress (for example, the API has been up for several minutes and the ticket's `updated_at` is older than that), put it back and process it:

```sql
UPDATE tickets SET status = 'received', updated_at = now()
WHERE id = '<ticket id>' AND status = 'processing';
```

then run `process_pending` as above.

## A reply that failed, or is stuck in 'sending'

The ticket detail (`GET /tickets/{id}`) shows `reply_status`, `reply_claimed_at`, `reply_sent_at` and `reply_error`; `GET /stats` counts tickets by `reply_status`.

- `failed`: n8n reported an error (see `reply_error`). Fix the cause (mail credentials, a bounced address), then retry.
- `sending` for more than a few minutes: n8n claimed the reply but never reported a result. It may or may not have sent the email. Check the mailbox's sent folder before retrying.

Retry puts the reply back in the queue for the next claim, and records who asked (`reply_retried_by`, `reply_retried_at`; only the last retry is kept):

```
curl -X POST http://127.0.0.1:8000/tickets/<ticket id>/reply/retry \
  -H "Authorization: Bearer $DASHBOARD_API_TOKEN" -H "X-Copilot-Actor: ops"
```

It answers 200 with the ticket for a `failed` reply, or for one in `sending` whose claim is at least 15 minutes old; 409 otherwise (too early, already sent, nothing to send, or `DEMO_MODE` is on). A retried stuck reply can reach the customer twice; that is why the API never does this by itself.

## Things that are never sent

- Rejected tickets, tickets waiting for approval, failed tickets.
- Test-form tickets (`source` `test_form`): their reply is shown in the dashboard only.
- Demo and eval tickets (`source` `demo` or `eval`): their addresses are made up.
- Tickets approved before migration 0005: they were backfilled to `none`.
- Anything at all while `DEMO_MODE` is true: the claim hands out nothing, approved replies are stored as not sent (`reply_error` says why) and retry answers 409. See [the demo runbook](demo.md).

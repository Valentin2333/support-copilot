# Runbook: email intake and reply sending

How customer emails get in, how approved replies get out, and what to do when something is stuck. Background and reasoning: [ADR 0005](../adr/0005-signed-intake-and-outbox.md).

```
n8n --signed--> POST /webhooks/email --> ticket 'received' --> agent (background)
                                                              --> auto_approved / awaiting_approval
person approves in the dashboard ------------------------------> approved
approved or auto_approved (webhook tickets only) --> reply_status 'pending'
n8n --signed--> POST /outbox/claim --> 'sending' --> n8n sends the email
n8n --signed--> POST /outbox/{ticket_id}/result --> 'sent' or 'failed'
```

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `WEBHOOK_SECRET` | unset | Shared with n8n. At least 32 characters; unset or shorter means every signed endpoint answers 503. Generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. |
| `WEBHOOK_TOLERANCE_S` | 300 | How far (seconds, either direction) a request's timestamp may be from the API's clock. |
| `WEBHOOK_MAX_BODY_BYTES` | 262144 | Larger request bodies get 413 before anything else is checked. |
| `INTAKE_MAX_CONCURRENCY` | 2 | Tickets the API processes with the agent at the same time. |

## Sign a request by hand

The signature is HMAC-SHA256, with the secret, over `v1:{timestamp}:{METHOD}:{path}:` followed by the exact body bytes. Sign the bytes you send: if a tool re-serialises the JSON after signing (spacing, key order), the signature no longer matches.

```python
# sign_request.py - run from api/ with: uv run python sign_request.py
import hashlib, hmac, json, os, time

import httpx2 as httpx  # the HTTP client already installed with the API's dev dependencies

API = "http://127.0.0.1:8000"
SECRET = os.environ["WEBHOOK_SECRET"].encode()


def signed_post(path: str, payload: dict) -> httpx.Response:
    body = json.dumps(payload).encode()
    timestamp = str(int(time.time()))
    message = f"v1:{timestamp}:POST:{path}:".encode() + body
    signature = hmac.new(SECRET, message, hashlib.sha256).hexdigest()
    headers = {
        "Content-Type": "application/json",
        "X-Copilot-Timestamp": timestamp,
        "X-Copilot-Signature": f"v1={signature}",
    }
    return httpx.post(API + path, content=body, headers=headers)


response = signed_post("/webhooks/email", {
    "message_id": "<manual-test-1@mail.example.com>",
    "from_email": "emma.janssens@example.com",
    "from_name": "Emma Janssens",
    "subject": "Where is my order #1042?",
    "text": "Hi, when will order #1042 arrive?",
    "source": "test_form",
})
print(response.status_code, response.json())
```

Expected: `202 {"ticket_id": "...", "created": true, "status": "received"}`, and a second run of the same script gives `200` with `"created": false`. Use a `message_id` and `from_email` you are happy to reply to: once the ticket is approved, n8n will email that address.

Responses to expect from every signed endpoint:

| Status | Meaning |
|---|---|
| 401 `invalid signature` | Missing or malformed headers, wrong secret, a body or path that differs from what was signed, or a timestamp more than `WEBHOOK_TOLERANCE_S` away. Check the clocks first, then that the exact bytes were signed. |
| 413 | Body larger than `WEBHOOK_MAX_BODY_BYTES`. |
| 422 | Signed correctly, but the JSON does not fit the payload (unknown fields such as `reply_to` included). |
| 503 `webhook signing is not configured` | `WEBHOOK_SECRET` is unset or too short on the API. |
| 503 `... database error` | The database is unreachable. |

## Tickets stuck in 'received'

A ticket stays `received` when its background run never started or was interrupted (the API restarted, or shut down while runs were queued). The API schedules all of them on startup. If the database was down at that moment, the log says `Could not look for unprocessed tickets at startup`; process them once by hand:

```
# on the host, from api/
uv run python -m app.tickets.process_pending
# on the running stack
docker compose exec api python -m app.tickets.process_pending
```

It refuses to use a real model unless given `--allow-real-llm` (processing costs money then). It is safe while the API is running: each ticket is claimed atomically.

## Tickets stuck in 'processing'

Only a process killed hard in the middle of a run (SIGKILL, power loss) leaves a ticket in `processing`; a normal shutdown puts it back to `received`. Nothing resets these automatically, because another process might really be working on them. When you are sure no run is in progress (for example, the API has been up for several minutes and the ticket's `updated_at` is older than that), put it back and process it:

```sql
UPDATE tickets SET status = 'received', updated_at = now()
WHERE id = '<ticket id>' AND status = 'processing';
```

then run `process_pending` as above.

## A reply that failed, or is stuck in 'sending'

The ticket detail (`GET /tickets/{id}`) shows `reply_status`, `reply_claimed_at`, `reply_sent_at` and `reply_error`; `GET /stats` counts tickets by `reply_status`.

- `failed`: n8n reported an error (see `reply_error`). Fix the cause (mail credentials, a bounced address), then retry.
- `sending` for more than a few minutes: n8n claimed the reply but never reported a result. It may or may not have sent the email. Check the mailbox's sent folder before retrying.

Retry puts the reply back in the queue for the next claim:

```
curl -X POST http://127.0.0.1:8000/tickets/<ticket id>/reply/retry
```

It answers 200 with the ticket for a `failed` reply, or for one in `sending` whose claim is at least 15 minutes old; 409 otherwise (too early, already sent, or nothing to send). A retried stuck reply can reach the customer twice; that is why the API never does this by itself.

## Things that are never sent

- Rejected tickets, tickets waiting for approval, failed tickets.
- Demo and eval tickets (`source` `demo` or `eval`): their addresses are made up.
- Tickets approved before migration 0005: they were backfilled to `none`.

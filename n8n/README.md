# n8n: email intake and reply sending

n8n is the store's mail robot. It reads customer emails from a mailbox and posts them to the API, and it sends the replies a person (or the policy gate) approved. The API decides everything that matters: what becomes a ticket, what may be sent, and to whom. Background: [ADR 0005](../docs/adr/0005-signed-intake-and-outbox.md) and the [intake runbook](../docs/runbooks/intake.md).

```
Email Trigger (IMAP) ──────────┐
Manual Trigger ─ Sample email ─┴─ Automatic mail? ─ yes ─ Skip automatic mail
                                    │ no
                                    Normalise ─ Hash fallback id ─ Build body ─ Timestamp ─ Sign ─ POST /webhooks/email ─ Ticket stored
                                                                                  ▲                     │ error output
                                                                                  └─ Back off ◄─ yes ─ Retry? ─ no ─ Intake failed

Every minute / Manual ─ Sender configured? ─ no ─ Sender not configured
                          │ yes
                          Claim id ─ Timestamp ─ Sign ─ POST /outbox/claim ─ Has a reply? ─ Each reply (one at a time) ─ done ─ All results recorded?
                                                          │ error output                     │ next          ▲
                                                          Claim failed (nothing is sent)     Send reply ─┬─ Report sent ─────┐
                                                                                             error output└─ Report failure ──┤
                                                                     Result recorded / Result not recorded ◄─ POST result ◄─ Sign ◄─ Timestamp
```

| File | What it is |
|---|---|
| `workflows/email-intake.json` | IMAP trigger and a manual trigger with a sample email, to `POST /webhooks/email` |
| `workflows/reply-outbox.json` | Every minute (and manually): claim approved replies, send them over SMTP, report each result |
| `credentials/signing.json` | The two HMAC signing credentials. They hold no secret, only `$env` references |

## Configuration

Set these in the repository's `.env` (or the shell) before `docker compose up`. Compose passes them to the services; the n8n service deliberately does not read the whole `.env`, because workflow expressions can read every environment variable of the n8n container.

| Variable | Used by | Meaning |
|---|---|---|
| `WEBHOOK_SECRET` | api, n8n | Signs `POST /webhooks/email`. At least 32 characters. |
| `OUTBOX_SECRET` | api, n8n | Signs `POST /outbox/claim` and `POST /outbox/{ticket_id}/result`. At least 32 characters, different from `WEBHOOK_SECRET`. |
| `COPILOT_REPLY_FROM` | n8n | The From of outgoing replies, for example `Store Support <support@your-store.example>`. Unset: the outbox claims nothing. |
| `N8N_ENCRYPTION_KEY` | n8n | Optional. Encrypts stored credentials. Unset: n8n generates one inside the `n8n-data` volume (losing the volume then loses the credentials too). |
| `N8N_PORT` | n8n | Optional host port, default 5678 (bound to 127.0.0.1 only). |

Generate each secret with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Changing a secret means restarting both services: `docker compose up -d api n8n`.

`COPILOT_API_URL` is fixed to `http://api:8000` in `docker-compose.yml`; the workflows build every URL from it.

The compose service also sets:

| Setting | Why |
|---|---|
| `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` | n8n 3.x blocks `$env` in expressions by default. The workflows need it for `COPILOT_API_URL` and `COPILOT_REPLY_FROM`, and the signing credentials for the two secrets. This is why the container gets only the variables listed above. |
| `N8N_DIAGNOSTICS_ENABLED`, `N8N_VERSION_NOTIFICATIONS_ENABLED`, `N8N_TEMPLATES_ENABLED`, `N8N_PERSONALIZATION_ENABLED`, `N8N_HIRING_BANNER_ENABLED`, `N8N_DYNAMIC_BANNERS_ENABLED` = `false` | No telemetry and no calls to n8n's servers. |
| `N8N_PUBLIC_API_DISABLED=true` | The workflows do not need n8n's REST API, so it is not exposed. |
| `N8N_ENFORCE_SETTINGS_FILE_PERMISSIONS=true` | The settings file (with the generated key) is readable by the n8n user only. |
| `GENERIC_TIMEZONE=UTC`, `TZ=UTC` | Schedules and timestamps in UTC. |

The HMAC is computed by n8n's built-in Crypto node (version 2), which reads its key from a credential of type Crypto. No Code node is used, so no `NODE_FUNCTION_ALLOW_BUILTIN` or task-runner setting is needed.

## First start and import

1. Start the stack and open the editor at http://localhost:5678. The first visit asks you to create the owner account (local to this n8n).

   ```
   docker compose up -d --build
   ```

2. Import the signing credentials. The file only contains `={{ $env.WEBHOOK_SECRET }}` and `={{ $env.OUTBOX_SECRET }}`; n8n resolves them when a workflow runs. Re-running the import updates them in place.

   ```
   docker compose exec n8n n8n import:credentials --input=/opt/copilot-n8n/credentials/signing.json
   ```

   In the editor you can instead create two credentials of type **Crypto** named exactly `Copilot intake signing` and `Copilot outbox signing`, with the secret (or the same expression) in **Hmac Secret**.

3. Create the mail credentials in the editor (Credentials, Add credential). The names must match exactly:

   - **IMAP**, named `Support mailbox (IMAP)`: the mailbox customers write to (host, port 993, user, an app password, SSL/TLS on).
   - **SMTP**, named `Support mailbox (SMTP)`: the account replies are sent from (host, port 465 with SSL/TLS or 587 with STARTTLS, user, an app password). `COPILOT_REPLY_FROM` should be an address this account may send as.

   n8n refuses to run a workflow that references a credential it cannot find, even on a path that does not use it. So create all four credentials before importing the workflows. If you imported first, import again: the import links credentials by name and type.

4. Import the workflows. They are imported inactive, with the ids `copilotEmailIntake` and `copilotReplyOutbox`, so importing again replaces them rather than adding copies.

   ```
   docker compose exec n8n n8n import:workflow --separate --input=/opt/copilot-n8n/workflows
   docker compose exec n8n n8n list:workflow
   ```

   Or, in the editor: Create workflow, then the menu, Import from File, and choose the JSON file.

5. Activate them when you are ready for real mail: open each workflow and publish it. Do the outbox only after `COPILOT_REPLY_FROM` and the SMTP credential are set.

## Run the manual paths

The intake workflow's manual trigger posts a fixed sample email (Message-ID `n8n-sample-0001@mail.example.com`, from `emma.janssens@example.com`, order #1042) through the same nodes as a real email. In the editor: open the workflow and click **Execute workflow**. From the command line:

```
docker compose exec -e N8N_RUNNERS_BROKER_PORT=5690 n8n n8n execute --id copilotEmailIntake
```

`n8n execute` starts a second n8n process next to the running one; the extra port keeps its task broker from colliding with the server's (port 5679). Expect the output of `Ticket stored` to be `{"ticket_id": "...", "created": true, "status": "received"}`, and `created: false` on the next run (the Message-ID is the idempotency key). The ticket shows up in `GET /tickets` with `source` `n8n`.

The outbox works the same way:

```
docker compose exec -e N8N_RUNNERS_BROKER_PORT=5690 n8n n8n execute --id copilotReplyOutbox
```

With nothing approved, the claim returns an empty list and the run stops after `POST /outbox/claim`.

## Testing without a mailbox

- **Intake:** the manual path above covers everything after the mailbox: the automatic-mail filter, normalising, signing, the webhook, duplicates and the error branch. Manual runs are not stored in n8n's execution list (`saveManualExecutions: false`, so the sample and any test email stay out of n8n's database); the CLI prints the result, and the editor shows it while the workflow is open. To see the error branch, run it with a wrong secret: add `-e WEBHOOK_SECRET=wrong-wrong-wrong-wrong-wrong-wrong` to the `docker compose exec` command; the run ends in `Intake failed` with `HTTP 401`, and the API logs `invalid signature`.
- **Outbox:** use any SMTP account you are happy to send from (a personal address with an app password works). Approve a ticket whose `customer_email` you control, then execute the outbox: the reply goes to that address and the ticket's `reply_status` becomes `sent`. Tickets created by the manual intake path use `emma.janssens@example.com`, a reserved domain where mail goes nowhere. Pointing the SMTP credential at a closed port (for example `127.0.0.1`, port `2525`) exercises the failure branch instead: the ticket's `reply_status` becomes `failed` with the SMTP error.

## How the workflows behave

**Intake.**

- **Automatic mail is skipped.** Before anything else, `Automatic mail?` drops emails with an `Auto-Submitted` header other than `no`, a `Precedence` of `bulk`, `junk`, `list` or `auto_reply`, or a From address whose local part is `mailer-daemon` or `postmaster`. Out-of-office answers to our replies and bounces never become tickets, and the robot cannot end up answering a robot. These emails are still marked as read. If the check itself fails, the email goes on to intake: a stray auto-reply ticket is better than a lost customer email.
- **Normalising.** `message_id` is the Message-ID header without angle brackets. If the header is missing, or is not 1-255 printable ASCII characters without `<`, `>` or spaces, it becomes `sha256.<hash of from + date + subject>@n8n.invalid`, so the same email still maps to the same ticket.
- **Fields.** `from_email` is the From address only. Reply-To is never read: a reply goes where the email came from, not where the email asks it to go. `text` is the plain-text body, or the HTML body with tags removed when there is no plain text. Control characters, DEL and NEL (U+0085) are removed (line breaks and tabs are kept in the text). The name, subject and text are truncated to the API's limits (200, 500 and 20,000 characters).
- **No received_at.** The workflow does not send `received_at`, so the API uses the time the email reached it. The Date header is written by the sender and can say anything.
- **Signing.** The JSON body is serialised once, in `Build request body`. The HMAC is computed over that exact string, and the HTTP node sends the same string as a raw body.
- **Retries.** Network errors, 429 and 5xx are retried up to 8 attempts, waiting 10, 20, 40, 80, 160, 300 and 300 seconds (15 minutes in all), long enough for the API to restart. Each attempt gets a fresh timestamp and signature, so the API's 300-second window never runs out. Waits longer than about a minute are parked in n8n's database and resumed by the n8n server, so they survive the wait but need the n8n container to keep running. Other 4xx answers (401, 413, 422) are not retried: they need a person.
- **Failures.** After the last attempt, or on a 4xx, the run ends in the `Intake failed` Stop and Error node. Its message gives the attempts, the HTTP status and the message_id, never the email's content, and points to [Re-ingest a failed email](#re-ingest-a-failed-email). The execution shows as failed in n8n's Executions list. Whether the agent then processes the ticket is visible in the dashboard, not in n8n: the webhook answers before the agent runs.

**Outbox.**

- **Claiming.** Before claiming anything, the workflow checks that `COPILOT_REPLY_FROM` is set. It then claims up to 10 replies under a fresh `claim_id`. The claim call is retried by n8n (3 tries, 3 s apart, 10 s timeout each, well inside the 300-second window, with the same signature). That is safe because repeating a `claim_id` returns the same replies and claims nothing new. A claim that still fails ends in `Claim failed`, and nothing is sent.
- **One reply at a time.** `Each reply` (a Loop Over Items node with batch size 1) takes the claimed replies one by one. Each round sends one email, then signs and posts that reply's result on its own. This matters because n8n's node retry only looks at the first item of a run: with one item per run, every result gets its own retries.
- **Sending.** Each reply is sent once, only to the `to` address the API returned, with the API's subject and text. The Send Email node is never retried: a reply is sent at most once.
- **Results.** Success reports `{"claim_id": ..., "sent": true}`. An SMTP error goes to the node's error output and reports `sent: false` with the error message (one line, at most 200 characters). Both are signed with `OUTBOX_SECRET`. Repeating the same result is a no-op, so each result call is retried like the claim (3 tries, same signature, well inside the window). A result that still fails is noted and the loop goes on with the next reply, so one failure does not leave the others unreported. After the last reply, `All results recorded?` ends the run in `Results not recorded` if any result failed, naming the tickets. Those replies stay in `sending`: the email may have gone out, so see the runbook before retrying them.
- **Missing sender address.** If `COPILOT_REPLY_FROM` is unset, every scheduled run ends in `Sender not configured`, once a minute, and nothing is claimed. Set it, or keep the outbox workflow unpublished until it is set.

Successful executions and manual runs are not stored (`saveDataSuccessExecution: none`, `saveManualExecutions: false`), so the every-minute schedule does not fill n8n's database. Failed executions from the triggers are stored with their data for debugging, and that data includes the email. `EXECUTIONS_DATA_PRUNE` and `EXECUTIONS_DATA_MAX_AGE=168` in `docker-compose.yml` delete them after 7 days.

## Re-ingest a failed email

When a run ends in `Intake failed`, the email is not in the API, and n8n will not read it again on its own:

- **Marking the email unread does not help.** The IMAP trigger remembers the highest message number it has seen and only looks above it.
- **"Retry execution" in n8n does not help either.** It resumes at the failed node, which is `Intake failed` itself, so it fails again.

Re-send it by hand instead:

1. Fix the cause first. For a 401 or 503, fix the secret or the API. For a 422, change the field the API refused, for example a From address that is not a single plain address.
2. In the editor, open **Executions**, open the failed run and select the `Build request body` node. Copy the value of its `body` output: the exact JSON that was posted. Save it as `failed-email.json`, outside the repository (it contains the customer's email).
3. Post it with the signing script from the [runbook](../docs/runbooks/intake.md#sign-a-request-by-hand). Replace its last part with:

   ```python
   payload = json.load(open(sys.argv[1], encoding="utf-8"))
   response = signed_post("/webhooks/email", payload)
   print(response.status_code, response.json())
   ```

   (Add `import sys` at the top.) Run it from `api/` with `WEBHOOK_SECRET` set in the shell, passing the file's full path: `uv run python sign_request.py /path/outside/the/repo/failed-email.json`. Keep `"source": "n8n"` so the approved reply is emailed like any other.

Expect `202` with `"created": true`. If the email did reach the API after all, the answer is `200` with `"created": false`: the `message_id` makes this safe to repeat. Delete `failed-email.json` afterwards.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `HTTP 401` in `Intake failed` or `Claim failed` | The secret in n8n's environment differs from the API's, or the clocks are more than 300 s apart. Compare fingerprints rather than printing the secret: `docker compose exec n8n sh -c 'printenv WEBHOOK_SECRET | sha256sum'` and the same with `api` instead of `n8n` (or `OUTBOX_SECRET`). Then compare `date -u` in both containers. Restart both services after changing `.env`. |
| `HTTP 503` | The API's `WEBHOOK_SECRET`/`OUTBOX_SECRET` is unset or shorter than 32 characters ("signing is not configured"), or its database is down. |
| `HTTP 422` | The payload does not fit the API's model: for example a From address that is not a single plain address. The API does not echo the values; check the failed execution's `Build request body` output. |
| `HTTP 413` | The body is larger than `WEBHOOK_MAX_BODY_BYTES` (256 KiB). |
| `no response from the API` | The api container is down or unhealthy, or `COPILOT_API_URL` is wrong. `docker compose ps`. |
| `access to env vars denied` | `N8N_BLOCK_ENV_ACCESS_IN_NODE` is not `false` in the n8n service. |
| `Node "..." uses invalid credential` | A credential named in the workflow does not exist, or was created after the import. Create it with the exact name and type, then import the workflows again. |
| `No HMAC secret set in credentials` | The signing credentials are missing or empty: run step 2 again. |
| `n8n Task Broker's port 5679 is already in use` | `n8n execute` was run without `-e N8N_RUNNERS_BROKER_PORT=5690`. |
| `COPILOT_REPLY_FROM is not set` (every minute) | Set it in `.env` and run `docker compose up -d n8n`, or unpublish the outbox workflow until it is set. |
| `Results not recorded` | The API refused or did not answer a result call. The named replies stay in `sending`; check the mailbox's sent folder, then follow the runbook's section on replies stuck in `sending`. |
| An expected email never became a ticket | It may have been skipped as automatic mail (`Auto-Submitted`, `Precedence`, mailer-daemon or postmaster). Otherwise look for an `Intake failed` execution and [re-ingest it](#re-ingest-a-failed-email). |
| A reply's `reply_status` is `failed` | SMTP refused it; `reply_error` says why. Fix the SMTP credential, then retry the reply from the dashboard (`POST /tickets/{id}/reply/retry`). |

## Known limits

- **No threading headers.** Replies carry no In-Reply-To or References header. n8n's Send Email node (3.5.6) cannot set custom headers, so the claim item's `in_reply_to` is unused. Replies thread by their `Re:` subject only. Real threading needs a provider node that supports replies (Gmail, Outlook) or a custom node.
- **Environment exposure.** With `$env` allowed, any workflow in this n8n instance can read the container's environment, including both signing secrets and `N8N_ENCRYPTION_KEY` if set. That is acceptable for a single-owner local n8n, not for a shared one.
- **The image is pinned** to `n8nio/n8n:3.5.6`. After upgrading, run both manual paths again before activating.
- **Duplicate detection.** The fallback message_id hashes From, Date and Subject. Two different emails without a Message-ID that share all three would be treated as one.

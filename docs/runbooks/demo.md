# Runbook: the public demo

How the public demo is kept safe: no email ever leaves, the data resets every day, and LLM spend has a daily budget. Background and reasoning: [ADR 0009](../adr/0009-public-demo-safeguards.md).

Use demo mode only with a database that holds demo data: the daily reset deletes every ticket in it.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `DEMO_MODE` | `false` | `true` on the public demo only. The API never emails a reply and resets the data daily; the dashboard shows the demo banner and, only once the API confirms demo mode in `GET /dashboard/config`, the password on the sign-in page. docker-compose passes the same value to `api` and `web`; set it in one place. |
| `DEMO_RESET_HOUR_UTC` | 3 | The hour (0 to 23, UTC) of the daily reset. |
| `DEMO_RESET_ALLOW_REAL_LLM` | `false` | With `LLM_MOCK=false`, the scheduled reset re-seeds the demo only if this is `true` (the seed then spends from the budget). Otherwise it deletes and leaves the demo empty, with a warning in the log. |
| `LLM_DAILY_BUDGET_USD` | 1.00 | Spend limit per UTC day for real LLM calls, in every mode, not only the demo. `0` allows no real call. Mock calls cost nothing and are never refused. |

Check what the API is running with (the dashboard's server does the same):

```
curl -s http://127.0.0.1:8000/dashboard/config -H "Authorization: Bearer $DASHBOARD_API_TOKEN"
```

`demo_mode`, `demo_reset_at` (the next reset, UTC) and `llm_budget` (`daily_budget_usd`, `spent_today_usd`, `unpriced_calls_today`, `reached`, `resets_at`) are in the answer. On startup with `DEMO_MODE=true`, the API logs a warning that says so.

## No email in demo mode

With `DEMO_MODE=true`:

- `POST /outbox/claim` always answers `[]`, so n8n never gets a reply to send. On the demo, n8n need not run at all.
- An approved (or auto-approved) reply to an n8n ticket is stored with `reply_status` `none` and `reply_error` "not emailed: the API runs in demo mode (DEMO_MODE), which sends no replies".
- `POST /tickets/{id}/reply/retry` answers 409.

Test-form and demo tickets are never emailed on any deployment.

## How the daily reset works

Every day at `DEMO_RESET_HOUR_UTC`, the API:

1. takes a Postgres advisory lock (another API instance that is already resetting makes this one skip);
2. in one transaction, deletes every ticket, LangGraph's checkpoints, the call-log rows of those tickets (except today's real calls, which the budget still counts), test-form runs older than 24 hours (newer ones keep counting for the test form's caps) and every weekly report;
3. re-seeds the ten demo tickets (mock mode, or with `DEMO_RESET_ALLOW_REAL_LLM=true`);
4. regenerates the weekly reports that are due, if `REPORTS_ENABLED`.

It does not run when the API starts, and never when `DEMO_MODE` is false. The whole run has a 15-minute deadline. The log says what happened:

```
docker compose logs api | grep -i "demo reset"
```

- `Demo reset done: 14 tickets deleted, 10 seeded, 1 weekly reports regenerated`: all well.
- `Demo reset skipped: another instance is running it`: fine with several instances.
- `Demo reset deleted N tickets but did not re-seed`: `LLM_MOCK=false` without `DEMO_RESET_ALLOW_REAL_LLM`. Run the reset by hand (below) or set the flag.
- `Demo reset failed ...` or `timed out`: nothing was deleted if it failed during step 2 (one transaction). If it failed during the seed, some demo tickets are missing; run it by hand.

## Run the reset by hand

```
# on the host, from api/
uv run python -m app.demo.reset
# on the running stack
docker compose exec api python -m app.demo.reset
```

- It refuses unless `DEMO_MODE` is true. `--force` resets anyway: it deletes every ticket in the database it points at, so check `DATABASE_URL` first.
- With `LLM_MOCK=false` it refuses unless `--allow-real-llm` is given (the seed then costs money, within the budget).
- `--extra N` also seeds N generated tickets, as `seed_demo --extra` does.
- It is safe to run while the API is up, and running it twice gives the same result. If another process is resetting at that moment, it exits with an error and changes nothing.

## When the daily LLM budget is reached

What you see: new tickets end up `failed` with "classify failed: daily LLM budget reached (resets at 00:00 UTC)" and `failure_reason` `llm_budget`, policy search answers 503 with the same reason, `llm_budget.reached` is `true` in `/dashboard/config`, and the API logs `Daily LLM budget reached: a real LLM call was refused`. Nothing is sent and no model is called.

1. Check what was spent today and on what (run in `psql`, `docker compose exec db psql -U copilot copilot`):

   ```sql
   SELECT model_requested, count(*), sum(cost_usd), count(*) FILTER (WHERE cost_usd IS NULL) AS unpriced
   FROM llm_calls
   WHERE NOT is_mock AND created_at >= date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
   GROUP BY 1;
   ```

   Unexpected volume usually means a leaked signing secret or a loop in n8n: rotate the secret (ADR 0005) before anything else.
2. Either wait: the budget counts from 00:00 UTC, so the next day real calls are allowed again. Or raise `LLM_DAILY_BUDGET_USD` and restart the API (`docker compose up -d api`).
3. Then run the failed tickets again: one at a time with the dashboard's reprocess action, or all at once:

   ```
   docker compose exec api python -m app.tickets.process_pending --include-failed --allow-real-llm
   ```

   Test-form tickets count against the test form's caps when reprocessed.

Calls without a known price are counted at $0.01 each when they may have been billed. The budget is checked before each call, not reserved, so calls already running, other API instances or CLIs, and policy searches can take the day's real spend slightly above it (cents with the default model). See ADR 0009 for the full list.

Commands that log no calls (the eval suite and policy ingest) run outside the budget on purpose; any other command that makes real calls without the budget installed is refused with "daily LLM budget could not be checked".

## Turning demo mode off

Set `DEMO_MODE=false` and recreate `api` and `web` (`docker compose up -d api web`). Replies approved while demo mode was on stay `none` (not sent) and are never queued afterwards; a customer who must get one is answered by hand. The reset stops with the flag.

Replies that were already `pending` (or stuck in `sending`) when demo mode was turned on were held back, not cancelled: once it is off, the next claim emails the pending ones, and a stuck one can be retried again. Check before turning it off:

```sql
SELECT id, customer_email, reply_status, decided_at FROM tickets
WHERE reply_status IN ('pending', 'sending') ORDER BY decided_at;
```

Set any that must not go out to `none` first (`UPDATE tickets SET reply_status = 'none', reply_claim_id = NULL, reply_claimed_at = NULL, reply_error = NULL WHERE id = '...'`).

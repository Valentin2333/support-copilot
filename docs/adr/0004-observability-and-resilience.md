# ADR 0004: Observability and resilience of LLM calls

- Status: accepted
- Date: 2026-12-11

## Context

Every ticket costs two chat calls (classify, draft) and at least one embedding call (the policy search). Until now nothing recorded what those calls cost, how long they took or how often they failed, and a single provider hiccup (a 429, a timeout) failed the whole ticket. Milestone 5 adds a call log, per-ticket usage, a `/stats` endpoint for the dashboard, and retries with a fallback model, without changing the agent or the approval gate. Tests and CI must keep running without a key and without paying for anything.

## Decision

### One row per attempt in `llm_calls`

Migration `0004_llm_calls.sql` adds `llm_calls`. Every attempt of every chat and embedding call is one row, retries and fallback attempts included, so the table answers "what did we pay for", not only "what did we ask for".

| Column | Meaning |
|---|---|
| `ticket_id` | The ticket the call worked on (nullable FK, `ON DELETE SET NULL` so cost history survives). Null for calls outside a ticket. |
| `purpose` | `classify`, `draft`, `judge`, `embed` or `other` (from the call's task name). |
| `model_requested` / `model_used` | The LiteLLM name we asked for; the model the provider says answered (OpenRouter can route). |
| `provider` | `openrouter`, or `mock`. |
| `prompt_tokens`, `completion_tokens`, `total_tokens` | The provider's counts. Null on failed attempts. |
| `tokens_estimated` | True for mock rows, whose counts are characters / 4. |
| `cost_usd`, `cost_source` | See "Cost accuracy". Null when unknown, never a guessed zero; a check constraint keeps the two in step. |
| `latency_ms` | Wall time of the attempt. |
| `status`, `error_type` | `ok`, `error` or `timeout`; the exception class name only (`RateLimitError`, `Timeout`, `InvalidStructuredOutput`). |
| `attempt`, `fallback_used` | 1, 2, 3 ... across one `complete()` call; whether this attempt used the fallback model. |
| `is_mock`, `created_at` | Mock-mode row; when the row was written (end of the call, within milliseconds). |

Indexes: `created_at` for the `/stats` windows, and a partial index on `ticket_id` for the ticket detail and list.

### How rows are written

- **Real mode: a LiteLLM `CustomLogger`** (`app/llm/litellm_logging.py`), registered once per process, with async success and failure hooks. `chat.py` and `embeddings.py` pass their own details as call metadata (`metadata={"llm_call": {...}}`): the row id, the ticket, the purpose, the attempt number, the requested model and whether it is the fallback. The failure hook runs before the exception reaches our code. The success hook runs a moment later from LiteLLM's background logging queue, so `llm_call_logging` flushes that queue when it closes (API shutdown, end of the demo seed), and the last rows are written before the pool closes.
- **Mock mode: the same records, written by our code.** Mock calls never reach LiteLLM, so `ChatClient` and `embed_texts` call `record_call` themselves with `is_mock=true`, `cost_usd=0`, `cost_source='mock'` and estimated tokens. The dashboard therefore has real-looking data in the demo, and nothing pretends to be a provider number.
- **The ticket comes from a context variable.** `process_ticket` runs the agent inside `ticket_scope(ticket_id)`, and every LLM call inside, however deep, reads it. The alternative, a `ticket_id` parameter on `StructuredChat.complete`, would have changed the agent's nodes, the protocol and every wrapper (the eval suite's scripted classifier, the test fakes). The agent and the gate are unchanged.
- **Best-effort.** `record_call` catches everything and logs only the exception class: a logging failure never fails the LLM call or the ticket. A ticket id that does not exist (or is not a UUID, like an eval case id) is stored as null instead of failing the insert.
- **Where logging is on.** The API (for its lifetime) and the demo seed install the Postgres sink. The eval suite and the ingest command do not, so the dashboard never shows eval traffic; the eval suite keeps its own token and cost metering.
- **Invalid answers.** A structured answer that fails validation was still a successful, paid call. `ChatClient` waits for LiteLLM's queue and then marks that row `status='error'`, `error_type='InvalidStructuredOutput'`, keeping its tokens and cost.

### What is deliberately not logged

No prompt text, no completion text, no reasoning, no provider error messages (they can echo the request), no customer names, emails or order details, no API keys. A test runs a ticket with a name, an email and a card number through the agent and searches the stored rows for them; another checks provider error text never reaches a record. In real mode `litellm.turn_off_message_logging = True` is set globally, so no LiteLLM logger (Langfuse included) receives message text either.

Why: ticket text is customer data and untrusted input. A log that holds it inherits every retention, access and deletion duty of the tickets table, and is usually far less protected. Everything needed to debug a ticket is already stored with the ticket (the classification, the tool calls, the cited chunks, the draft); the log only has to say which calls were made, what they cost and whether they worked.

### Cost accuracy

The cost of a row comes from, in order:

1. **The provider** (`cost_source='provider'`). LiteLLM 1.112 asks OpenRouter for usage accounting on every request and keeps the `cost` OpenRouter reports. This is the billed amount as OpenRouter states it.
2. **LiteLLM's price map** (`'price_map'`), only if the requested model is a key in `litellm.model_cost`: list price times token counts.
3. **Unknown** (null). LiteLLM's own calculator answers 0.0 for models it does not know (we measured it for `openrouter/anthropic/claude-haiku-5.5`), and its logging payload reports 0.0 too. Storing that would make the default model look free.

Caveats:

- The provider path has not been exercised against live OpenRouter in this repository (no paid calls); it is tested with a faked response carrying `usage.cost` and with the value where LiteLLM puts the parsed OpenRouter cost.
- Price-map costs ignore prompt-caching discounts and anything not in the token counts. LiteLLM downloads a fresh price map at import unless `LITELLM_LOCAL_MODEL_COST_MAP=True`, so the same tokens can be priced differently on different days.
- Failed attempts get no tokens and no cost. A request that timed out on our side may still have been completed and billed by the provider; those costs are missing from the log.
- Totals (`cost_usd` in `/stats` and in a ticket's `llm_usage`) are sums of known costs, shown next to `calls_without_cost`. When that count is above zero, the total is a lower bound.
- Mock rows cost 0 and their tokens are estimates; `/stats` reports `mock_calls` so nobody mistakes them for production numbers.

### Retries, backoff and the fallback model

All in `ChatClient` (`app/llm/chat.py`), with the policy in `app/llm/retry.py`:

- **Timeout per attempt**: `LLM_TIMEOUT_S` (default 45 s), passed to LiteLLM. LiteLLM's own retries are switched off (`num_retries=0`), so every attempt is ours and logged.
- **Retry only transient errors**: timeouts, rate limits (429), server errors (5xx) and connection errors, judged by the exception's `status_code`. Up to `LLM_MAX_RETRIES` (default 2) retries.
- **Fail fast** on everything else: a bad key (401), a bad request (400), an unknown model (404), payment (402), a context-window error. Retrying cannot fix them, and a fallback would hide a bug or a configuration error.
- **Backoff with full jitter**: before retry *n*, wait a random time between 0 and `min(LLM_BACKOFF_MAX_S, LLM_BACKOFF_BASE_S * 2^(n-1))` (defaults 0.5 s and 8 s). Exponential, so a struggling provider gets room; random, so many clients that failed together do not come back together.
- **Fallback**: when the main model's retries are used up on transient errors, `LLM_FALLBACK_MODEL` (if set and different) gets one attempt. Its row has `fallback_used=true`, and the ticket's `llm_usage.fallback_used` shows it on the detail view.
- **Invalid structured output** gets one more try (through the same retry path). A second invalid answer raises `LLMError`, and the ticket fails with a safe message as before.

Retries are safe here because an LLM call has no side effects: retrying it cannot send an email or issue a refund. Only the call is retried, never a graph node, and the approval gate runs after the answer exists, so a retry cannot bypass it.

Risks and limits:

- **Cost and latency multiply.** One `complete()` can make up to 2 x (1 + `LLM_MAX_RETRIES` + 1) = 8 paid attempts with the defaults and a fallback, and in the worst case take about 6 minutes (eight 45-second timeouts plus backoff). Lower `LLM_TIMEOUT_S` and `LLM_MAX_RETRIES` if tickets must be answered quickly.
- **The fallback model is a different model.** It may classify differently, follow the JSON schema less reliably or write worse drafts. Safety does not depend on it (the gate is deterministic and only code-composed replies go out without a person), but quality and the automation rate can change. It must support JSON-schema structured output on OpenRouter. Run the eval suite with `LLM_MODEL` set to the candidate before configuring it as the fallback.
- **A retried call can answer differently.** Temperature is 0, which reduces but does not remove that.
- **No circuit breaker and no `Retry-After`.** During an outage every call goes through all its retries; a rate-limit response's suggested wait is not read. Both are reasonable next steps if traffic grows.
- **Embeddings are not retried by us and have no fallback**: a vector from another model lives in another space and cannot be compared with the stored ones. Their calls are logged like chat calls (purpose `embed`).

### Per-ticket usage and `/stats`

- `GET /tickets/{id}` has `llm_usage`: calls, tokens, cost (known sum), calls without cost, summed latency of all attempts, errors, timeouts, whether a fallback or mock was used, and the models. The ticket list and detail carry `llm_cost_usd`. A ticket that failed and was retried accumulates the calls of both runs, because both were paid for.
- `GET /stats?days=7` (1 to 90; the last *n* calendar days in UTC, today included). Tickets are counted by `received_at`, LLM calls by `created_at`. It returns tickets by status and category; approvals (auto-approved, approved, edited, rejected, pending) with `approval_rate` (replies sent / decided), `auto_approval_rate` (auto / decided + pending), edit and rejection rates among human decisions, and the human decision turnaround (p50 and p95 seconds from ticket creation to decision); LLM calls with error, timeout and fallback rates, p50 and p95 latency per attempt, tokens, known cost, calls without cost, cost per ticket (known cost of calls made for tickets / tickets with calls) and a per-model breakdown; and a daily series (tickets, calls, cost, approval rate) with a row for every day, so charts have no gaps. Every aggregation, percentiles included (`percentile_cont`), runs in Postgres; rates are divided in Python so an empty denominator is null, not 0%.

### Optional Langfuse

If `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_HOST` are all set, real-mode LiteLLM calls are also sent to Langfuse through LiteLLM's `langfuse` callback, with message text redacted (above). It is off by default, never enabled in mock mode or when `APP_ENV=test` (CI runs both), and it is not a project dependency: LiteLLM 1.112 needs `langfuse>=4.7,<5`, which with its OpenTelemetry dependencies would add packages that the supply-chain rule from ADR 0002 (a week public, OSV, hash check) has not been applied to. To use it, install that package after the check; without it, the API logs a warning and leaves Langfuse off. It has not been run against a Langfuse instance in this repository.

## Consequences

- The dashboard can show cost, latency and failure rates per ticket, per model and per day, and every retry is visible instead of hidden inside a client library.
- A provider blip no longer fails a ticket; a provider outage now takes longer to fail one.
- Two LiteLLM internals are used to flush its logging queue (`drain_logging_tasks` and `GLOBAL_LOGGING_WORKER.flush`). The flush is best-effort and bounded at 5 seconds, but re-check it when upgrading LiteLLM. A process that is killed can lose its last success rows.
- In mock mode the call log is a smoke test of the plumbing: costs are 0, latencies are under a millisecond and tokens are estimates. Real numbers need a real-model run.
- New environment variables: `LLM_TIMEOUT_S` (45), `LLM_MAX_RETRIES` (2), `LLM_BACKOFF_BASE_S` (0.5), `LLM_BACKOFF_MAX_S` (8), `LLM_FALLBACK_MODEL` (unset), `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` (unset). No new dependencies.

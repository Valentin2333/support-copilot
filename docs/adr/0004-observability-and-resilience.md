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
| `status`, `error_type` | `ok`, `error` or `timeout`; the exception class name only (`RateLimitError`, `Timeout`, `InvalidStructuredOutput`), or our own `AttemptTimeout`, `DeadlineExceeded`, `Cancelled` for attempts our clock stopped. |
| `attempt`, `fallback_used` | 1, 2, 3 ... across one `complete()` call; whether this attempt used the fallback model. |
| `is_mock`, `created_at` | Mock-mode row; when the row was written (end of the call, within milliseconds). |

Indexes: `created_at` for the `/stats` windows, and a partial index on `ticket_id` for the ticket detail and list.

### How rows are written

- **Real mode: a LiteLLM `CustomLogger`** (`app/llm/litellm_logging.py`), registered once per process, with async success and failure hooks. `chat.py` and `embeddings.py` pass their own details as call metadata (`metadata={"llm_call": {...}}`): the row id, the ticket, the purpose, the attempt number, the requested model and whether it is the fallback. The failure hook runs before the exception reaches our code. The success hook runs a moment later from LiteLLM's background logging queue, so `llm_call_logging` flushes that queue when it closes (API shutdown, end of the demo seed), and the last rows are written before the pool closes. Requests never wait for that flush.
- **Attempts our own clock stops** (the attempt wall clock, the call deadline, or an outside cancellation, below) are cancelled inside LiteLLM, and LiteLLM's failure hook never runs for them. `ChatClient` writes those rows itself, with the same row id, status `timeout` (`error` for an outside cancellation) and error type `AttemptTimeout`, `DeadlineExceeded` or `Cancelled`.
- **Mock mode: the same records, written by our code.** Mock calls never reach LiteLLM, so `ChatClient` and `embed_texts` call `record_call` themselves with `is_mock=true`, `cost_usd=0`, `cost_source='mock'` and estimated tokens. The dashboard therefore has real-looking data in the demo, and nothing pretends to be a provider number.
- **The ticket comes from a context variable.** `process_ticket` runs the agent inside `ticket_scope(ticket_id)`, and every LLM call inside, however deep, reads it. The alternative, a `ticket_id` parameter on `StructuredChat.complete`, would have changed the agent's nodes, the protocol and every wrapper (the eval suite's scripted classifier, the test fakes). The agent and the gate are unchanged.
- **Best-effort.** `record_call` catches everything and logs only the exception class: a logging failure never fails the LLM call or the ticket. A ticket id that does not exist (or is not a UUID, like an eval case id) is stored as null instead of failing the insert.
- **Where logging is on.** The API (for its lifetime) and the demo seed install the Postgres sink. The eval suite and the ingest command do not, so the dashboard never shows eval traffic; the eval suite keeps its own token and cost metering.
- **Invalid answers.** A structured answer that fails validation was still a successful, paid call, logged as `status='error'`, `error_type='InvalidStructuredOutput'` with its tokens and cost. The success row usually does not exist yet when validation fails (LiteLLM writes it a moment later from its queue), so `record_invalid_output` keeps the call id in a bounded in-process set (the last 1000) that the success hook checks when it builds the row, and also runs an `UPDATE` for the other order, a row already written. Nothing waits for LiteLLM's queue. Limit: the set is per process, which is fine because the row is written by the process that made the call.

### What is deliberately not logged

No prompt text, no completion text, no reasoning, no provider error messages (they can echo the request), no customer names, emails or order details, no API keys. A test runs a ticket with a name, an email and a card number through the agent and searches the stored rows for them; another checks provider error text never reaches a record. In real mode `litellm.turn_off_message_logging = True` is set globally, so no LiteLLM logger (Langfuse included) receives message text either. Langfuse also gets a masking function (below), because LiteLLM sends it `str(exception)` as the status message of a failed call.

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
- Totals (`cost_usd` in `/stats` and in a ticket's `llm_usage`) are sums of known costs, shown next to `calls_without_cost`: calls that reported token usage but got no price (`cost_usd IS NULL AND prompt_tokens IS NOT NULL`). Failed attempts without usage are not counted there; they are the error and timeout counts. When `calls_without_cost` is above zero, the total is a lower bound.
- Mock rows cost 0 and their tokens are estimates. `/stats` keeps them out of every aggregate (calls, rates, latency, tokens, cost, the daily series) and reports them separately as `mock_calls` and `mock_estimated_tokens` (and `mock_calls` per day). The per-model breakdown lists the mock model as its own row, marked `is_mock`.

### Retries, backoff and the fallback model

All in `ChatClient` (`app/llm/chat.py`), with the policy in `app/llm/retry.py`:

- **A deadline for the whole call**: `LLM_CALL_DEADLINE_S` (default 90 s), enforced with `asyncio.timeout` around everything `complete()` does: attempts, backoff waits, the fallback and the second try of an invalid answer. No attempt (and no backoff wait) starts unless at least `MIN_ATTEMPT_S` (2 s) would be left after the wait; the first attempt always starts. When the deadline ends the call, `LLMError` says `deadline exceeded` and the ticket fails with a safe message instead of sitting in `processing`.
- **A cap per attempt**: `LLM_TIMEOUT_S` (default 45 s) is passed to LiteLLM, but that is only an HTTP read timeout, which a slow trickle of bytes or a hung connection setup can outlast. So each attempt also runs under a hard wall clock of `LLM_TIMEOUT_S + 1 s`, cut to the time left before the deadline. LiteLLM's own retries are switched off (`num_retries=0`), so every attempt is ours and logged.
- **Retry only transient errors**: timeouts, rate limits (429), server errors (5xx) and real connection failures. Up to `LLM_MAX_RETRIES` (default 2) retries. LiteLLM wraps errors it does not recognise in `APIConnectionError` with status 500, a bug in our request included; such an error is retried only if its cause chain contains a timeout or a connection error (`httpx.ConnectError`, `ConnectionResetError`, aiohttp's connection errors). Anything else fails fast.
- **Fail fast** on everything else: a bad key (401), a bad request (400), an unknown model (404), payment (402), a context-window error. Retrying cannot fix them, and a fallback would hide a bug or a configuration error.
- **Backoff with full jitter**: before retry *n*, wait a random time between 0 and `min(LLM_BACKOFF_MAX_S, LLM_BACKOFF_BASE_S * 2^(n-1))` (defaults 0.5 s and 8 s). Exponential, so a struggling provider gets room; random, so many clients that failed together do not come back together.
- **Fallback**: when the main model's retries are used up on transient errors, `LLM_FALLBACK_MODEL` (if set and different) gets one attempt. Its row has `fallback_used=true`, and the ticket's `llm_usage.fallback_used` shows it on the detail view.
- **Invalid structured output** gets exactly one more attempt, on the model that answered: no retries and no fallback for it, and it must fit in the deadline too. A second invalid answer (or a failure of that attempt) raises `LLMError`, and the ticket fails with a safe message as before.

Retries are safe here because an LLM call has no side effects: retrying it cannot send an email or issue a refund. Only the call is retried, never a graph node, and the approval gate runs after the answer exists, so a retry cannot bypass it.

Risks and limits:

- **Cost and latency multiply, within a bound.** One `complete()` can make at most (1 + `LLM_MAX_RETRIES`) + 1 fallback + 1 validation attempt = 5 paid attempts with the defaults, and never runs longer than `LLM_CALL_DEADLINE_S` (90 s; two chat calls per ticket, so about 3 minutes per ticket at worst). With 45-second attempts the deadline usually allows two of them, so in a real outage the fallback is often never reached; lower `LLM_TIMEOUT_S` if the fallback matters more than patience with the main model. Tests prove the bound with a fake clock and with a provider that never answers.
- **The fallback model is a different model.** It may classify differently, follow the JSON schema less reliably or write worse drafts. Safety does not depend on it (the gate is deterministic and only code-composed replies go out without a person), but quality and the automation rate can change. It must support JSON-schema structured output on OpenRouter. Run the eval suite with `LLM_MODEL` set to the candidate before configuring it as the fallback.
- **A retried call can answer differently.** Temperature is 0, which reduces but does not remove that.
- **No circuit breaker and no `Retry-After`.** During an outage every call goes through all its retries; a rate-limit response's suggested wait is not read. Both are reasonable next steps if traffic grows.
- **Embeddings are not retried by us and have no fallback**: a vector from another model lives in another space and cannot be compared with the stored ones. Their calls are logged like chat calls (purpose `embed`).

### Per-ticket usage and `/stats`

- `GET /tickets/{id}` has `llm_usage`: calls, tokens, cost (known sum), calls without cost, summed latency of all attempts, errors, timeouts, whether a fallback or mock was used, and the models. The ticket list and detail carry `llm_cost_usd`. A ticket that failed and was retried accumulates the calls of both runs, because both were paid for.
- `GET /stats?days=7` (1 to 90; the last *n* calendar days in UTC, today included). Tickets are counted by `received_at`, LLM calls by `created_at`. It returns tickets by status and category; approvals (auto-approved, approved, edited, rejected, pending) with `approval_rate` (replies sent / decided), `auto_approval_rate` (auto / decided + pending), edit and rejection rates among human decisions, and the human decision turnaround (p50 and p95 seconds from ticket creation to decision); real (non-mock) LLM calls with error, timeout and fallback rates, p50 and p95 latency per attempt, tokens, known cost, calls without cost, cost per ticket (known cost of calls made for tickets / tickets with calls) and a per-model breakdown; mock calls counted separately; and a daily series (tickets, real calls, mock calls, cost, approval rate) with a row for every day, so charts have no gaps. Every aggregation, percentiles included (`percentile_cont`), runs in Postgres; rates are divided in Python so an empty denominator is null, not 0%.

### Optional Langfuse

If `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_HOST` are all set, real-mode LiteLLM calls are also sent to Langfuse through LiteLLM's `langfuse` callback, with message text redacted (above). Every call then also carries `langfuse_masking_function` (which replaces any value with `[redacted]`) and `mask_input`/`mask_output` in its metadata. In LiteLLM 1.112 that function is applied to the input, the output and the status message, which on a failure is `str(exception)` and can echo the provider's view of the request; so no provider error text leaves either. This was read from LiteLLM's source and is tested only up to the metadata we send. It is off by default, never enabled in mock mode or when `APP_ENV=test` (CI runs both), and it is not a project dependency: LiteLLM 1.112 needs `langfuse>=4.7,<5`, which with its OpenTelemetry dependencies would add packages that the supply-chain rule from ADR 0002 (a week public, OSV, hash check) has not been applied to. To use it, install that package after the check; without it, the API logs a warning and leaves Langfuse off. It has not been run against a Langfuse instance in this repository.

## Consequences

- The dashboard can show cost, latency and failure rates per ticket, per model and per day, and every retry is visible instead of hidden inside a client library.
- A provider blip no longer fails a ticket; a provider outage now takes longer to fail one, but never longer than the deadline per call.
- Two LiteLLM internals are used to flush its logging queue at shutdown (`drain_logging_tasks` and `GLOBAL_LOGGING_WORKER.flush`). The flush is best-effort and bounded at 5 seconds, and no request waits for it, but re-check it when upgrading LiteLLM. A process that is killed can lose its last success rows.
- In mock mode the call log is a smoke test of the plumbing: costs are 0, latencies are under a millisecond and tokens are estimates. Real numbers need a real-model run.
- New environment variables: `LLM_CALL_DEADLINE_S` (90), `LLM_TIMEOUT_S` (45), `LLM_MAX_RETRIES` (2), `LLM_BACKOFF_BASE_S` (0.5), `LLM_BACKOFF_MAX_S` (8), `LLM_FALLBACK_MODEL` (unset), `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` (unset). No new dependencies.

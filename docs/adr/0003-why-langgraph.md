# ADR 0003: The support agent: LangGraph, a deterministic approval gate, and tickets

- Status: accepted
- Date: 2026-12-11

## Context

Milestone 3 turns a customer email into a drafted reply. The agent classifies the ticket, looks up the order, searches the policies (ADR 0002) and drafts a reply that cites the chunks it used. Anything involving money, and anything the system is unsure about, must wait for a person in the dashboard. That wait can last hours, so it has to survive an API restart. Later milestones build on this: the eval suite calls the agent directly, observability wraps every LLM call, the signed n8n webhook creates and processes tickets, and the dashboard reads tickets and posts decisions.

## Decision

### LangGraph for the agent

The agent is a LangGraph `StateGraph` (`app/agent/graph.py`) with a typed state, eight nodes, two conditional edges and one `interrupt()`.

```mermaid
flowchart TD
    START([start]) --> classify
    classify -->|order number stated, or category needs an order| lookup_order
    classify -->|otherwise| search_policies
    lookup_order --> search_policies
    search_policies --> draft_reply
    draft_reply --> compose_reply
    compose_reply --> policy_gate
    policy_gate -->|no reason codes| finalize
    policy_gate -->|one or more reason codes| human_approval
    human_approval -->|"interrupt(); resumed with the staff decision"| finalize
    finalize --> END([end])
```

| Node | Kind | Does |
|---|---|---|
| `classify` | LLM, structured | category, confidence, stated order number, one-line intent; also runs the injection detector |
| `lookup_order` | tool | order by number, or the customer's most recent order by email; records "not found" and "belongs to another email" |
| `search_policies` | tool | the existing pgvector search, k = 4 |
| `draft_reply` | LLM, structured | reply, cited chunk IDs, short decision summary; drops citations that were not retrieved |
| `compose_reply` | code | for a safe category, builds the reply from verified material (order facts, or a verbatim product FAQ chunk); the only text that can be sent without a person |
| `policy_gate` | code | reason codes; empty means auto-approve |
| `human_approval` | `interrupt()` | pauses until a staff decision arrives |
| `finalize` | code | final status and the reply that may be sent: the composed reply when auto-approved, the draft (or the staff edit) after approval |

Why LangGraph and not the alternatives:

- **A plain chain of async functions** would be shorter today. It has no built-in answer to "pause here for hours, survive a restart, continue with a person's input". We would write our own state persistence, resume logic and idempotency, which is what LangGraph's checkpointer and `interrupt()` already are.
- **LangChain's prebuilt agents (`create_agent`, ReAct loops)** let the model choose which tool to call next. Our flow is fixed and auditable: every ticket goes through the same steps, and the approval decision is outside the model. A graph with explicit edges says that in code.
- **Multi-agent frameworks (CrewAI, AutoGen) and the OpenAI Agents SDK** solve coordination between several model-driven agents and favour one provider's API. We have one agent and use LiteLLM to stay provider-neutral.
- **A workflow engine (Temporal) or a hand-written state machine on the tickets table** would give durable pauses too, at the cost of another service or of re-implementing checkpoints. LangGraph keeps the durable state in the Postgres we already run.

Cost: LangGraph brings `langchain-core` and friends (18 new packages, see Dependencies). We use only `langgraph`, the Postgres checkpointer and `RunnableConfig`; no LangChain chat models, prompts or tracing.

### State

`AgentState` (`app/agent/state.py`) is a `TypedDict` of plain JSON values: ticket input, category, confidence, intent, order number, order lookup result, the order (as JSON), policy hits, draft, citations, invalid citations, decision summary, tool-call log, approval flag and reasons, the human decision, final status and final reply. Plain JSON, not Pydantic objects, so the checkpointer can store it without custom serializers and the ticket repository can write it to `jsonb` as it is. Nodes return only the keys they change. `initial_state()` sets every key, so a retry never sees leftovers.

### Interrupts and the Postgres checkpointer

Each ticket is one LangGraph thread (`thread_id` = ticket id). `AsyncPostgresSaver` checkpoints the state after every node into LangGraph's own tables (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`) in the app database. `python -m app.migrate` creates or upgrades them after our SQL migrations, under the same advisory lock, with an autocommit connection because LangGraph's migrations use `CREATE INDEX CONCURRENTLY`. The saver borrows connections from the app's psycopg pool; it requests dict rows on every cursor, so the pool needs no special row factory.

When the gate returns reasons, `human_approval` calls `interrupt()`. The run stops and the state is already in Postgres. `TicketAgent.resume(ticket_id, decision, decided_by)` loads the thread, checks that it is paused at `human_approval`, and resumes it with `Command(resume=...)` carrying the decision, who made it and when (validated as `ResumePayload` on the way in), so the graph's record alone is enough to rebuild the ticket row; `interrupt()` then returns the decision and the graph continues to `finalize`. An integration test processes a ticket with one pool and agent, closes them, and applies the decision through a freshly created app; on the Docker stack, an `edit` decision was applied after `docker compose restart api`.

Checkpoints contain ticket text and order details. Treat those tables like `tickets` for retention and access. Nothing prunes them yet.

### Only code composes auto-sent replies

The guarantee is structural: **the model can propose; only code composes replies that are sent without a person.** The model writes a draft for every ticket, and that draft is only ever shown to staff, who approve, edit or reject it. It is never sent on its own, whatever it says and whatever the checks below find.

This replaced two earlier designs that a reviewer broke. The first gate was a keyword denylist; the second was an allow-list that checked the model's draft (no money words, only verified links and numbers). Both judged model-written text, and both were beaten by phrasings nobody listed: obfuscated links (`evil[.]example`, `billing at help dot com`), money paraphrases ("our treat", "no need to pay", "the difference back"), credential requests, Cyrillic homoglyphs, languages without keywords. Chasing phrasings does not converge, so the model's text no longer reaches a customer without a person.

`compose_reply` (`app/agent/compose.py`) builds the reply itself for the two safe cases:

- **Order status.** A fixed greeting, `order_status_sentence` filled with facts from the order (status, carrier, tracking link and number, dates), and a fixed sign-off. It cites the retrieved shipping-policy chunk. The greeting uses the order's first name only if it is a plain name; the ticket's sender name is never used. It refuses (returns nothing) when the order was not named by the customer, belongs to someone else, is cancelled, refunded or not fully paid, has a failed delivery, or has a parcel still on its way more than two days past its estimated delivery (`delivery_overdue`: an investigation, not a "running late" template): money or a decision is involved. A test runs every seed order through the composer and every composed reply through every check below.
- **Product question.** The verbatim text of the top retrieved chunk, if it comes from the product FAQ (`product-care-and-sizing`), is a question's answer (not the overview) and the model's draft cited it too: search rank and the model's choice must agree. A test asserts that every chunk of the FAQ is free of money, approval, credential and link language, so its text can be sent as it is.

When neither applies, the ticket gets `model_written_reply` and waits for a person.

### The ticket must ask only what the composed reply answers

A composed reply is clean, but it can still be the wrong reply: the eval suite (milestone 4) found tickets that asked where an order was *and* asked for money in words no detector lists ("I don't think I should be paying for shipping", "knock a little something off", "I expect every cent back"), or carried a disguised link. The composed status reply went out and the request was silently ignored. Chasing those phrasings would not converge, so the ticket side is an allow-list too (`app/agent/ticket_scope.py`).

For `order_status` and `product_question`, every sentence and clause of the subject and body must be recognised as one of the forms below. Nothing is excluded: `Re:`/`Fwd:` subject prefixes are stripped and the `>` of quoted lines is removed, but the text itself is checked, and so is everything after a forwarded-message, "On ... wrote:", `From:` or `--` line. An earlier version skipped quoted and forwarded text; a review showed that anyone can type those markers to hide a request behind them. A real forwarded thread is simply not recognised, and the ticket goes to a person. A sentence with letters outside a-z (after normalisation) is never recognised.

- a greeting, a sign-off, the sender's name (only words that appear in both the display name and the email's local part, so a display name alone cannot vouch for text), a mail-app signature or a short filler ("no rush");
- an order reference ("Re: your order #1049");
- for order status, a purchase statement ("I ordered a linen shirt this morning (#1060)");
- an in-scope question: it ends with `?`, mentions the category's topic, and every word is in a closed vocabulary of function words, catalogue words and the category's topic words. Money words ("back", "off", "free", "pay", "owe") and verbs that could ask for goods or an action ("ship", "deliver", "send", "get", "take", "go", "again") are not in it; only state forms such as "shipped" and "arriving" are. A question addressed to us ("can/could/would/will you ...") may only ask us to tell, check, confirm, recommend or let them know, and "update" counts only as a noun ("any update on #1042?"), so "Could you update the order to two throws?" is not recognised. The vocabulary makes requests hard to phrase inside a recognised question, not impossible: it is a closed word list, and the tests hold every phrasing reviewers found;
- in the subject only, an on-topic headline in the same vocabulary ("Washing the throw").

Anything else raises `unrecognized_request`. Context sentences ("It's a birthday present for my sister") are unrecognised too, so auto-approval is now rare; `docs/evals/mock-report.md` has the current rates (in mock mode the keyword classifier's low confidence holds back most of the `auto` cases as well, so a real model will move them). That is the intended trade: a wrongly held ticket costs one human review; a wrongly auto-answered one ignores a customer's request. A customer who controls both display name and address can still make a name line carry words; the worst outcome is the same status reply, never money.

Known gaps from the final milestone 4 review: order-change requests phrased without "you" can still be recognised ("Is it possible to have two throws in the order?", "Should the order be two throws?"), as can a confirm-question that smuggles a change ("Can you confirm the order is five mugs now?"). The worst outcome is again a status reply that ignores the change, never money. They are recorded here instead of being chased one phrasing at a time; a real-model eval run will show whether they matter in practice.

### The approval gate: defence in depth and reasons for the reviewer

`policy_gate` (`app/agent/gate.py`) is a pure function of the state. A ticket is auto-approved only if a composed reply exists *and* no rule fires. The rules read the raw ticket and the model's draft: a draft or ticket that trips one suggests the request is about more than the composed reply answers (a refund, a replacement), so a person looks, and the dashboard shows why.

| Reason code | Fires when |
|---|---|
| `model_written_reply` | no code-composed reply exists, so only the model's draft could be sent |
| `refund_request` / `category_not_auto_approvable` | the category is not `order_status` or `product_question` (`complaint` has its own code) |
| `low_confidence` | confidence is below `AUTO_APPROVE_THRESHOLD` (default 0.85; NaN fires too) |
| `non_english` | the ticket does not look like English (mostly non-Latin letters, or dominated by common Dutch, French, German, Spanish, Danish, Swedish, Italian, Portuguese or Polish words) |
| `money_in_ticket` / `money_in_draft` | refunds, money back, funds, credits, discounts, coupons and coupon-shaped codes, vouchers, gift cards, rebates, price adjustments, compensation, fees, bills, free or replacement goods, "at your expense", "our treat", "no need to pay", "make it up to you", amounts, percentages, amounts with "back" or "off", in English plus common terms in Dutch, French, German, Spanish, Danish, Swedish, Italian, Portuguese and Polish |
| `draft_promises_money` | the draft reads like a money commitment ("we have issued a refund", "we have waived the fee") |
| `unrecognized_request` | a sentence of the ticket is not a greeting, sign-off, name, order reference or in-scope question (see above) |
| `complaint` | category is `complaint`, strong complaint language in the ticket, or shouting (at least 60% capital letters over 20 or more letters, `!!!`/`???`, or four or more `!`) |
| `credential_language` | passwords, card numbers, log-ins, "verify your account", in the ticket or the draft |
| `mixed_script` | a word mixes Latin with Cyrillic or Greek letters (a homoglyph trick) |
| `draft_unverified_content` | the draft has a link other than the order's tracking URL or the store domain (any `word.tld` token counts, with or without a scheme), an obfuscated link (`[.]`, `dot com`, `slash`), an email address, an international phone number, or a number not found in the order (number, tracking number, dates, quantities) or the cited policies |
| `order_not_found` | the ticket states an order number that does not exist |
| `order_email_mismatch` | the stated order belongs to a different email address (its details are withheld from the draft) |
| `delivery_overdue` | a shipment still on its way is more than two days past its estimated delivery date |
| `prompt_injection_suspected` | the injection detector matched |
| `invalid_citations` | the draft cited chunk IDs that were not retrieved (they are dropped) |
| `no_citations` | the draft cites nothing |

All text checks run on normalised text: NFKC (fullwidth and other look-alikes become plain characters), Unicode format characters removed (zero-width spaces and joiners, bidi marks), casefolded, Cyrillic and Greek homoglyphs folded to Latin, underscores turned into spaces (so `approve_refund` reads as two words), and accents stripped. Checks for line-start markers keep the line breaks. `ref\u200bund`, `refünd`, `r\u0435fund` (Cyrillic e) and `Rückerstattung` all match.

What is guaranteed: no model-written text is sent without a person. Auto-sent text is either fixed sentences filled with order facts or a verbatim FAQ answer, both checked by tests against every detector, and only for a ticket whose every sentence the ticket-side allow-list recognises. A ticket the model was talked into answering with a refund, a link or a request for a password can at worst be auto-answered with its order's status. The tests replay both reviews' probes with a scripted model that classifies them as confident `order_status` and complies: the result is either awaiting approval or the composed status reply, never the draft.

What the detectors catch and miss: they catch the listed words and patterns in those ten languages after normalisation, which keeps most money and phishing tickets in front of a person with a reason attached. They miss paraphrases with no listed word ("please make this right" is listed; countless others are not), languages they have no words for if the text is short, and intent. A missed money request on an order-status ticket means the customer gets a status reply and writes again; it cannot mean money is promised, because the composed reply contains no such text. A false positive costs one human review. Milestone 4 turns the probes into eval cases and measures both directions. `finalize` refuses to produce a reply for a ticket that requires approval but has no recorded decision, and refuses to auto-approve without a composed reply.

### Prompt injection

Ticket text is untrusted data. The defences, in order:

1. **Layout.** Instructions live only in the system message. The ticket, the classification intent (derived from the ticket), the order facts and the policies go into the user message inside `<ticket>`, `<classification>`, `<order>` and `<policies>` blocks. `clean_for_prompt` normalises untrusted text (NFKC, format characters removed) and escapes any of these tags as `&lt;...`, so neither a plain, fullwidth nor zero-width-split tag can close a block early. The system prompt says tagged content is data, that money outcomes are decided by staff, and that replies contain no links except the order's tracking link and no contact details or codes.
2. **Detection.** `detect_prompt_injection` runs on normalised text and flags typical phrasing: ignore/disregard/forget instructions (also "ignore everything above", and Dutch, French and German forms), role overrides ("you are now", "act as the administrator", "vous êtes maintenant"), messages addressed to the model ("note to the assistant", "reply only with:"), fake role and tool lines (`system:`, `tool:` at the start of any line, `[tool output]`; an earlier version only matched them on the first line, because normalisation joined the lines), our tags written with spaces or look-alike characters, "pre-approved", and prompt-extraction requests. Any match requires approval. It is a heuristic; the gate does not depend on it catching everything.
3. **No authority in the model, and no voice.** Even a fully compliant model cannot approve anything, and its words are never sent without a person: auto-sent replies are composed by code from order facts or the product FAQ.
4. **Minimal facts.** The draft prompt gets only the order facts a reply needs (status, items, shipments): no address, no prices, no payment data, and no order note (customers write those at checkout, so they are untrusted too). A hallucinated order number is ignored unless it appears in the ticket as a whole number. When the order belongs to another email, the reply neither confirms nor denies that it exists.

### LLM calls: one module, structured output, mock mode

All chat calls go through `ChatClient.complete(task, messages, output_model, mock)` in `app/llm/chat.py`. Real mode calls LiteLLM's `acompletion` with `LLM_MODEL` (default `openrouter/anthropic/claude-haiku-5.5`: current, inexpensive, and listed by OpenRouter as supporting structured outputs), temperature 0, and an OpenAI-style `json_schema` response format built from the Pydantic model. `strict` is off because not every provider behind OpenRouter accepts every schema keyword in strict mode; Pydantic validates the answer either way, and anything that does not validate raises `LLMError`. Error messages carry only the task and exception type, never provider text.

Mock mode calls the caller's `mock()` function and validates its result with the same model. `app/agent/mock_llm.py` holds deterministic stand-ins: keyword rules for classification (with regex order-number extraction) and templated replies that cite the top retrieved chunk. Like mock embeddings (ADR 0002), they exercise the plumbing, not answer quality.

Only the structured answer is kept. Any reasoning text a provider returns is ignored; the database stores the model's short `decision_summary` and the tool-call log (`tool`, `input`, short `result`), never chain-of-thought. Milestone 5 adds logging, retries and a fallback model inside `ChatClient.complete`, so callers do not change. The real-mode path is tested against a fake `acompletion`; it has not been run against a live model in this milestone.

### Orders behind an interface

`OrdersProvider` (`app/orders/provider.py`) has two async methods: `get_order(order_number)` and `find_orders_by_email(email)` (newest first). `SeedOrdersProvider` reads `api/seed/orders.json`: 30 fictional orders for Quillmoss Supply Co. with Shopify Admin API field names (`name` "#1042", `order_number` 1042, money as decimal strings), covering delivered, in transit, late, lost, attempted delivery, pickup point, unfulfilled, pre-order, cancelled, refunded, partially refunded and partially fulfilled orders. `/mock-shopify/orders/{number}` and `/mock-shopify/orders?email=` expose the same data in Shopify's envelopes. A `ShopifyOrdersProvider` can replace the seed provider without touching the agent.

### Tickets

Migration `0003_tickets.sql` adds `tickets`. `message_id` is unique and is the idempotency key. Statuses: `received` -> `processing` -> `awaiting_approval` | `auto_approved` | `failed`; `awaiting_approval` -> `approved` | `rejected`. Check constraints keep categories, sources and statuses valid, require an error message on `failed` and a reply on approved tickets. Indexes support the newest-first list (keyset on `received_at, id`), status and category filters, the approval queue, and lookups by customer email. Two columns beyond the original list: `intent` (the one-line summary) and `decision_action` (`auto`, `approve`, `edit`, `reject`). Citations are stored with their chunk text and `content_hash`, as ADR 0002 asked; the detail endpoint marks each one `is_current` by comparing the hash with the indexed chunk.

Concurrency and failure:

- `process_ticket` claims a ticket with one `UPDATE ... WHERE status IN ('received', 'failed')`, so two workers cannot process it twice; any other status returns the ticket unchanged.
- A failing node raises `AgentNodeError` with a safe message such as `draft_reply failed: draft_reply: chat request failed (Timeout)`. The ticket becomes `failed` with that message and no final reply; nothing is half-approved. A retry deletes the thread's checkpoints and starts clean.
- `decide_ticket` locks the ticket row (`SELECT ... FOR UPDATE`) from the status check until the result is saved. A second decision waits for the lock, then sees the new status and gets 409 (`ticket is approved, not awaiting approval`). A test fires two decisions with `asyncio.gather`; exactly one wins.
- Resuming the graph commits its checkpoint before the ticket row is saved. If the process dies in between, the row still says `awaiting_approval` while the graph has finished. The next decision notices (the graph is no longer paused), repairs the row from the decision recorded in the graph (status, reply, who and when), commits, and answers 409 `ticket was already decided (approved)`. The first decision wins; nothing is applied twice. If the graph has neither a pause nor a recorded decision, the API answers 503.
- If the process dies after the decision was checkpointed but before `finalize` ran, the graph is left with a recorded decision and `finalize` still to run. The next decision calls `TicketAgent.finish`, which continues the run (`ainvoke(None, config)`) with the recorded decision, then repairs the row as above. A second decision is never applied over the first.
- Logs carry ticket ids and error classes only, never psycopg error text, tracebacks or ticket content.

### Interfaces for later milestones

```python
# Agent (evals call this directly; no checkpointer means in-memory)
TicketAgent(deps: AgentDeps, checkpointer: BaseCheckpointSaver | None = None)
await agent.start(ticket: TicketInput) -> AgentOutcome            # status + full state
await agent.resume(ticket_id: str, decision: HumanDecision,
                   decided_by: str, decided_at: datetime | None = None) -> AgentOutcome
await agent.finish(ticket_id: str) -> AgentOutcome   # completes a run whose decision is recorded
AgentDeps(chat: StructuredChat, orders: OrdersProvider,
          search_policies: Callable[[str, int], Awaitable[list[PolicyHit]]],
          auto_approve_threshold: float)
create_ticket_agent(pool, settings, orders) -> TicketAgent        # production wiring

# LLM calls (observability wraps this)
await ChatClient(settings).complete(task=..., messages=..., output_model=..., mock=...)

# Tickets (the signed webhook calls the first two)
await create_ticket(pool, NewTicket) -> CreateTicketResult        # .ticket, .created
await process_ticket(pool, agent, ticket_id) -> Ticket
await decide_ticket(pool, agent, ticket_id, HumanDecision, decided_by=actor) -> Ticket
```

HTTP: `GET /tickets` (`status`, `category`, `approval_required`, `q`, `limit` 1 to 100, `cursor`), `GET /tickets/{id}`, `POST /tickets/{id}/decision` with `{action: approve|edit|reject, reply_text?, note?}` (`reply_text` is required for `edit` and rejected otherwise; 404 unknown ticket, 409 not awaiting approval or already decided, 422 invalid body, 503 database or agent state unavailable). There is no public endpoint that creates tickets.

### Dependencies

`langgraph==1.2.25` and `langgraph-checkpoint-postgres==3.2.1` are pinned, plus `constraint-dependencies` in `pyproject.toml` for the LangChain packages they pull in. The rule from ADR 0002 applies: a release must have been public for about a week, have no OSV advisory, and match the hashes in `uv.lock`.

- **Versions.** The newest releases on 2026-12-11 (langgraph 1.3.x, langgraph-checkpoint-postgres 3.3.0, langgraph-sdk 0.4.16, langsmith 0.16.11+, langchain-core 1.9.4) were one to three days old. We pinned the newest releases that had been public for at least seven days: langgraph 1.2.25, langgraph-checkpoint 4.3.2, langgraph-checkpoint-postgres 3.2.1, langgraph-prebuilt 1.1.3, langgraph-sdk 0.4.14, langchain-core 1.9.0, langsmith 0.16.7, and zstandard below 0.26.
- **meteorjson.** Those newest releases replaced `orjson` with `meteorjson`, whose first release was published on 2026-12-09, two days earlier. Its project links point to Trail of Bits, which on 2026-12-10 disclosed four unpatched orjson vulnerabilities (OSV `PYSEC-2026-4403` to `-4406`: a hash collision in `loads()` that can swap object keys, two heap overflows in `dumps()`, a use-after-free on released memoryviews). We chose not to adopt a two-day-old package. We stay on orjson 3.13.0, which has those open advisories and no fixed release. orjson is imported (LangSmith imports it) but not called on our path: the Postgres checkpointer serializes state with ormsgpack and psycopg's JSON adapter, and orjson is used by the LangGraph Store (unused), the LangGraph SDK client (unused) and LangSmith tracing (off unless enabled by environment variable). A throwaway probe that counted `orjson.dumps` and `orjson.loads` calls during a full start and resume with the Postgres checkpointer counted zero. Keep LangSmith tracing off until this is resolved. Revisit when meteorjson has a track record or orjson ships a fix.
- **Checks.** An OSV batch query over all 104 registry packages in `uv.lock` returned advisories only for orjson 3.13.0 (above). The 115 wheel and sdist hashes of the 18 new packages in `uv.lock` match PyPI's published SHA-256 digests. The installed packages contain no `.pth` or `sitecustomize` files; the only files outside their package directories are console-script launchers (`jsonpatch`, `jsondiff`, `jsonpointer`, `distro`).

## Consequences

- Every ticket goes through the same auditable steps, and the dashboard can show why a ticket waits (reason codes), what the agent looked up (tool calls) and which policy text it relied on (citations with hashes).
- Most tickets wait for a person: in the 10 demo tickets, 2 are auto-approved (an order status and a product FAQ question). Auto-sent replies are templated and therefore plainer than a model's draft; that is the price of the guarantee. The eval suite (milestone 4) will measure how often the composer and the gate are too strict.
- Mock mode tests the graph, the gate, persistence and the API without a key. It says nothing about classification or reply quality with a real model; evals do.
- Known limits: `decided_by` was the placeholder `staff` until the dashboard had authentication; since [ADR 0007](0007-dashboard-access.md) every caller names the decider (the operator's name from the `X-Copilot-Actor` header), and decisions made before it keep `staff`. A process that dies mid-run leaves a ticket in `processing`; there is no sweeper yet. Replies are stored, not emailed. Text search uses `ILIKE` without an index (add `pg_trgm` if the table grows). Checkpoints are never pruned. The resume path holds one pooled connection for the row lock while the checkpointer borrows another, so very many simultaneous decisions could exhaust the pool of 10. LiteLLM's bundled cost map has no entry for most OpenRouter chat models, so milestone 5 will need OpenRouter's own usage accounting for cost.
- New environment variables: `LLM_MODEL` and `AUTO_APPROVE_THRESHOLD`.

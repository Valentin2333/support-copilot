-- The LLM call log: one row per attempt of every chat and embedding call (retries and
-- fallback attempts included). Never holds prompt or completion text, provider error
-- messages or customer data. See docs/adr/0004-observability-and-resilience.md.

CREATE TABLE llm_calls (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    -- The ticket the call worked on; null for calls outside a ticket (ingest, search
    -- from the API). Cost history stays when a ticket is deleted.
    ticket_id         uuid REFERENCES tickets (id) ON DELETE SET NULL,
    purpose           text NOT NULL CHECK (purpose IN ('classify', 'draft', 'judge', 'embed', 'other')),
    model_requested   text NOT NULL,          -- the LiteLLM model name we asked for
    model_used        text,                   -- the model the provider says answered
    provider          text,                   -- 'openrouter', or 'mock'

    prompt_tokens     integer CHECK (prompt_tokens >= 0),
    completion_tokens integer CHECK (completion_tokens >= 0),
    total_tokens      integer CHECK (total_tokens >= 0),
    -- True when the counts are estimates (mock mode: characters / 4), not provider counts.
    tokens_estimated  boolean NOT NULL DEFAULT false,
    -- Null when nobody knows the price: never a guessed zero.
    cost_usd          numeric(14, 8) CHECK (cost_usd >= 0),
    cost_source       text CHECK (cost_source IN ('provider', 'price_map', 'mock')),

    latency_ms        integer NOT NULL CHECK (latency_ms >= 0),
    status            text NOT NULL CHECK (status IN ('ok', 'error', 'timeout')),
    error_type        text CHECK (length(error_type) <= 100),  -- exception class name only
    attempt           smallint NOT NULL DEFAULT 1 CHECK (attempt >= 1),
    fallback_used     boolean NOT NULL DEFAULT false,
    is_mock           boolean NOT NULL DEFAULT false,
    created_at        timestamptz NOT NULL DEFAULT now(),

    CHECK ((status = 'ok') = (error_type IS NULL)),
    CHECK ((cost_usd IS NULL) = (cost_source IS NULL))
);

-- /stats: every query filters on a time window.
CREATE INDEX llm_calls_created_idx ON llm_calls (created_at);
-- Ticket detail (usage summary) and the ticket list (cost per ticket).
CREATE INDEX llm_calls_ticket_idx ON llm_calls (ticket_id) WHERE ticket_id IS NOT NULL;
-- The ticket side of /stats filters on received_at, which tickets_received_idx serves.

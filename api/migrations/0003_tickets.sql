-- Support tickets and the agent's results. One row per incoming customer email.
-- The agent's paused state lives in LangGraph's checkpoint tables (thread_id = tickets.id);
-- this table holds what the API and dashboard read. See docs/adr/0003-why-langgraph.md.

CREATE TABLE tickets (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    -- The email's Message-ID (or the caller's own key): creating the same ticket twice
    -- returns the first one instead of inserting a duplicate.
    message_id       text NOT NULL UNIQUE CHECK (length(message_id) BETWEEN 1 AND 255),
    customer_email   text NOT NULL,
    customer_name    text,
    subject          text NOT NULL,
    body             text NOT NULL,
    source           text NOT NULL CHECK (source IN ('demo', 'n8n', 'test_form', 'eval')),
    received_at      timestamptz NOT NULL,

    status           text NOT NULL DEFAULT 'received' CHECK (status IN (
                         'received', 'processing', 'awaiting_approval', 'auto_approved',
                         'approved', 'rejected', 'failed')),

    -- Filled in by the agent.
    category         text CHECK (category IN (
                         'order_status', 'refund', 'return', 'product_question',
                         'complaint', 'other')),
    confidence       double precision CHECK (confidence BETWEEN 0 AND 1),
    intent           text,                    -- one-line summary of what the customer wants
    order_number     text,                    -- digits only, e.g. '1042'
    order_snapshot   jsonb,                   -- the order as the agent saw it
    citations        jsonb NOT NULL DEFAULT '[]',  -- cited chunks: id, hash, title, heading, text
    tool_calls       jsonb NOT NULL DEFAULT '[]',  -- [{tool, input, result}]
    decision_summary text,                    -- the model's short summary; never chain-of-thought
    draft_reply      text,
    final_reply      text,                    -- what may be sent; null until approved
    approval_required boolean,
    approval_reasons jsonb NOT NULL DEFAULT '[]',  -- reason codes from the policy gate

    -- The decision: by the policy gate ('auto') or by a person.
    decision_action  text CHECK (decision_action IN ('auto', 'approve', 'edit', 'reject')),
    decided_by       text,
    decided_at       timestamptz,
    decision_note    text,
    error            text,                    -- safe, short message when status = 'failed'

    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now(),

    CHECK (status <> 'failed' OR error IS NOT NULL),
    CHECK (status NOT IN ('auto_approved', 'approved') OR final_reply IS NOT NULL)
);

-- The list endpoint: newest first, optionally filtered, keyset-paginated on (received_at, id).
CREATE INDEX tickets_received_idx ON tickets (received_at DESC, id DESC);
CREATE INDEX tickets_status_received_idx ON tickets (status, received_at DESC, id DESC);
CREATE INDEX tickets_category_received_idx ON tickets (category, received_at DESC, id DESC);
-- The approval queue is the dashboard's main view and stays small.
CREATE INDEX tickets_awaiting_approval_idx ON tickets (received_at DESC, id DESC)
    WHERE status = 'awaiting_approval';
-- All tickets from one customer.
CREATE INDEX tickets_customer_email_idx ON tickets (lower(customer_email));
-- Text search uses ILIKE '%...%' on subject and email, which these indexes cannot serve.
-- Fine at this size; add pg_trgm GIN indexes if the table grows large.

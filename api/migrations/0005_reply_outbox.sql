-- Reply delivery: the outbox. The API decides what is sent and to whom; n8n claims
-- pending replies (POST /outbox/claim), sends them and reports each result
-- (POST /outbox/{id}/result). See docs/adr/0005-signed-intake-and-outbox.md.
--
--   none    nothing to send (not decided yet, rejected, failed, or not an email ticket)
--   pending approved (by the policy gate or a person) and waiting for the sender
--   sending claimed by a sender under reply_claim_id; never reclaimed automatically,
--           so a reply is sent at most once (a person can retry after 15 minutes)
--   sent    the sender reported success
--   failed  the sender reported an error (reply_error); a person can retry
--
-- A ticket becomes 'pending' in the same UPDATE that records its approval (see
-- app/tickets/service.py), never through a trigger.
--
-- Backfill: every existing row gets 'none', including tickets that are already
-- approved or auto-approved. Those are demo and test data from before the outbox
-- existed; they must never be emailed.

ALTER TABLE tickets
    ADD COLUMN reply_status     text NOT NULL DEFAULT 'none'
                                CHECK (reply_status IN ('none', 'pending', 'sending', 'sent', 'failed')),
    ADD COLUMN reply_claim_id   uuid,         -- the sender's claim; makes claims idempotent
    ADD COLUMN reply_claimed_at timestamptz,
    ADD COLUMN reply_sent_at    timestamptz,
    ADD COLUMN reply_error      text;         -- the sender's short error when 'failed'

ALTER TABLE tickets
    -- Only an approved reply can be sent, and only to a customer who wrote in by email
    -- (source 'n8n'). Test-form replies are shown in the dashboard only; demo and eval
    -- tickets have made-up addresses.
    ADD CONSTRAINT tickets_reply_needs_approval CHECK (
        reply_status = 'none'
        OR (status IN ('auto_approved', 'approved') AND final_reply IS NOT NULL
            AND source = 'n8n')
    ),
    ADD CONSTRAINT tickets_reply_sending_has_claim CHECK (
        reply_status <> 'sending' OR (reply_claim_id IS NOT NULL AND reply_claimed_at IS NOT NULL)
    ),
    ADD CONSTRAINT tickets_reply_sent_has_time CHECK (
        reply_status <> 'sent' OR reply_sent_at IS NOT NULL
    ),
    ADD CONSTRAINT tickets_reply_failed_has_error CHECK (
        reply_status <> 'failed' OR reply_error IS NOT NULL
    );

-- The claim query: pending replies, oldest decision first. Stays small.
CREATE INDEX tickets_reply_pending_idx ON tickets (decided_at, id) WHERE reply_status = 'pending';
-- Repeating a claim returns its batch.
CREATE INDEX tickets_reply_claim_idx ON tickets (reply_claim_id) WHERE reply_claim_id IS NOT NULL;

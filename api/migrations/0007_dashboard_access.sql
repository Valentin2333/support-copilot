-- Milestone 8: dashboard access. See docs/adr/0007-dashboard-access.md.

-- Spend caps on the dashboard's test form (TEST_FORM_MAX_PER_HOUR, TEST_FORM_MAX_PER_DAY)
-- count its tickets of the last hour and the last 24 hours on every submission. They
-- count by created_at (set by the database when the ticket reached the API), never by
-- received_at, which the caller chooses. Partial: n8n tickets are not capped.
CREATE INDEX tickets_test_form_created_idx ON tickets (created_at) WHERE source = 'test_form';

-- Who last put a failed or stuck reply back in the queue (POST /tickets/{id}/reply/retry),
-- and when: the operator name the dashboard sends in X-Copilot-Actor.
ALTER TABLE tickets
    ADD COLUMN reply_retried_by text,
    ADD COLUMN reply_retried_at timestamptz;

-- Who last sent a failed ticket back to the agent (POST /tickets/{id}/reprocess), and when.
ALTER TABLE tickets
    ADD COLUMN reprocessed_by text,
    ADD COLUMN reprocessed_at timestamptz;

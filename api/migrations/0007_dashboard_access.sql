-- Milestone 8: dashboard access. See docs/adr/0007-dashboard-access.md.

-- Every agent run of a test-form ticket: one row when the ticket is created, and one each
-- time it is reprocessed. The spend caps (TEST_FORM_MAX_PER_HOUR, TEST_FORM_MAX_PER_DAY)
-- count these rows over the last hour and the last 24 hours. started_at is set by the
-- database, never by the caller (a ticket's received_at is the caller's to choose).
CREATE TABLE test_form_runs (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ticket_id  uuid NOT NULL REFERENCES tickets (id) ON DELETE CASCADE,
    started_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX test_form_runs_started_idx ON test_form_runs (started_at);

-- Who last put a failed or stuck reply back in the queue (POST /tickets/{id}/reply/retry),
-- and when: the operator name the dashboard sends in X-Copilot-Actor.
ALTER TABLE tickets
    ADD COLUMN reply_retried_by text,
    ADD COLUMN reply_retried_at timestamptz;

-- Who last sent a failed ticket back to the agent (POST /tickets/{id}/reprocess), and when.
ALTER TABLE tickets
    ADD COLUMN reprocessed_by text,
    ADD COLUMN reprocessed_at timestamptz;

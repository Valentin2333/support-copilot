-- Milestone 9: a machine-readable reason for a failed ticket (DESIGN.md G-16, D-49), so the
-- dashboard does not have to match on the text in `error`. See
-- docs/adr/0009-public-demo-safeguards.md.
--
--   llm_budget  the daily LLM budget (LLM_DAILY_BUDGET_USD) was reached before the run
--               could call the model; reprocess the ticket once the budget resets
--   NULL        any other failure, or the ticket is not failed
--
-- Set in the same UPDATE that marks the ticket failed; cleared, like `error`, when a new
-- run of the ticket starts. More reasons can be added by widening the CHECK.
-- Backfill: existing failed tickets get NULL (their cause is only in `error`).

ALTER TABLE tickets
    ADD COLUMN failure_reason text CHECK (failure_reason IN ('llm_budget'));

ALTER TABLE tickets
    ADD CONSTRAINT tickets_failure_reason_only_when_failed CHECK (
        failure_reason IS NULL OR status = 'failed'
    );

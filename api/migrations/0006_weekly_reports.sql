-- Weekly reports: one row per ISO week (Monday 00:00 UTC to the next Monday), built by
-- app/analytics from tickets and llm_calls. Regenerating a week replaces its row.
-- See docs/adr/0006-analytics-and-baseline.md.
--
-- The report holds counts, rates, reason codes, ticket ids and costs only: never ticket
-- text, customer names or email addresses.

CREATE TABLE weekly_reports (
    week_start     date PRIMARY KEY CHECK (extract(isodow FROM week_start) = 1),
    generated_at   timestamptz NOT NULL,
    -- True when the report was generated after the week ended, so its numbers are final.
    -- The nightly job regenerates the current week every night (is_complete = false).
    is_complete    boolean NOT NULL,
    report_version smallint NOT NULL CHECK (report_version >= 1),
    metrics        jsonb NOT NULL,
    markdown       text NOT NULL
);

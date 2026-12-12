-- Weekly reports: one row per ISO week (Monday 00:00 UTC to the next Monday), built by
-- app/analytics from tickets and llm_calls. Regenerating a week replaces its row.
-- See docs/adr/0006-analytics-and-baseline.md.
--
-- The report holds counts, rates, reason codes, ticket ids and costs only: never ticket
-- text, customer names or email addresses.

CREATE TABLE weekly_reports (
    week_start     date PRIMARY KEY CHECK (extract(isodow FROM week_start) = 1),
    generated_at   timestamptz NOT NULL,
    -- False while the week runs and during the grace period after it (REPORT_GRACE_DAYS,
    -- default 7), when late emails and decisions still change the numbers and the
    -- nightly job regenerates the report. True once generated after the grace period:
    -- the report is closed and the job leaves it alone.
    is_complete    boolean NOT NULL,
    -- The shape of `metrics` (app/analytics/models.py REPORT_VERSION). A row of another
    -- version is served without metrics, marked outdated, until it is regenerated.
    report_version smallint NOT NULL CHECK (report_version >= 1),
    metrics        jsonb NOT NULL,
    markdown       text NOT NULL
);

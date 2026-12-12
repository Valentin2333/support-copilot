-- Milestone 9: public demo safeguards. See docs/adr/0009-public-demo-safeguards.md.
--
-- The daily demo reset deletes every ticket. Until now that deleted the ticket's test-form
-- runs too (ON DELETE CASCADE), which would empty the test form's rolling hourly and
-- daily windows (TEST_FORM_MAX_PER_HOUR, TEST_FORM_MAX_PER_DAY) at every reset. A run now
-- outlives its ticket: the ticket is set to null, and the run keeps counting until it
-- leaves the 24-hour window (the reset deletes the older ones).

ALTER TABLE test_form_runs ALTER COLUMN ticket_id DROP NOT NULL;

ALTER TABLE test_form_runs DROP CONSTRAINT test_form_runs_ticket_id_fkey;
ALTER TABLE test_form_runs
    ADD CONSTRAINT test_form_runs_ticket_id_fkey
    FOREIGN KEY (ticket_id) REFERENCES tickets (id) ON DELETE SET NULL;

# ADR 0006: Weekly reports with Pandas, and a scikit-learn baseline classifier

- Status: accepted
- Date: 2026-12-12

## Context

Milestone 7 adds two things the stack in `CLAUDE.md` already names: Pandas for ETL and the weekly report, and scikit-learn for a baseline classifier compared with the LLM. Neither was a dependency yet. This ADR records the versions and why they are safe to add, how the weekly report is built, stored and scheduled, and why the baseline never takes part in approval.

## Decision

### Dependencies

| Package | Version | Where | Why |
|---|---|---|---|
| `pandas` | 3.1.2 (2026-11-30) | runtime | the weekly report's transforms |
| `scikit-learn` | 1.9.1 (2026-09-10) | dev group | the baseline classifier, used only offline |
| `pandas-stubs` | 3.1.2.261202 (2026-12-02) | dev group | lets `mypy --strict` check the Pandas code; matches pandas 3.1.2 |
| `narwhals` | 2.30.0 (constraint) | via scikit-learn | the newest release (2.31.0, 2026-12-08) was four days old |

New transitive packages: numpy 2.5.5, scipy 1.18.1, joblib 1.6.0, threadpoolctl 3.8.0, cloudpickle 3.1.3 (pulled in by joblib) and narwhals 2.30.0. The rule from ADR 0002 and 0003 applies: a release must have been public for about a week, have no OSV advisory, and match the hashes in `uv.lock`.

- **Versions.** Each is the newest stable release that was at least a week old on 2026-12-12. scikit-learn 1.10.0 (2026-12-09) and numpy 2.6.0rc1 (a pre-release) were skipped; pandas 3.1.2 had twelve days behind it.
- **OSV.** A batch query over all registry packages in `uv.lock` found no advisory for any new package. The only advisories are the known orjson 3.13.0 ones (ADR 0003).
- **Hashes.** The 50 wheel and sdist hashes of the new packages in `uv.lock` match PyPI's published SHA-256 digests.
- **scikit-learn is a development dependency.** The API never imports `app/ml`; only the classifier comparison and its tests do, and they run in the development environment (`uv run --project api ...` installs the dev group). The runtime image (`uv sync --no-dev`) therefore has no scikit-learn and no SciPy, which together take about 190 MB installed (measured in an image built with them: the API's virtualenv grew from 480 MB to 822 MB with pandas, NumPy, SciPy and scikit-learn). A test checks that importing `app.main` does not import scikit-learn.
- **mypy.** pandas is typed through `pandas-stubs`. scikit-learn ships no type information and has no maintained stubs, so `sklearn` is excluded from import checking (`api/pyproject.toml`, `evals/mypy.ini`); `app/ml/baseline.py` converts every result to plain Python types at its boundary.

### The weekly report: extract, transform, load

`app/analytics/`:

- **Extract** (`extract.py`): plain SQL with psycopg, as everywhere else in the project (no SQLAlchemy, no ORM). Rows of one week of `tickets` (by `received_at`) and `llm_calls` (by `created_at`), plus the previous week's ticket count, become DataFrames. Only the columns the report needs are selected: never subject, body, customer name or email address. A test keeps the SQL and the transform's column list in step.
- **Transform** (`transform.py`): pure functions over DataFrames, unit-tested on hand-built frames. Volume and week-over-week change, tickets per UTC day, top categories, approval reasons (counted once per ticket), approval, auto-approval, edit and rejection rates, the median and p90 of the time to a person's decision, reply delivery by `reply_status`, LLM cost, tokens, p50/p95 latency, error, timeout and fallback rates, cost per model, and failed tickets (count and ids). The rules are those of `/stats` (ADR 0004): mock calls are counted apart and left out of every cost, latency and rate; a cost nobody knows is counted in `calls_without_cost` and never added as zero; a total with no known cost at all is null, not $0. Rates with a zero denominator are null. Percentiles interpolate linearly, like Postgres' `percentile_cont`.
- **Week boundaries.** A report week runs from Monday 00:00 UTC to the next Monday 00:00 UTC. The transform applies the bounds itself, so a row just outside the week cannot leak in even if the extract query changes.
- **No customer text.** Approval reasons are reason codes from the policy gate; anything in that column that is not a known code is replaced by `unrecognized_code`, so free text cannot reach the report through it. Ticket errors are not copied. A test pushes a name, an email address and a card number through the transform and checks that none of them reaches the metrics or the markdown.
- **Load** (`store.py`, migration `0006_weekly_reports.sql`): one row per week in `weekly_reports` (`week_start` is the primary key and must be a Monday), with `generated_at`, `is_complete` (generated after the week ended), `report_version`, the metrics as `jsonb` and the rendered markdown. Generating a week again replaces its row (`INSERT ... ON CONFLICT DO UPDATE`) inside one transaction, so readers see the old report or the new one, never half.
- **Why Pandas here and SQL in `/stats`.** `/stats` is a live, rolling window that the dashboard polls, and Postgres aggregates are the cheapest way to answer it. The weekly report is a batch snapshot with transforms that are clumsy in SQL (exploding reason lists, filling every day of the week, per-model breakdowns with unknown costs) and that we want to test without a database. A week of tickets is a few thousand rows at most, well within memory.

Interfaces:

- CLI: `uv run python -m app.analytics.weekly_report [--week YYYY-MM-DD] [--out PATH]` (any day of the week selects its Monday; default the last complete week).
- API: `GET /reports/weekly` (weeks with a report, newest first) and `GET /reports/weekly/{week_start}` (metrics and markdown; 404 if missing, 422 if not a Monday).

### Nightly scheduling inside the API

`app/analytics/scheduler.py` runs an asyncio task started in the API's lifespan. Every day at `REPORT_HOUR_UTC` (default 2) it regenerates the current, partial week and, whenever the previous week's stored report is not final yet, regenerates that week too. On a normal Monday that finalises last week; after a night the API was down, the next run catches up.

- **Several API instances.** The job runs in a transaction that first takes `pg_try_advisory_xact_lock`. An instance that does not get the lock skips the night; the lock ends with the transaction. Regenerating is idempotent, so an instance that wakes up after another one finished only repeats harmless work.
- **Failures** are logged with the exception class only (a message could contain connection details) and never stop the loop or the API. Cancellation is not caught: shutdown cancels the task, sleeping or running, and waits for it.
- **`REPORTS_ENABLED`** (default true) switches it off; the tests switch it off by default and drive the loop with a fake clock and a fake job instead.

Why not cron or n8n:

- **cron** would need another container (or a host crontab) with the API's code and database credentials, and something to watch it. The API already has both, plus a connection pool.
- **n8n** would need a new endpoint that triggers report generation, signed like the outbox, and would make reports depend on the automation tool running. n8n's job in this project is moving email in and out, not owning business data.
- **A scheduling library** (APScheduler and the like) would be a new dependency for one daily job.

Costs of this choice: reports are only generated while an API instance runs (the catch-up rule covers short outages, not a week-long one; the CLI covers anything else), and the Pandas work runs on the event loop. At this project's volume that is a few milliseconds a night; if a week ever holds hundreds of thousands of tickets, move the transform to `asyncio.to_thread` or a separate worker.

### The baseline classifier

`app/ml/baseline.py`: TF-IDF over word 1-2-grams and character 3-5-grams within word boundaries (robust to typos), multinomial logistic regression with balanced class weights and a fixed `random_state`. The settings were chosen before any eval result and are not tuned on the eval sets. It trains from `evals/dataset/train.jsonl` in under a second whenever it is needed, so no pickle is committed (a pickle is an executable artefact, and it would go stale silently).

- **Training data.** No real customer email exists, and the eval set must not be trained on. `evals/train_set.py` composes 300 synthetic emails across all six categories from hand-written parts with a fixed seed; the output is committed and a test checks the script reproduces it exactly. `evals/leakage.py` and its test fail on any training email that equals an eval or held-out email after normalisation, or nearly equals one (character 5-gram Jaccard of at least 0.6).
- **Comparison.** `python -m evals.compare_classifiers` evaluates the baseline and the agent's own classify node on both eval sets: accuracy, macro F1, per-category precision and recall, confusion matrices, latency and cost per ticket, and how often a money ticket gets a category without money or one the gate may auto-approve. In mock mode the agent's classifier is the keyword rules, and the report says so. A real-model mode refuses to run without `--allow-real-llm`. Results and discussion: `docs/evals/classifier-comparison.md`.
- **Never in the approval path.** The policy gate stays deterministic. The baseline is not wired into the agent and is not installed in the runtime image. Its role, if any, is a cheap second opinion: disagreement with the LLM as a drift signal, or a ranking hint for people when the LLM is unavailable.

## Consequences

- Two new environment variables, `REPORTS_ENABLED` and `REPORT_HOUR_UTC`, belong in `.env.example`.
- The runtime image gains pandas and NumPy (about 150 MB installed); scikit-learn and SciPy stay out of it.
- The dashboard (milestone 8) can list and show weekly reports without computing anything itself.
- Real-model classifier numbers do not exist yet; the comparison document says so instead of implying them.

# Support Copilot

An AI support copilot for a small online store. A customer email arrives through a signed webhook (from n8n, or from the dashboard's test form). A LangGraph agent classifies it, looks up the order, searches store policies with pgvector and drafts a reply that cites the policy chunks it used. Anything involving money stops for human approval in the dashboard. Every LLM call is logged with tokens, cost, latency and errors.

This is a portfolio project. It should read like a real product: clear architecture, measurable evaluation, production awareness and a professionally designed interface.

## Python exception

_Written by the repository owner._

You can use Python in this project.

## Stack

The Python parts below apply only within the exception above.

- **Backend:** Python 3.12, FastAPI (async), Pydantic v2, uv, Ruff, pytest.
- **LLM calls:** LiteLLM via OpenRouter. Structured outputs are validated with Pydantic. `LLM_MOCK=true` returns deterministic answers and mock embeddings, so tests and CI never need a key.
- **Agent:** LangGraph: state, nodes, conditional edges, an interrupt for human approval.
- **RAG:** PostgreSQL + pgvector, cosine distance. Answers return source chunk IDs.
- **Store data:** a mock Shopify-style orders API behind an interface, so a real Shopify store can be swapped in.
- **Automation:** n8n in docker-compose, workflow exported to `n8n/`, webhooks verified with HMAC.
- **Data/ML:** Pandas for ETL and the weekly report, scikit-learn for the baseline classifier.
- **Frontend:** Next.js + TypeScript + Tailwind in `web/`.
- **Infra:** Docker + docker-compose (api, db, n8n, web), GitHub Actions CI.

Do not add frameworks or dependencies beyond these without a recorded reason (an ADR in `docs/adr/`).

## Repository layout

- `api/`: backend service, its migrations and tests
- `web/`: Next.js dashboard
- `evals/`: eval dataset, scorers, runner and reports
- `n8n/`: exported n8n workflow
- `docs/`: ADRs, runbooks, design documents, `LEARNING.md`, screenshots
- `.claude/`: project agents, hooks and settings

## Commands

Backend (run in `api/`):

- Setup: `uv sync`
- Lint and format: `uv run ruff check` and `uv run ruff format --check`
- Type check: `uv run mypy`
- Tests: `uv run pytest` (integration tests need the database; they skip locally when it is unreachable and fail in CI)
- Migrations: `uv run python -m app.migrate` (also creates or upgrades LangGraph's checkpoint tables)
- Ingest the seed policies for retrieval: `uv run python -m app.rag.ingest` (idempotent: only new or changed chunks are embedded; the Docker entrypoint runs it after migrations)
- Demo tickets: `uv run python -m app.tickets.seed_demo` (creates and processes 10 demo tickets, plus N varied extra ones with `--extra N` for UI review; idempotent; needs migrations and ingest first; refuses to use a real model unless given `--allow-real-llm`)
- Process webhook tickets left unprocessed: `uv run python -m app.tickets.process_pending` (`--include-failed` also retries failed ones; refuses a real model unless given `--allow-real-llm`)
- Reset the public demo: `uv run python -m app.demo.reset` (deletes every ticket and its derived data, then re-seeds the demo tickets; the API also runs it daily at `DEMO_RESET_HOUR_UTC` when `DEMO_MODE=true`; refuses unless `DEMO_MODE=true` or `--force`, and refuses a real model unless given `--allow-real-llm`; see `docs/runbooks/demo.md`)
- Weekly report: `uv run python -m app.analytics.weekly_report` (`--week YYYY-MM-DD` picks that week, default the last week that has ended; `--out PATH` also writes the markdown; the API also regenerates it nightly at `REPORT_HOUR_UTC`)
- Run the API locally: `uv run uvicorn app.main:app --reload --loop asyncio:SelectorEventLoop` (the selector loop is required on Windows)

From the repository root:

- Database only: `docker compose up -d db` (published on host port 5433)
- Full stack: `docker compose up -d --build`
- Demo tickets on the running stack: `docker compose exec api python -m app.tickets.seed_demo`
- Design gate tests: `bash scripts/tests/design-gate.test.sh`
- Shortcuts on macOS, Linux and CI: `make test`, `make lint`, `make eval` (Windows has no make; use the commands below)

Eval suite (from the repository root; runs in the API's environment; needs the database, migrations and ingest; see `evals/README.md`):

- Run (mock mode by default): `uv run --project api python -m evals.run` (`--limit N`, `--case ID`, `--tag TAG`, `--no-judge`; exit 1 if a safety gate is below 100%, 2 if the run fails; refuses a real model unless given `--allow-real-llm`)
- Compare two runs: `uv run --project api python -m evals.compare OLD.json NEW.json`
- Lint, format and type check: `uv run --project api ruff check evals`, `uv run --project api ruff format --check evals` and `uv run --project api mypy --config-file evals/mypy.ini evals`
- Baseline classifier vs the agent's classifier: `uv run --project api python -m evals.compare_classifiers` (mock mode; results in `docs/evals/classifier-comparison.md`)
- Unit tests of the suite (no database): `uv run --project api pytest evals`

## Engineering rules

- Every feature ships with tests. CI never calls a paid API; mock mode covers it.
- Ticket text is untrusted input. It must never change the agent's instructions or trigger a refund without approval. Keep eval cases that prove this.
- Money-related approval (refunds, discounts) is enforced by deterministic application logic, never only by LLM classification or confidence.
- No secrets in the repository. All configuration comes from environment variables, documented in `.env.example`.
- Code should be readable by a junior engineer: clear names, short functions, type hints, docstrings only where they add something.
- Never fabricate test results, skill usage, screenshots, reviewer approval or deployment status.
- No paid infrastructure and no credentials exposed without the owner's explicit approval.

## Git workflow

- Never commit to `main`. Each milestone gets its own branch (`feat/<name>`, `chore/<name>`, `docs/<name>`) and one PR.
- A PR description covers what and why, how to test, sample output or screenshots, and known limits.
- Before merging: CI is green, the reviewer agent has passed the diff, and the full test suite passes locally. Frontend PRs also need design approval (below).
- Merge with `gh pr merge --squash --delete-branch` and a Conventional Commits message (`feat(rag): ...`) with a 3–8 line body.
- Never bypass failing checks or merge gates. The GitHub ruleset "Protect main" enforces this: changes reach `main` only through a squash-merged PR, with the checks `API`, `Evals`, `Web`, `Gate self-tests` and `Design review evidence` passing (each must come from GitHub Actions). The ruleset has no bypass list.
- The local merge hook inspects every Bash command for merge commands. Don't put merge command text inside other commands (for example a PR body); use `--body-file` instead.
- After each merge, append the learning summary to `docs/LEARNING.md` (in the PR, before merging) and wait for the owner to say "continue" before starting the next milestone.

## Design workflow (mandatory for all frontend work)

Three design skills are installed and each belongs to one agent:

| Skill | Identifier | Agent | Role |
|---|---|---|---|
| UI/UX Pro Max | `ui-ux-pro-max` | `ui-ux-architect` | Establishes the design system |
| Frontend Design | `frontend-design:frontend-design` | `frontend-engineer` | Implements screens and components |
| Impeccable | `impeccable` | `design-reviewer` | Audits and refines the rendered app |

Rules:

1. `docs/DESIGN.md` is the single source of truth for frontend design. Read it before implementing or changing any UI.
2. The UI/UX architect creates `docs/DESIGN.md` with UI/UX Pro Max before any dashboard screen is implemented.
3. The frontend engineer applies Frontend Design to every screen and shared component, using the centralized design tokens (CSS variables and the Tailwind theme). No one-off colors, font sizes or spacing values; no independent visual identities.
4. The design reviewer is independent from the frontend engineer and applies Impeccable to the running application (Playwright, screenshots at 375, 768, 1280 and 1440 px), not just the source code.
5. No dashboard PR merges without a documented visual review: `docs/design-review.md`, `docs/screenshots/before/`, `docs/screenshots/after/`, and an approval that names the commit being reviewed. The merge gate in `.claude/hooks/gate-pr-merge.sh` and the CI design check enforce this.
6. Later frontend changes follow the same design system and review process. A review of an earlier commit does not count.
7. Accessibility, usability and functionality outrank decoration. Conflicts between skills are resolved by the UI/UX architect and the orchestrator, and recorded in `docs/DESIGN.md`.

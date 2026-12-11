# ADR 0001: Stack choices

- Status: accepted
- Date: 2026-12-11

## Context

Support Copilot is a portfolio project for AI-engineer roles: an AI support copilot for a small online store. It has to show an agent with tools, retrieval with citations, human approval for anything involving money, evaluation, observability and a polished dashboard, and it has to run locally with one command and in CI without paid API calls.

The organization's default stack is TypeScript. The repository owner recorded an exception in `CLAUDE.md` that allows Python in this project, because the Python AI ecosystem is the skill being demonstrated.

## Decision

| Area | Choice | Why |
|---|---|---|
| Backend | Python 3.12, FastAPI (async), Pydantic v2 | The standard Python API stack; Pydantic models double as the contract for structured LLM output. |
| Tooling | uv, Ruff, mypy, pytest | uv gives fast, locked, reproducible installs; Ruff replaces several linters and the formatter; mypy catches contract drift between modules. |
| Database | PostgreSQL 17 + pgvector, async psycopg 3, plain SQL migrations | One database for app data and vectors. Raw SQL with no ORM keeps queries visible and easy to explain; a tiny migration runner avoids Alembic and SQLAlchemy. |
| LLM access | LiteLLM via OpenRouter | One interface to many models, with token and cost accounting and callbacks for logging. The model is set by environment variable. |
| Mock mode | `LLM_MOCK=true` | Deterministic answers and embeddings so tests and CI never need a key or spend money. |
| Agent | LangGraph | Explicit state, nodes and conditional edges, plus interrupts for human approval. Detailed reasoning in a later ADR (milestone 3). |
| Store data | Mock Shopify-style orders API behind an interface | Realistic tool calls now; a real Shopify dev store can be swapped in later. |
| Automation | n8n in docker-compose | Visual, exportable intake workflow with retries and an error branch; HMAC-signed webhooks. |
| Data and ML | Pandas, scikit-learn | Weekly report and a TF-IDF + logistic regression baseline to compare against the LLM on accuracy, cost and latency. |
| Frontend | Next.js + TypeScript + Tailwind | Fits the org's TypeScript default; app router; design tokens as CSS variables plus a Tailwind theme. |
| Infra | Docker, docker-compose, GitHub Actions | One-command local stack; CI runs lint, type checks, tests and the design gate. |
| Supporting libraries | uvicorn, pydantic-settings, psycopg 3 + psycopg-pool, pytest-asyncio, httpx2 | ASGI server; typed settings from environment variables; async Postgres driver with a connection pool; async tests; the HTTP client Starlette's TestClient now expects (plain httpx is deprecated there). |

## Consequences

- Two languages in one repository: Python for the backend, evals and analytics; TypeScript for the dashboard. Each has its own toolchain and CI job.
- psycopg's async mode cannot use Windows' default Proactor event loop, so local runs on Windows pass `--loop asyncio:SelectorEventLoop` to uvicorn and the tests set the selector policy. Docker and Linux are unaffected.
- The database container is published on host port 5433 by default, so it does not collide with a locally installed PostgreSQL on 5432.
- No ORM means migrations and queries are hand-written SQL; that is intentional and kept small.
- Anything that needs a real model (evals against a live model, the deployed demo) is opt-in through environment variables and never runs in CI.
- New frameworks or dependencies beyond this list need their own ADR.

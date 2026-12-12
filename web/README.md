# Support Copilot dashboard (`web/`)

The operator dashboard: inbox, ticket review with the approval slip, stats, weekly reports and the test email form. Next.js 16 (app router), React 19, TypeScript, Tailwind 4. The design system is `docs/DESIGN.md`; the architecture is `docs/adr/0008-dashboard-frontend.md`.

Before changing anything here, read `CLAUDE.md` ("Design workflow") and `docs/DESIGN.md`. All styling comes from the tokens in `app/globals.css`. Frontend changes cannot merge without a current design review; see `scripts/design-gate.sh`.

Browsers never call the API. The Next.js server is a backend for the frontend (ADR 0007): it signs operators in, keeps their sessions, and calls the API from the server with the dashboard's token.

## Configuration

All configuration comes from environment variables. None of them reaches the browser (there is no `NEXT_PUBLIC_` variable). The dashboard refuses to work, with a clear message, when one is missing or too short.

| Variable | Required | What it is |
|---|---|---|
| `DASHBOARD_API_URL` | no (default `http://127.0.0.1:8000`) | The API's base URL as the dashboard's server sees it. `http://api:8000` in docker-compose. |
| `DASHBOARD_API_TOKEN` | yes | Bearer token for the API's dashboard endpoints. At least 32 characters; the same value as the API's `DASHBOARD_API_TOKEN`, and different from every signing secret. |
| `TEST_FORM_SECRET` | yes, for the test form | Signs `POST /webhooks/test-form` (HMAC-SHA256, ADR 0005's scheme). At least 32 characters; the same value as the API's. The dashboard never holds n8n's `WEBHOOK_SECRET` or `OUTBOX_SECRET`. |
| `DASHBOARD_PASSWORD` | yes | The team password for signing in. At least 12 characters. Compared in constant time. |
| `SESSION_SECRET` | yes | Signs the session cookie (HMAC-SHA256). At least 32 random characters. Changing it signs everyone out. |
| `DEMO_MODE` | no (default `false`) | `true` on a public demo: shows the demo banner, and the password on the sign-in page only when the API's `GET /dashboard/config` also reports `demo_mode: true` (an unreadable config shows no password). Banner and approval copy follow the API's values (DESIGN D-49). Never on a real store. |
| `TRUSTED_PROXY_HOPS` | no (default `0`) | How many reverse proxies you run in front of the dashboard, each appending the client address it saw to `X-Forwarded-For` (0 to 5). `0`: the header is ignored and per-client rate limits act as overall limits. Set it only when the proxy overwrites or appends the header; otherwise clients choose their own address. |

Generate secrets with `openssl rand -hex 32`. Put them in the repository root `.env` (see `.env.example`) for docker-compose, which passes only these variables to the `web` service.

## Commands

Run in `web/` with Node 24 and pnpm (`corepack enable`):

| Command | What it does |
|---|---|
| `pnpm install --frozen-lockfile` | Install exactly the locked dependencies |
| `pnpm dev` | Dev server on http://127.0.0.1:3000 |
| `pnpm check` | Biome: lint and format check (`pnpm format` fixes) |
| `pnpm typecheck` | `tsc --noEmit` |
| `pnpm test` | Unit tests (vitest): session tokens, webhook signing against the Python signer's vectors, rate limiter, display names, formatting, the test form's validation, reply delivery states, and the zod schemas against captured API responses |
| `pnpm build` | Production build (`output: "standalone"`, used by `web/Dockerfile`) |
| `pnpm e2e` | Browser tests (Playwright); needs the running stack, below |

CI runs everything except the browser tests (job "Web" in `.github/workflows/ci.yml`).

## End-to-end tests

The Playwright suite runs against a real API and database, so it covers the BFF, the session, the signed test form and the outbox for real. It changes tickets, so use a development database.

1. Start the database: `docker compose up -d db` (from the repository root).
2. In one shell, export the same throwaway values for the API and the dashboard (never commit them):

   ```bash
   export LLM_MOCK=true
   export DASHBOARD_API_TOKEN=$(openssl rand -hex 24) TEST_FORM_SECRET=$(openssl rand -hex 24)
   export WEBHOOK_SECRET=$(openssl rand -hex 24) OUTBOX_SECRET=$(openssl rand -hex 24)
   export SESSION_SECRET=$(openssl rand -hex 24) DASHBOARD_PASSWORD=e2e-$(openssl rand -hex 8)
   export TEST_FORM_MAX_PER_HOUR=500 TEST_FORM_MAX_PER_DAY=2000
   export DASHBOARD_API_URL=http://127.0.0.1:8100
   ```

3. Start the API from `api/`: `uv run python -m app.migrate`, `uv run python -m app.tickets.seed_demo --extra 60`, then `uv run uvicorn app.main:app --host 127.0.0.1 --port 8100 --loop asyncio:SelectorEventLoop`.
4. Start the dashboard from `web/` in a shell with the same variables: `pnpm dev`.
5. Install the browser once (`pnpm exec playwright install chromium`) and run `pnpm e2e`.

The tests need `WEBHOOK_SECRET` and `OUTBOX_SECRET` only to play n8n's part: they create an email-workflow ticket, approve it in the browser, claim it from the outbox and report a failed send, then retry it in the browser. One test marks a ticket's draft as promising money directly in the database container (`docker exec support-copilot-db-1 psql …`; set `E2E_DB_CONTAINER` and `E2E_DB_NAME` if yours differ), because mock-mode drafts never do and the required checkbox would otherwise go untested.

Only failed sign-ins count toward the sign-in limit, so repeated full runs do not trip it.

Three specs need a differently started stack and skip otherwise; run each on its own (`pnpm e2e tests/e2e/<spec>`), since the rest of the suite expects demo mode off and a mock model:

- `public-demo.spec.ts`: `DEMO_MODE=true` for the API and the dashboard, and `E2E_DEMO=true`. It approves one n8n ticket, which the demo does not email.
- `demo-mismatch.spec.ts`: `DEMO_MODE=true` for the dashboard only, and `E2E_DEMO_MISMATCH=true`. The sign-in page must show no password, and the banner the attention-tone "Demo mode is not confirmed" warning (D-51).
- `budget.spec.ts`: an API with `LLM_MOCK=false`, `LLM_DAILY_BUDGET_USD=0` and a made-up `OPENROUTER_API_KEY`, and `E2E_BUDGET=true`. The budget refuses every real call, so nothing is spent; the spec only reads pages. Start that API only when no ticket is waiting to be processed (`received` or `processing`): its start-up recovery would run them and they would fail on the budget.

## Security notes

- The session is an HttpOnly, SameSite=Lax cookie (`sc_session`), Secure except on plain-HTTP loopback, signed with `SESSION_SECRET`, valid for 12 hours. `proxy.ts` checks it on every route except `/sign-in` and static files; every Server Component, Server Action and route handler checks it again.
- Server Actions keep Next's default Origin check (no `allowedOrigins`). Every input is validated with zod; every API response too.
- Rate limits (sign-in, decisions, test emails, queue reads) are in memory, so they hold for a single dashboard instance. Several replicas would need a shared store.
- Only failed sign-ins count (5 a minute per client address, 30 overall). Per-client limits trust `X-Forwarded-For` only as far as `TRUSTED_PROXY_HOPS` says: your reverse proxy must append the client address (nginx: `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;`) or overwrite the header. With the default `0`, all clients share one budget, so a made-up header cannot bypass a limit. Trade-off: repeated wrong passwords from anyone can keep everybody from signing in for up to a minute; signed-in sessions are not affected.
- Customer and AI text is always rendered as text, never as HTML or markdown. The dashboard shows the agent's decision summary and tool results, never a chain of thought.
- A money-related reply can only be approved through the money dialog; the Server Action checks the ticket again before sending the decision, and the API decides nothing without a person.

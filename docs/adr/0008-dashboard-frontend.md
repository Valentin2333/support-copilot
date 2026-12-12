# ADR 0008: The dashboard frontend: stack, dependencies and the BFF security model

- Status: accepted
- Date: 2026-12-12

## Context

Milestone 8 builds the operator dashboard in `web/`: sign-in, the inbox with a split pane, the ticket page with the approval slip and decision dialogs, stats, weekly reports and the test email form. `docs/DESIGN.md` fixes the design system and the screens; ADR 0007 fixes how the API is reached (a backend for the frontend with a service token, an actor header and a signed test-form route).

CLAUDE.md asks for a recorded reason for every framework and dependency. This ADR is that record for `web/`, and it describes the frontend half of ADR 0007's security model.

## Decision

### Stack

| Package | Version | Why |
|---|---|---|
| `next` | 16.5.0 | The app router, Server Components and Server Actions make the BFF the default: data is read on the server and decisions are Server Actions, so the API token never reaches the browser. `output: "standalone"` gives a small Docker image. |
| `react`, `react-dom` | 19.3.1 | Next 16's React. `useActionState`, `useSyncExternalStore` and ref-as-prop keep the components free of helper libraries. |
| `typescript` | 6.0.3 (dev) | Strict mode with `noUncheckedIndexedAccess`. 6.x rather than 7: Next's build type-checks through the TypeScript JS API, which 7 does not ship. |
| `tailwindcss`, `@tailwindcss/postcss` | 4.3.5 (dev) | CSS-first `@theme` holds the DESIGN.md section 11 tokens verbatim; Tailwind's default palette, type scale, radii and shadows are reset (`--color-*: initial` and so on), so a value outside the design system does not compile into a class. |
| `zod` | 4.6.7 | Every API response and every Server Action input is parsed; a response the dashboard does not understand becomes an inline error instead of a broken screen. |
| `@phosphor-icons/react` | 2.1.10 | The one UI dependency beyond the framework. DESIGN.md D-9 chose Phosphor over lucide for its regular weight at 14 to 20 px and its SSR entry, which keeps icons out of the client bundle where possible. |
| `server-only` | 0.0.1 | Fails the build if a module that holds secrets (`lib/server/*`) is imported by a Client Component. |
| `@biomejs/biome` | 2.6.10 (dev) | Lint and format in one tool, as the organisation's stack prescribes (no ESLint or Prettier). `noDangerouslySetInnerHtml` is an error. |
| `vitest` | 5.1.2 (dev) | Unit tests; `react-dom/server` renders components for state tests without a DOM library. |
| `@playwright/test` | 1.65.2 (dev) | Browser tests against the running API; Chromium only. |
| `@types/node`, `@types/react`, `@types/react-dom` | 24.19.4, 19.3.3, 19.3.0 (dev) | Types. |

Runtime: Node 24 (`engines`, the Docker image and CI). Package manager: pnpm 12.28.0 (`packageManager`), with `pnpm-lock.yaml` committed and `--frozen-lockfile` in CI and Docker. pnpm's strict `node_modules` layout makes an undeclared dependency fail instead of resolving by accident.

Every version is pinned exactly and was at least a week old when chosen (2026-12-12). `pnpm audit` reported "No known vulnerabilities found".

**Deliberately not added:**

- **No component kit** (shadcn/ui, Radix, Headless UI). The interactive primitives the screens need are few: the native `<dialog>` with `showModal()` gives focus trapping, Esc and the top layer; disclosure, tooltip, segmented control and toasts are each under 150 lines. A kit would bring its own visual defaults to override and more surface to audit.
- **No chart library** (D-10). Four chart kinds (vertical bars, a line with gaps, horizontal bars, all with a table view) are small SVG and HTML components drawn from the tokens.
- **No auth library.** One shared password and a signed cookie (below) do not justify NextAuth's surface.
- **No data-fetching library.** Server Components read; the inbox polls one BFF route handler with `fetch`.
- **No font CDN.** IBM Plex Sans and Mono come through `next/font`, self-hosted at build time.

### Security model (the browser side of ADR 0007)

- **The browser talks only to Next.js.** `lib/server/api.ts` (`import "server-only"`) is the only code that calls the API. It adds `Authorization: Bearer ${DASHBOARD_API_TOKEN}` to every call, and `X-Copilot-Actor: encodeURIComponent(<display name>)` to decisions, retries and reprocessing. It sends no cookies to the API, refuses redirects, times out, and validates every response with zod.
- **Sign-in.** One team password (`DASHBOARD_PASSWORD`, compared as SHA-256 digests with `timingSafeEqual`) and a display name checked with the API's actor rules: NFKC, 1 to 80 printable characters, and not a look-alike of "policy gate", "staff", "auto" or "system". The dashboard's look-alike check is slightly stricter than the API's (it also folds digits such as `0` and `1` into letters); the API stays the authority.
- **Session.** A cookie `sc_session` = base64url(JSON `{v, sid, name, iat, exp}`) + "." + HMAC-SHA256 with `SESSION_SECRET`, made and checked with Web Crypto. HttpOnly, SameSite=Lax, Secure except on plain-HTTP loopback, 12 hours. `proxy.ts` checks it before every route except `/sign-in` and static files; pages, Server Actions and route handlers check it again (a proxy is not the only gate). Sign-out deletes it. There is no server-side session store, so a session cannot be revoked before it expires except by rotating `SESSION_SECRET`.
- **CSRF.** Server Actions keep Next's built-in Origin/Host check; `allowedOrigins` is not set. The two BFF route handlers are GET-only reads. The cookie is SameSite=Lax.
- **Rate limits** (`lib/rate-limit.ts`, in memory): failed sign-ins 5 a minute per client address and 30 a minute overall (a correct password is not counted); decisions 30 a minute per session and 60 per address; test emails 5 a minute per session and 10 per address; queue reads 240 a minute per session. The counters live in one process: they hold for the single dashboard container this project runs, not for replicas.
- **Client address.** A client can send any `X-Forwarded-For`, and Next.js only fills the header in when it is missing, so the header proves nothing by itself. `TRUSTED_PROXY_HOPS` (default 0) says how many reverse proxies we run in front of the dashboard; each must append the address it saw (nginx `$proxy_add_x_forwarded_for`, or overwrite the header at the outermost proxy). With N hops the client address is the Nth entry from the right (`lib/client-address.ts`). With 0, or a header that is too short or malformed, every client shares one key: per-address limits on decisions and test emails become overall caps, and sign-in falls back to the overall limit. Nobody can buy a fresh budget with a made-up header. Trade-off: anyone can use up the sign-in budget with wrong passwords and keep everybody from signing in for up to a minute at a time (existing sessions keep working). A correct password is not let through while the budget is used up, because checking it then would allow unlimited guessing. Check, password comparison and recording run without an await in between, so parallel guesses are all counted. The API's own limits (the test form's spend caps) apply on top, and their 429s reach the user with the Retry-After rounded up to minutes.
- **Test form.** A Server Action builds the JSON body once (no `source` field), signs `v1:{ts}:POST:/webhooks/test-form:{body}` with `TEST_FORM_SECRET`, and sends exactly those bytes. A unit test checks the signer against vectors computed with `api/app/intake/signing.py`. The dashboard never holds n8n's `WEBHOOK_SECRET` or `OUTBOX_SECRET`.
- **Money safeguard, in three layers.** The UI sends a money-related approval only from the money dialog, with the checkbox required when the draft promises money; the `decideTicket` Server Action fetches the ticket again and refuses an approval without those confirmations; the API decides nothing without a person (ADR 0005).
- **Untrusted text.** Customer and AI text is rendered as React text in `white-space: pre-wrap` blocks, never as HTML or markdown; Biome forbids `dangerouslySetInnerHTML`. The ticket page shows the agent's decision summary and tool results, never a chain of thought.
- **Headers.** `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`, `X-Frame-Options: DENY`, a restrictive `Permissions-Policy`, no `X-Powered-By`, `robots: noindex`.
- **Configuration.** All from environment variables (`web/README.md`); none is `NEXT_PUBLIC_`. In docker-compose the `web` service gets only its own variables through interpolation, never the LLM key, the database password or n8n's secrets. The image runs as the unprivileged `node` user and publishes on `127.0.0.1:3000`.

### Testing

- Unit (vitest, in CI): session tokens, webhook signing (cross-checked against the Python signer), rate limiter, display names (including reserved look-alikes), formatting and URL state, the test form's validation, reply delivery states (rendered with `react-dom/server`), error copy, and the zod schemas against responses captured from the running API (`web/tests/fixtures`).
- Browser (Playwright, run locally against the running API; `web/README.md`): sign-in, inbox filters and keyboard navigation, opening a ticket, quick approve, the money dialog with its required checkbox, edit and send, unsaved-edit protection, reject, a real outbox round trip for a failed reply and its retry, stats, reports, not-found pages and the test email form.

## Consequences

- The API token and the signing secret exist only on the dashboard's server and the API. A compromised browser session can act as one operator, within the rate limits, until the cookie expires.
- One shared password means no per-person accounts: the display name is self-declared and recorded on each decision for accountability, not as proof of identity. Per-user accounts (OIDC) would replace the sign-in form and keep the rest.
- Rate limits and sessions are per process. Running several dashboard replicas needs a shared store for the limits; sessions already work across replicas because they are signed, not stored.
- The browser tests need a running stack and are not in CI yet; a later milestone can run them in CI against the docker-compose stack.
- No Content-Security-Policy yet: Next's inline bootstrap scripts need a nonce, which needs per-request rendering of every page. It is the next hardening step.

## Alternatives considered

- **The browser calling the API with a user token.** Rejected in ADR 0007: the token would live in the browser, and the API would need CORS and user management.
- **NextAuth / Auth.js with a credentials provider.** More code and configuration than the one-password model needs, for the same guarantees.
- **shadcn/ui on Radix.** Good accessibility, but its look is the template the design system is meant to avoid, and it adds a dependency tree to audit. The native `<dialog>` covers the hardest part (modal focus).
- **Recharts or visx.** Rejected by D-10; the four charts are small and the table view is required anyway.
- **npm.** Works, but pnpm's strict layout and faster frozen installs suit CI; the lockfile is committed either way.

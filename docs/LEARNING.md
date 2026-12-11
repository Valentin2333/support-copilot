# Learning log

One entry per milestone: what was built, the idea behind it, what to read, what broke, and interview practice.

## Milestone 1: Foundation

### What was built

The empty shell every later feature plugs into:

- **A FastAPI service** with two health checks. `/health` (liveness) only proves the process is running. `/health/ready` (readiness) also checks that Postgres answers and that the pgvector extension is installed.
- **A local stack** in docker-compose: Postgres 17 with pgvector, plus the API container.
- **A tiny migration runner.** Plain SQL files are applied in order, each in its own transaction, and recorded in a `schema_migrations` table.
- **CI on every PR:** lint, format, type check, unit and integration tests against a real Postgres, and the design gate.
- **A design merge gate.** A rule that frontend code cannot merge without a current, approved design review. Claude Code enforces it locally with a hook, and CI enforces it for everyone.
- **The agent team:** nine agent definitions. The three design agents are proven to load their skills.

### The key concepts, in plain words

- **Liveness vs readiness.** Liveness answers "is the process alive?" and should never depend on other systems. If it did, a database outage would make your orchestrator restart healthy API containers in a loop. Readiness answers "can I serve traffic right now?", so a load balancer can route around an instance whose database is down. The API process starts even when the database is down and its readiness recovers on its own when the database comes back. (The Docker container runs migrations first, so it waits and restarts until the database is reachable.)
- **Migrations as an append-only log.** The database schema is changed only by numbered SQL files that run exactly once. Each file runs inside a transaction, so a broken migration leaves no half-applied changes. A Postgres advisory lock stops two containers that start at the same time from both migrating.
- **Defence in depth for process rules.** "Don't merge an unreviewed UI" lives in three places: `CLAUDE.md` (instructions), a local hook (fast feedback for the agent), and CI (the real boundary, because anyone can skip a local hook). CI runs the base branch's copy of the gate, so a pull request cannot weaken the check that judges it.

### Read these, in this order

1. `api/app/main.py` and `api/app/health.py`: how the app starts, opens a connection pool without blocking, and answers the two health checks.
2. `api/app/migrate.py`: the whole migration system in about 80 lines, with transactions, a lock and timeouts.
3. `scripts/design-gate.sh`: a small decision function. It takes the changed files and a commit, and decides whether design evidence is complete and current.

### What broke and how it was fixed

The readiness check failed on Windows even though Postgres was up. The cause: psycopg's async mode cannot run on Windows' default event loop (Proactor), and uvicorn uses that loop on Windows. The fix is to run uvicorn with the selector event loop locally, and to set the same policy in the tests. Docker and Linux, where production runs, are unaffected.

A second surprise: a different Postgres was already installed on the laptop, listening on the standard port 5432. The tests connected to it and failed with a password error. The project database now uses host port 5433.

A third one came from a security fix. The reviewer asked for the database port to be bound to `127.0.0.1` only, so other machines on the network can't reach it. Right after that change, the readiness test started failing. On Windows, `localhost` resolves to the IPv6 address `::1` first. Nothing listened there any more, and the refused attempt used up most of the readiness check's 2-second budget before the client fell back to IPv4. The fix was to use `127.0.0.1` explicitly in the connection string. The lesson: a timeout-based health check will expose any slow step in the connection path, including DNS and IP-version fallbacks.

### Interview practice

**Q: Why have separate liveness and readiness endpoints? Isn't one health check enough?**
A: They answer different questions for different consumers. The orchestrator uses liveness to decide whether to restart a container, so it must not depend on the database. Otherwise a database blip restarts every healthy API instance and makes the outage worse. The load balancer uses readiness to decide whether to send traffic, so it should include critical dependencies. Here readiness returns 503 with which check failed, and recovers by itself when the database returns.

**Q: How do you stop a pull request from bypassing a CI check that guards it?**
A: Three things. First, run the check from the base branch, not from the PR, so the PR can't edit the rule that judges it. That's what the design gate job does. Second, make the check required in branch protection or a ruleset, so a failing or missing check blocks the merge button. Third, make the check fail closed: if it can't determine the answer, for example because it can't read the PR, it blocks instead of allowing. A local hook is only a convenience for fast feedback, never the security boundary.

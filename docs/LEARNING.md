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

## Milestone 2: RAG

### What was built

Retrieval over the store's policies, the tool the agent will use to ground and cite its answers:

- **Seed policies.** Nine markdown policies for a fictional store, Quillmoss Supply Co.: refunds, returns and exchanges, shipping, order changes, damaged items and warranty, discounts, payment, account and privacy, and a product FAQ. They include the safety rules the agent must respect later, such as "refunds and discounts are approved by a person" and "we never promise a refund before inspection".
- **Chunking.** Each document is split on its headings into chunks of at most 800 characters. Every chunk keeps its heading path and gets a readable ID built from its heading, such as `refund-policy#how-you-get-your-money-back`.
- **Embeddings.** `embed_texts()` calls a real embedding model through LiteLLM, or, in mock mode (the default), builds a deterministic vector from the words in the text, so tests and CI need no key.
- **Storage and search.** A migration adds `policy_documents` and `policy_chunks` with a pgvector column. `search_policies()` embeds the question and returns the closest chunks by cosine distance, each with its chunk ID. `GET /policies/search?q=...&k=...` exposes it.
- **Idempotent ingestion.** `python -m app.rag.ingest` runs on every container start. It only embeds chunks whose text changed and deletes chunks that no longer exist.

### The key concepts, in plain words

- **What an embedding is.** A list of numbers (here 1536 or 2048 of them) that places a piece of text as a point in space. A model is trained so that texts with similar meaning end up close together. "Can I get my money back?" and "how refunds are issued" land near each other even though they share few words. Search then becomes geometry: embed the question and find the nearest chunks.
- **Cosine distance.** It measures the angle between two vectors and ignores their length. Two texts pointing in the same direction have distance 0; unrelated ones are near 1. pgvector's `<=>` operator computes it, and the API reports `1 - distance` as a score, where higher is better.
- **Why chunk size matters.** The retriever returns whole chunks. If chunks are large, a hit drags in unrelated rules, the citation is vague and the prompt gets longer and more expensive. If they are tiny, a rule gets separated from its exceptions ("...unless the item arrived damaged"). Splitting on headings and keeping the heading path in each chunk gives small, precise chunks that still know what they are about.
- **Idempotent ingestion.** Running the same job twice gives the same result as running it once. Each chunk stores a hash of the exact text that was embedded, so a re-run can see which chunks are unchanged and skip paying for them again.
- **Mock embeddings are lexical, not semantic.** The mock only notices shared words. It is good enough to test the pipeline, not to judge retrieval quality.

### Read these, in this order

1. `api/app/rag/chunking.py`: how a markdown document becomes chunks with heading paths and stable IDs.
2. `api/app/rag/ingest.py`: the idempotent load, with its content hashes, deletes and one transaction under a lock.
3. `api/app/rag/search.py`: one SQL query that is the whole retriever, and the `PolicyHit` model the agent will receive.

### What broke and how it was fixed

Before writing the integration tests, I ranked a set of sample questions against the seed corpus with a throwaway script. "My package is delayed and still hasn't arrived" returned a refund-policy chunk first instead of the shipping policy. Printing the tokens showed why. The stemmer turns both "packaging" and "package" into `packag`, and the refund policy says "original packaging" twice. Meanwhile filler words from the question, like "still" and the fragment "hasn" from "hasn't", added noise, and with only 1024 dimensions unrelated words share a dimension more often. The fix: stopwords for common support-email filler ("want", "need", "still", contraction fragments), and 2048 dimensions to reduce collisions. The lesson goes beyond the fix: I tuned the mock until a test passed. That is exactly why passing mock-mode tests say nothing about retrieval quality, and why the eval suite has to use real embeddings.

A smaller one: an `async` pytest fixture decorated with `@pytest.fixture` fails in pytest-asyncio's strict mode ("requested an async fixture ... with no plugin or hook that handled it"). Async fixtures need `@pytest_asyncio.fixture`.

A tradeoff worth knowing: every section in today's policies is shorter than 800 characters, so 72 sections became 72 chunks, and the packing and overlap logic never runs on the real data. Unit tests cover it, and it will start to matter when longer documents arrive.

### Interview practice

**Q: Your corpus has about 100 chunks. Would you add an HNSW index?**
A: No. An exact scan over 100 vectors takes well under a millisecond and always returns the true nearest neighbours. HNSW is approximate: it trades some recall for speed, and it adds build time, memory and tuning parameters. I would add it when the corpus reaches tens of thousands of chunks or when search shows up in the latency budget. Before and after, I would measure recall@k against exact search. With a filtered query I would also check that the index still returns k results, because the filter runs after the index scan.

**Q: How do you keep citations trustworthy when the policy documents change?**
A: Each chunk has a readable ID built from its heading (`refund-policy#how-you-get-your-money-back`), not from its position, so adding or moving a section does not renumber the others. Each chunk also stores a hash of the exact text that was embedded. Ingestion re-embeds only chunks whose hash changed and deletes chunks that disappeared, so the index never serves stale text. The text under a heading can still change while its ID stays the same, so when an answer is stored, I store the chunk's hash next to its ID: later, anyone can check whether the cited text is still the text the answer was based on.

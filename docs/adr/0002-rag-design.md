# ADR 0002: Retrieval over store policies (RAG)

- Status: accepted
- Date: 2026-12-11

## Context

The agent (milestone 3) has to answer customers from the store's own policies and cite the exact passages it used. It calls one retrieval tool, `search_policies(pool, query, k)`, which returns policy chunks with a stable chunk ID. The corpus is small: 9 markdown policies for the fictional store Quillmoss Supply Co. in `api/seed/policies/`, which come to 72 chunks. Tests and CI have to run without an API key.

## Decision

### Every money-related chunk states the approval rule

Each chunk is retrieved and quoted on its own, so a rule written once at the top of a document does not protect a later section. Every section that mentions refunds, store credit, replacements or repairs at no cost, discounts or price adjustments says in its own text that a member of the support team reviews and approves it, and that nothing is promised before that review. A unit test enforces this with a keyword check over all seed chunks. This is not the safety boundary (approval is enforced by application code in milestone 3); it keeps the retrieved evidence from contradicting that code.

### Chunking: by heading, at most 800 characters

`app/rag/chunking.py` splits each document on its headings. Each section keeps its heading path, for example `Refund policy > How you get your money back`. The section body is split into blocks (paragraphs, lists, tables), and the blocks are packed into chunks of at most 800 characters, which is roughly 150 to 200 tokens. A chunk never crosses a section boundary. A block that is too long on its own is split between lines (lists, tables) or between sentences (paragraphs); only a single sentence over the limit would be cut between words. When a section needs more than one chunk, the next chunk repeats the previous chunk's last sentence if it is at most 200 characters.

The heading path is embedded together with the content (`heading path + blank line + content`). A chunk that says "5 to 10 business days" is about refunds only because its heading says so.

Why 800 characters:

- A customer question usually targets one rule ("can I return a sale item?"). Small chunks give precise citations and put less unrelated text into the prompt.
- Chunks that are too small lose the conditions and exceptions that follow a rule ("...unless the item arrived damaged"). Policy sections are written so that one section is one topic, so a section is the natural unit.
- In practice every section of the current corpus fits in one chunk: 72 sections give 72 chunks (90 to 775 characters, median 285). Packing and overlap are there for longer documents and are covered by unit tests, but they do not fire on today's seed data. If policies grow, measure retrieval quality before changing the limit.

### Chunk IDs: `<doc slug>#<heading slug>`

A chunk's ID is the document slug plus a slug of its section's own (deepest) heading, for example `refund-policy#how-you-get-your-money-back` or `product-care-and-sizing#will-linen-shrink`. Text before the first subheading gets `#overview`. Headings are lowercased, accents are dropped, every run of other characters becomes `-`, and the result is cut to 60 characters.

A suffix is added only when needed: a section split into several chunks gets `-2`, `-3`, ... on its later chunks, and a heading that repeats within one document (two `### Care` sections) gets the next free suffix on the second one. The `position` column only records reading order and is not part of the ID.

Why not positional IDs (`refund-policy#05`): adding a section near the top of a document would renumber every chunk after it, so stored citations would silently point at different text and every renumbered chunk would be embedded again. With heading IDs, adding, removing or moving a section leaves the other chunks' IDs alone (a unit test checks this). An ID changes only when its own heading is renamed, when its section grows past one chunk (the new pieces get `-2`, `-3`), or when a section with the same heading is added earlier in the same document. Editing text under a heading keeps the ID and changes the chunk's `content_hash`, which is what triggers re-embedding. When answers are stored (milestone 3), keep the `content_hash` next to each cited ID, so a citation can still be checked against the exact text that was used.

### Schema: one `vector` column without a fixed dimension, filtered by model

Migration `0002_policy_chunks.sql` creates `policy_documents` and `policy_chunks`. The chunk table's primary key is `(id, embedding_model)`, and `embedding` is declared as plain `vector`, with no dimension.

- Different models produce different dimensions (the mock uses 2048, `text-embedding-3-small` uses 1536). One column can hold both, so switching models needs no migration.
- Vectors from different models live in different spaces, so comparing them is meaningless; with different dimensions pgvector refuses outright. Search therefore always filters on `embedding_model = <active model>`.
- Because the model is part of the key, ingesting with one model never replaces another model's vector for a chunk that still exists. An integration test stores a 3-dimensional "model" next to the 2048-dimensional mock and checks that search still works.
- Deletion is deliberately *not* per model: when a chunk or document disappears from the files, its rows are deleted for every model, so a removed policy can never be found again under any model. The cost: a mock-mode run against a database that also holds real-model vectors deletes the real vectors of removed chunks too (correctly), and the integration test that temporarily removes a document deletes them for that document. The next ingest with the real model (every container start) re-creates them. Likewise, a chunk whose text changed is re-embedded only for the model of that run; another model's row keeps the old text and hash until that model is ingested again.

### Exact search, no HNSW index (yet)

Search orders by `embedding <=> query` (pgvector's cosine distance, 0 = same direction) and returns `1 - distance` as the score. There is no ANN index. With about 70 rows per model, PostgreSQL computes every distance in well under a millisecond, and an exact scan never misses the true nearest chunks. An approximate index (HNSW or IVFFlat) would add build time, memory and tuning parameters to save time we do not spend.

Add HNSW when one of these becomes true, and measure recall@k against exact search before and after:

- tens of thousands of chunks per model (for example many stores, or help-center articles and past tickets in the index);
- the search query shows up in latency budgets, for example over 20 ms at p95.

Two things to know then. pgvector can only index a column with a fixed dimension, so with this schema the index is an expression index on a cast, limited to one model: `CREATE INDEX ... USING hnsw ((embedding::vector(1536)) vector_cosine_ops) WHERE embedding_model = '...'`, and the query must use the same cast. And a filtered HNSW scan can return fewer than `k` rows, because the filter runs after the index scan; pgvector's iterative index scans address this.

### Embeddings: LiteLLM in real mode, lexical hashing in mock mode

`app/llm/embeddings.py` exposes `embed_texts(texts)`.

- **Real mode** (`LLM_MOCK=false`) calls LiteLLM's `aembedding` with `EMBEDDING_MODEL` (default `openrouter/openai/text-embedding-3-small`) and `OPENROUTER_API_KEY`, in batches of 64. Every response is validated: a missing result list, a wrong count, a missing or empty `embedding`, non-numeric or non-finite values and mixed dimensions (within or across batches) all raise `EmbeddingError`, as does any provider exception (the message carries only the exception type, because provider messages can echo request details). LiteLLM is imported only in this path, so mock mode never loads it; one test module imports it and replaces `aembedding` with a fake to check batching, ordering and error wrapping without a key or network.
- **Mock mode** (`LLM_MOCK=true`, the default) builds a 2048-dimensional feature-hashing vector. The text is lowercased, split into words, stopwords are dropped and a light stemmer maps `refunded` and `refunds` to `refund`. Each word and each word pair (at half weight) adds to one dimension chosen by a blake2b hash, with a hash-chosen sign, and the vector is normalized to length 1. blake2b is used because Python's `hash()` changes between processes, and stored vectors must match query vectors computed later.

Mock retrieval is **lexical, not semantic**: texts are similar when they share words. "I want my money back" finds the refund policy because the policy says "money back", not because the mock understands refunds. It has no synonyms ("broken" does not match "damaged"), no IDF (a common word like "order" counts as much as a rare one), and long chunks score lower because their weight is spread over more words. During development, "my mug arrived broken" ranked the product FAQ (which mentions mugs) above the damaged-items policy. Mock-mode tests prove the plumbing: chunking, storage, the SQL, ordering, citations and idempotency. They do not prove retrieval quality; that needs real embeddings and the eval suite (milestone 5).

### Idempotent ingestion

`app/rag/ingest.py` (run with `uv run python -m app.rag.ingest`, and by the Docker entrypoint after migrations):

1. reads and chunks every `*.md` file in `api/seed/policies/`;
2. deletes chunks, for every model, whose ID no longer exists, and documents whose file is gone;
3. compares each chunk's `content_hash` (sha256 of the exact embedded text) with the stored hash for the active model, and embeds only new or changed chunks;
4. upserts those chunks;
5. refreshes `position` (reading order) for every chunk and model in one `UPDATE`. Adding a section above a chunk changes its position but not its ID or text, so it is not re-embedded.

Everything runs in one transaction under a PostgreSQL advisory lock, so two containers starting together cannot interleave. Re-running with unchanged files embeds nothing, which matters once embeddings cost money. If embedding fails (for example, real mode without a key), the entrypoint fails and the container does not start with an empty or half-updated index.

### Dependencies

- **LiteLLM, pinned to exactly `1.112.1`.** LiteLLM's PyPI releases were compromised twice in 2026: 1.82.7 and 1.82.8 in March and 1.107.0 in October (OSV `MAL-2026-2144`, `PYSEC-2026-2`) shipped a credential stealer in a `.pth` file that runs at every interpreter start. 1.112.1 was chosen because: OSV lists no advisory for it; it had been public for 9 days on 2026-12-11, while the newest release (1.113.2) was less than a day old, and a cooling-off period gives a malicious upload time to be noticed; we downloaded its Linux and Windows wheels, checked their SHA-256 against PyPI and `uv.lock`, and confirmed they contain only `litellm/`, `litellm_cli/` and the dist-info (no `.pth`, no `sitecustomize`, no `*.data/` payload). An OSV query for every package version in `uv.lock` (87 entries) returned no advisories. Most open LiteLLM advisories concern the LiteLLM Proxy server, which we do not run. Upgrade deliberately: pick a version that has been public for at least a week, check OSV, and inspect the wheel.
- **No `pgvector` Python package.** Vectors are passed as text (`'[0.1,0.2,...]'`) and cast with `%s::vector`. We never read vectors back, and the adapter's per-connection type registration fails if the extension does not exist yet, which would couple the connection pool to the migrations.

## Consequences

- The agent gets a typed tool: `search_policies(pool, query, k=4) -> list[PolicyHit]`, where each hit has `chunk_id`, `doc_slug`, `doc_title`, `heading`, `content` and `score`. `GET /policies/search?q=...&k=...` exposes the same search (q: 1 to 500 characters, not blank; k: 1 to 10). Failures return 503 with a short reason: the embedding service failed, the database is unreachable, or the policy index could not be queried (any other database error, such as missing migrations); details go to the log, not the client.
- Switching to real embeddings means setting `LLM_MOCK=false` and `OPENROUTER_API_KEY`; the next start embeds the whole corpus once for that model (72 short texts).
- The database holds one set of vectors per model; vectors for models no longer in use stay until deleted by hand.
- Integration tests ingest into the same database as local development. Two tests temporarily edit the corpus and restore it in a `finally` block. The one that removes a document deletes its vectors for every model; vectors of models other than the mock come back on their next ingest (see the schema section).
- Embedding calls are not yet logged with tokens, cost and latency; that arrives with the LLM call log (observability milestone).

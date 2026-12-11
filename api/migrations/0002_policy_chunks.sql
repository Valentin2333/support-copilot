-- Store policies for retrieval (RAG): one row per source document and one row per
-- chunk and embedding model. See docs/adr/0002-rag-design.md.

CREATE TABLE policy_documents (
    slug         text PRIMARY KEY,           -- file name without extension, e.g. 'refund-policy'
    title        text NOT NULL,              -- the document's H1
    source_path  text NOT NULL,              -- relative to the seed directory
    content_hash text NOT NULL,              -- sha256 of the whole file
    updated_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE policy_chunks (
    -- Stable, human-readable citation key: '<doc slug>#<heading slug>[-n]',
    -- e.g. 'refund-policy#how-you-get-your-money-back'. Not position-based.
    id              text NOT NULL,
    embedding_model text NOT NULL,           -- e.g. 'mock/lexical-hash-v1'
    doc_slug        text NOT NULL REFERENCES policy_documents (slug) ON DELETE CASCADE,
    position        integer NOT NULL CHECK (position > 0),
    heading_path    text NOT NULL,           -- e.g. 'Refund policy > How you get your money back'
    content         text NOT NULL,
    content_hash    text NOT NULL,           -- sha256 of the exact text that was embedded
    -- No fixed dimension, so embeddings from different models can live in one column.
    -- Vectors are only ever compared within one embedding_model (search filters on it).
    embedding       vector NOT NULL,
    updated_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (id, embedding_model)
);

-- Deliberately no vector index (HNSW/IVFFlat): the corpus is about 100 chunks per model,
-- so an exact sequential scan takes well under a millisecond and never misses a result.
-- ADR 0002 says when to add HNSW.

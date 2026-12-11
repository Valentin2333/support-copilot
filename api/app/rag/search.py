"""Semantic search over the store policies: embed the query, rank chunks by cosine distance.

`search_policies` is the retrieval tool the agent calls. Every hit carries its
`chunk_id`, the citation key the agent quotes back in its answer.
"""

from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.llm.embeddings import active_embedding_model, embed_texts
from app.rag.vectors import is_zero_vector, to_pgvector

DEFAULT_K = 4
MAX_K = 10
MAX_QUERY_CHARS = 500
POOL_TIMEOUT_SECONDS = 2.0

# `<=>` is pgvector's cosine distance: 0 for the same direction, 2 for opposite.
# Filtering on the model keeps vectors from different models (and dimensions) apart.
# Ties are broken by chunk id, so results are deterministic.
SEARCH_SQL = """
SELECT c.id, c.doc_slug, d.title, c.heading_path, c.content, c.content_hash,
       1 - (c.embedding <=> %(query)s::vector) AS score
FROM policy_chunks AS c
JOIN policy_documents AS d ON d.slug = c.doc_slug
WHERE c.embedding_model = %(model)s
ORDER BY c.embedding <=> %(query)s::vector, c.id
LIMIT %(k)s
"""


class PolicyHit(BaseModel):
    chunk_id: str = Field(examples=["refund-policy#how-you-get-your-money-back"])
    doc_slug: str = Field(examples=["refund-policy"])
    doc_title: str = Field(examples=["Refund policy"])
    heading: str = Field(examples=["Refund policy > How you get your money back"])
    content: str
    content_hash: str = Field(
        description="sha256 of the embedded text; store it with a citation to detect later edits."
    )
    score: float = Field(description="Cosine similarity: 1 is identical, 0 is unrelated.")


async def search_policies(
    pool: AsyncConnectionPool,
    query: str,
    k: int = DEFAULT_K,
    *,
    settings: Settings | None = None,
) -> list[PolicyHit]:
    """Return the `k` policy chunks closest to `query`, best first."""
    settings = settings or get_settings()
    if not query.strip():
        raise ValueError("query must not be empty")
    if len(query) > MAX_QUERY_CHARS:
        raise ValueError(f"query must be at most {MAX_QUERY_CHARS} characters")
    if not 1 <= k <= MAX_K:
        raise ValueError(f"k must be between 1 and {MAX_K}")

    [query_vector] = await embed_texts([query], settings)
    if is_zero_vector(query_vector):
        # Nothing to compare (e.g. only punctuation or stopwords in mock mode).
        return []

    params = {
        "query": to_pgvector(query_vector),
        "model": active_embedding_model(settings),
        "k": k,
    }
    async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn:
        cursor = await conn.execute(SEARCH_SQL, params)
        rows = await cursor.fetchall()
    return [
        PolicyHit(
            chunk_id=chunk_id,
            doc_slug=doc_slug,
            doc_title=doc_title,
            heading=heading,
            content=content,
            content_hash=content_hash,
            score=float(score),
        )
        for chunk_id, doc_slug, doc_title, heading, content, content_hash, score in rows
    ]

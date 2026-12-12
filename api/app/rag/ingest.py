"""Load the seed policies into PostgreSQL: chunk, embed and store. Safe to run repeatedly.

Run with `uv run python -m app.rag.ingest`. The Docker entrypoint runs it after the
migrations. A chunk is only embedded again when its text changed or when it has no
vector for the active embedding model yet; chunks that no longer exist are deleted.
"""

import asyncio
import logging
import sys
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import psycopg

from app.config import Settings, get_settings
from app.llm.daily_budget import unmetered
from app.llm.embeddings import active_embedding_model, embed_texts
from app.rag.chunking import Chunk, chunk_document, parse_markdown, sha256_hex
from app.rag.vectors import to_pgvector

logger = logging.getLogger(__name__)

SEED_DIR = Path(__file__).resolve().parents[2] / "seed" / "policies"

# Same idea as the migration lock: two API containers starting together must not
# ingest at the same time. Any constant works if every ingester uses it.
INGEST_LOCK_ID = 7_301_002
CONNECT_TIMEOUT_S = 10

Embedder = Callable[[Sequence[str]], Awaitable[list[list[float]]]]


@dataclass(frozen=True)
class SourceDocument:
    slug: str
    title: str
    source_path: str
    content_hash: str
    chunks: tuple[Chunk, ...]


@dataclass(frozen=True)
class IngestReport:
    embedding_model: str
    documents: int
    chunks: int
    embedded: int
    unchanged: int
    deleted: int


def load_documents(directory: Path = SEED_DIR) -> list[SourceDocument]:
    """Read and chunk every `*.md` file in `directory`. The file name is the slug."""
    documents = []
    for path in sorted(directory.glob("*.md")):
        markdown = path.read_text(encoding="utf-8")
        documents.append(
            SourceDocument(
                slug=path.stem,
                title=parse_markdown(markdown).title,
                source_path=path.name,
                content_hash=sha256_hex(markdown),
                chunks=tuple(chunk_document(path.stem, markdown)),
            )
        )
    if not documents:
        raise ValueError(f"no policy documents (*.md) found in {directory}")
    return documents


UPSERT_DOCUMENT = """
INSERT INTO policy_documents (slug, title, source_path, content_hash)
VALUES (%s, %s, %s, %s)
ON CONFLICT (slug) DO UPDATE
SET title = EXCLUDED.title,
    source_path = EXCLUDED.source_path,
    content_hash = EXCLUDED.content_hash,
    updated_at = now()
WHERE policy_documents.content_hash IS DISTINCT FROM EXCLUDED.content_hash
"""

UPSERT_CHUNK = """
INSERT INTO policy_chunks
    (id, embedding_model, doc_slug, position, heading_path, content, content_hash, embedding)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s::vector)
ON CONFLICT (id, embedding_model) DO UPDATE
SET doc_slug = EXCLUDED.doc_slug,
    position = EXCLUDED.position,
    heading_path = EXCLUDED.heading_path,
    content = EXCLUDED.content,
    content_hash = EXCLUDED.content_hash,
    embedding = EXCLUDED.embedding,
    updated_at = now()
"""

# Reading order can change without the text changing (a section was added above).
# Positions are refreshed for every model in one statement; nothing is re-embedded.
UPDATE_POSITIONS = """
UPDATE policy_chunks AS c
SET position = v.position, updated_at = now()
FROM unnest(%s::text[], %s::integer[]) AS v (id, position)
WHERE c.id = v.id AND c.position <> v.position
"""


async def ingest_policies(
    conn: psycopg.AsyncConnection,
    embedding_model: str,
    embed: Embedder,
    directory: Path = SEED_DIR,
) -> IngestReport:
    """Bring the database in line with the policy files, in one transaction."""
    documents = load_documents(directory)
    chunks = [chunk for document in documents for chunk in document.chunks]

    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(%s)", (INGEST_LOCK_ID,))
        deleted = await _delete_removed(conn, documents, chunks)
        async with conn.cursor() as cursor:
            await cursor.executemany(
                UPSERT_DOCUMENT,
                [(doc.slug, doc.title, doc.source_path, doc.content_hash) for doc in documents],
            )

        stored_hashes = await _stored_hashes(conn, embedding_model)
        changed = [
            chunk for chunk in chunks if stored_hashes.get(chunk.chunk_id) != chunk.content_hash
        ]
        vectors = await embed([chunk.text_for_embedding for chunk in changed]) if changed else []
        if len(vectors) != len(changed):
            raise RuntimeError(
                f"embedder returned {len(vectors)} vectors for {len(changed)} chunks"
            )
        async with conn.cursor() as cursor:
            await cursor.executemany(
                UPSERT_CHUNK,
                [
                    _chunk_row(chunk, embedding_model, vector)
                    for chunk, vector in zip(changed, vectors, strict=True)
                ],
            )
        await conn.execute(
            UPDATE_POSITIONS,
            ([chunk.chunk_id for chunk in chunks], [chunk.position for chunk in chunks]),
        )

    return IngestReport(
        embedding_model=embedding_model,
        documents=len(documents),
        chunks=len(chunks),
        embedded=len(changed),
        unchanged=len(chunks) - len(changed),
        deleted=deleted,
    )


async def _delete_removed(
    conn: psycopg.AsyncConnection, documents: list[SourceDocument], chunks: list[Chunk]
) -> int:
    """Delete chunks and documents that are no longer in the files.

    This is deliberately not limited to the active model: a chunk removed from the
    policies must not stay searchable under any model.
    """
    chunk_ids = [chunk.chunk_id for chunk in chunks]
    cursor = await conn.execute("DELETE FROM policy_chunks WHERE NOT (id = ANY(%s))", (chunk_ids,))
    deleted_chunks = cursor.rowcount
    slugs = [document.slug for document in documents]
    await conn.execute("DELETE FROM policy_documents WHERE NOT (slug = ANY(%s))", (slugs,))
    return deleted_chunks


async def _stored_hashes(conn: psycopg.AsyncConnection, embedding_model: str) -> dict[str, str]:
    cursor = await conn.execute(
        "SELECT id, content_hash FROM policy_chunks WHERE embedding_model = %s",
        (embedding_model,),
    )
    rows = await cursor.fetchall()
    return {str(row[0]): str(row[1]) for row in rows}


def _chunk_row(
    chunk: Chunk, embedding_model: str, vector: list[float]
) -> tuple[str, str, str, int, str, str, str, str]:
    return (
        chunk.chunk_id,
        embedding_model,
        chunk.doc_slug,
        chunk.position,
        chunk.heading_path,
        chunk.content,
        chunk.content_hash,
        to_pgvector(vector),
    )


async def run_ingest(settings: Settings, directory: Path = SEED_DIR) -> IngestReport:
    embedder: Embedder = partial(embed_texts, settings=settings)
    async with await psycopg.AsyncConnection.connect(
        settings.database_url, connect_timeout=CONNECT_TIMEOUT_S
    ) as conn:
        return await ingest_policies(conn, active_embedding_model(settings), embedder, directory)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    # psycopg's async mode needs the selector event loop on Windows.
    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    # Outside the daily LLM budget: ingest logs no calls, embeds only new or changed chunks,
    # and runs before the API starts (docker-entrypoint.sh). docs/adr/0009.
    with unmetered():
        report = asyncio.run(run_ingest(get_settings()), loop_factory=loop_factory)
    logger.info(
        "Policy ingest complete (%s): %d documents, %d chunks, %d embedded, %d unchanged, "
        "%d deleted",
        report.embedding_model,
        report.documents,
        report.chunks,
        report.embedded,
        report.unchanged,
        report.deleted,
    )


if __name__ == "__main__":
    main()

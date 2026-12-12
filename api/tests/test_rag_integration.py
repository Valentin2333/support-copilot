"""Integration tests for policy ingestion and search against a real PostgreSQL + pgvector.

Mock embeddings only (no key, no network). Start the database with
`docker compose up -d db`. Without it these tests skip locally and fail in CI.
"""

import asyncio
import shutil
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

import psycopg
import pytest
import pytest_asyncio
from psycopg_pool import AsyncConnectionPool

from app.config import Settings
from app.db import create_pool
from app.llm.embeddings import MOCK_EMBEDDING_MODEL, embed_texts
from app.main import create_app
from app.migrate import run_migrations
from app.rag.ingest import SEED_DIR, IngestReport, ingest_policies, load_documents
from app.rag.search import PolicyHit, search_policies
from tests.dashboard import TEST_DASHBOARD_SECRET, dashboard_client

pytestmark = pytest.mark.integration


class CountingEmbedder:
    """Mock embeddings that record how many texts were embedded."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.texts_embedded = 0

    async def __call__(self, texts: Sequence[str]) -> list[list[float]]:
        self.texts_embedded += len(texts)
        return await embed_texts(texts, self.settings)


async def ingest(
    database_url: str,
    embedder: CountingEmbedder,
    directory: Path = SEED_DIR,
    embedding_model: str = MOCK_EMBEDDING_MODEL,
) -> IngestReport:
    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        return await ingest_policies(conn, embedding_model, embedder, directory)


@pytest.fixture(scope="module")
def mock_settings(database_url: str) -> Settings:
    return Settings(
        database_url=database_url, llm_mock=True, dashboard_api_token=TEST_DASHBOARD_SECRET
    )


@pytest.fixture(scope="module")
def ingested(mock_settings: Settings) -> IngestReport:
    run_migrations(mock_settings.database_url)
    return asyncio.run(ingest(mock_settings.database_url, CountingEmbedder(mock_settings)))


# Strict asyncio mode: async fixtures need pytest_asyncio.fixture, not pytest.fixture.
@pytest_asyncio.fixture
async def pool(
    mock_settings: Settings, ingested: IngestReport
) -> AsyncIterator[AsyncConnectionPool]:
    connection_pool = create_pool(mock_settings.database_url)
    await connection_pool.open(wait=True)
    try:
        yield connection_pool
    finally:
        await connection_pool.close()


def test_ingest_stores_every_seed_chunk(ingested: IngestReport, mock_settings: Settings) -> None:
    expected_chunks = sum(len(document.chunks) for document in load_documents(SEED_DIR))
    with psycopg.connect(mock_settings.database_url) as conn:
        row = conn.execute(
            "SELECT count(*), count(DISTINCT doc_slug), min(vector_dims(embedding)), "
            "max(vector_dims(embedding)) FROM policy_chunks WHERE embedding_model = %s",
            (MOCK_EMBEDDING_MODEL,),
        ).fetchone()

    assert ingested.chunks == expected_chunks
    assert row is not None
    stored_chunks, stored_documents, min_dims, max_dims = row
    assert stored_chunks == expected_chunks
    assert stored_documents == ingested.documents
    assert min_dims == max_dims == 2048


@pytest.mark.asyncio
async def test_money_back_finds_the_refund_policy(
    pool: AsyncConnectionPool, mock_settings: Settings
) -> None:
    hits = await search_policies(pool, "I want my money back", k=4, settings=mock_settings)

    assert len(hits) == 4
    assert hits[0].doc_slug == "refund-policy"
    assert hits[0].chunk_id.startswith("refund-policy#")
    assert hits[0].doc_title == "Refund policy"
    assert [hit.score for hit in hits] == sorted((hit.score for hit in hits), reverse=True)


@pytest.mark.asyncio
async def test_shipping_delay_finds_the_shipping_policy(
    pool: AsyncConnectionPool, mock_settings: Settings
) -> None:
    query = "My package is delayed and still hasn't arrived"
    hits = await search_policies(pool, query, k=3, settings=mock_settings)

    assert hits[0].doc_slug == "shipping-and-delivery"


@pytest.mark.asyncio
async def test_query_without_usable_words_returns_no_hits(
    pool: AsyncConnectionPool, mock_settings: Settings
) -> None:
    assert await search_policies(pool, "?!", settings=mock_settings) == []


def test_reingest_of_unchanged_policies_embeds_nothing(
    ingested: IngestReport, mock_settings: Settings
) -> None:
    embedder = CountingEmbedder(mock_settings)
    report = asyncio.run(ingest(mock_settings.database_url, embedder))

    assert embedder.texts_embedded == 0
    assert (report.embedded, report.deleted) == (0, 0)
    assert report.unchanged == ingested.chunks


def test_reingest_embeds_changed_chunks_and_deletes_removed_ones(
    ingested: IngestReport, mock_settings: Settings, tmp_path: Path
) -> None:
    """Edit one document and delete another, then restore the real seed."""
    shutil.copytree(SEED_DIR, tmp_path, dirs_exist_ok=True)
    refund = tmp_path / "refund-policy.md"
    refund.write_text(
        refund.read_text(encoding="utf-8").replace("within 30 days", "within 45 days"),
        encoding="utf-8",
    )
    removed = load_documents(SEED_DIR)[0]
    removed_slug, removed_chunks = removed.slug, len(removed.chunks)
    (tmp_path / f"{removed_slug}.md").unlink()

    embedder = CountingEmbedder(mock_settings)
    try:
        report = asyncio.run(ingest(mock_settings.database_url, embedder, tmp_path))
        with psycopg.connect(mock_settings.database_url) as conn:
            remaining = conn.execute(
                "SELECT count(*) FROM policy_documents WHERE slug = %s", (removed_slug,)
            ).fetchone()
    finally:
        restored = asyncio.run(ingest(mock_settings.database_url, CountingEmbedder(mock_settings)))

    assert report.embedded == embedder.texts_embedded == 1
    assert report.deleted == removed_chunks
    assert remaining == (0,)
    assert restored.chunks == ingested.chunks


def stored_positions(database_url: str, doc_slug: str) -> dict[str, int]:
    with psycopg.connect(database_url) as conn:
        rows = conn.execute(
            "SELECT id, position FROM policy_chunks WHERE doc_slug = %s AND embedding_model = %s",
            (doc_slug, MOCK_EMBEDDING_MODEL),
        ).fetchall()
    return {str(row[0]): int(row[1]) for row in rows}


def test_inserted_section_embeds_one_chunk_and_refreshes_positions(
    ingested: IngestReport, mock_settings: Settings, tmp_path: Path
) -> None:
    """IDs stay put when a section is added above them; their positions move by one."""
    shutil.copytree(SEED_DIR, tmp_path, dirs_exist_ok=True)
    refund = tmp_path / "refund-policy.md"
    refund.write_text(
        refund.read_text(encoding="utf-8").replace(
            "## When you can get a refund",
            "## Holiday hours\n\nOur team answers within 2 business days.\n\n"
            "## When you can get a refund",
        ),
        encoding="utf-8",
    )
    before = stored_positions(mock_settings.database_url, "refund-policy")

    embedder = CountingEmbedder(mock_settings)
    try:
        report = asyncio.run(ingest(mock_settings.database_url, embedder, tmp_path))
        after = stored_positions(mock_settings.database_url, "refund-policy")
    finally:
        asyncio.run(ingest(mock_settings.database_url, CountingEmbedder(mock_settings)))
    restored = stored_positions(mock_settings.database_url, "refund-policy")

    assert report.embedded == embedder.texts_embedded == 1
    assert after.pop("refund-policy#holiday-hours") == 2
    assert set(after) == set(before)
    assert after == {
        chunk_id: position + 1 if position >= 2 else position
        for chunk_id, position in before.items()
    }
    assert restored == before


def test_embeddings_of_another_model_coexist_and_are_not_searched(
    ingested: IngestReport, mock_settings: Settings
) -> None:
    """A 3-dimensional 'model' next to the 2048-dimensional mock: no dimension clash."""

    class TinyEmbedder(CountingEmbedder):
        async def __call__(self, texts: Sequence[str]) -> list[list[float]]:
            self.texts_embedded += len(texts)
            return [[1.0, 0.0, 0.0] for _ in texts]

    other_model = "test/tiny-3d"
    try:
        report = asyncio.run(
            ingest(
                mock_settings.database_url, TinyEmbedder(mock_settings), embedding_model=other_model
            )
        )
        hits = asyncio.run(search_with_fresh_pool(mock_settings, "I want my money back"))
    finally:
        with psycopg.connect(mock_settings.database_url) as conn:
            conn.execute("DELETE FROM policy_chunks WHERE embedding_model = %s", (other_model,))

    assert report.embedded == ingested.chunks
    assert hits[0].doc_slug == "refund-policy"


async def search_with_fresh_pool(settings: Settings, query: str) -> list[PolicyHit]:
    pool = create_pool(settings.database_url)
    await pool.open(wait=True)
    try:
        return await search_policies(pool, query, settings=settings)
    finally:
        await pool.close()


def test_search_endpoint_returns_citable_hits(
    ingested: IngestReport, mock_settings: Settings
) -> None:
    with dashboard_client(create_app(mock_settings)) as client:
        response = client.get("/policies/search", params={"q": "money back", "k": 2})

    assert response.status_code == 200
    body = response.json()
    assert body["embedding_model"] == MOCK_EMBEDDING_MODEL
    assert len(body["hits"]) == 2
    first = body["hits"][0]
    assert set(first) == {
        "chunk_id",
        "doc_slug",
        "doc_title",
        "heading",
        "content",
        "content_hash",
        "score",
    }
    assert first["chunk_id"].startswith("refund-policy#")

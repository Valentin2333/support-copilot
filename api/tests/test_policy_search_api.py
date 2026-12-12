"""Unit tests for policy search input validation. No database needed: bad input is
rejected before the search runs."""

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg_pool import AsyncConnectionPool

from app.config import Settings
from app.llm.embeddings import EmbeddingError
from app.main import create_app
from app.rag import routes
from app.rag.search import MAX_K, MAX_QUERY_CHARS, PolicyHit, search_policies
from app.rag.vectors import is_zero_vector, to_pgvector
from tests.dashboard import TEST_DASHBOARD_SECRET, dashboard_client

# A port nothing listens on, so connections are refused immediately.
UNREACHABLE_DATABASE_URL = "postgresql://nobody:nothing@127.0.0.1:1/nowhere"


@pytest.fixture
def client() -> TestClient:
    settings = Settings(
        database_url=UNREACHABLE_DATABASE_URL,
        llm_mock=True,
        dashboard_api_token=TEST_DASHBOARD_SECRET,
    )
    return dashboard_client(create_app(settings))


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"q": ""},
        {"q": "   "},
        {"q": "x" * (MAX_QUERY_CHARS + 1)},
        {"q": "refund", "k": "0"},
        {"q": "refund", "k": str(MAX_K + 1)},
        {"q": "refund", "k": "many"},
    ],
)
def test_invalid_search_requests_are_rejected(client: TestClient, params: dict[str, str]) -> None:
    # No `with client:` on purpose: the app's lifespan (and its pool) is not started,
    # which proves validation rejects these requests before any database work.
    response = client.get("/policies/search", params=params)

    assert response.status_code == 422


def test_search_reports_503_when_database_is_unreachable(client: TestClient) -> None:
    with client:
        response = client.get("/policies/search", params={"q": "refund"})

    assert response.status_code == 503
    assert response.json() == {
        "detail": "policy search is unavailable: the database is unreachable"
    }


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (EmbeddingError("embedding request failed: Timeout"), "the embedding service failed"),
        (
            psycopg.errors.UndefinedTable("no policy_chunks"),
            "the policy index could not be queried",
        ),
        (
            psycopg.errors.DataException("different vector dimensions"),
            "the policy index could not be queried",
        ),
    ],
)
def test_search_failures_become_503_with_a_reason(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, error: Exception, reason: str
) -> None:
    async def failing_search(*args: object, **kwargs: object) -> list[PolicyHit]:
        raise error

    monkeypatch.setattr(routes, "search_policies", failing_search)
    client.app.state.pool = None  # type: ignore[attr-defined]  # lifespan not started
    response = client.get("/policies/search", params={"q": "refund"})

    assert response.status_code == 503
    assert response.json() == {"detail": f"policy search is unavailable: {reason}"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("query", "k"),
    [(" ", 4), ("x" * (MAX_QUERY_CHARS + 1), 4), ("refund", 0), ("refund", MAX_K + 1)],
)
async def test_search_function_validates_its_arguments(query: str, k: int) -> None:
    pool = AsyncConnectionPool(UNREACHABLE_DATABASE_URL, open=False)

    with pytest.raises(ValueError):  # noqa: PT011 (each case has its own message)
        await search_policies(pool, query, k, settings=Settings(llm_mock=True))


def test_to_pgvector_formats_and_validates() -> None:
    assert to_pgvector([0.5, -1, 0.0]) == "[0.5,-1.0,0.0]"
    with pytest.raises(ValueError, match="NaN"):
        to_pgvector([float("nan")])
    with pytest.raises(ValueError, match="dimension"):
        to_pgvector([])


def test_zero_vector_detection() -> None:
    assert is_zero_vector([0.0, 0.0])
    assert not is_zero_vector([0.0, 0.1])

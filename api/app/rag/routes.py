"""HTTP endpoint for policy search: `GET /policies/search?q=...&k=...`."""

import logging
from typing import Annotated

import psycopg
from fastapi import APIRouter, HTTPException, Query, Request, status
from psycopg_pool import PoolTimeout
from pydantic import BaseModel

from app.auth.dashboard import DASHBOARD_ACCESS, DASHBOARD_RESPONSES
from app.config import Settings
from app.llm.daily_budget import DailyBudgetError
from app.llm.embeddings import EmbeddingError, active_embedding_model
from app.rag.search import DEFAULT_K, MAX_K, MAX_QUERY_CHARS, PolicyHit, search_policies

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/policies",
    tags=["policies"],
    dependencies=[DASHBOARD_ACCESS],
    responses=DASHBOARD_RESPONSES,
)


class PolicySearchResponse(BaseModel):
    query: str
    embedding_model: str
    hits: list[PolicyHit]


@router.get(
    "/search",
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Search is unavailable"}},
)
async def search_policies_endpoint(
    request: Request,
    q: Annotated[str, Query(min_length=1, max_length=MAX_QUERY_CHARS, description="Question")],
    k: Annotated[int, Query(ge=1, le=MAX_K, description="Number of hits")] = DEFAULT_K,
) -> PolicySearchResponse:
    """Find the policy chunks most relevant to a question. Each hit has a citable chunk_id."""
    if not q.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="q must not be blank"
        )
    settings: Settings = request.app.state.settings
    try:
        hits = await search_policies(request.app.state.pool, q, k, settings=settings)
    except DailyBudgetError as error:
        raise search_unavailable(str(error), error) from error
    except EmbeddingError as error:
        raise search_unavailable("the embedding service failed", error) from error
    except (PoolTimeout, psycopg.OperationalError) as error:
        raise search_unavailable("the database is unreachable", error) from error
    except psycopg.Error as error:
        # For example a missing table (migrations not applied) or a vector that does
        # not fit the stored ones. Logged in full; the client gets a short reason.
        raise search_unavailable("the policy index could not be queried", error) from error
    return PolicySearchResponse(
        query=q, embedding_model=active_embedding_model(settings), hits=hits
    )


def search_unavailable(reason: str, error: Exception) -> HTTPException:
    # The error class only: messages can include the customer's query text.
    logger.warning("Policy search unavailable (%s): %s", reason, type(error).__name__)
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"policy search is unavailable: {reason}",
    )

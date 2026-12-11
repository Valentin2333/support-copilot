"""The LLM call log: one row in `llm_calls` per attempt of every chat and embedding call.

Who writes rows:

- Real mode: LiteLLM calls our callback after every attempt, success or failure
  (`app/llm/litellm_logging.py`). `chat.py` and `embeddings.py` pass the ticket, the
  purpose and the attempt number along as call metadata.
- Mock mode: `chat.py` and `embeddings.py` call `record_call` themselves, with
  `is_mock=True`, zero cost and estimated token counts, so the dashboard has data.

Logging is best-effort: `record_call` never raises, so a logging failure can never fail
the LLM call. Rows hold counts, timings, model names and exception class names only;
never prompt or completion text, provider error messages or customer data.

The log is off until `llm_call_logging(...)` installs a sink: the API (for its lifetime)
and the demo seed do; the eval suite and the ingest command do not.
"""

import logging
import math
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from typing import Literal, Protocol
from uuid import UUID, uuid4

from psycopg_pool import AsyncConnectionPool

from app.config import Settings

logger = logging.getLogger(__name__)

Purpose = Literal["classify", "draft", "judge", "embed", "other"]
CallStatus = Literal["ok", "error", "timeout"]
CostSource = Literal["provider", "price_map", "mock"]

# What a structured answer that fails validation is recorded as (the provider call
# itself succeeded and was paid for).
INVALID_OUTPUT_ERROR = "InvalidStructuredOutput"
POOL_TIMEOUT_SECONDS = 2.0
# The key under which `chat.py` and `embeddings.py` pass call details to LiteLLM.
METADATA_KEY = "llm_call"
CHARS_PER_TOKEN = 4  # a common rule of thumb for English text; only used in mock mode

_PURPOSE_BY_TASK: dict[str, Purpose] = {
    "classify": "classify",
    "draft_reply": "draft",
    "judge_reply": "judge",
}


@dataclass(frozen=True)
class LLMCallRecord:
    """One attempt of one LLM call, as stored in `llm_calls`."""

    purpose: Purpose
    model_requested: str
    status: CallStatus
    latency_ms: int
    model_used: str | None = None
    provider: str | None = None
    id: UUID = field(default_factory=uuid4)
    ticket_id: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    tokens_estimated: bool = False
    cost_usd: float | None = None
    cost_source: CostSource | None = None
    error_type: str | None = None
    attempt: int = 1
    fallback_used: bool = False
    is_mock: bool = False


class CallSink(Protocol):
    """Where records go. Production: `PostgresCallLog`; tests use a list."""

    async def record(self, call: LLMCallRecord) -> None: ...

    async def mark_invalid_output(self, call_id: UUID) -> None: ...


# The ticket is stored only if it exists, so a call made for an unknown or non-UUID id
# (an eval case, a deleted ticket) is still logged, without a ticket.
INSERT_SQL = """
INSERT INTO llm_calls (
    id, ticket_id, purpose, model_requested, model_used, provider,
    prompt_tokens, completion_tokens, total_tokens, tokens_estimated,
    cost_usd, cost_source, latency_ms, status, error_type, attempt, fallback_used, is_mock)
VALUES (
    %(id)s, (SELECT id FROM tickets WHERE id = %(ticket_uuid)s), %(purpose)s,
    %(model_requested)s, %(model_used)s, %(provider)s,
    %(prompt_tokens)s, %(completion_tokens)s, %(total_tokens)s, %(tokens_estimated)s,
    %(cost_usd)s, %(cost_source)s, %(latency_ms)s, %(status)s, %(error_type)s, %(attempt)s,
    %(fallback_used)s, %(is_mock)s)
"""

MARK_INVALID_SQL = """
UPDATE llm_calls SET status = 'error', error_type = %(error_type)s
WHERE id = %(id)s AND status = 'ok'
"""


class PostgresCallLog:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self.pool = pool

    async def record(self, call: LLMCallRecord) -> None:
        params = {**asdict(call), "ticket_uuid": as_uuid(call.ticket_id)}
        async with self.pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn:
            await conn.execute(INSERT_SQL, params)

    async def mark_invalid_output(self, call_id: UUID) -> None:
        async with self.pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn:
            await conn.execute(
                MARK_INVALID_SQL, {"id": call_id, "error_type": INVALID_OUTPUT_ERROR}
            )


# --- The active sink and the current ticket -------------------------------------------

_sink: CallSink | None = None
# Ids of answers that failed validation and whose row may not be written yet (in order,
# bounded: an id whose row was already written is never taken and ages out).
MAX_REMEMBERED_INVALID = 1000
_invalid_call_ids: dict[UUID, None] = {}
_logger_metadata: dict[str, object] = {}
# Set around a ticket's agent run; read by every LLM call made inside it, however deep.
_current_ticket_id: ContextVar[str | None] = ContextVar("llm_call_ticket_id", default=None)


@asynccontextmanager
async def llm_call_logging(sink: CallSink, settings: Settings) -> AsyncIterator[None]:
    """Log every LLM call made while this block runs to `sink`."""
    global _sink  # one log per process, like LiteLLM's own callback list
    previous, _sink = _sink, sink
    if not settings.llm_mock:
        # Imported here: mock mode never loads LiteLLM.
        from app.llm.litellm_logging import flush_litellm_logging, register_litellm_logging

        register_litellm_logging(settings)
    try:
        yield
    finally:
        if not settings.llm_mock:
            # LiteLLM reports successes from a background queue: write the last rows
            # before the caller closes the pool.
            await flush_litellm_logging()
        _sink = previous


@contextmanager
def ticket_scope(ticket_id: str) -> Iterator[None]:
    """Attribute every LLM call made inside this block to `ticket_id`."""
    token = _current_ticket_id.set(ticket_id)
    try:
        yield
    finally:
        _current_ticket_id.reset(token)


def current_ticket_id() -> str | None:
    return _current_ticket_id.get()


def logging_enabled() -> bool:
    return _sink is not None


async def record_call(call: LLMCallRecord) -> None:
    """Write one row. Never raises: a logging failure must not fail the LLM call."""
    sink = _sink
    if sink is None:
        return
    try:
        await sink.record(call)
    except Exception as error:
        # The class only: database messages can echo the parameters.
        logger.warning("Could not log an LLM call: %s", type(error).__name__)


async def record_invalid_output(call_id: UUID) -> None:
    """Mark a successful call whose answer failed validation. Never raises, never waits
    for LiteLLM.

    The row may not exist yet: LiteLLM writes success rows a moment later, from a
    background task. So the id is remembered here, and `take_invalid_output` lets the
    callback write the row as invalid in the first place. The UPDATE covers the other
    order, a row that was already written.
    """
    sink = _sink
    if sink is None:
        return
    _invalid_call_ids[call_id] = None
    while len(_invalid_call_ids) > MAX_REMEMBERED_INVALID:
        _invalid_call_ids.pop(next(iter(_invalid_call_ids)))
    try:
        await sink.mark_invalid_output(call_id)
    except Exception as error:
        logger.warning("Could not mark an LLM call as invalid: %s", type(error).__name__)


def take_invalid_output(call_id: UUID) -> bool:
    """True (once) if `call_id`'s answer was marked invalid before its row was written."""
    if call_id not in _invalid_call_ids:
        return False
    del _invalid_call_ids[call_id]
    return True


def set_logger_metadata(values: dict[str, object]) -> None:
    """Extra metadata sent with every LiteLLM call, for other loggers (Langfuse masking)."""
    _logger_metadata.clear()
    _logger_metadata.update(values)


# --- Helpers ------------------------------------------------------------------------------


def litellm_metadata(
    *,
    call_id: UUID,
    purpose: Purpose,
    model_requested: str,
    attempt: int = 1,
    fallback_used: bool = False,
) -> dict[str, object]:
    """The `metadata` argument of a LiteLLM call: what our callback needs to log it."""
    return {
        **_logger_metadata,
        METADATA_KEY: {
            "id": str(call_id),
            "ticket_id": current_ticket_id(),
            "purpose": purpose,
            "model_requested": model_requested,
            "attempt": attempt,
            "fallback_used": fallback_used,
        },
    }


def purpose_for_task(task: str) -> Purpose:
    return _PURPOSE_BY_TASK.get(task, "other")


def estimate_tokens(texts: Sequence[str]) -> int:
    """A rough token count for mock rows. Real rows use the provider's counts."""
    return sum(math.ceil(len(text) / CHARS_PER_TOKEN) for text in texts)


def elapsed_ms(started: float, ended: float) -> int:
    """Milliseconds between two `time.perf_counter()` readings."""
    return max(0, round((ended - started) * 1000))


def as_uuid(value: str | None) -> UUID | None:
    if value is None:
        return None
    try:
        return UUID(value)
    except ValueError:
        return None

"""Which LLM errors are worth retrying, and how long to wait before the next attempt.

Retryable (transient): timeouts, rate limits (429), server errors (5xx) and real
connection failures. Trying again a moment later often works. Everything else (bad key
401, bad request 400, unknown model 404, payment 402) fails the same way every time, so
it fails fast. LiteLLM's exceptions carry an HTTP-style `status_code`, which is what we
read.

One trap: LiteLLM raises `APIConnectionError` (status 500) both for a dropped
connection and for any error it does not recognise, including bugs in a request we
built. So that class is retried only when the error underneath it is a transport
failure; otherwise retrying, or switching to the fallback model, would only hide a bug.
"""

import random

RETRYABLE_STATUS_CODES = frozenset({408, 429})
# Exceptions underneath an APIConnectionError that mean the network failed (httpx,
# aiohttp and the standard library); compared by class name, so no HTTP library import.
TRANSPORT_ERROR_NAMES = frozenset(
    {
        "TransportError",  # httpx: base of connect, read, write and protocol errors
        "ClientConnectionError",  # aiohttp
        "ServerDisconnectedError",  # aiohttp
    }
)
MAX_CAUSE_DEPTH = 10


def is_retryable(error: BaseException) -> bool:
    if isinstance(error, TimeoutError | ConnectionError) or is_timeout(error):
        return True
    if _is_api_connection_error(error):
        return _caused_by_transport_failure(error)
    status = getattr(error, "status_code", None)
    return isinstance(status, int) and (status in RETRYABLE_STATUS_CODES or status >= 500)


def is_timeout(error: BaseException) -> bool:
    return isinstance(error, TimeoutError) or getattr(error, "status_code", None) == 408


def backoff_delay(retry: int, base_s: float, max_s: float, rng: random.Random) -> float:
    """Seconds to wait before retry number `retry` (1, 2, ...): "full jitter".

    The ceiling doubles with every retry (base, 2 x base, 4 x base, ...) up to `max_s`,
    and the actual wait is a random point below it, so many clients that failed at the
    same moment do not all come back at the same moment.
    """
    ceiling = min(max_s, base_s * 2 ** (retry - 1))
    return rng.uniform(0, ceiling)


def _is_api_connection_error(error: BaseException) -> bool:
    return any(cls.__name__ == "APIConnectionError" for cls in type(error).__mro__)


def _caused_by_transport_failure(error: BaseException) -> bool:
    """True if a cause or context of `error` (not `error` itself) is a network failure."""
    current = error.__cause__ or error.__context__
    for _ in range(MAX_CAUSE_DEPTH):
        if current is None:
            return False
        if isinstance(current, TimeoutError | ConnectionError):
            return True
        if any(cls.__name__ in TRANSPORT_ERROR_NAMES for cls in type(current).__mro__):
            return True
        current = current.__cause__ or current.__context__
    return False

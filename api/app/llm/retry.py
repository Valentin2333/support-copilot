"""Which LLM errors are worth retrying, and how long to wait before the next attempt.

Retryable (transient): timeouts, rate limits (429), server errors (5xx) and connection
errors. Trying again a moment later often works. Everything else (bad key 401, bad
request 400, unknown model 404, payment 402) fails the same way every time, so it fails
fast. LiteLLM's exceptions carry an HTTP-style `status_code`, which is what we read.
"""

import random

RETRYABLE_STATUS_CODES = frozenset({408, 429})


def is_retryable(error: BaseException) -> bool:
    if isinstance(error, TimeoutError | ConnectionError):
        return True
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

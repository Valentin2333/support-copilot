"""Pass vectors to PostgreSQL as pgvector text literals, cast in SQL with `%s::vector`.

This avoids the `pgvector` Python adapter, whose type registration needs the extension
to exist before every pooled connection is configured. We only ever write vectors;
reading them back is never needed.
"""

import math
from collections.abc import Sequence


def to_pgvector(values: Sequence[float]) -> str:
    """Format a vector as pgvector's text input, e.g. '[0.25,-1.0,0.0]'."""
    if not values:
        raise ValueError("a vector needs at least one dimension")
    if not all(math.isfinite(value) for value in values):
        raise ValueError("a vector cannot contain NaN or infinity")
    return "[" + ",".join(repr(float(value)) for value in values) + "]"


def is_zero_vector(values: Sequence[float]) -> bool:
    """Cosine distance to a zero vector is undefined (pgvector returns NaN)."""
    return not any(values)

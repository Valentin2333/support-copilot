#!/bin/sh
# Apply database migrations, load the seed policies for retrieval (idempotent:
# unchanged chunks are not embedded again), then start the API (the Dockerfile's CMD).
set -eu

python -m app.migrate
python -m app.rag.ingest
exec "$@"

#!/bin/sh
# Apply database migrations, then start the API (the Dockerfile's CMD).
set -eu

python -m app.migrate
exec "$@"

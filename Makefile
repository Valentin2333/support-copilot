# Shortcuts for macOS, Linux and CI. Windows has no make: run the commands under each
# target by hand (CLAUDE.md lists them). The eval suite runs in the API's environment.
#
#   make test     API tests (integration tests need `docker compose up -d db`) + eval unit tests
#   make lint     ruff, format check and mypy for the API and the eval suite
#   make eval     the eval suite (mock mode by default); pass flags with ARGS="--limit 5"

UV_API := uv run --project api

.PHONY: test lint eval

test:
	cd api && uv run pytest
	$(UV_API) pytest evals

lint:
	cd api && uv run ruff check && uv run ruff format --check && uv run mypy
	$(UV_API) ruff check evals
	$(UV_API) ruff format --check evals
	$(UV_API) mypy --config-file evals/mypy.ini evals

eval:
	$(UV_API) python -m evals.run $(ARGS)

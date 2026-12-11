"""Support Copilot's eval suite: a labelled ticket dataset, the runner, scorers and reports.

The suite imports the API's own `app` package, so it evaluates exactly the code that runs
in production. `app` is not an installed package (api/pyproject.toml has `package = false`),
so `api/` is added to the import path here, before any eval module imports from it. Run the
suite with the API's environment: `uv run --project api python -m evals.run` from the
repository root.
"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
API_DIR = REPO_ROOT / "api"

if str(API_DIR) not in sys.path:
    sys.path.append(str(API_DIR))

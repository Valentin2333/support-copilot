"""Helpers for calling the dashboard endpoints in tests, the way the dashboard's server does."""

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.auth.dashboard import ACTOR_HEADER

# Test-only token, 43 characters, never used for real. Different from the signing keys in
# tests/signed.py on purpose: the API refuses a token equal to a signing secret.
TEST_DASHBOARD_TOKEN = "test-only-dashboard-token-0123456789abcdefg"  # noqa: S105
TEST_DASHBOARD_SECRET = SecretStr(TEST_DASHBOARD_TOKEN)
AUTH_HEADERS = {"Authorization": f"Bearer {TEST_DASHBOARD_TOKEN}"}

TEST_ACTOR = "Test Operator"
# For the endpoints that change a ticket: who is acting.
ACTOR_HEADERS = {ACTOR_HEADER: TEST_ACTOR}


def dashboard_client(app: FastAPI) -> TestClient:
    """A TestClient that sends the dashboard token with every request. Signed requests
    (tests/signed.py) made with it still need their signature: the token never opens
    the webhook or the outbox."""
    return TestClient(app, headers=AUTH_HEADERS)

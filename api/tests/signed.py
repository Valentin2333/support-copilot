"""Helpers for calling the signed endpoints in tests."""

import json
from typing import Any

from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import SecretStr

from app.intake.signing import signed_headers

TEST_KEY = "test-only-webhook-key-0123456789abcdef"  # 38 characters, never used for real
TEST_KEY_BYTES = TEST_KEY.encode()
TEST_WEBHOOK_SECRET = SecretStr(TEST_KEY)


def signed_post(
    client: TestClient,
    path: str,
    payload: Any,
    *,
    key: bytes = TEST_KEY_BYTES,
    timestamp: int | None = None,
) -> Response:
    """POST `payload` as JSON with valid signature headers (unless told otherwise)."""
    body = json.dumps(payload).encode()
    headers = {
        "Content-Type": "application/json",
        **signed_headers(key, "POST", path, body, timestamp),
    }
    return client.post(path, content=body, headers=headers)

"""HMAC request signing for the webhook and outbox endpoints (see docs/adr/0005).

Every signed request carries two headers:

    X-Copilot-Timestamp: 1765450800          (unix seconds)
    X-Copilot-Signature: v1=<lowercase hex>  (HMAC-SHA256 with WEBHOOK_SECRET)

The signature covers, byte for byte:

    v1:{timestamp}:{METHOD}:{path}:{raw body}

METHOD is upper case, path is the URL path without the query string. Binding the method
and path means a captured request cannot be replayed against another endpoint; the
timestamp window limits how long it can be replayed at all.

Routes use `signed_body` (the verified raw bytes) or `signed_json(Model)` (the verified
body parsed with Pydantic) as a dependency. The order of checks is fixed: secret
configured (else 503), body size (413), signature and timestamp (401), payload (422).
The body is never parsed before the signature is verified.
"""

import hashlib
import hmac
import logging
import re
import time
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError

from app.config import Settings

logger = logging.getLogger(__name__)

TIMESTAMP_HEADER = "X-Copilot-Timestamp"
SIGNATURE_HEADER = "X-Copilot-Signature"
SIGNATURE_VERSION = "v1"
MIN_SECRET_CHARS = 32

_TIMESTAMP_SHAPE = re.compile(r"[0-9]{1,12}")
_SIGNATURE_SHAPE = re.compile(r"v1=([0-9a-f]{64})")

NOT_CONFIGURED = "webhook signing is not configured"
INVALID_SIGNATURE = "invalid signature"
TOO_LARGE = "request body is too large"


class InvalidSignature(Exception):
    """Any signature problem. Deliberately says nothing about which check failed."""


def signing_secret(settings: Settings) -> bytes | None:
    """The secret as bytes, or None if it is unset or too short to be safe."""
    if settings.webhook_secret is None:
        return None
    secret = settings.webhook_secret.get_secret_value()
    if len(secret) < MIN_SECRET_CHARS:
        return None
    return secret.encode()


def signing_string(timestamp: int, method: str, path: str, body: bytes) -> bytes:
    return f"{SIGNATURE_VERSION}:{timestamp}:{method.upper()}:{path}:".encode() + body


def sign(secret: bytes, timestamp: int, method: str, path: str, body: bytes) -> str:
    """The X-Copilot-Signature header value for a request."""
    digest = hmac.new(secret, signing_string(timestamp, method, path, body), hashlib.sha256)
    return f"{SIGNATURE_VERSION}={digest.hexdigest()}"


def signed_headers(
    secret: bytes, method: str, path: str, body: bytes, timestamp: int | None = None
) -> dict[str, str]:
    """Both headers for a request; used by tests, the runbook and server-side callers."""
    timestamp = int(time.time()) if timestamp is None else timestamp
    return {
        TIMESTAMP_HEADER: str(timestamp),
        SIGNATURE_HEADER: sign(secret, timestamp, method, path, body),
    }


def verify_signature(
    secret: bytes,
    *,
    timestamp_header: str | None,
    signature_header: str | None,
    method: str,
    path: str,
    body: bytes,
    now: float,
    tolerance_s: int,
) -> None:
    """Raise InvalidSignature unless the headers sign exactly this request, recently."""
    if timestamp_header is None or signature_header is None:
        raise InvalidSignature
    if not _TIMESTAMP_SHAPE.fullmatch(timestamp_header):
        raise InvalidSignature
    match = _SIGNATURE_SHAPE.fullmatch(signature_header)
    if match is None:
        raise InvalidSignature

    timestamp = int(timestamp_header)
    expected = sign(secret, timestamp, method, path, body).removeprefix("v1=")
    # Constant time: how much of the signature matched must not show in the timing.
    signature_ok = hmac.compare_digest(expected.encode(), match.group(1).encode())
    fresh = abs(now - timestamp) <= tolerance_s
    if not (signature_ok and fresh):
        raise InvalidSignature


async def read_capped_body(request: Request, max_bytes: int) -> bytes:
    """The raw body, refusing (413) as soon as it grows past `max_bytes`."""
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > max_bytes:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail=TOO_LARGE)
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > max_bytes:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail=TOO_LARGE)
        chunks.append(chunk)
    return b"".join(chunks)


async def signed_body(request: Request) -> bytes:
    """FastAPI dependency: the raw body of a correctly signed request."""
    settings: Settings = request.app.state.settings
    secret = signing_secret(settings)
    if secret is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=NOT_CONFIGURED)

    body = await read_capped_body(request, settings.webhook_max_body_bytes)
    try:
        verify_signature(
            secret,
            timestamp_header=request.headers.get(TIMESTAMP_HEADER),
            signature_header=request.headers.get(SIGNATURE_HEADER),
            method=request.method,
            path=request.url.path,
            body=body,
            now=time.time(),
            tolerance_s=settings.webhook_tolerance_s,
        )
    except InvalidSignature:
        logger.warning("Rejected a request to %s: invalid signature", request.url.path)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=INVALID_SIGNATURE) from None
    return body


def signed_json[ModelT: BaseModel](model: type[ModelT]) -> Callable[..., Awaitable[ModelT]]:
    """FastAPI dependency factory: the verified body, parsed and validated as `model`.

    Invalid JSON or a payload that does not fit the model is a 422, in FastAPI's usual
    error format but without echoing the submitted values back.
    """

    async def dependency(body: Annotated[bytes, Depends(signed_body)]) -> ModelT:
        try:
            return model.model_validate_json(body)
        except ValidationError as error:
            errors = error.errors(include_url=False, include_input=False, include_context=False)
            raise RequestValidationError(
                [{**item, "loc": ("body", *item["loc"])} for item in errors]
            ) from None

    return dependency


def signed_endpoint_docs(model: type[BaseModel] | None = None) -> dict[str, Any]:
    """OpenAPI extras for a signed route: the headers, and the JSON body it expects.

    The body is read by the signing dependency rather than declared as a parameter
    (FastAPI would otherwise parse it before the signature is checked), so it is
    described here instead.
    """
    header = {"in": "header", "required": True, "schema": {"type": "string"}}
    extra: dict[str, Any] = {
        "parameters": [
            {**header, "name": TIMESTAMP_HEADER, "description": "Unix time in seconds."},
            {**header, "name": SIGNATURE_HEADER, "description": "v1=<hex HMAC-SHA256>."},
        ]
    }
    if model is not None:
        extra["requestBody"] = {
            "required": True,
            "content": {"application/json": {"schema": model.model_json_schema()}},
        }
    return extra


SIGNED_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_401_UNAUTHORIZED: {"description": "Missing, invalid or expired signature"},
    status.HTTP_413_CONTENT_TOO_LARGE: {"description": "Body larger than the limit"},
    status.HTTP_503_SERVICE_UNAVAILABLE: {
        "description": "Signing not configured, or the database is unavailable"
    },
}

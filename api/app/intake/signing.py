"""HMAC request signing for the webhook and outbox endpoints (see docs/adr/0005).

Every signed request carries two headers:

    X-Copilot-Timestamp: 1765450800          (unix seconds)
    X-Copilot-Signature: v1=<lowercase hex>  (HMAC-SHA256 with the endpoint's secret)

One secret per caller role: WEBHOOK_SECRET signs `POST /webhooks/email` (n8n only);
OUTBOX_SECRET signs the outbox endpoints (n8n only); TEST_FORM_SECRET signs
`POST /webhooks/test-form` (the dashboard's server only, docs/adr/0007). Whoever can only
create tickets cannot read or settle the outbox, and the dashboard's server cannot pose
as n8n.

The signature covers, byte for byte:

    v1:{timestamp}:{METHOD}:{path}:{raw body}

METHOD is upper case, path is the URL path without the query string. Binding the method
and path means a captured request cannot be replayed against another endpoint; the
timestamp window limits how long it can be replayed at all.

Routes use `signed_json(Model, key)` (the verified body parsed with Pydantic) as a
dependency; it is a `SignedJson` instance, so tests can find it in a route's
dependencies. The order of checks is fixed: secret
configured (else 503), body size (413), signature and timestamp (401), payload (422).
The body is never parsed before the signature is verified.
"""

import hashlib
import hmac
import logging
import re
import time
from typing import Any, Literal

from fastapi import HTTPException, Request, status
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

# Which secret signs an endpoint: WEBHOOK_SECRET or OUTBOX_SECRET.
SigningKey = Literal["webhook", "outbox", "test_form"]
SECRET_VARIABLES: dict[SigningKey, str] = {
    "webhook": "WEBHOOK_SECRET",
    "outbox": "OUTBOX_SECRET",
    "test_form": "TEST_FORM_SECRET",
}

INVALID_SIGNATURE = "invalid signature"
TOO_LARGE = "request body is too large"


class InvalidSignature(Exception):
    """Any signature problem. Deliberately says nothing about which check failed."""


def configured_secret(settings: Settings, key: SigningKey) -> str | None:
    """The raw configured value, whatever its length."""
    secrets = {
        "webhook": settings.webhook_secret,
        "outbox": settings.outbox_secret,
        "test_form": settings.test_form_secret,
    }
    value = secrets[key]
    return value.get_secret_value() if value is not None else None


def signing_secret(settings: Settings, key: SigningKey) -> bytes | None:
    """The secret as bytes, or None if it is unset or too short to be safe. The test-form
    secret is also refused when it equals any other credential: the dashboard's server
    holds it, and it must not open anything n8n or the dashboard token can."""
    secret = configured_secret(settings, key)
    if secret is None or len(secret) < MIN_SECRET_CHARS:
        return None
    if key == "test_form" and secret in other_credentials(settings):
        return None
    return secret.encode()


def other_credentials(settings: Settings) -> set[str]:
    """WEBHOOK_SECRET, OUTBOX_SECRET and DASHBOARD_API_TOKEN, as configured."""
    token = settings.dashboard_api_token
    values = [
        configured_secret(settings, "webhook"),
        configured_secret(settings, "outbox"),
        token.get_secret_value() if token is not None else None,
    ]
    return {value for value in values if value}


def not_configured_message(key: SigningKey) -> str:
    return f"{key} signing is not configured"


class RejectionLog:
    """Logs rejected requests at most once per interval, with a count of the rest, so
    a flood of bad requests cannot flood the log. Only the route template is logged
    (a constant from our code), never anything the caller sent. `reason` is a constant
    too: 'invalid signature' here, 'invalid dashboard token' in app/auth/dashboard.py."""

    def __init__(
        self,
        interval_seconds: float = 60.0,
        reason: str = INVALID_SIGNATURE,
        log: logging.Logger = logger,
    ) -> None:
        self.interval_seconds = interval_seconds
        self.reason = reason
        self.log = log
        self._last_logged: float | None = None
        self._not_logged = 0

    def record(self, route: str) -> None:
        now = time.monotonic()
        if self._last_logged is not None and now - self._last_logged < self.interval_seconds:
            self._not_logged += 1
            return
        self.log.warning(
            "Rejected a request to %s: %s (%d more rejected since the last warning)",
            route,
            self.reason,
            self._not_logged,
        )
        self._last_logged = now
        self._not_logged = 0


rejections = RejectionLog()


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


async def verified_body(request: Request, key: SigningKey) -> bytes:
    """The raw body of a request correctly signed with the `key` secret."""
    settings: Settings = request.app.state.settings
    secret = signing_secret(settings, key)
    if secret is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=not_configured_message(key))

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
        rejections.record(route_template(request))
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=INVALID_SIGNATURE) from None
    return body


def route_template(request: Request) -> str:
    """The matched route as declared in code (`/outbox/{ticket_id}/result`)."""
    return str(getattr(request.scope.get("route"), "path_format", "unknown route"))


class SignedJson[ModelT: BaseModel]:
    """FastAPI dependency: the body signed with the `key` secret, parsed and validated as
    `model`.

    Invalid JSON or a payload that does not fit the model is a 422, in FastAPI's usual
    error format but without echoing the submitted values back.
    """

    def __init__(self, model: type[ModelT], key: SigningKey) -> None:
        self.model = model
        self.key = key

    async def __call__(self, request: Request) -> ModelT:
        body = await verified_body(request, self.key)
        try:
            return self.model.model_validate_json(body)
        except ValidationError as error:
            errors = error.errors(include_url=False, include_input=False, include_context=False)
            raise RequestValidationError(
                [{**item, "loc": ("body", *item["loc"])} for item in errors]
            ) from None


def signed_json[ModelT: BaseModel](model: type[ModelT], key: SigningKey) -> SignedJson[ModelT]:
    return SignedJson(model, key)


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

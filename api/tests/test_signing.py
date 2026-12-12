"""Request signing: the verifier itself, and the dependency on the real signed routes.

Every request here is rejected (or accepted) before any database work, so the app runs
without its lifespan: no pool, no agent.
"""

import hashlib
import hmac
import json
import logging
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings
from app.intake.signing import (
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    InvalidSignature,
    RejectionLog,
    SigningKey,
    sign,
    signed_headers,
    signing_secret,
    signing_string,
    verify_signature,
)
from app.main import create_app
from tests.signed import (
    TEST_FORM_KEY_BYTES,
    TEST_FORM_SECRET,
    TEST_KEY,
    TEST_KEY_BYTES,
    TEST_OUTBOX_KEY_BYTES,
    TEST_OUTBOX_SECRET,
    TEST_WEBHOOK_SECRET,
    signed_post,
)

UNREACHABLE_DATABASE_URL = "postgresql://nobody:nothing@127.0.0.1:1/nowhere"
NOW = 1_765_450_800
PATH = "/webhooks/email"
BODY = b'{"hello": "world"}'


def verify(**changes: Any) -> None:
    """verify_signature for a correctly signed request, with `changes` applied."""
    arguments: dict[str, Any] = {
        "timestamp_header": str(NOW),
        "signature_header": sign(TEST_KEY_BYTES, NOW, "POST", PATH, BODY),
        "method": "POST",
        "path": PATH,
        "body": BODY,
        "now": NOW,
        "tolerance_s": 300,
    }
    secret = changes.pop("secret", TEST_KEY_BYTES)
    verify_signature(secret, **(arguments | changes))


# --- The verifier ------------------------------------------------------------------


def test_the_signed_string_is_exactly_the_documented_format() -> None:
    assert signing_string(NOW, "post", PATH, BODY) == (
        b'v1:1765450800:POST:/webhooks/email:{"hello": "world"}'
    )
    expected = hmac.new(
        TEST_KEY_BYTES, b'v1:1765450800:POST:/webhooks/email:{"hello": "world"}', hashlib.sha256
    ).hexdigest()
    assert sign(TEST_KEY_BYTES, NOW, "POST", PATH, BODY) == f"v1={expected}"


def test_a_correct_signature_is_accepted() -> None:
    verify()
    verify(now=NOW + 300)  # the window's edges are inside it
    verify(now=NOW - 300)


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"secret": b"another-secret-that-is-long-enough-0123"}, id="wrong secret"),
        pytest.param({"body": BODY + b" "}, id="body tampered"),
        pytest.param({"body": b""}, id="body dropped"),
        pytest.param({"path": "/outbox/claim"}, id="path swapped"),
        pytest.param({"path": PATH + "/"}, id="path changed"),
        pytest.param({"method": "PUT"}, id="method swapped"),
        pytest.param({"now": NOW + 301}, id="stale timestamp"),
        pytest.param({"now": NOW - 301}, id="future timestamp"),
        pytest.param({"timestamp_header": str(NOW + 1)}, id="timestamp changed"),
        pytest.param({"timestamp_header": None}, id="timestamp missing"),
        pytest.param({"signature_header": None}, id="signature missing"),
        pytest.param({"timestamp_header": "1765450800.5"}, id="timestamp not an integer"),
        pytest.param({"timestamp_header": " 1765450800"}, id="timestamp with space"),
        pytest.param({"timestamp_header": "+1765450800"}, id="timestamp with sign"),
        pytest.param({"timestamp_header": ""}, id="timestamp empty"),
        pytest.param({"signature_header": ""}, id="signature empty"),
    ],
)
def test_anything_else_is_rejected(changes: dict[str, Any]) -> None:
    with pytest.raises(InvalidSignature):
        verify(**changes)


@pytest.mark.parametrize(
    "transform",
    [
        pytest.param(lambda value: value.removeprefix("v1="), id="no version"),
        pytest.param(lambda value: "v2=" + value.removeprefix("v1="), id="other version"),
        pytest.param(lambda value: value.upper().replace("V1=", "v1="), id="upper-case hex"),
        pytest.param(lambda value: value[:-2], id="truncated"),
        pytest.param(lambda value: value + "00", id="too long"),
        pytest.param(lambda value: value + " ", id="trailing space"),
    ],
)
def test_malformed_signature_headers_are_rejected(transform: Any) -> None:
    good = sign(TEST_KEY_BYTES, NOW, "POST", PATH, BODY)
    with pytest.raises(InvalidSignature):
        verify(signature_header=transform(good))


@pytest.mark.parametrize("key", ["webhook", "outbox"])
def test_the_secret_must_be_set_and_long_enough(key: SigningKey) -> None:
    def with_secrets(value: SecretStr | None) -> Settings:
        return Settings(webhook_secret=value, outbox_secret=value)

    assert signing_secret(with_secrets(None), key) is None
    assert signing_secret(with_secrets(SecretStr("x" * 31)), key) is None
    assert signing_secret(with_secrets(SecretStr("x" * 32)), key) == b"x" * 32


def test_each_endpoint_group_has_its_own_secret() -> None:
    both = Settings(webhook_secret=TEST_WEBHOOK_SECRET, outbox_secret=TEST_OUTBOX_SECRET)

    assert signing_secret(both, "webhook") == TEST_KEY.encode()
    assert signing_secret(both, "outbox") == TEST_OUTBOX_KEY_BYTES


@pytest.mark.parametrize("other", ["webhook_secret", "outbox_secret", "dashboard_api_token"])
def test_the_test_form_secret_must_differ_from_every_other_credential(other: str) -> None:
    """The dashboard's server holds it: it must not double as n8n's or as the token."""
    distinct = Settings(
        webhook_secret=TEST_WEBHOOK_SECRET,
        outbox_secret=TEST_OUTBOX_SECRET,
        test_form_secret=TEST_FORM_SECRET,
        dashboard_api_token=None,
    )
    reused = distinct.model_copy(update={other: TEST_FORM_SECRET})

    assert signing_secret(distinct, "test_form") == TEST_FORM_KEY_BYTES
    assert signing_secret(reused, "test_form") is None


def test_rejections_are_logged_at_most_once_per_interval(
    caplog: pytest.LogCaptureFixture,
) -> None:
    log = RejectionLog(interval_seconds=3600)

    with caplog.at_level(logging.WARNING, logger="app.intake.signing"):
        for _ in range(50):
            log.record("/webhooks/email")

    assert len(caplog.records) == 1
    log.interval_seconds = 0
    with caplog.at_level(logging.WARNING, logger="app.intake.signing"):
        log.record("/webhooks/email")
    assert "49 more rejected" in caplog.records[-1].getMessage()


# --- The dependency on the real routes ---------------------------------------------


def make_client(
    secret: SecretStr | None = TEST_WEBHOOK_SECRET,
    outbox_secret: SecretStr | None = TEST_OUTBOX_SECRET,
    **settings: Any,
) -> TestClient:
    app = create_app(
        Settings(
            database_url=UNREACHABLE_DATABASE_URL,
            llm_mock=True,
            webhook_secret=secret,
            outbox_secret=outbox_secret,
            **settings,
        )
    )
    app.state.pool = None  # lifespan not started: any database access would fail loudly
    app.state.intake = None
    return TestClient(app)


@pytest.fixture
def client() -> TestClient:
    return make_client()


SIGNED_PATHS = [
    "/webhooks/email",
    "/outbox/claim",
    "/outbox/8c0f6f4e-4f7a-4d36-9f55-2f0a5f0f9b0e/result",
]
OUTBOX_PATHS = SIGNED_PATHS[1:]


@pytest.mark.parametrize("secret", [None, SecretStr("too-short-secret")], ids=["unset", "short"])
def test_without_a_usable_webhook_secret_the_webhook_answers_503(
    secret: SecretStr | None,
) -> None:
    client = make_client(secret=secret)

    # Even a request signed with that short secret is refused: fail closed.
    key = secret.get_secret_value().encode() if secret else TEST_KEY_BYTES
    response = signed_post(client, "/webhooks/email", {}, key=key)
    outbox_still_works = signed_post(client, "/outbox/claim", {})

    assert response.status_code == 503
    assert response.json() == {"detail": "webhook signing is not configured"}
    assert outbox_still_works.status_code == 422  # signed fine; the payload is empty


@pytest.mark.parametrize("path", OUTBOX_PATHS)
@pytest.mark.parametrize("secret", [None, SecretStr("too-short-secret")], ids=["unset", "short"])
def test_without_a_usable_outbox_secret_the_outbox_answers_503(
    path: str, secret: SecretStr | None
) -> None:
    client = make_client(outbox_secret=secret)

    key = secret.get_secret_value().encode() if secret else TEST_OUTBOX_KEY_BYTES
    response = signed_post(client, path, {}, key=key)
    webhook_still_works = signed_post(client, "/webhooks/email", {})

    assert response.status_code == 503
    assert response.json() == {"detail": "outbox signing is not configured"}
    assert webhook_still_works.status_code == 422


@pytest.mark.parametrize("path", OUTBOX_PATHS)
def test_the_webhook_secret_does_not_open_the_outbox(client: TestClient, path: str) -> None:
    response = signed_post(client, path, {}, key=TEST_KEY_BYTES)

    assert response.status_code == 401


def test_the_outbox_secret_does_not_open_the_webhook(client: TestClient) -> None:
    response = signed_post(client, "/webhooks/email", {}, key=TEST_OUTBOX_KEY_BYTES)

    assert response.status_code == 401


def test_a_rejection_logs_the_route_not_what_the_caller_sent(
    client: TestClient, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.intake.signing.rejections", RejectionLog())

    with caplog.at_level(logging.WARNING, logger="app.intake.signing"):
        client.post("/outbox/8c0f6f4e-4f7a-4d36-9f55-2f0a5f0f9b0e%0aFAKE%20LOG/result", json={})
        client.post("/outbox/8c0f6f4e-4f7a-4d36-9f55-2f0a5f0f9b0e/result", json={})

    [record] = caplog.records  # the second rejection is only counted
    assert "/outbox/{ticket_id}/result" in record.getMessage()
    assert "FAKE" not in caplog.text
    assert "8c0f6f4e" not in caplog.text


@pytest.mark.parametrize("path", SIGNED_PATHS)
def test_unsigned_requests_are_rejected_everywhere(client: TestClient, path: str) -> None:
    response = client.post(path, json={})

    assert response.status_code == 401
    assert response.json() == {"detail": "invalid signature"}


def signed_raw(
    client: TestClient, path: str, body: bytes, headers: dict[str, str] | None = None
) -> Any:
    signed = signed_headers(TEST_KEY_BYTES, "POST", path, body)
    return client.post(path, content=body, headers={**signed, **(headers or {})})


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({SIGNATURE_HEADER: "v1=" + "0" * 64}, id="wrong signature"),
        pytest.param({TIMESTAMP_HEADER: str(int(time.time()) - 301)}, id="stale"),
        pytest.param({TIMESTAMP_HEADER: str(int(time.time()) + 301)}, id="future"),
        pytest.param({TIMESTAMP_HEADER: "soon"}, id="not an integer"),
    ],
)
def test_bad_signature_headers_get_the_same_generic_401(
    client: TestClient, headers: dict[str, str]
) -> None:
    response = signed_raw(client, "/webhooks/email", b"{}", headers)

    assert response.status_code == 401
    assert response.json() == {"detail": "invalid signature"}


def test_a_signature_for_another_endpoint_is_rejected(client: TestClient) -> None:
    body = json.dumps({"claim_id": "8c0f6f4e-4f7a-4d36-9f55-2f0a5f0f9b0e", "limit": 1}).encode()
    headers = signed_headers(TEST_KEY_BYTES, "POST", "/outbox/claim", body)

    response = client.post("/webhooks/email", content=body, headers=headers)

    assert response.status_code == 401


def test_the_query_string_is_not_signed_and_does_not_matter(client: TestClient) -> None:
    body = b"{}"
    headers = signed_headers(TEST_KEY_BYTES, "POST", "/webhooks/email", body)

    response = client.post("/webhooks/email?x=1", content=body, headers=headers)

    assert response.status_code == 422  # signature accepted; the empty payload is not


def test_an_oversize_body_is_refused_before_the_signature_is_checked() -> None:
    client = make_client(webhook_max_body_bytes=1024)
    body = b'{"text": "' + b"x" * 1100 + b'"}'

    unsigned = client.post("/webhooks/email", content=body)
    signed = signed_raw(client, "/webhooks/email", body)

    assert unsigned.status_code == 413
    assert signed.status_code == 413
    assert signed.json() == {"detail": "request body is too large"}


def test_an_oversize_body_without_content_length_is_refused() -> None:
    client = make_client(webhook_max_body_bytes=1024)

    def chunks() -> Any:
        for _ in range(3):
            yield b"x" * 600

    response = client.post("/webhooks/email", content=chunks())  # chunked: no Content-Length

    assert response.status_code == 413


def test_a_body_at_the_limit_is_read(client: TestClient) -> None:
    client = make_client(webhook_max_body_bytes=1024)
    body = b" " * 1022 + b"{}"

    response = signed_raw(client, "/webhooks/email", body)

    assert response.status_code == 422  # read and verified; then the payload is checked


def test_invalid_json_is_a_422_after_the_signature(client: TestClient) -> None:
    response = signed_raw(client, "/webhooks/email", b"{not json")

    assert response.status_code == 422
    [error] = response.json()["detail"]
    assert error["type"] == "json_invalid"
    assert "input" not in error  # submitted values are never echoed back


def test_signed_routes_document_their_headers_and_body(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()

    operation = schema["paths"]["/webhooks/email"]["post"]
    names = {parameter["name"] for parameter in operation["parameters"]}
    assert {TIMESTAMP_HEADER, SIGNATURE_HEADER} <= names
    body_schema = operation["requestBody"]["content"]["application/json"]["schema"]
    assert "message_id" in body_schema["properties"]
    assert "reply_to" not in body_schema["properties"]

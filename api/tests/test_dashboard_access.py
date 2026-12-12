"""Who may call what: the dashboard token, the signed endpoints and the public ones.

The route lists below are built from the app's own route table, so a new route is
covered without anyone remembering to add it here: it must be public by name, signed
(with the HMAC dependency, and under /webhooks or /outbox), or protected by the
dashboard token. Anything that is not an API route (a mount, a plain Starlette route)
fails unless it is one of FastAPI's documentation routes.

Every request here is refused before any database work, so the app runs without its
lifespan (no pool, no agent).
"""

import json
import logging
import re
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient
from pydantic import SecretStr
from starlette.applications import Starlette

from app.auth import dashboard
from app.auth.dashboard import (
    ACTOR_HEADER,
    DASHBOARD_ACCESS,
    MAX_ACTOR_CHARS,
    NOT_CONFIGURED,
    UNAUTHORIZED,
    InvalidActor,
    dashboard_token,
    parse_actor,
    require_dashboard_token,
    token_matches,
)
from app.config import Settings
from app.intake.signing import INVALID_SIGNATURE, RejectionLog, SignedJson, signed_headers
from app.main import create_app
from tests.dashboard import (
    ACTOR_HEADERS,
    AUTH_HEADERS,
    TEST_DASHBOARD_SECRET,
    TEST_DASHBOARD_TOKEN,
)
from tests.signed import (
    TEST_FORM_SECRET,
    TEST_KEY,
    TEST_OUTBOX_SECRET,
    TEST_WEBHOOK_SECRET,
    key_for,
)

UNREACHABLE_DATABASE_URL = "postgresql://nobody:nothing@127.0.0.1:1/nowhere"
SAMPLE_ID = "8c0f6f4e-4f7a-4d36-9f55-2f0a5f0f9b0e"

# The only routes anyone may call without a credential.
PUBLIC_ROUTES = {("GET", "/health"), ("GET", "/health/ready")}
# Routes that are not API routes: FastAPI's documentation (not served in production).
DOCS_PATHS = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}
# Routes under these prefixes must be signed with HMAC (app/intake/signing.py).
SIGNED_PREFIXES = ("/webhooks/", "/outbox/")


def make_app(**changes: Any) -> FastAPI:
    settings: dict[str, Any] = {
        "database_url": UNREACHABLE_DATABASE_URL,
        "llm_mock": True,
        "webhook_secret": TEST_WEBHOOK_SECRET,
        "outbox_secret": TEST_OUTBOX_SECRET,
        "test_form_secret": TEST_FORM_SECRET,
        "dashboard_api_token": TEST_DASHBOARD_SECRET,
    }
    app = create_app(Settings(**(settings | changes)))
    app.state.pool = None  # lifespan not started: any database access would fail loudly
    app.state.intake = None
    return app


def guards_of(dependant: Dependant) -> set[str]:
    """Which credentials a route's dependency tree checks: 'token', 'signature' or both."""
    found: set[str] = set()
    pending = list(dependant.dependencies)
    while pending:
        dependency = pending.pop()
        if dependency.call is require_dashboard_token:
            found.add("token")
        if isinstance(dependency.call, SignedJson):
            found.add("signature")
        pending.extend(dependency.dependencies)
    return found


def route_guards(app: FastAPI) -> tuple[dict[tuple[str, str], set[str]], list[str]]:
    """Every API route (routers included) with its guards, and a problem for every other
    route that is not an allowed documentation route."""
    guards: dict[tuple[str, str], set[str]] = {}
    others: list[str] = []
    for context in iter_route_contexts(app.routes):
        path = str(context.path)
        route = context.original_route
        if not isinstance(route, APIRoute):
            if path not in DOCS_PATHS:
                others.append(f"{path}: not an API route ({type(route).__name__})")
            continue
        for method in sorted(context.methods or ()):
            guards[(method, path)] = guards_of(context.dependant)
    return guards, others


def route_problems(app: FastAPI) -> list[str]:
    """Every route that is not exactly one of: public by name, signed (and under
    /webhooks or /outbox), or protected by the dashboard token."""
    guards, problems = route_guards(app)
    for (method, path), found in guards.items():
        if (method, path) in PUBLIC_ROUTES:
            expected: set[str] = set()
        elif path.startswith(SIGNED_PREFIXES):
            expected = {"signature"}
        else:
            expected = {"token"}
        if found != expected:
            problems.append(f"{method} {path}: guarded by {sorted(found)}, not {sorted(expected)}")
    return problems


GUARDS, _ = route_guards(make_app())
ALL_ROUTES = sorted(GUARDS)
DASHBOARD_ROUTES = [route for route in ALL_ROUTES if GUARDS[route] == {"token"}]
SIGNED_ROUTES = [route for route in ALL_ROUTES if GUARDS[route] == {"signature"}]


def concrete(path: str) -> str:
    """The route with a sample value for each path parameter. Any value works: access is
    checked before the parameters are validated."""
    return re.sub(r"\{[^}]+\}", SAMPLE_ID, path)


def call(client: TestClient, method: str, path: str, headers: dict[str, str] | None = None) -> Any:
    body = b"{}" if method == "POST" else None
    return client.request(method, concrete(path), content=body, headers=headers or {})


@pytest.fixture
def client() -> TestClient:
    return TestClient(make_app())


# --- The route table -------------------------------------------------------------------


def test_every_route_is_public_signed_or_protected_by_the_dashboard_token() -> None:
    assert route_problems(make_app()) == []
    assert route_problems(make_app(app_env="production")) == []


def test_the_guard_catches_unguarded_and_foreign_routes() -> None:
    """Plants what the guard must catch, in a test-only app."""
    app = make_app()

    async def handler() -> dict[str, str]:
        return {}

    app.add_api_route("/outbox/unsigned", handler, methods=["POST"])
    app.add_api_route("/tickets-export", handler, methods=["GET"])
    app.add_api_route(
        "/webhooks/by-token", handler, methods=["POST"], dependencies=[DASHBOARD_ACCESS]
    )
    app.mount("/static", Starlette())

    problems = route_problems(app)

    assert len(problems) == 4, problems
    for planted in ("POST /outbox/unsigned", "GET /tickets-export", "POST /webhooks/by-token"):
        assert any(problem.startswith(planted) for problem in problems), planted
    assert any(problem.startswith("/static: not an API route") for problem in problems)


def test_the_route_lists_are_not_empty() -> None:
    """Guards the guard: an empty list would make the parametrized tests pass vacuously."""
    assert ("GET", "/tickets") in DASHBOARD_ROUTES
    assert ("POST", "/tickets/{ticket_id}/decision") in DASHBOARD_ROUTES
    assert ("GET", "/mock-shopify/orders/{number}") in DASHBOARD_ROUTES
    assert ("GET", "/dashboard/config") in DASHBOARD_ROUTES
    assert ("POST", "/webhooks/email") in SIGNED_ROUTES
    assert ("POST", "/webhooks/test-form") in SIGNED_ROUTES
    assert ("POST", "/outbox/claim") in SIGNED_ROUTES
    assert set(PUBLIC_ROUTES) <= set(ALL_ROUTES)


# --- Dashboard routes -------------------------------------------------------------------


@pytest.mark.parametrize(("method", "path"), DASHBOARD_ROUTES)
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer wrong-token-of-a-plausible-length-0123456789"},
        {"Authorization": f"Bearer {TEST_DASHBOARD_TOKEN}x"},
        {"Authorization": f"Bearer {TEST_DASHBOARD_TOKEN[:-1]}"},
        {"Authorization": f"Basic {TEST_DASHBOARD_TOKEN}"},
        {"Authorization": TEST_DASHBOARD_TOKEN},
        {"X-Dashboard-Token": TEST_DASHBOARD_TOKEN},
    ],
    ids=["none", "wrong", "longer", "shorter", "basic", "no-scheme", "other-header"],
)
def test_dashboard_routes_refuse_a_missing_or_wrong_token(
    client: TestClient, method: str, path: str, headers: dict[str, str]
) -> None:
    response = call(client, method, path, headers)

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json() == {"detail": UNAUTHORIZED}


@pytest.mark.parametrize(("method", "path"), DASHBOARD_ROUTES)
def test_dashboard_routes_do_not_accept_a_signature(
    client: TestClient, method: str, path: str
) -> None:
    """Correct HMAC headers, with the webhook key, for this exact request: still 401."""
    body = b"{}" if method == "POST" else b""
    url = concrete(path)
    headers = signed_headers(TEST_KEY.encode(), method, url, body)

    response = client.request(method, url, content=body or None, headers=headers)

    assert response.status_code == 401


@pytest.mark.parametrize(("method", "path"), DASHBOARD_ROUTES)
@pytest.mark.parametrize(
    "token",
    [None, SecretStr(""), SecretStr("x" * 31), TEST_WEBHOOK_SECRET, TEST_OUTBOX_SECRET],
    ids=["unset", "empty", "too-short", "same-as-webhook-secret", "same-as-outbox-secret"],
)
def test_dashboard_routes_fail_closed_without_a_usable_token(
    method: str, path: str, token: SecretStr | None
) -> None:
    client = TestClient(make_app(dashboard_api_token=token))
    presented = token.get_secret_value() if token else "anything"

    response = call(client, method, path, {"Authorization": f"Bearer {presented}"})

    assert response.status_code == 503
    assert response.json() == {"detail": NOT_CONFIGURED}


def test_the_right_token_passes_the_check(client: TestClient) -> None:
    """Past the token, the request reaches validation (no database needed for a 422)."""
    response = client.get("/stats", params={"days": 0}, headers=AUTH_HEADERS)

    assert response.status_code == 422


def test_the_scheme_name_is_case_insensitive(client: TestClient) -> None:
    headers = {"Authorization": f"bearer {TEST_DASHBOARD_TOKEN}"}

    assert client.get("/stats", params={"days": 0}, headers=headers).status_code == 422


def test_token_rules() -> None:
    def settings(token: str | None) -> Settings:
        return Settings(
            webhook_secret=TEST_WEBHOOK_SECRET,
            outbox_secret=TEST_OUTBOX_SECRET,
            dashboard_api_token=SecretStr(token) if token is not None else None,
        )

    assert dashboard_token(settings(None)) is None
    assert dashboard_token(settings("y" * 31)) is None
    assert dashboard_token(settings("y" * 32)) == b"y" * 32
    assert dashboard_token(settings(TEST_KEY)) is None  # the webhook secret


def test_token_comparison() -> None:
    expected = TEST_DASHBOARD_TOKEN.encode()

    assert token_matches(expected, TEST_DASHBOARD_TOKEN)
    assert not token_matches(expected, TEST_DASHBOARD_TOKEN.upper())
    assert not token_matches(expected, "")
    assert not token_matches(expected, TEST_DASHBOARD_TOKEN + " ")
    assert not token_matches(expected, "ü" * 40)  # non-ASCII input is compared, not an error


def test_rejections_are_logged_with_the_route_template_and_rate_limited(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    log = RejectionLog(reason="invalid dashboard token", log=dashboard.logger)
    monkeypatch.setattr(dashboard, "rejections", log)

    with caplog.at_level(logging.WARNING, logger="app.auth.dashboard"):
        for _ in range(5):
            client.get(f"/tickets/{SAMPLE_ID}%0aFAKE%20LOG", headers={"Authorization": "Bearer x"})

    [record] = caplog.records
    message = record.getMessage()
    assert "/tickets/{ticket_id}" in message
    assert "invalid dashboard token" in message
    assert SAMPLE_ID not in message
    assert "FAKE" not in message
    assert "Bearer" not in message


# --- Signed routes ----------------------------------------------------------------------


@pytest.mark.parametrize(("method", "path"), SIGNED_ROUTES)
def test_signed_routes_do_not_accept_the_dashboard_token(
    client: TestClient, method: str, path: str
) -> None:
    response = call(client, method, path, AUTH_HEADERS)

    assert response.status_code == 401
    assert response.json() == {"detail": INVALID_SIGNATURE}
    assert "WWW-Authenticate" not in response.headers


@pytest.mark.parametrize(("method", "path"), SIGNED_ROUTES)
def test_signed_routes_still_answer_a_signed_request_that_also_carries_the_token(
    client: TestClient, method: str, path: str
) -> None:
    """The token is ignored there, not held against the caller: the signature decides.
    An empty JSON object is a valid signature on an invalid payload: 422."""
    body = json.dumps({}).encode()
    url = concrete(path)
    headers = {**AUTH_HEADERS, **signed_headers(key_for(url), method, url, body)}

    response = client.request(method, url, content=body, headers=headers)

    assert response.status_code == 422


# --- Public routes ----------------------------------------------------------------------


def test_liveness_is_public(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}


# --- The actor header -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Ana", "Ana"),
        ("  Ana Petrova  ", "Ana Petrova"),
        ("%D0%98%D0%B2%D0%B0%D0%BD%20%D0%9F%D0%B5%D1%82%D1%80%D0%BE%D0%B2", "Иван Петров"),
        ("O%27Brien", "O'Brien"),
        ("a" * MAX_ACTOR_CHARS, "a" * MAX_ACTOR_CHARS),
        ("%EF%BC%A1na", "Ana"),  # a fullwidth A, NFKC-normalised
        ("Staffan", "Staffan"),  # contains a reserved name, but is not one
        ("Automne Dupont", "Automne Dupont"),
    ],
)
def test_actor_names_that_are_accepted(raw: str, expected: str) -> None:
    assert parse_actor(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "%20%20",
        "a" * (MAX_ACTOR_CHARS + 1),
        "Ana%0ABob",  # a line break: would forge log lines
        "Ana%09Bob",  # a tab
        "Ana%00",  # NUL
        "Ana%7F",  # DEL
        "Ana%C2%85Bob",  # NEL, a C1 control
        "%E2%80%AEanA",  # a right-to-left override: displays as something else
        "Ana%E2%80%8B",  # a zero-width space
        "%FF%FE",  # not UTF-8
        "policy_gate",  # the policy gate's own name
        "Policy_Gate",
        "Policy Gate",
        "policy-gate",
        "p%D0%BElicy%20gate",  # a Cyrillic o
        "staff",  # the placeholder of tickets decided before milestone 8
        "STAFF",
        "%EF%BC%B3%EF%BC%B4%EF%BC%A1%EF%BC%A6%EF%BC%A6",  # fullwidth STAFF
        "Auto",
        "a.u.t.o",
        "System",
        "Iv\u00e1n",  # not ASCII: the dashboard sends encodeURIComponent output
        "a" * (MAX_ACTOR_CHARS * 12 + 1),  # longer than any 80 characters can encode to
        "%61" * (MAX_ACTOR_CHARS + 1),  # 81 characters once decoded
    ],
)
def test_actor_names_that_are_refused(raw: str) -> None:
    with pytest.raises(InvalidActor):
        parse_actor(raw)


CHANGES = ["/tickets/{id}/decision", "/tickets/{id}/reprocess", "/tickets/{id}/reply/retry"]


@pytest.mark.parametrize("path", CHANGES)
def test_changes_need_the_actor_header(client: TestClient, path: str) -> None:
    url = path.format(id=SAMPLE_ID)

    response = client.post(url, json={"action": "approve"}, headers=AUTH_HEADERS)

    assert response.status_code == 422
    [error] = response.json()["detail"]
    assert error["loc"] == ["header", ACTOR_HEADER]


@pytest.mark.parametrize("path", CHANGES)
def test_an_unusable_actor_is_refused_without_echoing_it(client: TestClient, path: str) -> None:
    url = path.format(id=SAMPLE_ID)
    headers = {**AUTH_HEADERS, ACTOR_HEADER: "evil%0Ainjected"}

    response = client.post(url, json={"action": "approve"}, headers=headers)

    assert response.status_code == 422
    assert "injected" not in response.text
    [error] = response.json()["detail"]
    assert error["loc"] == ["header", ACTOR_HEADER]


def test_an_over_long_actor_is_refused_without_echoing_it(client: TestClient) -> None:
    url = f"/tickets/{SAMPLE_ID}/decision"
    headers = {**AUTH_HEADERS, ACTOR_HEADER: "Q" * 2000}

    response = client.post(url, json={"action": "approve"}, headers=headers)

    assert response.status_code == 422
    assert "QQQQ" not in response.text


def test_the_token_is_checked_before_the_actor(client: TestClient) -> None:
    url = f"/tickets/{SAMPLE_ID}/decision"

    response = client.post(url, json={"action": "approve"}, headers=ACTOR_HEADERS)

    assert response.status_code == 401


# --- API documentation ------------------------------------------------------------------


def test_the_openapi_document_describes_both_kinds_of_access(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()

    assert schema["components"]["securitySchemes"]["DashboardToken"] == {
        "type": "http",
        "scheme": "bearer",
        "description": "The DASHBOARD_API_TOKEN, sent by the dashboard's server only.",
    }
    decision = schema["paths"]["/tickets/{ticket_id}/decision"]["post"]
    assert decision["security"] == [{"DashboardToken": []}]
    assert ACTOR_HEADER in [parameter["name"] for parameter in decision["parameters"]]
    assert "401" in decision["responses"]
    assert "security" not in schema["paths"]["/webhooks/email"]["post"]
    assert "security" not in schema["paths"]["/health"]["get"]


def test_production_serves_no_api_documentation() -> None:
    production = TestClient(make_app(app_env="production"))
    development = TestClient(make_app(app_env="development"))

    for path in ("/docs", "/redoc", "/openapi.json"):
        assert production.get(path).status_code == 404, path
        assert development.get(path).status_code == 200, path

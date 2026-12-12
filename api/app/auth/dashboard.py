"""Dashboard access: the service token, and who is acting (docs/adr/0007-dashboard-access.md).

Browsers never call the API. The dashboard's Next.js server (a backend for frontend)
signs operators in, keeps their sessions, and calls the API on their behalf with:

    Authorization: Bearer <DASHBOARD_API_TOKEN>     every dashboard endpoint
    X-Copilot-Actor: <operator display name>        decisions and reply retries

The token proves the caller is our dashboard server. The actor header is trusted only
because of the token: the API has no user accounts and cannot check the name itself.

Every dashboard router declares `DASHBOARD_ACCESS` as a router dependency, so a new
route on one of them is protected without doing anything. The signed endpoints
(/webhooks, /outbox) never accept the token, and these endpoints never accept a
signature: each caller role has its own credential.

Order of checks: token configured (else 503), token present and right (else 401).
"""

import hashlib
import hmac
import logging
import re
import unicodedata
from typing import Annotated, Any
from urllib.parse import unquote

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.agent.safety import normalize_for_matching
from app.config import Settings
from app.intake.signing import (
    MIN_SECRET_CHARS,
    SECRET_VARIABLES,
    RejectionLog,
    configured_secret,
    route_template,
)
from app.tickets.service import AUTO_DECIDER

logger = logging.getLogger(__name__)

TOKEN_VARIABLE = "DASHBOARD_API_TOKEN"  # noqa: S105 (the variable name, not a token)
NOT_CONFIGURED = "dashboard access is not configured"
UNAUTHORIZED = "invalid or missing dashboard token"

ACTOR_HEADER = "X-Copilot-Actor"
MAX_ACTOR_CHARS = 80
# Percent-encoded UTF-8 can take up to 12 characters per decoded character.
MAX_RAW_ACTOR_CHARS = MAX_ACTOR_CHARS * 12
# Names no operator may use: the one the API writes for automatic approvals, the old
# placeholder, and names that read as "the system did it". Compared by skeleton (see
# `actor_skeleton`), so "Policy-Gate", "p\u043elicy gate" or "STAFF" are refused too.
RESERVED_ACTORS = frozenset({AUTO_DECIDER, "policy gate", "staff", "auto", "system"})

rejections = RejectionLog(reason="invalid dashboard token", log=logger)

# Reads `Authorization: Bearer ...` and describes the scheme in the OpenAPI document (the
# "Authorize" button in /docs). auto_error=False: we answer missing and wrong tokens
# ourselves, with the same 401.
bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="DashboardToken",
    description=f"The {TOKEN_VARIABLE}, sent by the dashboard's server only.",
)


def dashboard_token(settings: Settings) -> bytes | None:
    """The token as bytes, or None if it is unset, too short, or reuses a signing secret
    (whoever holds a signing secret must not be able to read the dashboard)."""
    configured = settings.dashboard_api_token
    if configured is None:
        return None
    token = configured.get_secret_value()
    if len(token) < MIN_SECRET_CHARS:
        return None
    if token in (configured_secret(settings, key) for key in SECRET_VARIABLES):
        return None
    return token.encode()


def token_matches(expected: bytes, presented: str) -> bool:
    """Constant time, and the same time whatever the length of the guess: both sides are
    hashed first, so even the token's length does not show in the timing."""
    expected_digest = hashlib.sha256(expected).digest()
    presented_digest = hashlib.sha256(presented.encode()).digest()
    return hmac.compare_digest(expected_digest, presented_digest)


async def require_dashboard_token(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> None:
    """FastAPI dependency: the request carries the dashboard's service token."""
    settings: Settings = request.app.state.settings
    expected = dashboard_token(settings)
    if expected is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=NOT_CONFIGURED)
    if credentials is None or not token_matches(expected, credentials.credentials):
        rejections.record(route_template(request))
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail=UNAUTHORIZED,
            headers={"WWW-Authenticate": "Bearer"},
        )


DASHBOARD_ACCESS = Depends(require_dashboard_token)

DASHBOARD_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_401_UNAUTHORIZED: {"description": "Missing or wrong dashboard token"},
    status.HTTP_503_SERVICE_UNAVAILABLE: {
        "description": "Dashboard access not configured, or the database is unavailable"
    },
}


class InvalidActor(ValueError):
    pass


def parse_actor(raw: str) -> str:
    """The operator's display name from the header.

    The raw value is ASCII (the dashboard sends `encodeURIComponent(name)`, because header
    values cannot carry UTF-8) of at most MAX_RAW_ACTOR_CHARS. It is percent-decoded as
    UTF-8, NFKC-normalised (fullwidth and other compatibility forms become plain
    characters) and stripped, and must then be 1 to 80 printable characters whose
    skeleton is not a reserved name.

    "Printable" excludes control characters, line breaks, tabs and invisible formatting
    characters such as bidirectional overrides, so a name can neither forge log lines
    nor display as something else.
    """
    if not raw.isascii() or len(raw) > MAX_RAW_ACTOR_CHARS:
        raise InvalidActor(f"must be percent-encoded and at most {MAX_ACTOR_CHARS} characters")
    try:
        decoded = unquote(raw, errors="strict")
    except UnicodeDecodeError as error:
        raise InvalidActor("must be percent-encoded UTF-8") from error
    name = unicodedata.normalize("NFKC", decoded).strip()
    if not 1 <= len(name) <= MAX_ACTOR_CHARS:
        raise InvalidActor(f"must be 1 to {MAX_ACTOR_CHARS} characters")
    if not name.isprintable():
        raise InvalidActor("must not contain control or formatting characters")
    if actor_skeleton(name) in RESERVED_SKELETONS:
        raise InvalidActor("is reserved")
    return name


def actor_skeleton(name: str) -> str:
    """What a name reads as: case-folded, Cyrillic and Greek look-alikes folded to Latin,
    accents removed (the agent's own normaliser), then letters and digits only."""
    return re.sub(r"[^a-z0-9]", "", normalize_for_matching(name))


RESERVED_SKELETONS = frozenset(actor_skeleton(name) for name in RESERVED_ACTORS)


async def require_actor(
    raw: Annotated[
        str,
        Header(
            alias=ACTOR_HEADER,
            description="The signed-in operator's display name, percent-encoded UTF-8 "
            "(encodeURIComponent), at most 80 characters once decoded.",
        ),
    ],
) -> str:
    """FastAPI dependency: the operator on whose behalf the dashboard acts (422 if the
    header is missing or not a usable name; the value is never echoed back)."""
    try:
        return parse_actor(raw)
    except InvalidActor as error:
        raise RequestValidationError(
            [
                {
                    "type": "value_error",
                    "loc": ("header", ACTOR_HEADER),
                    "msg": f"{ACTOR_HEADER} {error}",
                }
            ]
        ) from None


Actor = Annotated[str, Depends(require_actor)]

"""The webhook and outbox payloads, and the background runner, without a database.

Payload checks happen after the signature and before any database work, so the app
runs without its lifespan. Database behaviour is in test_intake_integration.py and
test_outbox_integration.py.
"""

import asyncio
import logging
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout
from pydantic import ValidationError

from app.config import Settings
from app.intake.models import EmailWebhook
from app.intake.runner import IntakeRunner
from app.main import create_app
from app.outbox.models import ResultReport
from app.outbox.service import reply_subject, short_error
from app.tickets import process_pending, service
from tests.dashboard import ACTOR_HEADERS, TEST_DASHBOARD_SECRET, dashboard_client
from tests.signed import (
    TEST_FORM_KEY_BYTES,
    TEST_FORM_SECRET,
    TEST_KEY_BYTES,
    TEST_OUTBOX_SECRET,
    TEST_WEBHOOK_SECRET,
    signed_post,
)

UNREACHABLE_DATABASE_URL = "postgresql://nobody:nothing@127.0.0.1:1/nowhere"

VALID_EMAIL: dict[str, Any] = {
    "message_id": "<CAF=abc123@mail.example.com>",
    "from_email": "emma.janssens@example.com",
    "from_name": "Emma Janssens",
    "subject": "Where is my order #1042?",
    "text": "Hi, when will order #1042 arrive?",
    "received_at": "2026-12-11T09:30:00+01:00",
    "source": "n8n",
}


@pytest.fixture
def client() -> TestClient:
    app = create_app(
        Settings(
            database_url=UNREACHABLE_DATABASE_URL,
            llm_mock=True,
            webhook_secret=TEST_WEBHOOK_SECRET,
            outbox_secret=TEST_OUTBOX_SECRET,
            test_form_secret=TEST_FORM_SECRET,
            dashboard_api_token=TEST_DASHBOARD_SECRET,
        )
    )
    app.state.pool = None  # lifespan not started: any database access would fail loudly
    app.state.intake = None
    return dashboard_client(app)


# --- POST /webhooks/email payload ---------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"reply_to": "attacker@evil.example"}, id="reply_to field"),
        pytest.param({"Reply-To": "attacker@evil.example"}, id="Reply-To field"),
        pytest.param({"to": "someone@example.com"}, id="unknown field"),
        pytest.param({"message_id": "  <>  "}, id="empty message_id"),
        pytest.param({"message_id": "x" * 256}, id="long message_id"),
        pytest.param({"from_email": "not-an-address"}, id="bad from_email"),
        pytest.param({"from_email": "a,b@evil.example"}, id="from_email with comma"),
        pytest.param({"from_email": "a@evil.example\r\nBcc: x@y.z"}, id="from_email with CRLF"),
        pytest.param({"from_email": '"a"@evil.example'}, id="from_email with quotes"),
        pytest.param({"from_email": "a@evil\u202eelpmaxe.com"}, id="from_email with RLO"),
        pytest.param({"from_email": "a\u2066b@evil.example"}, id="from_email with LRI"),
        pytest.param({"message_id": "abc\r\nBcc: victim@evil.example"}, id="message_id with CRLF"),
        pytest.param({"message_id": "<x> <y>"}, id="message_id with brackets inside"),
        pytest.param({"message_id": "a b@mail"}, id="message_id with a space"),
        pytest.param({"message_id": "a\x00b@mail"}, id="message_id with NUL"),
        pytest.param({"message_id": "caf\u00e9@mail"}, id="message_id not ASCII"),
        pytest.param({"text": "Hello\x00there"}, id="NUL in text"),
        pytest.param({"subject": "Hi\x00"}, id="NUL in subject"),
        pytest.param({"from_name": "Emma\x00"}, id="NUL in from_name"),
        pytest.param({"subject": "Hi \x1b[31m red"}, id="ESC in subject"),
        pytest.param({"text": "ding \x07"}, id="BEL in text"),
        pytest.param({"text": "rub \x7f"}, id="DEL in text"),
        pytest.param({"text": "   "}, id="blank text"),
        pytest.param({"text": "x" * 20_001}, id="text too long"),
        pytest.param({"subject": "x" * 501}, id="subject too long"),
        pytest.param({"received_at": "2026-12-11T09:30:00"}, id="received_at without tz"),
        pytest.param({"received_at": "yesterday"}, id="received_at not a date"),
        pytest.param({"source": "demo"}, id="demo source"),
        pytest.param({"source": "eval"}, id="eval source"),
        pytest.param({"source": "test_form"}, id="test_form source: it has its own endpoint"),
    ],
)
def test_invalid_emails_are_rejected(client: TestClient, change: dict[str, Any]) -> None:
    response = signed_post(client, "/webhooks/email", VALID_EMAIL | change)

    assert response.status_code == 422


@pytest.mark.parametrize("missing", ["message_id", "from_email", "subject", "text", "source"])
def test_required_fields(client: TestClient, missing: str) -> None:
    payload = {key: value for key, value in VALID_EMAIL.items() if key != missing}

    response = signed_post(client, "/webhooks/email", payload)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", missing]


# --- POST /webhooks/test-form ---------------------------------------------------------

FORM_EMAIL = {key: value for key, value in VALID_EMAIL.items() if key != "source"}


@pytest.mark.parametrize("source", ["test_form", "n8n"])
def test_the_test_form_payload_has_no_source(client: TestClient, source: str) -> None:
    """The endpoint sets 'test_form' itself; a source field is refused, not ignored."""
    response = signed_post(client, "/webhooks/test-form", FORM_EMAIL | {"source": source})

    assert response.status_code == 422


def test_each_intake_route_takes_only_its_own_secret(client: TestClient) -> None:
    n8n_email = signed_post(client, "/webhooks/test-form", FORM_EMAIL, key=TEST_KEY_BYTES)
    form_email = signed_post(client, "/webhooks/email", VALID_EMAIL, key=TEST_FORM_KEY_BYTES)

    assert (n8n_email.status_code, form_email.status_code) == (401, 401)


@pytest.mark.parametrize(
    "caps", [{"test_form_max_per_hour": 0}, {"test_form_max_per_day": 0}], ids=["hour", "day"]
)
def test_a_cap_of_zero_turns_the_test_form_off(client: TestClient, caps: dict[str, int]) -> None:
    """Refused before any database work (this app has no pool), without Retry-After."""
    app = client.app
    app.state.settings = app.state.settings.model_copy(update=caps)  # type: ignore[attr-defined]

    response = signed_post(client, "/webhooks/test-form", FORM_EMAIL)

    assert response.status_code == 503
    assert response.json() == {"detail": "the test form is turned off"}
    assert "Retry-After" not in response.headers


def test_a_json_array_is_not_an_email(client: TestClient) -> None:
    assert signed_post(client, "/webhooks/email", [VALID_EMAIL]).status_code == 422


def test_reply_to_is_refused_not_ignored() -> None:
    with pytest.raises(ValidationError, match="reply_to"):
        EmailWebhook.model_validate(VALID_EMAIL | {"reply_to": "attacker@evil.example"})


def test_tabs_and_newlines_are_fine_in_the_text_fields() -> None:
    email = EmailWebhook.model_validate(
        VALID_EMAIL | {"text": "Line one\r\n\tLine two\n", "subject": "A\tB"}
    )

    assert email.text == "Line one\r\n\tLine two"  # surrounding whitespace is stripped
    assert email.subject == "A\tB"


def test_message_id_brackets_and_whitespace_are_stripped() -> None:
    email = EmailWebhook.model_validate(VALID_EMAIL | {"message_id": "  <CAF=abc123@mail>\n"})

    assert email.message_id == "CAF=abc123@mail"


def test_an_email_becomes_a_ticket_for_the_from_address() -> None:
    minimal = {key: VALID_EMAIL[key] for key in ("message_id", "from_email", "text", "source")}
    email = EmailWebhook.model_validate(minimal | {"subject": "", "from_name": ""})

    ticket = email.to_new_ticket("n8n")

    assert ticket.customer_email == "emma.janssens@example.com"
    assert ticket.customer_name is None
    assert ticket.subject == ""
    assert ticket.body == VALID_EMAIL["text"]
    assert ticket.message_id == "CAF=abc123@mail.example.com"
    assert ticket.received_at.tzinfo is not None  # defaulted to now


# --- Outbox payloads ----------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {"limit": 5},
        {"claim_id": "not-a-uuid", "limit": 5},
        {"claim_id": str(uuid4()), "limit": 0},
        {"claim_id": str(uuid4()), "limit": 21},
        {"claim_id": str(uuid4()), "limit": 5, "status": "sent"},
    ],
)
def test_invalid_claims_are_rejected(client: TestClient, body: dict[str, Any]) -> None:
    assert signed_post(client, "/outbox/claim", body).status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"sent": True},
        {"claim_id": str(uuid4())},
        {"claim_id": str(uuid4()), "sent": "yes"},
        {"claim_id": str(uuid4()), "sent": True, "error": "but also an error"},
        {"claim_id": str(uuid4()), "sent": True, "to": "someone@example.com"},
    ],
)
def test_invalid_results_are_rejected(client: TestClient, body: dict[str, Any]) -> None:
    path = f"/outbox/{uuid4()}/result"

    assert signed_post(client, path, body).status_code == 422


def test_a_result_needs_a_ticket_uuid(client: TestClient) -> None:
    body = {"claim_id": str(uuid4()), "sent": True}

    assert signed_post(client, "/outbox/42/result", body).status_code == 422


def test_valid_results() -> None:
    claim_id = uuid4()
    assert ResultReport(claim_id=claim_id, sent=True).error is None
    assert ResultReport(claim_id=claim_id, sent=False, error="550 mailbox full").error


@pytest.mark.parametrize(
    ("subject", "expected"),
    [
        ("Where is my order?", "Re: Where is my order?"),
        ("Re: Where is my order?", "Re: Where is my order?"),
        ("RE:Where", "RE:Where"),
        ("re : Where", "re : Where"),
        ("Return policy", "Re: Return policy"),  # 'Re' inside a word is not a prefix
        ("Line one\r\nBcc: attacker@evil.example", "Re: Line one Bcc: attacker@evil.example"),
        ("", "Re:"),
        ("  spaced   out  ", "Re: spaced out"),
        ("Alarm\x07 \x1b[2Jcleared\x00", "Re: Alarm [2Jcleared"),
        ("C1\x85control", "Re: C1 control"),
    ],
)
def test_reply_subject(subject: str, expected: str) -> None:
    assert reply_subject(subject) == expected


def test_send_errors_are_one_short_line() -> None:
    assert short_error("550 5.1.1\r\nuser unknown") == "550 5.1.1 user unknown"
    assert len(short_error("x" * 5000)) == 300
    assert short_error(None) == "send failed (no reason given)"
    assert short_error("   ") == "send failed (no reason given)"
    assert short_error("bad\x00byte\x1b") == "bad byte"


# --- The background runner ----------------------------------------------------------


class FakeProcessing:
    """Stands in for service.process_ticket: records calls and concurrency."""

    def __init__(self, delay: float = 0.01, fail_with: Exception | None = None) -> None:
        self.delay = delay
        self.fail_with = fail_with
        self.calls: list[UUID] = []
        self.running = 0
        self.max_running = 0
        self.cancelled = 0

    async def __call__(self, pool: Any, agent: Any, ticket_id: UUID, *, demo_mode: bool) -> None:
        self.calls.append(ticket_id)
        self.running += 1
        self.max_running = max(self.max_running, self.running)
        try:
            await asyncio.sleep(self.delay)
            if self.fail_with is not None:
                raise self.fail_with
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        finally:
            self.running -= 1


def runner_with(
    monkeypatch: pytest.MonkeyPatch, fake: FakeProcessing, concurrency: int = 2
) -> IntakeRunner:
    monkeypatch.setattr(service, "process_ticket", fake)
    return IntakeRunner(pool=None, agent=None, max_concurrency=concurrency, demo_mode=False)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_runs_are_bounded_by_the_concurrency_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeProcessing(delay=0.02)
    runner = runner_with(monkeypatch, fake, concurrency=2)
    ids = [uuid4() for _ in range(6)]

    for ticket_id in ids:
        assert runner.schedule(ticket_id) is True
    await runner.wait_idle()

    assert sorted(fake.calls) == sorted(ids)
    assert fake.max_running == 2


@pytest.mark.asyncio
async def test_a_ticket_already_scheduled_is_not_scheduled_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeProcessing()
    runner = runner_with(monkeypatch, fake)
    ticket_id = uuid4()

    assert runner.schedule(ticket_id) is True
    assert runner.schedule(ticket_id) is False
    await runner.wait_idle()
    assert runner.schedule(ticket_id) is True  # finished: may be scheduled again
    await runner.wait_idle()

    assert fake.calls == [ticket_id, ticket_id]


@pytest.mark.asyncio
async def test_failures_are_logged_by_class_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    card_text = "my card is 4242 4242 4242 4242"
    fake = FakeProcessing(fail_with=RuntimeError(card_text))
    runner = runner_with(monkeypatch, fake)

    with caplog.at_level(logging.ERROR, logger="app.intake.runner"):
        runner.schedule(uuid4())
        await runner.wait_idle()

    assert "RuntimeError" in caplog.text
    assert "4242" not in caplog.text
    assert runner.schedule(uuid4()) is True  # the runner keeps working
    await runner.wait_idle()


@pytest.mark.asyncio
async def test_close_cancels_what_is_still_running_and_refuses_new_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeProcessing(delay=30)
    runner = runner_with(monkeypatch, fake, concurrency=1)
    runner.schedule(uuid4())
    runner.schedule(uuid4())  # waits for the single slot
    await asyncio.sleep(0.01)

    await asyncio.wait_for(runner.close(grace_seconds=0.05), timeout=5)

    assert fake.cancelled == 1  # the running one; the queued one never started
    assert len(fake.calls) == 1
    assert runner.schedule(uuid4()) is False


@pytest.mark.asyncio
async def test_queued_runs_do_not_start_once_shutdown_has_begun(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeProcessing(delay=0.05)
    runner = runner_with(monkeypatch, fake, concurrency=1)
    running, queued = uuid4(), uuid4()
    runner.schedule(running)
    runner.schedule(queued)  # gets the slot during close()'s grace period
    await asyncio.sleep(0.01)

    await runner.close(grace_seconds=5)

    assert fake.calls == [running]  # the queued ticket stays 'received' for the next start
    assert fake.cancelled == 0


@pytest.mark.asyncio
async def test_close_lets_quick_runs_finish(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeProcessing(delay=0.01)
    runner = runner_with(monkeypatch, fake)
    runner.schedule(uuid4())
    await asyncio.sleep(0.001)  # the run has started

    await runner.close(grace_seconds=5)

    assert (len(fake.calls), fake.cancelled) == (1, 0)


@pytest.mark.asyncio
async def test_startup_recovery_schedules_received_tickets(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeProcessing()
    runner = runner_with(monkeypatch, fake)
    left_behind = [uuid4(), uuid4()]

    async def received(pool: Any, wait_seconds: float) -> list[UUID]:
        return left_behind

    monkeypatch.setattr(service, "unprocessed_webhook_tickets", received)

    runner.recover_in_background()
    await runner.wait_idle()

    assert fake.calls == left_behind


@pytest.mark.asyncio
async def test_startup_recovery_survives_an_unreachable_database(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    runner = runner_with(monkeypatch, FakeProcessing())

    async def unreachable(pool: Any, wait_seconds: float) -> list[UUID]:
        raise TimeoutError

    monkeypatch.setattr(service, "unprocessed_webhook_tickets", unreachable)

    with caplog.at_level(logging.WARNING, logger="app.intake.runner"):
        runner.recover_in_background()
        await runner.wait_idle()

    assert "process_pending" in caplog.text


# --- Database unavailable -----------------------------------------------------------


class UnavailablePool:
    """A pool whose every connection attempt times out."""

    def connection(self, timeout: float | None = None) -> Any:
        raise PoolTimeout("no connection")


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("/webhooks/email", VALID_EMAIL),
        ("/outbox/claim", {"claim_id": str(uuid4()), "limit": 5}),
        (f"/outbox/{uuid4()}/result", {"claim_id": str(uuid4()), "sent": True}),
    ],
)
def test_a_database_outage_is_a_503(client: TestClient, path: str, payload: Any) -> None:
    client.app.state.pool = UnavailablePool()  # type: ignore[attr-defined]

    response = signed_post(client, path, payload)

    assert response.status_code == 503
    assert "database error" in response.json()["detail"]


class RefusingPool:
    """A pool whose database refuses the data (like a NUL byte in a text column)."""

    def connection(self, timeout: float | None = None) -> Any:
        raise psycopg.DataError("invalid byte sequence")


def test_data_the_database_refuses_is_a_422_not_a_retryable_503(client: TestClient) -> None:
    client.app.state.pool = RefusingPool()  # type: ignore[attr-defined]

    response = signed_post(client, "/webhooks/email", VALID_EMAIL)

    assert response.status_code == 422
    assert response.json() == {"detail": "the email cannot be stored"}


def test_retry_during_a_database_outage_is_a_503(client: TestClient) -> None:
    client.app.state.pool = UnavailablePool()  # type: ignore[attr-defined]

    response = client.post(f"/tickets/{uuid4()}/reply/retry", headers=ACTOR_HEADERS)

    assert response.status_code == 503


# --- The process_pending command ----------------------------------------------------


def test_process_pending_refuses_a_real_model_without_the_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(process_pending, "get_settings", lambda: Settings(llm_mock=False))
    monkeypatch.setattr("sys.argv", ["process_pending"])

    with pytest.raises(SystemExit, match="--allow-real-llm"):
        process_pending.main()

"""The email webhook's payload and response.

There is deliberately no reply_to field: replies always go to the From address. A
Reply-To header is set by whoever sent the email, so taking it would let a ticket send
its reply anywhere. `extra="forbid"` turns such a field into a 422.

Everything here ends up in the database, and some of it in the headers of the outgoing
reply, so the checks are strict and reject (422) rather than repair:

- message_id: RFC 5322 msg-id characters only (printable ASCII without < > and spaces),
  because it goes back out in In-Reply-To and References.
- from_email: one plain address; no characters that could name another recipient or
  disguise the address (commas, brackets, quotes, controls, bidi overrides).
- from_name, subject, text: no control characters except tab, newline and carriage
  return. A NUL byte cannot even be stored by PostgreSQL; a message that fails on it
  would otherwise be retried by n8n forever.
"""

import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from app.tickets.models import (
    EMAIL_SHAPE,
    MAX_BODY_CHARS,
    MAX_EMAIL_CHARS,
    MAX_NAME_CHARS,
    MAX_SUBJECT_CHARS,
    NewTicket,
    TicketSource,
    TicketStatus,
)

# Characters that are legal in some quoted email addresses but would let one address
# field name several recipients (or a display name) once it reaches a mail header, plus
# bidirectional overrides that make an address display differently from what it is.
_RECIPIENT_TRICKS = re.compile(r"[,;<>()\[\]\"\\\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]")
# RFC 5322 msg-id characters (without the angle brackets): printable ASCII, no spaces.
_MESSAGE_ID_SHAPE = re.compile(r"[\x21-\x3b\x3d\x3f-\x7e]+")
# C0 controls and DEL, except tab, newline and carriage return.
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _normalise_message_id(value: Any) -> Any:
    """`<abc@mail.example>` and `abc@mail.example` are the same Message-ID."""
    if isinstance(value, str):
        return value.strip().strip("<>").strip()
    return value


MessageId = Annotated[
    str, BeforeValidator(_normalise_message_id), Field(min_length=1, max_length=255)
]


class IncomingEmail(BaseModel):
    """A customer email: the fields both intake endpoints accept."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    message_id: MessageId = Field(description="The email's Message-ID; the idempotency key.")
    from_email: str = Field(max_length=MAX_EMAIL_CHARS, pattern=EMAIL_SHAPE)
    from_name: str | None = Field(default=None, max_length=MAX_NAME_CHARS)
    subject: str = Field(max_length=MAX_SUBJECT_CHARS, description="May be empty.")
    text: str = Field(min_length=1, max_length=MAX_BODY_CHARS, description="Plain-text body.")
    received_at: datetime | None = Field(
        default=None, description="ISO 8601 with a timezone; defaults to now."
    )

    @field_validator("message_id")
    @classmethod
    def plain_message_id(cls, value: str) -> str:
        if not _MESSAGE_ID_SHAPE.fullmatch(value):
            raise ValueError("message_id may only contain printable ASCII without <, > or spaces")
        return value

    @field_validator("from_name", "subject", "text")
    @classmethod
    def no_control_characters(cls, value: str | None) -> str | None:
        if value is not None and _CONTROL_CHARACTERS.search(value):
            raise ValueError("control characters are not allowed (except tab and newlines)")
        return value

    @field_validator("from_email")
    @classmethod
    def single_plain_address(cls, value: str) -> str:
        if _RECIPIENT_TRICKS.search(value):
            raise ValueError("from_email must be a single plain address")
        return value

    @field_validator("received_at")
    @classmethod
    def must_have_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("received_at needs a timezone")
        return value

    def to_new_ticket(self, source: TicketSource) -> NewTicket:
        return NewTicket(
            message_id=self.message_id,
            customer_email=self.from_email,
            customer_name=self.from_name or None,
            subject=self.subject,
            body=self.text,
            source=source,
            received_at=self.received_at or datetime.now(UTC),
        )


class EmailWebhook(IncomingEmail):
    """A customer email as n8n sends it to `POST /webhooks/email`. `source` must be
    "n8n": the test form has its own endpoint and secret."""

    source: Literal["n8n"]


class FormEmail(IncomingEmail):
    """An email from the dashboard's test form (`POST /webhooks/test-form`). There is no
    source field: the endpoint sets 'test_form' itself."""


class IntakeResult(BaseModel):
    ticket_id: UUID
    created: bool = Field(description="False if a ticket with this message_id existed.")
    status: TicketStatus

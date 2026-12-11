"""The email webhook's payload and response.

There is deliberately no reply_to field: replies always go to the From address. A
Reply-To header is set by whoever sent the email, so taking it would let a ticket send
its reply anywhere. `extra="forbid"` turns such a field into a 422.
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
    TicketStatus,
)

IntakeSource = Literal["n8n", "test_form"]

# Characters that are legal in some quoted email addresses but would let one address
# field name several recipients (or a display name) once it reaches a mail header.
_RECIPIENT_TRICKS = re.compile(r"[,;<>()\[\]\"\\\x00-\x1f\x7f]")


def _normalise_message_id(value: Any) -> Any:
    """`<abc@mail.example>` and `abc@mail.example` are the same Message-ID."""
    if isinstance(value, str):
        return value.strip().strip("<>").strip()
    return value


MessageId = Annotated[
    str, BeforeValidator(_normalise_message_id), Field(min_length=1, max_length=255)
]


class EmailWebhook(BaseModel):
    """A customer email, as n8n (or the dashboard's test form) sends it."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    message_id: MessageId = Field(description="The email's Message-ID; the idempotency key.")
    from_email: str = Field(max_length=MAX_EMAIL_CHARS, pattern=EMAIL_SHAPE)
    from_name: str | None = Field(default=None, max_length=MAX_NAME_CHARS)
    subject: str = Field(max_length=MAX_SUBJECT_CHARS, description="May be empty.")
    text: str = Field(min_length=1, max_length=MAX_BODY_CHARS, description="Plain-text body.")
    received_at: datetime | None = Field(
        default=None, description="ISO 8601 with a timezone; defaults to now."
    )
    source: IntakeSource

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

    def to_new_ticket(self) -> NewTicket:
        return NewTicket(
            message_id=self.message_id,
            customer_email=self.from_email,
            customer_name=self.from_name or None,
            subject=self.subject,
            body=self.text,
            source=self.source,
            received_at=self.received_at or datetime.now(UTC),
        )


class IntakeResult(BaseModel):
    ticket_id: UUID
    created: bool = Field(description="False if a ticket with this message_id existed.")
    status: TicketStatus

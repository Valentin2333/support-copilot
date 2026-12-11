"""Outbox payloads: what the sender (n8n) sends in and gets back."""

from datetime import datetime
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.tickets.models import ReplyStatus

MAX_CLAIM_LIMIT = 20
DEFAULT_CLAIM_LIMIT = 10


class ClaimRequest(BaseModel):
    """Claim up to `limit` pending replies. `claim_id` is the caller's idempotency key:
    a fresh UUID per claim, repeated only to retry the same claim."""

    model_config = ConfigDict(extra="forbid")

    claim_id: UUID
    limit: int = Field(default=DEFAULT_CLAIM_LIMIT, ge=1, le=MAX_CLAIM_LIMIT)


class OutboxReply(BaseModel):
    """One email to send. Everything here comes from the stored ticket, never from the
    sender: `to` is the address the customer wrote from."""

    ticket_id: UUID
    to: str = Field(description="The From address of the customer's email.")
    subject: str = Field(description="'Re: ' + the original subject, on one line.")
    text: str = Field(description="The approved reply (plain text).")
    in_reply_to: str = Field(
        description="The original Message-ID as stored (no angle brackets for webhook "
        "tickets). Wrap it in <> for the In-Reply-To and References headers."
    )


class ResultReport(BaseModel):
    """What happened when the sender tried to send one claimed reply."""

    model_config = ConfigDict(extra="forbid")

    claim_id: UUID
    sent: StrictBool
    error: str | None = Field(
        default=None, description="Short reason when sent is false; stored truncated."
    )

    @model_validator(mode="after")
    def error_only_when_not_sent(self) -> Self:
        if self.sent and self.error:
            raise ValueError("error is only allowed when sent is false")
        return self


class ReplyDelivery(BaseModel):
    """The reply's delivery state after a result was recorded."""

    ticket_id: UUID
    reply_status: ReplyStatus
    reply_sent_at: datetime | None
    reply_error: str | None

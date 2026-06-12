from __future__ import annotations

from pydantic import BaseModel


class ReplyRequest(BaseModel):
    thread_id: str
    message_id: str  # Gmail message ID being replied to
    to: str          # recipient email address
    subject: str     # will be prefixed with "Re: " if not already
    body: str        # plain-text body


class ReplyResponse(BaseModel):
    sent_message_id: str
    thread_id: str


class HealthResponse(BaseModel):
    status: str
    service: str

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field


class EmailAddress(BaseModel):
    name: str | None = None
    email: str


class HistoryEntry(BaseModel):
    message_id: str
    from_: EmailAddress = Field(alias="from")
    received_at: datetime
    snippet: str

    model_config = {"populate_by_name": True}


class Attachment(BaseModel):
    attachment_id: str
    filename: str
    mime_type: str
    size_bytes: int
    storage_ref: str | None = None  # None if size_bytes > ATTACHMENT_MAX_BYTES


class EmailEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid4()))
    event_type: Literal["new_thread", "thread_reply", "new_message"]
    polled_at: datetime = Field(default_factory=datetime.utcnow)

    # current message
    message_id: str
    thread_id: str
    received_at: datetime
    subject: str
    snippet: str
    labels: list[str] = Field(default_factory=list)

    from_: EmailAddress = Field(alias="from")
    to: list[EmailAddress] = Field(default_factory=list)
    cc: list[EmailAddress] = Field(default_factory=list)
    reply_to: EmailAddress | None = None

    body_plain: str = ""
    body_html: str | None = None
    attachments: list[Attachment] = Field(default_factory=list)

    # thread context
    is_first_message: bool = True
    message_count: int = 1
    participants: list[EmailAddress] = Field(default_factory=list)
    history: list[HistoryEntry] = Field(default_factory=list)

    # Extended X-headers (present in Enron dataset and raw SMTP headers)
    x_from: str | None = None      # X-From: display name of the sender
    x_to: str | None = None        # X-To: display name(s) of recipients
    x_cc: str | None = None        # X-Cc: display name(s) of CC recipients
    x_bcc: str | None = None       # X-Bcc: display name(s) of BCC recipients
    x_folder: str | None = None    # X-Folder: mailbox folder path
    x_origin: str | None = None    # X-Origin: originating employee/mailbox name
    x_filename: str | None = None  # X-FileName: PST filename source

    # Dataset provenance — set when ingesting from a corpus (e.g. Enron)
    user: str | None = None        # mailbox owner (Enron employee)

    model_config = {"populate_by_name": True}

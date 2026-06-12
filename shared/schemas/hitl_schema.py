from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ApprovalResponse(BaseModel):
    send: bool
    draft: str
    task_approved: bool = False


class InterruptPayload(BaseModel):
    message_id: str
    thread_id: str
    subject: str
    from_email: str
    summary: str
    risk_level: str = "none"
    task_id: str | None = None
    task_info: dict[str, Any] = Field(default_factory=dict)
    calendar_event: dict[str, Any] | None = None
    draft: str = ""
    intent: str = ""
    risk_reason: str | None = None
    reasoning: str = ""
    analysis: dict[str, Any] = Field(default_factory=dict)
    rag_sent_emails: list[dict[str, Any]] = Field(default_factory=list)
    rag_threads: list[dict[str, Any]] = Field(default_factory=list)
    rag_facts: list[dict[str, Any]] = Field(default_factory=list)

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class TaskRecord(BaseModel):
    id: str
    email_message_id: str
    title: str
    description: str | None = None
    priority: Literal["high", "medium", "low"] = "medium"
    deadline: datetime | None = None
    reminder_at: datetime | None = None
    reminded: bool = False
    status: Literal["open", "in_progress", "done", "cancelled"] = "open"
    created_at: datetime
    closed_at: datetime | None = None

    @field_validator("reminded", mode="before")
    @classmethod
    def coerce_reminded(cls, v: Any) -> bool:
        if isinstance(v, int):
            return bool(v)
        return v

    model_config = {"from_attributes": True}


class CalendarEventRecord(BaseModel):
    id: str
    email_message_id: str
    title: str
    event_datetime: str | None = None
    participants: list[str] = Field(default_factory=list)
    location: str | None = None
    status: Literal["scheduled", "cancelled"] = "scheduled"
    created_at: datetime

    @field_validator("participants", mode="before")
    @classmethod
    def parse_participants(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            return json.loads(v or "[]")
        return v or []

    model_config = {"from_attributes": True}


class AuditLogRecord(BaseModel):
    id: int
    event_type: str
    message_id: str | None = None
    thread_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime

    @field_validator("payload", mode="before")
    @classmethod
    def parse_payload(cls, v: Any) -> dict[str, Any]:
        if isinstance(v, str):
            return json.loads(v or "{}")
        return v or {}

    model_config = {"from_attributes": True}


class ContactRecord(BaseModel):
    email: str
    name: str | None = None
    facts: list[str] = Field(default_factory=list)
    last_seen: datetime | None = None
    updated_at: datetime

    @field_validator("facts", mode="before")
    @classmethod
    def parse_facts(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            return json.loads(v or "[]")
        return v or []

    model_config = {"from_attributes": True}

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class TaskInfo(BaseModel):
    is_task: bool = False
    title: str | None = None
    description: str | None = None
    priority: Literal["high", "medium", "low"] = "medium"
    deadline: str | None = None      # ISO8601 string or plain-text description from LLM
    reminder_offset_hours: int = 24  # hours before deadline to send reminder

    @field_validator("priority", mode="before")
    @classmethod
    def coerce_priority(cls, v):
        return v if v is not None else "medium"

    @field_validator("reminder_offset_hours", mode="before")
    @classmethod
    def coerce_reminder_hours(cls, v):
        return v if v is not None else 24


class CalendarInfo(BaseModel):
    is_calendar: bool = False
    event_title: str | None = None
    event_datetime: str | None = None  # ISO8601 or plain-text description from LLM
    participants: list[str] = Field(default_factory=list)
    location: str | None = None


class AnalysisResult(BaseModel):
    # classification
    summary: str
    labels: list[str] = Field(default_factory=list)
    intent: Literal["action_required", "fyi", "calendar", "task", "spam", "suspicious"]
    language: str = "en"

    # task and calendar
    task: TaskInfo = Field(default_factory=TaskInfo)
    calendar: CalendarInfo = Field(default_factory=CalendarInfo)

    # security
    risk_level: Literal["none", "low", "high"] = "none"
    risk_reason: str | None = None

    # orchestrator plan: whether a reply draft is warranted.
    # None means the model did not decide → filled in by validator based on intent.
    should_reply: bool | None = None

    # reasoning metadata (used by the Reasoning Dashboard)
    reasoning: str | None = None

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, v):
        if not v:
            return "en"
        return str(v).lower()[:10]

    @model_validator(mode="after")
    def ensure_risk_reason(self) -> "AnalysisResult":
        if self.risk_level != "none" and not self.risk_reason:
            object.__setattr__(self, "risk_reason", "Risk detected (reason not provided by model)")
        return self

    @model_validator(mode="after")
    def default_should_reply(self) -> "AnalysisResult":
        # If the orchestrator did not explicitly decide, draft a reply for
        # everything except spam/suspicious mail.
        if self.should_reply is None:
            object.__setattr__(self, "should_reply", self.intent not in ("spam", "suspicious"))
        return self

"""Analyzer node — triage ReAct agent using Haiku 4.5 + memory/DB tools."""
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import anthropic
import structlog
from langsmith import traceable
from langsmith.run_helpers import get_current_run_tree

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "shared"))
from schemas.analysis_schema import AnalysisResult

from memory.long_term import add_received_email
from tools import ANALYZER_TOOLS, execute_tool
from utils import cut_text, extract_last_text

log = structlog.get_logger(__name__)

MODEL = "claude-haiku-4-5-20251001"
# Haiku 4.5 pricing: $1.00 / 1M input tokens, $5.00 / 1M output tokens
_COST_PER_INPUT_TOKEN  = 1.0 / 1_000_000
_COST_PER_OUTPUT_TOKEN = 5.0 / 1_000_000
MAX_ITER = 5
_MAX_RETRIES = 3
_BACKOFF_BASE = 5


def _create_with_retry(client: anthropic.Anthropic, **kwargs):
    for attempt in range(_MAX_RETRIES + 1):
        try:
            return client.messages.create(**kwargs)
        except anthropic.RateLimitError:
            if attempt == _MAX_RETRIES:
                raise
            wait = _BACKOFF_BASE * (2 ** attempt)
            log.warning("rate_limit_retry", attempt=attempt + 1, wait_s=wait)
            time.sleep(wait)
        except anthropic.BadRequestError as exc:
            # Usage-cap errors (monthly billing limit) are non-transient — fail immediately
            if "usage limits" in str(exc).lower() or "regain access" in str(exc).lower():
                log.error("api_usage_limit_reached", error=str(exc))
            raise

SYSTEM_PROMPT = """You are the orchestrator of an email-handling pipeline for a professional.
Your job is BOTH to analyze an incoming email AND to plan which downstream agents must run
(create a task, create a calendar event, draft a reply).

Before deciding, you may use the available tools to check:
- Whether the sender is a known contact (check_contact_history)
- What you know about them (get_contact_facts, get_contact_info)
- Similar emails received in the past (search_received_emails)
- Previously resolved threads on the same topic (search_resolved_threads)
- Current open tasks (get_open_tasks)

Once you have enough context (or if no lookup is needed), output ONLY a JSON object with this EXACT structure (no extra text):
{
  "summary": "Summary in 1-2 sentences",
  "labels": ["label1", "label2"],
  "intent": "action_required|fyi|calendar|task|spam|suspicious",
  "language": "it|en|...",
  "task": {
    "is_task": true/false,
    "title": "Task title if present",
    "description": "Detailed description",
    "priority": "high|medium|low",
    "deadline": "ISO8601 datetime (e.g. 2026-06-14T00:00:00Z) or null if unknown",
    "reminder_offset_hours": 24
  },
  "calendar": {
    "is_calendar": true/false,
    "event_title": "Event title",
    "event_datetime": "ISO8601 datetime (e.g. 2026-06-20T10:00:00Z) or null if unknown",
    "participants": ["email1", "email2"],
    "location": "location or null"
  },
  "risk_level": "none|low|high",
  "risk_reason": "explanation if risk_level != none, otherwise null",
  "should_reply": true/false,
  "reasoning": "Briefly explain why you classified this email this way"
}

The "summary" field: condense what the email is asking/saying. When a THREAD HISTORY is
provided, give MORE WEIGHT to the most recent messages — they reflect the current state of
the conversation; older messages are context only. The summary must describe what is needed NOW.

The plan fields tell the pipeline which agents to invoke (only the needed ones run):
- "task.is_task": true if a follow-up task/to-do should be tracked
- "calendar.is_calendar": true if an appointment/meeting should be scheduled
- "should_reply": true if a reply draft should be written for the user to review/send.
  Set false for purely informational mail with nothing to answer, spam, or suspicious mail.

Criteria for risk_level:
- "high": phishing, requests for passwords/sensitive data, suspicious links, artificial urgency, spoofed sender
- "low": aggressive marketing email, suspicious unknown sender
- "none": normal email

Criteria for intent:
- "action_required": requires a specific reply or action
- "fyi": informational, no action needed
- "calendar": proposes or confirms an appointment/meeting
- "task": assigns or requests work to be completed
- "spam": unsolicited advertising
- "suspicious": potentially malicious"""


def _build_user_message(subject: str, from_email: str, body: str, thread_history: str = "") -> str:
    parts = [
        f"SUBJECT: {subject}",
        f"FROM: {from_email}",
        f"BODY:\n{cut_text(body)}",
    ]
    if thread_history:
        parts.append(f"\nTHREAD HISTORY:\n{thread_history[:1000]}")
    return "\n".join(parts)


def _parse_analysis(raw: str) -> AnalysisResult:
    raw = raw.strip()
    if not raw:
        raise ValueError("LLM returned empty text — cannot parse AnalysisResult")
    # Fast path: entire response is JSON
    try:
        return AnalysisResult.model_validate(json.loads(raw))
    except (json.JSONDecodeError, Exception):
        pass
    # Fallback: model wrapped JSON in prose — extract the first {...} block
    import re
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    if m:
        return AnalysisResult.model_validate(json.loads(m.group()))
    raise ValueError(f"Could not extract JSON from LLM response: {raw[:200]}")


def _index_email(
    message_id: str,
    thread_id: str,
    from_email: str,
    subject: str,
    body: str,
    result: AnalysisResult,
) -> None:
    """Index the received email in ChromaDB. Silently skipped if message_id is empty."""
    if not message_id:
        return
    try:
        add_received_email(
            message_id=message_id,
            thread_id=thread_id,
            from_email=from_email,
            subject=subject,
            body=body,
            summary=result.summary,
            intent=result.intent,
            risk_level=result.risk_level,
            labels=result.labels,
            received_at=datetime.now(timezone.utc).isoformat(),
        )
    except Exception:
        pass  # never block the pipeline for indexing


def _attach_langsmith_metadata(
    result: AnalysisResult,
    input_tokens: int,
    output_tokens: int,
    tool_calls: int,
) -> None:
    try:
        rt = get_current_run_tree()
        if rt:
            cost_usd = (
                input_tokens  * _COST_PER_INPUT_TOKEN
                + output_tokens * _COST_PER_OUTPUT_TOKEN
            )
            rt.add_metadata({
                "model": MODEL,
                "intent": result.intent,
                "risk_level": result.risk_level,
                "is_task": result.task.is_task,
                "is_calendar": result.calendar.is_calendar,
                "should_reply": result.should_reply,
                "language": result.language,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": input_tokens + output_tokens,
                "cost_usd": round(cost_usd, 6),
                "tool_calls": tool_calls,
            })
    except Exception:
        pass


@traceable(name="analyze_email", tags=["analyzer", "haiku-4-5"])
def analyze(
    subject: str,
    from_email: str,
    body: str,
    thread_history: str = "",
    message_id: str = "",
    thread_id: str = "",
    api_key: str | None = None,
) -> tuple[AnalysisResult, bool]:
    """Classify an email via a ReAct tool loop (Haiku 4.5), then index it in ChromaDB.

    Returns (AnalysisResult, is_trusted_contact).
    is_trusted_contact is True when check_contact_history finds prior exchanges.
    """
    client = anthropic.Anthropic(api_key=api_key or os.getenv("ANTHROPIC_API_KEY"))
    messages = [{"role": "user", "content": _build_user_message(subject, from_email, body, thread_history)}]
    is_trusted = False
    total_input_tokens = 0
    total_output_tokens = 0
    tool_call_count = 0

    for _ in range(MAX_ITER):
        resp = _create_with_retry(
            client,
            model=MODEL,
            max_tokens=1200,
            system=SYSTEM_PROMPT,
            tools=ANALYZER_TOOLS,
            messages=messages,
        )
        total_input_tokens += resp.usage.input_tokens
        total_output_tokens += resp.usage.output_tokens

        if resp.stop_reason == "end_turn":
            result = _parse_analysis(extract_last_text(resp.content))
            _index_email(message_id, thread_id, from_email, subject, body, result)
            log.debug("analyze_tokens", message_id=message_id,
                      input_tokens=total_input_tokens, output_tokens=total_output_tokens,
                      total_tokens=total_input_tokens + total_output_tokens,
                      tool_calls=tool_call_count)
            _attach_langsmith_metadata(result, total_input_tokens, total_output_tokens, tool_call_count)
            return result, is_trusted

        # process tool_use blocks
        tool_results = []
        for block in resp.content:
            if block.type == "tool_use":
                tool_call_count += 1
                out = execute_tool(block.name, block.input)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": out,
                })
                if block.name == "check_contact_history":
                    if json.loads(out).get("has_history"):
                        is_trusted = True

        messages.append({"role": "assistant", "content": resp.content})
        messages.append({"role": "user", "content": tool_results})

    # forced final call without tools to guarantee JSON output
    resp = _create_with_retry(
        client,
        model=MODEL,
        max_tokens=800,
        system=SYSTEM_PROMPT,
        messages=messages,
    )
    total_input_tokens += resp.usage.input_tokens
    total_output_tokens += resp.usage.output_tokens

    result = _parse_analysis(extract_last_text(resp.content))
    _index_email(message_id, thread_id, from_email, subject, body, result)
    log.debug("analyze_tokens", message_id=message_id,
              input_tokens=total_input_tokens, output_tokens=total_output_tokens,
              total_tokens=total_input_tokens + total_output_tokens,
              tool_calls=tool_call_count)
    _attach_langsmith_metadata(result, total_input_tokens, total_output_tokens, tool_call_count)
    return result, is_trusted

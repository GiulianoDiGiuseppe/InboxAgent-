"""Draft Agent — tool-using agent that generates reply drafts via Sonnet 4.6."""
import json
import os
import time
from dataclasses import dataclass, field

import anthropic
import structlog
from langsmith import traceable
from langsmith.run_helpers import get_current_run_tree

from schemas.analysis_schema import AnalysisResult
from tools import DRAFT_TOOLS, execute_tool
from utils import cut_text, extract_last_text

log = structlog.get_logger(__name__)

MODEL = "claude-sonnet-4-6"
# Sonnet 4.6 pricing: $3.00 / 1M input tokens, $15.00 / 1M output tokens
_COST_PER_INPUT_TOKEN  = 3.0  / 1_000_000
_COST_PER_OUTPUT_TOKEN = 15.0 / 1_000_000
MAX_ITER = 4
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
            if "usage limits" in str(exc).lower() or "regain access" in str(exc).lower():
                log.error("api_usage_limit_reached", error=str(exc))
            raise

SYSTEM_PROMPT = """You are an assistant that helps a professional reply to emails.

Use the available tools to gather only the context you need (past emails for tone, contact facts, thread history) before drafting. Save a contact fact if you notice something worth remembering about the sender.

Rules for the draft:
- Match the tone and typical length of past emails to this person
- Use only information from the context — never invent facts or add placeholders like [insert here]
- Write naturally, not robotically
- Your final message must contain ONLY the reply text: no subject line, comments, reasoning or separator lines (like ---)"""


@dataclass
class DraftResult:
    draft: str
    rag_sent_emails: list[dict] = field(default_factory=list)
    rag_threads: list[dict] = field(default_factory=list)
    rag_facts: list[dict] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    tool_calls: int = 0


def _build_user_message(
    subject: str,
    from_email: str,
    body: str,
    analysis: AnalysisResult,
    thread_id: str = "",
) -> str:
    lines = [
        "You need to draft a reply to this email.",
        "",
        f"SUBJECT: {subject}",
        f"FROM: {from_email}",
        f"THREAD ID: {thread_id}" if thread_id else "",
        f"BODY:\n{cut_text(body)}",
        "",
        "ANALYSIS:",
        f"- Intent: {analysis.intent}",
        f"- Summary: {analysis.summary}",
    ]
    if analysis.task.is_task:
        lines.append(f"- Task: {analysis.task.title} (priority {analysis.task.priority})")
    if analysis.calendar.is_calendar:
        lines.append(f"- Event: {analysis.calendar.event_title}")
    lines += [
        "",
        "Use the available tools to gather context, then write the reply draft.",
    ]
    return "\n".join(l for l in lines if l is not None)


def _extract_draft(raw: str) -> str:
    """Strip reasoning preamble if the model used a --- separator despite instructions."""
    parts = raw.split("\n---\n")
    text = parts[-1].strip() if len(parts) > 1 else raw.strip()
    # Also handle --- at the very start of a line without surrounding newlines
    if not text and len(parts) > 1:
        text = raw.strip()
    return text


def _accumulate(name: str, data, rag_sent: list, rag_threads: list, rag_facts: list) -> None:
    if not isinstance(data, list):
        return
    if name == "search_sent_emails":
        rag_sent.extend(data)
    elif name == "search_resolved_threads":
        rag_threads.extend(data)
    elif name in ("get_contact_facts", "search_received_emails", "get_thread_emails"):
        rag_facts.extend(data)


def _attach_langsmith_metadata(result: DraftResult) -> None:
    try:
        rt = get_current_run_tree()
        if rt:
            cost_usd = (
                result.input_tokens  * _COST_PER_INPUT_TOKEN
                + result.output_tokens * _COST_PER_OUTPUT_TOKEN
            )
            rt.add_metadata({
                "model": MODEL,
                "draft_len": len(result.draft),
                "rag_sent_count": len(result.rag_sent_emails),
                "rag_threads_count": len(result.rag_threads),
                "rag_facts_count": len(result.rag_facts),
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "total_tokens": result.input_tokens + result.output_tokens,
                "cost_usd": round(cost_usd, 6),
                "tool_calls": result.tool_calls,
            })
    except Exception:
        pass


@traceable(name="draft_email", tags=["draft", "sonnet-4-6"])
def draft(
    subject: str,
    from_email: str,
    body: str,
    analysis: AnalysisResult,
    thread_id: str = "",
    api_key: str | None = None,
) -> DraftResult:
    """Generate a reply draft via a tool-using agent loop over Sonnet 4.6."""
    client = anthropic.Anthropic(api_key=api_key or os.getenv("ANTHROPIC_API_KEY"))

    rag_sent: list[dict] = []
    rag_threads: list[dict] = []
    rag_facts: list[dict] = []
    total_input_tokens = 0
    total_output_tokens = 0
    tool_call_count = 0

    messages = [{"role": "user", "content": _build_user_message(
        subject, from_email, body, analysis, thread_id
    )}]

    for _ in range(MAX_ITER):
        resp = _create_with_retry(
            client,
            model=MODEL,
            max_tokens=1000,
            system=SYSTEM_PROMPT,
            tools=DRAFT_TOOLS,
            messages=messages,
        )
        total_input_tokens += resp.usage.input_tokens
        total_output_tokens += resp.usage.output_tokens

        if resp.stop_reason == "end_turn":
            draft_text = _extract_draft(extract_last_text(resp.content))
            result = DraftResult(
                draft=draft_text,
                rag_sent_emails=rag_sent,
                rag_threads=rag_threads,
                rag_facts=rag_facts,
                input_tokens=total_input_tokens,
                output_tokens=total_output_tokens,
                tool_calls=tool_call_count,
            )
            log.debug("draft_tokens",
                      input_tokens=total_input_tokens, output_tokens=total_output_tokens,
                      total_tokens=total_input_tokens + total_output_tokens,
                      tool_calls=tool_call_count, draft_len=len(draft_text))
            _attach_langsmith_metadata(result)
            return result

        tool_results = []
        for block in resp.content:
            if block.type != "tool_use":
                continue
            tool_call_count += 1
            out = execute_tool(block.name, block.input)
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": out,
            })
            try:
                _accumulate(block.name, json.loads(out), rag_sent, rag_threads, rag_facts)
            except Exception:
                pass

        messages.append({"role": "assistant", "content": resp.content})
        messages.append({"role": "user", "content": tool_results})

    # forced final call without tools to guarantee a text reply
    resp = _create_with_retry(
        client,
        model=MODEL,
        max_tokens=600,
        system=SYSTEM_PROMPT,
        messages=messages,
    )
    total_input_tokens += resp.usage.input_tokens
    total_output_tokens += resp.usage.output_tokens

    draft_text = _extract_draft(extract_last_text(resp.content))
    result = DraftResult(
        draft=draft_text,
        rag_sent_emails=rag_sent,
        rag_threads=rag_threads,
        rag_facts=rag_facts,
        input_tokens=total_input_tokens,
        output_tokens=total_output_tokens,
        tool_calls=tool_call_count,
    )
    log.debug("draft_tokens",
              input_tokens=total_input_tokens, output_tokens=total_output_tokens,
              total_tokens=total_input_tokens + total_output_tokens,
              tool_calls=tool_call_count, draft_len=len(draft_text))
    _attach_langsmith_metadata(result)
    return result

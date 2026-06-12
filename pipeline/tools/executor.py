"""Central tool dispatcher — routes tool_use calls to the correct handler."""
import json

import structlog
from langsmith import traceable

from memory.long_term import (
    add_completed_task,
    add_fact,
    get_thread_emails,
    query_facts,
    query_resolved_threads,
    query_sent_emails,
    search_received_emails,
)
from memory.audit import (
    create_task,
    get_contact,
    get_open_tasks,
    get_upcoming_events,
    upsert_contact,
)

log = structlog.get_logger(__name__)


# ── Memory (ChromaDB) handlers ────────────────────────────────────────────────

# Context reduction: every RAG retrieval returns a single source,
# regardless of the n requested by the model.
_RAG_N = 1


def _search_sent_emails(inp: dict) -> list:
    return query_sent_emails(
        query=inp["query"],
        to_email=inp.get("to_email"),
        n=_RAG_N,
    )


def _get_contact_facts(inp: dict) -> list:
    return query_facts(
        query=inp.get("query", inp["contact_email"]),
        contact_email=inp["contact_email"],
        n=_RAG_N,
    )


def _search_resolved_threads(inp: dict) -> list:
    return query_resolved_threads(
        query=inp["query"],
        n=_RAG_N,
    )


def _check_contact_history(inp: dict) -> dict:
    email = inp["email"]
    sent = query_sent_emails(query=email, to_email=email, n=10)
    received = search_received_emails(query=email, from_email=email, n=10)
    total = len(sent) + len(received)
    subjects = [
        r["metadata"].get("subject", "")
        for r in (sent + received)
        if r.get("metadata")
    ]
    return {
        "count": total,
        "has_history": total > 0,
        "most_recent_subjects": subjects[:3],
    }


def _search_received_emails(inp: dict) -> list:
    return search_received_emails(
        query=inp["query"],
        from_email=inp.get("from_email"),
        n=_RAG_N,
    )


def _get_thread_emails(inp: dict) -> list:
    return get_thread_emails(
        thread_id=inp["thread_id"],
        n=inp.get("n", 20),
    )


def _save_contact_fact(inp: dict) -> dict:
    add_fact(
        fact=inp["fact"],
        contact_email=inp["contact_email"],
        fact_type=inp.get("fact_type", "general"),
    )
    return {"saved": True}


def _save_completed_task(inp: dict) -> dict:
    add_completed_task(
        task_description=inp["description"],
        priority=inp.get("priority", "medium"),
        source_message_id=inp.get("source_message_id", ""),
    )
    return {"saved": True}


# ── DB (PostgreSQL) handlers ──────────────────────────────────────────────────

def _get_open_tasks(inp: dict) -> list:
    return get_open_tasks()


def _get_upcoming_events(inp: dict) -> list:
    events = get_upcoming_events()
    return events[: inp.get("limit", 5)]


def _get_contact_info(inp: dict) -> dict:
    result = get_contact(inp["email"])
    return result or {"error": f"Contact {inp['email']} not found"}


def _create_task(inp: dict) -> dict:
    task_id = create_task(
        email_message_id=inp.get("email_message_id", ""),
        title=inp["title"],
        priority=inp.get("priority", "medium"),
        deadline=inp.get("deadline"),
    )
    return {"task_id": task_id}


def _upsert_contact(inp: dict) -> dict:
    upsert_contact(email=inp["email"], name=inp.get("name"))
    return {"saved": True}


# ── Dispatch table ────────────────────────────────────────────────────────────

_DISPATCH = {
    # memory read
    "search_sent_emails":      _search_sent_emails,
    "get_contact_facts":       _get_contact_facts,
    "search_resolved_threads": _search_resolved_threads,
    "check_contact_history":   _check_contact_history,
    "search_received_emails":  _search_received_emails,
    "get_thread_emails":       _get_thread_emails,
    # memory write
    "save_contact_fact":       _save_contact_fact,
    "save_completed_task":     _save_completed_task,
    # db read
    "get_open_tasks":          _get_open_tasks,
    "get_upcoming_events":     _get_upcoming_events,
    "get_contact_info":        _get_contact_info,
    # db write
    "create_task":             _create_task,
    "upsert_contact":          _upsert_contact,
}


@traceable(run_type="tool")
def execute_tool(name: str, input_dict: dict) -> str:
    """Dispatch a tool_use block to the correct handler.

    Always returns a JSON string — never raises, so the agent loop
    gets a result it can reason about even on errors.

    Each call creates a child span in LangSmith (run_type="tool") so
    every tool call made by the Analyzer and Draft agents is individually
    visible in the trace timeline.
    """
    handler = _DISPATCH.get(name)
    if handler is None:
        log.warning("tool_unknown", tool=name)
        return json.dumps({"error": f"unknown tool: {name}"})
    try:
        result = handler(input_dict)
        result_str = json.dumps(result, default=str)
        log.debug("tool_executed", tool=name, result_items=len(result) if isinstance(result, list) else 1)
        return result_str
    except Exception as exc:
        log.warning("tool_error", tool=name, error=str(exc))
        return json.dumps({"error": str(exc)})

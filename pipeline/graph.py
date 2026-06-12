"""LangGraph StateGraph — full AgentMail pipeline."""
import os
import time
from typing import Any, Literal

import structlog
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.redis import RedisSaver
from langgraph.types import interrupt

log = structlog.get_logger(__name__)

from schemas.event_schema import EmailEvent
from schemas.analysis_schema import AnalysisResult
from schemas.hitl_schema import ApprovalResponse, InterruptPayload
from nodes.analyzer import analyze
from nodes.task_agent import create_task_from_analysis
from nodes.calendar_agent import create_calendar_event_from_analysis
from nodes.draft_agent import draft as draft_email
from nodes.act import act
from memory.audit import log_event
from memory.long_term import add_fact


# ── State ────────────────────────────────────────────────────────────────────

class AgentState(dict):
    """Shared state across all graph nodes."""
    # Input (from EmailEvent)
    message_id: str
    thread_id: str
    subject: str
    from_email: str
    body: str
    thread_history: str

    # Produced by the Analyzer
    analysis: AnalysisResult | None
    is_trusted_contact: bool   # set by analyzer via check_contact_history tool

    # Produced by sub-agents
    task_id: str | None
    calendar_event: dict | None

    # Produced by the Draft Agent
    draft: str
    rag_sent_emails: list
    rag_threads: list
    rag_facts: list

    # Produced by decide_hitl
    auto_approved: bool        # True → skip HITL, go directly to act

    # Produced by HITL — serialized ApprovalResponse
    approval: dict  # ApprovalResponse.model_dump()

    # Output
    actions_taken: list[str]


# ── Helpers ───────────────────────────────────────────────────────────────────

def _get_analysis(state: AgentState) -> AnalysisResult | None:
    """Rebuilds AnalysisResult from the dict saved in state (LangGraph only serializes dicts)."""
    a = state.get("analysis")
    if a is None:
        return None
    if isinstance(a, dict):
        return AnalysisResult.model_validate(a)
    return a


# ── Nodes ────────────────────────────────────────────────────────────────────

def node_analyze(state: AgentState) -> AgentState:
    t0 = time.monotonic()
    log.info("analyzing_email",
             message_id=state["message_id"],
             from_email=state["from_email"],
             subject=state["subject"])
    log_event("received", state["message_id"], state["thread_id"])
    result, is_trusted = analyze(
        subject=state["subject"],
        from_email=state["from_email"],
        body=state["body"],
        thread_history=state.get("thread_history", ""),
        message_id=state["message_id"],
        thread_id=state["thread_id"],
    )
    log_event("classified", state["message_id"], state["thread_id"], {
        "intent": result.intent,
        "risk_level": result.risk_level,
        "is_trusted_contact": is_trusted,
    })

    if result.reasoning and result.intent in ("action_required", "task", "calendar"):
        try:
            add_fact(
                fact=result.reasoning,
                contact_email=state["from_email"],
                fact_type="interaction",
                source_message_id=state["message_id"],
            )
        except Exception:
            pass

    log.info("email_analyzed",
             intent=result.intent,
             risk=result.risk_level,
             is_task=result.task.is_task,
             is_calendar=result.calendar.is_calendar,
             trusted=is_trusted,
             duration_ms=round((time.monotonic() - t0) * 1000))
    # Save as dict: LangGraph cannot serialize Pydantic models in the Redis checkpoint.
    # Return only the delta — downstream sub-agents fan out in parallel and must not
    # clobber each other's channels.
    return {"analysis": result.model_dump(), "is_trusted_contact": is_trusted}


def node_flag_suspicious(state: AgentState) -> AgentState:
    """Handles suspicious emails: label + log."""
    analysis = _get_analysis(state)
    log_event("risk_flagged", state["message_id"], state["thread_id"], {
        "risk_level":  analysis.risk_level,
        "risk_reason": analysis.risk_reason,
    })
    try:
        from nodes.act import _label_message
        _label_message(state["message_id"], "AGENTMAIL/SUSPICIOUS")
        _label_message(state["message_id"], "AGENTMAIL/PROCESSED")
    except Exception:
        pass
    return {"actions_taken": ["flagged_suspicious"]}


def node_task_agent(state: AgentState) -> AgentState:
    t0 = time.monotonic()
    task_id = create_task_from_analysis(
        message_id=state["message_id"],
        thread_id=state["thread_id"],
        analysis=_get_analysis(state),
    )
    if task_id:
        log.info("task_created",
                 task_id=task_id,
                 duration_ms=round((time.monotonic() - t0) * 1000))
    return {"task_id": task_id}


def node_calendar_agent(state: AgentState) -> AgentState:
    t0 = time.monotonic()
    event = create_calendar_event_from_analysis(
        message_id=state["message_id"],
        analysis=_get_analysis(state),
    )
    if event:
        analysis = _get_analysis(state)
        log.info("calendar_event_created",
                 event_id=event,
                 title=analysis.calendar.event_title if analysis else None,
                 datetime=analysis.calendar.event_datetime if analysis else None,
                 duration_ms=round((time.monotonic() - t0) * 1000))
    return {"calendar_event": event}


def node_draft(state: AgentState) -> AgentState:
    t0 = time.monotonic()
    result = draft_email(
        subject=state["subject"],
        from_email=state["from_email"],
        body=state["body"],
        analysis=_get_analysis(state),
        thread_id=state.get("thread_id", ""),
    )
    log_event("drafted", state["message_id"], state["thread_id"], {
        "draft_len": len(result.draft),
        "rag_sent": len(result.rag_sent_emails),
        "rag_threads": len(result.rag_threads),
    })
    log.info("draft_ready",
             draft_len=len(result.draft),
             rag_sent=len(result.rag_sent_emails),
             rag_threads=len(result.rag_threads),
             rag_facts=len(result.rag_facts),
             duration_ms=round((time.monotonic() - t0) * 1000))
    return {
        "draft":           result.draft,
        "rag_sent_emails": result.rag_sent_emails,
        "rag_threads":     result.rag_threads,
        "rag_facts":       result.rag_facts,
    }


def node_hitl(state: AgentState) -> AgentState:
    """Human-in-the-loop: suspends the graph and waits for user approval."""
    log.debug("node_hitl_interrupting",
              message_id=state["message_id"],
              draft_len=len(state.get("draft", "")))
    analysis = _get_analysis(state)
    payload = InterruptPayload(
        message_id=state["message_id"],
        thread_id=state["thread_id"],
        subject=state["subject"],
        from_email=state["from_email"],
        summary=analysis.summary if analysis else "",
        risk_level=analysis.risk_level if analysis else "none",
        task_id=state.get("task_id"),
        task_info=analysis.task.model_dump() if analysis else {},
        calendar_event={
            "title":    (analysis.calendar.event_title or "") if analysis else "",
            "datetime": (analysis.calendar.event_datetime or "N/A") if analysis else "N/A",
            "location": (analysis.calendar.location or "N/A") if analysis else "N/A",
            "event_id": state.get("calendar_event"),
        } if (analysis and analysis.calendar.is_calendar and state.get("calendar_event")) else None,
        draft=state.get("draft", ""),
        rag_sent_emails=state.get("rag_sent_emails", []),
        rag_threads=state.get("rag_threads", []),
        rag_facts=state.get("rag_facts", []),
    )
    raw_approval = interrupt(payload.model_dump())
    approval = ApprovalResponse.model_validate(raw_approval)
    log_event("approved", state["message_id"], state["thread_id"], {
        "send": approval.send,
        "task_approved": approval.task_approved,
    })
    return {"approval": approval.model_dump()}


def node_decide_hitl(state: AgentState) -> AgentState:
    """Route between HITL and direct act based on trust and risk level.

    Human approval is ALWAYS required by default, even for trusted contacts.
    Set HITL_AUTO_APPROVE=true to re-enable auto-approval for trusted
    contacts with no risk.
    """
    auto_enabled = os.getenv("HITL_AUTO_APPROVE", "false").lower() in ("1", "true", "yes")

    analysis = _get_analysis(state)
    trusted  = state.get("is_trusted_contact", False)
    risk     = analysis.risk_level if analysis else "high"
    intent   = analysis.intent if analysis else "suspicious"

    draft_text = state.get("draft", "")
    if auto_enabled and trusted and risk == "none" and intent not in ("suspicious", "spam"):
        # Auto-send only when a draft exists and it is not a pure-FYI email.
        approval = {
            "send":          bool(draft_text) and intent != "fyi",
            "draft":         draft_text,
            "task_approved": False,
        }
        log_event("auto_approved", state["message_id"], state["thread_id"],
                  {"reason": "trusted_contact_no_risk", "intent": intent})
        log.info("auto_approved", message_id=state["message_id"], intent=intent)
        return {"approval": approval, "auto_approved": True}

    return {"auto_approved": False}


def node_act(state: AgentState) -> AgentState:
    return act(state)


# ── Routing ──────────────────────────────────────────────────────────────────

def plan_routes(state: AgentState) -> list[str]:
    """Orchestrator dispatch.

    High-risk mail is short-circuited to flagging. Otherwise the analyzer's plan
    decides which sub-agents fan out (zero, one, two or all three); they then
    converge on decide_hitl. An empty plan still reaches decide_hitl so the mail
    gets labelled/saved.
    """
    analysis = _get_analysis(state)
    if analysis and analysis.risk_level == "high":
        return ["flag_suspicious"]

    plan: list[str] = []
    if analysis and analysis.task.is_task:
        plan.append("task_agent")
    if analysis and analysis.calendar.is_calendar:
        plan.append("calendar_agent")
    if analysis and analysis.should_reply:
        plan.append("draft")

    return plan or ["decide_hitl"]


def route_after_decide_hitl(state: AgentState) -> Literal["act", "hitl"]:
    return "act" if state.get("auto_approved") else "hitl"


# ── Graph ────────────────────────────────────────────────────────────────────

def build_graph() -> StateGraph:
    g = StateGraph(AgentState)

    g.add_node("analyze",          node_analyze)
    g.add_node("flag_suspicious",  node_flag_suspicious)
    g.add_node("task_agent",       node_task_agent)
    g.add_node("calendar_agent",   node_calendar_agent)
    g.add_node("draft",            node_draft)
    g.add_node("decide_hitl",      node_decide_hitl)
    g.add_node("hitl",             node_hitl)
    g.add_node("act",              node_act)

    g.set_entry_point("analyze")   # the orchestrator: classifies + plans

    # Orchestrator dispatch: fan out only to the sub-agents the plan selected.
    g.add_conditional_edges("analyze", plan_routes, {
        "flag_suspicious": "flag_suspicious",
        "task_agent":      "task_agent",
        "calendar_agent":  "calendar_agent",
        "draft":           "draft",
        "decide_hitl":     "decide_hitl",
    })

    g.add_edge("flag_suspicious", END)

    # Selected sub-agents run in parallel and converge on the HITL decision.
    g.add_edge("task_agent",      "decide_hitl")
    g.add_edge("calendar_agent",  "decide_hitl")
    g.add_edge("draft",           "decide_hitl")

    g.add_conditional_edges("decide_hitl", route_after_decide_hitl, {
        "act":  "act",
        "hitl": "hitl",
    })
    g.add_edge("hitl",            "act")
    g.add_edge("act",             END)

    return g


def email_event_to_state(event: EmailEvent) -> AgentState:
    """Converts an EmailEvent into the initial graph state."""
    history = "\n".join(
        f"[{h.received_at.date()}] {h.from_.email}: {h.snippet}"
        for h in event.history
    )
    return AgentState(
        message_id=event.message_id,
        thread_id=event.thread_id,
        subject=event.subject,
        from_email=event.from_.email,
        body=event.body_plain,
        thread_history=history,
        analysis=None,
        is_trusted_contact=False,
        task_id=None,
        calendar_event=None,
        draft="",
        rag_sent_emails=[],
        rag_threads=[],
        rag_facts=[],
        auto_approved=False,
        approval={},
        actions_taken=[],
    )

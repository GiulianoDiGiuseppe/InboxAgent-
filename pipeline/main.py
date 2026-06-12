"""Pipeline FastAPI backend — Redis Stream consumer + HITL REST endpoints."""
import asyncio
import json
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

import redis
import structlog
import uvicorn
from fastapi import FastAPI, HTTPException
from langgraph.checkpoint.redis import RedisSaver
from langgraph.types import Command

from graph import build_graph, email_event_to_state
from schemas.event_schema import EmailEvent
from schemas.hitl_schema import ApprovalResponse, InterruptPayload
from schemas.analysis_schema import AnalysisResult
from schemas.api_schema import HealthResponse
from memory.audit import log_event
from memory.db_init import init_db
from memory.seed import seed_db
from reminder import start_reminder_thread
from logging_config import configure_logging

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
configure_logging(LOG_LEVEL)
log = structlog.get_logger()

REDIS_URL    = os.getenv("REDIS_URL", "redis://localhost:6379")
STREAM_NAME  = "email:inbox"
CONSUMER_GRP = "pipeline"
CONSUMER_ID  = "pipeline-1"

_app_graph = None
_redis: redis.Redis | None = None


# ── Helpers ───────────────────────────────────────────────────────────────────

def _parse_field(v: str):
    if v == "None":
        return None
    if v in ("True", "False"):
        return v == "True"
    try:
        return json.loads(v)
    except (ValueError, TypeError):
        return v


def _build_interrupt_payload(state: dict) -> InterruptPayload:
    analysis_raw = state.get("analysis") or {}
    analysis = AnalysisResult.model_validate(analysis_raw) if analysis_raw else None
    return InterruptPayload(
        message_id=state.get("message_id", ""),
        thread_id=state.get("thread_id", ""),
        subject=state.get("subject", ""),
        from_email=state.get("from_email", ""),
        summary=analysis.summary if analysis else "",
        risk_level=analysis.risk_level if analysis else "none",
        risk_reason=analysis.risk_reason if analysis else None,
        intent=analysis.intent if analysis else "",
        reasoning=analysis.reasoning if analysis else "",
        analysis={
            "intent":     analysis.intent,
            "risk_level": analysis.risk_level,
            "summary":    analysis.summary,
            "reasoning":  analysis.reasoning,
        } if analysis else {},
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


def _resume_graph(thread_id: str, approval: ApprovalResponse) -> None:
    config = {"configurable": {"thread_id": thread_id}}
    _app_graph.invoke(Command(resume=approval.model_dump()), config=config)
    log.info("graph_resumed", thread_id=thread_id, send=approval.send)


# ── Background: stream consumer ───────────────────────────────────────────────

def _process_event(event: EmailEvent) -> None:
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(
        message_id=event.message_id,
        thread_id=event.thread_id,
    )

    config = {"configurable": {"thread_id": event.thread_id}}
    state  = email_event_to_state(event)
    log.info("processing_email",
             subject=event.subject,
             from_email=event.from_.email)

    try:
        _app_graph.invoke(state, config=config)
        graph_state = _app_graph.get_state(config)

        if "hitl" in (graph_state.next or []):
            payload = _build_interrupt_payload(dict(graph_state.values))
            approval_key = f"approval:{event.thread_id}"
            _redis.hset(
                approval_key,
                mapping={
                    "status": "pending",
                    "interrupt_payload": payload.model_dump_json(),
                    "thread_id": event.thread_id,
                    "message_id": event.message_id,
                },
            )
            _redis.expire(approval_key, 86400)  # auto-expire after 24h
            log.info("hitl_pending",
                     subject=event.subject,
                     from_email=event.from_.email,
                     intent=payload.intent,
                     risk=payload.risk_level)
        else:
            state_vals = dict(graph_state.values)
            log.info("pipeline_completed",
                     actions=state_vals.get("actions_taken", []))
    except Exception as e:
        log.error("graph_error", error=str(e), exc_info=True)
        log_event("pipeline_error", event.message_id, event.thread_id, {"error": str(e)})


def _stream_consumer() -> None:
    log.info("stream_consumer_started", stream=STREAM_NAME, group=CONSUMER_GRP)
    while True:
        try:
            messages = _redis.xreadgroup(
                CONSUMER_GRP, CONSUMER_ID,
                {STREAM_NAME: ">"},
                count=1,
                block=5000,
            )
            if not messages:
                continue

            for _stream, msgs in messages:
                for msg_id, fields in msgs:
                    try:
                        event = EmailEvent.model_validate_json(
                            json.dumps({k: _parse_field(v) for k, v in fields.items()})
                        )
                        _process_event(event)
                        _redis.xack(STREAM_NAME, CONSUMER_GRP, msg_id)
                    except Exception as e:
                        log.error("message_parse_error", msg_id=msg_id, error=str(e))
                        _redis.xack(STREAM_NAME, CONSUMER_GRP, msg_id)

        except Exception as e:
            log.error("consumer_loop_error", error=str(e))
            time.sleep(5)


# ── Background: approval poller (Streamlit HITL compatibility) ────────────────

def _approval_poller() -> None:
    """Resumes the graph when the Streamlit UI approves via Redis."""
    log.info("approval_poller_started")
    while True:
        try:
            for key in _redis.keys("approval:*"):
                data = _redis.hgetall(key)
                status = data.get("status")

                if status == "approved":
                    thread_id = data.get("thread_id", "")
                    raw = data.get("approval_response", "{}")
                    structlog.contextvars.clear_contextvars()
                    structlog.contextvars.bind_contextvars(thread_id=thread_id)
                    # Mark as "resuming" before invoking to avoid double-trigger
                    _redis.hset(key, "status", "resuming")
                    try:
                        approval = ApprovalResponse.model_validate_json(raw)
                        _resume_graph(thread_id, approval)
                        _redis.delete(key)
                    except Exception as e:
                        log.error("approval_resume_error", error=str(e), exc_info=True)
                        _redis.hset(key, "status", "error")

                elif status == "rejected":
                    thread_id = data.get("thread_id", "")
                    structlog.contextvars.clear_contextvars()
                    structlog.contextvars.bind_contextvars(thread_id=thread_id)
                    log.info("interrupt_rejected_by_ui")
                    _redis.delete(key)

        except Exception as e:
            log.error("approval_poller_error", error=str(e))

        time.sleep(2)


# ── ChromaDB auto-seed ────────────────────────────────────────────────────────

_ENRON_CSV = Path("/data/enron/emails_sample.csv")
_CHROMA_SEED_THRESHOLD = 200


def _maybe_seed_chroma() -> None:
    """Seed received_emails from Enron CSV if ChromaDB has fewer than 200 total docs."""
    from memory.chroma_init import get_chroma_client, COLLECTIONS

    try:
        client = get_chroma_client()
        total = 0
        for name in COLLECTIONS:
            # get_collection only: get_or_create without embedding_function would
            # create the collection with Chroma's default EF, conflicting with the
            # sentence_transformer EF used by the seeding/query paths.
            try:
                total += client.get_collection(name).count()
            except Exception:
                pass

        log.info("chroma_doc_count", total=total, threshold=_CHROMA_SEED_THRESHOLD)
        if total >= _CHROMA_SEED_THRESHOLD:
            return

        if not _ENRON_CSV.is_file():
            log.warning("chroma_seed_skipped", reason="CSV not found or not a file", path=str(_ENRON_CSV))
            return

        log.info("chroma_seed_starting", csv=str(_ENRON_CSV), limit=300)
        import load_enron  # available via /app/scripts in PYTHONPATH
        df = load_enron.load_and_parse(_ENRON_CSV, limit=300)
        load_enron.seed_received_emails(df, limit=300)
        log.info("chroma_seed_completed")
    except Exception as e:
        log.error("chroma_seed_error", error=str(e))


# ── FastAPI ───────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    global _app_graph, _redis
    init_db()
    seed_db()
    _maybe_seed_chroma()
    _redis = redis.from_url(REDIS_URL, decode_responses=True)

    try:
        _redis.xgroup_create(STREAM_NAME, CONSUMER_GRP, id="0", mkstream=True)
    except redis.exceptions.ResponseError:
        pass

    start_reminder_thread()

    with RedisSaver.from_conn_string(REDIS_URL) as checkpointer:
        checkpointer.setup()
        _app_graph = build_graph().compile(
            checkpointer=checkpointer,
            interrupt_before=["hitl"],
        )

        for target, name in [
            (_stream_consumer,   "stream-consumer"),
            (_approval_poller,   "approval-poller"),
        ]:
            t = threading.Thread(target=target, name=name, daemon=True)
            t.start()

        log.info("pipeline_service_started")
        yield

    log.info("pipeline_service_stopping")


app = FastAPI(title="AgentMail Pipeline", version="1.0.0", lifespan=lifespan)


# ── Endpoints ─────────────────────────────────────────────────────────────────

@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="pipeline")


@app.get("/interrupts")
def list_interrupts() -> list[dict]:
    """Lists all pending HITL interrupts."""
    result = []
    for key in _redis.keys("approval:*"):
        data = _redis.hgetall(key)
        if data.get("status") == "pending":
            result.append({
                "thread_id":  data.get("thread_id", ""),
                "message_id": data.get("message_id", ""),
                "status":     "pending",
            })
    return result


@app.get("/interrupts/{thread_id}")
def get_interrupt(thread_id: str) -> dict:
    """Returns the interrupt payload for a specific thread."""
    data = _redis.hgetall(f"approval:{thread_id}")
    if not data or data.get("status") != "pending":
        raise HTTPException(status_code=404, detail="No pending interrupt for this thread")
    try:
        payload = json.loads(data.get("interrupt_payload", "{}"))
    except Exception:
        payload = {}
    return {"thread_id": thread_id, "status": "pending", "payload": payload}


@app.post("/resume/{thread_id}")
async def resume(thread_id: str, approval: ApprovalResponse) -> dict:
    """Resumes the LangGraph graph with the HITL approval response."""
    key = f"approval:{thread_id}"
    data = _redis.hgetall(key)
    if not data or data.get("status") not in ("pending",):
        raise HTTPException(status_code=404, detail="No pending interrupt for this thread")

    # Mark as resuming before invoking (prevents double-trigger with approval poller)
    _redis.hset(key, "status", "resuming")

    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(None, lambda: _resume_graph(thread_id, approval))
        _redis.delete(key)
        return {"status": "ok", "thread_id": thread_id}
    except Exception as e:
        log.error("resume_error", thread_id=thread_id, error=str(e))
        _redis.hset(key, "status", "error")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/reject/{thread_id}")
def reject(thread_id: str) -> dict:
    """Discards a pending HITL interrupt."""
    key = f"approval:{thread_id}"
    if not _redis.exists(key):
        raise HTTPException(status_code=404, detail="No interrupt found for this thread")
    _redis.delete(key)
    log.info("interrupt_rejected_via_api", thread_id=thread_id)
    return {"status": "rejected", "thread_id": thread_id}


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8081, reload=False)

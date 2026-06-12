"""Gmail Poller — FastAPI backend with background polling loop and /reply endpoint."""
import json
import os
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

import redis
import structlog
import uvicorn
from fastapi import FastAPI, HTTPException

from logging_config import configure_logging
from gmail_client import (
    get_service, get_start_history_id, get_history, get_message,
    get_attachment, parse_headers, extract_body, send_reply,
)
from publisher import publish
from schemas.event_schema import EmailEvent, EmailAddress, Attachment
from schemas.api_schema import ReplyRequest, ReplyResponse, HealthResponse

configure_logging()
log = structlog.get_logger(__name__)

REDIS_URL       = os.getenv("REDIS_URL", "redis://localhost:6379")
POLL_INTERVAL   = int(os.getenv("POLL_INTERVAL_SEC", 30))
ATTACHMENT_MAX  = int(os.getenv("ATTACHMENT_MAX_BYTES", 5 * 1024 * 1024))
GMAIL_USER      = os.getenv("GMAIL_USER", "me")
HISTORY_ID_KEY  = "poller:history_id"
SEEN_KEY        = "poller:seen"
ATTACHMENTS_DIR = Path(os.getenv("ATTACHMENTS_DIR", "/attachments"))

_service = None
_redis: redis.Redis | None = None


# ── Helpers ──────────────────────────────────────────────────────────────────

def _parse_address(raw: str) -> EmailAddress:
    raw = raw.strip()
    if "<" in raw:
        name, email = raw.split("<", 1)
        return EmailAddress(name=name.strip().strip('"'), email=email.rstrip(">").strip())
    return EmailAddress(email=raw)


def _download_attachment(service, message_id: str, part: dict, thread_id: str) -> Attachment:
    att_id   = part["body"].get("attachmentId", "")
    size     = part["body"].get("size", 0)
    filename = part.get("filename", "unknown")
    mime     = part.get("mimeType", "application/octet-stream")

    storage_ref = None
    if att_id and size <= ATTACHMENT_MAX:
        try:
            data = get_attachment(service, message_id, att_id)
            dest = ATTACHMENTS_DIR / thread_id / message_id / filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            storage_ref = str(dest)
        except Exception as e:
            log.warning("attachment_download_failed", filename=filename, error=str(e))

    return Attachment(
        attachment_id=att_id,
        filename=filename,
        mime_type=mime,
        size_bytes=size,
        storage_ref=storage_ref,
    )


def _build_event(service, msg: dict) -> EmailEvent:
    payload  = msg["payload"]
    headers  = parse_headers(payload)
    plain, html = extract_body(payload)

    thread_id  = msg["threadId"]
    message_id = msg["id"]

    attachments = []
    for part in payload.get("parts", []):
        if part.get("filename"):
            attachments.append(_download_attachment(service, message_id, part, thread_id))

    to_list  = [_parse_address(a) for a in headers.get("to", "").split(",") if a.strip()]
    cc_list  = [_parse_address(a) for a in headers.get("cc", "").split(",") if a.strip()]

    received_at = datetime.fromtimestamp(
        int(msg.get("internalDate", 0)) / 1000, tz=timezone.utc
    )

    return EmailEvent(
        event_type="new_message",
        message_id=message_id,
        thread_id=thread_id,
        received_at=received_at,
        subject=headers.get("subject", "(no subject)"),
        snippet=msg.get("snippet", ""),
        labels=msg.get("labelIds", []),
        **{"from": _parse_address(headers.get("from", ""))},
        to=to_list,
        cc=cc_list,
        reply_to=_parse_address(headers["reply-to"]) if "reply-to" in headers else None,
        body_plain=plain,
        body_html=html,
        attachments=attachments,
        is_first_message=True,
        message_count=1,
        participants=[_parse_address(headers.get("from", ""))] + to_list + cc_list,
        history=[],
        x_from=headers.get("x-from"),
        x_to=headers.get("x-to"),
        x_cc=headers.get("x-cc"),
        x_bcc=headers.get("x-bcc"),
        x_folder=headers.get("x-folder"),
        x_origin=headers.get("x-origin"),
        x_filename=headers.get("x-filename"),
    )


def poll_once(service, r: redis.Redis) -> int:
    """Runs one polling cycle. Returns the number of new messages published."""
    history_id = r.get(HISTORY_ID_KEY)

    if not history_id:
        history_id = get_start_history_id(service, GMAIL_USER)
        r.set(HISTORY_ID_KEY, history_id)
        log.info("first_run_history_id", history_id=history_id)
        return 0

    history, current_history_id = get_history(service, history_id, GMAIL_USER)

    if current_history_id is None:
        new_id = get_start_history_id(service, GMAIL_USER)
        r.set(HISTORY_ID_KEY, new_id)
        log.warning("history_id_expired_reset", new_history_id=new_id)
        return 0

    new_msgs = [
        m for h in history
        for m in h.get("messagesAdded", [])
    ]

    published = 0
    for item in new_msgs:
        msg_id = item["message"]["id"]
        if r.sismember(SEEN_KEY, msg_id):
            continue

        try:
            msg   = get_message(service, msg_id, GMAIL_USER)
            event = _build_event(service, msg)
            publish(r, event)
            r.sadd(SEEN_KEY, msg_id)
            published += 1
        except Exception as e:
            log.error("message_processing_error", msg_id=msg_id, error=str(e))

    r.set(HISTORY_ID_KEY, current_history_id)
    return published


def _polling_loop() -> None:
    log.info("poller_loop_started", interval=POLL_INTERVAL)
    while True:
        try:
            n = poll_once(_service, _redis)
            log.info("poll_cycle", new_messages=n)
        except Exception as e:
            log.error("poll_error", error=str(e))
        time.sleep(POLL_INTERVAL)


# ── FastAPI ──────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    global _service, _redis
    _redis   = redis.from_url(REDIS_URL, decode_responses=True)
    _service = get_service()
    thread   = threading.Thread(target=_polling_loop, daemon=True)
    thread.start()
    log.info("poller_service_started")
    yield
    log.info("poller_service_stopping")


app = FastAPI(title="AgentMail Poller", version="1.0.0", lifespan=lifespan)


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="poller")


@app.post("/reply", response_model=ReplyResponse)
def reply(req: ReplyRequest) -> ReplyResponse:
    """Sends a reply to an email via the Gmail API."""
    try:
        result = send_reply(
            _service,
            thread_id=req.thread_id,
            message_id=req.message_id,
            to=req.to,
            subject=req.subject,
            body=req.body,
        )
        log.info("reply_sent", thread_id=req.thread_id, sent_id=result["id"])
        return ReplyResponse(sent_message_id=result["id"], thread_id=req.thread_id)
    except Exception as e:
        log.error("reply_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8080, reload=False)

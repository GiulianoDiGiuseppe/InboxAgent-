"""Act node — runs post-HITL-approval actions."""
import os

from langsmith import traceable

from memory.audit import log_event, close_task
from memory.long_term import (
    add_resolved_thread,
    add_sent_email,
    add_completed_task,
    update_received_email_with_reply,
)


@traceable(name="act_post_approval")
def act(state: dict) -> dict:
    """
    Runs actions after user approval:
    - Sends approved email
    - Labels Gmail message as PROCESSED
    - Saves thread to long-term memory
    - Closes task if approved
    """
    message_id  = state.get("message_id", "")
    thread_id   = state.get("thread_id", "")
    approval    = state.get("approval", {})
    draft_text  = approval.get("draft", state.get("draft", ""))
    send_email  = approval.get("send", False)
    task_id     = state.get("task_id")
    analysis    = state.get("analysis")

    results = {"actions_taken": []}

    # Send email if approved
    if send_email and draft_text:
        try:
            _send_reply(
                thread_id=thread_id,
                to_email=state.get("from_email", ""),
                subject=f"Re: {state.get('subject', '')}",
                body=draft_text,
            )
            results["actions_taken"].append("email_sent")
            log_event("sent", message_id, thread_id, {"to": state.get("from_email")})
        except Exception as e:
            log_event("send_error", message_id, thread_id, {"error": str(e)})

        # Update the received_email ChromaDB document with the reply
        try:
            update_received_email_with_reply(message_id, draft_text)
        except Exception:
            pass

    # Label as PROCESSED
    try:
        _label_message(message_id, "AGENTMAIL/PROCESSED")
        results["actions_taken"].append("labeled_processed")
    except Exception:
        pass

    # Save thread to long-term memory
    if draft_text:
        add_resolved_thread(
            thread_id=thread_id,
            received_body=state.get("body", ""),
            sent_body=draft_text,
            from_email=state.get("from_email", ""),
            subject=state.get("subject", ""),
        )
        add_sent_email(
            message_id=f"sent-{message_id}",
            body=draft_text,
            to_email=state.get("from_email", ""),
            subject=f"Re: {state.get('subject', '')}",
        )
        results["actions_taken"].append("memory_updated")

    # Close task and archive it to ChromaDB
    if task_id and approval.get("task_approved"):
        close_task(task_id)
        task_info = (analysis or {}).get("task", {}) if isinstance(analysis, dict) else {}
        try:
            add_completed_task(
                task_description=task_info.get("description") or task_info.get("title") or "",
                priority=task_info.get("priority", "medium"),
                source_message_id=message_id,
            )
        except Exception:
            pass
        log_event("task_approved", message_id, thread_id, {"task_id": task_id})
        results["actions_taken"].append("task_confirmed")

    log_event("pipeline_completed", message_id, thread_id, results)
    return {**state, **results}


def _send_reply(thread_id: str, to_email: str, subject: str, body: str) -> None:
    import base64
    from email.mime.text import MIMEText
    from gmail_client import get_service
    from googleapiclient.errors import HttpError

    msg = MIMEText(body)
    msg["to"] = to_email
    msg["subject"] = subject
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()

    service = get_service()
    try:
        service.users().messages().send(
            userId="me",
            body={"raw": raw, "threadId": thread_id},
        ).execute()
    except HttpError as e:
        if e.status_code == 400 and "thread_id" in str(e).lower():
            # Thread does not exist in Gmail (e.g. test with a fake ID) — send without threadId
            service.users().messages().send(
                userId="me",
                body={"raw": raw},
            ).execute()
        else:
            raise


def _label_message(message_id: str, label_name: str) -> None:
    from gmail_client import get_service, add_label
    service = get_service()
    add_label(service, message_id, label_name)

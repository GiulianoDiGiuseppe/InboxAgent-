"""Background thread that checks every minute for tasks with due reminders and sends emails."""
import os
import threading
import time

import structlog

from memory.audit import get_pending_reminders, mark_reminded

log = structlog.get_logger(__name__)


def _send_reminder_email(task: dict) -> None:
    """Sends a reminder email to the user using the Gmail API."""
    try:
        import base64
        from email.mime.text import MIMEText
        from gmail_client import get_service

        service = get_service()

        gmail_user = os.getenv("GMAIL_USER")
        if not gmail_user or gmail_user == "me":
            gmail_user = service.users().getProfile(userId="me").execute()["emailAddress"]

        subject = f"[AgentMail Reminder] {task['title']}"
        body = (
            f"Hi,\n\n"
            f"This is a reminder for your task:\n\n"
            f"  Title      : {task['title']}\n"
            f"  Priority   : {task['priority']}\n"
            f"  Deadline   : {task['deadline'] or 'not set'}\n"
            f"  Description: {task['description'] or '-'}\n\n"
            f"AgentMail"
        )

        msg = MIMEText(body)
        msg["to"] = gmail_user
        msg["subject"] = subject
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()

        service.users().messages().send(
            userId="me", body={"raw": raw}
        ).execute()

    except Exception as e:
        log.error("reminder_send_failed", task_id=task["id"], error=str(e))


def reminder_loop(interval_sec: int = 60, db_path: str | None = None) -> None:
    """Background loop that checks reminders every interval_sec seconds."""
    log.info("reminder_started", interval=interval_sec)
    while True:
        try:
            tasks = get_pending_reminders(db_path)
            for task in tasks:
                log.info("reminder_sending", task_id=task["id"], title=task["title"])
                _send_reminder_email(task)
                mark_reminded(task["id"], db_path)
        except Exception as e:
            log.error("reminder_loop_error", error=str(e))
        time.sleep(interval_sec)


def start_reminder_thread(interval_sec: int = 60, db_path: str | None = None) -> threading.Thread:
    t = threading.Thread(
        target=reminder_loop,
        args=(interval_sec, db_path),
        daemon=True,
        name="reminder-thread",
    )
    t.start()
    return t

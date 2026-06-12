"""
Reminder flow test: inserts an overdue task and verifies that
the pipeline marks it as reminded within 90 seconds.

Usage:
    python scripts/test_reminder.py

Requires pipeline active on localhost:8081 and PostgreSQL on localhost:5432.
"""
import os
import sys
import time
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path

import psycopg2
from dotenv import load_dotenv

root = Path(__file__).parent.parent
load_dotenv(root / ".env", override=True)


def _to_host(url: str) -> str:
    """Replaces Docker-internal hostnames with localhost (for scripts run outside the container)."""
    return url.replace("@postgres:", "@localhost:").replace("@chromadb:", "@localhost:")


# Connect to host-exposed PostgreSQL
DSN = _to_host(os.getenv("DATABASE_URL",
                         "postgresql://agentmail:agentmail@localhost:5432/agentmail"))

MAX_WAIT = 90
POLL_INTERVAL = 10


def get_conn():
    return psycopg2.connect(DSN)


def insert_due_task() -> str:
    task_id = str(uuid.uuid4())
    reminder_at = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
    conn = get_conn()
    with conn:
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO tasks
               (id, email_message_id, title, description, priority,
                deadline, reminder_at, reminded, status)
               VALUES (%s, %s, %s, %s, %s, %s, %s, FALSE, 'open')""",
            (
                task_id,
                f"test-reminder-{task_id}",
                "Test Reminder Task",
                "Inserted by test_reminder.py",
                "high",
                (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
                reminder_at,
            ),
        )
    conn.close()
    return task_id


def is_reminded(task_id: str) -> bool:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT reminded FROM tasks WHERE id = %s", (task_id,))
    row = cur.fetchone()
    conn.close()
    return bool(row and row[0])


def cleanup(task_id: str) -> None:
    conn = get_conn()
    with conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM tasks WHERE id = %s", (task_id,))
    conn.close()


def sep(char="-", n=60):
    print(char * n)


def main():
    sep("=")
    print("  AgentMail — Reminder Flow Test")
    sep("=")

    try:
        conn = get_conn()
        conn.close()
        print("[OK] PostgreSQL connection successful")
    except Exception as e:
        print(f"[ERROR] Cannot connect to PostgreSQL: {e}")
        print(f"  DSN: {DSN}")
        sys.exit(1)

    task_id = insert_due_task()
    print(f"[OK] Task inserted: {task_id}")
    print(f"     reminder_at = 2 minutes ago (already overdue)")
    print(f"\nWaiting up to {MAX_WAIT}s for the pipeline reminder_loop to detect it...\n")

    elapsed = 0
    while elapsed < MAX_WAIT:
        time.sleep(POLL_INTERVAL)
        elapsed += POLL_INTERVAL
        reminded = is_reminded(task_id)
        print(f"  {elapsed}s — reminded={reminded}")
        if reminded:
            break

    reminded = is_reminded(task_id)
    cleanup(task_id)

    sep("=")
    if reminded:
        print("  [OK] REMINDER SENT — flow working correctly")
    else:
        print("  [FAIL] Reminder not sent within 90s")
        print("         Check pipeline container logs:")
        print("         docker compose logs --tail=50 pipeline")
    sep("=")

    sys.exit(0 if reminded else 1)


if __name__ == "__main__":
    main()

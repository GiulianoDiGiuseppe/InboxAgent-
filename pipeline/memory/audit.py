"""PostgreSQL wrapper for audit log, tasks, calendar events, and contacts."""
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import psycopg2.extras

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "shared"))
from schemas.db_schema import AuditLogRecord, CalendarEventRecord, ContactRecord, TaskRecord

from .db_init import get_connection


# ── Audit log ────────────────────────────────────────────────────────────────

def log_event(
    event_type: str,
    message_id: str | None = None,
    thread_id: str | None = None,
    payload: dict | None = None,
    db_path: str | None = None,
) -> None:
    conn = get_connection(db_path)
    with conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO audit_log (event_type, message_id, thread_id, payload) VALUES (%s, %s, %s, %s)",
            (event_type, message_id, thread_id, json.dumps(payload or {})),
        )
    conn.close()


def get_recent_logs(limit: int = 20, db_path: str | None = None) -> list[dict]:
    conn = get_connection(db_path)
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM audit_log ORDER BY created_at DESC LIMIT %s", (limit,))
    rows = cur.fetchall()
    conn.close()
    return [AuditLogRecord.model_validate(dict(r)).model_dump() for r in rows]


# ── Calendar events ──────────────────────────────────────────────────────────

def create_calendar_event(
    email_message_id: str,
    title: str,
    event_datetime: str | None = None,
    participants: list[str] | None = None,
    location: str | None = None,
    db_path: str | None = None,
) -> str:
    event_id = str(uuid.uuid4())
    conn = get_connection(db_path)
    with conn:
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO calendar_events
               (id, email_message_id, title, event_datetime, participants, location)
               VALUES (%s, %s, %s, %s, %s, %s)""",
            (
                event_id,
                email_message_id,
                title,
                event_datetime,
                json.dumps(participants or []),
                location,
            ),
        )
    conn.close()
    return event_id


def get_upcoming_events(db_path: str | None = None) -> list[dict]:
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection(db_path)
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        """SELECT * FROM calendar_events
           WHERE status = 'scheduled' AND (event_datetime IS NULL OR event_datetime >= %s)
           ORDER BY event_datetime""",
        (now,),
    )
    rows = cur.fetchall()
    conn.close()
    return [CalendarEventRecord.model_validate(dict(r)).model_dump() for r in rows]


def cancel_calendar_event(event_id: str, db_path: str | None = None) -> None:
    conn = get_connection(db_path)
    with conn:
        cur = conn.cursor()
        cur.execute(
            "UPDATE calendar_events SET status = 'cancelled' WHERE id = %s",
            (event_id,),
        )
    conn.close()


# ── Tasks ────────────────────────────────────────────────────────────────────

def create_task(
    email_message_id: str,
    title: str,
    description: str = "",
    priority: str = "medium",
    deadline: str | None = None,
    reminder_at: str | None = None,
    db_path: str | None = None,
) -> str:
    task_id = str(uuid.uuid4())
    conn = get_connection(db_path)
    with conn:
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO tasks
               (id, email_message_id, title, description, priority, deadline, reminder_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (task_id, email_message_id, title, description, priority, deadline, reminder_at),
        )
    conn.close()
    return task_id


def get_pending_reminders(db_path: str | None = None) -> list[dict]:
    """Returns tasks whose reminder_at <= now and have not been reminded yet."""
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection(db_path)
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        """SELECT * FROM tasks
           WHERE reminder_at <= %s AND reminded = FALSE AND status = 'open'""",
        (now,),
    )
    rows = cur.fetchall()
    conn.close()
    return [TaskRecord.model_validate(dict(r)).model_dump() for r in rows]


def mark_reminded(task_id: str, db_path: str | None = None) -> None:
    conn = get_connection(db_path)
    with conn:
        cur = conn.cursor()
        cur.execute("UPDATE tasks SET reminded = TRUE WHERE id = %s", (task_id,))
    conn.close()


def close_task(task_id: str, db_path: str | None = None) -> None:
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection(db_path)
    with conn:
        cur = conn.cursor()
        cur.execute(
            "UPDATE tasks SET status = 'done', closed_at = %s WHERE id = %s",
            (now, task_id),
        )
    conn.close()


def get_open_tasks(db_path: str | None = None) -> list[dict]:
    conn = get_connection(db_path)
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM tasks WHERE status = 'open' ORDER BY priority, deadline")
    rows = cur.fetchall()
    conn.close()
    return [TaskRecord.model_validate(dict(r)).model_dump() for r in rows]


def get_closed_tasks(db_path: str | None = None) -> list[dict]:
    conn = get_connection(db_path)
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM tasks WHERE status = 'done' ORDER BY closed_at DESC")
    rows = cur.fetchall()
    conn.close()
    return [TaskRecord.model_validate(dict(r)).model_dump() for r in rows]


# ── Contacts ─────────────────────────────────────────────────────────────────

def upsert_contact(email: str, name: str | None = None, db_path: str | None = None) -> None:
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection(db_path)
    with conn:
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO contacts (email, name, last_seen, updated_at)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT(email) DO UPDATE SET
                 name = COALESCE(EXCLUDED.name, contacts.name),
                 last_seen = EXCLUDED.last_seen,
                 updated_at = EXCLUDED.updated_at""",
            (email, name, now, now),
        )
    conn.close()


def get_contact(email: str, db_path: str | None = None) -> dict | None:
    conn = get_connection(db_path)
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM contacts WHERE email = %s", (email,))
    row = cur.fetchone()
    conn.close()
    if row is None:
        return None
    return ContactRecord.model_validate(dict(row)).model_dump()


def add_contact_fact(email: str, fact: str, db_path: str | None = None) -> None:
    conn = get_connection(db_path)
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT facts FROM contacts WHERE email = %s", (email,))
    row = cur.fetchone()
    if row:
        raw = row["facts"]
        facts: list[str] = json.loads(raw) if isinstance(raw, str) else (raw or [])
        if fact not in facts:
            facts.append(fact)
            with conn:
                cur2 = conn.cursor()
                cur2.execute(
                    "UPDATE contacts SET facts = %s WHERE email = %s",
                    (json.dumps(facts), email),
                )
    conn.close()

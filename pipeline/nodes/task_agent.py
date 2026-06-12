"""Task Agent — creates a task in SQLite from an AnalysisResult."""
import os
from datetime import datetime, timedelta, timezone

from langsmith import traceable

from schemas.analysis_schema import AnalysisResult, TaskInfo
from memory.audit import create_task, log_event


def _to_iso(date_str: str | None) -> str | None:
    """Return an ISO8601 string if parseable, else None."""
    if not date_str:
        return None
    try:
        dt = datetime.fromisoformat(date_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.isoformat()
    except (ValueError, TypeError):
        return None


def _compute_reminder_at(deadline_str: str | None, offset_hours: int) -> str | None:
    iso = _to_iso(deadline_str)
    if not iso:
        return None
    deadline = datetime.fromisoformat(iso)
    return (deadline - timedelta(hours=offset_hours)).isoformat()


@traceable(name="create_task_from_email")
def create_task_from_analysis(
    message_id: str,
    analysis: AnalysisResult,
    thread_id: str | None = None,
    db_path: str | None = None,
) -> str | None:
    """
    If analysis.task.is_task is True, creates the task in SQLite and returns the task_id.
    Returns None if not a task.
    """
    task_info: TaskInfo = analysis.task
    if not task_info.is_task:
        return None

    safe_deadline = _to_iso(task_info.deadline)
    reminder_at = _compute_reminder_at(safe_deadline, task_info.reminder_offset_hours)

    task_id = create_task(
        email_message_id=message_id,
        title=task_info.title or analysis.summary,
        description=task_info.description or "",
        priority=task_info.priority,
        deadline=safe_deadline,
        reminder_at=reminder_at,
        db_path=db_path or os.getenv("DATABASE_URL"),
    )

    log_event(
        event_type="task_created",
        message_id=message_id,
        thread_id=thread_id,
        payload={
            "task_id":   task_id,
            "title":     task_info.title,
            "priority":  task_info.priority,
            "deadline":  task_info.deadline,
            "reminder":  reminder_at,
        },
        db_path=db_path or os.getenv("DATABASE_URL"),
    )

    return task_id

"""Calendar Agent — creates a calendar event in SQLite from an AnalysisResult."""
import os

from langsmith import traceable

from schemas.analysis_schema import AnalysisResult, CalendarInfo
from memory.audit import create_calendar_event, log_event


@traceable(name="create_calendar_event")
def create_calendar_event_from_analysis(
    message_id: str,
    analysis: AnalysisResult,
    db_path: str | None = None,
) -> str | None:
    """
    If analysis.calendar.is_calendar is True, persists the event to SQLite
    and returns the event_id. Returns None if not a calendar event.
    """
    cal: CalendarInfo = analysis.calendar
    if not cal.is_calendar:
        return None

    _db = db_path or os.getenv("DATABASE_URL")

    event_id = create_calendar_event(
        email_message_id=message_id,
        title=cal.event_title or analysis.summary,
        event_datetime=cal.event_datetime,
        participants=cal.participants,
        location=cal.location,
        db_path=_db,
    )

    log_event(
        event_type="calendar_event_created",
        message_id=message_id,
        payload={
            "event_id":     event_id,
            "title":        cal.event_title or analysis.summary,
            "datetime":     cal.event_datetime,
            "participants": cal.participants,
            "location":     cal.location,
        },
        db_path=_db,
    )

    return event_id

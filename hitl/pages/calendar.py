import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import streamlit as st
import utils  # ensures sys.path is set up for pipeline imports

st.header("📅 Calendar Events")
st.caption("Calendar events extracted from emails and stored in PostgreSQL.")

col_refresh, col_filter = st.columns([1, 3])
with col_refresh:
    if st.button("🔄 Refresh"):
        st.rerun()
with col_filter:
    show_cancelled = st.checkbox("Show cancelled events", value=False)

try:
    from memory.audit import get_upcoming_events, cancel_calendar_event
    import psycopg2
    from memory.db_init import get_connection

    events = get_upcoming_events()

    if show_cancelled:
        conn = get_connection()
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute(
            "SELECT * FROM calendar_events WHERE status = 'cancelled' ORDER BY created_at DESC LIMIT 50"
        )
        cancelled = [dict(r) for r in cur.fetchall()]
        conn.close()
    else:
        cancelled = []

    all_events = events + cancelled

    if not all_events:
        st.info("No calendar events found.")
    else:
        st.caption(f"{len(events)} scheduled, {len(cancelled)} cancelled")
        for ev in all_events:
            status_icon = {"scheduled": "📅", "cancelled": "❌"}.get(ev.get("status", ""), "❓")
            participants = ev.get("participants") or []

            with st.expander(
                f"{status_icon} **{ev.get('title', 'N/A')}** | {ev.get('event_datetime', 'N/A')}",
                expanded=ev.get("status") == "scheduled",
            ):
                col1, col2 = st.columns(2)
                with col1:
                    st.write(f"**Status:** {ev.get('status', 'N/A')}")
                    st.write(f"**Date/time:** `{ev.get('event_datetime') or 'N/A'}`")
                    st.write(f"**Location:** {ev.get('location') or 'N/A'}")
                with col2:
                    st.write(f"**Source message:** `{ev.get('email_message_id', 'N/A')}`")
                    st.write(f"**Created:** `{str(ev.get('created_at', ''))[:19]}`")
                    if participants:
                        st.write(f"**Participants:** {', '.join(participants)}")

                if ev.get("status") == "scheduled":
                    if st.button("❌ Cancel", key=f"cancel_event_{ev['id']}"):
                        cancel_calendar_event(ev["id"])
                        st.success("Event cancelled.")
                        st.rerun()

except Exception as e:
    st.error(f"Error loading calendar events: {e}")

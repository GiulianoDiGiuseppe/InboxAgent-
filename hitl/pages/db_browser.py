import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import pandas as pd
import streamlit as st
import utils  # sets up sys.path for pipeline imports

st.header("🗄️ Database Browser")
st.caption("Live view of all PostgreSQL tables.")

if st.button("🔄 Refresh"):
    st.rerun()

try:
    import psycopg2.extras
    from memory.db_init import get_connection

    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    # ── Tasks ────────────────────────────────────────────────────────────────
    st.subheader("✅ Tasks")
    cur.execute("SELECT id, title, priority, status, deadline, reminder_at, email_message_id FROM tasks ORDER BY priority DESC, deadline")
    tasks = cur.fetchall()
    if tasks:
        df = pd.DataFrame(tasks)
        df["deadline"] = pd.to_datetime(df["deadline"]).dt.strftime("%Y-%m-%d %H:%M").fillna("—")
        df["reminder_at"] = pd.to_datetime(df["reminder_at"]).dt.strftime("%Y-%m-%d %H:%M").fillna("—")
        df["id"] = df["id"].str[:8] + "…"
        priority_map = {"high": "🔴 high", "medium": "🟡 medium", "low": "🟢 low"}
        df["priority"] = df["priority"].map(priority_map).fillna(df["priority"])
        st.dataframe(df, use_container_width=True, hide_index=True)
    else:
        st.info("No tasks found.")

    st.divider()

    # ── Calendar Events ──────────────────────────────────────────────────────
    st.subheader("📅 Calendar Events")
    cur.execute("SELECT id, title, event_datetime, location, participants, status, email_message_id FROM calendar_events ORDER BY event_datetime")
    events = cur.fetchall()
    if events:
        df = pd.DataFrame(events)
        df["id"] = df["id"].str[:8] + "…"
        df["participants"] = df["participants"].apply(
            lambda p: ", ".join(json.loads(p)) if p and p != "[]" else "—"
        )
        status_map = {"scheduled": "📅 scheduled", "cancelled": "❌ cancelled"}
        df["status"] = df["status"].map(status_map).fillna(df["status"])
        st.dataframe(df, use_container_width=True, hide_index=True)
    else:
        st.info("No calendar events found.")

    st.divider()

    # ── Contacts ─────────────────────────────────────────────────────────────
    st.subheader("👤 Contacts")
    cur.execute("SELECT email, name, facts, last_seen FROM contacts ORDER BY last_seen DESC NULLS LAST")
    contacts = cur.fetchall()
    if contacts:
        df = pd.DataFrame(contacts)
        df["facts"] = df["facts"].apply(
            lambda f: " | ".join(json.loads(f)) if f and f != "[]" else "—"
        )
        df["last_seen"] = pd.to_datetime(df["last_seen"]).dt.strftime("%Y-%m-%d %H:%M").fillna("—")
        st.dataframe(df, use_container_width=True, hide_index=True)
    else:
        st.info("No contacts found.")

    st.divider()

    # ── Audit Log ────────────────────────────────────────────────────────────
    st.subheader("📜 Audit Log (last 50)")
    cur.execute("SELECT id, event_type, message_id, thread_id, created_at FROM audit_log ORDER BY created_at DESC LIMIT 50")
    logs = cur.fetchall()
    if logs:
        df = pd.DataFrame(logs)
        df["created_at"] = pd.to_datetime(df["created_at"]).dt.strftime("%Y-%m-%d %H:%M:%S")
        df["message_id"] = df["message_id"].fillna("—")
        df["thread_id"] = df["thread_id"].fillna("—")
        st.dataframe(df, use_container_width=True, hide_index=True)
    else:
        st.info("No audit log entries found.")

    conn.close()

    st.divider()
    st.caption("All data from PostgreSQL — `agentmail` database.")

except Exception as e:
    st.error(f"Error connecting to PostgreSQL: {e}")

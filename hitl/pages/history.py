import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import streamlit as st
import utils  # ensures sys.path is set up for pipeline imports

st.header("📜 Audit Log")

col_refresh, col_filter, col_limit = st.columns([1, 2, 1])
with col_refresh:
    if st.button("🔄 Refresh"):
        st.rerun()
with col_filter:
    event_types_all = [
        "all", "received", "classified", "drafted", "approved",
        "sent", "pipeline_completed", "pipeline_error", "risk_flagged",
        "task_approved", "calendar_event_created", "send_error",
    ]
    selected_type = st.selectbox("Filter by event type:", event_types_all)
with col_limit:
    log_limit = st.number_input("Last N logs:", min_value=10, max_value=500, value=50, step=10)

EVENT_ICONS = {
    "received":               "📥",
    "classified":             "🏷️",
    "drafted":                "✏️",
    "approved":               "✅",
    "sent":                   "📤",
    "pipeline_completed":     "🏁",
    "pipeline_error":         "❌",
    "risk_flagged":           "🚨",
    "task_approved":          "📋",
    "calendar_event_created": "📅",
    "send_error":             "⚠️",
}

try:
    from memory.audit import get_recent_logs

    logs = get_recent_logs(limit=int(log_limit))

    if selected_type != "all":
        logs = [l for l in logs if l.get("event_type") == selected_type]

    if not logs:
        st.info("No events in log.")
    else:
        st.caption(f"{len(logs)} events found")
        for entry in logs:
            event_icon = EVENT_ICONS.get(entry.get("event_type", ""), "•")
            ts    = str(entry.get("created_at", ""))[:19]
            etype = entry.get("event_type", "")
            mid   = entry.get("message_id") or "—"

            with st.expander(f"{event_icon} `{ts}` — **{etype}** | msg: `{mid}`", expanded=False):
                col_a, col_b = st.columns([1, 2])
                with col_a:
                    st.write(f"**thread_id:** `{entry.get('thread_id') or '—'}`")
                    st.write(f"**message_id:** `{mid}`")
                with col_b:
                    payload_raw = entry.get("payload", "{}")
                    try:
                        st.json(json.loads(payload_raw) if isinstance(payload_raw, str) else payload_raw)
                    except Exception:
                        st.text(str(payload_raw))
except Exception as e:
    st.error(f"Error loading log: {e}")

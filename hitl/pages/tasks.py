import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import streamlit as st
import utils  # ensures sys.path is set up for pipeline imports

st.header("✅ Task Manager")

col_refresh, col_toggle = st.columns([1, 3])
with col_refresh:
    if st.button("🔄 Refresh"):
        st.rerun()
with col_toggle:
    show_closed = st.checkbox("Show closed tasks", value=False)

try:
    from memory.audit import get_open_tasks, get_closed_tasks, close_task

    open_tasks = get_open_tasks()

    if not open_tasks:
        st.info("No open tasks.")
    else:
        st.subheader(f"Open ({len(open_tasks)})")
        for t in open_tasks:
            priority_color = {"high": "🔴", "medium": "🟡", "low": "🟢"}.get(t["priority"], "⚪")
            col1, col2, col3, col4 = st.columns([3, 1, 1, 1])
            with col1:
                st.write(f"{priority_color} **{t['title']}**")
                if t.get("description"):
                    st.caption(t["description"])
            with col2:
                st.caption(f"Deadline: {str(t.get('deadline', ''))[:10] or 'N/A'}")
                st.caption(f"Reminder: {str(t.get('reminder_at', ''))[:10] or 'N/A'}")
            with col3:
                st.caption(f"Status: {t['status']}")
            with col4:
                if st.button("✔ Close", key=f"close_task_{t['id']}"):
                    close_task(t["id"])
                    st.success("Task closed.")
                    st.rerun()

    if show_closed:
        closed_tasks = get_closed_tasks()
        st.divider()
        st.subheader(f"Closed ({len(closed_tasks)})")
        if not closed_tasks:
            st.info("No closed tasks.")
        else:
            for t in closed_tasks:
                priority_color = {"high": "🔴", "medium": "🟡", "low": "🟢"}.get(t["priority"], "⚪")
                col1, col2, col3 = st.columns([3, 1, 1])
                with col1:
                    st.write(f"~~{priority_color} {t['title']}~~")
                    if t.get("description"):
                        st.caption(t["description"])
                with col2:
                    st.caption(f"Deadline: {str(t.get('deadline', ''))[:10] or 'N/A'}")
                    st.caption(f"Closed: {str(t.get('closed_at', ''))[:10] or 'N/A'}")
                with col3:
                    st.caption("✅ done")
except Exception as e:
    st.error(f"Error loading tasks: {e}")

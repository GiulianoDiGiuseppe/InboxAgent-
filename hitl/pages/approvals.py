import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import streamlit as st
from utils import get_redis, get_pending_approvals, submit_approval, submit_reject

r = get_redis()

st.header("Drafts awaiting approval")

if st.button("🔄 Refresh"):
    st.rerun()

pending = get_pending_approvals(r)

if not pending:
    st.info("No drafts pending.")
else:
    for item in pending:
        payload = item.get("interrupt_payload", {})
        run_key = item["_key"]

        subject    = payload.get("subject",    "N/A")
        from_email = payload.get("from_email", "N/A")
        summary    = payload.get("summary",    "")
        risk_level = payload.get("risk_level", "none")
        task_info  = payload.get("task_info",  {})
        cal_event  = payload.get("calendar_event")
        draft_text = payload.get("draft",      "")

        if risk_level == "low":
            st.warning("⚠️ Low risk detected")
        elif risk_level == "high":
            st.error(f"🚨 SUSPICIOUS EMAIL — {payload.get('risk_reason', '')}")

        with st.expander(f"📧 {subject} | From: {from_email}", expanded=True):
            col1, col2 = st.columns(2)

            with col1:
                st.subheader("Original email")
                st.caption(f"From: {from_email}")
                st.caption(f"Subject: {subject}")
                st.write(f"**Summary:** {summary}")

                if task_info.get("is_task"):
                    st.divider()
                    st.subheader("📋 Proposed task")
                    priority_color = {"high": "🔴", "medium": "🟡", "low": "🟢"}.get(
                        task_info.get("priority", "medium"), "⚪"
                    )
                    st.write(f"{priority_color} **{task_info.get('title', '')}**")
                    st.write(f"Deadline: `{task_info.get('deadline', 'N/A')}`")
                    st.write(task_info.get("description", ""))

                if cal_event:
                    if isinstance(cal_event, str):
                        cal_event = {"title": "", "datetime": "N/A", "location": "N/A", "event_id": cal_event}
                    st.divider()
                    st.subheader("📅 Proposed calendar event")
                    st.write(f"**{cal_event.get('title', '')}**")
                    st.write(f"Date: `{cal_event.get('datetime', 'N/A')}`")
                    st.write(f"Location: {cal_event.get('location', 'N/A')}")

            with col2:
                st.subheader("✏️ Reply draft")
                edited_draft = st.text_area(
                    "Edit the draft before sending:",
                    value=draft_text,
                    height=250,
                    key=f"draft_{run_key}",
                )

                task_approved = False
                if task_info.get("is_task"):
                    task_approved = st.checkbox(
                        f"Approve task: {task_info.get('title', '')}",
                        value=True,
                        key=f"task_{run_key}",
                    )

                col_btn1, col_btn2, col_btn3 = st.columns(3)
                with col_btn1:
                    if st.button("✅ Approve & Send", key=f"approve_{run_key}", type="primary"):
                        submit_approval(r, run_key, send=True, draft=edited_draft, task_approved=task_approved)
                        st.success("Draft approved!")
                        st.rerun()
                with col_btn2:
                    if st.button("💾 Save without sending", key=f"save_{run_key}"):
                        submit_approval(r, run_key, send=False, draft=edited_draft, task_approved=task_approved)
                        st.info("Saved without sending.")
                        st.rerun()
                with col_btn3:
                    if st.button("❌ Discard", key=f"reject_{run_key}"):
                        submit_reject(r, run_key)
                        st.warning("Discarded.")
                        st.rerun()
